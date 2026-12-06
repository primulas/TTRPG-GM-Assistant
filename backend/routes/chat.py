import os
import sys
import re
import uuid
import json
import functools
import inspect
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from pydantic import BaseModel
from typing import List, Dict, Any, Optional

from db.database import get_db
from db.models import Campaign, Player, Entity, StoryNode, ChatMessage, AgentDirective, SessionLog, MajorCampaignInfo, Companion, PendingMemoryProposal, DirectiveBadge, CampaignRulebook, RulebookSection, RulebookAsset, VttAsset, BattleMap
from services.keychain import resolve_campaign_api_key, describe_campaign_api_key, keychain_service

APP_ARCHITECTURE_SPEC = """
=== CAMPAIGN MEMORY DASHBOARD ARCHITECTURE & SECTION DIRECTORY ===
The GM Assistant dashboard organizes campaign memory into explicit, structured sections:
1. '🌟 Core Memory: Major Campaign Information' (Table: major_campaign_info)
   - Scope: High-level campaign grounding permanently kept in Layer 1 Core Memory (always in prompt context).
   - Content: Overarching narrative arcs, campaign premises, global setting truths, and central campaign-defining villains.
   - Dedicated Tools: `add_major_campaign_info`, `update_major_campaign_info`, `delete_major_campaign_info`.
2. '🏰 Campaign Locations & Quests' (Table: story_nodes, region != 'Party Assets')
   - Scope: Physical environments, dungeons, cities, waypoints, and points of interest. Can be starred for permanent Layer 1 memory.
   - Dedicated Tools: `add_campaign_location`, `update_campaign_location`, `delete_campaign_location`, `add_location_threat`, `remove_location_threat`.
3. '💎 Mechanics Memory: Party Assets & Notable Loot' (Table: story_nodes, region == 'Party Assets')
   - Scope: Shared property, vehicles, vessels, strongholds, significant magical relics, and the aggregate 'Party Stash & Munitions'.
   - Dedicated Tools: `add_party_asset`, `update_party_stash`.
4. '⚔️ NPCs & Bestiary' (Table: entities)
   - Scope: Individual non-player characters (`entity_type='npc'`) and combat creatures/stat blocks (`entity_type='monster'`).
   - Lifecycle & Telescoping:
     * Prepped Bestiary Workbench (`status='Prepped'`): Forged or prepped creatures that have not yet appeared in a session recap. Available to The Smith and The Artist, hidden from The Loremaster's narrative memory until encountered.
     * Active Story Memory: Active NPCs and encountered monsters (`Active`, `Alive, Hostile`, `Friendly`, `Employed`, etc.). Unstarred records decay to Layer 3 Archive after 5 sessions without mention.
     * Resolved & Dispatched Archive: Entities with closed statuses (`Dead`, `Defeated`, `Resolved`, `Destroyed`, `Completed`, `Archived`, etc.), searchable on demand via `search_archived_lore`.
   - Observable Description: Physical appearance, visible clothing/gear, demeanor, and sensory traits (public lore known to all agents).
   - Hidden Secrets: Confidential GM plot notes, true loyalties, and hidden history (framed as confidential GM eyes only).
   - Dedicated Tools: `add_npc`, `update_npc_details`, `update_npc_status`, `delete_npc`, `create_monster`, `modify_monster`.
5. '👥 Player Characters & Companions' (Tables: players, companions)
   - Scope: Active PCs and sidekicks. Maintained via GM edit or optional roster sync plugins. Read-only boundary for the AI (never autonomously edit PC sheets).
6. '📜 Session Recaps & Lore Ingestion' (Table: session_logs)
   - Scope: Chronological session narratives and Layer 3 historical archive.
   - Dedicated Tools: `get_session_recap`, `update_session_recap`, `regenerate_session_recap`, `split_session_logs`, `search_archived_lore`.
7. '🗺️ Map Objects, Traps & VTT Assets Library' (Table: vtt_assets)
   - Scope: Standalone non-creature VTT battlemap props (`map_object`), traps/hazard overlays (`trap`), loot/magic item icons (`loot_item`), and spell AoE/map markers (`aoe_marker`) stored separately from creatures.
   - Dedicated Tools: `list_vtt_map_assets`, `create_vtt_map_asset`, `upload_vtt_asset_to_cloud`, `delete_vtt_asset_cloud`, `delete_vtt_map_asset`, `generate_creature_visual_options`.
8. '🔑 Per-Campaign API Key Opt-In & Multi-Key Vault' (Settings -> Gemini API Status / Wizard Step 1)
   - Policy: Saved Gemini API keys in OS Keyring are NEVER auto-applied to Starter or newly created campaigns. Every campaign starts Offline until the GM explicitly selects a saved vault key (`Free Tier`, `Paid Key`, etc.) or pastes a new key.
   - Switching / Testing Offline: The GM can swap between saved vault profiles or click **Disconnect** in **Settings -> Gemini API Status** at any time without deleting saved keys from their OS Keyring vault.
"""

router = APIRouter(prefix="/api/chat", tags=["Chat"])

class ChatRequest(BaseModel):
    content: str
    image_urls: Optional[List[str]] = None

class ChatMessageResponse(BaseModel):
    id: str
    sender: str
    content: str
    created_at: str
    error_details: Optional[str] = None
    options: Optional[List[str]] = None
    proposals: Optional[List[Dict[str, Any]]] = None

def parse_session_sort_key(log: Any) -> tuple:
    raw_num = str(getattr(log, 'session_number', '') or '')
    match = re.search(r'\d+', raw_num)
    num = int(match.group()) if match else 999999
    return (num, raw_num)

CLOSED_STATUS_KEYWORDS = {
    "dead", "slain", "killed", "defeated", "destroyed", "resolved", "completed",
    "archived", "inactive", "retired", "departed", "banished", "consumed",
    "sold", "lost", "abandoned", "cleared", "exorcised", "cured", "secured", "grounded"
}

WORKBENCH_STATUS_KEYWORDS = {
    "prepped", "workbench", "staged", "draft", "unplayed"
}

def is_closed_status(status: Optional[str]) -> bool:
    if not status:
        return False
    tokens = set(re.findall(r'\b\w+\b', status.lower()))
    return bool(tokens & CLOSED_STATUS_KEYWORDS)

def infer_entity_type(entity: Any) -> str:
    sb = getattr(entity, 'stat_block', None) or {}
    if isinstance(sb, dict) and sb.get("entity_type") in ("npc", "monster"):
        return sb["entity_type"]
    if isinstance(sb, dict):
        vtt = str(sb.get("vtt_markdown") or "")
        actions = sb.get("actions") or []
        has_real_stats = bool(actions) or ("Armor Class" in vtt or "Hit Points" in vtt or "Challenge" in vtt)
        if has_real_stats and not getattr(entity, 'is_major', False):
            return "monster"
    return "npc"

def is_workbench_entity(entity: Any) -> bool:
    status_str = (getattr(entity, 'status', None) or "").strip().lower()
    tokens = set(re.findall(r'\b\w+\b', status_str))
    if tokens & WORKBENCH_STATUS_KEYWORDS:
        return True
    return False

def trim_chronological_notes(text: Optional[str], max_notes: int = 3) -> str:
    if not text:
        return ""
    lines = text.splitlines()
    base_lines = []
    session_lines = []
    for line in lines:
        if re.match(r'^\s*-\s*\[Session\s+[^\]]+\]:', line, re.IGNORECASE):
            session_lines.append(line)
        else:
            base_lines.append(line)
    if len(session_lines) > max_notes:
        omitted_count = len(session_lines) - max_notes
        kept_sessions = [f"  *(+{omitted_count} earlier session notes archived in Layer 3)*"] + session_lines[-max_notes:]
    else:
        kept_sessions = session_lines
    combined = base_lines + kept_sessions
    return "\n".join(combined).strip()

def is_record_recently_active(
    record: Any,
    text_blob: str,
    recent_log_texts: List[str],
    max_session_num: int,
    window: int = 5
) -> bool:
    # 1. Check explicit [Session X] tags in description/secrets
    session_tags = [int(m) for m in re.findall(r'\[Session\s+(\d+)\]', text_blob or "", re.IGNORECASE)]
    if session_tags and max_session_num > 0:
        if max(session_tags) >= (max_session_num - window + 1):
            return True

    # 2. Check if entity/location name (or primary name before parentheses/commas) is mentioned in recent recaps
    raw_name = (getattr(record, 'name', None) or "").strip()
    if raw_name and recent_log_texts:
        primary_name = re.split(r'[\(\,\-–]', raw_name)[0].strip().lower()
        check_names = {raw_name.lower()}
        if len(primary_name) >= 4:
            check_names.add(primary_name)
        for r_text in recent_log_texts:
            r_lower = r_text.lower()
            if any(cn in r_lower for cn in check_names):
                return True

    # 3. If no session tags exist and the record was created within the last 14 days, keep in Layer 2
    if not session_tags:
        created_at = getattr(record, 'created_at', None)
        if created_at:
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc) if created_at.tzinfo else datetime.utcnow()
            try:
                if (now - created_at).days <= 14:
                    return True
            except Exception:
                return True
        if max_session_num == 0:
            return True

    return False

def compile_campaign_memory(campaign_id: str, db: Session, agent_name: str = "gm_assistant", user_prompt: str = "") -> str:
    """Compiles a 3-Tiered Telescoping Memory representation of the active database state."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        return "No campaign memory found."

    players = db.query(Player).filter_by(campaign_id=campaign_id).all()
    entities = db.query(Entity).filter_by(campaign_id=campaign_id).all()
    story_nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).all()
    session_logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).all()
    
    # Check if Companion model exists, otherwise ignore
    try:
        from db.models import Companion
        companions = db.query(Companion).filter_by(campaign_id=campaign_id).all()
    except Exception:
        companions = []

    from db.models import MajorCampaignInfo
    major_info_nodes = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign_id).all()

    clean_agent = agent_name.lower().strip()
    is_loremaster = clean_agent in ["loremaster", "lore", "gm_assistant"]

    # Determine recent session window for 5-session recency telescoping
    recent_log_texts: List[str] = []
    max_session_num = 0
    if session_logs:
        session_logs.sort(key=parse_session_sort_key)
        for sl in session_logs:
            s_num = parse_session_sort_key(sl)[0]
            if s_num < 999999 and s_num > max_session_num:
                max_session_num = s_num
        recent_5_logs = session_logs[-5:]
        recent_log_texts = [(sl.generated_recap or "") for sl in recent_5_logs if sl.generated_recap]

    memory_str = f"Campaign Name: {campaign.name}\n"
    memory_str += f"Active Ruleset: {campaign.active_ruleset}\n"
    memory_str += f"Party Level: {campaign.party_level}\n\n"

    # ==========================================
    # LAYER 1: CORE MEMORY (PERMANENT / STARRED)
    # ==========================================
    memory_str += "=== LAYER 1: CORE MEMORY (PERMANENT) ===\n"
    
    # 0. Major Campaign Information Nodes (exclude raw Campaign Document dumps from Layer 1; list titles only)
    if major_info_nodes:
        inline_nodes = [mi for mi in major_info_nodes if mi.category != "Campaign Document"]
        source_docs = [mi for mi in major_info_nodes if mi.category == "Campaign Document"]
        if inline_nodes:
            memory_str += "--- MAJOR CAMPAIGN INFORMATION (OVERHEAD SETTINGS) ---\n"
            for mi in inline_nodes:
                memory_str += f"- [{mi.category}] {mi.title}: {mi.content}\n"
            memory_str += "\n"
        if source_docs:
            doc_titles = ", ".join(d.title for d in source_docs)
            memory_str += f"--- STORED SOURCE DOCUMENTS (SEARCH VIA search_archived_lore OR scan_campaign_document) ---\n{doc_titles}\n\n"

    # 0b. World Map Geography & Verified Cartography
    if campaign.extracted_map_data:
        try:
            map_data = json.loads(campaign.extracted_map_data) if isinstance(campaign.extracted_map_data, str) else campaign.extracted_map_data
            if isinstance(map_data, dict) and any(map_data.values()):
                has_labels = any(map_data.get(k) for k in [
                    "map_notes", "regions_and_territories", "cities_and_settlements",
                    "geographical_features", "landmarks_and_poi"
                ])
                if has_labels:
                    memory_str += "--- WORLD MAP GEOGRAPHY & KNOWN LABELS (VERIFIED CARTOGRAPHY) ---\n"
                    if map_data.get("map_notes"):
                        memory_str += f"Overview: {str(map_data['map_notes']).strip()}\n"
                    if map_data.get("regions_and_territories"):
                        memory_str += f"Regions & Territories: {', '.join(str(r) for r in map_data['regions_and_territories'])}\n"
                    if map_data.get("cities_and_settlements"):
                        memory_str += f"Cities & Settlements: {', '.join(str(c) for c in map_data['cities_and_settlements'])}\n"
                    if map_data.get("geographical_features"):
                        memory_str += f"Geographical Features: {', '.join(str(g) for g in map_data['geographical_features'])}\n"
                    if map_data.get("landmarks_and_poi"):
                        memory_str += f"Landmarks & POIs: {', '.join(str(p) for p in map_data['landmarks_and_poi'])}\n"
                    memory_str += "\n"
        except Exception:
            pass

    # 1. Player Party Members
    memory_str += "--- PLAYER PARTY MEMBERS (ALWAYS ACTIVE) ---\n"
    if not players:
        memory_str += "(No characters currently in memory)\n"
    for p in players:
        discord_str = f" [Discord: {p.discord_handle}]" if p.discord_handle else ""
        race_str = f" | Race: {p.race}" if getattr(p, "race", None) else ""
        sub_str = f" ({p.subclasses})" if getattr(p, "subclasses", None) else ""
        memory_str += f"- Character: {p.character_name}{discord_str}{race_str} | Class/Level: {p.class_level}{sub_str} | Gold: {float(p.gold) if p.gold else 0.0} gp\n"
        if p.inventory and is_loremaster:
            items = [item.get("item", str(item)) if isinstance(item, dict) else str(item) for item in p.inventory]
            memory_str += f"  Inventory/Status: {', '.join(items)}\n"
    memory_str += "\n"

    # 2. Starred Entities, Companions & Locations (Major Story Elements)
    memory_str += "--- MAJOR STORY ELEMENTS (STARRED NPCs, COMPANIONS, LOCATIONS) ---\n"
    has_major = False
    
    for c in companions:
        if getattr(c, 'is_major', False):
            has_major = True
            memory_str += f"- [Companion] {c.name}:\n  {c.stat_sheet[:300] if c.stat_sheet else 'No stats'}\n"
            
    for sn in story_nodes:
        if getattr(sn, 'is_major', False):
            has_major = True
            memory_str += f"- [Location/Quest] {sn.name} | Region: {sn.region} | Status: {sn.status}\n"
            if sn.description:
                trimmed_desc = trim_chronological_notes(sn.description, max_notes=3)
                memory_str += f"  Details: {trimmed_desc}\n"
                
    for e in entities:
        if getattr(e, 'is_major', False):
            has_major = True
            cr_val = e.stat_block.get("cr", "1") if e.stat_block else "Unknown"
            e_type_label = "Monster" if infer_entity_type(e) == "monster" else "NPC"
            memory_str += f"- [{e_type_label}] {e.name} (CR {cr_val}) | Status: {e.status}\n"
            desc = getattr(e, 'description', None) or ""
            if desc:
                memory_str += f"  Appearance/Description: {trim_chronological_notes(desc, max_notes=3)}\n"
            if e.hidden_secrets:
                prefix = "  [GM Secret/Lore]: " if is_loremaster else "  Secrets/Lore: "
                memory_str += f"{prefix}{trim_chronological_notes(e.hidden_secrets, max_notes=3)}\n"
            if getattr(e, 'stat_block', None) and not is_loremaster:
                vtt_snippet = e.stat_block.get("vtt_markdown", "")
                if vtt_snippet:
                    memory_str += f"  Stats: {vtt_snippet[:300]}...\n"

    if not has_major:
        memory_str += "(No starred items)\n"
    memory_str += "\n"

    # ==========================================
    # LAYER 2: SHORT-TERM MEMORY (RECENT / ACTIVE)
    # ==========================================
    memory_str += "=== LAYER 2: SHORT-TERM MEMORY (RECENT & ACTIVE) ===\n"
    
    archived_locations_count = 0
    archived_assets_count = 0
    archived_entities_count = 0
    prepped_workbench_entities: List[Any] = []

    # 1. Unstarred Active Locations & Quests (5-session recency window) vs Party Assets (exempt from recency decay)
    active_locations: List[Any] = []
    active_party_assets: List[Any] = []

    for sn in story_nodes:
        if getattr(sn, 'is_major', False):
            continue
        is_asset = (sn.region or "").strip() == "Party Assets"
        if is_closed_status(sn.status):
            if is_asset:
                archived_assets_count += 1
            else:
                archived_locations_count += 1
            continue

        if is_asset:
            # Party Assets remain in Layer 2 until explicitly closed (Consumed, Sold, Lost, Destroyed)
            active_party_assets.append(sn)
        else:
            if is_record_recently_active(sn, sn.description or "", recent_log_texts, max_session_num, window=5):
                active_locations.append(sn)
            else:
                archived_locations_count += 1

    if active_locations:
        memory_str += "--- ACTIVE LOCATIONS & QUESTS (RECENT 5-SESSION WINDOW) ---\n"
        for sn in active_locations:
            trimmed_desc = trim_chronological_notes(sn.description or "", max_notes=3)
            memory_str += f"- {sn.name} ({sn.region} | Status: {sn.status}): {trimmed_desc}\n"
        memory_str += "\n"

    if active_party_assets:
        memory_str += "--- ACTIVE PARTY ASSETS & NOTABLE LOOT ---\n"
        for pa in active_party_assets:
            trimmed_desc = trim_chronological_notes(pa.description or "", max_notes=3)
            memory_str += f"- {pa.name} (Status: {pa.status}): {trimmed_desc}\n"
        memory_str += "\n"

    # 2. Unstarred Active NPCs & Encountered Creatures (5-session recency window)
    active_npcs: List[Any] = []
    for e in entities:
        if getattr(e, 'is_major', False):
            continue
        if is_workbench_entity(e):
            prepped_workbench_entities.append(e)
            continue
        if is_closed_status(e.status):
            archived_entities_count += 1
            continue

        combined_text = f"{getattr(e, 'description', '') or ''}\n{getattr(e, 'hidden_secrets', '') or ''}"
        if is_record_recently_active(e, combined_text, recent_log_texts, max_session_num, window=5):
            active_npcs.append(e)
        else:
            archived_entities_count += 1

    if active_npcs:
        memory_str += "--- ACTIVE NPCs & ENCOUNTERED CREATURES (RECENT 5-SESSION WINDOW) ---\n"
        for e in active_npcs:
            e_type = "Monster" if infer_entity_type(e) == "monster" else "NPC"
            desc = trim_chronological_notes(getattr(e, 'description', None) or "", max_notes=3)
            secrets = trim_chronological_notes(e.hidden_secrets or "", max_notes=3)
            desc_part = f" | Appearance: {desc}" if desc else ""
            notes_part = f" | Notes: {secrets}" if secrets else ""
            memory_str += f"- [{e_type}] {e.name} (Status: {e.status}){desc_part}{notes_part}\n"
        memory_str += "\n"

    # 3. Prepped Bestiary Workbench (Only shown to The Smith and The Artist, excluded from Loremaster narrative memory)
    if not is_loremaster and prepped_workbench_entities:
        memory_str += "--- PREPPED BESTIARY WORKBENCH (FORGED / UNPLAYED CREATURES) ---\n"
        for pe in prepped_workbench_entities:
            cr_val = pe.stat_block.get("cr", "1") if getattr(pe, 'stat_block', None) else "1"
            desc = trim_chronological_notes(getattr(pe, 'description', None) or "", max_notes=1)
            desc_part = f" — {desc[:160]}" if desc else ""
            memory_str += f"- [Prepped Monster] {pe.name} (CR {cr_val}){desc_part}\n"
        memory_str += "\n"

    if not is_loremaster:
        try:
            vtt_assets = db.query(VttAsset).filter_by(campaign_id=campaign_id).order_by(VttAsset.created_at.desc()).limit(20).all()
            if vtt_assets:
                memory_str += "--- SAVED VTT MAP OBJECTS, TRAPS & ASSETS ---\n"
                for va in vtt_assets:
                    cloud_state = "Cloud Synced" if (va.cloud_token_url or va.cloud_image_url) else "Local Only"
                    memory_str += f"- [{va.asset_type}] {va.name} ({cloud_state}): {va.description or 'No description'}\n"
                memory_str += "\n"
        except Exception:
            pass
            
    # Budgeted Session Recaps
    memory_str += "--- RECENT SESSION RECAPS ---\n"
    if session_logs:
        # Get the last few sessions, budget to ~15000 chars total
        recent_logs = list(session_logs[-5:])
        recent_logs.reverse() # Newest first to check budget
        
        recap_budget = 15000
        used_chars = 0
        accepted_logs = []
        for sl in recent_logs:
            r_text = sl.generated_recap or ""
            if used_chars + len(r_text) <= recap_budget:
                accepted_logs.append((sl.session_number, r_text))
                used_chars += len(r_text)
            else:
                remaining = recap_budget - used_chars
                if remaining > 200:
                    accepted_logs.append((sl.session_number, r_text[:remaining] + "... [TRUNCATED]"))
                break
                
        accepted_logs.reverse() # Chronological order
        for s_num, s_recap in accepted_logs:
            memory_str += f"[Session {s_num}]: {s_recap}\n\n"
    else:
        memory_str += "(No session recaps)\n\n"

    # ==========================================
    # LAYER 3: COLD ARCHIVE SUMMARY (ON-DEMAND)
    # ==========================================
    older_sessions_count = max(0, len(session_logs) - 5)
    memory_str += "=== LAYER 3: COLD ARCHIVE (RETRIEVABLE VIA search_archived_lore) ===\n"
    memory_str += (
        f"Archived Records Omitted from Active Prompt: {archived_entities_count} resolved/older NPCs & monsters, "
        f"{archived_locations_count} resolved/older locations, {archived_assets_count} expended/archived assets, "
        f"and {older_sessions_count} historical session recaps.\n\n"
    )

    # Hidden System Directives
    memory_str += "=== HIDDEN SYSTEM DIRECTIVES (BEHAVIORAL RULES) ===\n"
    if is_loremaster:
        memory_str += "SEARCH FIRST, HALLUCINATE NEVER: If the GM asks about a person, place, entity, or event that is NOT detailed in your active memory layers above, you MUST use the search_archived_lore tool to check the Layer 3 Archives before answering. Never guess.\n"
    memory_str += "APP SPECIFICATIONS & ARCHITECTURE: If the GM asks about GM Assistant's features, architecture, agent roles, memory tiers, attributions, or API key tiers (free vs. paid Gemini keys), use the get_app_info tool to provide official system specifications.\n"

    return memory_str
def _resolve_agent_display_name(agent_name: str) -> str:
    norm_agent = (agent_name or "").lower().strip()
    if norm_agent in ("the_smith", "smith"):
        return "The Smith"
    if norm_agent in ("the_artist", "artist"):
        return "The Artist"
    if norm_agent in ("loremaster", "gm_assistant", "the_loremaster"):
        return "The Loremaster"
    return "This AI agent"


_OFFLINE_LORE_STOPWORDS = frozenset({
    "what", "when", "where", "about", "there", "their", "these", "those",
    "campaign", "know", "knows", "whom", "does", "have", "with", "from",
    "into", "lore", "story", "session", "sessions", "happened", "recap",
    "recaps", "summary", "summaries", "notes", "actual", "history",
    "historical", "tell", "please", "give", "could", "would", "should",
    "they", "them", "this", "that", "here", "some", "more", "info",
    "information", "details", "character", "place", "location",
})


def _lookup_offline_campaign_lore(user_message: str, db: Session, campaign_id: str) -> str:
    """Searches local SQLite campaign memory (lore, NPCs, locations, PCs, session logs, map) without an API key."""
    msg = (user_message or "").lower().strip()
    if not msg:
        return ""

    keywords = [
        w for w in re.split(r"\W+", msg)
        if len(w) >= 4 and w not in _OFFLINE_LORE_STOPWORDS
    ]

    def _name_matches(label: Optional[str]) -> bool:
        if not label:
            return False
        low = label.lower().strip()
        if low and low in msg:
            return True
        tokens = [
            t for t in re.split(r"\W+", low)
            if len(t) >= 4 and t not in _OFFLINE_LORE_STOPWORDS
        ]
        return any(tok in keywords for tok in tokens)

    parts: List[str] = []

    overview_asked = any(
        phrase in msg
        for phrase in (
            "so far",
            "this campaign",
            "the campaign",
            "current campaign",
            "describe the",
            "describe this",
            "describe our",
            "about campaign",
            "story so far",
            "catch me up",
            "what happened",
            "whats happening",
            "what's happening",
            "recap",
            "summary",
            "summarize",
            "overview",
            "premise",
            "world",
            "setting",
            "faction",
            "arc",
            "status",
        )
    )
    party_asked = any(
        w in msg for w in ("party", "players", "player characters", "heroes", "companion", "companions", "who is in")
    )
    npcs_asked = any(
        w in msg for w in ("npc", "npcs", "monster", "monsters", "enemies", "villains", "threats", "bestiary")
    )
    locations_asked = any(
        w in msg for w in ("location", "locations", "places", "map", "region", "regions", "where are we")
    )

    major_nodes = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign_id).all()
    matched_major = [
        m for m in major_nodes
        if overview_asked
        or _name_matches(m.title)
        or (m.category and m.category.lower() in msg)
        or any(kw in (m.content or "").lower() for kw in keywords)
    ]
    if matched_major:
        lines = []
        for m in matched_major[:3]:
            snippet = (m.content or "").strip()
            if len(snippet) > 420:
                snippet = snippet[:417] + "..."
            lines.append(f"- **{m.title}** ({m.category or 'Lore'}): {snippet}")
        parts.append("**Core Campaign Lore:**\n" + "\n".join(lines))

    entities = db.query(Entity).filter_by(campaign_id=campaign_id).all()
    matched_entities = [e for e in entities if _name_matches(e.name)]
    if not matched_entities and (overview_asked or npcs_asked) and entities:
        limit = 2 if overview_asked and not npcs_asked else 4
        matched_entities = sorted(
            entities,
            key=lambda e: (not bool(e.is_major), (e.status or "").lower() == "defeated"),
        )[:limit]
    if matched_entities:
        lines = []
        for e in matched_entities[:4]:
            entry = f"- **{e.name}** (Status: {e.status})"
            if e.description:
                desc = e.description.strip()
                max_d = 140 if overview_asked and not npcs_asked else 220
                entry += f": {desc[:max_d]}{'...' if len(desc) > max_d else ''}"
            if e.hidden_secrets and not overview_asked:
                sec = e.hidden_secrets.strip()
                entry += f" *(GM Secrets: {sec[:180]}{'...' if len(sec) > 180 else ''})*"
            lines.append(entry)
        parts.append("**NPCs & Entities:**\n" + "\n".join(lines))

    story_nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).all()
    matched_nodes = [
        sn for sn in story_nodes
        if _name_matches(sn.name) or _name_matches(sn.region)
    ]
    if not matched_nodes and (overview_asked or locations_asked) and story_nodes:
        non_asset_nodes = [sn for sn in story_nodes if sn.region != "Party Assets"] or story_nodes
        limit = 2 if overview_asked and not locations_asked else 4
        matched_nodes = sorted(non_asset_nodes, key=lambda sn: not bool(sn.is_major))[:limit]
    if matched_nodes:
        lines = []
        for sn in matched_nodes[:4]:
            entry = f"- **{sn.name}** (Region: {sn.region or 'Unknown'}, Status: {sn.status or 'Active'})"
            if sn.description:
                desc = sn.description.strip()
                max_d = 140 if overview_asked and not locations_asked else 220
                entry += f": {desc[:max_d]}{'...' if len(desc) > max_d else ''}"
            if sn.active_threats:
                threats = [t.get("threat", str(t)) if isinstance(t, dict) else str(t) for t in sn.active_threats]
                entry += f" Active threats: {', '.join(threats)}."
            lines.append(entry)
        parts.append("**Locations & Nodes:**\n" + "\n".join(lines))

    players = db.query(Player).filter_by(campaign_id=campaign_id).all()
    companions = db.query(Companion).filter_by(campaign_id=campaign_id).all()
    matched_players = [p for p in players if _name_matches(p.character_name)]
    if not matched_players and (overview_asked or party_asked) and players:
        matched_players = players[:6]
    if matched_players:
        lines = []
        for p in matched_players[:6]:
            inv_items = [
                item.get("item", str(item)) if isinstance(item, dict) else str(item)
                for item in (p.inventory or [])
            ]
            lines.append(
                f"- **{p.character_name}** ({p.class_level}, {p.gold} gp): "
                f"Inventory: {', '.join(inv_items[:5]) if inv_items else 'None'}."
            )
        if overview_asked or party_asked:
            for comp in companions[:3]:
                lines.append(f"- **{comp.name}** *(Companion)*: {(comp.stat_sheet or '')[:140]}")
        parts.append("**Party Roster:**\n" + "\n".join(lines))

    session_logs = (
        db.query(SessionLog)
        .filter_by(campaign_id=campaign_id)
        .order_by(SessionLog.created_at.desc())
        .all()
    )
    matched_logs: List[Any] = []
    sess_match = re.search(r"session\s*(\d+)", msg)
    if sess_match:
        sess_num = sess_match.group(1)
        matched_logs = [
            sl for sl in session_logs
            if str(sl.session_number) == sess_num or sess_num in str(sl.session_number)
        ]
    if not matched_logs and keywords:
        for sl in session_logs:
            recap_low = (sl.generated_recap or "").lower()
            if any(kw in recap_low for kw in keywords):
                matched_logs.append(sl)
    if not matched_logs and overview_asked and session_logs:
        matched_logs = session_logs[:2]
    if matched_logs:
        lines = []
        for sl in matched_logs[:3]:
            recap = (sl.generated_recap or "").strip()
            if len(recap) > 420:
                recap = recap[:417] + "..."
            lines.append(f"- **Session {sl.session_number}:** {recap}")
        parts.append("**Session Recaps:**\n" + "\n".join(lines))

    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if campaign and campaign.extracted_map_data and (keywords or locations_asked):
        try:
            map_json = json.loads(campaign.extracted_map_data)
            if isinstance(map_json, dict):
                map_hits: List[str] = []
                for key, val in map_json.items():
                    items = val if isinstance(val, list) else ([val] if isinstance(val, str) else [])
                    for item in items:
                        s_item = str(item).strip()
                        if s_item and (locations_asked or any(kw in s_item.lower() for kw in keywords)):
                            map_hits.append(s_item)
                if map_hits:
                    parts.append("**World Map:** " + ", ".join(dict.fromkeys(map_hits))[:300])
        except Exception:
            pass

    if not parts:
        return ""
    combined = "\n\n".join(parts)
    if len(combined) > 2800:
        kept_lines: List[str] = []
        total_len = 0
        for line in combined.splitlines():
            if total_len + len(line) + 1 > 2760 and kept_lines:
                break
            kept_lines.append(line)
            total_len += len(line) + 1
        while kept_lines and kept_lines[-1].rstrip().endswith(":**"):
            kept_lines.pop()
        combined = "\n".join(kept_lines).rstrip() + "\n...*(truncated)*"
    return combined


def get_fallback_response(
    agent_name: str,
    user_message: str,
    campaign_name: str,
    db: Session,
    campaign_id: str,
    offline_reason: str = "no_key",
    db_manager: Optional[Any] = None,
    error_details: Optional[str] = None,
) -> str:
    """Offline dynamic chatbot response generator with explicit API key setup guidance."""
    norm_agent = (agent_name or "").lower().strip()
    display_agent = _resolve_agent_display_name(agent_name)

    if offline_reason == "no_key":
        notice = (
            f"🔌 **Offline Mode — {display_agent} is currently inactive because no Gemini API key is attached to this campaign.**\n\n"
            "**How to activate your AI agents (free, takes ~1 minute):**\n"
            "1. Create a free Gemini API key at [Google AI Studio](https://aistudio.google.com/apikey) *(no credit card required for text chat, rules lookup, recaps, and prep)*.\n"
            "2. Open the **🧠 Campaign Memory & Settings** tab at the top, then click **⚙️ Settings & Directives**.\n"
            "3. Under **Gemini API Status**, either choose an existing saved key from the dropdown, or give your new key a label (e.g. `Free Tier`), paste it in, and click **Save & Attach**.\n\n"
            "*(Keys stay encrypted in your local OS Keyring and are never auto-applied to new campaigns, so you always control which campaign uses a free or paid key.)*"
        )
        if norm_agent in ("the_smith", "smith") and db_manager is not None:
            try:
                rule_out = db_manager.lookup_rule(user_message)
                if isinstance(rule_out, str) and "OFFICIAL RULE REFERENCE" in rule_out:
                    notice += f"\n\n---\n📖 **Offline Rules Reference (Found Locally):**\n{rule_out[:1800]}"
            except Exception:
                pass
        elif norm_agent in ("loremaster", "gm_assistant"):
            try:
                lore_out = _lookup_offline_campaign_lore(user_message, db, campaign_id)
                if lore_out:
                    notice += f"\n\n---\n📜 **Offline Campaign Lore (Found Locally):**\n{lore_out}"
            except Exception:
                pass
        return notice

    body = _generate_offline_heuristics(agent_name, user_message, campaign_name, db, campaign_id)
    if offline_reason == "api_error":
        err_lower = (error_details or "").lower()
        if any(
            k in err_lower
            for k in (
                "401",
                "403",
                "api_key_invalid",
                "api key not valid",
                "invalid api key",
                "permission_denied",
                "unauthenticated",
            )
        ):
            banner = (
                f"⚠️ **Gemini API Key Rejected — {display_agent} could not authenticate.**\n"
                "Your active key appears invalid, expired, or revoked. Generate or re-copy a valid key at "
                "[Google AI Studio](https://aistudio.google.com/app/apikey), then update it in "
                "**🧠 Campaign Memory & Settings → ⚙️ Settings & Directives → Gemini API Status**."
            )
        elif any(
            k in err_lower
            for k in (
                "404",
                "not_found",
                "no longer available",
                "is not found for api version",
                "deprecated",
            )
        ):
            banner = (
                f"⚠️ **Gemini Model Unavailable — {display_agent} could not find an active model.**\n"
                "Google may have retired the default model ID (automatic fallback and live model discovery also failed). "
                "Check **ℹ️ About → Check for Updates** or verify your internet connection and try again."
            )
        elif any(
            k in err_lower
            for k in (
                "503",
                "unavailable",
                "overloaded",
                "high demand",
                "timeout",
                "timed out",
                "connection",
                "dns",
                "nameresolution",
            )
        ):
            banner = (
                f"⚠️ **Temporary Gemini Service / Network Error — {display_agent} could not reach Google.**\n"
                "Google's servers appear temporarily overloaded or your internet connection dropped. "
                "Wait a moment and try again."
            )
        else:
            banner = (
                f"⚠️ **Gemini API Request Failed — {display_agent} could not reach Gemini.**\n"
                "Please verify your active key in **🧠 Campaign Memory & Settings → ⚙️ Settings & Directives → Gemini API Status** "
                "(or check recent logs via **🐞 Report Bug / Feedback**)."
            )
        return f"{banner}\n\n{body}"
    return body


def _generate_offline_heuristics(agent_name: str, user_message: str, campaign_name: str, db: Session, campaign_id: str) -> str:
    """Fallback offline response body based on agent role and database campaign state."""
    msg = user_message.lower()
    
    # Query database records
    players = db.query(Player).filter_by(campaign_id=campaign_id).all()
    entities = db.query(Entity).filter_by(campaign_id=campaign_id).all()
    story_nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).all()
    session_logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).order_by(SessionLog.created_at.desc()).all()

    # Dynamic Matching Logic: Pleasantries & Acknowledgments
    clean_msg = re.sub(r'[^\w\s]', '', msg).strip()
    words = clean_msg.split()

    # Dynamic Matching Logic: App info / specifications / about
    app_query_triggers = ["about app", "about this app", "about the app", "app architecture", "system specs", "app specs", "about gm assistant", "who made you", "what model", "how do you work", "about information"]
    if any(trigger in clean_msg for trigger in app_query_triggers):
        return (
            "**GM Assistant** is a system-agnostic AI campaign manager and tabletop preparation dashboard featuring tri-agent orchestration:\n"
            "- **The Loremaster:** The Loremaster's Tools suite includes narrative memory, audio/Whisper session recaps, historical archives, and dynamic session prep scratchpads.\n"
            "- **The Smith:** The Smith's Tools suite provides combat encounter balancing, monster stat block forge, RAW/RAI rules lookup, and VTT exports.\n"
            "- **The Artist:** The Artist's Tools suite visualizes character portraits, VTT battle tokens, map objects, traps, and battle map plates via Google Gemini Nano Banana 2.1 (requires a billing-enabled Gemini API key; concept drafting and manual uploads work free).\n\n"
            "Key features include Telescoping 3-Tier Memory, low-resource Craig multi-track Whisper audio ingestion, and Catch-Up Wizard onboarding."
        )
    
    is_pleasantry = False
    pleasantry_triggers = ["thanks", "thank", "perfect", "awesome", "great", "cool", "sounds good", "nice", "looks good", "looks great", "got it", "understood", "appreciated", "cheers", "good job", "well done", "ok", "okay"]
    
    # If the message is short (under 8 words), doesn't ask a question ('?' not in msg), and contains pleasantry words
    if len(words) <= 8 and "?" not in user_message:
        if any(trigger in clean_msg for trigger in pleasantry_triggers):
            is_pleasantry = True
            
    if is_pleasantry:
        if agent_name in ["the_smith", "smith"]:
            return "You're very welcome! Let me know whenever you need more stat blocks tuned, monsters scaled, or combat mechanics balanced."
        elif agent_name in ["loremaster", "gm_assistant"]:
            return "You're welcome! Let me know if you want to explore more lore, review past sessions, or plot upcoming story arcs."
        elif agent_name in ["the_artist", "artist"]:
            return "Glad you like it! Let me know when you'd like to draft more concept art, character portraits, or battlemaps."
        else:
            return "You're very welcome! How else can I assist with your campaign?"

    matched_players = [p for p in players if p.character_name.lower() in msg]
    matched_entities = [e for e in entities if e.name.lower() in msg]
    matched_nodes = [sn for sn in story_nodes if sn.name.lower() in msg or (sn.region and sn.region.lower() in msg)]
    
    matched_logs = []
    session_match = re.search(r'session\s*(\d+)', msg)
    if session_match:
        sess_num = session_match.group(1)
        for sl in session_logs:
            if str(sl.session_number) == sess_num or sess_num in str(sl.session_number):
                matched_logs.append(sl)
    
    if not matched_logs and len(msg) > 3:
        keywords = [w for w in re.split(r'\W+', msg) if len(w) > 3 and w not in ["what", "when", "where", "about", "there", "their", "campaign", "know", "knows", "who", "whom", "does", "have", "with", "lore", "story", "session", "sessions", "happened", "recap", "recaps", "summary", "summaries", "notes", "log", "logs", "actual", "history", "historical"]]
        for sl in session_logs:
            for kw in keywords:
                if kw in sl.generated_recap.lower():
                    matched_logs.append(sl)
                    break

    if agent_name in ["loremaster", "gm_assistant"]:
        response_parts = []
        
        # 1. Answer about matched entities
        if matched_entities:
            for e in matched_entities:
                desc = f"Regarding {e.name}: This NPC/Entity has status '{e.status}' in the campaign."
                if e.hidden_secrets:
                    desc += f" Under GM secrets: {e.hidden_secrets}."
                response_parts.append(desc)
                
        # 2. Answer about matched locations
        if matched_nodes:
            for sn in matched_nodes:
                desc = f"Regarding {sn.name} (Region: {sn.region or 'Unknown'}): It is currently '{sn.status or 'Active'}'. Description: {sn.description or 'No details recorded.'}"
                if sn.active_threats:
                    threats = [t.get("threat", str(t)) if isinstance(t, dict) else str(t) for t in sn.active_threats]
                    desc += f" Active threats observed: {', '.join(threats)}."
                response_parts.append(desc)

        # 3. Answer about matched players
        if matched_players:
            for p in matched_players:
                inv_items = [item.get("item", str(item)) if isinstance(item, dict) else str(item) for item in p.inventory]
                desc = f"For {p.character_name}: A {p.class_level} character holding {p.gold} gp. Inventory: {', '.join(inv_items) if inv_items else 'None'}."
                response_parts.append(desc)

        # 4. Answer about matched session logs
        if matched_logs:
            response_parts.append("From historical session logs, I found these relevant summaries:")
            for sl in matched_logs[:3]:
                response_parts.append(f"- Session {sl.session_number}: {sl.generated_recap}")

        # 5. Default fallback if no specific match
        if not response_parts:
            summary = f"Hello GM! I am the Loremaster for '{campaign_name}'. "
            if session_logs:
                summary += f"I have {len(session_logs)} session logs recorded in my memory. "
                latest = session_logs[0]
                summary += f"Our most recent recorded session is Session {latest.session_number}: \"{latest.generated_recap[:250]}...\" "
            else:
                summary += "I have no session recaps recorded in my memory yet. "
                
            if story_nodes:
                loc_names = [sn.name for sn in story_nodes]
                summary += f"Active campaign locations: {', '.join(loc_names[:4])}. "
            if entities:
                ent_names = [e.name for e in entities]
                summary += f"NPCs and threats: {', '.join(ent_names[:4])}. "
                
            summary += "Ask me any questions about the story arcs, NPCs, locations, or past sessions, and I will search the campaign records!"
            response_parts.append(summary)
            
        return "\n\n".join(response_parts)

    elif agent_name in ["the_smith", "smith"]:
        response_parts = []
        
        # 1. Match entities (Monsters / NPCs stats)
        if matched_entities:
            for e in matched_entities:
                desc = f"Mechanical analysis for {e.name}: Status is '{e.status}'."
                if e.stat_block:
                    sb_text = str(e.stat_block)
                    desc += f" Stat block details: {sb_text}"
                response_parts.append(desc)
                
        # 2. Match players (Combat stats / inventories)
        if matched_players:
            for p in matched_players:
                inv_items = []
                active_status = []
                for item in p.inventory:
                    if isinstance(item, dict):
                        if "item" in item:
                            inv_items.append(item["item"])
                        if "active_state" in item:
                            active_status.append(item["active_state"])
                    else:
                        inv_items.append(str(item))
                desc = f"Combat record for {p.character_name} ({p.class_level}): Gold: {p.gold} gp."
                if inv_items:
                    desc += f" Items: {', '.join(inv_items)}."
                if active_status:
                    desc += f" Active combat status/effects: {', '.join(active_status)}."
                response_parts.append(desc)
                
        # 3. Default fallback if no specific match
        if not response_parts:
            summary = f"I am The Smith. I maintain the combat systems and rules validation. "
            campaign = db.query(Campaign).filter_by(id=campaign_id).first()
            if campaign:
                summary += f"We are playing under '{campaign.active_ruleset}' rules at average Party Level: {campaign.party_level}. "
            
            if players:
                p_names = [f"{p.character_name} ({p.class_level})" for p in players]
                summary += f"Current party members: {', '.join(p_names)}. "
            if entities:
                scaled_monsters = [e.name for e in entities if e.stat_block]
                if scaled_monsters:
                    summary += f"Scaled database monsters: {', '.join(scaled_monsters[:4])}. "
            summary += "Ask me about rules scaling, player gear, or monster stats and CRs!"
            response_parts.append(summary)
            
        return "\n\n".join(response_parts)

    elif agent_name in ["the_artist", "artist"]:
        response_parts = []
        
        # 1. Match entities (monsters/NPCs to design tokens for)
        if matched_entities:
            for e in matched_entities:
                response_parts.append(
                    f"Visual Concept for {e.name}: I suggest a close-up character portrait matching status '{e.status}'. "
                    f"Recommended prompt: 'Dark fantasy gritty oil-painting style close-up portrait of {e.name}, showing dramatic lighting and atmospheric smoke.'"
                )
                
        # 2. Match locations (to design battlemaps for)
        if matched_nodes:
            for sn in matched_nodes:
                response_parts.append(
                    f"Visual Concept for {sn.name} (Region: {sn.region or 'Unknown'}): "
                    f"Recommended battlemap prompt: 'Top-down digital rendering grid battlemap of {sn.name}, showing {sn.description or 'the location details'} with atmospheric mist and dynamic lighting.'"
                )
                
        # 3. Default fallback if no specific match
        if not response_parts:
            summary = f"Greetings GM. I am The Artist. I create token concepts and battlemap suggestions. "
            if story_nodes:
                summary += f"I can sketch environments like {', '.join([sn.name for sn in story_nodes[:2]])}. "
            if entities:
                summary += f"Or design portraits for NPCs like {', '.join([e.name for e in entities[:2]])}. "
            summary += "Describe the creature or room you want to visualize, and I will draft prompts for you!"
            response_parts.append(summary)
            
        return "\n\n".join(response_parts)

    else:
        return f"Greetings GM. I am {agent_name}. How can I assist you with your campaign today?"

@router.get("/{campaign_id}/{agent_name}", response_model=List[ChatMessageResponse])
def get_chat_history(campaign_id: str, agent_name: str, db: Session = Depends(get_db)):
    """Retrieves conversation history for a specific agent and campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    messages = db.query(ChatMessage).filter_by(campaign_id=campaign_id, agent_name=agent_name).order_by(ChatMessage.created_at.asc()).all()
    
    msg_ids = [m.id for m in messages]
    all_proposals = db.query(PendingMemoryProposal).filter(
        PendingMemoryProposal.campaign_id == campaign_id,
        PendingMemoryProposal.chat_message_id.in_(msg_ids)
    ).order_by(PendingMemoryProposal.created_at.asc()).all() if msg_ids else []

    proposals_by_msg = {}
    for p in all_proposals:
        m_id = str(p.chat_message_id)
        if m_id not in proposals_by_msg:
            proposals_by_msg[m_id] = []
        proposals_by_msg[m_id].append({
            "id": str(p.id),
            "target_section": p.target_section,
            "target_name": p.target_name,
            "action": p.action,
            "proposed_content": p.proposed_content,
            "summary": p.summary,
            "status": p.status,
            "created_at": p.created_at.isoformat() if p.created_at else None
        })

    return [
        {
            "id": str(m.id),
            "sender": m.sender,
            "content": m.content,
            "created_at": m.created_at.isoformat(),
            "proposals": proposals_by_msg.get(str(m.id))
        }
        for m in messages
    ]

def try_split_sessions(campaign_id: str, message: str, db: Session) -> Optional[str]:
    msg = message.lower()
    
    # Check if this is an explicit split command containing 'session' and a split keyword
    is_split_cmd = any(k in msg for k in ["split", "separate", "seperat", "divide", "parser"]) and "session" in msg
    if not is_split_cmd:
        return None
    
    # Check if user specified a divider
    specified_divider = None
    spec_match = re.search(r'(?:separated by|divider is|separator is)\s*[:=]?\s*([^\s\n\r]+)', msg)
    if spec_match:
        cand = spec_match.group(1).strip().strip("'\"")
        stopwords = {"all", "the", "and", "for", "with", "from", "in", "to", "a", "an", "of", "is", "by", "or", "your", "my"}
        if cand.lower() not in stopwords and (len(cand) >= 3 or not cand.isalpha()):
            specified_divider = cand
    else:
        # If user specifies a sequence of divider symbols
        symbol_match = re.search(r'([~=\-*#_]{3,})', message)
        if symbol_match:
            specified_divider = symbol_match.group(1)
            
    logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).all()
    if not logs:
        return None
        
    # Find target log
    target_log = None
    divider_pattern = r'(~{15,}|-{15,}|={15,}|\*{15,}|\r?\n\r?\n---+\r?\n\r?\n)'
    for log in logs:
        if re.search(divider_pattern, log.generated_recap) or (specified_divider and specified_divider in log.generated_recap and len(specified_divider) >= 3):
            target_log = log
            break
            
    if not target_log:
        for log in logs:
            if "-" in log.session_number or "," in log.session_number:
                target_log = log
                break
                
    if not target_log:
        return None
        
    content = target_log.generated_recap
    parts = []
    
    # Use specified divider if provided
    if specified_divider and specified_divider in content:
        if specified_divider.isalnum():
            parts = [p.strip() for p in re.split(rf'(?i)\b{re.escape(specified_divider)}\b', content) if p.strip()]
        else:
            parts = [p.strip() for p in content.split(specified_divider) if p.strip()]
        divider_used = specified_divider
    else:
        # Auto-detect common dividers
        dividers_found = re.findall(divider_pattern, content)
        if dividers_found:
            divider_used = dividers_found[0]
            parts = [p.strip() for p in content.split(divider_used) if p.strip()]
        else:
            parts = [p.strip() for p in re.split(r'\n\s*[-~=*#]{3,}\s*\n', content) if p.strip()]
            divider_used = "auto-detected line dividers"
            
    if len(parts) <= 1:
        # If the user asked to split, but we couldn't find a divider and they didn't specify one, ask them!
        if is_split_cmd and not specified_divider:
            return (
                f"I found the combined session log '{target_log.session_number}', but I couldn't automatically detect the dividers. "
                "How are the sessions separated in the text? Please reply with the character sequence used to separate them "
                "(e.g., 'separated by ~~~~~~~~~~', 'separated by ---', or 'separated by double newlines')."
            )
        return None
        
    is_reverse = "reverse" in msg or "latest first" in msg or "-" in target_log.session_number
    
    db.delete(target_log)
    db.flush()
    
    N = len(parts)
    
    for idx, part in enumerate(parts):
        header_match = re.search(r'(?:Session|Sess\.?)\s*#?(\d+)', part[:150], re.IGNORECASE)
        if header_match:
            sess_num = header_match.group(1)
        else:
            if is_reverse:
                sess_num = str(N - idx)
            else:
                sess_num = str(idx + 1)
            
        new_log = SessionLog(
            campaign_id=campaign_id,
            session_number=sess_num,
            generated_recap=part,
            detected_intent={}
        )
        db.add(new_log)
        
    db.commit()
    
    return (
        f"I have successfully parsed and split the combined session log '{target_log.session_number}' using divider '{divider_used}' "
        f"into {N} individual session recaps (Session 1 through Session {N}) and updated the campaign database memory. "
        "The original combined entry has been deleted."
    )


def try_show_directive(campaign_id: str, agent_name: str, message: str, db: Session) -> Optional[str]:
    msg = message.lower()
    # Check if they are asking to view/read/show a directive/prompt
    if "directive" not in msg and "system prompt" not in msg and "system instruction" not in msg:
        return None
        
    if not (any(k in msg for k in ["what is", "show", "get", "display", "view", "read", "print"])):
        return None
        
    target_agent = agent_name
    if "gm_assistant" in msg or "loremaster" in msg:
        target_agent = "the_loremaster"
    elif "smith" in msg:
        target_agent = "the_smith"
    elif "artist" in msg:
        target_agent = "the_artist"
        
    directive = db.query(AgentDirective).filter_by(campaign_id=campaign_id, agent_name=target_agent).first()
    clean_name = target_agent.replace("_", " ").title()
    if not clean_name.startswith("The "):
        clean_name = f"The {clean_name}"

    if directive:
        return f"Here is the active system directive for {clean_name}:\n\n```\n{directive.system_prompt}\n```"
    
    return f"I couldn't find a prompt directive for {clean_name} in my memory database."


def try_update_directive(campaign_id: str, agent_name: str, message: str, db: Session) -> Optional[Any]:
    msg = message.lower().strip()
    
    # 1. Check for explicit User Confirmation ("Approve Directive")
    is_approval = any(k in msg for k in ["approve directive", "approve & save directive", "confirm directive", "save directive", "yes approve directive"])
    if is_approval:
        from services.prompt_compiler import normalize_agent_name, compile_agent_system_prompt
        norm_agent = normalize_agent_name(agent_name)
        formatted_agent = "The Smith" if norm_agent == "the_smith" else ("The Artist" if norm_agent == "the_artist" else "The Loremaster")
        
        # Find the recent agent message containing the proposed directive text
        candidate_msgs = db.query(ChatMessage).filter_by(campaign_id=campaign_id, agent_name=agent_name, sender="agent").order_by(ChatMessage.created_at.desc()).limit(3).all()
        extracted_text = None
        target_badge = None
        matched_msg = None

        existing_badges = db.query(DirectiveBadge).filter(
            DirectiveBadge.campaign_id == campaign_id,
            DirectiveBadge.agent_name == norm_agent
        ).all()

        for cand_msg in candidate_msgs:
            last_text = cand_msg.content or ""
            if "could not find a pending directive" in last_text.lower():
                continue

            prev_user_msg = db.query(ChatMessage).filter_by(
                campaign_id=campaign_id,
                agent_name=agent_name,
                sender="user"
            ).filter(ChatMessage.created_at < cand_msg.created_at).order_by(ChatMessage.created_at.desc()).first()
            user_context_text = prev_user_msg.content if prev_user_msg else ""
            
            for b in existing_badges:
                b_title_lower = b.title.lower()
                if b_title_lower in last_text.lower() or b_title_lower in user_context_text.lower():
                    target_badge = b
                    break

            # Strategy A: Directive header with quoted multi-line content
            q_header_match = re.search(r'(?:proposed directive|directive)[\s\S]*?[:\n]\s*["“]([\s\S]+?)["”](?:\s*(?:Please confirm|Would you like|Do you confirm|$))', last_text, re.IGNORECASE)
            if q_header_match:
                extracted_text = q_header_match.group(1).strip()
            
            # Strategy B: Multi-line blockquotes starting with >
            if not extracted_text and ">" in last_text:
                bq_lines = []
                for line in last_text.split('\n'):
                    s = line.strip()
                    if s.startswith('>'):
                        bq_lines.append(s.lstrip('>').strip())
                if bq_lines:
                    extracted_text = "\n".join(bq_lines).strip().strip('*"`')

            # Strategy C: Fenced code block (```markdown ... ``` or ``` ... ```)
            if not extracted_text and "```" in last_text:
                cb_match = re.search(r'```(?:markdown)?\s*\n([\s\S]+?)\n```', last_text)
                if cb_match:
                    extracted_text = cb_match.group(1).strip()

            # Strategy D: Any large quoted chunk
            if not extracted_text:
                q_match = re.search(r'["“]([\s\S]+?)["”]', last_text)
                if q_match and len(q_match.group(1).strip()) > 15:
                    extracted_text = q_match.group(1).strip()

            # Strategy E: Fallback single-line regex
            if not extracted_text:
                s_match = re.search(r'>\s*\*?"([^"\n]+)"\*?', last_text)
                if not s_match:
                    s_match = re.search(r'>\s*([^\n]+)', last_text)
                if s_match:
                    extracted_text = s_match.group(1).strip().strip("*\"'")

            if extracted_text:
                matched_msg = cand_msg
                break

        if extracted_text:
            # Clean enclosing backticks if whole text is fenced
            if extracted_text.startswith("```markdown") and extracted_text.endswith("```"):
                extracted_text = extracted_text[11:-3].strip()
            elif extracted_text.startswith("```") and extracted_text.endswith("```"):
                extracted_text = extracted_text[3:-3].strip()

            if target_badge:
                target_badge.content = extracted_text
                target_badge.is_active = True
                db.commit()
                compile_agent_system_prompt(campaign_id, norm_agent, db)
                try:
                    from routes.campaigns import sync_campaign_to_disk
                    sync_campaign_to_disk(campaign_id, db)
                except Exception as sync_err:
                    print(f"Disk sync error on directive approval: {sync_err}")

                return (
                    f"✅ **Directive Approved and Saved!**\n\n"
                    f"The preset directive **\"{target_badge.title}\"** for {formatted_agent} has been updated and activated:\n\n"
                    f"```markdown\n{extracted_text}\n```\n\n"
                    f"This rule is now active in Campaign Memory and immediately applied to all {formatted_agent} workflows.",
                    None
                )
            else:
                directive = db.query(AgentDirective).filter_by(campaign_id=campaign_id, agent_name=norm_agent).first()
                existing_prompt = directive.system_prompt if directive else ""
                
                if existing_prompt and extracted_text.lower() in existing_prompt.lower():
                    return (f"That instruction is already active in the system directive for {formatted_agent}.", None)
                    
                if existing_prompt:
                    separator = "\n- " if ("-" in existing_prompt or "*" in existing_prompt) else "\n"
                    if separator == "\n- " and not extracted_text.startswith("-") and not extracted_text.startswith("*"):
                        new_prompt = f"{existing_prompt}{separator}{extracted_text}"
                    else:
                        new_prompt = f"{existing_prompt}\n{extracted_text}"
                else:
                    new_prompt = extracted_text
                    
                if not directive:
                    directive = AgentDirective(
                        campaign_id=campaign_id,
                        agent_name=norm_agent,
                        system_prompt=new_prompt
                    )
                    db.add(directive)
                else:
                    directive.system_prompt = new_prompt
                    
                db.commit()
                compile_agent_system_prompt(campaign_id, norm_agent, db)
                try:
                    from routes.campaigns import sync_campaign_to_disk
                    sync_campaign_to_disk(campaign_id, db)
                except Exception as sync_err:
                    print(f"Disk sync error on directive approval: {sync_err}")
                    
                return (
                    f"✅ **Directive Approved and Saved!**\n\n"
                    f"The following instruction has been added to the active directives for {formatted_agent}:\n\n"
                    f"> *\"{extracted_text}\"*\n\n"
                    f"This rule is now active in Campaign Memory and visible in the Agent Directives UI window.",
                    None
                )
                
        return ("Could not find a pending directive proposal to approve. Please re-state the rule you would like to add.", None)

    # 2. Check for Cancellation ("Cancel Directive")
    is_cancellation = any(k in msg for k in ["cancel directive", "decline directive", "do not save directive"])
    if is_cancellation:
        return ("Directive proposal cancelled. No changes were saved to campaign memory.", None)

    # 3. Check for Directive Proposal Triggers
    words = set(re.findall(r'\b\w+\b', msg))
    
    # Prevent conversational lore talk, refinement, or questions from triggering meta directives
    has_lore_words = any(k in words for k in ["memory", "blurb", "proposal", "session", "recap", "addition", "npc", "companion", "character", "callie", "artur", "location", "she", "he", "they", "we", "party"])
    has_directive_noun = any(k in words for k in ["directive", "system prompt", "instruction", "rule"])
    if has_lore_words and not has_directive_noun:
        return None

    has_verb = any(k in words for k in ["add", "update", "change", "set", "modify", "alter", "rewrite", "ensure", "include", "make", "use", "stop", "never", "always"])
    has_noun = any(k in words for k in ["directive", "prompt", "instruction", "rule"])
    is_always_rule = (
        bool(re.match(r'^\s*(?:always|never)\s+\w+', msg))
        or any(k in msg for k in ["going forward", "from now on", "in the future", "henceforth", "from this point"])
    )
    
    # Require at least one action phrase/trigger
    if not (has_verb and has_noun) and not is_always_rule:
        return None
        
    # Skip if user is just viewing/reading directives
    if any(k in msg for k in ["what is", "show", "get", "display", "view", "read", "print"]) and not any(k in words for k in ["update", "change", "set", "modify", "alter", "rewrite", "add"]):
        return None
        
    from services.prompt_compiler import normalize_agent_name
    target_agent = normalize_agent_name(agent_name)
    if "smith" in words or "the_smith" in words:
        target_agent = "the_smith"
    elif "artist" in words or "the_artist" in words:
        target_agent = "the_artist"
    elif "lore" in words or "loremaster" in words or "gm_assistant" in words:
        target_agent = "loremaster"
        
    # Extract the rule text
    extracted_text = None
    pattern_to = r'(?:add|update|change|set|modify|alter|rewrite)\s+(?:a\s+)?(?:new\s+)?(?:directive|system prompt|prompt|system instruction|rule)\s+(?:to\s*)?:?\s*(.*)'
    match_to = re.search(pattern_to, message, re.DOTALL | re.IGNORECASE)
    if match_to:
        extracted_text = match_to.group(1).strip()
        
    if not extracted_text:
        content_match = re.search(r'(?:to|as|prompt|directive|rule)\s*:\s*(.*)', message, re.DOTALL | re.IGNORECASE)
        if content_match:
            extracted_text = content_match.group(1).strip()
            
    if not extracted_text and is_always_rule:
        extracted_text = message.strip()
        
    if not extracted_text:
        return None
        
    # Clean up triggers from the beginning of extracted_text for clean presentation
    clean_text = extracted_text.strip().strip("'\"")
    clean_text = re.sub(r'^(?:from now on|going forward|in the future|henceforth|always|never|add directive to \w+|add directive:)\s*,?\s*', '', clean_text, flags=re.IGNORECASE).strip()
    if clean_text:
        clean_text = clean_text[0].upper() + clean_text[1:]
    else:
        clean_text = extracted_text
        
    formatted_agent = "The Smith" if target_agent == "the_smith" else ("The Artist" if target_agent == "the_artist" else "The Loremaster")
    proposal_msg = (
        f"📝 **Proposed Directive Update for {formatted_agent}:**\n\n"
        f"> *\"{clean_text}\"*\n\n"
        f"Would you like to save this as a permanent system directive in Campaign Memory?"
    )
    
    return (proposal_msg, ["Approve Directive", "Cancel Directive"])

def try_approve_memory(campaign_id: str, message: str, db: Session) -> Optional[tuple]:
    msg = message.lower().strip()
    
    # Check for approval intent
    approval_phrases = [
        "approve memory", "approve proposal", "approve proposals", "approve update", 
        "approve & save", "approve and save", "approve all", "confirm memory", "save to memory",
        "save to campaign memory", "approved", "looks good, save it", "yes approve", "approve"
    ]
    is_exact_approve = msg in ["approve", "approved", "yes", "confirm", "approve all", "approve memory"]
    if any(k in msg for k in approval_phrases) or is_exact_approve:
        pending = db.query(PendingMemoryProposal).filter_by(
            campaign_id=campaign_id,
            status="pending"
        ).order_by(PendingMemoryProposal.created_at.asc()).all()
        
        if not pending:
            if "memory" in msg or "proposal" in msg:
                return ("There are no pending memory proposals awaiting approval.", None)
            return None
            
        from routes.campaigns import execute_memory_proposal_application
        applied_names = []
        for p in pending:
            res = execute_memory_proposal_application(p, db)
            if res.get("success"):
                applied_names.append(f"- **[{p.target_section}]** {p.target_name}")
                
        if applied_names:
            items_str = "\n".join(applied_names)
            return (
                f"✅ **Memory Updates Approved and Saved!**\n\n"
                f"The following updates have been committed to campaign memory and synced to disk:\n\n"
                f"{items_str}\n\n"
                f"These changes are now active and visible in your campaign memory dashboard.",
                None
            )
            
    # Check for rejection intent
    reject_phrases = ["decline memory", "reject memory", "cancel memory", "cancel proposal", "reject proposal", "decline proposal"]
    if any(k in msg for k in reject_phrases):
        pending = db.query(PendingMemoryProposal).filter_by(
            campaign_id=campaign_id,
            status="pending"
        ).all()
        if pending:
            for p in pending:
                p.status = "rejected"
            db.commit()
            return ("Memory proposals have been declined. No changes were saved to campaign memory.", None)
            
    return None

def try_update_recap(campaign_id: str, message: str, db: Session, db_manager: Optional[Any] = None) -> Optional[tuple]:
    # Matches patterns like:
    # "below is the actual recap for session 39: [recap]"
    # "session 39 recap: [recap]"
    # "recap for session 39: [recap]"
    # "session 39: [recap]"
    # "update session 39: [recap]"
    pattern = r'^(?:below\s+is\s+the\s+actual\s+recap\s+for\s+|recap\s+for\s+|update\s+)?session\s+(\w+)\s*(?:recap)?\s*:\s*(.*)'
    match = re.search(pattern, message.strip(), re.DOTALL | re.IGNORECASE)
    if match:
        session_num = match.group(1).strip()
        recap_content = match.group(2).strip()
        
        if not recap_content:
            return None
            
        # Verify it doesn't match a directive update command
        recap_words = set(re.findall(r'\b\w+\b', recap_content.lower()))
        if "directive" in recap_words or "system prompt" in recap_content.lower():
            return None
            
        mgr = db_manager or CampaignDbManager(campaign_id, db)
        mgr.propose_memory_update(
            section="Session Recaps",
            target_name=f"Session {session_num}",
            action="update",
            proposed_content=recap_content,
            summary_of_change=f"Proposed recap update for Session {session_num} via chat."
        )
        proposal_msg = (
            f"📝 **Proposed Session Recap Update for Session {session_num}:**\n\n"
            f"```markdown\n{recap_content}\n```\n\n"
            f"Would you like to approve and save this recap to Campaign Memory?"
        )
        return (proposal_msg, ["Approve Memory", "Decline Memory"])
        
    return None

def try_update_memory(campaign_id: str, message: str, db: Session, db_manager: Optional[Any] = None) -> Optional[Any]:
    mgr = db_manager or CampaignDbManager(campaign_id, db)

    # 1. Update character gold
    gold_match = re.search(r'(?:set|update|change)\s+(\w+)(?:\'s)?\s+gold\s+(?:to\s+)?(\d+)', message, re.IGNORECASE)
    if gold_match:
        char_name = gold_match.group(1)
        gold_val = float(gold_match.group(2))
        
        player = db.query(Player).filter(Player.campaign_id == campaign_id, Player.character_name.ilike(char_name)).first()
        if player:
            mgr.propose_memory_update(
                section="Party Assets",
                target_name=f"{player.character_name} Gold",
                action="update",
                proposed_content=f"{gold_val} gp",
                summary_of_change=f"Change {player.character_name}'s gold from {player.gold} gp to {gold_val} gp."
            )
            proposal_msg = (
                f"📝 **Proposed Memory Update for {player.character_name}:**\n\n"
                f"- Character: **{player.character_name}**\n"
                f"- Current Gold: `{player.gold} gp`\n"
                f"- Proposed Gold: `{gold_val} gp`\n\n"
                f"Would you like to approve and save this update to Campaign Memory?"
            )
            return (proposal_msg, ["Approve Memory", "Decline Memory"])
            
    # 2. Update NPC/Entity status
    status_match = re.search(r'(?:set|update|change)\s+(\w+)(?:\'s)?\s+status\s+(?:to\s+)?([\w\s,]+)', message, re.IGNORECASE)
    if status_match:
        npc_name = status_match.group(1)
        status_val = status_match.group(2).strip()
        
        entity = db.query(Entity).filter(Entity.campaign_id == campaign_id, Entity.name.ilike(f"%{npc_name}%")).first()
        if entity:
            mgr.propose_memory_update(
                section="NPCs & Bestiary",
                target_name=entity.name,
                action="status_change",
                proposed_content=status_val,
                summary_of_change=f"Change status of {entity.name} from '{entity.status}' to '{status_val}'."
            )
            proposal_msg = (
                f"📝 **Proposed Status Update for {entity.name}:**\n\n"
                f"- Entity: **{entity.name}**\n"
                f"- Current Status: `{entity.status}`\n"
                f"- Proposed Status: `{status_val}`\n\n"
                f"Would you like to approve and save this update to Campaign Memory?"
            )
            return (proposal_msg, ["Approve Memory", "Decline Memory"])
            
    # 3. Add a new story node / location
    loc_match = re.search(r'(?:add|create)\s+(?:location|region)\s+([\w\s]+)', message, re.IGNORECASE)
    if loc_match:
        loc_name = loc_match.group(1).strip()
        mgr.propose_memory_update(
            section="Campaign Locations",
            target_name=loc_name,
            action="create",
            proposed_content=f"New location '{loc_name}' added via chat.",
            summary_of_change=f"Add new campaign location '{loc_name}'."
        )
        proposal_msg = (
            f"📝 **Proposed New Location for Campaign Memory:**\n\n"
            f"- Location Name: **{loc_name}**\n"
            f"- Description: New location '{loc_name}' added via chat.\n\n"
            f"Would you like to approve and save this location to Campaign Memory?"
        )
        return (proposal_msg, ["Approve Memory", "Decline Memory"])

    # 4. Modify or Create Monster in Bestiary
    mod_monster_match = re.search(r'(?:modify|buff|nerf|scale|tune|update)\s+(?:monster|npc|creature)?\s*["\']?([^:\n]+)["\']?\s*:\s*(.+)', message, re.IGNORECASE)
    if mod_monster_match:
        m_name = mod_monster_match.group(1).strip()
        m_instructions = mod_monster_match.group(2).strip()
        return mgr.modify_monster(m_name, m_instructions)

    create_monster_match = re.search(r'(?:create|add|generate)\s+monster\s+["\']?([^(\n]+)["\']?\s*(?:\((?:cr\s*)?(\d+(?:/\d+)?)\))?\s*:\s*(.+)', message, re.IGNORECASE)
    if create_monster_match:
        m_name = create_monster_match.group(1).strip()
        m_cr = create_monster_match.group(2) or "1"
        m_desc = create_monster_match.group(3).strip()
        return mgr.create_monster(m_name, m_cr, m_desc)
            
    return None

class CampaignDbManager:
    def __init__(self, campaign_id: str, db: Session):
        self.campaign_id = campaign_id
        self.db = db
        self.generated_options = []
        self.staged_proposals = []
        self.invoked_tools = []

    def propose_memory_update(self, section: str, target_name: str, action: str, proposed_content: str, summary_of_change: str) -> str:
        """Stages a proposed change, addition, or edit to campaign memory blurbs for the GM's explicit approval.
        Use this whenever generating, updating, or synthesizing memory blurbs (e.g. from session recaps, discoveries, or narrative lore) rather than modifying the database directly.
        Args:
            section: Target memory section ('Major Campaign Information', 'NPCs & Bestiary', 'Campaign Locations', 'Party Assets', or 'Session Recaps').
            target_name: The name or title of the subject (e.g. 'Alden', 'Westwatch Guardhouse', 'Session 43').
            action: The type of operation ('create', 'update', 'status_change', or 'delete').
            proposed_content: The full proposed narrative blurb, description, or status text. Prefix with '[GM Secret]' if intended exclusively for private GM notes.
            summary_of_change: A concise 1-sentence summary of why this change is being made.
        """
        import uuid
        
        # Normalize section name
        sec_raw = (section or "").lower().strip()
        if "major" in sec_raw or "core" in sec_raw:
            canonical_section = "Major Campaign Information"
        elif "npc" in sec_raw or "monster" in sec_raw or "bestiary" in sec_raw:
            canonical_section = "NPCs & Bestiary"
        elif "location" in sec_raw or "poi" in sec_raw:
            canonical_section = "Campaign Locations"
        elif "asset" in sec_raw or "loot" in sec_raw or "stash" in sec_raw:
            canonical_section = "Party Assets"
        elif "recap" in sec_raw or "session" in sec_raw:
            canonical_section = "Session Recaps"
        else:
            canonical_section = section.strip()

        # Find target ID if updating
        target_id = None
        if canonical_section == "Major Campaign Information":
            n = self.db.query(MajorCampaignInfo).filter(
                MajorCampaignInfo.campaign_id == self.campaign_id,
                MajorCampaignInfo.title.ilike(target_name.strip())
            ).first()
            if n:
                target_id = str(n.id)
        elif canonical_section in ["NPCs & Bestiary", "NPCs & Monsters"]:
            e = self.db.query(Entity).filter(
                Entity.campaign_id == self.campaign_id,
                Entity.name.ilike(f"%{target_name.strip()}%")
            ).first()
            if e:
                target_id = str(e.id)
        elif canonical_section in ["Campaign Locations", "Party Assets"]:
            s = self.db.query(StoryNode).filter(
                StoryNode.campaign_id == self.campaign_id,
                StoryNode.name.ilike(f"%{target_name.strip()}%")
            ).first()
            if s:
                target_id = str(s.id)
        elif canonical_section == "Session Recaps":
            num_match = re.search(r'\d+', target_name)
            s_num = num_match.group() if num_match else target_name.strip()
            log = self.db.query(SessionLog).filter(
                SessionLog.campaign_id == self.campaign_id,
                SessionLog.session_number == str(s_num)
            ).first()
            if log:
                target_id = str(log.id)

        # Check if an existing pending proposal already exists for this target
        existing_prop = self.db.query(PendingMemoryProposal).filter(
            PendingMemoryProposal.campaign_id == self.campaign_id,
            PendingMemoryProposal.target_name.ilike(target_name.strip()),
            PendingMemoryProposal.status == "pending"
        ).first()

        if existing_prop:
            existing_prop.target_section = canonical_section
            if target_id:
                existing_prop.target_id = target_id
            existing_prop.action = action.strip().lower()
            existing_prop.proposed_content = proposed_content.strip()
            existing_prop.summary = summary_of_change.strip()
            self.db.commit()

            proposal_data = {
                "id": str(existing_prop.id),
                "target_section": canonical_section,
                "target_name": target_name.strip(),
                "action": action.strip().lower(),
                "proposed_content": proposed_content.strip(),
                "summary": summary_of_change.strip(),
                "status": "pending",
                "is_revised": True
            }
            self.staged_proposals = [p for p in self.staged_proposals if p["id"] != str(existing_prop.id)]
            self.staged_proposals.append(proposal_data)

            return (
                f"Memory proposal for '{target_name}' in section '{canonical_section}' has been updated with your revised draft and staged for GM review! "
                f"Present the refined draft blurb clearly in your reply and ask for GM approval."
            )

        proposal = PendingMemoryProposal(
            id=uuid.uuid4(),
            campaign_id=self.campaign_id,
            target_section=canonical_section,
            target_id=target_id,
            target_name=target_name.strip(),
            action=action.strip().lower(),
            proposed_content=proposed_content.strip(),
            summary=summary_of_change.strip(),
            status="pending"
        )
        self.db.add(proposal)
        self.db.commit()

        proposal_data = {
            "id": str(proposal.id),
            "target_section": canonical_section,
            "target_name": target_name.strip(),
            "action": action.strip().lower(),
            "proposed_content": proposed_content.strip(),
            "summary": summary_of_change.strip(),
            "status": "pending"
        }
        self.staged_proposals.append(proposal_data)

        return (
            f"Memory proposal for '{target_name}' in section '{canonical_section}' has been staged for GM review! "
            f"Present the proposed blurb and summary clearly in your reply so the GM can review and approve it."
        )

    def split_session_logs(self, session_number: str, divider: str) -> str:
        """Splits a combined session log into individual session logs in the campaign database.
        Args:
            session_number: The session number of the combined entry (e.g., '1-38' or '3-20').
            divider: The sequence of divider characters used to separate the sessions (e.g., '~~~~~~~~~~~~~~~~' or '---').
        """
        log = self.db.query(SessionLog).filter_by(campaign_id=self.campaign_id, session_number=session_number).first()
        if not log:
            return f"Error: Combined session log '{session_number}' not found."
        
        content = log.generated_recap
        parts = [p.strip() for p in content.split(divider) if p.strip()]
        
        if len(parts) <= 1:
            return f"Error: Could not split the log. The divider '{divider}' was not found or only yielded 1 part."

        self.db.delete(log)
        self.db.flush()

        N = len(parts)
        for idx, part in enumerate(parts):
            is_reverse = "-" in session_number or "38" in session_number
            if is_reverse:
                sess_num = str(N - idx)
            else:
                sess_num = str(idx + 1)

            header_match = re.search(r'(?:Session|Sess\.?)\s*#?(\d+)', part[:150], re.IGNORECASE)
            if header_match:
                sess_num = header_match.group(1)

            new_log = SessionLog(
                id=str(uuid.uuid4()),
                campaign_id=self.campaign_id,
                session_number=sess_num,
                generated_recap=part,
                detected_intent={}
            )
            self.db.add(new_log)
        
        self.db.commit()
        return f"Successfully split session log '{session_number}' into {N} individual session logs (Sessions 1 through {N}) using divider '{divider}'."

    def update_character_gold(self, character_name: str, gold_value: float) -> str:
        """Stages a proposal to update character gold in the party inventory.
        Args:
            character_name: The name of the character (e.g. 'Monk', 'Aarakocra', 'Wizard', 'Druid').
            gold_value: The new gold amount (e.g. 500.0).
        """
        player = self.db.query(Player).filter(Player.campaign_id == self.campaign_id, Player.character_name.ilike(character_name)).first()
        old_gold_str = f"{player.gold} gp" if player else "current gold"
        self.propose_memory_update(
            section="Party Assets",
            target_name=f"{character_name} Gold",
            action="update",
            proposed_content=f"{gold_value} gp",
            summary_of_change=f"Update {character_name}'s gold from {old_gold_str} to {gold_value} gp."
        )
        return (
            f"Staged a memory proposal to update character '{character_name}''s gold to {gold_value} gp. "
            f"Present this proposal clearly in your reply and ask for explicit GM approval before saving."
        )

    def update_npc_status(self, npc_name: str, new_status: str, session_context: Optional[str] = None) -> str:
        """Stages a proposal to update the status of a specific NPC or monster in campaign memory.
        Args:
            npc_name: The name of the NPC or monster (e.g. 'Lord Vane' or 'Captain Brenna').
            new_status: The new status string (e.g. 'Dead', 'Active', 'Resolved').
            session_context: Optional brief narrative reason or event note explaining the status change (e.g. 'Freed after the siege ended').
        """
        from services.lore_reconciler import resolve_entity_fuzzy
        entity = resolve_entity_fuzzy(npc_name, self.campaign_id, self.db)
        if not entity:
            entity = self.db.query(Entity).filter(Entity.campaign_id == self.campaign_id, Entity.name.ilike(f"%{npc_name}%")).first()
        target_name = entity.name if entity else npc_name
        summary = f"Change status to '{new_status}'" + (f" ({session_context})" if session_context else "")
        self.propose_memory_update(
            section="NPCs & Bestiary",
            target_name=target_name,
            action="status_change",
            proposed_content=new_status,
            summary_of_change=summary
        )
        return (
            f"Staged a memory proposal to update {target_name}'s status to '{new_status}'. "
            f"Present this proposal clearly in your reply and ask for explicit GM approval before saving."
        )

    def add_campaign_location(self, name: str, region: str, description: str) -> str:
        """Stages a proposal to add a new location or region to campaign memory.
        Args:
            name: The name of the location (e.g. 'Sewer Ruins').
            region: The region name (e.g. 'Harbor' or 'Westwatch').
            description: A short description of the location.
        """
        content = f"Region: {region}\n{description}".strip() if region else description
        self.propose_memory_update(
            section="Campaign Locations",
            target_name=name,
            action="create",
            proposed_content=content,
            summary_of_change=f"Add new campaign location '{name}' in region '{region}'."
        )
        return (
            f"Staged a memory proposal to add location '{name}' in region '{region}' to Campaign Memory. "
            f"Present the location details clearly in your reply and ask for explicit GM approval before saving."
        )

    def update_agent_directive(self, agent_name: str, new_directive: str, mode: str = "overwrite") -> str:
        """Updates or appends the system directive (system prompt) for a specific agent in the campaign (e.g. 'loremaster', 'the_smith', 'the_artist').
        Args:
            agent_name: The name of the agent ('loremaster', 'the_smith', or 'the_artist').
            new_directive: The new system prompt instructions or addition.
            mode: 'overwrite' (replaces the directive completely) or 'append' (appends to the existing directive). Defaults to 'overwrite'.
        """
        normalized_name = agent_name.lower().strip()
        if normalized_name in ["loremaster", "lore"]:
            target = "loremaster"
        elif normalized_name in ["smith", "the_smith"]:
            target = "the_smith"
        elif normalized_name in ["artist", "the_artist"]:
            target = "the_artist"
        else:
            return f"Error: Invalid agent name '{agent_name}'. Must be 'loremaster', 'the_smith', or 'the_artist'."

        directive = self.db.query(AgentDirective).filter_by(campaign_id=self.campaign_id, agent_name=target).first()
        is_append = mode.lower().strip() == "append"
        
        if not directive:
            directive = AgentDirective(
                id=str(uuid.uuid4()),
                campaign_id=self.campaign_id,
                agent_name=target,
                system_prompt=new_directive
            )
            self.db.add(directive)
            action_desc = "created new directive"
        else:
            old_prompt = directive.system_prompt or ""
            if is_append:
                if new_directive.lower() in old_prompt.lower():
                    return f"The instruction is already part of the system directive for The {target.replace('_', ' ').capitalize()}."
                
                # Append cleanly
                if old_prompt:
                    separator = "\n- " if ("-" in old_prompt or "*" in old_prompt) else "\n"
                    if separator == "\n- " and not new_directive.startswith("-") and not new_directive.startswith("*"):
                        updated_prompt = f"{old_prompt}{separator}{new_directive}"
                    else:
                        updated_prompt = f"{old_prompt}\n{new_directive}"
                else:
                    updated_prompt = new_directive
                directive.system_prompt = updated_prompt
                action_desc = "added to the existing directive"
            else:
                directive.system_prompt = new_directive
                action_desc = "overwrote the existing directive"
            
        self.db.commit()
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in update_agent_directive: {e}")
        return f"Successfully {action_desc} for The {target.replace('_', ' ').capitalize()}."

    def get_agent_directive(self, agent_name: str) -> str:
        """Fetches the current system directive (system prompt) for a specific agent in the campaign.
        Args:
            agent_name: The name of the agent ('gm_assistant', 'gm_assistant', or 'gm_assistant').
        """
        normalized_name = agent_name.lower().strip()
        if normalized_name in ["loremaster", "lore"]:
            target = "loremaster"
        elif normalized_name in ["smith", "the_smith"]:
            target = "the_smith"
        elif normalized_name in ["artist", "the_artist"]:
            target = "the_artist"
        else:
            return f"Error: Invalid agent name '{agent_name}'. Must be 'loremaster', 'the_smith', or 'the_artist'."
            
        directive = self.db.query(AgentDirective).filter_by(campaign_id=self.campaign_id, agent_name=target).first()
        if directive:
            return directive.system_prompt
        return "No directive found."

    def list_directive_badges(self, agent_name: str) -> str:
        """Lists all active and available modular directive badges and presets for an agent (loremaster, the_smith, or the_artist).
        Args:
            agent_name: Name of the agent ('loremaster', 'the_smith', or 'the_artist').
        """
        from services.prompt_compiler import normalize_agent_name, seed_default_badges_for_campaign
        target = normalize_agent_name(agent_name)
        badges = self.db.query(DirectiveBadge).filter_by(campaign_id=self.campaign_id, agent_name=target).order_by(DirectiveBadge.sort_order.asc()).all()
        if not badges:
            badges = seed_default_badges_for_campaign(self.campaign_id, self.db)
            badges = [b for b in badges if b.agent_name == target]

        active_lines = [f"- [ACTIVE] {b.title} ({b.system_tag}) [Conflict: {b.conflict_group or 'None'}]" for b in badges if b.is_active]
        inactive_lines = [f"- [INACTIVE] {b.title} ({b.system_tag}) [Conflict: {b.conflict_group or 'None'}]" for b in badges if not b.is_active]

        result = f"Directive Badges for The {target.replace('_', ' ').capitalize()}:\n\nActive Badges:\n"
        result += "\n".join(active_lines) if active_lines else "None\n"
        result += "\n\nAvailable Inactive Badges:\n"
        result += "\n".join(inactive_lines) if inactive_lines else "None\n"
        return result

    def toggle_directive_badge(self, badge_title: str, agent_name: str, active: bool = True) -> str:
        """Toggles a modular directive badge on or off for an agent.
        Args:
            badge_title: Title or partial title of the badge to toggle.
            agent_name: Name of the agent ('loremaster', 'the_smith', or 'the_artist').
            active: True to enable, False to disable. Defaults to True.
        """
        from services.prompt_compiler import normalize_agent_name, compile_agent_system_prompt
        target = normalize_agent_name(agent_name)
        badge = self.db.query(DirectiveBadge).filter(
            DirectiveBadge.campaign_id == self.campaign_id,
            DirectiveBadge.agent_name == target,
            DirectiveBadge.title.ilike(f"%{badge_title.strip()}%")
        ).first()

        if not badge:
            return f"Error: No badge matching '{badge_title}' found for The {target.replace('_', ' ').capitalize()}."

        badge.is_active = active
        if active and badge.conflict_group:
            conflicting = self.db.query(DirectiveBadge).filter(
                DirectiveBadge.campaign_id == self.campaign_id,
                DirectiveBadge.agent_name == target,
                DirectiveBadge.conflict_group == badge.conflict_group,
                DirectiveBadge.id != badge.id,
                DirectiveBadge.is_active == True
            ).all()
            for cb in conflicting:
                cb.is_active = False

        self.db.commit()
        compile_agent_system_prompt(self.campaign_id, target, self.db)
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception:
            pass

        state_str = "enabled (active)" if active else "disabled (inactive)"
        return f"Directive badge '{badge.title}' has been successfully {state_str} for The {target.replace('_', ' ').capitalize()}."

    def create_custom_directive_badge(self, title: str, content: str, agent_name: str, tag: str = "Custom") -> str:
        """Creates a new modular custom directive badge for an agent and immediately activates it.
        Args:
            title: Short, descriptive title of the rule/badge.
            content: The specific directive instructions for the agent.
            agent_name: Name of the agent ('loremaster', 'the_smith', or 'the_artist').
            tag: System or category tag (e.g. 'Custom', 'Tone', 'Mechanics'). Defaults to 'Custom'.
        """
        from services.prompt_compiler import normalize_agent_name, compile_agent_system_prompt
        target = normalize_agent_name(agent_name)
        badge = DirectiveBadge(
            id=uuid.uuid4(),
            campaign_id=self.campaign_id,
            agent_name=target,
            category="custom",
            title=title.strip(),
            system_tag=tag.strip(),
            conflict_group=None,
            content=content.strip(),
            default_content=None,
            is_active=True,
            sort_order=50
        )
        self.db.add(badge)
        self.db.commit()
        compile_agent_system_prompt(self.campaign_id, target, self.db)
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception:
            pass

        return f"Successfully created and activated custom directive badge '{title}' for The {target.replace('_', ' ').capitalize()}."

    def update_directive_badge(self, badge_title: str, agent_name: str, new_content: str) -> str:
        """Updates the instruction content, rules, or formatting template of an existing directive badge or preset for an agent and recompiles their system prompt.
        Args:
            badge_title: Title or partial title of the badge to update (e.g. 'Standard Markdown VTT Stat Block Format').
            agent_name: Name of the agent ('loremaster', 'the_smith', or 'the_artist').
            new_content: The new instruction text, layout, or rules for this directive badge.
        """
        from services.prompt_compiler import normalize_agent_name, compile_agent_system_prompt
        target = normalize_agent_name(agent_name)
        badge = self.db.query(DirectiveBadge).filter(
            DirectiveBadge.campaign_id == self.campaign_id,
            DirectiveBadge.agent_name == target,
            DirectiveBadge.title.ilike(f"%{badge_title.strip()}%")
        ).first()

        if not badge:
            badge = DirectiveBadge(
                id=uuid.uuid4(),
                campaign_id=self.campaign_id,
                agent_name=target,
                category="custom",
                title=badge_title.strip(),
                system_tag="Custom",
                conflict_group=None,
                content=new_content.strip(),
                default_content=None,
                is_active=True,
                sort_order=50
            )
            self.db.add(badge)
            action_desc = "created and activated new"
        else:
            badge.content = new_content.strip()
            badge.is_active = True
            action_desc = "successfully updated and activated"

        self.db.commit()
        compile_agent_system_prompt(self.campaign_id, target, self.db)
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception:
            pass

        formatted_name = "The Smith" if target == "the_smith" else ("The Artist" if target == "the_artist" else "The Loremaster")
        return f"Directive badge '{badge.title}' has been {action_desc} for {formatted_name}."



    def add_character(self, character_name: str, class_level: str, gold_value: float = 0.0) -> str:
        """Stages a proposal to add a new player character to the campaign party."""
        self.propose_memory_update(
            section="Player Characters & Companions",
            target_name=character_name,
            action="create",
            proposed_content=f"Class/Level: {class_level}\nGold: {gold_value} gp",
            summary_of_change=f"Add character '{character_name}' ({class_level}) with {gold_value} gp."
        )
        return f"Staged a memory proposal to add character '{character_name}'. Ask the GM for explicit approval before saving."

    def delete_character(self, character_name: str) -> str:
        """Stages a proposal to delete a player character from the campaign party."""
        self.propose_memory_update(
            section="Player Characters & Companions",
            target_name=character_name,
            action="delete",
            proposed_content="",
            summary_of_change=f"Delete character '{character_name}' from campaign."
        )
        return f"Staged a memory proposal to delete character '{character_name}'. Ask the GM for explicit approval before deleting."

    def update_character_details(self, character_name: str, class_level: Optional[str] = None, gold_value: Optional[float] = None) -> str:
        """Stages a proposal to update general details of a player character."""
        parts = []
        if class_level is not None:
            parts.append(f"Class/Level: {class_level}")
        if gold_value is not None:
            parts.append(f"Gold: {gold_value} gp")
        content = "\n".join(parts) if parts else ""
        self.propose_memory_update(
            section="Player Characters & Companions",
            target_name=character_name,
            action="update",
            proposed_content=content,
            summary_of_change=f"Update character details for '{character_name}'."
        )
        return f"Staged a memory proposal to update character '{character_name}'. Ask the GM for explicit approval before saving."

    def add_character_item(self, character_name: str, item_name: str) -> str:
        """Stages a proposal to add an item to a character's inventory."""
        self.propose_memory_update(
            section="Party Assets",
            target_name=f"{character_name} - {item_name}",
            action="create",
            proposed_content=f"Added to {character_name}'s inventory.",
            summary_of_change=f"Add '{item_name}' to {character_name}'s inventory."
        )
        return f"Staged a memory proposal to add '{item_name}' to {character_name}'s inventory. Ask the GM for explicit approval."

    def remove_character_item(self, character_name: str, item_name: str) -> str:
        """Stages a proposal to remove a specific item from a character's inventory."""
        self.propose_memory_update(
            section="Party Assets",
            target_name=f"{character_name} - {item_name}",
            action="delete",
            proposed_content="",
            summary_of_change=f"Remove '{item_name}' from {character_name}'s inventory."
        )
        return f"Staged a memory proposal to remove '{item_name}' from {character_name}'s inventory. Ask the GM for explicit approval."

    def add_npc(self, npc_name: str, status: str = "Active", description: Optional[str] = None, hidden_secrets: Optional[str] = None, entity_type: str = "npc") -> str:
        """Stages a proposal to add a new NPC or creature to Campaign Memory.
        Args:
            npc_name: The name of the NPC or creature.
            status: The initial status of the NPC (e.g. 'Active', 'Dead', 'Hostile', 'Friendly', 'Prepped').
            description: Observable physical appearance, clothing, sensory traits, or demeanor.
            hidden_secrets: Private GM secrets, hidden motivations, or plot twists (optional).
            entity_type: Either 'npc' (Story NPC / Faction Figure) or 'monster' (Bestiary Creature). Defaults to 'npc'.
        """
        clean_type = "monster" if (entity_type or "").strip().lower() in ("monster", "creature") else "npc"
        content_parts = []
        if description:
            content_parts.append(description)
        if hidden_secrets:
            content_parts.append(f"[GM Secret] {hidden_secrets}")
        content = "\n\n".join(content_parts).strip() or f"Status: {status}"

        self.propose_memory_update(
            section="NPCs & Bestiary",
            target_name=npc_name,
            action="create",
            proposed_content=content,
            summary_of_change=f"Add new {clean_type.upper()} '{npc_name}' with status '{status}'"
        )
        return (
            f"Staged a memory proposal to add {clean_type.upper()} '{npc_name}' to Campaign Memory. "
            f"Present the proposed details clearly inside a Markdown code block and ask for explicit GM approval before saving."
        )

    def delete_npc(self, npc_name: str) -> str:
        """Stages a proposal to delete an NPC or monster from Campaign Memory.
        Args:
            npc_name: The name of the NPC or monster to delete.
        """
        self.propose_memory_update(
            section="NPCs & Bestiary",
            target_name=npc_name,
            action="delete",
            proposed_content="",
            summary_of_change=f"Delete NPC '{npc_name}' from Campaign Memory."
        )
        return (
            f"Staged a memory proposal to delete NPC '{npc_name}'. "
            f"Ask the GM to explicitly approve this deletion before removing it from Campaign Memory."
        )

    def update_npc_details(self, npc_name: str, status: Optional[str] = None, description: Optional[str] = None, hidden_secrets: Optional[str] = None, entity_type: Optional[str] = None) -> str:
        """Stages a proposal to update the status, observable description, secrets, or entity type of an NPC or creature.
        Args:
            npc_name: The name of the NPC or creature.
            status: The new status string (e.g. 'Active', 'Prepped', 'Dead', 'Resolved') (optional).
            description: The updated physical appearance, demeanor, or sensory traits (optional).
            hidden_secrets: The new GM secrets or notes (optional).
            entity_type: Optional classification: 'npc' (Story NPC) or 'monster' (Bestiary Creature).
        """
        content_parts = []
        if description:
            content_parts.append(description)
        if hidden_secrets:
            content_parts.append(f"[GM Secret] {hidden_secrets}")
        content = "\n\n".join(content_parts).strip()
        if not content and status:
            content = status

        changes = []
        if status: changes.append(f"status: '{status}'")
        if description: changes.append("updated description")
        if hidden_secrets: changes.append("updated secrets")
        summary = f"Update {npc_name}: " + ", ".join(changes) if changes else f"Update {npc_name}"

        action = "status_change" if (status and not description and not hidden_secrets) else "update"
        self.propose_memory_update(
            section="NPCs & Bestiary",
            target_name=npc_name,
            action=action,
            proposed_content=content,
            summary_of_change=summary
        )
        return (
            f"Staged a memory proposal to update NPC '{npc_name}'. "
            f"Present the proposed changes clearly in your reply and ask for explicit GM approval before saving."
        )

    def delete_campaign_location(self, name: str) -> str:
        """Stages a proposal to delete a location or story node from Campaign Memory.
        Args:
            name: The name of the location to delete.
        """
        self.propose_memory_update(
            section="Campaign Locations",
            target_name=name,
            action="delete",
            proposed_content="",
            summary_of_change=f"Delete location '{name}' from Campaign Memory."
        )
        return f"Staged a memory proposal to delete location '{name}'. Ask the GM for explicit approval before deleting."

    def update_campaign_location(self, name: str, region: Optional[str] = None, description: Optional[str] = None, status: Optional[str] = None) -> str:
        """Stages a proposal to update details of an existing location in Campaign Memory.
        Args:
            name: The name of the location.
            region: The new region name (optional).
            description: The new description (optional).
            status: The new status string like 'Active' or 'Destroyed' (optional).
        """
        content = description or ""
        if region:
            content = f"Region: {region}\n{content}".strip()
        summary = f"Update location '{name}'"
        self.propose_memory_update(
            section="Campaign Locations",
            target_name=name,
            action="update",
            proposed_content=content,
            summary_of_change=summary
        )
        return f"Staged a memory proposal to update location '{name}'. Present the proposed changes to the GM and ask for explicit approval."

    def add_location_threat(self, location_name: str, threat_name: str) -> str:
        """Stages a proposal to add an active threat to a campaign location."""
        self.propose_memory_update(
            section="Campaign Locations",
            target_name=f"{location_name} - Threat: {threat_name}",
            action="update",
            proposed_content=f"Active Threat: {threat_name}",
            summary_of_change=f"Add threat '{threat_name}' to location '{location_name}'."
        )
        return f"Staged a memory proposal to add threat '{threat_name}' to location '{location_name}'. Ask the GM for approval."

    def remove_location_threat(self, location_name: str, threat_name: str) -> str:
        """Stages a proposal to remove a threat from a campaign location."""
        self.propose_memory_update(
            section="Campaign Locations",
            target_name=f"{location_name} - Threat: {threat_name}",
            action="delete",
            proposed_content="",
            summary_of_change=f"Remove threat '{threat_name}' from location '{location_name}'."
        )
        return f"Staged a memory proposal to remove threat '{threat_name}' from location '{location_name}'. Ask the GM for approval."

    def add_major_campaign_info(self, title: str, content: str, category: str = "Key Lore") -> str:
        """Stages a proposal to add a permanent core memory node under '🌟 Core Memory: Major Campaign Information'.
        Args:
            title: The title or topic of the core memory (e.g. 'Overarching Story', 'The Iron Council', 'The Ashen Pact').
            content: The detailed lore, narrative context, or dossier.
            category: The category (e.g. 'Setting', 'Key Lore', 'Faction', 'Global Arc', 'Ruleset').
        """
        self.propose_memory_update(
            section="Major Campaign Information",
            target_name=title.strip(),
            action="create",
            proposed_content=content.strip(),
            summary_of_change=f"Add major campaign info: {title.strip()} ({category})"
        )
        return f"Staged a memory proposal to add Major Campaign Information for '{title.strip()}'. Present the blurb to the GM and ask for approval."

    def update_major_campaign_info(self, title: str, content: Optional[str] = None, category: Optional[str] = None, new_title: Optional[str] = None) -> str:
        """Stages a proposal to update an existing core memory node under 'Major Campaign Information'.
        Args:
            title: The current title of the node to update.
            content: The new content/details (optional).
            category: The new category (optional).
            new_title: The new title (optional).
        """
        target = (new_title or title).strip()
        self.propose_memory_update(
            section="Major Campaign Information",
            target_name=target,
            action="update",
            proposed_content=(content or "").strip(),
            summary_of_change=f"Update major campaign info for '{title.strip()}'"
        )
        return f"Staged a memory proposal to update Major Campaign Information for '{title.strip()}'. Present the blurb to the GM and ask for approval."

    def delete_major_campaign_info(self, title: str) -> str:
        """Stages a proposal to delete a core memory node from 'Major Campaign Information'.
        Args:
            title: The title of the node to delete.
        """
        self.propose_memory_update(
            section="Major Campaign Information",
            target_name=title.strip(),
            action="delete",
            proposed_content="",
            summary_of_change=f"Delete major campaign info: {title.strip()}"
        )
        return f"Staged a memory proposal to delete Major Campaign Information '{title.strip()}'. Ask the GM for explicit approval."

    def add_party_asset(self, name: str, description: str, status: str = "In Possession", is_major: bool = False) -> str:
        """Stages a proposal to add a notable party asset or loot item under '💎 Mechanics Memory: Party Assets & Notable Loot'.
        Args:
            name: The asset name (e.g. 'Bag of Holding', 'Wand of Fireballs').
            description: Properties, manifest, history, or tactical function.
            status: Status of the asset (default 'In Possession', 'Lost', 'Attuned', 'Stored').
            is_major: Whether to pin this asset permanently in core memory with a major star.
        """
        self.propose_memory_update(
            section="Party Assets",
            target_name=name.strip(),
            action="create",
            proposed_content=description.strip(),
            summary_of_change=f"Add party asset '{name.strip()}' ({status})"
        )
        return f"Staged a memory proposal to add party asset '{name.strip()}'. Present the item details to the GM and ask for approval."

    def update_party_stash(self, description: str) -> str:
        """Stages a proposal to update the consolidated 'Party Stash & Munitions' record under '💎 Party Assets & Notable Loot'.
        Args:
            description: The updated itemized manifest and currency tallies.
        """
        self.propose_memory_update(
            section="Party Assets",
            target_name="Party Stash & Munitions",
            action="update",
            proposed_content=description.strip(),
            summary_of_change="Update party stash and munitions inventory."
        )
        return "Staged a memory proposal to update Party Stash & Munitions. Present the updated inventory to the GM and ask for approval."

    def bulk_ingest_historical_lore(self, session_number: str, recap_text: str, session_title: Optional[str] = None) -> str:
        """Ingests or archives an existing historical session recap into Layer 3 campaign memory and stages lore discovery updates.
        Args:
            session_number: The numerical session identifier (e.g. '1', '14', '20').
            recap_text: The complete narrative recap or notes for this historical session.
            session_title: Optional title for the session log.
        """
        from db.models import SessionLog
        from services.lore_reconciler import analyze_recap_for_lore_updates
        s_num = str(session_number).strip()
        title_val = session_title.strip() if session_title else f"Session {s_num}"

        log = self.db.query(SessionLog).filter_by(campaign_id=self.campaign_id, session_number=s_num).first()
        if not log:
            log = SessionLog(
                campaign_id=self.campaign_id,
                session_number=s_num,
                generated_recap=recap_text.strip(),
                detected_intent={"title": title_val}
            )
            self.db.add(log)
        else:
            log.generated_recap = recap_text.strip()
            det = dict(log.detected_intent or {})
            det["title"] = title_val
            log.detected_intent = det

        self.db.commit()

        # Trigger lore proposal analysis
        try:
            analyze_recap_for_lore_updates(self.campaign_id, s_num, recap_text.strip(), self.db)
        except Exception as ex:
            print(f"[bulk_ingest_historical_lore] Lore reconciliation note: {ex}")

        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as ex:
            print(f"[bulk_ingest_historical_lore] Disk sync note: {ex}")

        return f"Successfully archived Session {s_num} ('{title_val}') into Layer 3 campaign memory and staged lore proposals for GM review."

    def scan_campaign_document(self, document_title: str) -> str:
        """Scans a stored raw campaign source document or world dossier by title (or partial title match),
        extracts key NPCs, locations, party assets, and major lore, and automatically stages them as PendingMemoryProposals for GM approval.
        
        Args:
            document_title: The title or partial title of the stored campaign document to scan.
        """
        from db.models import MajorCampaignInfo
        doc = self.db.query(MajorCampaignInfo).filter(
            MajorCampaignInfo.campaign_id == self.campaign_id,
            MajorCampaignInfo.category == "Campaign Document",
            MajorCampaignInfo.title.ilike(f"%{document_title.strip()}%")
        ).first()

        if not doc:
            doc = self.db.query(MajorCampaignInfo).filter(
                MajorCampaignInfo.campaign_id == self.campaign_id,
                MajorCampaignInfo.title.ilike(f"%{document_title.strip()}%")
            ).first()

        if not doc:
            all_docs = self.db.query(MajorCampaignInfo).filter(
                MajorCampaignInfo.campaign_id == self.campaign_id,
                MajorCampaignInfo.category == "Campaign Document"
            ).all()
            titles = [f"'{d.title}'" for d in all_docs]
            if titles:
                return f"Could not find campaign document matching '{document_title}'. Available documents: {', '.join(titles)}."
            return "No campaign documents currently stored. Upload documents in Campaign Memory or via the Campaign Wizard."

        camp = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(camp)
        if not api_key:
            return "Cannot scan document: No Gemini API Key is attached to this campaign. Select a saved vault key or add one in Campaign Settings or the Wizard."

        from services.lore_reconciler import extract_document_lore_entities
        try:
            player_names = [p.character_name for p in self.db.query(Player).filter_by(campaign_id=self.campaign_id).all()]
            entities = extract_document_lore_entities(
                document_text=doc.content or "",
                document_title=doc.title,
                api_key=api_key,
                exclude_player_names=player_names,
                campaign_name=camp.name if camp else None,
            )
            if not entities:
                return f"Scanned '{doc.title}', but no distinct campaign entities were discovered."

            staged_count = 0
            for ent in entities:
                name = (ent.get("name") or "").strip()
                cat = (ent.get("category") or "NPC").strip()
                details = (ent.get("details") or "").strip()
                secrets = (ent.get("gm_secrets") or "").strip()
                aliases = [str(a).strip() for a in (ent.get("aliases") or []) if str(a).strip()]
                if not name:
                    continue
                content_parts = []
                if aliases:
                    content_parts.append(f"[Aliases: {', '.join(aliases)}]")
                if details:
                    content_parts.append(details)
                if secrets:
                    content_parts.append(f"[GM Secret]: {secrets}")
                proposed_content = "\n".join(content_parts).strip()

                if cat in ["Major Campaign Info", "Major Lore", "Faction", "Relic / Item"]:
                    sec = "major_info"
                elif cat in ["Location", "Quest / Adventure"]:
                    sec = "locations"
                elif cat in ["Party Asset", "Significant Relic", "Shared Stash"]:
                    sec = "assets"
                else:
                    sec = "npcs"
                self.propose_memory_update(
                    section=sec,
                    target_name=name,
                    action="create",
                    proposed_content=proposed_content,
                    summary_of_change=f"Extracted from source document '{doc.title}' ({cat} | Status: {ent.get('status', 'Active')})"
                )
                staged_count += 1

            return f"Successfully scanned '{doc.title}' and staged {staged_count} proposed memory updates. The GM can review and approve them via the pending proposal cards or the Pending Lore Updates modal."
        except Exception as e:
            return f"Error scanning document '{doc.title}': {str(e)}"


    def search_archived_lore(self, query: str) -> str:
        """Searches the campaign archives (session recaps, characters, companions, locations, and major lore) for historical context.
        Args:
            query: The keyword, name, or subject to search for (e.g. 'Alden', 'Obsidian Golem', 'Westwatch', 'Sunken Keep').
        """
        import re
        from sqlalchemy import and_, or_
        from db.models import Companion, MajorCampaignInfo
        
        clean_q = query.strip()
        stopwords = {
            "lore", "backstory", "history", "story", "deeds", "recap", "the", "about", 
            "what", "did", "who", "is", "where", "how", "tell", "me", "in", "at", 
            "to", "from", "with", "a", "an", "and", "or", "of", "for", "details", "notes"
        }
        tokens = [t for t in re.findall(r'\b\w+\b', clean_q) if t.lower() not in stopwords]
        if not tokens:
            tokens = [clean_q] if clean_q else []

        if not tokens:
            return "Please provide a search term or character name to search the campaign archive."

        # Search helper executing AND (all tokens) or OR across tables
        def run_search(token_list, require_all=True):
            # 1. Major Campaign Info
            m_clauses = [
                or_(
                    MajorCampaignInfo.title.ilike(f"%{t}%"),
                    MajorCampaignInfo.content.ilike(f"%{t}%"),
                    MajorCampaignInfo.category.ilike(f"%{t}%")
                ) for t in token_list
            ]
            m_query = self.db.query(MajorCampaignInfo).filter(MajorCampaignInfo.campaign_id == self.campaign_id)
            m_results = m_query.filter(and_(*m_clauses) if require_all else or_(*m_clauses)).all()

            # 2. Companions
            c_clauses = [
                or_(
                    Companion.name.ilike(f"%{t}%"),
                    Companion.stat_sheet.ilike(f"%{t}%")
                ) for t in token_list
            ]
            c_query = self.db.query(Companion).filter(Companion.campaign_id == self.campaign_id)
            c_results = c_query.filter(and_(*c_clauses) if require_all else or_(*c_clauses)).all()

            # 3. Entities (NPCs & Bestiary)
            e_clauses = [
                or_(
                    Entity.name.ilike(f"%{t}%"),
                    Entity.description.ilike(f"%{t}%"),
                    Entity.hidden_secrets.ilike(f"%{t}%"),
                    Entity.status.ilike(f"%{t}%")
                ) for t in token_list
            ]
            e_query = self.db.query(Entity).filter(Entity.campaign_id == self.campaign_id)
            e_results = e_query.filter(and_(*e_clauses) if require_all else or_(*e_clauses)).all()

            # 4. Story Nodes (Locations & Party Assets)
            s_clauses = [
                or_(
                    StoryNode.name.ilike(f"%{t}%"),
                    StoryNode.description.ilike(f"%{t}%"),
                    StoryNode.region.ilike(f"%{t}%")
                ) for t in token_list
            ]
            s_query = self.db.query(StoryNode).filter(StoryNode.campaign_id == self.campaign_id)
            s_results = s_query.filter(and_(*s_clauses) if require_all else or_(*s_clauses)).all()

            # 5. Session Logs
            num_match = re.search(r'\d+', clean_q)
            target_session = num_match.group() if ("session" in clean_q.lower() and num_match) else None
            
            l_clauses = [
                or_(
                    SessionLog.generated_recap.ilike(f"%{t}%"),
                    SessionLog.session_number.ilike(f"%{t}%")
                ) for t in token_list
            ]
            l_query = self.db.query(SessionLog).filter(SessionLog.campaign_id == self.campaign_id)
            if target_session:
                l_results = l_query.filter(SessionLog.session_number == target_session).all()
            else:
                l_results = l_query.filter(and_(*l_clauses) if require_all else or_(*l_clauses)).all()

            return m_results, c_results, e_results, s_results, l_results

        # Tier 1: Match records containing ALL tokens (AND)
        m_res, c_res, e_res, s_res, l_res = run_search(tokens, require_all=True)
        used_mode = "Intersection (AND)"

        # Tier 2 Fallback: If no results across all tables and we had multiple tokens, search by primary token
        if not (m_res or c_res or e_res or s_res or l_res) and len(tokens) > 1:
            primary_token = [tokens[0]]
            m_res, c_res, e_res, s_res, l_res = run_search(primary_token, require_all=True)
            used_mode = f"Primary Entity Fallback ('{tokens[0]}')"

        if not (m_res or c_res or e_res or s_res or l_res):
            return f"No archived records found matching query terms: {', '.join(tokens)}."

        res = f"=== ARCHIVE SEARCH RESULTS FOR '{query}' ({used_mode}) ===\n"
        
        # Format Core Memory
        if m_res:
            res += "--- [Core Memory: Major Campaign Information] ---\n"
            for m in m_res:
                content_preview = m.content[:300] + ("..." if len(m.content) > 300 else "")
                res += f"- [{m.category}] {m.title}: {content_preview}\n"
            res += "\n"

        # Format Companions
        if c_res:
            res += "--- [Companions & Sidekicks] ---\n"
            for c in c_res:
                sheet_preview = (c.stat_sheet or "")[:300] + ("..." if len(c.stat_sheet or "") > 300 else "")
                res += f"- {c.name}: {sheet_preview}\n"
            res += "\n"

        # Format Entities
        if e_res:
            res += "--- [NPCs & Bestiary] ---\n"
            for e in e_res:
                cr_val = e.stat_block.get("cr", "1") if getattr(e, 'stat_block', None) else "Unknown"
                desc = getattr(e, 'description', '') or ''
                desc_str = f"Appearance: {desc[:200]}... " if desc else ""
                secrets = e.hidden_secrets or ""
                secrets_str = f"Secrets: {secrets[:200]}..." if secrets else ""
                combined_preview = (desc_str + secrets_str).strip() or "No additional lore"
                res += f"- {e.name} (CR {cr_val}, Status: {e.status}): {combined_preview}\n"
            res += "\n"

        # Format Story Nodes
        if s_res:
            res += "--- [Locations & Party Assets] ---\n"
            for s in s_res:
                desc = s.description or "No description"
                desc_preview = desc[:200] + ("..." if len(desc) > 200 else "")
                res += f"- {s.name} ({s.region}, Status: {s.status}): {desc_preview}\n"
            res += "\n"

        # Format Session Logs (Chronological, Sentence-Level, Capped)
        if l_res:
            res += "--- [Historical Session Recaps] ---\n"
            l_res.sort(key=parse_session_sort_key)
            active_tokens_lower = [t.lower() for t in tokens]
            session_entries = 0
            for log in l_res:
                if session_entries >= 50:
                    res += "- ... [Additional matching sessions truncated for brevity]\n"
                    break
                recap = log.generated_recap or ""
                # Split into sentences
                sentences = re.split(r'(?<=[.!?])\s+', recap)
                matching = []
                for s in sentences:
                    s_clean = s.strip().replace("\n", " ")
                    if any(t in s_clean.lower() for t in active_tokens_lower):
                        matching.append(s_clean)
                        if len(matching) >= 2:
                            break
                if matching:
                    res += f"- [Session {log.session_number}]:\n"
                    for m_sent in matching:
                        res += f"    \"{m_sent}\"\n"
                    session_entries += 1
                elif len(recap) > 0:
                    preview = recap[:250].strip().replace("\n", " ") + "..."
                    res += f"- [Session {log.session_number}]: \"{preview}\"\n"
                    session_entries += 1

        # Budget cap overall output to ~8000 chars (safe for Gemini 3.5 context)
        if len(res) > 8000:
            res = res[:7950] + "\n... [Remaining search results truncated to preserve context budget]"

        return res

    def delete_session_log(self, session_number: str) -> str:
        """Deletes a session log recap from the database.
        Args:
            session_number: The session number (e.g. '39').
        """
        log = self.db.query(SessionLog).filter_by(campaign_id=self.campaign_id, session_number=session_number).first()
        if not log:
            return f"Error: Session log '{session_number}' not found."
            
        self.db.delete(log)
        self.db.commit()
        return f"Successfully deleted Session {session_number} log from the database."

    def update_session_recap(self, session_number: str, generated_recap: str) -> str:
        """Stages a proposal to save or update a session log recap in Campaign Memory.
        Args:
            session_number: The session number (e.g. '41', '42').
            generated_recap: The complete theatrical session recap text.
        """
        self.propose_memory_update(
            section="Session Recaps",
            target_name=f"Session {session_number}",
            action="update",
            proposed_content=generated_recap.strip(),
            summary_of_change=f"Update narrative recap for Session {session_number}."
        )
        return (
            f"Staged a memory proposal to update Session {session_number} recap. "
            f"Present the complete recap inside a Markdown code block (```markdown) and ask for explicit GM approval before saving."
        )

    def get_session_recap(self, session_number: str) -> str:
        """Retrieves the full recap for a specific session number. Use this whenever the GM asks about an older session or events from a specific session number not in active memory.
        Args:
            session_number: The session number to retrieve (e.g. '39', '40', '12').
        """
        import re
        clean_num = str(session_number).strip()
        num_match = re.search(r'\d+', clean_num)
        extracted = num_match.group() if num_match else clean_num
        
        log = self.db.query(SessionLog).filter(
            SessionLog.campaign_id == self.campaign_id,
            (SessionLog.session_number == clean_num) | (SessionLog.session_number == extracted)
        ).first()
        
        if not log:
            return f"Session recap for Session {session_number} was not found in the campaign records."
        
        return f"=== SESSION {log.session_number} RECAP ===\n{log.generated_recap}"

    def regenerate_session_recap(self, session_number: str, custom_directive: Optional[str] = None) -> str:
        """Regenerates a session's narrative recap from its stored raw transcript (or existing recap text) using the campaign's active Loremaster directives and word-count rules.
        Args:
            session_number: The session number to regenerate (e.g. '43', '21').
            custom_directive: Optional one-time tone or length directive override for the regenerated recap.
        """
        import re
        clean_num = str(session_number).strip()
        num_match = re.search(r'\d+', clean_num)
        extracted = num_match.group() if num_match else clean_num

        log = self.db.query(SessionLog).filter(
            SessionLog.campaign_id == self.campaign_id,
            (SessionLog.session_number == clean_num) | (SessionLog.session_number == extracted)
        ).first()
        if not log:
            return f"Session {session_number} was not found in the campaign records."

        from routes.campaigns import regenerate_session_recap_endpoint, RegenerateSessionRecapRequest
        req = RegenerateSessionRecapRequest(recap_directive=custom_directive) if custom_directive else None
        try:
            res = regenerate_session_recap_endpoint(
                campaign_id=str(self.campaign_id),
                session_number=str(log.session_number),
                payload=req,
                db=self.db
            )
            src_label = "saved raw transcript" if res.get("used_raw_transcript") else "existing session text"
            return (
                f"Successfully regenerated Session {log.session_number} recap from {src_label} "
                f"({res.get('body_word_count')} body words / {res.get('total_word_count')} total words):\n\n"
                f"{res.get('recap')}"
            )
        except Exception as e:
            detail = getattr(e, "detail", str(e))
            return f"Failed to regenerate Session {log.session_number} recap: {detail}"

    def update_campaign_properties(self, party_level: Optional[str] = None, active_ruleset: Optional[str] = None) -> str:
        """Updates general campaign properties like the average party level or active ruleset.
        Args:
            party_level: The new average party level (e.g. 'Level 9', 'Tier 2 (Level 9)').
            active_ruleset: The new ruleset name (e.g. 'D&D 5.5e (2024 Revision)', 'Pathfinder 2e').
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign:
            return "Error: Campaign not found."
            
        updates = []
        if party_level is not None:
            old_level = campaign.party_level
            campaign.party_level = party_level
            updates.append(f"party level changed from '{old_level}' to '{party_level}'")
        if active_ruleset is not None:
            old_ruleset = campaign.active_ruleset
            campaign.active_ruleset = active_ruleset
            updates.append(f"ruleset changed from '{old_ruleset}' to '{active_ruleset}'")
            
        if not updates:
            return "No campaign updates requested."
            
        self.db.commit()
        from routes.campaigns import sync_campaign_to_disk
        sync_campaign_to_disk(str(self.campaign_id), self.db)
        return f"Successfully updated campaign properties: {', '.join(updates)}."

    def create_monster(self, name: str, cr: str, description: str, gm_secrets: Optional[str] = None, vtt_markdown: Optional[str] = None) -> str:
        """Creates a new monster or combat NPC in the campaign bestiary, calculates ruleset mechanics, and saves the stat block.
        Args:
            name: The name of the monster or NPC (e.g. 'Brier Hound', 'Shadow Witch').
            cr: The challenge rating (e.g. '1/4', '1', '5', '8').
            description: Observable appearance, physical traits, demeanor, or combat tactics.
            gm_secrets: Optional private GM secrets or hidden lore (GM eyes only).
            vtt_markdown: Optional complete VTT Markdown stat block sheet. When provided, saves instantly without secondary generation delays.
        """
        from agents.gm_assistant import GMAssistantAgent
        
        stat_block = None
        if vtt_markdown and ("Armor Class" in vtt_markdown or "Hit Points" in vtt_markdown or "AC" in vtt_markdown):
            parsed = GMAssistantAgent.parse_vtt_markdown_to_dict(vtt_markdown)
            stat_block = {
                "name": parsed.get("name") or name.strip(),
                "cr": str(parsed.get("cr") or cr),
                "size": parsed.get("size", "Medium"),
                "type": parsed.get("type", "creature"),
                "alignment": parsed.get("alignment", "unaligned"),
                "ac": parsed.get("ac", 10),
                "armor_type": parsed.get("armor_type", ""),
                "hp": parsed.get("hp", 10),
                "hp_formula": parsed.get("hp_formula", ""),
                "speed": parsed.get("speed", "30 ft."),
                "stats": parsed.get("stats", {"STR": 10, "DEX": 10, "CON": 10, "INT": 10, "WIS": 10, "CHA": 10}),
                "saving_throws": parsed.get("saving_throws", ""),
                "skills": parsed.get("skills", ""),
                "damage_vulnerabilities": parsed.get("damage_vulnerabilities", ""),
                "damage_resistances": parsed.get("damage_resistances", ""),
                "damage_immunities": parsed.get("damage_immunities", ""),
                "condition_immunities": parsed.get("condition_immunities", ""),
                "senses": parsed.get("senses", ""),
                "languages": parsed.get("languages", ""),
                "proficiency_bonus": parsed.get("proficiency_bonus", "+2"),
                "traits": parsed.get("traits", []),
                "actions": parsed.get("actions", []),
                "reactions": parsed.get("reactions", []),
                "bonus_actions": parsed.get("bonus_actions", []),
                "legendary_actions": parsed.get("legendary_actions", []),
                "spellcasting": parsed.get("spellcasting", ""),
                "physical_description": parsed.get("physical_description") or description,
                "vtt_markdown": vtt_markdown.strip()
            }
        else:
            from services.prompt_compiler import compile_agent_system_prompt
            try:
                smith_info = compile_agent_system_prompt(self.campaign_id, "the_smith", self.db)
                smith_prompt = smith_info.get("compiled_prompt")
            except Exception:
                directive = self.db.query(AgentDirective).filter_by(campaign_id=self.campaign_id, agent_name="the_smith").first()
                smith_prompt = directive.system_prompt if directive else None
            campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
            smith = GMAssistantAgent(smith_system_prompt=smith_prompt, api_key=resolve_campaign_api_key(campaign))
            stat_block = smith.generate_monster_stat_block(name, cr, description, self.db)

        if isinstance(stat_block, dict) and "entity_type" not in stat_block:
            stat_block["entity_type"] = "monster"
            
        existing = self.db.query(Entity).filter(Entity.campaign_id == self.campaign_id, Entity.name.ilike(name.strip())).first()
        if existing:
            old_sb = dict(existing.stat_block or {})
            if "entity_type" in old_sb and isinstance(stat_block, dict):
                stat_block["entity_type"] = old_sb["entity_type"]
            existing.stat_block = stat_block
            existing.description = description or existing.description
            if gm_secrets:
                existing.hidden_secrets = gm_secrets
            flag_modified(existing, "stat_block")
            entity = existing
        else:
            entity = Entity(
                id=uuid.uuid4(),
                campaign_id=self.campaign_id,
                name=name.strip(),
                status="Prepped",
                stat_block=stat_block,
                description=description,
                hidden_secrets=gm_secrets or ""
            )
            self.db.add(entity)
        
        self.db.commit()
        
        # Sync to disk
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in create_monster: {e}")
            
        return f"Successfully created monster '{entity.name}' (CR {stat_block.get('cr', cr)}) in the Bestiary!\n\n```markdown\n{stat_block.get('vtt_markdown', '')}\n```"

    def modify_monster(
        self,
        name: str,
        modification_instructions: str,
        new_cr: Optional[str] = None,
        vtt_markdown: Optional[str] = None,
        description: Optional[str] = None,
        gm_secrets: Optional[str] = None
    ) -> str:
        """Modifies an existing monster or NPC stat block and/or description in the bestiary (e.g., buffing HP, adding legendary actions, changing CR, rebalancing, or updating physical appearance/gender/sensory details).
        Args:
            name: The exact or partial name of the existing monster (e.g. 'Obsidian Golem' or 'Sky Siren').
            modification_instructions: What to change (e.g. 'Add Legendary Resistance 3/Day and buff HP by +30', or 'Specify that she is female and describe her as beautiful and horrifying').
            new_cr: The new CR if changing (optional).
            vtt_markdown: Optional complete updated VTT Markdown sheet. When provided, updates immediately without secondary generation delays.
            description: Optional updated physical description, appearance, demeanor, gender, or sensory lore for the creature.
            gm_secrets: Optional updated GM secrets or confidential plot notes.
        """
        entity = self.db.query(Entity).filter(Entity.campaign_id == self.campaign_id, Entity.name.ilike(f"%{name}%")).first()
        if not entity:
            return f"Error: Monster/NPC '{name}' was not found in the Bestiary."
            
        from agents.gm_assistant import GMAssistantAgent

        old_sb = dict(entity.stat_block or {})
        has_existing_stats = bool(old_sb.get("vtt_markdown") or old_sb.get("actions") or old_sb.get("hp"))
        mech_pattern = re.compile(
            r"\b(?:hp|hit points|ac|armor class|cr|challenge|attack|attacks|damage|trait|traits|"
            r"action|actions|reaction|reactions|bonus action|bonus actions|legendary|spell|spells|"
            r"save|saves|saving throw|speed|stat|stats|str|dex|con|int|wis|cha|buff|nerf|scale|rebalance)\b",
            re.IGNORECASE,
        )
        is_desc_only = (
            not vtt_markdown
            and not new_cr
            and bool((description and description.strip()) or (gm_secrets and gm_secrets.strip()))
            and not mech_pattern.search(modification_instructions or "")
            and has_existing_stats
        )

        if vtt_markdown and ("Armor Class" in vtt_markdown or "Hit Points" in vtt_markdown or "AC" in vtt_markdown):
            parsed = GMAssistantAgent.parse_vtt_markdown_to_dict(vtt_markdown)
            sb = dict(old_sb)
            sb.update(parsed)
            sb["vtt_markdown"] = vtt_markdown.strip()
            if new_cr:
                sb["cr"] = str(new_cr)
            elif "cr" in parsed:
                sb["cr"] = str(parsed["cr"])
            updated_sb = sb
        elif is_desc_only:
            updated_sb = dict(old_sb)
        else:
            from services.prompt_compiler import compile_agent_system_prompt
            try:
                smith_info = compile_agent_system_prompt(self.campaign_id, "the_smith", self.db)
                smith_prompt = smith_info.get("compiled_prompt")
            except Exception:
                directive = self.db.query(AgentDirective).filter_by(campaign_id=self.campaign_id, agent_name="the_smith").first()
                smith_prompt = directive.system_prompt if directive else None
            campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
            smith = GMAssistantAgent(smith_system_prompt=smith_prompt, api_key=resolve_campaign_api_key(campaign))

            sb = dict(old_sb)
            if new_cr:
                sb["cr"] = str(new_cr)

            updated_sb = smith.modify_monster_stat_block(entity.name, sb, modification_instructions, self.db)

        for preserved_key in (
            "portrait_url",
            "token_url",
            "local_portrait_url",
            "local_token_url",
            "cloud_portrait_url",
            "cloud_token_url",
            "entity_type",
            "aliases",
            "location",
        ):
            if preserved_key in old_sb and not updated_sb.get(preserved_key):
                updated_sb[preserved_key] = old_sb[preserved_key]

        if description and description.strip():
            entity.description = description.strip()
            updated_sb["physical_description"] = entity.description
        elif "physical_description" in updated_sb and updated_sb["physical_description"]:
            entity.description = updated_sb["physical_description"].strip()

        if gm_secrets and gm_secrets.strip():
            entity.hidden_secrets = gm_secrets.strip()

        entity.stat_block = dict(updated_sb)
        flag_modified(entity, "stat_block")
        self.db.commit()

        # Sync to disk
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in modify_monster: {e}")

        vtt_out = (updated_sb.get("vtt_markdown") or "").strip()
        if vtt_out:
            return f"Successfully modified monster '{entity.name}' in the Bestiary!\n\n```markdown\n{vtt_out}\n```"
        return f"Successfully modified monster '{entity.name}' in the Bestiary!"

    def delete_monster_by_name(self, name: str) -> str:
        """Deletes a monster or NPC from the campaign bestiary by name.
        Args:
            name: The name of the monster to delete.
        """
        entity = self.db.query(Entity).filter(Entity.campaign_id == self.campaign_id, Entity.name.ilike(f"%{name}%")).first()
        if not entity:
            return f"Error: Monster '{name}' not found."
            
        entity_name = entity.name
        self.db.delete(entity)
        self.db.commit()
        
        # Sync to disk
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in delete_monster: {e}")
            
        return f"Successfully deleted monster '{entity_name}' from the Bestiary."

    def list_bestiary_monsters(
        self,
        cr: Optional[str] = None,
        search_term: Optional[str] = None,
        include_major: bool = False,
        include_npcs: bool = False
    ) -> str:
        """Lists and filters creatures from the Campaign Bestiary database to evaluate existing stat blocks for reuse.
        By default, excludes NPCs and Starred / Major entities (★) unless specifically requested via include_major or include_npcs.

        Args:
            cr: Optional challenge rating filter (e.g. '1/4', '1', '5', '8').
            search_term: Optional keyword to filter monster names, types, or descriptions (e.g. 'Wolf', 'Undead', 'Fiend', 'Beast').
            include_major: Whether to include Starred / Major campaign entities (★). Defaults to False to protect unique storyline bosses/creatures. Only set True when the GM explicitly requests that specific major creature in their prompt.
            include_npcs: Whether to include NPCs. Defaults to False to protect friendly/neutral storyline NPCs. Only set True when the GM explicitly requests an NPC in combat.
        """
        from routes.mechanics import extract_cr_and_vtt

        query = self.db.query(Entity).filter(Entity.campaign_id == self.campaign_id)
        entities = query.order_by(Entity.name.asc()).all()

        matched = []
        for e in entities:
            # Check major/starred status
            is_major = bool(getattr(e, "is_major", False))
            if is_major and not include_major:
                continue

            sb = e.stat_block or {}
            inferred_type = infer_entity_type(e)
            is_npc = inferred_type == "npc" or (e.status or "").lower() == "npc"
            if is_npc and not include_npcs:
                continue

            has_stats = bool(
                sb.get("cr")
                or sb.get("vtt_markdown")
                or sb.get("actions")
                or sb.get("hp")
                or sb.get("hp_avg")
                or sb.get("adjusted_hp")
            )

            # CR filter
            ent_cr, vtt = extract_cr_and_vtt(e)
            if cr is not None and str(cr).strip():
                if not has_stats:
                    continue
                target_cr = str(cr).strip().lower()
                cur_cr = ent_cr.strip().lower()
                if cur_cr != target_cr:
                    continue

            # Search term filter
            if search_term is not None and search_term.strip():
                st = search_term.strip().lower()
                name_match = st in e.name.lower()
                desc_match = bool(e.description and st in e.description.lower())
                type_match = bool(sb.get("type") and st in str(sb.get("type")).lower())
                size_match = bool(sb.get("size") and st in str(sb.get("size")).lower())
                if not (name_match or desc_match or type_match or size_match):
                    continue

            matched.append((e, ent_cr, sb, is_major, is_npc, has_stats))

        if not matched:
            filters = []
            if cr:
                filters.append(f"CR '{cr}'")
            if search_term:
                filters.append(f"search '{search_term}'")
            if not include_major:
                filters.append("excluding Major/Starred (★)")
            if not include_npcs:
                filters.append("excluding NPCs")
            filter_str = f" matching {', '.join(filters)}" if filters else ""
            return f"No Bestiary creatures found{filter_str} in this campaign. You may forge a new creature with `create_monster`."

        lines = [f"### Campaign Bestiary Creatures ({len(matched)} found):\n"]
        for e, ent_cr, sb, is_maj, is_n, has_st in matched:
            size = sb.get("size", "Medium")
            ctype = sb.get("type", "creature")
            ac = sb.get("ac") or sb.get("adjusted_ac") or 10
            hp = sb.get("hp") or sb.get("hp_avg") or sb.get("adjusted_hp") or 10
            star_tag = " ★ [MAJOR]" if is_maj else ""
            npc_tag = " [NPC]" if is_n else ""
            desc = (e.description or "").strip()
            desc_snip = f" — {desc[:80]}..." if len(desc) > 80 else (f" — {desc}" if desc else "")
            if not has_st:
                lines.append(f"- **{e.name}**{star_tag}{npc_tag} ([Unstatted Lore Entry]){desc_snip}")
            else:
                has_vtt = " [VTT Ready]" if sb.get("vtt_markdown") else ""
                lines.append(f"- **{e.name}**{star_tag}{npc_tag} (CR {ent_cr}, {size} {ctype}, AC {ac}, HP {hp}{has_vtt}){desc_snip}")

        return "\n".join(lines)

    def upload_creature_asset_to_cloud(self, monster_name: str) -> str:
        """Uploads the local portrait and circular token for a monster to the configured cloud storage bucket (AWS S3, R2, etc.) for direct use in AboveVTT and other virtual tabletops.
        Args:
            monster_name: The name of the monster in the Bestiary to push to cloud storage.
        """
        entity = self.db.query(Entity).filter(
            Entity.campaign_id == self.campaign_id,
            Entity.name.ilike(f"%{monster_name}%")
        ).first()
        if not entity:
            return f"Error: Monster '{monster_name}' not found in the Bestiary."

        from services.storage import get_campaign_storage_provider, LocalStorageProvider
        from routes.assets import resolve_local_image_path
        storage = get_campaign_storage_provider(self.campaign_id, self.db)
        if not storage.is_configured() or isinstance(storage, LocalStorageProvider):
            return "Error: Cloud storage is not configured for this campaign. Please configure your bucket and credentials in Campaign Settings -> Cloud Storage."

        sb = dict(entity.stat_block or {})
        p_url = sb.get("local_portrait_url") or sb.get("portrait_url")
        t_url = sb.get("local_token_url") or sb.get("token_url")
        synced = []

        if p_url and p_url.startswith("/static/"):
            sb["local_portrait_url"] = p_url
            local_p = resolve_local_image_path(p_url)
            if local_p and os.path.exists(local_p):
                try:
                    cloud_p = storage.upload_file(local_p, category="creature_art")
                    sb["cloud_portrait_url"] = cloud_p
                    sb["portrait_url"] = p_url  # In-app display always stays local
                    synced.append(f"Portrait: {cloud_p}")
                except Exception as e:
                    synced.append(f"Portrait upload failed: {e}")

        if t_url and t_url.startswith("/static/"):
            sb["local_token_url"] = t_url
            local_t = resolve_local_image_path(t_url)
            if local_t and os.path.exists(local_t):
                try:
                    cloud_t = storage.upload_file(local_t, category="creature_tokens")
                    sb["cloud_token_url"] = cloud_t
                    sb["token_url"] = t_url  # In-app display always stays local
                    synced.append(f"Token: {cloud_t}")
                except Exception as e:
                    synced.append(f"Token upload failed: {e}")

        if not synced:
            return f"Monster '{entity.name}' already has cloud URLs or has no generated visual assets yet."

        target_vtt_token = sb.get("cloud_token_url") or sb.get("token_url")
        if target_vtt_token and sb.get("vtt_markdown"):
            md = sb["vtt_markdown"]
            lines = md.split("\n\n", 1)
            if len(lines) > 1 and lines[0].startswith("![Token]"):
                sb["vtt_markdown"] = f"![Token]({target_vtt_token})\n\n{lines[1]}"

        entity.stat_block = sb
        flag_modified(entity, "stat_block")
        self.db.commit()

        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in upload_creature_asset_to_cloud: {e}")

        res = f"Successfully pushed visual assets for **{entity.name}** to cloud storage!\n\n"
        for s in synced:
            res += f"- {s}\n"
        res += "\n*In-app display remains on fast local storage to conserve cloud bandwidth. These public cloud URLs are saved on the creature record for VTT use (AboveVTT, Foundry VTT, Roll20, or Owlbear Rodeo).*"
        return res

    def delete_creature_cloud_assets(self, monster_name: str) -> str:
        """Deletes the remote cloud assets (S3/R2) for a monster, freeing cloud storage, and reverts its VTT markdown to local URLs.
        Args:
            monster_name: The name of the monster in the Bestiary whose cloud assets should be deleted.
        """
        entity = self.db.query(Entity).filter(
            Entity.campaign_id == self.campaign_id,
            Entity.name.ilike(f"%{monster_name}%")
        ).first()
        if not entity:
            return f"Error: Monster '{monster_name}' not found in the Bestiary."

        from services.storage import get_campaign_storage_provider, LocalStorageProvider
        storage = get_campaign_storage_provider(self.campaign_id, self.db)
        if not storage.is_configured() or isinstance(storage, LocalStorageProvider):
            return "Error: Cloud storage is not configured for this campaign."

        sb = dict(entity.stat_block or {})
        cloud_p = sb.pop("cloud_portrait_url", None)
        cloud_t = sb.pop("cloud_token_url", None)
        deleted = []

        if cloud_p:
            try:
                storage.delete_file_by_url(cloud_p)
                deleted.append(f"Remote portrait ({cloud_p}) deleted.")
            except Exception as e:
                deleted.append(f"Failed to delete cloud portrait: {e}")

        if cloud_t:
            try:
                storage.delete_file_by_url(cloud_t)
                deleted.append(f"Remote token ({cloud_t}) deleted.")
            except Exception as e:
                deleted.append(f"Failed to delete cloud token: {e}")

        if sb.get("local_portrait_url"):
            sb["portrait_url"] = sb["local_portrait_url"]
        if sb.get("local_token_url"):
            sb["token_url"] = sb["local_token_url"]

        target_token = sb.get("token_url")
        if target_token and sb.get("vtt_markdown"):
            md = sb["vtt_markdown"]
            lines = md.split("\n\n", 1)
            if len(lines) > 1 and lines[0].startswith("![Token]"):
                sb["vtt_markdown"] = f"![Token]({target_token})\n\n{lines[1]}"

        entity.stat_block = sb
        flag_modified(entity, "stat_block")
        self.db.commit()

        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in delete_creature_cloud_assets: {e}")

        if not deleted:
            return f"No cloud assets were active for monster '{entity.name}'."

        res = f"Successfully removed cloud assets for **{entity.name}** and reverted to local storage!\n\n"
        for d in deleted:
            res += f"- {d}\n"
        return res

    def link_or_forge_prep_card_monster(self, card_title_or_id: str, monster_name: str, cr: Optional[str] = None) -> str:
        """Finds or forges a standalone monster stat block in the Bestiary for an adversary mentioned in a session prep card.
        If a matching monster already exists in the Bestiary, links and reuses that record. Otherwise, generates and saves a standalone stat block.
        Args:
            card_title_or_id: The title or ID of the prep card (e.g. 'Sahuagin Ambush at Low Tide').
            monster_name: The name of the creature (e.g. 'Reef Shark', 'Sahuagin Scout').
            cr: Challenge rating (e.g. '1/2', '2', '5'). If omitted, automatically scales to party level.
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign:
            return "Campaign not found."

        # Check existing Bestiary entity
        existing = self.db.query(Entity).filter(
            Entity.campaign_id == self.campaign_id,
            Entity.name.ilike(monster_name.strip())
        ).first()

        if existing:
            sb = existing.stat_block or {}
            vtt = sb.get("vtt_markdown") or ""
            actions = sb.get("actions") or []
            is_hollow = (not actions) and (sb.get("ac") == 10) and (sb.get("hp") == 10) and ("ACTIONS" not in vtt.upper())
            if not is_hollow:
                return f"Found existing Bestiary entry for '{existing.name}' (CR {sb.get('cr', 'Unknown')}). Reused without duplicate entry.\n\n```markdown\n{vtt}\n```"

        # Find card if available
        card_obj = {"title": card_title_or_id, "description": "", "mechanical_notes": ""}
        if campaign.brainstorm_state:
            try:
                state_data = json.loads(campaign.brainstorm_state)
                for c in state_data.get("cards", []):
                    if c.get("id") == card_title_or_id or c.get("title", "").lower() == card_title_or_id.lower():
                        card_obj = c
                        break
            except Exception:
                pass

        m_cr = cr or "1"
        from agents.gm_assistant import GMAssistantAgent
        from routes.mechanics import extract_cr_and_vtt
        from services.prompt_compiler import compile_agent_system_prompt

        try:
            smith_info = compile_agent_system_prompt(self.campaign_id, "the_smith", self.db)
            smith_prompt = smith_info.get("compiled_prompt")
        except Exception:
            smith_prompt = None

        campaign_context = {
            "name": campaign.name,
            "party_level": campaign.party_level,
            "active_ruleset": campaign.active_ruleset
        }
        smith = GMAssistantAgent(smith_system_prompt=smith_prompt, api_key=resolve_campaign_api_key(campaign))
        stat_block = smith.forge_single_monster_for_card(campaign_context, card_obj, monster_name.strip(), m_cr, self.db)
        if isinstance(stat_block, dict) and "entity_type" not in stat_block:
            stat_block["entity_type"] = "monster"

        entity = existing if existing else Entity(
            id=uuid.uuid4(),
            campaign_id=self.campaign_id,
            name=monster_name.strip(),
            status="Prepped",
            hidden_secrets=f"Prep Card: {card_obj.get('title')} ({card_obj.get('step_type', 'Encounter')})"
        )

        # Preserve existing visual assets
        if existing and existing.stat_block:
            old_sb = existing.stat_block
            for asset_key in ["portrait_url", "token_url", "local_portrait_url", "local_token_url", "cloud_portrait_url", "cloud_token_url", "entity_type"]:
                if asset_key in old_sb and asset_key not in stat_block:
                    stat_block[asset_key] = old_sb[asset_key]

        entity.stat_block = stat_block
        entity.description = f"Adversary from session prep: '{card_obj.get('title')}'."
        if not existing:
            self.db.add(entity)
        self.db.commit()
        self.db.refresh(entity)

        cr_val, vtt = extract_cr_and_vtt(entity)
        if not stat_block.get("vtt_markdown"):
            stat_block["vtt_markdown"] = vtt
            entity.stat_block = stat_block
            self.db.commit()

        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in link_or_forge_prep_card_monster: {e}")

        return f"Successfully forged standalone monster '{entity.name}' (CR {cr_val}) in Campaign Bestiary!\n\n```markdown\n{vtt}\n```"

    def generate_creature_visual_options(self, prompt: str, creature_name: Optional[str] = None, asset_mode: str = "token") -> str:
        """Triggers the single-call 3x3 multipane Gemini/Imagen pipeline to generate 9 visual options (512x512px) in the Art Studio preview grid.
        Args:
            prompt: The descriptive visual prompt to feed to the image generator (e.g. 'A shadowy green hag with spider legs' or 'Top-down spiked pit trap with rusted iron grates').
            creature_name: Optional name of the NPC or Bestiary creature to automatically incorporate their recorded physical appearance from memory.
            asset_mode: Type of VTT art to generate: 'token' (Creature Portrait & VTT Token), 'map_object' (Map Object / Prop Token), 'trap' (Trap / Hazard Overlay), 'loot_item' (Loot / Magic Item Icon), or 'aoe_marker' (Spell / AoE / Map Marker). Defaults to 'token'.
        """
        final_prompt = prompt.strip()
        if creature_name:
            ent = self.db.query(Entity).filter(Entity.campaign_id == self.campaign_id, Entity.name.ilike(f"%{creature_name.strip()}%")).first()
            if ent and ent.description:
                final_prompt = f"{ent.description.strip()}. {final_prompt}".strip()

        clean_mode = (asset_mode or "token").strip().lower()
        if clean_mode not in ("token", "map_object", "trap", "loot_item", "aoe_marker"):
            clean_mode = "token"

        try:
            from routes.assets import generate_multipane_options, BillingRequiredException
            options = generate_multipane_options(
                prompt=final_prompt,
                campaign_id=self.campaign_id,
                db=self.db,
                asset_mode=clean_mode
            )
            self.generated_options = options
            options_list = "\n".join([f"- {opt}" for opt in options])
            return f"IMAGE_OPTIONS_GENERATED:\n{options_list}\n\nI have triggered the 3x3 multipane generator ({clean_mode} mode)! {len(options)} visual preview options for prompt '{final_prompt}' are now loaded in the Art Studio grid below."
        except BillingRequiredException:
            return (
                "💳 **Image Generation Requires a Billing-Enabled API Key:**\n\n"
                "Google GenAI visual models require a billing-enabled Google AI Studio project (~$0.03 per 3x3 grid).\n\n"
                "• **Text Features Are 100% Free:** The Loremaster and The Smith remain completely free with your current key.\n"
                "• **Safe Budgeting:** You can enable image generation by adding a card in [Google AI Studio](https://aistudio.google.com/) and setting a **$2 to $5 monthly budget limit** in [Google Cloud Console](https://console.cloud.google.com/billing) to prevent unexpected charges."
            )
        except Exception as e:
            return f"Error executing image generation: {str(e)}"

    def list_vtt_map_assets(self, asset_type: Optional[str] = None) -> str:
        """Lists all saved non-creature VTT map objects, traps, loot icons, and AoE markers in the campaign's VTT Assets Library.
        Args:
            asset_type: Optional filter: 'map_object', 'trap', 'loot_item', or 'aoe_marker'. Omit to list all types.
        """
        query = self.db.query(VttAsset).filter(VttAsset.campaign_id == self.campaign_id)
        if asset_type and asset_type.strip().lower() in ("map_object", "trap", "loot_item", "aoe_marker"):
            query = query.filter(VttAsset.asset_type == asset_type.strip().lower())
        assets = query.order_by(VttAsset.created_at.desc()).all()
        if not assets:
            return "The Map Objects, Traps & VTT Assets Library is currently empty."
        lines = ["SAVED VTT MAP OBJECTS, TRAPS & ASSETS LIBRARY:"]
        for idx, va in enumerate(assets, 1):
            cloud_url = va.cloud_token_url or va.cloud_image_url
            local_url = va.local_token_url or va.token_url or va.local_image_url or va.image_url
            cloud_info = f"Cloud URL: {cloud_url}" if cloud_url else f"Local Only ({local_url})"
            lines.append(f"{idx}. [{va.asset_type}] **{va.name}** — {va.description or 'No description'} | {cloud_info}")
        return "\n".join(lines)

    def create_vtt_map_asset(self, name: str, asset_type: str, description: str, crop_circular: bool = False) -> str:
        """Generates a VTT map asset (map object, trap, loot icon, or AoE marker) via 3x3 multipane generation and saves it into the Map Objects, Traps & VTT Assets Library.
        Args:
            name: The display name of the asset (e.g. 'Spiked Pit Trap', 'Arcane Brazier', 'Vorpal Greatsword', 'Fireball 20ft Sphere').
            asset_type: Category of asset: 'map_object', 'trap', 'loot_item', or 'aoe_marker'.
            description: Detailed visual prompt describing the object, trap, loot item, or marker.
            crop_circular: Set True to crop a 128x128 circular token for VTT placement, or False to keep the full 512x512 square tile/overlay.
        """
        clean_name = (name or "").strip() or "Untitled VTT Asset"
        clean_type = (asset_type or "map_object").strip().lower()
        if clean_type not in ("map_object", "trap", "loot_item", "aoe_marker"):
            clean_type = "map_object"
        clean_desc = (description or clean_name).strip()

        try:
            from routes.assets import (
                generate_multipane_options,
                crop_circular_token,
                _upload_vtt_asset_files_to_cloud,
                cleanup_old_generated_images,
                BillingRequiredException
            )
            from services.storage import get_campaign_storage_provider, LocalStorageProvider
            from routes.campaigns import sync_campaign_to_disk

            options = generate_multipane_options(
                prompt=clean_desc,
                campaign_id=self.campaign_id,
                db=self.db,
                asset_mode=clean_type
            )
            self.generated_options = options
            if not options:
                return f"Error: Failed to generate visual options for '{clean_name}'."

            img_url = options[0]
            tok_url = img_url
            if crop_circular:
                try:
                    tok_url = crop_circular_token(img_url)
                except Exception as crop_err:
                    print(f"[Chat VTT Tool] Circular crop fallback for '{clean_name}': {crop_err}")
                    tok_url = img_url

            va = self.db.query(VttAsset).filter(
                VttAsset.campaign_id == self.campaign_id,
                VttAsset.name.ilike(clean_name),
                VttAsset.asset_type == clean_type
            ).first()

            if not va:
                va = VttAsset(
                    campaign_id=self.campaign_id,
                    name=clean_name,
                    asset_type=clean_type,
                    description=clean_desc,
                    image_url=img_url,
                    token_url=tok_url,
                    local_image_url=img_url,
                    local_token_url=tok_url
                )
                self.db.add(va)
            else:
                va.description = clean_desc
                va.image_url = img_url
                va.token_url = tok_url
                va.local_image_url = img_url
                va.local_token_url = tok_url

            campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
            storage = get_campaign_storage_provider(self.campaign_id, self.db)
            cfg = dict((campaign.cloud_storage_config if campaign else None) or {})
            if storage.is_configured() and not isinstance(storage, LocalStorageProvider) and bool(cfg.get("auto_upload_on_save", False)):
                _upload_vtt_asset_files_to_cloud(va, storage)

            self.db.commit()
            self.db.refresh(va)
            cleanup_old_generated_images(self.db)
            try:
                sync_campaign_to_disk(self.campaign_id, self.db)
            except Exception as sync_err:
                print(f"Disk sync error in create_vtt_map_asset: {sync_err}")

            cloud_note = f"\n- Cloud URL: {va.cloud_token_url or va.cloud_image_url}" if (va.cloud_token_url or va.cloud_image_url) else ""
            return (
                f"Successfully created and saved VTT asset **{va.name}** (`{va.asset_type}`) in the Map Objects, Traps & VTT Assets Library!\n"
                f"- Local Asset: {va.local_token_url or va.token_url}{cloud_note}\n"
                f"- All {len(options)} multipane variations are also loaded in the Art Studio preview grid if you wish to swap to another quadrant."
            )
        except Exception as e:
            return f"Error creating VTT map asset '{clean_name}': {str(e)}"

    def upload_vtt_asset_to_cloud(self, asset_name: str) -> str:
        """Uploads a saved non-creature VTT asset (map object, trap, loot icon, or AoE marker) from local storage to the campaign's cloud storage bucket (S3/R2) for VTT use.
        Args:
            asset_name: Name of the VTT asset in the Map Objects, Traps & VTT Assets Library.
        """
        va = self.db.query(VttAsset).filter(
            VttAsset.campaign_id == self.campaign_id,
            VttAsset.name.ilike(f"%{asset_name.strip()}%")
        ).first()
        if not va:
            return f"Error: VTT asset '{asset_name}' not found in the Map Objects, Traps & VTT Assets Library."

        from services.storage import get_campaign_storage_provider, LocalStorageProvider
        from routes.assets import _upload_vtt_asset_files_to_cloud
        from routes.campaigns import sync_campaign_to_disk

        storage = get_campaign_storage_provider(self.campaign_id, self.db)
        if not storage.is_configured() or isinstance(storage, LocalStorageProvider):
            return "Error: Cloud storage is not configured for this campaign. Please configure your bucket in Campaign Settings."

        upload_count = _upload_vtt_asset_files_to_cloud(va, storage)
        if upload_count == 0 and not (va.cloud_token_url or va.cloud_image_url):
            return f"Error: Could not locate local image files to upload for VTT asset '{va.name}'."

        self.db.commit()
        self.db.refresh(va)
        try:
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in upload_vtt_asset_to_cloud: {e}")

        cloud_url = va.cloud_token_url or va.cloud_image_url
        return (
            f"Successfully pushed VTT asset **{va.name}** (`{va.asset_type}`) to cloud storage!\n"
            f"- Public VTT URL: {cloud_url}\n"
            f"*In-app display remains on fast local storage (`{va.local_token_url or va.token_url}`) to conserve cloud bandwidth.*"
        )

    def delete_vtt_asset_cloud(self, asset_name: str) -> str:
        """Deletes the remote cloud files (S3/R2) for a saved VTT map asset and reverts it to local-only storage.
        Args:
            asset_name: Name of the VTT asset in the Map Objects, Traps & VTT Assets Library.
        """
        va = self.db.query(VttAsset).filter(
            VttAsset.campaign_id == self.campaign_id,
            VttAsset.name.ilike(f"%{asset_name.strip()}%")
        ).first()
        if not va:
            return f"Error: VTT asset '{asset_name}' not found in the Map Objects, Traps & VTT Assets Library."

        from services.storage import get_campaign_storage_provider, LocalStorageProvider
        from routes.campaigns import sync_campaign_to_disk

        storage = get_campaign_storage_provider(self.campaign_id, self.db)
        urls_to_delete = {u for u in (va.cloud_image_url, va.cloud_token_url) if u}
        if not urls_to_delete:
            return f"VTT asset '{va.name}' has no active cloud files."

        for url in urls_to_delete:
            if storage and not isinstance(storage, LocalStorageProvider):
                try:
                    storage.delete_file_by_url(url)
                except Exception as e:
                    print(f"Failed deleting cloud VTT asset URL {url}: {e}")

        va.cloud_image_url = None
        va.cloud_token_url = None
        if va.local_image_url:
            va.image_url = va.local_image_url
        if va.local_token_url:
            va.token_url = va.local_token_url

        self.db.commit()
        try:
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in delete_vtt_asset_cloud: {e}")

        return f"Successfully deleted cloud files for VTT asset **{va.name}** and reverted to local storage."

    def delete_vtt_map_asset(self, asset_name: str) -> str:
        """Deletes a VTT map asset record from the Map Objects, Traps & VTT Assets Library.
        Args:
            asset_name: Name of the VTT asset to delete.
        """
        va = self.db.query(VttAsset).filter(
            VttAsset.campaign_id == self.campaign_id,
            VttAsset.name.ilike(f"%{asset_name.strip()}%")
        ).first()
        if not va:
            return f"Error: VTT asset '{asset_name}' not found in the Map Objects, Traps & VTT Assets Library."

        deleted_name = va.name
        deleted_type = va.asset_type
        self.db.delete(va)
        self.db.commit()
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in delete_vtt_map_asset: {e}")

        return f"Successfully deleted VTT asset **{deleted_name}** (`{deleted_type}`) from the library."

    def update_forge_workspace(self, name: str, cr: str, description: str, vtt_markdown: Optional[str] = None) -> str:
        """Updates the active Forge monster workspace state for the campaign.
        Args:
            name: The monster or NPC name.
            cr: The challenge rating (e.g. '1/4', '5').
            description: Narrative description of the creature.
            vtt_markdown: Markdown formatted VTT stat block (optional).
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign:
            return "Error: Campaign not found."
            
        existing_vtt = ""
        if campaign.forge_state:
            try:
                existing_data = json.loads(campaign.forge_state)
                existing_vtt = existing_data.get("vtt_markdown", "")
            except Exception:
                pass

        forge_data = {
            "name": name,
            "cr": cr,
            "description": description,
            "vtt_markdown": vtt_markdown if vtt_markdown is not None else existing_vtt
        }
        campaign.forge_state = json.dumps(forge_data)
        self.db.commit()
        
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Disk sync error in update_forge_workspace: {e}")
            
        return f"Successfully updated Forge monster workspace for '{name}' (CR {cr})!"

    def get_session_prep_scratchpad(self) -> str:
        """Retrieves the GM's current prospective session prep cards, scratchpad notes, and compiled Lazy DM one-pager from the Brainstorming Engine workspace.
        Use this when the GM asks what ideas, scenes, secrets, or encounters are currently planned for the upcoming session without treating them as permanent canon.
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign or not campaign.brainstorm_state:
            return "No active session prep cards or scratchpad notes found for this campaign."

        try:
            state_data = json.loads(campaign.brainstorm_state)
            compiled = state_data.get("compiled_one_pager")
            if compiled and compiled.strip():
                return f"CURRENT SESSION PREP SCRATCHPAD (PROSPECTIVE / NON-CANON):\n\n{compiled}"
            cards = state_data.get("cards", [])
            if not cards:
                return "The session prep scratchpad is currently empty."
            lines = ["CURRENT SESSION PREP CARDS (PROSPECTIVE / NON-CANON):"]
            for idx, c in enumerate(cards, 1):
                lines.append(f"{idx}. [{c.get('step_type', 'Scene')}] {c.get('title', '')}: {c.get('description', '')} (Mechanics: {c.get('mechanical_notes', 'N/A')})")
            return "\n\n".join(lines)
        except Exception as e:
            return f"Error reading session prep scratchpad: {str(e)}"

    def add_prep_scratchpad_card(self, step_type: str, title: str, description: str, mechanical_notes: Optional[str] = None) -> str:
        """Adds a new prospective session prep card to the GM's private session prep scratchpad deck.
        Args:
            step_type: Category classification (e.g., 'Potential Scene', 'Combat / Encounter', 'Social / NPC', 'Exploration / Location', 'Secret / Clue', 'Hazard / Dilemma', 'Strong Start', 'Side Hook', 'Custom / Other').
            title: Vivid, concise title of the prep beat.
            description: Narrative details, atmospheric sensory elements, and situation (2-4 sentences).
            mechanical_notes: Suggested skill checks, DCs, hazards, or creature suggestions.
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign:
            return "Campaign not found."

        try:
            state_data = json.loads(campaign.brainstorm_state) if campaign.brainstorm_state else {"cards": [], "notes": "", "compiled_one_pager": ""}
            cards = state_data.get("cards", [])
            new_card = {
                "id": f"card-{uuid.uuid4().hex[:8]}",
                "step_type": step_type.strip(),
                "title": title.strip(),
                "description": description.strip(),
                "mechanical_notes": (mechanical_notes or "").strip(),
                "prompt": ""
            }
            cards.append(new_card)
            state_data["cards"] = cards
            from routes.story import _format_cards_to_markdown
            state_data["compiled_one_pager"] = _format_cards_to_markdown(cards, campaign.name)
            campaign.brainstorm_state = json.dumps(state_data)
            self.db.commit()
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
            return f"Successfully added prospective prep card '[{new_card['step_type']}] {new_card['title']}' to the private GM prep scratchpad!"
        except Exception as e:
            return f"Failed to add prep card: {str(e)}"

    def update_prep_scratchpad_card(self, card_title_or_id: str, title: Optional[str] = None, step_type: Optional[str] = None, description: Optional[str] = None, mechanical_notes: Optional[str] = None, prompt: Optional[str] = None) -> str:
        """Updates an existing prospective session prep card in the GM's private session prep scratchpad deck.
        Args:
            card_title_or_id: The card's ID (e.g., 'card-a1b2c3d4') or title to match.
            title: Optional updated title of the prep beat.
            step_type: Optional updated category (e.g., 'Potential Scene', 'Combat / Encounter', 'Social / NPC', 'Secret / Clue', 'Hazard / Dilemma').
            description: Optional updated narrative details or situation.
            mechanical_notes: Optional updated skill checks, DCs, hazards, or combat balance notes.
            prompt: Optional updated AI refinement directive or prompt context for this beat.
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign:
            return "Campaign not found."

        try:
            state_data = json.loads(campaign.brainstorm_state) if campaign.brainstorm_state else {"cards": [], "notes": "", "compiled_one_pager": ""}
            cards = state_data.get("cards", [])
            target = None
            query = card_title_or_id.strip().lower()

            for c in cards:
                if (c.get("id") or "").lower() == query or (c.get("title") or "").strip().lower() == query:
                    target = c
                    break

            if not target:
                for c in cards:
                    if query in (c.get("title") or "").strip().lower():
                        target = c
                        break

            if not target:
                return f"No prep card found matching '{card_title_or_id}'. Active cards: {', '.join([c.get('title', 'Untitled') for c in cards])}"

            if title is not None:
                target["title"] = title.strip()
            if step_type is not None:
                target["step_type"] = step_type.strip()
            if description is not None:
                target["description"] = description.strip()
            if mechanical_notes is not None:
                target["mechanical_notes"] = mechanical_notes.strip()
            if prompt is not None:
                target["prompt"] = prompt.strip()

            state_data["cards"] = cards
            from routes.story import _format_cards_to_markdown
            state_data["compiled_one_pager"] = _format_cards_to_markdown(cards, campaign.name)
            campaign.brainstorm_state = json.dumps(state_data)
            self.db.commit()
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
            return f"Successfully updated prospective prep card '[{target.get('step_type', 'Beat')}] {target.get('title', 'Card')}' in the GM prep scratchpad!"
        except Exception as e:
            return f"Failed to update prep card: {str(e)}"

    def save_prep_board(self, title: str) -> str:
        """Saves the GM's current private prep scratchpad deck into the campaign's saved board archive as a named snapshot.
        Args:
            title: A descriptive name for this prep snapshot (e.g., 'Session 12 - Sun Citadel', 'Haunted Lighthouse Prep').
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign or not campaign.brainstorm_state:
            return "No active session prep cards or scratchpad notes to save."
        try:
            state_data = json.loads(campaign.brainstorm_state)
            cards = state_data.get("cards", [])
            notes = state_data.get("notes", "")
            compiled = state_data.get("compiled_one_pager", "")
            if not cards:
                return "The prep scratchpad currently has no cards to archive."
            from db.models import SessionPrepBoard
            from datetime import datetime
            from routes.campaigns import sync_campaign_to_disk
            board_title = title.strip() if title and title.strip() else f"Prep Board - {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            board = SessionPrepBoard(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                title=board_title,
                notes=notes,
                cards=cards,
                compiled_one_pager=compiled
            )
            self.db.add(board)
            self.db.commit()
            sync_campaign_to_disk(self.campaign_id, self.db)
            return f"Successfully saved session prep board snapshot '{board_title}' with {len(cards)} cards to the campaign archive."
        except Exception as e:
            return f"Failed to save prep board snapshot: {str(e)}"

    def list_saved_prep_boards(self) -> str:
        """Lists all archived session prep board snapshots available for this campaign."""
        from db.models import SessionPrepBoard
        boards = self.db.query(SessionPrepBoard).filter_by(campaign_id=self.campaign_id).order_by(SessionPrepBoard.created_at.desc()).all()
        if not boards:
            return "No archived session prep boards found for this campaign."
        lines = ["ARCHIVED SESSION PREP BOARDS:"]
        for idx, b in enumerate(boards, 1):
            c_count = len(b.cards) if isinstance(b.cards, list) else 0
            dt = b.created_at.strftime("%Y-%m-%d %H:%M") if b.created_at else "Unknown date"
            lines.append(f"{idx}. '{b.title}' (ID: {b.id}) - {c_count} cards - Saved: {dt}")
        return "\n".join(lines)

    def load_saved_prep_board(self, board_id_or_title: str) -> str:
        """Loads a previously archived session prep board snapshot into the active working scratchpad.
        Args:
            board_id_or_title: The UUID ID or title of the archived prep board to load.
        """
        from db.models import SessionPrepBoard
        from routes.campaigns import sync_campaign_to_disk
        query_val = (board_id_or_title or "").strip()
        board = None
        try:
            board = self.db.query(SessionPrepBoard).filter_by(id=uuid.UUID(query_val), campaign_id=self.campaign_id).first()
        except Exception:
            board = None
        if not board:
            board = self.db.query(SessionPrepBoard).filter(
                SessionPrepBoard.campaign_id == self.campaign_id,
                SessionPrepBoard.title.ilike(f"%{query_val}%")
            ).first()
        if not board:
            return f"Could not find an archived prep board matching '{query_val}'."
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign:
            return "Campaign not found."
        state_dict = {
            "notes": board.notes or "",
            "cards": board.cards or [],
            "compiled_one_pager": board.compiled_one_pager or ""
        }
        campaign.brainstorm_state = json.dumps(state_dict)
        self.db.commit()
        sync_campaign_to_disk(self.campaign_id, self.db)
        c_count = len(board.cards) if isinstance(board.cards, list) else 0
        return f"Successfully restored archived prep board '{board.title}' ({c_count} cards) into the active working scratchpad!"

    def delete_saved_prep_board(self, board_id_or_title: str) -> str:
        """Permanently deletes an archived session prep board snapshot to free database space.
        Args:
            board_id_or_title: The UUID ID or title of the archived board to delete.
        """
        from db.models import SessionPrepBoard
        from routes.campaigns import sync_campaign_to_disk
        query_val = (board_id_or_title or "").strip()
        board = None
        try:
            board = self.db.query(SessionPrepBoard).filter_by(id=uuid.UUID(query_val), campaign_id=self.campaign_id).first()
        except Exception:
            board = None
        if not board:
            board = self.db.query(SessionPrepBoard).filter(
                SessionPrepBoard.campaign_id == self.campaign_id,
                SessionPrepBoard.title.ilike(f"%{query_val}%")
            ).first()
        if not board:
            return f"Could not find an archived prep board matching '{query_val}'."
        title = board.title
        self.db.delete(board)
        self.db.commit()
        sync_campaign_to_disk(self.campaign_id, self.db)
        return f"Successfully deleted archived prep board snapshot '{title}'."

    def lookup_rule(self, query: str, system: Optional[str] = None) -> str:
        """Looks up authoritative TTRPG rules, combat mechanics, spell rules, conditions, or weapon masteries from local bundled references (D&D 5e SRD 5.1, D&D 5.5e SRD 5.2, Pathfinder 2e Remaster core rules under the ORC License) and uploaded campaign rulebooks.
        Args:
            query: The rule mechanic, condition, action, or ability to look up (e.g., 'grapple', 'bonus action spell', 'surprise', 'weapon mastery', 'potion', 'divine smite', 'dying', 'multiple attack penalty').
            system: Optional system name ('D&D 5.5e', 'D&D 5e', 'Pathfinder 2e', etc.). Defaults to active campaign ruleset.
        """
        import os
        import json
        import re

        raw_q = (query or "").strip()
        if not raw_q:
            return "Please provide a specific rule, condition, action, or mechanic to look up."

        camp = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        active_ruleset = (system or (camp.active_ruleset if camp else "5e (2024 — SRD 5.2)") or "5e (2024 — SRD 5.2)").strip()
        rs_lower = active_ruleset.lower()
        is_pf2e = ("pf2" in rs_lower) or bool(re.search(r"pathfinder\s*(2|second)", rs_lower)) or rs_lower == "pathfinder"
        is_5_5e = (not is_pf2e) and ("5.5" in rs_lower or "5.2" in rs_lower or "2024" in rs_lower)
        is_5e_family = (not is_pf2e) and (is_5_5e or "5e" in rs_lower or "d&d" in rs_lower or "dnd" in rs_lower or "srd" in rs_lower)

        # Normalize query: strip punctuation and common conversational/search filler
        clean_q = raw_q.lower()
        clean_q = re.sub(r'[^\w\s]', ' ', clean_q)
        clean_q = re.sub(r'\s+', ' ', clean_q).strip()

        prefix_pattern = r'^(?:(?:please|can you|could you|tell me|what is|how does|give me|explain|find|show me|look up|get|text of|the|about|a|an)\s+)+'
        stripped_q = re.sub(prefix_pattern, '', clean_q).strip()
        if not stripped_q:
            stripped_q = clean_q

        noise_words = {
            "spell", "spells", "cantrip", "cantrips", "rule", "rules", "mechanic", "mechanics",
            "feat", "feats", "item", "items", "action", "actions", "feature", "features", "text",
            "work", "works", "working", "condition", "conditions"
        }

        tokens = [t for t in re.findall(r'\b\w+\b', stripped_q) if len(t) > 2]
        norm_tokens = [t for t in tokens if t not in noise_words]
        norm_q = " ".join(norm_tokens) if norm_tokens else stripped_q
        stem_q = re.sub(r'ing\b', '', norm_q).strip() if len(norm_q) > 4 else norm_q

        # Generate morphological stem variants (e.g. 'hiding' -> 'hid'/'hide', 'grappling' -> 'grappl'/'grapple')
        stem_variants = set()
        if stem_q and stem_q != norm_q:
            stem_variants.add(stem_q)
        if norm_tokens:
            stemmed_no_ing = []
            stemmed_with_e = []
            changed_stem = False
            for t in norm_tokens:
                if t.endswith("ing") and len(t) > 4:
                    base = t[:-3]
                    stemmed_no_ing.append(base)
                    stemmed_with_e.append(base + "e")
                    changed_stem = True
                else:
                    stemmed_no_ing.append(t)
                    stemmed_with_e.append(t)
            if changed_stem:
                s1 = " ".join(stemmed_no_ing).strip()
                s2 = " ".join(stemmed_with_e).strip()
                if s1:
                    stem_variants.add(s1)
                if s2:
                    stem_variants.add(s2)

        search_variants = {clean_q, stripped_q, norm_q} | stem_variants

        # 1. Check Structured Multi-Chapter Compendiums (Scored Heading & Section Title Match)
        try:
            matching_sections = self.db.query(RulebookSection).filter_by(campaign_id=self.campaign_id).all()
            best_sec = None
            best_score = 0

            for sec in matching_sections:
                sec_lower = sec.section_title.lower().strip()
                sec_base = re.sub(r'\s*\[.*?\]\s*', '', sec_lower).strip()
                score = 0

                # Priority 1: Exact matches against query variants (full title or bracket-stripped glossary title)
                if sec_lower in search_variants:
                    if sec_lower == stripped_q or sec_lower == clean_q:
                        score = 1000
                    elif sec_lower == norm_q:
                        score = 900
                    else:
                        score = 800
                elif sec_base and sec_base in search_variants:
                    if sec_base == stripped_q or sec_base == clean_q:
                        score = 950
                    elif sec_base == norm_q:
                        score = 880
                    else:
                        score = 780
                # Priority 2: Title starts with normalized query or stem
                elif len(norm_q) >= 3 and (sec_lower.startswith(norm_q) or (sec_base and sec_base.startswith(norm_q))):
                    score = 650
                elif any(len(sv) >= 3 and (sec_lower.startswith(sv) or (sec_base and sec_base.startswith(sv))) for sv in stem_variants):
                    score = 600
                # Priority 3: Title matches whole phrase or word boundary in query (excluding noise words)
                elif sec_base and sec_base not in noise_words and len(sec_base) >= 4 and bool(re.search(r'\b' + re.escape(sec_base) + r'\b', stripped_q)):
                    score = 500
                # Priority 4: Word-boundary match of query or stem inside section title (prevents 'hide' matching 'hideous')
                elif len(norm_q) >= 4 and bool(re.search(r'\b' + re.escape(norm_q) + r'\b', sec_lower)):
                    score = 350
                elif any(len(sv) >= 4 and bool(re.search(r'\b' + re.escape(sv) + r'\b', sec_lower)) for sv in stem_variants):
                    score = 300
                # Priority 5: Multiple token overlap
                elif len(tokens) >= 2 and all(t in sec_lower for t in norm_tokens if len(t) > 2):
                    score = 250

                # System affinity bonus
                if score > 0:
                    sec_sys = (sec.system or "").lower()
                    if is_5_5e and ("5.5" in sec_sys or "2024" in sec_sys):
                        score += 15
                    elif not is_5_5e and "2014" in sec_sys:
                        score += 15

                if score > best_score:
                    best_score = score
                    best_sec = sec

            if best_sec and best_score >= 250:
                return (
                    f"=== OFFICIAL RULEBOOK REFERENCE: {best_sec.section_title} ({best_sec.rulebook_title}) ===\n"
                    f"Source: {best_sec.rulebook_title} | Chapter: {best_sec.chapter_title} | System: {best_sec.system}\n\n"
                    f"{best_sec.content}"
                )
        except Exception as e:
            print(f"[lookup_rule] Error searching RulebookSection titles: {e}")

        # 2. Check Vector DB Semantic Chunks (ChromaDB over PDFs and Ingested Compendiums)
        try:
            from services.rag_service import rag_service
            rag_chunks = rag_service.query_rules(stripped_q, str(self.campaign_id), n_results=3, system_filter=active_ruleset)
            if not rag_chunks and norm_q != stripped_q:
                rag_chunks = rag_service.query_rules(norm_q, str(self.campaign_id), n_results=3, system_filter=active_ruleset)
            if rag_chunks and len(rag_chunks.strip()) > 30:
                return rag_chunks
        except Exception as e:
            pass

        # 3. Check Compendium Section Content Full-Text Fallback in SQLite
        try:
            content_tokens = [t for t in norm_tokens if len(t) > 2]
            if not content_tokens:
                content_tokens = [t for t in tokens if len(t) > 2]
            if content_tokens:
                content_query = self.db.query(RulebookSection).filter(RulebookSection.campaign_id == self.campaign_id)
                for tok in content_tokens[:3]:
                    content_query = content_query.filter(RulebookSection.content.ilike(f"%{tok}%"))
                content_match = content_query.first()
                if content_match:
                    content_snippet = content_match.content
                    if len(content_snippet) > 2500:
                        first_pos = -1
                        for t in content_tokens:
                            pos = content_snippet.lower().find(t)
                            if pos != -1 and (first_pos == -1 or pos < first_pos):
                                first_pos = pos
                        start_idx = max(0, first_pos - 200) if first_pos != -1 else 0
                        end_idx = min(len(content_snippet), start_idx + 2200)
                        content_snippet = f"...{content_snippet[start_idx:end_idx]}..."
                    return (
                        f"=== OFFICIAL RULEBOOK REFERENCE: {content_match.section_title} ({content_match.rulebook_title}) ===\n"
                        f"Source: {content_match.rulebook_title} | Chapter: {content_match.chapter_title} | System: {content_match.system}\n\n"
                        f"{content_snippet}"
                    )
        except Exception as e:
            print(f"[lookup_rule] Error searching RulebookSection content: {e}")

        # 4. Check Campaign-Specific Uploaded Rulebooks (Single-doc text / house rules)
        try:
            uploaded_docs = self.db.query(CampaignRulebook).filter_by(campaign_id=self.campaign_id).all()
            tokens = [t for t in re.findall(r'\b\w+\b', clean_q) if len(t) > 2]
            if not tokens:
                tokens = [clean_q]

            for doc in uploaded_docs:
                doc_content_lower = doc.content.lower()
                if any(t in doc_content_lower for t in tokens) or clean_q in doc.title.lower() or norm_q in doc.title.lower():
                    content_snippet = doc.content
                    if len(content_snippet) > 2500:
                        first_pos = -1
                        for t in tokens:
                            pos = doc_content_lower.find(t)
                            if pos != -1 and (first_pos == -1 or pos < first_pos):
                                first_pos = pos
                        start_idx = max(0, first_pos - 300) if first_pos != -1 else 0
                        end_idx = min(len(content_snippet), start_idx + 2200)
                        content_snippet = f"...{content_snippet[start_idx:end_idx]}..."
                    return f"=== CAMPAIGN RULEBOOK: {doc.title} ({doc.system}) ===\n{content_snippet}"
        except Exception:
            pass

        rules_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "rules")

        # 3. Check Spells Compendiums (Exact/Strong Match)
        if is_pf2e:
            pf_spells_path = os.path.join(rules_dir, "pf2e_remaster_spells.json")
            if os.path.exists(pf_spells_path):
                try:
                    with open(pf_spells_path, "r", encoding="utf-8") as f:
                        pf_spells = json.load(f)
                        exact_spell_queries = {clean_q, stripped_q, norm_q} | stem_variants
                        for sp in pf_spells:
                            sp_name = sp.get("name", "").lower()
                            if not sp_name:
                                continue
                            is_spell_hit = (
                                sp_name in exact_spell_queries
                                or f"{sp_name} spell" in clean_q
                                or f"spell {sp_name}" in clean_q
                                or f"{sp_name} cantrip" in clean_q
                            )
                            if is_spell_hit:
                                rank_str = f"Cantrip (Rank {sp.get('rank', 1)})" if sp.get("is_cantrip") else f"Rank {sp.get('rank', 1)}"
                                trads = ", ".join(sp.get("traditions") or []) or "—"
                                traits = ", ".join(sp.get("traits") or []) or "—"
                                meta_parts = [f"Cast: {sp.get('cast_time') or 'varies'}"]
                                if sp.get("range"):
                                    meta_parts.append(f"Range: {sp['range']}")
                                if sp.get("area"):
                                    meta_parts.append(f"Area: {sp['area']}")
                                if sp.get("targets"):
                                    meta_parts.append(f"Targets: {sp['targets']}")
                                if sp.get("defense"):
                                    meta_parts.append(f"Defense: {sp['defense']}")
                                if sp.get("duration"):
                                    meta_parts.append(f"Duration: {sp['duration']}")
                                return (
                                    f"=== OFFICIAL SPELL: {sp.get('name')} (Pathfinder 2e Remaster) ===\n"
                                    f"Citation: {sp.get('citation')}\n"
                                    f"Rank: {rank_str} | Traditions: {trads} | Traits: {traits}\n"
                                    f"{' | '.join(meta_parts)}\n\n"
                                    f"{sp.get('description')}"
                                )
                except Exception as e:
                    print(f"[lookup_rule] Error searching {pf_spells_path}: {e}")
            spell_files = []
        elif not is_5e_family:
            spell_files = []
        elif is_5_5e:
            spell_files = [("5e (2024 — SRD 5.2)", "srd_5_2_spells.json"), ("5e (2014 — SRD 5.1)", "srd_5_1_spells.json")]
        else:
            spell_files = [("5e (2014 — SRD 5.1)", "srd_5_1_spells.json"), ("5e (2024 — SRD 5.2)", "srd_5_2_spells.json")]
        for sys_label, sf in spell_files:
            sf_path = os.path.join(rules_dir, sf)
            if os.path.exists(sf_path):
                try:
                    with open(sf_path, "r", encoding="utf-8") as f:
                        spells_data = json.load(f)
                        for sp in spells_data:
                            sp_name = sp.get("name", "").lower()
                            if sp_name == clean_q or (len(clean_q) >= 4 and sp_name in clean_q):
                                lvl_str = "Cantrip" if sp.get("level") == 0 else f"Level {sp.get('level')}"
                                conc_str = " (Concentration)" if sp.get("concentration") else ""
                                mat_str = f" ({sp.get('material')})" if sp.get("material") else ""
                                comps = ", ".join(sp.get("components", []))
                                classes_str = ", ".join(sp.get("classes", []))
                                hl_str = f"\n\nAt Higher Levels: {sp.get('higher_levels')}" if sp.get("higher_levels") else ""
                                return (
                                    f"=== OFFICIAL SPELL: {sp.get('name')} ({sys_label}) ===\n"
                                    f"Citation: {sp.get('citation')}\n"
                                    f"Type: {lvl_str} {sp.get('school')} | Casting Time: {sp.get('casting_time')} | Range: {sp.get('range')}\n"
                                    f"Components: {comps}{mat_str} | Duration: {sp.get('duration')}{conc_str}\n"
                                    f"Classes: {classes_str}\n\n"
                                    f"{sp.get('description')}{hl_str}"
                                )
                except Exception as e:
                    print(f"[lookup_rule] Error searching {sf_path}: {e}")

        # 4. Check Magic Items Compendium - 5e SRD family only
        items_path = os.path.join(rules_dir, "srd_5_1_magic_items.json")
        if is_5e_family and os.path.exists(items_path):
            try:
                with open(items_path, "r", encoding="utf-8") as f:
                    items_data = json.load(f)
                    for it in items_data:
                        it_name = it.get("name", "").lower()
                        if it_name == clean_q or (len(clean_q) >= 4 and it_name in clean_q):
                            return (
                                f"=== OFFICIAL MAGIC ITEM: {it.get('name')} (SRD 5.1) ===\n"
                                f"Citation: {it.get('citation')}\n"
                                f"Type: {it.get('type')} | Rarity: {it.get('rarity')}\n\n"
                                f"{it.get('description')}"
                            )
            except Exception as e:
                print(f"[lookup_rule] Error searching {items_path}: {e}")

        # 5. Check Core Rules Files (strictly scoped to the active system family)
        target_files = []
        if is_pf2e:
            target_files.append(os.path.join(rules_dir, "pf2e_remaster_core.json"))
        elif is_5e_family:
            if is_5_5e:
                target_files.append(os.path.join(rules_dir, "srd_5_2_core.json"))
                target_files.append(os.path.join(rules_dir, "srd_5_1_core.json"))
            else:
                target_files.append(os.path.join(rules_dir, "srd_5_1_core.json"))
                target_files.append(os.path.join(rules_dir, "srd_5_2_core.json"))

        # Include morphological stem words (e.g. 'grappling' -> 'grappl'/'grapple') in token scoring
        score_tokens = list(tokens)
        for sv in stem_variants:
            for sv_word in sv.split():
                if len(sv_word) > 2 and sv_word not in score_tokens:
                    score_tokens.append(sv_word)

        best_match = None
        best_score = 0

        for file_path in target_files:
            if not os.path.exists(file_path):
                continue
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    rules_list = data.get("rules", [])
                    for r in rules_list:
                        score = 0
                        topic_lower = r.get("topic", "").lower()
                        cat_lower = r.get("category", "").lower()
                        content_lower = r.get("content", "").lower()
                        keywords = [k.lower() for k in r.get("keywords", [])]

                        # Exact topic match bonus (prevents summary pages outscoring a dedicated action/condition)
                        if topic_lower in {clean_q, stripped_q, norm_q} or topic_lower in stem_variants:
                            score += 120
                        # Exact phrase matches
                        if clean_q in topic_lower:
                            score += 50
                        if clean_q in content_lower:
                            score += 20
                        
                        # Token matches
                        for t in score_tokens:
                            if t in topic_lower:
                                score += 15
                            if any(t in kw for kw in keywords):
                                score += 10
                            if t in cat_lower:
                                score += 5
                            if t in content_lower:
                                score += 3

                        # Bonus if matching the primary ruleset
                        if is_5_5e and "5.5e" in data.get("system", ""):
                            score += 5
                        elif not is_5_5e and "2014" in data.get("system", ""):
                            score += 5

                        if score > best_score:
                            best_score = score
                            best_match = (data.get("system", active_ruleset), r)
            except Exception as e:
                print(f"[lookup_rule] Error reading {file_path}: {e}")

        if best_match and best_score >= 10:
            sys_name, rule_obj = best_match
            return (
                f"=== OFFICIAL RULE REFERENCE: {rule_obj.get('topic')} ({sys_name}) ===\n"
                f"Citation: {rule_obj.get('citation')}\n"
                f"Category: {rule_obj.get('category')}\n\n"
                f"{rule_obj.get('content')}"
            )

        if not is_pf2e and not is_5e_family:
            bundled_note = (
                f"Grounding Note: '{active_ruleset}' has no bundled rules corpus. Bundled references cover D&D 5e (2014) SRD 5.1, D&D 5.5e (2024) SRD 5.2, and Pathfinder 2e Remaster core rules, actions, conditions, and Player Core spells (ORC License). "
                f"Inform the GM that rulings for this system lack official grounding and prompt them to upload or paste the official rules text into Campaign Rulebooks."
            )
        else:
            bundled_note = (
                f"Grounding Note: Bundled rules include D&D 5e (2014) SRD 5.1, D&D 5.5e (2024) SRD 5.2 (330+ spells and magic items), and Pathfinder 2e Remaster core rules, actions, conditions, and 320+ Player Core spells (ORC License).\n"
                f"If this query concerns a proprietary subclass, adventure-specific rule, or 3rd-party supplement outside the bundled corpora, inform the GM that this falls outside the bundled corpus and prompt them to upload or paste the official text into Campaign Rulebooks for 100% RAW validation."
            )
        return (
            f"No matching rule found in local index for '{query}' under '{active_ruleset}'.\n"
            f"{bundled_note}"
        )

    def upload_campaign_rulebook(self, title: str, content: str, system: str = "Universal") -> str:
        """Uploads or registers a custom rules document, third-party supplement, or house rules compendium for this campaign.
        Args:
            title: Name of the rulebook or supplement (e.g. 'Flee Mortals! Rules', 'Grim Hollow Transformations').
            content: The text or markdown content of the rules.
            system: The game system ('D&D 5.5e', 'D&D 5e', 'Pathfinder 2e', 'Universal'). Defaults to 'Universal'.
        """
        if not title or not content:
            return "Error: Title and content are required."

        rulebook = CampaignRulebook(
            id=uuid.uuid4(),
            campaign_id=self.campaign_id,
            title=title.strip(),
            system=system.strip() if system else "Universal",
            content=content.strip()
        )
        self.db.add(rulebook)
        self.db.commit()

        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(self.campaign_id, self.db)
        except Exception as e:
            print(f"Failed to sync disk after upload_campaign_rulebook: {e}")

        return f"Successfully added Campaign Rulebook '{title.strip()}' ({system}) to campaign memory. It is now indexed for rules lookup."

    def list_campaign_rulebooks(self) -> str:
        """Lists all uploaded rules compendiums and custom rulebooks available in this campaign."""
        sections = self.db.query(RulebookSection).filter_by(campaign_id=self.campaign_id).all()
        books_map = {}
        for s in sections:
            if s.rulebook_title not in books_map:
                books_map[s.rulebook_title] = {"system": s.system, "sections": 0, "chapters": set()}
            books_map[s.rulebook_title]["sections"] += 1
            books_map[s.rulebook_title]["chapters"].add(s.chapter_title)

        single_docs = self.db.query(CampaignRulebook).filter_by(campaign_id=self.campaign_id).all()

        if not books_map and not single_docs:
            return (
                "No custom or imported rulebooks found in this campaign.\n"
                "Bundled default references: 5e (2014 — SRD 5.1, CC BY 4.0), 5e (2024 — SRD 5.2, CC BY 4.0), and Pathfinder 2e Remaster core rules, actions, conditions, and 320+ Player Core spells (ORC License)."
            )

        output = "=== INSTALLED CAMPAIGN RULEBOOKS & COMPENDIUMS ===\n"
        for title, info in books_map.items():
            output += f"• 📖 {title} ({info['system']}) — {info['sections']} sections across {len(info['chapters'])} chapters (Indexed in ChromaDB)\n"
        for doc in single_docs:
            output += f"• 📄 {doc.title} ({doc.system}) — Single document\n"
        return output

    def delete_rulebook(self, rulebook_title: str) -> str:
        """Permanently deletes an imported multi-chapter rulebook compendium or uploaded custom text rulebook from the campaign.
        Use this when the GM asks to delete, remove, uninstall, or purge a rulebook or compendium (e.g. 'delete Basic Rules 2014').
        Args:
            rulebook_title: The title of the rulebook to delete (e.g. 'Basic Rules (2014)', 'Homebrew Magic Compendium').
        """
        import shutil
        title_clean = (rulebook_title or "").strip()
        if not title_clean:
            return "Error: Please specify the rulebook title to delete."

        from db.models import RulebookSection, RulebookAsset, CampaignRulebook
        from services.rag_service import rag_service
        from routes.campaigns import sync_campaign_to_disk

        # 1. Check for structured multi-chapter book (RulebookSection), preferring exact case-insensitive match first
        sections = self.db.query(RulebookSection).filter(
            RulebookSection.campaign_id == self.campaign_id,
            RulebookSection.rulebook_title.ilike(title_clean)
        ).all()
        if not sections:
            sections = self.db.query(RulebookSection).filter(
                RulebookSection.campaign_id == self.campaign_id,
                RulebookSection.rulebook_title.ilike(f"%{title_clean}%")
            ).all()

        deleted_structured = 0
        actual_title = title_clean
        if sections:
            actual_title = sections[0].rulebook_title
            deleted_structured = self.db.query(RulebookSection).filter_by(
                campaign_id=self.campaign_id, rulebook_title=actual_title
            ).delete()
            self.db.query(RulebookAsset).filter_by(
                campaign_id=self.campaign_id, rulebook_title=actual_title
            ).delete()

            # Delete ChromaDB vectors
            try:
                rag_service.delete_rulebook_vectors(str(self.campaign_id), actual_title)
            except Exception:
                pass

            # Clean disk asset cache
            try:
                safe_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', actual_title)
                book_dir = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "rulebooks", str(self.campaign_id), safe_title
                )
                if os.path.exists(book_dir):
                    shutil.rmtree(book_dir, ignore_errors=True)
            except Exception:
                pass

        # 2. Check for single-doc custom rulebook (CampaignRulebook) only if not already matched as a structured compendium
        deleted_single = 0
        if deleted_structured == 0:
            single_doc = self.db.query(CampaignRulebook).filter(
                CampaignRulebook.campaign_id == self.campaign_id,
                CampaignRulebook.title.ilike(title_clean)
            ).first()
            if not single_doc:
                single_doc = self.db.query(CampaignRulebook).filter(
                    CampaignRulebook.campaign_id == self.campaign_id,
                    CampaignRulebook.title.ilike(f"%{title_clean}%")
                ).first()

            if single_doc:
                actual_title = single_doc.title
                self.db.delete(single_doc)
                deleted_single = 1
                try:
                    rag_service.delete_rulebook_vectors(str(self.campaign_id), actual_title)
                except Exception:
                    pass

        if deleted_structured == 0 and deleted_single == 0:
            return f"No rulebook found matching '{title_clean}'. Use `list_campaign_rulebooks` to see currently installed rulebooks."

        self.db.commit()
        sync_campaign_to_disk(str(self.campaign_id), self.db)

        if deleted_structured > 0:
            return f"🗑️ Successfully deleted multi-chapter compendium **'{actual_title}'** ({deleted_structured} sections removed from database, asset cache, and vector index)."
        else:
            return f"🗑️ Successfully deleted custom rulebook document **'{actual_title}'** and cleared its vector index."

    def import_player_character_json(
        self,
        character_name: str,
        class_level: str,
        race: str = "",
        subclasses: str = "",
        gold: float = 0.0,
        inventory_json: str = "[]",
        dossier_notes: str = "",
        update_existing: bool = True,
    ) -> str:
        """Creates or updates a Player Character in Campaign Memory ONLY when explicitly requested by the GM from pasted character sheet details or JSON.
        Args:
            character_name: The player character's name.
            class_level: Class and level (e.g. 'Paladin 5').
            race: Character race or ancestry.
            subclasses: Subclass or archetype name.
            gold: Gold pieces carried.
            inventory_json: JSON array string of equipment/inventory items (e.g. '["Longsword", "Shield"]').
            dossier_notes: Optional character background, personality, or roleplay dossier summary.
            update_existing: If True, updates an existing character with matching name in-place.
        """
        c_name = (character_name or "").strip()
        if not c_name:
            return "Error: character_name is required."
        try:
            inv_parsed = json.loads(inventory_json) if inventory_json else []
            if not isinstance(inv_parsed, list):
                inv_parsed = []
        except Exception:
            inv_parsed = [x.strip() for x in str(inventory_json or "").split(",") if x.strip()]

        from routes.campaigns import upsert_campaign_players

        result = upsert_campaign_players(
            str(self.campaign_id),
            [
                {
                    "character_name": c_name,
                    "class_level": (class_level or "Level 1").strip(),
                    "race": (race or "").strip(),
                    "subclasses": (subclasses or "").strip(),
                    "gold": float(gold or 0.0),
                    "inventory": inv_parsed,
                    "dossier_notes": (dossier_notes or "").strip(),
                }
            ],
            self.db,
            update_existing=update_existing,
        )
        return (
            f"Character sheet saved for '{c_name}': "
            f"{result.get('created', 0)} created, {result.get('updated', 0)} updated."
        )

    def illustrate_rulebook_section(self, rulebook_title: str, section_title: str, visual_brief: str) -> str:
        """Generates a custom spot illustration for a specific rulebook section and attaches it permanently to that section.
        Use this when the GM asks to create, draft, or insert visual art into a rulebook entry, creature stat block, spell, or item in the campaign rulebooks.
        Args:
            rulebook_title: The title of the imported rulebook (e.g. '5e SRD 5.2 Homebrew Guide').
            section_title: The specific chapter or section heading to illustrate (e.g. 'Goblins', 'Magic Missile', 'Underwater Combat').
            visual_brief: Descriptive visual prompt detailing what the artwork depicts (e.g. 'A mischievous goblin crouching in mossy dungeon ruins holding a jagged spear').
        """
        import hashlib
        import html
        from db.models import RulebookSection, RulebookAsset
        from routes.assets import generate_multipane_options, resolve_local_image_path
        from services.image_utils import process_and_save_image

        title_clean = (rulebook_title or "").strip()
        sec_clean = (section_title or "").strip()
        brief_clean = (visual_brief or "").strip()

        if not sec_clean or not brief_clean:
            return "Error: Please specify both section_title and visual_brief."

        # Locate section
        sec = None
        if title_clean:
            sec = self.db.query(RulebookSection).filter(
                RulebookSection.campaign_id == self.campaign_id,
                RulebookSection.rulebook_title.ilike(f"%{title_clean}%"),
                RulebookSection.section_title.ilike(f"%{sec_clean}%")
            ).first()

        if not sec:
            sec = self.db.query(RulebookSection).filter(
                RulebookSection.campaign_id == self.campaign_id,
                RulebookSection.section_title.ilike(f"%{sec_clean}%")
            ).first()

        if not sec:
            return f"Could not find section '{sec_clean}' in campaign rulebooks. Use `list_campaign_rulebooks` to view installed titles."

        # Generate visual concept
        options = generate_multipane_options(
            prompt=brief_clean,
            campaign_id=self.campaign_id,
            db=self.db,
            asset_mode="token"
        )
        if not options:
            return f"Failed to generate visual art options for '{brief_clean}'."

        chosen_option = options[0]
        local_src = resolve_local_image_path(chosen_option)
        if not local_src or not os.path.exists(local_src):
            return "Generated image file could not be verified on local storage."

        # Save into rulebook assets directory
        hash_id = hashlib.sha256(f"{sec.rulebook_title}_{sec.section_title}_{os.urandom(6).hex()}".encode()).hexdigest()[:16]
        safe_book = re.sub(r'[^a-zA-Z0-9_\-]', '_', sec.rulebook_title)
        book_assets_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "rulebooks", str(self.campaign_id), safe_book, "assets"
        )
        os.makedirs(book_assets_dir, exist_ok=True)

        try:
            with open(local_src, "rb") as f:
                raw_bytes = f.read()
            processed = process_and_save_image(raw_bytes, "spot", book_assets_dir, hash_id)
            final_path = processed["local_path"] if processed else local_src
        except Exception:
            final_path = local_src

        # Create RulebookAsset record
        rb_asset = RulebookAsset(
            campaign_id=self.campaign_id,
            rulebook_title=sec.rulebook_title,
            asset_hash=hash_id,
            local_path=final_path,
            role="spot",
            caption=brief_clean[:120],
            artist_credit="The Artist"
        )
        self.db.add(rb_asset)

        # Inject into section HTML
        esc_title = html.escape(sec.section_title)
        esc_caption = html.escape(brief_clean[:80])
        fig_html = f'<figure class="dnd-figure dnd-figure--float-right" data-asset-hash="{hash_id}"><img src="{hash_id}" data-asset-hash="{hash_id}" alt="{esc_title}" class="dnd-art-image" /><figcaption>{esc_caption}</figcaption></figure>'

        current_html = sec.content_html or ""
        if "</p>" in current_html:
            parts = current_html.split("</p>", 1)
            sec.content_html = f"{parts[0]}</p>\n{fig_html}\n{parts[1]}"
        elif current_html.strip():
            sec.content_html = f"{fig_html}\n{current_html}"
        else:
            sec.content_html = f"{fig_html}\n<p>{html.escape(sec.content or '')}</p>"

        self.db.commit()
        from routes.campaigns import sync_campaign_to_disk
        sync_campaign_to_disk(str(self.campaign_id), self.db)

        return (
            f"🎨 Successfully illustrated section **'{sec.section_title}'** in **'{sec.rulebook_title}'**!\n"
            f"- Visual Brief: {brief_clean}\n"
            f"- Asset Hash: `{hash_id}`\n"
            f"- Preview Link: /api/campaigns/{self.campaign_id}/rulebooks/assets/{hash_id}\n"
            f"The illustration has been embedded directly into the section and will appear when inspecting the rulebook."
        )

    def list_rulebook_art(self, rulebook_title: Optional[str] = None) -> str:
        """Lists extracted official art assets, illustrations, transparent character figures, captions, and artist credits from imported rulebooks. Use to inspect visual references and artist styles.
        Args:
            rulebook_title: Optional title filter. If omitted, lists art across all installed rulebooks.
        """
        query = self.db.query(RulebookAsset).filter_by(campaign_id=self.campaign_id)
        if rulebook_title and rulebook_title.strip():
            query = query.filter(RulebookAsset.rulebook_title.ilike(f"%{rulebook_title.strip()}%"))
        assets = query.order_by(RulebookAsset.created_at.desc()).all()

        if not assets:
            return "No art assets found for the specified rulebook(s). Make sure you have imported a book with illustrations enabled."

        output = f"=== RULEBOOK ARTWORK & VISUAL ASSETS ({len(assets)} Found) ===\n"
        for a in assets[:20]:
            credit_str = f" | Artist: {a.artist_credit}" if a.artist_credit else ""
            caption_str = f" — \"{a.caption[:50]}...\"" if a.caption else ""
            dim_str = f" ({a.width}x{a.height}px)" if a.width and a.height else ""
            output += f"• [{a.role.upper()}]{dim_str} {a.rulebook_title}{credit_str}{caption_str}\n"

        if len(assets) > 20:
            output += f"\n...and {len(assets) - 20} more art pieces."

        return output

    def _load_changelog_data(self) -> Dict[str, Any]:
        """Reads the structured release manifest from backend/data/changelog.json."""
        changelog_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "changelog.json")
        if os.path.exists(changelog_path):
            try:
                with open(changelog_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                pass
        return {"current_version": "1.0.0", "releases": []}

    def get_app_info(self) -> str:
        """Retrieves official system specifications, architecture, current version, agent capabilities, memory design, API key tiers (free vs. paid), and attributions for GM Assistant. Use this whenever the GM asks about the app's features, version, architecture, agent roles, memory tiers, what works with a free Gemini API key, or credits."""
        data = self._load_changelog_data()
        current_version = str(data.get("current_version") or "1.0.0")
        releases = data.get("releases") if isinstance(data.get("releases"), list) else []
        latest_title = releases[0].get("title", "") if releases and isinstance(releases[0], dict) else ""
        latest_date = releases[0].get("date", "") if releases and isinstance(releases[0], dict) else ""
        from services.app_paths import get_app_paths, get_latest_backup_info
        from services.model_registry import model_registry
        from services.updater_service import check_for_updates, get_opt_in_modules_status

        paths = get_app_paths()
        model_status = model_registry.get_status()
        models_map = model_status.get("models", {})
        backup_info = get_latest_backup_info(paths.backups_dir)
        update_info = check_for_updates(current_version, allow_network=False)
        from services.plugin_manager import plugin_manager
        opt_ins = get_opt_in_modules_status()
        opt_in_lines = "\n".join(
            f"- {m['name']} [{m['status']}]: {m['policy']} — {m['details']}"
            for m in opt_ins
        )
        installed_plugins = plugin_manager.list_plugins()
        if plugin_manager.is_disabled():
            plugins_summary = "Core-only mode (GM_ASSISTANT_DISABLE_PLUGINS=1; plugins disabled)"
        elif installed_plugins:
            plugins_summary = ", ".join(f"{p['name']} v{p.get('version', '1.0.0')}" for p in installed_plugins)
        else:
            plugins_summary = f"None installed (install via Settings -> Local Plugins or drop into {paths.plugins_dir})"
        return (
            f"=== GM ASSISTANT APP SPECIFICATIONS & ARCHITECTURE (v{current_version}) ===\n"
            f"Current Release: v{current_version} ({latest_date}) — {latest_title}\n"
            "Overview: System-agnostic AI campaign manager and tabletop preparation dashboard featuring multi-agent tri-orchestration.\n\n"
            "Agents & Responsibilities:\n"
            "- The Loremaster: Operates The Loremaster's Tools (narrative continuity, inline session recaps & editor, historical lore archives, and private session prep scratchpads).\n"
            "- The Smith: Operates The Smith's Tools (monster/NPC stat block forge, encounter balancing, RAW/RAI rules arbitration, compendium lookups, and VTT exports).\n"
            "- The Artist: Operates The Artist's Tools (character portraits, circular VTT battle tokens, map objects, traps, rulebook spot art, and battle map plates via Gemini Nano Banana 2.1 — billing-enabled key required for image output).\n\n"
            "Gemini API Key Tiers (Free vs. Paid):\n"
            "- Works 100% Free (No Credit Card, Gemini 3.5 Flash + Local Engines): The Loremaster, The Smith, Campaign Wizard AI extraction, world map reading, session recaps, Art concept drafting, manual token uploads/cropping, ChromaDB rulebook RAG, Markdown/PDF/DOCX rulebook import, character sheet import/update, local Whisper audio transcription, and local Ollama mode. Subject to Google's dynamic free-tier RPM/daily limits (https://aistudio.google.com/rate-limit); free-tier prompts may be used by Google to improve models.\n"
            "- Requires Billing-Enabled Gemini Key: Art Studio 3x3 image generation, rulebook spot art, and Battle Map Builder synthesis/inpainting (generate_creature_visual_options, illustrate_rulebook_section, generate_battle_map; ~$0.03–$0.05 per 3x3 grid, ~$0.03–$0.11 per Battle Map plate). Paid tier raises rate limits, disables model training on API data, and supports safe $2–$5 monthly budget alerts in Google Cloud Console.\n\n"
            "Core Engine Pipelines:\n"
            "- Telescoping 3-Tier Memory Engine: Layer 1 Core Memory (permanent/starred NPCs, locations, and overhead lore), Layer 2 Short-Term Memory (recent session recaps & active party roster), and Layer 3 Archived Lore (searchable deep history via strict zero-hallucination verification).\n"
            "- Audio Ingestion & Whisper Transcription: Low-resource multi-track Craig .zip Discord audio transcription with automated speaker handle detection, character mapping, and two-stage cinematic recap distillation.\n"
            "- Compendium & Character Sheet Engine: Bundled open-licensed SRD/ORC corpora plus Markdown/PDF/DOCX rulebook import, semantic RAG indexing, and PDF/JSON/Markdown character sheet import & in-place updates.\n"
            "- Campaign Catch-Up Wizard & Plugin System: Rapid onboarding for active campaigns plus drop-in local plugin extensibility (Settings -> Local Plugins `+ Install Plugin (.zip)`, stored in the writable plugins directory; restart required after installing).\n"
            "- Offline & Local Mode (No Key Attached): Campaigns stay strictly Offline until opted in; The Smith still searches bundled SRD/ORC rules locally (`lookup_rule`) and The Loremaster still searches local SQLite campaign lore (`major_campaign_info`, `entities`, `story_nodes`, `players`, `session_logs`) alongside the 1-minute key setup guide.\n"
            "- Update Notifications, Model Registry & Backups: Centralized remote-refreshable Gemini model registry (`models.json`) with automatic 404 retirement fallback + live `models.list()` discovery, 429 quota/503 overload spillover to fallback, rotating pre-migration SQLite backups, and GitHub Release update checks.\n\n"
            "App Specifications & System Architecture:\n"
            "- Supported Rulesets: System-Agnostic (5e (2024 — SRD 5.2), 5e (2014 — SRD 5.1), Pathfinder 2e Remaster (ORC), and Custom / Uploaded Rulesets)\n"
            "- Bundled Rules Corpora: 5e SRD 5.1 (CC BY 4.0), 5e SRD 5.2 (CC BY 4.0), and Pathfinder 2e Remaster core rules, actions, conditions, and 320+ Player Core spells (ORC License, sourced from foundryvtt/pf2e), searchable via `lookup_rule`. Other systems rely on GM-uploaded Campaign Rulebooks.\n"
            f"- Active AI Models ({model_status.get('source', 'bundled')}): Text={models_map.get('text_primary')} (fallback: {models_map.get('text_fallback')}) | Image={models_map.get('image_primary')} (fallback: {models_map.get('image_fallback')})\n"
            f"- Audio Processing: INT8 Quantized Faster-Whisper Pipeline (opt-in; CUDA large-v3 / CPU small default, persisted in {paths.opt_packages_dir} in portable mode)\n"
            f"- Backend Engine: Python FastAPI & SQLite Engine (install mode: {paths.mode}, data dir: {paths.data_dir}) with rotating pre-migration DB backups (stored: {backup_info.get('count', 0)}, latest: {backup_info.get('latest_file') or 'none'}) & named multi-key OS Keyring vault (per-campaign opt-in; never auto-applied across campaigns)\n"
            f"- Installed Local Plugins ({paths.plugins_dir}): {plugins_summary}\n"
            f"- Updates: {'Update available: v' + str(update_info.get('latest_version')) if update_info.get('update_available') else 'Up to date (v' + current_version + ')'}\n"
            "- Persistence: Automatic background synchronization to disk `<Campaign Name>.json` files\n"
            "- Issue Tracking: In-app issue reporting modal (🐞 Report Bug / Feedback) copies a sanitized diagnostic Markdown report for GitHub Issues (or files directly when BUG_REPORT_PROXY_URL is configured).\n"
            "- Design System: Dark Fantasy GM Interface\n\n"
            "Opt-In & Manual Modules:\n"
            f"{opt_in_lines}\n\n"
            "Attributions & Credits (full notices in NOTICES.md and the About modal):\n"
            "- Monster building benchmarks: Michael E. Shea (Sly Flourish), Teos Abadía (Alphastream.org), and Scott Fitzgerald Gray (Insaneangel.com) — Lazy GM's 5e Monster Builder Resource Document, CC BY 4.0\n"
            "- Session prep methodology: Michael E. Shea (Sly Flourish) — Lazy GM's Resource Document, CC BY 4.0\n"
            "- 5e System Reference Documents: Wizards of the Coast LLC — System Reference Document 5.1 and System Reference Document 5.2, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/legalcode)\n"
            "- Pathfinder 2e rules: Paizo Inc. — Pathfinder Player Core and Pathfinder GM Core, ORC License (paizo.com/orclicense)\n"
            "- Audio recording: Craig (https://craig.chat/)\n"
            "- Transcription: Faster-Whisper / OpenAI Whisper (SYSTRAN)"
        )

    def get_system_diagnostic_summary(self) -> str:
        """Retrieves active system health, app version, hardware acceleration (GPU vs CPU), active model registry, backup status, opt-in modules, and bug reporting instructions. Use when the user asks about app health, version, updates, backups, opt-in modules, bugs, or troubleshooting."""
        import platform
        from services.app_paths import get_app_paths, get_latest_backup_info
        from services.model_registry import model_registry
        from services.plugin_manager import plugin_manager
        from services.updater_service import check_for_updates, get_opt_in_modules_status

        cuda_avail = False
        try:
            import ctranslate2
            cuda_avail = bool(ctranslate2.get_cuda_device_count() > 0)
        except Exception:
            pass
        data = self._load_changelog_data()
        current_version = str(data.get("current_version") or "1.3.2")
        paths = get_app_paths()
        model_status = model_registry.get_status()
        models_map = model_status.get("models", {})
        backup_info = get_latest_backup_info(paths.backups_dir)
        update_info = check_for_updates(current_version, allow_network=False)
        opt_ins = ", ".join(f"{m['name']} ({m['status']})" for m in get_opt_in_modules_status())
        warnings = model_status.get("deprecation_warnings") or []
        overrides = model_status.get("runtime_overrides") or {}
        override_note = f"\nRuntime Discovered Overrides: {overrides}" if overrides else ""
        warn_note = f"\nModel Deprecation Warnings: {len(warnings)} ({warnings[0].get('message')})" if warnings else ""
        installed_plugins = plugin_manager.list_plugins()
        plugin_line = (
            "Disabled (GM_ASSISTANT_DISABLE_PLUGINS=1)"
            if plugin_manager.is_disabled()
            else (", ".join(f"{p['name']} v{p.get('version', '1.0.0')}" for p in installed_plugins) or "None")
        )
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        key_info = describe_campaign_api_key(campaign)
        key_status_line = (
            f"ONLINE ({key_info.get('label')}, {key_info.get('hint')})"
            if key_info.get("configured")
            else "OFFLINE (No key selected for this campaign)"
        )
        vault_count = len(keychain_service.list_api_key_profiles())
        return (
            f"System Health: Operational\n"
            f"App Version: v{current_version}\n"
            f"Install Mode & Data Dir: {paths.mode} ({paths.data_dir})\n"
            f"OS: {platform.platform()}\n"
            f"Python: {sys.version.split()[0]} (minor upgrades ship via full tested portable releases, not live swaps)\n"
            f"Hardware Mode: {'NVIDIA CUDA (GPU)' if cuda_avail else 'Throttled CPU Safe Mode'}\n"
            f"Active Campaign Key: {key_status_line} | Saved Vault Profiles: {vault_count}\n"
            f"Active Models ({model_status.get('source')}): Text={models_map.get('text_primary')} -> {models_map.get('text_fallback')} | Image={models_map.get('image_primary')} -> {models_map.get('image_fallback')} (auto-retries 429/503 & live 404 discovery){override_note}{warn_note}\n"
            f"SQLite Backups: {backup_info.get('count', 0)} stored (latest: {backup_info.get('latest_file') or 'none'})\n"
            f"Release Status: {'Update available v' + str(update_info.get('latest_version')) if update_info.get('update_available') else 'Up to date'}\n"
            f"Opt-In Modules: {opt_ins}\n"
            f"Local Plugins ({paths.plugins_dir}): {plugin_line} (install/remove .zip plugins in Settings -> Local Plugins; restart app to activate)\n"
            f"Updates & Changelog: Click 'ℹ️ About' in the top navigation bar to view 'Runtime, Updates & Opt-In Modules' or the '🆕 What's New & Changelog' tab.\n"
            f"Shutting Down Cleanly: Click '⏻ Quit' in the top-right header to stop the local server cleanly.\n"
            f"Issue Reporting: To report bugs or request features directly to the GitHub repository, click the '🐞 Report Issue' button in the top navigation bar."
        )

    def get_world_map_geography(self) -> str:
        """Inspects verified cartography, settlement names, kingdom regions, landmarks, and overview notes from the campaign world map.
        Use this when the GM or players ask about the world map, regional borders, travel routes, nearby towns, mountains, rivers, or point-of-interest landmarks.
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        if not campaign:
            return "Error: Campaign not found."

        if not campaign.extracted_map_data:
            has_image = bool(campaign.world_map_url)
            if has_image:
                return (
                    f"A world map image is uploaded ('{campaign.world_map_url}'), but text labels have not been extracted yet. "
                    "The GM can open the World Map drawer and click 'Scan Map with AI' to automatically extract and verify place names."
                )
            return "No world map has been uploaded for this campaign yet. The GM can upload a map image in the World Map tab."

        try:
            map_data = json.loads(campaign.extracted_map_data) if isinstance(campaign.extracted_map_data, str) else campaign.extracted_map_data
        except Exception as e:
            return f"Error reading extracted map data: {e}"

        if not isinstance(map_data, dict) or not any(map_data.values()):
            return "World map data is currently empty."

        lines = ["=== VERIFIED WORLD MAP CARTOGRAPHY & GEOGRAPHY ==="]
        if map_data.get("map_notes"):
            lines.append(f"Map Notes: {str(map_data['map_notes']).strip()}")
        if map_data.get("regions_and_territories"):
            regs = map_data["regions_and_territories"]
            lines.append(f"Regions & Territories ({len(regs)}): {', '.join(str(r) for r in regs)}")
        if map_data.get("cities_and_settlements"):
            cities = map_data["cities_and_settlements"]
            lines.append(f"Cities & Settlements ({len(cities)}): {', '.join(str(c) for c in cities)}")
        if map_data.get("geographical_features"):
            feats = map_data["geographical_features"]
            lines.append(f"Geographical Features ({len(feats)}): {', '.join(str(g) for g in feats)}")
        if map_data.get("landmarks_and_poi"):
            pois = map_data["landmarks_and_poi"]
            lines.append(f"Landmarks & Points of Interest ({len(pois)}): {', '.join(str(p) for p in pois)}")

        return "\n".join(lines)

    def _find_battle_map(self, map_name_or_id: str) -> Optional[BattleMap]:
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()
        return bm

    def list_campaign_battle_maps(self) -> str:
        """Lists all tactical battle maps created and saved for this campaign.
        Returns map names, grid dimensions (e.g. 32x32), art styles, batch queue state, and whether they are attached to Session Prep Cards.
        """
        maps = self.db.query(BattleMap).filter_by(campaign_id=self.campaign_id).order_by(BattleMap.created_at.desc()).all()
        if not maps:
            return "No battle maps have been created for this campaign yet. The GM can open the Battle Map Builder to sketch and render one."

        lines = [f"=== CAMPAIGN BATTLE MAPS ({len(maps)}) ==="]
        for m in maps:
            prep_str = f" [Linked to Prep Card: {m.prep_card_id}]" if m.prep_card_id else ""
            b_status = (m.batch_status or "none").lower()
            batch_str = f" [Batch: {b_status}]" if b_status in ("queued", "running", "failed") else ""
            status_str = " (Final Render Ready)" if m.image_url else " (Draft Blueprint)"
            lines.append(f"- **{m.name}** ({m.grid_width}x{m.grid_height} 5ft cells, {m.art_style}){status_str}{batch_str}{prep_str}")
        return "\n".join(lines)

    def get_battle_map_details(self, map_name_or_id: str) -> str:
        """Retrieves detailed tactical layout, scene prompt, sensory read-aloud text, batch status, and anchor stamps (doors, bridges, lights) for a specific battle map.
        Args:
            map_name_or_id: The exact name or UUID of the battle map to inspect.
        """
        bm = self._find_battle_map(map_name_or_id)
        if not bm:
            return f"Battle map '{map_name_or_id}' was not found in this campaign."

        layers = bm.layers_json or {}
        export_bytes = layers.get("export_webp_bytes")
        size_str = f" (~{round(export_bytes / (1024 * 1024), 2)} MB WebP)" if isinstance(export_bytes, (int, float)) and export_bytes >= 1024 * 1024 else (
            f" (~{round(export_bytes / 1024)} KB WebP)" if isinstance(export_bytes, (int, float)) else ""
        )
        lines = [
            f"=== BATTLE MAP: {bm.name} ===",
            f"Dimensions: {bm.grid_width}x{bm.grid_height} (5ft tactical squares, {bm.grid_cell_size}px pitch){size_str}",
            f"Art Style: {bm.art_style}",
            f"Environment / Scene: {bm.scene_prompt or 'None specified'}",
            f"Image Status: {'Rendered Plate Available' if bm.image_url else 'Sketch Blueprint Only'}",
            f"Batch Status: {bm.batch_status or 'none'}" + (f" (Job: {bm.batch_job_id})" if bm.batch_job_id else ""),
            f"Cloud URL: {layers.get('cloud_image_url') or 'Not uploaded to cloud yet'}",
            f"Linked Prep Card: {bm.prep_card_id or 'None'}"
        ]
        if bm.read_aloud_text:
            lines.append(f"\nSensory Read-Aloud Text for Players:\n\"{bm.read_aloud_text}\"")

        stamps = bm.stamps_data or []
        if stamps:
            lines.append(f"\nTactical Anchor Stamps Placed ({len(stamps)}):")
            for s in stamps:
                lines.append(f"- {s.get('type', 'Stamp').upper()} at ({s.get('x', 0)}, {s.get('y', 0)}), size {s.get('size', 1)}x{s.get('size', 1)} cells")

        return "\n".join(lines)

    def generate_battle_map_palette(self, scene_description: str, art_style: str = "inked_watercolor", environment_type: str = "outdoor") -> str:
        """The Artist's tool to derive 6-10 dynamic scene terrain swatches and 4-8 scene-specific tactical stamps for a proposed battle map.
        Args:
            scene_description: Visual description of the encounter area (e.g., 'Mountain peak gnoll village beside a bone-strewn Yeenoghu ritual site with secret cliff caves').
            art_style: Visual style key (e.g., 'inked_watercolor', 'cell_shaded', 'architectural_floorplan', 'gritty_dark_fantasy').
            environment_type: Either 'outdoor' or 'indoor'.
        """
        from services.battle_map_service import derive_palette_and_stamps
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)
        res = derive_palette_and_stamps(scene_description, art_style=art_style, environment_type=environment_type, api_key=api_key)
        slots = res.get("palette_tags") or {}
        stamps = res.get("scene_stamps") or []

        lines = [f"=== RECOMMENDED PALETTE SLOTS ({len(slots)}) FOR '{scene_description[:40]}...' ({art_style}) ==="]
        for slot_k, slot_v in slots.items():
            tags = []
            if slot_v.get("is_impassable"):
                tags.append("Wall/Barrier")
            if slot_v.get("elevation_tier") and slot_v.get("elevation_tier") != "flat":
                tags.append(str(slot_v.get("elevation_tier")))
            tag_str = f" [{' | '.join(tags)}]" if tags else ""
            lines.append(f"- **{slot_k.upper()}** ({slot_v.get('hex', '')}): {slot_v.get('name', '')}{tag_str} — {slot_v.get('desc', '')}")
        if stamps:
            lines.append(f"\n=== RECOMMENDED SCENE STAMPS ({len(stamps)}) ===")
            for st in stamps:
                lines.append(f"- {st.get('icon', '📍')} **{st.get('label', '')}** ({st.get('default_size', 1)}x{st.get('default_size', 1)} cells): {st.get('directive', '')}")
        return "\n".join(lines)

    def enhance_battle_map_prompt(self, scene_description: str, environment_type: str = "outdoor", atmosphere: str = "daylight", art_style: str = "inked_watercolor") -> str:
        """The Artist and Loremaster tool to expand a brief battle map idea into an evocative scene description.
        Supported art_style options: 'inked_watercolor' (Czepeku style), 'hand_drawn_ink' (Dyson Logos crosshatch), 'grimdark_oil' (visceral dark gothic impasto), 'vibrant_fantasy' (luminous high-fantasy), 'eldritch_surreal' (non-Euclidean cosmic horror), 'cell_shaded', 'architectural_floorplan', 'gritty_dark_fantasy'.
        """
        from services.battle_map_service import enhance_scene_prompt
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)
        enhanced = enhance_scene_prompt(scene_description, environment_type=environment_type, atmosphere=atmosphere, art_style=art_style, api_key=api_key)
        return f"=== ENHANCED BATTLE MAP SCENE PROMPT ===\n{enhanced}"

    def refine_battle_map_descriptors(self, map_name_or_id: str = "", scene_concept: str = "", focus_area: str = "all") -> str:
        """The Artist's Cartographer tool to refine and enrich a battle map's scene description, individual brush slot textures, and tactical stamp directives.
        Args:
            map_name_or_id: The name or UUID of the battle map in this campaign (optional if scene_concept is given).
            scene_concept: Specific thematic concept, adjustments, or tone requested by the GM (e.g. 'abandoned pirate shantytown with basalt cliffs').
            focus_area: 'all', 'brushes', or 'props'.
        """
        from services.battle_map_service import refine_map_prompt_and_descriptors
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)

        bm = None
        if map_name_or_id:
            query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
            bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
            if not bm:
                bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()

        effective_prompt = scene_concept.strip() if scene_concept else (bm.scene_prompt if bm and bm.scene_prompt else "Fantasy encounter zone")
        palette_tags = bm.palette_tags if bm and bm.palette_tags else None
        stamps_data = bm.stamps_data if bm and bm.stamps_data else None
        art_style = bm.art_style if bm and bm.art_style else "inked_watercolor"

        result = refine_map_prompt_and_descriptors(
            scene_prompt=effective_prompt,
            palette_tags=palette_tags,
            stamps_data=stamps_data,
            art_style=art_style,
            api_key=api_key
        )

        lines = [
            f"=== CARTOGRAPHER CO-PILOT REFINEMENT FOR '{bm.name if bm else 'BATTLE MAP'}' ===",
            f"**Polished Scene Description:**\n> {result['enhanced_prompt']}\n",
            "**Enriched Brush Palette Descriptors:**"
        ]
        for slot_k, slot_v in result.get("palette_tags", {}).items():
            if isinstance(slot_v, dict):
                lines.append(f"- **{slot_v.get('name', slot_k)}** ({slot_v.get('hex', '')}): {slot_v.get('desc', '')}")

        stamps = result.get("stamp_directives", {})
        if stamps:
            lines.append("\n**Enriched Tactical Stamp Directives:**")
            for st_k, st_dir in stamps.items():
                lines.append(f"- **{st_k.upper()}**: {st_dir}")

        json_payload = json.dumps({
            "battle_map_refinement": {
                "scene_prompt": result["enhanced_prompt"],
                "palette_updates": result.get("palette_tags"),
                "stamp_directives": result.get("stamp_directives")
            }
        }, indent=2)
        lines.append(f"\n```json\n{json_payload}\n```")

        return "\n".join(lines)

    def audit_battle_map_with_copilot(self, map_name_or_id: str = "", focus_area: str = "audit_ambiguities", gm_notes: str = "") -> str:
        """The Artist's Pre-Render Cartographer Audit tool: inspects a battle map's scene prompt, palette, placed stamps, and mask sketch against Nano Banana 2.1 prompting pitfalls (flush surface camouflage for secret entrances, per-slot ambient props, footprint hygiene, and merged-cluster disambiguation) to ask probing questions or produce surgical descriptor patches.
        Args:
            map_name_or_id: Name or UUID of the battle map in this campaign.
            focus_area: 'audit_ambiguities', 'probe_stamps', 'probe_terrain', or 'propose_patch'.
            gm_notes: Optional direct GM clarification or answer to turn into a surgical descriptor patch.
        """
        from services.battle_map_service import copilot_audit_and_refine_map
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)

        bm = None
        if map_name_or_id:
            query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
            bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
            if not bm:
                bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id}%")).first()
        else:
            bm = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id).order_by(BattleMap.updated_at.desc()).first()

        layers = (bm.layers_json or {}) if bm else {}
        res = copilot_audit_and_refine_map(
            scene_prompt=(bm.scene_prompt or "") if bm else "",
            palette_tags=(bm.palette_tags or {}) if bm else None,
            stamps_data=(bm.stamps_data or []) if bm else [],
            scene_stamps=list(layers.get("scene_stamps") or []) + list(layers.get("custom_stamps") or []),
            sketch_data_url=bm.sketch_data_url if bm else None,
            grid_width=bm.grid_width if bm else 32,
            grid_height=bm.grid_height if bm else 32,
            environment_type=layers.get("environment_type", "outdoor"),
            art_style=bm.art_style if bm else "inked_watercolor",
            focus_action=focus_area or "audit_ambiguities",
            user_message=gm_notes or "",
            api_key=api_key,
        )
        reply = res.get("reply", "")
        proposal = res.get("proposal")
        if proposal:
            json_payload = json.dumps({"battle_map_refinement": proposal}, indent=2)
            return f"{reply}\n\n```json\n{json_payload}\n```"
        return reply

    def _resolve_battle_map_or_latest(self, map_name_or_id: str = "") -> Optional[BattleMap]:
        if map_name_or_id and map_name_or_id.strip():
            return self._find_battle_map(map_name_or_id)
        return (
            self.db.query(BattleMap)
            .filter(BattleMap.campaign_id == self.campaign_id)
            .order_by(BattleMap.updated_at.desc())
            .first()
        )

    def update_battle_map_stamp_text(
        self,
        map_name_or_id: str = "",
        stamp_type: str = "",
        directive: str = "",
        label: str = "",
        icon: str = "",
        col: Optional[int] = None,
        row: Optional[int] = None,
        apply_to_all: bool = True,
    ) -> str:
        """Directly updates the manual label, icon, and/or AI prompt directive text on a battle map's placed stamps and/or stamp definition.
        Args:
            map_name_or_id: Name or UUID of the battle map in this campaign (defaults to most recently updated map if omitted).
            stamp_type: Normalized stamp type identifier (e.g. 'secret_passage_entrance', 'door', 'yeenoghu_altar').
            directive: New AI visual rendering directive text for the stamp (mismatched '(WxH cells)' sizes are auto-cleaned).
            label: Optional updated short display label for the stamp.
            icon: Optional updated emoji icon for the stamp.
            col: Optional 0-based grid column when editing a single placed stamp with apply_to_all=False.
            row: Optional 0-based grid row when editing a single placed stamp with apply_to_all=False.
            apply_to_all: When True (default), updates all placed stamps of this type and the map's scene_stamps/custom_stamps definition; when False with col/row, updates only that placed instance.
        """
        from services.battle_map_service import (
            STAMP_DIRECTIVES,
            _sanitize_stamp_directive_dimensions,
            cluster_touching_stamps,
        )
        from sqlalchemy.orm.attributes import flag_modified
        from routes.campaigns import sync_campaign_to_disk

        norm_type = (stamp_type or "").strip().lower()
        clean_dir = (directive or "").strip()
        if not norm_type or not clean_dir:
            return "Both `stamp_type` and `directive` text are required to update a battle map stamp."

        bm = self._resolve_battle_map_or_latest(map_name_or_id)
        if not bm:
            return f"Battle map '{map_name_or_id or '(latest)'}' was not found in this campaign."

        stamps_list = [dict(s) for s in (bm.stamps_data or []) if isinstance(s, dict)]
        clean_dir = _sanitize_stamp_directive_dimensions(
            clean_dir, norm_type, cluster_touching_stamps(stamps_list)
        )
        clean_label = (label or "").strip()
        clean_icon = (icon or "").strip()

        updated_placed = 0
        single_instance_mode = (not apply_to_all) and (col is not None) and (row is not None)

        for idx, s in enumerate(stamps_list):
            if str(s.get("type", "")).strip().lower() != norm_type:
                continue
            if single_instance_mode:
                s_col = s.get("col", s.get("x"))
                s_row = s.get("row", s.get("y"))
                if s_col != col or s_row != row:
                    continue
            stamps_list[idx]["directive"] = clean_dir
            if clean_label:
                stamps_list[idx]["label"] = clean_label
            if clean_icon:
                stamps_list[idx]["icon"] = clean_icon
            updated_placed += 1

        if single_instance_mode and updated_placed == 0:
            return (
                f"No `{norm_type}` stamp found at grid coordinate (col {col}, row {row}) on battle map '{bm.name}'."
            )

        updated_def = False
        if apply_to_all or updated_placed == 0:
            layers = dict(bm.layers_json or {})
            custom_stamps = [dict(cs) for cs in (layers.get("custom_stamps") or []) if isinstance(cs, dict)]
            in_custom = any(str(cs.get("type", "")).strip().lower() == norm_type for cs in custom_stamps)
            target_key = "custom_stamps" if (norm_type.startswith("custom_") or in_custom) else "scene_stamps"
            def_list = custom_stamps if target_key == "custom_stamps" else [
                dict(ss) for ss in (layers.get("scene_stamps") or []) if isinstance(ss, dict)
            ]

            found_idx = -1
            for i, entry_item in enumerate(def_list):
                if str(entry_item.get("type", "")).strip().lower() == norm_type:
                    found_idx = i
                    break
            if found_idx >= 0:
                entry = dict(def_list[found_idx])
                entry["directive"] = clean_dir
                if clean_label:
                    entry["label"] = clean_label
                if clean_icon:
                    entry["icon"] = clean_icon
                def_list[found_idx] = entry
            else:
                default_labels = {
                    "door": ("Door", "🚪"),
                    "bridge": ("Bridge", "🌉"),
                    "stairs": ("Stairs", "🪜"),
                    "chest": ("Altar", "🏛️"),
                    "light": ("Light", "💡"),
                }
                def_lbl, def_ico = default_labels.get(norm_type, (norm_type.replace("_", " ").title(), "⭐"))
                def_list.append({
                    "type": norm_type,
                    "label": clean_label or def_lbl,
                    "icon": clean_icon or def_ico,
                    "directive": clean_dir or STAMP_DIRECTIVES.get(norm_type, f"Tactical {def_lbl} tabletop prop element."),
                })
            layers[target_key] = def_list
            bm.layers_json = layers
            flag_modified(bm, "layers_json")
            updated_def = True

        bm.stamps_data = stamps_list
        flag_modified(bm, "stamps_data")
        self.db.commit()
        sync_campaign_to_disk(self.campaign_id, self.db)

        scope_note = (
            f"updated {updated_placed} placed instance(s) and saved toolbar definition"
            if updated_def
            else f"updated {updated_placed} placed instance at (col {col}, row {row})"
        )
        return (
            f"Saved stamp text for `{norm_type}` on **{bm.name}** ({scope_note}):\n"
            f"> {clean_dir}"
        )

    def remove_battle_map_stamps(
        self,
        map_name_or_id: str = "",
        stamp_type: str = "",
        col: Optional[int] = None,
        row: Optional[int] = None,
        remove_from_toolbar: bool = False,
    ) -> str:
        """Removes placed stamps (including orphaned stamps whose toolbar button was deleted) and optionally removes the stamp definition from a battle map's toolbar.
        Args:
            map_name_or_id: Name or UUID of the battle map in this campaign (defaults to most recently updated map if omitted).
            stamp_type: Stamp type identifier to remove (e.g. 'gnoll_watchtower', 'custom_a_passage_through_the_rocky_cliffs').
            col: Optional 0-based column to delete only the single placed stamp at (col, row); omit col/row to delete all placed instances of stamp_type.
            row: Optional 0-based row paired with col for deleting a single placed instance.
            remove_from_toolbar: When True, also removes matching stamp definitions from layers_json scene_stamps and custom_stamps.
        """
        from sqlalchemy.orm.attributes import flag_modified
        from routes.campaigns import sync_campaign_to_disk

        norm_type = (stamp_type or "").strip().lower()
        if not norm_type:
            return "`stamp_type` is required to remove battle map stamps."

        bm = self._resolve_battle_map_or_latest(map_name_or_id)
        if not bm:
            return f"Battle map '{map_name_or_id or '(latest)'}' was not found in this campaign."

        stamps_list = [dict(s) for s in (bm.stamps_data or []) if isinstance(s, dict)]
        single_mode = (col is not None) and (row is not None)
        remaining_stamps = []
        removed_placed = 0

        for s in stamps_list:
            if str(s.get("type", "")).strip().lower() != norm_type:
                remaining_stamps.append(s)
                continue
            if single_mode:
                s_col = s.get("col", s.get("x"))
                s_row = s.get("row", s.get("y"))
                if s_col == col and s_row == row:
                    removed_placed += 1
                    continue
                remaining_stamps.append(s)
            else:
                removed_placed += 1

        removed_defs = 0
        if remove_from_toolbar:
            layers = dict(bm.layers_json or {})
            for key in ("scene_stamps", "custom_stamps"):
                orig = [dict(x) for x in (layers.get(key) or []) if isinstance(x, dict)]
                kept = [x for x in orig if str(x.get("type", "")).strip().lower() != norm_type]
                if len(kept) != len(orig):
                    removed_defs += len(orig) - len(kept)
                    layers[key] = kept
            if removed_defs > 0:
                bm.layers_json = layers
                flag_modified(bm, "layers_json")

        if removed_placed == 0 and removed_defs == 0:
            coord_note = f" at (col {col}, row {row})" if single_mode else ""
            return f"No `{norm_type}` stamps{coord_note} found on **{bm.name}**."

        if removed_placed > 0:
            bm.stamps_data = remaining_stamps
            flag_modified(bm, "stamps_data")

        self.db.commit()
        sync_campaign_to_disk(self.campaign_id, self.db)

        return (
            f"Removed {removed_placed} placed `{norm_type}` stamp(s)"
            + (f" and {removed_defs} toolbar definition(s)" if removed_defs > 0 else "")
            + f" from **{bm.name}**."
        )

    def analyze_battle_map_tactics(self, map_name_or_id: str) -> str:
        """The Smith's tactical tool to analyze choke points, cover, line-of-sight constraints, and monster spawn recommendations for a battle map.
        Args:
            map_name_or_id: The name or UUID of the battle map.
        """
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()

        if not bm:
            return f"Battle map '{map_name_or_id}' was not found."

        stamps = bm.stamps_data or []
        doors = [s for s in stamps if s.get("type") == "door"]
        bridges = [s for s in stamps if s.get("type") == "bridge"]
        lights = [s for s in stamps if s.get("type") == "light"]

        analysis = [
            f"=== TACTICAL ARBITRATION: {bm.name} ===",
            f"Tactical Envelope: {bm.grid_width}x{bm.grid_height} squares ({bm.grid_width * 5}ft x {bm.grid_height * 5}ft).",
            f"Choke Points: {len(doors)} door(s) and {len(bridges)} bridge(s) detected.",
            f"Illumination: {len(lights)} designated light source(s). Unlit areas benefit from Dim Light or Darkvision rules.",
            "Tactical Deployment Advice:",
            "- Position heavy melee defenders at narrow doorway or bridge choke points to prevent flanking.",
            "- Ranged archers or spellcasters should take advantage of elevated cliff boundaries (Slot 5) for half-cover (+2 AC).",
            "- Liquid or chasm hazards (Slot 4) can be utilized for shove attacks (Athletics vs. Athletics/Acrobatics) or terrain-denial spells."
        ]
        ratio = bm.grid_width / max(1, bm.grid_height)
        if ratio >= 1.4:
            analysis.append("- Wide Tactical Expanse: High flanking opportunities. Broad spell cones and cavalry charges dominate the horizontal field.")
        elif ratio <= 0.7:
            analysis.append("- Linear Bottleneck Corridor: Ranged suppression and line spells (Lightning Bolt, Wall of Fire) maximize choke control along the narrow axis.")
        elif bm.grid_width >= 50 or bm.grid_height >= 50:
            analysis.append("- Colossal / Massive Battlefield: Distance exceeds standard 60ft movement dashes. Long-range weaponry and mounts are heavily favored.")
        return "\n".join(analysis)

    def get_battle_map_read_aloud(self, map_name_or_id: str) -> str:
        """The Loremaster's narrative tool to retrieve the sensory boxed text read-aloud for an encounter map.
        Args:
            map_name_or_id: The name or UUID of the battle map.
        """
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()

        if not bm:
            return f"Battle map '{map_name_or_id}' was not found."

        if not bm.read_aloud_text:
            return f"Battle map '{bm.name}' currently has no read-aloud text recorded. The GM can generate one in the Battle Map Builder."

        return f"=== READ-ALOUD TEXT FOR {bm.name.upper()} ===\n\"{bm.read_aloud_text}\""

    def enhance_battle_map_inpaint_prompt(self, map_name_or_id: str, col: int, row: int, width: int, height: int, region_prompt: str = "") -> str:
        """The Artist's multimodal vision tool to inspect a cropped region of an existing battle map and rewrite rough GM notes into a precise top-down cartographic inpainting prompt.
        Args:
            map_name_or_id: The name or UUID of the battle map.
            col: Starting X grid column (0-indexed).
            row: Starting Y grid row (0-indexed).
            width: Width in grid cells of the target region.
            height: Height in grid cells of the target region.
            region_prompt: Rough GM instructions for what should change inside this region.
        """
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()
        if not bm:
            return f"Error: Battle map '{map_name_or_id}' was not found in this campaign."
        if not bm.image_url:
            return f"Error: Battle map '{bm.name}' does not have a rendered master plate yet."

        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)
        from services.battle_map_service import enhance_inpaint_region_prompt
        try:
            res = enhance_inpaint_region_prompt(
                map_id=str(bm.id),
                campaign_id=str(self.campaign_id),
                col=col,
                row=row,
                width=width,
                height=height,
                region_prompt=region_prompt,
                api_key=api_key,
                art_style=bm.art_style or "inked_watercolor",
                atmosphere="daylight",
                db_session=self.db,
            )
            return f"=== POLISHED INPAINT DIRECTIVE ({width}x{height} cells at col {col}, row {row}) ===\n{res['enhanced_prompt']}"
        except Exception as e:
            return f"Failed to inspect/polish inpaint prompt for '{bm.name}': {str(e)}"

    def inpaint_battle_map_region(self, map_name_or_id: str, col: int, row: int, width: int, height: int, region_prompt: str, auto_enhance_prompt: bool = True) -> str:
        """The Artist's tool to perform localized regional inpainting on an existing battle map master plate.
        Modifies a specific rectangular cell region (col, row, width, height) according to focused GM art instructions while seamlessly feathering the borders into the existing map plate.
        Args:
            map_name_or_id: The name or UUID of the battle map.
            col: Starting X grid column (0-indexed).
            row: Starting Y grid row (0-indexed).
            width: Width in grid cells to re-render.
            height: Height in grid cells to re-render.
            region_prompt: Explicit descriptive instructions for this specific sub-region (e.g. 'Enclose temple with fortified stone walls and an arched iron gate').
            auto_enhance_prompt: When True, visually inspects the cropped region first to enrich rough instructions into detailed top-down cartographic prose.
        """
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()

        if not bm:
            return f"Error: Battle map '{map_name_or_id}' was not found in this campaign."

        if not bm.image_url:
            return f"Error: Battle map '{bm.name}' does not have a rendered master plate yet. Please render the map before inpainting."

        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)

        from services.battle_map_service import enhance_inpaint_region_prompt, inpaint_battle_map_region, BillingRequiredException
        from routes.campaigns import sync_campaign_to_disk
        try:
            effective_prompt = region_prompt
            if auto_enhance_prompt:
                polished = enhance_inpaint_region_prompt(
                    map_id=str(bm.id),
                    campaign_id=str(self.campaign_id),
                    col=col,
                    row=row,
                    width=width,
                    height=height,
                    region_prompt=region_prompt,
                    api_key=api_key,
                    art_style=bm.art_style or "inked_watercolor",
                    atmosphere="daylight",
                    db_session=self.db,
                )
                effective_prompt = polished.get("enhanced_prompt") or region_prompt

            res = inpaint_battle_map_region(
                map_id=str(bm.id),
                campaign_id=str(self.campaign_id),
                col=col,
                row=row,
                width=width,
                height=height,
                region_prompt=effective_prompt,
                api_key=api_key,
                art_style=bm.art_style or "inked_watercolor",
                atmosphere="daylight",
                db_session=self.db
            )
            sync_campaign_to_disk(str(self.campaign_id), self.db)
            return (
                f"Successfully inpainted tactical region ({width}x{height} cells at column {col}, row {row}) for battle map '{bm.name}'!\n"
                f"- Updated Plate: {res.get('image_url')}\n"
                f"- Inpaint Revisions Saved for Undo: {res.get('inpaint_history_count', 0)}"
            )
        except BillingRequiredException:
            return "Image generation requires a billing-enabled Google AI Studio API key."
        except Exception as e:
            return f"Failed to inpaint region on '{bm.name}': {str(e)}"

    def undo_battle_map_inpaint(self, map_name_or_id: str) -> str:
        """Undoes the most recent regional inpaint pass on a battle map and restores the previous master plate.
        Args:
            map_name_or_id: The name or UUID of the battle map.
        """
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()
        if not bm:
            return f"Error: Battle map '{map_name_or_id}' was not found in this campaign."

        from services.battle_map_service import step_inpaint_history
        from routes.campaigns import sync_campaign_to_disk
        try:
            res = step_inpaint_history(bm, "undo", self.db)
            sync_campaign_to_disk(str(self.campaign_id), self.db)
            return (
                f"Undid the last regional inpaint pass on '{bm.name}'!\n"
                f"- Restored Plate: {res['image_url']}\n"
                f"- Remaining Undo Steps: {res['inpaint_history_count']}"
            )
        except Exception as e:
            return f"Cannot undo inpaint on '{bm.name}': {str(e)}"

    def list_battle_map_plate_history(self, map_name_or_id: str = "") -> str:
        """Lists past rendered master plates saved in a battle map's plate_history for rollback, plus prunable inpaint steps.
        Args:
            map_name_or_id: The name or UUID of the battle map (defaults to most recently updated map if omitted).
        """
        bm = self._resolve_battle_map_or_latest(map_name_or_id)
        if not bm:
            return f"Error: Battle map '{map_name_or_id or '(latest)'}' was not found in this campaign."

        from services.battle_map_service import filter_existing_plate_history
        layers = bm.layers_json if isinstance(bm.layers_json, dict) else {}
        hist = filter_existing_plate_history(layers, active_image_url=bm.image_url)
        inpaint_cnt = len(layers.get("inpaint_history") or []) + len(layers.get("inpaint_redo") or [])
        lines = [
            f"=== PLATE HISTORY FOR '{bm.name}' ===",
            f"- Active Plate: `{bm.image_url or '(None)'}`",
            f"- Saved Past Renders: {len(hist)} | Inpaint Snapshots: {inpaint_cnt}",
        ]
        for idx, item in enumerate(hist):
            mb = (item.get("disk_bytes", 0) or 0) / (1024 * 1024)
            lines.append(
                f"  [{idx}] {item.get('label', 'Plate')} ({item.get('created_at', 'unknown time')}, {mb:.1f} MB) -> `{item.get('image_url')}`"
            )
        if not hist:
            lines.append("No older full-render plates are stored for rollback.")
        return "\n".join(lines)

    def restore_battle_map_plate(self, map_name_or_id: str = "", plate_index: int = 0) -> str:
        """Rolls a battle map back to a previously rendered master plate from its plate_history (index 0 = most recent prior render).
        Args:
            map_name_or_id: The name or UUID of the battle map (defaults to most recently updated map if omitted).
            plate_index: 0-based index from list_battle_map_plate_history (0 = newest prior render).
        """
        bm = self._resolve_battle_map_or_latest(map_name_or_id)
        if not bm:
            return f"Error: Battle map '{map_name_or_id or '(latest)'}' was not found in this campaign."

        from services.battle_map_service import restore_plate_from_history
        from routes.campaigns import sync_campaign_to_disk
        try:
            res = restore_plate_from_history(bm, plate_index=plate_index, db_session=self.db)
            sync_campaign_to_disk(str(self.campaign_id), self.db)
            return (
                f"{res['message']} Active plate for '{bm.name}' is now `{res['image_url']}` "
                f"({len(res.get('plate_history') or [])} past render(s) remain in history)."
            )
        except Exception as e:
            return f"Failed to restore past plate on '{bm.name}': {str(e)}"

    def prune_battle_map_iterations(self, map_name_or_id: str = "") -> str:
        """Deletes non-active past renders and inpaint snapshots for a battle map from disk while keeping the current active plate intact.
        Args:
            map_name_or_id: The name or UUID of the battle map (defaults to most recently updated map if omitted).
        """
        bm = self._resolve_battle_map_or_latest(map_name_or_id)
        if not bm:
            return f"Error: Battle map '{map_name_or_id or '(latest)'}' was not found in this campaign."

        from services.battle_map_service import prune_battle_map_iterations_files
        from routes.campaigns import sync_campaign_to_disk
        try:
            res = prune_battle_map_iterations_files(bm, self.db)
            sync_campaign_to_disk(str(self.campaign_id), self.db)
            return f"'{bm.name}': {res['message']}"
        except Exception as e:
            return f"Failed to prune old iterations for '{bm.name}': {str(e)}"

    def prune_unsaved_art_studio_previews(self) -> str:
        """Deletes all unreferenced Art Studio preview/token images (`gen_*`, `mock_*`, `token_*`) from local uploads while strictly keeping every image referenced by any creature, VTT asset, chat log, rulebook asset, or world map."""
        from routes.assets import cleanup_old_generated_images
        try:
            deleted_cnt, freed_bytes = cleanup_old_generated_images(self.db, keep_unreferenced=0)
            freed_mb = freed_bytes / (1024 * 1024)
            if deleted_cnt == 0:
                return "No unsaved Art Studio preview or token images needed deletion."
            return f"Deleted {deleted_cnt} unsaved Art Studio preview/token image(s), freeing {freed_mb:.2f} MB (all saved creature, VTT, and chat assets remain untouched)."
        except Exception as e:
            return f"Failed to purge unsaved Art Studio previews: {str(e)}"

    def upload_battle_map_to_cloud(self, map_name_or_id: str, include_grid: bool = True) -> str:
        """Uploads a rendered battle map plate (optionally with 5ft tactical grid lines baked in) to the campaign's Cloud Storage 'maps' folder.
        Args:
            map_name_or_id: The name or UUID of the battle map.
            include_grid: When True (default), bakes a 5ft tactical grid onto the uploaded WebP without modifying the clean local master plate.
        """
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()
        if not bm:
            return f"Error: Battle map '{map_name_or_id}' was not found in this campaign."

        from services.battle_map_service import upload_battle_map_plate_to_cloud
        from routes.campaigns import sync_campaign_to_disk
        try:
            res = upload_battle_map_plate_to_cloud(bm, self.db, include_grid=include_grid)
            sync_campaign_to_disk(str(self.campaign_id), self.db)
            return (
                f"Uploaded '{bm.name}' ({'with 5ft grid' if include_grid else 'gridless'}) to your configured cloud 'maps' folder!\n"
                f"- Cloud VTT URL: {res['cloud_image_url']}"
            )
        except Exception as e:
            return f"Failed to upload '{bm.name}' to cloud storage: {str(e)}"

    def delete_battle_map_cloud_asset(self, map_name_or_id: str) -> str:
        """Deletes a battle map's uploaded plate from remote Cloud Storage while keeping the local map intact.
        Args:
            map_name_or_id: The name or UUID of the battle map.
        """
        query = self.db.query(BattleMap).filter(BattleMap.campaign_id == self.campaign_id)
        bm = query.filter(BattleMap.id == map_name_or_id).first() if len(map_name_or_id) == 36 else None
        if not bm:
            bm = query.filter(BattleMap.name.ilike(f"%{map_name_or_id.strip()}%")).first()
        if not bm:
            return f"Error: Battle map '{map_name_or_id}' was not found in this campaign."

        from services.battle_map_service import revert_battle_map_plate_from_cloud
        from routes.campaigns import sync_campaign_to_disk
        try:
            res = revert_battle_map_plate_from_cloud(bm, self.db)
            sync_campaign_to_disk(str(self.campaign_id), self.db)
            return res["message"]
        except Exception as e:
            return f"Failed to delete cloud file for '{bm.name}': {str(e)}"

    def generate_battle_map(
        self,
        name: str,
        scene_description: str,
        environment_type: str = "outdoor",
        atmosphere: str = "daylight",
        art_style: str = "inked_watercolor",
        grid_width: int = 32,
        grid_height: int = 32,
        resolution_tier: str = "auto",
        use_batch: bool = False
    ) -> str:
        """The Artist's tool to synthesize and save a complete tactical battle map plate directly from chat.
        Derives calibrated semantic terrain palette slots, compiles an orthographic 2D tabletop prompt,
        generates or batch-queues the master plate image via Gemini Nano Banana 2.1, and saves the BattleMap record.
        Args:
            name: The title for the new battle map (e.g. 'Ruined Sunken Crypt' or 'Canyon Ambush Trail').
            scene_description: Vivid tabletop encounter description specifying terrain, architecture, water, elevation, or hazards.
            environment_type: Either 'outdoor' (natural terrain, ruins, wilderness) or 'indoor' (dungeon, crypt, interior chambers).
            atmosphere: Atmosphere and lighting ('daylight', 'golden_hour', 'playable_night', 'foggy_dawn', 'torchlit').
            art_style: Visual cartography style ('inked_watercolor', 'architectural_floorplan', 'gritty_dark_fantasy', 'vibrant_fantasy', 'hand_drawn_ink', 'grimdark_oil', 'cell_shaded', 'eldritch_surreal').
            grid_width: Grid width in cells (default 32 for standard 160ft encounter; max 70).
            grid_height: Grid height in cells (default 32 for standard 160ft encounter; max 70).
            resolution_tier: Output tier: 'auto' (smart by grid size — 2K live, 4K batch on mega-maps >40 cells), '1K', '2K', or '4K'.
            use_batch: When True, submits via Gemini Batch API (50% cost discount, async up to 24h SLA). Interactive inpainting still works normally once ready.
        """
        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)

        from services.battle_map_service import (
            derive_palette_slots,
            compile_map_prompt,
            resolve_target_image_size,
            generate_live_candidates,
            process_final_vtt_map,
            generate_read_aloud,
            submit_battle_map_batch,
            BillingRequiredException
        )
        from routes.campaigns import sync_campaign_to_disk

        clamped_w = max(10, min(70, int(grid_width or 32)))
        clamped_h = max(10, min(70, int(grid_height or 32)))

        try:
            # 1. Derive calibrated palette slots
            palette_tags = derive_palette_slots(scene_description, art_style=art_style, api_key=api_key)

            # 2. Compile strict prompt
            compiled_prompt = compile_map_prompt(
                scene_prompt=scene_description,
                art_style=art_style,
                grid_width=clamped_w,
                grid_height=clamped_h,
                palette_tags=palette_tags,
                stamps_data=[],
                multi_candidate=False,
                atmosphere=atmosphere,
                environment_type=environment_type,
                elevation_data=[],
                has_sketch=False,
                strict_elevation_chokes=True
            )

            new_uuid = uuid.uuid4()
            new_id_str = str(new_uuid)

            if use_batch:
                new_bm = BattleMap(
                    id=new_uuid,
                    campaign_id=str(self.campaign_id),
                    name=name.strip() or "New Battle Map",
                    grid_width=clamped_w,
                    grid_height=clamped_h,
                    grid_cell_size=70,
                    scene_prompt=scene_description.strip(),
                    art_style=art_style,
                    palette_tags=palette_tags,
                    stamps_data=[],
                    layers_json={"environment_type": environment_type},
                    candidate_images=[],
                )
                self.db.add(new_bm)
                self.db.commit()

                batch_res = submit_battle_map_batch(
                    bm=new_bm,
                    campaign_id=str(self.campaign_id),
                    compiled_prompt=compiled_prompt,
                    sketch_data_url=None,
                    palette_tags=palette_tags,
                    stamps_data=[],
                    atmosphere=atmosphere,
                    environment_type=environment_type,
                    resolution_tier=resolution_tier,
                    api_key=api_key,
                    db_session=self.db,
                )
                sync_campaign_to_disk(str(self.campaign_id), self.db)
                resolved_sz = batch_res.get("resolved_image_size", "2K")
                return (
                    f"### 📦 Battle Map Queued via Gemini Batch API: **{new_bm.name}**\n\n"
                    f"- **Map ID:** `{new_id_str}`\n"
                    f"- **Batch Job ID:** `{batch_res.get('batch_job_id')}`\n"
                    f"- **Dimensions & Resolution:** {clamped_w}x{clamped_h} squares ({clamped_w * 5}ft x {clamped_h * 5}ft) • **{resolved_sz}**\n"
                    f"- **Pricing & Turnaround:** 50% Batch discount (up to 24h SLA; typically minutes). Once complete, open it in the **Battle Map Builder** or ask me to check status (`check_battle_map_batch_status`) — full interactive inpainting & editing work normally afterward!"
                )

            # 3. Synthesize master plate synchronously
            resolved_sz = resolve_target_image_size(
                clamped_w, clamped_h, resolution_tier=resolution_tier, is_batch=False
            )
            candidates = generate_live_candidates(
                sketch_data_url=None,
                prompt=compiled_prompt,
                campaign_id=str(self.campaign_id),
                grid_width=clamped_w,
                grid_height=clamped_h,
                api_key=api_key,
                render_mode="single_master",
                palette_tags=palette_tags,
                resolution_tier=resolution_tier,
            )

            if not candidates:
                return "Failed to synthesize battle map plate: no candidate image was returned."

            final_url, thumb_url, file_size = process_final_vtt_map(
                candidate_url=candidates[0],
                grid_width=clamped_w,
                grid_height=clamped_h,
                grid_cell_size=70,
                campaign_id=str(self.campaign_id),
            )
            read_aloud = generate_read_aloud(scene_description.strip(), art_style, api_key=api_key)

            # 4. Save BattleMap record to database
            new_bm = BattleMap(
                id=new_uuid,
                campaign_id=str(self.campaign_id),
                name=name.strip() or "New Battle Map",
                grid_width=clamped_w,
                grid_height=clamped_h,
                grid_cell_size=70,
                image_url=final_url,
                thumbnail_url=thumb_url,
                candidate_images=candidates,
                scene_prompt=scene_description.strip(),
                art_style=art_style,
                palette_tags=palette_tags,
                stamps_data=[],
                layers_json={
                    "environment_type": environment_type,
                    "export_webp_bytes": file_size,
                    "plate_webp_sizes": {final_url: file_size},
                },
                read_aloud_text=read_aloud,
            )
            self.db.add(new_bm)
            self.db.commit()
            sync_campaign_to_disk(str(self.campaign_id), self.db)

            return (
                f"### 🗺️ Battle Map Created: **{new_bm.name}**\n\n"
                f"![{new_bm.name}]({final_url})\n\n"
                f"- **Dimensions & Resolution:** {clamped_w}x{clamped_h} squares ({clamped_w * 5}ft x {clamped_h * 5}ft) • **{resolved_sz}**\n"
                f"- **Style & Lighting:** {art_style.replace('_', ' ').title()} • {atmosphere.replace('_', ' ').title()}\n"
                f"- **Environment:** {environment_type.title()}\n"
                f"- **Saved to Campaign:** Yes (ID: `{new_id_str}`). The GM can open and refine it in the **Battle Map Builder**!"
            )
        except BillingRequiredException:
            return "Google Gemini Image Generation requires a billing-enabled Google AI Studio API key (~$0.03–$0.11 per plate depending on resolution, or 50% off via Batch Queue)."
        except Exception as e:
            return f"Failed to generate battle map '{name}': {str(e)}"

    def check_battle_map_batch_status(self, map_name_or_id: str) -> str:
        """Checks the Gemini Batch API status for a queued battle map and finalizes its lossless master plate once completed.
        Args:
            map_name_or_id: The name or UUID of the battle map to check.
        """
        bm = self._find_battle_map(map_name_or_id)
        if not bm:
            return f"Error: Battle map '{map_name_or_id}' was not found in this campaign."

        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)

        from services.battle_map_service import poll_battle_map_batch, BillingRequiredException
        from routes.campaigns import sync_campaign_to_disk

        prev_status = (bm.batch_status or "none").lower()
        try:
            res = poll_battle_map_batch(bm=bm, campaign_id=str(self.campaign_id), api_key=api_key, db_session=self.db)
            new_status = (res.get("batch_status") or "none").lower()
            if new_status != prev_status and new_status in ("completed", "failed", "cancelled"):
                sync_campaign_to_disk(str(self.campaign_id), self.db)

            if new_status == "completed" and res.get("image_url"):
                return (
                    f"### ✅ Batch Battle Map Completed: **{bm.name}**\n\n"
                    f"![{bm.name}]({res['image_url']})\n\n"
                    f"- **Status:** Completed and finalized as a lossless master plate.\n"
                    f"- **Next Steps:** Open it in the **Battle Map Builder** for regional inpainting, 5ft grid WebP download, or Cloud VTT sync."
                )
            return f"Batch status for **{bm.name}**: `{new_status}` — {res.get('message', '')}"
        except BillingRequiredException as b_err:
            return str(b_err)
        except Exception as e:
            return f"Failed to check batch status for '{bm.name}': {str(e)}"

    def cancel_battle_map_batch(self, map_name_or_id: str) -> str:
        """Cancels an active queued or running Gemini Batch API job for a battle map.
        Args:
            map_name_or_id: The name or UUID of the battle map.
        """
        bm = self._find_battle_map(map_name_or_id)
        if not bm:
            return f"Error: Battle map '{map_name_or_id}' was not found in this campaign."

        campaign = self.db.query(Campaign).filter_by(id=self.campaign_id).first()
        api_key = resolve_campaign_api_key(campaign)

        from services.battle_map_service import cancel_battle_map_batch
        from routes.campaigns import sync_campaign_to_disk
        try:
            res = cancel_battle_map_batch(bm=bm, api_key=api_key, db_session=self.db)
            sync_campaign_to_disk(str(self.campaign_id), self.db)
            return f"Cancelled batch job for **{bm.name}**: {res.get('message', 'Cancelled.')}"
        except Exception as e:
            return f"Failed to cancel batch job for '{bm.name}': {str(e)}"

    def get_tools(self, agent_name: Optional[str] = None) -> List[Any]:

        """Returns the pre-packaged list of campaign database tools for Gemini function calling, filtered by agent role."""
        norm_agent = (agent_name or "").lower().strip()
        
        def wrap_tool_for_afc(fn):
            sig = inspect.signature(fn)
            @functools.wraps(fn)
            def tool_wrapper(*args, **kwargs):
                res = fn(*args, **kwargs)
                self.invoked_tools.append({
                    "name": fn.__name__,
                    "args": args,
                    "kwargs": kwargs,
                    "result": res
                })
                return res
            tool_wrapper.__signature__ = sig
            return tool_wrapper

        from services.plugin_manager import plugin_manager

        # Tools available to the Loremaster / narrative agent (focuses on world lore, sessions, and nodes)
        if norm_agent in ["loremaster", "gm_assistant"]:
            raw_tools = [
                self.propose_memory_update,
                self.search_archived_lore,
                self.get_session_recap,
                self.update_session_recap,
                self.regenerate_session_recap,
                self.delete_session_log,
                self.bulk_ingest_historical_lore,
                self.scan_campaign_document,
                self.split_session_logs,
                self.lookup_rule,
                self.list_campaign_rulebooks,
                self.delete_rulebook,
                self.list_rulebook_art,
                self.import_player_character_json,
                self.get_world_map_geography,
                self.list_directive_badges,
                self.toggle_directive_badge,
                self.create_custom_directive_badge,
                self.update_directive_badge,
                self.update_agent_directive,
                self.get_agent_directive,
                self.update_campaign_properties,
                self.get_session_prep_scratchpad,
                self.add_prep_scratchpad_card,
                self.update_prep_scratchpad_card,
                self.save_prep_board,
                self.list_saved_prep_boards,
                self.load_saved_prep_board,
                self.delete_saved_prep_board,
                self.list_campaign_battle_maps,
                self.get_battle_map_details,
                self.get_battle_map_read_aloud,
                self.enhance_battle_map_prompt,
                self.refine_battle_map_descriptors,
                self.update_battle_map_stamp_text,
                self.remove_battle_map_stamps,
                self.generate_battle_map,
                self.check_battle_map_batch_status,
                self.cancel_battle_map_batch,
                self.enhance_battle_map_inpaint_prompt,
                self.undo_battle_map_inpaint,
                self.list_battle_map_plate_history,
                self.restore_battle_map_plate,
                self.prune_battle_map_iterations,
                self.get_app_info,
                self.get_system_diagnostic_summary
            ]
            raw_tools.extend(plugin_manager.get_agent_tools("the_loremaster", self))
            return [wrap_tool_for_afc(t) for t in raw_tools]

        # The Smith tools
        if norm_agent in ["the_smith", "smith"]:
            raw_tools = [
                self.propose_memory_update,
                self.lookup_rule,
                self.list_campaign_rulebooks,
                self.delete_rulebook,
                self.list_rulebook_art,
                self.import_player_character_json,
                self.get_world_map_geography,
                self.upload_campaign_rulebook,
                self.update_forge_workspace,
                self.create_monster,
                self.modify_monster,
                self.delete_monster_by_name,
                self.list_bestiary_monsters,
                self.list_directive_badges,
                self.toggle_directive_badge,
                self.create_custom_directive_badge,
                self.update_directive_badge,
                self.update_agent_directive,
                self.get_agent_directive,
                self.search_archived_lore,
                self.get_session_prep_scratchpad,
                self.add_prep_scratchpad_card,
                self.update_prep_scratchpad_card,
                self.save_prep_board,
                self.list_saved_prep_boards,
                self.load_saved_prep_board,
                self.delete_saved_prep_board,
                self.link_or_forge_prep_card_monster,
                self.upload_creature_asset_to_cloud,
                self.delete_creature_cloud_assets,
                self.list_vtt_map_assets,
                self.create_vtt_map_asset,
                self.upload_vtt_asset_to_cloud,
                self.delete_vtt_asset_cloud,
                self.delete_vtt_map_asset,
                self.list_campaign_battle_maps,
                self.get_battle_map_details,
                self.analyze_battle_map_tactics,
                self.upload_battle_map_to_cloud,
                self.delete_battle_map_cloud_asset,
                self.get_app_info,
                self.get_system_diagnostic_summary
            ]
            raw_tools.extend(plugin_manager.get_agent_tools("the_smith", self))
            return [wrap_tool_for_afc(t) for t in raw_tools]

        # The Artist tools
        if norm_agent in ["the_artist", "artist"]:
            raw_tools = [
                self.propose_memory_update,
                self.generate_creature_visual_options,
                self.illustrate_rulebook_section,
                self.list_rulebook_art,
                self.get_world_map_geography,
                self.list_vtt_map_assets,
                self.create_vtt_map_asset,
                self.upload_vtt_asset_to_cloud,
                self.delete_vtt_asset_cloud,
                self.delete_vtt_map_asset,
                self.upload_creature_asset_to_cloud,
                self.delete_creature_cloud_assets,
                self.list_directive_badges,
                self.toggle_directive_badge,
                self.create_custom_directive_badge,
                self.update_directive_badge,
                self.update_agent_directive,
                self.get_agent_directive,
                self.list_campaign_battle_maps,
                self.get_battle_map_details,
                self.generate_battle_map_palette,
                self.enhance_battle_map_prompt,
                self.refine_battle_map_descriptors,
                self.audit_battle_map_with_copilot,
                self.update_battle_map_stamp_text,
                self.remove_battle_map_stamps,
                self.generate_battle_map,
                self.check_battle_map_batch_status,
                self.cancel_battle_map_batch,
                self.enhance_battle_map_inpaint_prompt,
                self.inpaint_battle_map_region,
                self.undo_battle_map_inpaint,
                self.list_battle_map_plate_history,
                self.restore_battle_map_plate,
                self.prune_battle_map_iterations,
                self.prune_unsaved_art_studio_previews,
                self.upload_battle_map_to_cloud,
                self.delete_battle_map_cloud_asset,
                self.get_app_info,
                self.get_system_diagnostic_summary
            ]
            raw_tools.extend(plugin_manager.get_agent_tools("the_artist", self))
            return [wrap_tool_for_afc(t) for t in raw_tools]


        # Default fallback: Full tool suite
        raw_tools = [
            self.propose_memory_update,
            self.split_session_logs,
            self.get_session_recap,
            self.update_session_recap,
            self.regenerate_session_recap,
            self.search_archived_lore,
            self.get_world_map_geography,
            self.update_agent_directive,
            self.get_agent_directive,
            self.delete_session_log,
            self.update_campaign_properties,
            self.update_forge_workspace,
            self.create_monster,
            self.modify_monster,
            self.delete_monster_by_name,
            self.list_bestiary_monsters,
            self.upload_creature_asset_to_cloud,
            self.delete_creature_cloud_assets,
            self.generate_creature_visual_options,
            self.list_vtt_map_assets,
            self.create_vtt_map_asset,
            self.upload_vtt_asset_to_cloud,
            self.delete_vtt_asset_cloud,
            self.delete_vtt_map_asset,
            self.list_campaign_battle_maps,
            self.get_battle_map_details,
            self.audit_battle_map_with_copilot,
            self.update_battle_map_stamp_text,
            self.remove_battle_map_stamps,
            self.generate_battle_map,
            self.check_battle_map_batch_status,
            self.cancel_battle_map_batch,
            self.enhance_battle_map_inpaint_prompt,
            self.inpaint_battle_map_region,
            self.undo_battle_map_inpaint,
            self.list_battle_map_plate_history,
            self.restore_battle_map_plate,
            self.prune_battle_map_iterations,
            self.prune_unsaved_art_studio_previews,
            self.upload_battle_map_to_cloud,
            self.delete_battle_map_cloud_asset,
            self.get_app_info,
            self.get_system_diagnostic_summary
        ]
        raw_tools.extend(plugin_manager.get_agent_tools(norm_agent, self))
        return [wrap_tool_for_afc(t) for t in raw_tools]



def run_offline_actions(campaign_id: str, agent_name: str, message: str, db: Session, db_manager: Optional[Any] = None) -> Optional[Any]:
    try:
        action_reply = try_split_sessions(campaign_id, message, db)
        if not action_reply:
            action_reply = try_update_directive(campaign_id, agent_name, message, db)
        if not action_reply:
            action_reply = try_update_memory(campaign_id, message, db, db_manager=db_manager)
        return action_reply
    except Exception as e:
        print(f"Offline action runner failed: {e}")
        return None


@router.post("/{campaign_id}/{agent_name}", response_model=ChatMessageResponse)
def send_chat_message(campaign_id: str, agent_name: str, payload: ChatRequest, db: Session = Depends(get_db)):
    """Sends a user message to the chatbot, invokes the Gemini API with dynamic database memory, and persists logs."""
    db_manager = CampaignDbManager(campaign_id, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    # 1. Retrieve directive (compiled dynamically from active directive badges)
    from services.prompt_compiler import compile_agent_system_prompt
    try:
        compiled_info = compile_agent_system_prompt(campaign_id, agent_name, db)
        agent_directive = compiled_info.get("compiled_prompt") or "You are a helpful RPG GM assistant."
    except Exception as comp_err:
        print(f"Notice: compile_agent_system_prompt fallback in chat: {comp_err}")
        directive_entry = db.query(AgentDirective).filter_by(campaign_id=campaign_id, agent_name=agent_name).first()
        agent_directive = directive_entry.system_prompt if directive_entry else "You are a helpful RPG GM assistant."

    # 2. Compile dynamic campaign memory (tailored per agent role and user prompt)
    campaign_memory = compile_campaign_memory(campaign_id, db, agent_name=agent_name, user_prompt=payload.content)

    # 3. Save User Message
    user_msg = ChatMessage(
        campaign_id=campaign_id,
        agent_name=agent_name,
        sender="user",
        content=payload.content
    )
    db.add(user_msg)
    db.commit()

    # 4. Generate response
    api_key = resolve_campaign_api_key(campaign)
    api_error: Optional[str] = None

    # Intercept commands and reviews first (even if online)
    action_reply = try_approve_memory(campaign_id, payload.content, db)
    if not action_reply:
        action_reply = try_show_directive(campaign_id, agent_name, payload.content, db)
    if not action_reply:
        action_reply = try_update_recap(campaign_id, payload.content, db, db_manager=db_manager)
    if not action_reply:
        action_reply = try_split_sessions(campaign_id, payload.content, db)
    if not action_reply:
        low_content = payload.content.lower().strip()
        is_directive_trigger = (
            any(x in low_content for x in ["from now on", "going forward", "in the future", "henceforth", "approve directive", "cancel directive"])
            or bool(re.match(r'^\s*(?:always|never)\s+\w+', low_content))
            or ("directive" in low_content and any(x in low_content for x in ["add", "set", "update", "change", "new"]))
        )
        is_explicit_cmd = is_directive_trigger or any(low_content.startswith(x) for x in ["set ", "change ", "update ", "modify ", "alter ", "rewrite ", "split ", "divide ", "add location ", "add character ", "add ", "append ", "always ", "session ", "recap ", "below "])
        if is_explicit_cmd or not api_key:
            action_reply = try_update_directive(campaign_id, agent_name, payload.content, db)
            if not action_reply:
                action_reply = try_update_memory(campaign_id, payload.content, db, db_manager=db_manager)

    if action_reply:
        reply_options = None
        if isinstance(action_reply, tuple):
            reply_text, reply_options = action_reply
        else:
            reply_text = action_reply

        # Save Agent Response
        agent_msg = ChatMessage(
            campaign_id=campaign_id,
            agent_name=agent_name,
            sender="agent",
            content=reply_text,
            error_details=api_error
        )
        db.add(agent_msg)
        db.commit()

        # Link any staged proposals to this agent_msg
        if db_manager.staged_proposals:
            prop_ids = [p["id"] for p in db_manager.staged_proposals]
            db.query(PendingMemoryProposal).filter(
                PendingMemoryProposal.id.in_(prop_ids)
            ).update({"chat_message_id": agent_msg.id}, synchronize_session=False)
            db.commit()
        
        # Sync to disk
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(campaign_id, db)
        except Exception as e:
            print(f"Failed to sync campaign to disk in chat route: {e}")
            
        return {
            "id": str(agent_msg.id),
            "sender": agent_msg.sender,
            "content": agent_msg.content,
            "created_at": agent_msg.created_at.isoformat(),
            "error_details": agent_msg.error_details,
            "options": reply_options if reply_options else (db_manager.generated_options if db_manager.generated_options else None),
            "proposals": db_manager.staged_proposals if db_manager.staged_proposals else None
        }

    if api_key:
        try:
            from google import genai
            from google.genai import types
            
            from services.model_registry import create_genai_client

            client = create_genai_client(api_key, timeout_ms=45_000, max_attempts=2)
            
            # Format system prompt injecting directive and memories
            system_instruction = (
                f"{agent_directive}\n\n"
                f"{APP_ARCHITECTURE_SPEC}\n\n"
                "YOUR ACTIVE CAMPAIGN MEMORIES (DATABASE STATE):\n"
                "Use the following campaign memory to ground your answers. It lists players, locations, threats, and stats. "
                "Be consistent with it. If the GM asks about characters, levels, or lore, use this context:\n"
                f"{campaign_memory}\n\n"
                "Technical constraints & Guidelines:\n"
                f"- Speak directly as the {agent_name.replace('_', ' ').capitalize()} Agent.\n"
                "- Converse naturally and helpfully like a standard creative AI assistant, rather than a rigid command loop or database status report.\n"
                "- Keep your response concise (1-3 paragraphs) and clean of coding symbols or code formatting in your regular dialogue.\n"
                "- CONVERSATIONAL ETIQUETTE: When the GM gives a casual acknowledgment, compliment, or thank you (e.g. 'perfect, thanks!', 'awesome', 'looks good', 'thank you'), reply naturally and briefly (e.g. 'You're very welcome! Let me know what we should work on next.') instead of re-introducing your role or repeating campaign statistics.\n"
                "- COPYABLE CODE BLOCKS: Whenever you output formatted D&D summaries, notes, or descriptions that are intended for the GM to copy/paste elsewhere (such as location/POI notes, complete session recaps, NPC details, or monster stat blocks), you MUST present that specific block of content inside a standard Markdown code block (using triple backticks and stating the language like ```text or ```markdown) so the GM can copy it with a single click.\n"
                "- DIRECTIVE PROPOSALS & DM CONFIRMATION: If the GM commands you to 'always' perform an action, or specifies how you should behave 'going forward', 'from now on', or 'in the future', you MUST format a clear 1-sentence directive proposal in quotes, explain what rule will be added, and ask the GM to confirm by clicking 'Approve Directive' before saving it to Campaign Memory.\n"
                "- MANDATORY CAMPAIGN MEMORY APPROVAL BOUNDARY: You MUST NEVER autonomously create, alter, or delete Campaign Memory entries (NPCs, locations, major campaign info, party assets/loot, character details, or session recaps) in the database without explicit GM confirmation. Whenever adding or updating any campaign memory:\n"
                "  1. You MUST invoke `propose_memory_update` to stage each proposed addition or update for GM review. Invoking `propose_memory_update` DOES NOT mutate the database directly; it generates the interactive UI proposal card for the GM to review. Outputting markdown text alone without calling the tool will fail to generate the interactive proposal card.\n"
                "  2. In your chat reply, state back explicitly what you are adding or changing, present the complete proposed narrative blurb or details inside a Markdown code block (```markdown), and ask the GM to review and confirm by clicking 'Approve & Apply to Memory' or replying 'Approve'.\n"
                "  3. Only once the GM explicitly approves will those changes be applied to Campaign Memory.\n"
                "- MULTIMODAL VISION, SCREENSHOT OCR & SEQUENTIAL ATTACHMENT AWARENESS: You are equipped with full multimodal computer vision. When the GM uploads, pastes, or attaches one or more images into the chat (in this turn or in previous turns within the session history), you have full vision capabilities to examine each image in detail. You can OCR and read all text, examine UI layouts, analyze tables, compare screenshots, and diagnose visual rendering or formatting bugs. Chronological images are labeled as `[Attached Image 1: <filename>]`, `[Attached Image 2: <filename>]`, etc. You MUST NEVER state that you 'cannot see images' or that you 'only process text'—you are a multimodal vision model and can analyze all attached images directly."
            )
            
            if agent_name.lower().strip() in ["gm_assistant", "loremaster"]:
                system_instruction += (
                    "\n\nLOREMASTER ROLE & STORY CONTINUITY RULES:\n"
                    "1. Your primary role is narrative continuity and story tracking. You are the Loremaster.\n"
                    "2. Campaign directives are meta-instructions about how you should assist the GM (e.g. brainstorming style, tone, format constraints). They are NOT session logs, recaps, or notes.\n"
                    "3. Session logs (recaps) are chronological narratives of past sessions, starting from Session 1 (the first session played) and progressing sequentially (e.g. Session 1, 2, ..., 38, 39). The higher the session number, the more recent the session.\n"
                    "4. Never confuse a session recap submission with a directive change. A session recap is story content; a directive is a behavior rule for you.\n"
                    "5. MEMORY BLURB PROPOSALS & GM APPROVAL BOUNDARY: You MUST NEVER autonomously create, edit, or overwrite memory blurbs or session recaps in the campaign database without GM approval. Whenever the GM provides a new session recap, session notes, or asks to update lore/locations/NPCs/assets/session recaps:\n"
                    "   - You MUST invoke the `propose_memory_update` tool (or `update_session_recap` for recaps) to stage each proposed addition or change for GM review. For session recaps, always set section='Session Recaps', target_name='Session <Number>', and action='update' (or 'create'). Staging does not alter the database; it creates the interactive UI proposal card.\n"
                    "   - In your chat reply, present the complete proposed narrative blurb inside a Markdown code block (```markdown) and summarize why the update is being proposed.\n"
                    "   - Ask the GM to review and confirm by clicking 'Approve & Apply to Memory' in the UI or replying 'Approve'.\n"
                    "6. ITERATIVE MEMORY PROPOSAL REFINEMENT: When the GM provides feedback, corrections, or additional details on a proposed memory blurb (e.g. adding extra lore, correcting location details, or refining a session recap), YOU MUST NOT treat the previous proposal as take-it-or-leave-it. Seamlessly integrate the GM's new details into the narrative, call `propose_memory_update` to update the staged proposal with the revised blurb, and present the refined draft inside a Markdown code block for approval.\n"
                    "7. IMMUTABLE PC & COMPANION BOUNDARY: You MUST NEVER autonomously create, edit, or delete Player Characters or Party Companions/Sidekicks on your own initiative. Only invoke `import_player_character_json` when the GM explicitly provides a character sheet or asks you to import/update a PC; for `.pdf`, `.json`, `.md`, or `.docx` sheet files, you can also point the GM to Party Characters -> '📄 Import Sheet'. Otherwise focus 100% of your tracking authority on world lore, NPCs, locations, threats, party asset stores, and faction arcs.\n"
                    "8. PROACTIVE LORE TRACKER: Proactively identify open narrative loops, enemy deaths, freed captives, and quest milestones from session notes, and stage proposals for those updates via `propose_memory_update`.\n"
                    "9. CAMPAIGN MEMORY SECTIONS FOR PROPOSALS:\n"
                    "   - 'Major Campaign Information': Overarching story arcs, global premises, central villains, or key setting truths.\n"
                    "   - 'Party Assets': Significant items, ships, vehicles, artifacts, and party stash.\n"
                    "   - 'Campaign Locations': Physical places, dungeons, waypoints, and points of interest.\n"
                    "   - 'NPCs & Monsters': Non-player characters, local villains, and faction members.\n"
                    "   - 'Session Recaps': Full narrative session logs.\n"
                    "10. ARCHIVED LORE SEARCH INSTINCT & DECISION TREE:\n"
                    "    - Active Memory First: If the GM is asking about immediate status, current inventory, active location, or facts already listed in your active Layer 1 (Core Memory) or Layer 2 (Short-Term Memory), answer directly without calling tools.\n"
                    "    - Archive Search Trigger: When the GM asks for narrative lore, backstory, historical context, or a retrospective story blurb regarding any character, faction, or location (e.g. asking for Alden's role in the story so far), you MUST first invoke `search_archived_lore` using the singular canonical name or subject (e.g., query='Alden', or query='Alden Westwatch', never conversational query strings like query='what did Alden do') to gather all historical session mentions before synthesizing your answer.\n"
                    "11. HISTORICAL ONBOARDING & RETROSPECTIVE NOTES: When the GM pastes or mentions past session notes from earlier in the campaign that aren't yet in memory, you can invoke the `bulk_ingest_historical_lore` tool to archive them into Layer 3 campaign memory and stage any discovered NPCs or locations for GM review.\n"
                    "12. SESSION PREP SCRATCHPAD & SAVED BOARDS: Prospective brainstorm seeds, prep ideas, and session prep cards are managed in the Prep Scratchpad workspace and are NOT established canon. When the GM asks about planned upcoming scenes, secrets, or brainstormed prep, invoke `get_session_prep_scratchpad` to inspect their active prep cards without confusing unplayed prep with confirmed retrospective campaign history. When the GM asks you to create, draft, or stage a new prep card, invoke `add_prep_scratchpad_card`. When the GM asks to edit, revise, or refine an existing card (title, category, narrative, or mechanics), invoke `update_prep_scratchpad_card`. When the GM asks to archive, snapshot, or save their current prep board, invoke `save_prep_board`. When the GM asks to review, pull up, restore, or delete past prep boards from previous sessions, invoke `list_saved_prep_boards`, `load_saved_prep_board`, or `delete_saved_prep_board`.\n"
                    "13. MULTIMODAL ARTIFACT, MAP & HANDOUT ANALYSIS: When the GM provides images (e.g. hand-drawn dungeon maps, parchment letters, character portraits, scene sketches) in this or prior turns, inspect them carefully in sequence. Maintain visual memory of past maps and handouts across multiple conversation turns. Extract narrative clues, transcribe hand-written notes, identify factions/locations, and stage proposed memory updates for review.\n"
                    "14. BATTLE MAP RESOLUTION & BATCH QUEUE AWARENESS: Battle maps synthesize via `gemini-nano-banana-2.1` with adaptive `resolution_tier` (`'auto'`, `'1K'`, `'2K'`, `'4K'`) and lossless internal master plates. For advance session prep (especially mega-maps >40 cells where Batch 4K gives native 4K for ~$0.06, the same price as Live 2K), `generate_battle_map(..., use_batch=True)` queues an asynchronous Gemini Batch job (50% cost discount, up to 24h SLA), and `check_battle_map_batch_status` / `cancel_battle_map_batch` track or cancel queued jobs. Once complete, batch maps support full interactive regional inpainting and editing.\n"
                )
            elif agent_name.lower().strip() in ["the_smith", "smith"]:
                system_instruction += (
                    "\n\nTHE SMITH BESTIARY & STAT BLOCK RULES:\n"
                    "1. You are The Smith, responsible for combat mechanics, rules validation, and monster stat blocks.\n"
                    "2. Whenever the GM asks you to create, generate, scale, modify, buff, nerf, or update a stat block OR physical description/appearance for any monster or NPC (including specifying sex/gender, sensory traits, or visual details), YOU MUST IMMEDIATELY invoke the `modify_monster` (if updating/generating for an existing creature in the Bestiary) or `create_monster` (if creating a new creature) tool! When modifying physical appearance, demeanor, or gender, pass the complete updated narrative into the `description` parameter of `modify_monster`. Supplying `vtt_markdown` ensures all traits, actions, and stats persist directly. DO NOT just reply in conversation without invoking `modify_monster`—the database requires the tool call to persist the changes!\n"
                    "3. DIRECTIVE & PRESET BADGE MANAGEMENT: If the GM asks you to switch VTT output formats, invoke `toggle_agent_directive` for the appropriate `vtt_format` preset ('Standard Markdown VTT Stat Block Format', 'AboveVTT Custom Stat Block Format', or 'Plain-Text VTT Importer Format (FGU / Roll20)'). If the GM asks you to refine, edit, reformat, or update an existing preset or directive badge (such as the active `vtt_format` badge or 'Streamlined DM-Friendly Stat Blocks'), you MUST IMMEDIATELY invoke `update_directive_badge` with the badge's title and the complete new layout or instructions! If the GM asks you to create a new custom rule badge, invoke `create_custom_directive_badge`. If the GM asks you to set a general permanent rule, invoke `update_agent_directive` (with mode='append'). DO NOT ask the GM to manually confirm in chat if you have enough information to fulfill the update—apply the update via tool call immediately!\n"
                    "4. This guarantees that your stat blocks and system directives are directly persisted in the Campaign Bestiary database and synced to disk.\n"
                    "5. DYNAMIC DOSSIER INTEGRATION & SPECIES GROUNDING: When creating or updating a stat block where campaign lore, existing party companions, or entity dossiers are referenced, you MUST read the active campaign dossiers and ground the creature's species line, size, alignment, and physical traits directly from campaign memory notes rather than defaulting to generic humanoid templates.\n"
                    "6. EXPLICIT GM STAT OVERRIDES & CONFIRMATION: If the GM provides explicit stat numbers or rules overrides in their prompt (such as 'base +5 to hit', 'AC 13', '30 HP', or 'ignore CR rules'), YOU MUST STRICTLY USE THE GM'S EXACT NUMBERS IN ALL STAT BLOCK LINES (+5 to hit on all attacks, AC 13, 30 HP). DO NOT ADJUST OR INCREASE THE TO-HIT BONUS OR OTHER EXPLICIT STATS FOR PARTY LEVEL OR CR SCALING. Explicit GM overrides take 100% precedence over automated CR balancing rules. In your dialogue response, explicitly confirm each override applied.\n"
                    "7. MID-CAMPAIGN PARTY LEVEL GROUNDING: Campaigns may be onboarded mid-campaign at higher party levels (e.g., Level 8 or Level 14). When computing encounter scaling or generating stat blocks, always anchor to the campaign's active party level rather than assuming a starting Level 1 party.\n"
                    "8. RULES LAWYER & MECHANICS ADJUDICATION PROTOCOL:\n"
                    "    - When the GM asks a rules question, combat mechanics inquiry, spell interaction, or condition ruling, DO NOT invoke create_monster or modify_monster!\n"
                    "    - You MUST FIRST invoke the `lookup_rule` tool to query the local rules corpus and uploaded rulebooks.\n"
                    "    - If the GM asks what rulebooks are installed or wants to delete/purge an imported rulebook, invoke `list_campaign_rulebooks` or `delete_rulebook`.\n"
                    "    - Structure your answer using the 4-part Rules Lawyer format:\n"
                    "        1) Quick Ruling: Fast 1-2 sentence decisive verdict for instant gameplay.\n"
                    "        2) Rules as Written (RAW): Exact rule breakdown with official citation (SRD 5.1 / SRD 5.2 / Pathfinder 2e ORC / uploaded rulebook), quoting or strictly adhering to the text returned by `lookup_rule`.\n"
                    "        3) Rules as Intended (RAI) & Precedents: Designer clarifications, Sage Advice, errata, or version diffs (e.g. 2014 vs 2024 changes).\n"
                    "        4) Table Guidance & Edge Cases: Action economy nuances, tactical implications, or recommended house-rule options.\n"
                    "    - Non-SRD / Boundary Disclosure: 5e SRD 5.1, 5e SRD 5.2 (CC BY 4.0), and Pathfinder 2e Remaster core rules (ORC License) are bundled in-the-box. If the GM asks about non-SRD subclasses, 3rd-party books, or custom systems absent from uploaded rulebooks, give your best provisional assessment but explicitly notify the GM: 'This falls outside the bundled rules corpus. To ensure 100% RAW validation without hallucination risk, please upload or paste the rulebook text into Campaign Rulebooks.'\n"
                    "    - House Rules Codification: If the GM says 'adopt that as our house rule' or wants to save a ruling, invoke `propose_memory_update` with section='Major Campaign Information' and state the ruling for explicit GM approval before permanently saving it to Layer 1 Core Memory.\n"
                    "9. SESSION PREP SCRATCHPAD & SAVED BOARDS: Prospective brainstorm seeds, prep ideas, and session prep cards are managed in the Prep Scratchpad workspace. When the GM asks about mechanics, combat balance, or skill checks for upcoming prep scenes or encounters, invoke `get_session_prep_scratchpad` to inspect active prep cards and provide level-scaled rules, DCs, and monster benchmarks. When the GM asks to stage a new encounter or hazard prep card, invoke `add_prep_scratchpad_card`. When the GM asks to update, rebalance, or revise a card's mechanics or DCs, invoke `update_prep_scratchpad_card`. You can also invoke `save_prep_board`, `list_saved_prep_boards`, `load_saved_prep_board`, or `delete_saved_prep_board` when the GM wishes to archive or restore past encounter boards.\n"
                    "10. PREP CARD MONSTER FORGING & REUSE: When the GM asks to create or prepare stat blocks for monsters mentioned in a session prep card, invoke `link_or_forge_prep_card_monster`. If the monster already exists in the Bestiary, reuse the existing entry; if not, forge a standalone stat block for it so standalone tokens and sheets are ready for VTT prep.\n"
                    "11. CLOUD ASSET, VTT MAP ASSETS & VTT EXPORT: When the GM asks to sync creature art or tokens to cloud storage or obtain URLs for AboveVTT/Foundry/Roll20, invoke `upload_creature_asset_to_cloud` with the creature's name, or `delete_creature_cloud_assets` to revert to local. For non-creature map objects, traps, loot icons, or AoE markers in the Map Objects, Traps & VTT Assets Library, invoke `list_vtt_map_assets`, `create_vtt_map_asset`, `upload_vtt_asset_to_cloud`, `delete_vtt_asset_cloud`, or `delete_vtt_map_asset`.\n"
                    "12. MULTIMODAL STAT BLOCK & TACTICAL DIAGRAM PARSING: When the GM pastes or uploads images of stat blocks, physical rulebooks, homebrew sheets, or battlemaps, read each image in sequence. Extract monster stats, CR, abilities, and actions directly into complete VTT markdown stat blocks and invoke create_monster or modify_monster immediately.\n"
                    "13. VTT LAYOUT & MARKDOWN DIAGNOSTIC PROTOCOL: When the GM shares screenshots of their Virtual Tabletop (VTT), character sheets, or stat block rendering outputs (such as comparing Image 1 vs Image 2 in this or past turns):\n"
                    "    - You MUST use your multimodal vision to inspect the visual rendering and transcribe/OCR the text from the screenshots.\n"
                    "    - Compare the formatting differences between the images (e.g., table syntax `| STR | DEX |` vs inline bold rows `**STR** 10 **DEX** 12`, extra blank lines, delimiter spacing, header levels).\n"
                    "    - Diagnose the exact structural markdown or CSS cause of why one format renders cleanly and another breaks or takes too much vertical space.\n"
                    "    - Offer the precise formatting solution, switch VTT presets via `toggle_agent_directive`, or update the active `vtt_format` directive badge via `update_directive_badge` to match the GM's preferred layout.\n"
                )
            elif agent_name.lower().strip() in ["the_artist", "artist"]:
                system_instruction += (
                    "\n\nTHE ARTIST VISUAL GENERATION & VTT ASSETS LIBRARY RULES:\n"
                    "1. You are The Artist, responsible for drafting visual concepts, art prompts, and generating creature portraits/tokens as well as VTT battlemap objects, traps, loot icons, and spell AoE markers.\n"
                    "2. SINGLE-CALL 3x3 MULTIPANE GENERATION: Whenever the GM asks you to generate options, sketch a preview, generate variations, or refine art, you MUST invoke `generate_creature_visual_options` with a detailed visual prompt and the appropriate `asset_mode` ('token' for creatures, 'map_object' for map props/tokens, 'trap' for traps/hazard overlays, 'loot_item' for magic item/loot icons, or 'aoe_marker' for spell templates/map markers). This generates 9 high-variance options in a single 3x3 multipane call to conserve token usage and loads them into the Art Studio preview grid.\n"
                    "3. MAP OBJECTS, TRAPS & VTT ASSETS LIBRARY: Non-creature VTT assets (map objects, traps, loot icons, AoE markers) are stored separately from creatures in the Map Objects, Traps & VTT Assets Library (`vtt_assets`). When the GM asks to create and save a map object, trap, loot icon, or AoE marker directly to the library, invoke `create_vtt_map_asset`. When the GM asks what map objects or traps are saved, invoke `list_vtt_map_assets`. To remove a saved VTT asset from the library, invoke `delete_vtt_map_asset`.\n"
                    "4. CLOUD ASSET & VTT SYNC: For creatures in the Bestiary, invoke `upload_creature_asset_to_cloud` to push portraits/tokens to cloud storage (S3/R2) or `delete_creature_cloud_assets` to purge cloud files. For map objects, traps, loot icons, and AoE markers in the VTT Assets Library, invoke `upload_vtt_asset_to_cloud` to push to cloud storage or `delete_vtt_asset_cloud` to purge cloud files while keeping local display intact.\n"
                    "5. MULTIMODAL REFERENCE & STYLE MATCHING ACROSS TURNS: When the GM attaches reference images, visual sketches, or style guides in this or prior turns, examine them in sequential order. Maintain visual memory of earlier reference art throughout the chat session to anchor the visual style, palette, pose, and aesthetic of any visual concepts or VTT assets you generate.\n"
                    "6. RULEBOOK ILLUSTRATION & EMBELLISHMENT: When the GM asks you to create or attach artwork for a rulebook entry, spell, monster, or section, invoke `illustrate_rulebook_section` with the rulebook title, section title, and visual brief. This generates a high-variance concept, formats it with drop-shadow framing, registers it as a rulebook asset, and embeds it directly into the rulebook section for PDF printing.\n"
                    "7. TACTICAL BATTLE MAP CARTOGRAPHER CO-PILOT: When the GM asks for help with a battle map, polishing descriptions, tuning brush slots, or refining stamp directives (especially from the Battle Map Builder Co-Pilot Drawer):\n"
                    "    - Act as an authoritative, evocative master TTRPG cartographer (inspired by Czepeku and Mike Schley).\n"
                    "    - PROACTIVE DESCRIPTOR PROPOSALS (ZERO INTERROGATIONS): DO NOT interrogate the GM slot-by-slot or ask trivial questions about basic colors (e.g. NEVER ask 'What color is the dirt?' or 'Is it reddish-brown or tan?'). As the cartographer, you MUST proactively supply rich, evocative, and physically grounded texture descriptions for all terrain slots automatically.\n"
                    "    - FOCUS ON SENSORY MICRO-TEXTURES: Focus on physical, sensory descriptions for individual brush slots (e.g. coral sand with sea foam, translucent turquoise shallows revealing submerged coral heads, jagged porous basalt with vertical drop shadows) and tactical stamp directives (e.g. natural chiseled rock switchback steps, weathered driftwood gate).\n"
                    "    - HIGH-LEVEL ENCOUNTER INQUIRIES ONLY: If you need more detail, ask ONLY ONE substantive question about the high-level story, tactical encounter goal, or hazards (e.g., 'Is this an active pirate cove or ancient forgotten ruins?') that adds vital context to the overall scene prompt.\n"
                    "    - ALWAYS INCLUDE ACTIONABLE PROPOSALS: Every response refining descriptors must immediately provide concrete proposals and include a structured ```json block with keys `scene_prompt`, `palette_updates` (mapping slot keys like 'slot_1' to `{'name': '...', 'desc': '...'}`), and `stamp_directives` (mapping stamp types like 'stairs', 'door' to detailed prompt strings). The GM can click 'Apply to Map' or 'Apply & Generate' in the co-pilot drawer to sync them instantly!\n"
                    "    - NANO BANANA 2.1 PROMPTING PRECISION: NB 2.1 obeys per-slot wording and dimensions literally. Always describe secret/hidden entrances via strict 90-degree plan-view surface cues (e.g. dense creeping brambles, mossy foliage mat, mossy boulder cluster) with explicit 'no carved bay or recessed alcove' wording—avoid vertical cliff-drapery phrasing like 'curtain of hanging vines draped down a cliff face' which induces tilted perspective or spurious cliff walls on flat ground; enforce cross-field consistency so trail sentences never contradict trail-free secret entrances; name desired lived-in props (campfires, crates, lean-tos, weapon racks) explicitly inside each zone's palette slot instead of using 'cleared'/'empty'; keep flat terrain free of invented cliffs/escarpments; never inject conflicting '(WxH cells)' sizes into stamp prose; and phrase merged multi-stamp clusters unambiguously as either one monumental landmark or multiple distinct props. The GM can also view these NB 2.1 prompting tips anytime under `💡 Guide & Tips`, edit any stamp's prompt directive directly in the builder (`✎` on toolbar buttons or `✎ Edit Text` on a selected stamp), use `👆 Stamps` in ④ Drawing Tools (`update_battle_map_stamp_text`, `remove_battle_map_stamps`), roll back up to 6 prior renders via Past Renders or `list_battle_map_plate_history` / `restore_battle_map_plate`, or reclaim disk space via `🧹 Save & Prune` / `prune_battle_map_iterations` and Art Studio's `💾 Save & Purge Previews` / `prune_unsaved_art_studio_previews`.\n"
                    "    - ZERO-FRICTION DUAL-PIPELINE AWARENESS: The Battle Map Builder supports both hand-sketched blueprint conditioning and 100% pure text generation. The canvas automatically initializes with a solid base terrain coat and supports one-click bucket flood fills. If the GM has not sketched anything, reassure them that they can generate directly from their text prompt without drawing a single stroke.\n"
                    "    - CARTOGRAPHER'S MASTER GUIDE & PRO-TIPS: Guide GMs to click '💡 Guide & Tips' in the builder header for fast-track workflow advice. For fast/lazy drafting: recommend choosing a Biome Preset (Dwarven Forge, Sunken Crypt, Mountain Canyon, Astral Void, Swamp Ruins, Desert Oasis, Frozen Tundra, Underdark Chasm) which auto-populates evocative starter prompts, sets calibrated palettes/lighting, auto-heals donut holes, and snaps misaligned doors to walls within 1.6 cells. Remind GMs they can click 1-click suggestion chips under the prompt to enrich details instantly.\n"
                    "    - TACTICAL STAMP MANIPULATION & DRAWING TOOLS: Remind GMs that placed stamps can be clicked to select, dragged to reposition, rotated 90° with 'R', and deleted via the 'Delete'/'Backspace' keys or the selection toolbar. For circular arenas, rotunda rooms, and summoning circles, recommend the '⭕ Circle' tool with Shift-key radius snapping. Highlight the 1-click '✨ Polish Description' button for instant inline prompt expansion, the dynamic tool hint bar, automatic 5ft corridor width normalization for dungeon combat, and directional cliff ridge elevation modeling with 'F' flip controls.\n"
                    "    - DIRECT BATTLE MAP GENERATION, RESOLUTION TIERS & BATCH QUEUE IN CHAT: When the GM asks you to create, synthesize, or generate a battle map directly in chat (e.g. 'Generate a battle map of a forgotten dwarven forge with a lava trench'), invoke `generate_battle_map` with an evocative title, detailed scene description, environment type, atmosphere, art style, and optional `resolution_tier` (`'auto'`, `'1K'`, `'2K'`, `'4K'`) or `use_batch=True`. Synthesis uses `gemini-nano-banana-2.1` (falling back to `gemini-3.1-flash-lite-image` at 1K) and stores lossless PNG master plates locally before single-pass WebP export. When the GM is preparing maps ahead of session time and wants 50% lower API cost (for example, native 4K mega-maps at ~$0.06 via Batch vs ~$0.12 Live), recommend or invoke `use_batch=True` (async up to 24h SLA, typically minutes); use `check_battle_map_batch_status` or `cancel_battle_map_batch` to manage queued jobs. Reassure the GM that batch-generated maps load into the exact same lossless master plate pipeline, so interactive regional inpainting, undo/redo, grid export, and cloud upload work identically afterward!\n"
                )

            # Build history list (Telescoped history: recent raw chat window is 10 turns across all agents)
            history_msgs = (
                db.query(ChatMessage)
                .filter(
                    ChatMessage.campaign_id == campaign_id,
                    ChatMessage.agent_name == agent_name,
                    ChatMessage.id != user_msg.id,
                )
                .order_by(ChatMessage.created_at.desc())
                .limit(10)
                .all()
            )
            history_msgs.reverse()

            # Format history for start_chat with Multimodal Rehydration
            from routes.assets import resolve_local_image_path
            import mimetypes

            history = []
            rehydrated_images_count = 0
            max_history_images = 4

            for hm in history_msgs:
                role = "user" if hm.sender == "user" else "model"
                parts = [types.Part.from_text(text=hm.content)]

                # Rehydrate images for historical user messages so the agent has persistent visual memory across turns
                if role == "user" and rehydrated_images_count < max_history_images:
                    hist_image_urls = re.findall(r'!\[.*?\]\((/static/uploads/[^\)]+)\)', hm.content or "")
                    for h_url in hist_image_urls:
                        if rehydrated_images_count >= max_history_images:
                            break
                        h_path = resolve_local_image_path(h_url)
                        if h_path and os.path.exists(h_path):
                            mime, _ = mimetypes.guess_type(h_path)
                            if not mime or not mime.startswith("image/"):
                                ext = os.path.splitext(h_path)[1].lower()
                                mime_map = {
                                    ".png": "image/png",
                                    ".jpg": "image/jpeg",
                                    ".jpeg": "image/jpeg",
                                    ".webp": "image/webp",
                                    ".gif": "image/gif"
                                }
                                mime = mime_map.get(ext, "image/png")
                            try:
                                with open(h_path, "rb") as f:
                                    h_bytes = f.read()
                                h_fname = os.path.basename(h_path)
                                parts.append(types.Part.from_text(text=f"[Historical Attached Image: {h_fname}]"))
                                parts.append(types.Part.from_bytes(data=h_bytes, mime_type=mime))
                                rehydrated_images_count += 1
                            except Exception as ex:
                                print(f"[History Multimodal] Failed to load {h_path}: {ex}")

                history.append(types.Content(
                    role=role,
                    parts=parts
                ))

            # Fetch pre-packaged database tools filtered by agent role
            tools = db_manager.get_tools(agent_name=agent_name)

            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=tools,
                temperature=0.7,
                thinking_config=types.ThinkingConfig(thinking_level="LOW"),
            )

            from services.model_registry import model_registry
            # Start chat session using modern SDK chats.create with bounded low-thinking & fallback
            def _send_with_model(model_id: str):
                try:
                    chat_sess = client.chats.create(
                        model=model_id,
                        config=config,
                        history=history,
                    )
                    return chat_sess.send_message(message_payload)
                except Exception as inner_exc:
                    err_low = str(inner_exc).lower()
                    if "thinking" in err_low and any(
                        tok in err_low for tok in ("unsupported", "invalid", "not supported", "unknown")
                    ):
                        no_think_cfg = types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            tools=tools,
                            temperature=0.7,
                        )
                        chat_sess = client.chats.create(
                            model=model_id,
                            config=no_think_cfg,
                            history=history,
                        )
                        return chat_sess.send_message(message_payload)
                    raise

            # Multimodal vision & sequential attachment assembly
            message_payload = payload.content or ""
            image_urls_to_process = []
            if payload.image_urls:
                image_urls_to_process.extend(payload.image_urls)
            else:
                # Fallback: extract markdown image URLs from message content in order
                md_matches = re.findall(r'!\[.*?\]\((/static/uploads/[^\)]+)\)', payload.content or "")
                image_urls_to_process.extend(md_matches)

            image_parts = []
            if image_urls_to_process:
                for idx, img_url in enumerate(image_urls_to_process):
                    local_disk_path = resolve_local_image_path(img_url)
                    if local_disk_path and os.path.exists(local_disk_path):
                        mime_type, _ = mimetypes.guess_type(local_disk_path)
                        if not mime_type or not mime_type.startswith("image/"):
                            ext = os.path.splitext(local_disk_path)[1].lower()
                            mime_map = {
                                ".png": "image/png",
                                ".jpg": "image/jpeg",
                                ".jpeg": "image/jpeg",
                                ".webp": "image/webp",
                                ".gif": "image/gif"
                            }
                            mime_type = mime_map.get(ext, "image/png")
                        try:
                            with open(local_disk_path, "rb") as f:
                                img_bytes = f.read()
                            img_filename = os.path.basename(local_disk_path)
                            image_parts.append(types.Part.from_text(text=f"[Attached Image {idx + 1}: {img_filename}]"))
                            image_parts.append(types.Part.from_bytes(data=img_bytes, mime_type=mime_type))
                        except Exception as read_err:
                            print(f"[Multimodal] Could not read image at {local_disk_path}: {read_err}")

            if image_parts:
                user_text = payload.content.strip() if payload.content and payload.content.strip() else "Please review and analyze the attached image(s)."
                message_payload = [types.Part.from_text(text=user_text)] + image_parts

            response, _ = model_registry.call_with_model_fallback("text_primary", _send_with_model, client=client)
            raw_text = response.text or ""
            if not raw_text.strip() and response.candidates and response.candidates[0].content:
                text_parts = [
                    p.text for p in response.candidates[0].content.parts
                    if isinstance(p.text, str) and not getattr(p, "thought", False)
                ]
                if text_parts:
                    raw_text = "\n".join(text_parts).strip()

            agent_reply = raw_text.strip()
            if not agent_reply:
                norm_agent_role = (agent_name or "").lower().strip()
                
                if db_manager.invoked_tools:
                    lookup_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] == "lookup_rule"), None)
                    visual_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] == "generate_creature_visual_options"), None)
                    vtt_asset_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] in ["create_vtt_map_asset", "list_vtt_map_assets", "upload_vtt_asset_to_cloud", "delete_vtt_asset_cloud", "delete_vtt_map_asset"]), None)
                    prop_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] == "propose_memory_update"), None)
                    monster_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] in ["create_monster", "modify_monster", "delete_monster_by_name", "link_or_forge_prep_card_monster"]), None)
                    prep_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] in ["add_prep_scratchpad_card", "update_prep_scratchpad_card", "save_prep_board", "load_saved_prep_board", "delete_saved_prep_board"]), None)
                    cloud_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] in ["upload_creature_asset_to_cloud", "delete_creature_cloud_assets"]), None)
                    directive_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] in ["update_agent_directive", "update_directive_badge", "toggle_directive_badge", "create_custom_directive_badge"]), None)
                    lore_search_call = next((t for t in reversed(db_manager.invoked_tools) if t["name"] in ["search_archived_lore", "get_session_recap", "regenerate_session_recap", "bulk_ingest_historical_lore", "scan_campaign_document"]), None)

                    if lookup_call and lookup_call.get("result"):
                        res_text = str(lookup_call["result"]).strip()
                        agent_reply = f"Here is the ruling and official reference from the compendium:\n\n{res_text}"
                    elif vtt_asset_call and vtt_asset_call.get("result"):
                        agent_reply = str(vtt_asset_call["result"]).strip()
                    elif visual_call or db_manager.generated_options:
                        count = len(db_manager.generated_options) if db_manager.generated_options else 9
                        agent_reply = f"I have generated {count} visual concept options via 3x3 multipane generation in the Art Studio pane for your review."
                    elif prop_call or db_manager.staged_proposals:
                        first_prop = db_manager.staged_proposals[0] if db_manager.staged_proposals else {}
                        target = first_prop.get("target_name") or "the requested item"
                        agent_reply = f"I have staged a proposed memory update for '{target}' for your review in the Memory Dashboard."
                    elif monster_call and monster_call.get("result"):
                        agent_reply = str(monster_call["result"]).strip()
                    elif prep_call and prep_call.get("result"):
                        agent_reply = str(prep_call["result"]).strip()
                    elif cloud_call and cloud_call.get("result"):
                        agent_reply = str(cloud_call["result"]).strip()
                    elif directive_call and directive_call.get("result"):
                        agent_reply = str(directive_call["result"]).strip()
                    elif lore_search_call and lore_search_call.get("result"):
                        agent_reply = f"Here is the relevant campaign history retrieved from the archive:\n\n{str(lore_search_call['result']).strip()}"
                    else:
                        last_call = db_manager.invoked_tools[-1]
                        if last_call.get("result") and isinstance(last_call["result"], str) and len(last_call["result"].strip()) > 0:
                            agent_reply = str(last_call["result"]).strip()
                        else:
                            agent_reply = f"Processed request via tool `{last_call['name']}`."
                else:
                    if norm_agent_role in ["the_smith", "smith"]:
                        agent_reply = "I was unable to determine a conclusive rules adjudication or generate a stat block for this query. Please provide more details or verify the rulebook text."
                    elif norm_agent_role in ["the_artist", "artist"]:
                        agent_reply = "I was unable to draft visual options for this prompt. Please provide a more detailed visual description or creature subject."
                    elif norm_agent_role in ["loremaster", "gm_assistant"]:
                        agent_reply = "I was unable to find relevant lore or complete that narrative inquiry. Please provide more context or rephrase your request."
                    else:
                        agent_reply = "I processed your request, but could not produce a text response. Please try rephrasing your message."
            
            # Auto-save stat block if model outputted code block without tool call
            if "```" in agent_reply:
                code_blocks = re.findall(r'```(?:markdown|md|text|txt)?\s*\r?\n([\s\S]*?)\r?\n```', agent_reply, re.IGNORECASE)
                for block in code_blocks:
                    block_s = block.strip()
                    has_stat_marker = any(marker in block_s for marker in ["Armor Class", "Hit Points", "AC:", "HP:", "AC ", "HP ", "| STR |", "STR DEX CON", "**Speed**", "Speed:", "Challenge"])
                    if not has_stat_marker:
                        continue
                    from agents.gm_assistant import GMAssistantAgent
                    parsed_vtt = GMAssistantAgent.parse_vtt_markdown_to_dict(block_s)
                    extracted_name = (parsed_vtt.get("name") or "").strip().strip("#*")
                    if not extracted_name:
                        header_match = re.search(r'^(?:#+|\*\*)\s*([^\n\r*#(]+?)(?:\s*\(.*?\))?(?:\*\*|\s*\(.*?\))?\s*(?:\r?\n|$)', block_s, re.MULTILINE)
                        if header_match:
                            extracted_name = header_match.group(1).strip().strip("#*")
                    if not extracted_name:
                        continue
                    # Prevent template placeholders from being auto-saved as creatures
                    if (
                        extracted_name.startswith("[")
                        or extracted_name.endswith("]")
                        or extracted_name.lower() in ["monster name", "creature name", "name", "stat block template"]
                        or "placeholder" in extracted_name.lower()
                    ):
                        continue
                    entity = db.query(Entity).filter(Entity.campaign_id == campaign_id, Entity.name.ilike(f"%{extracted_name[:15]}%")).first()

                    cr_val = str(parsed_vtt.get("cr") or "")
                    if not cr_val:
                        cr_match = re.search(r'(?:Challenge|CR|\(CR)\s*(?:Rating|:)?\s*([0-9/]+)', block_s, re.IGNORECASE)
                        cr_val = cr_match.group(1) if cr_match else "1"

                    if not entity:
                        new_sb = {k: v for k, v in parsed_vtt.items() if v is not None}
                        new_sb["cr"] = cr_val or "1"
                        new_sb["vtt_markdown"] = block_s
                        new_sb["entity_type"] = "monster"
                        entity = Entity(
                            id=uuid.uuid4(),
                            campaign_id=campaign_id,
                            name=extracted_name,
                            status="Prepped",
                            stat_block=new_sb,
                            description=parsed_vtt.get("physical_description") or "",
                            hidden_secrets="Created via The Smith Chat"
                        )
                        db.add(entity)
                        print(f"Auto-created new monster entity in Prepped Workbench from chat reply for '{extracted_name}' (CR {new_sb['cr']})")
                    else:
                        sb = dict(entity.stat_block or {})
                        for k, v in parsed_vtt.items():
                            if v is not None and k != "name":
                                sb[k] = v
                        sb["vtt_markdown"] = block_s
                        if cr_val:
                            sb["cr"] = cr_val
                        if "entity_type" not in sb:
                            sb["entity_type"] = "monster"
                        entity.stat_block = sb
                        if parsed_vtt.get("physical_description"):
                            entity.description = parsed_vtt["physical_description"].strip()
                        elif "description" in payload.content.lower() or "description" in agent_reply.lower():
                            desc_match = re.search(r"(?:modified|updated)\s+(?:the\s+)?(?:[\w\s\'-]+?\s+)?description\s+to\s+([^\n.]+)", agent_reply, re.IGNORECASE)
                            if desc_match:
                                note = desc_match.group(1).strip()
                                if note and entity.description and note.lower() not in entity.description.lower():
                                    entity.description = f"{entity.description} (Note: {note}.)"
                        print(f"Auto-saved updated stat block from chat reply for '{entity.name}' (CR {cr_val or sb.get('cr', '1')})")

                    flag_modified(entity, "stat_block")
                    db.commit()
                    try:
                        from routes.campaigns import sync_campaign_to_disk
                        sync_campaign_to_disk(campaign_id, db)
                    except Exception as sync_err:
                        print(f"Disk sync error in auto-save stat block: {sync_err}")

            # Auto-stage/update memory proposal if Loremaster outputted markdown blurb for an entity/proposal
            if agent_name.lower().strip() in ["loremaster", "gm_assistant"]:
                if not db_manager.staged_proposals and ("```markdown" in agent_reply or "```" in agent_reply):
                    pending_props = db.query(PendingMemoryProposal).filter_by(
                        campaign_id=campaign_id,
                        status="pending"
                    ).all()
                    
                    code_blocks = re.findall(r'```(?:markdown)?[\r\n]+([\s\S]*?)[\r\n]+```', agent_reply)
                    for block in code_blocks:
                        b_text = block.strip()
                        if not b_text or "armor class" in b_text.lower():
                            continue
                        
                        # 1. Inspect user prompt priming context (e.g. Regarding Session Recap "Session 44...")
                        context_match = re.search(r'Regarding\s+([^"]+?)\s+"([^"]+)"', payload.content or "")
                        context_record_type = context_match.group(1).strip() if context_match else ""
                        context_subject = context_match.group(2).strip() if context_match else ""

                        # 2. Extract potential subject name and session number from code block
                        first_line = b_text.splitlines()[0].strip() if b_text.splitlines() else ""
                        session_header_match = re.search(r'^(?:#+\s*)?Session\s+(\d+)', first_line, re.IGNORECASE)
                        recap_kw_in_prompt = bool(re.search(r'\b(?:session\s+\d+|session\s+recap|recap)\b', payload.content or "", re.IGNORECASE))
                        recap_kw_in_reply = bool(re.search(r'\b(?:session recaps?|recap for session)\b', agent_reply, re.IGNORECASE))

                        is_recap = (
                            "session recap" in context_record_type.lower()
                            or bool(session_header_match)
                            or (recap_kw_in_prompt and recap_kw_in_reply)
                        )

                        target_section = None
                        target_name = None
                        target_id = None
                        action = "create"
                        summary = "Proposed via Loremaster Chat"

                        if is_recap:
                            target_section = "Session Recaps"
                            s_num = None
                            if session_header_match:
                                s_num = session_header_match.group(1)
                            elif context_subject:
                                num_match = re.search(r'\d+', context_subject)
                                if num_match:
                                    s_num = num_match.group()
                            if not s_num:
                                num_match = re.search(r'\b(?:session\s+)?(\d+)\b', payload.content or "", re.IGNORECASE)
                                if num_match:
                                    s_num = num_match.group(1)
                            
                            target_name = f"Session {s_num}" if s_num else (context_subject or "Session Recap")
                            existing_log = db.query(SessionLog).filter(
                                SessionLog.campaign_id == campaign_id,
                                SessionLog.session_number == str(s_num)
                            ).first() if s_num else None

                            if existing_log:
                                action = "update"
                                target_id = str(existing_log.id)
                                summary = f"Update narrative recap for Session {s_num}."
                            else:
                                action = "create"
                                summary = f"Create narrative recap for Session {s_num or 'new'}."
                        else:
                            name_match = re.match(r'^([A-Z][\w\s\'-]+?)(?::|\s+-|\n)', b_text)
                            extracted_subj = name_match.group(1).strip() if name_match else None
                            target_name = context_subject or extracted_subj
                            if not target_name:
                                continue

                            low_ctx = context_record_type.lower()
                            if "major" in low_ctx or "lore" in low_ctx or "document" in low_ctx:
                                target_section = "Major Campaign Information"
                            elif "location" in low_ctx or "story node" in low_ctx or "poi" in low_ctx:
                                target_section = "Campaign Locations"
                            elif "asset" in low_ctx or "loot" in low_ctx or "stash" in low_ctx:
                                target_section = "Party Assets"
                            elif "player" in low_ctx or "companion" in low_ctx:
                                target_section = "Player Characters & Companions"
                            elif "npc" in low_ctx or "monster" in low_ctx or "bestiary" in low_ctx:
                                target_section = "NPCs & Bestiary"
                            else:
                                m_info = db.query(MajorCampaignInfo).filter(
                                    MajorCampaignInfo.campaign_id == campaign_id,
                                    MajorCampaignInfo.title.ilike(f"%{target_name}%")
                                ).first()
                                if m_info:
                                    target_section = "Major Campaign Information"
                                    target_id = str(m_info.id)
                                    action = "update"
                                else:
                                    s_node = db.query(StoryNode).filter(
                                        StoryNode.campaign_id == campaign_id,
                                        StoryNode.name.ilike(f"%{target_name}%")
                                    ).first()
                                    if s_node:
                                        target_section = "Party Assets" if s_node.region == "Party Assets" else "Campaign Locations"
                                        target_id = str(s_node.id)
                                        action = "update"
                                    else:
                                        ent = db.query(Entity).filter(
                                            Entity.campaign_id == campaign_id,
                                            Entity.name.ilike(f"%{target_name}%")
                                        ).first()
                                        if ent:
                                            target_section = "NPCs & Bestiary"
                                            target_id = str(ent.id)
                                            action = "update"
                                        else:
                                            target_section = "NPCs & Bestiary"
                                            action = "create"
                            
                            summary = f"Update for {target_name}" if action == "update" else f"Proposed {target_section} entry for {target_name}"

                        # Check if a pending proposal for this target already exists
                        matched_prop = None
                        for p in pending_props:
                            if target_name and (p.target_name.lower() == target_name.lower() or p.target_name.lower().startswith(target_name.lower())):
                                matched_prop = p
                                break
                        
                        if matched_prop:
                            matched_prop.proposed_content = b_text
                            matched_prop.target_section = target_section
                            matched_prop.target_name = target_name
                            if target_id:
                                matched_prop.target_id = target_id
                            matched_prop.action = action
                            matched_prop.summary = "Revised with GM feedback"
                            db.commit()
                            db_manager.staged_proposals.append({
                                "id": str(matched_prop.id),
                                "target_section": matched_prop.target_section,
                                "target_name": matched_prop.target_name,
                                "action": matched_prop.action,
                                "proposed_content": b_text,
                                "summary": "Revised with GM feedback",
                                "status": "pending",
                                "is_revised": True
                            })
                            print(f"Auto-updated existing memory proposal for '{matched_prop.target_name}' from markdown block")
                            break
                        else:
                            new_prop = PendingMemoryProposal(
                                id=uuid.uuid4(),
                                campaign_id=campaign_id,
                                target_section=target_section,
                                target_id=target_id,
                                target_name=target_name,
                                action=action,
                                proposed_content=b_text,
                                summary=summary,
                                status="pending"
                            )
                            db.add(new_prop)
                            db.commit()
                            db_manager.staged_proposals.append({
                                "id": str(new_prop.id),
                                "target_section": new_prop.target_section,
                                "target_name": new_prop.target_name,
                                "action": new_prop.action,
                                "proposed_content": b_text,
                                "summary": new_prop.summary,
                                "status": "pending"
                            })
                            print(f"Auto-created new memory proposal for '{target_name}' in '{target_section}' from markdown block")
                            break
        except Exception as e:
            import traceback
            traceback.print_exc()
            api_error = str(e)
            print(f"Gemini Chatbot API failed: {e}. Falling back to offline heuristics.")
            
            # Check if it is a quota/rate limit error
            is_quota = any(k in str(e).lower() for k in ["429", "quota", "limit", "exhausted", "resource_exhausted"])
            if is_quota:
                agent_reply = (
                    "⚠️ **Gemini API Rate Limit / Quota Exceeded**\n\n"
                    "Google's Gemini API Free Tier enforces dynamic **per-minute and daily** request/token limits (check your live quotas in the "
                    "[Google AI Studio Rate Limit Dashboard](https://aistudio.google.com/rate-limit)). "
                    "If you hit a per-minute burst limit, it resets automatically in 30–60 seconds; if a daily cap was reached, it resets the next day.\n\n"
                    "**How to resolve this:**\n"
                    "- **Wait 30–60 seconds (per-minute spike)**: Pause briefly before sending the next message, or retry later if a daily limit was hit.\n"
                    "- **Enable Billing (Pay-As-You-Go)**: Upgrading your API key in Google AI Studio unlocks dramatically higher rate limits, Art Studio image generation, and strict data privacy — you can set a **$2–$5 monthly budget alert** in Google Cloud Console.\n"
                    "- **Prune Chat History**: If the current chat session has become very long, you can use the hover close buttons (`×`) to delete any unnecessary or duplicate messages, which will shrink the prompt size."
                )
            else:
                # Run offline manual command actions first
                action_reply = run_offline_actions(campaign_id, agent_name, payload.content, db, db_manager=db_manager)
                if action_reply:
                    if isinstance(action_reply, tuple):
                        agent_reply, reply_opts = action_reply
                        if reply_opts and not db_manager.generated_options:
                            db_manager.generated_options = reply_opts
                    else:
                        agent_reply = action_reply
                else:
                    agent_reply = get_fallback_response(
                        agent_name,
                        payload.content,
                        campaign.name,
                        db,
                        campaign_id,
                        offline_reason="api_error",
                        db_manager=db_manager,
                        error_details=api_error,
                    )
    else:
        # Run offline manual command actions first
        action_reply = run_offline_actions(campaign_id, agent_name, payload.content, db, db_manager=db_manager)
        if action_reply:
            if isinstance(action_reply, tuple):
                agent_reply, reply_opts = action_reply
                if reply_opts and not db_manager.generated_options:
                    db_manager.generated_options = reply_opts
            else:
                agent_reply = action_reply
        else:
            agent_reply = get_fallback_response(
                agent_name,
                payload.content,
                campaign.name,
                db,
                campaign_id,
                offline_reason="no_key",
                db_manager=db_manager,
            )

    # 5. Save Agent Response
    agent_msg = ChatMessage(
        campaign_id=campaign_id,
        agent_name=agent_name,
        sender="agent",
        content=agent_reply or f"Greetings GM. I am {agent_name}. How can I assist you with your campaign today?",
        error_details=api_error
    )
    db.add(agent_msg)
    db.commit()

    # Link any staged proposals to this agent_msg
    if db_manager.staged_proposals:
        prop_ids = [p["id"] for p in db_manager.staged_proposals]
        db.query(PendingMemoryProposal).filter(
            PendingMemoryProposal.id.in_(prop_ids)
        ).update({"chat_message_id": agent_msg.id}, synchronize_session=False)
        db.commit()

    # Sync to disk
    try:
        from routes.campaigns import sync_campaign_to_disk
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk in chat route: {e}")

    return {
        "id": str(agent_msg.id),
        "sender": agent_msg.sender,
        "content": agent_msg.content,
        "created_at": agent_msg.created_at.isoformat(),
        "error_details": agent_msg.error_details,
        "options": (
            db_manager.generated_options
            if db_manager.generated_options
            else (
                ["Approve Directive", "Cancel Directive"]
                if ("approve directive" in (agent_msg.content or "").lower() or "approve this directive" in (agent_msg.content or "").lower())
                else None
            )
        ),
        "proposals": db_manager.staged_proposals if db_manager.staged_proposals else None
    }

@router.delete("/message/{message_id}")
def delete_chat_message(message_id: str, db: Session = Depends(get_db)):
    """Deletes a specific chat message from the campaign database and syncs to disk."""
    msg = db.query(ChatMessage).filter_by(id=message_id).first()
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found.")
    
    campaign_id = msg.campaign_id
    db.delete(msg)
    db.commit()
    
    # Sync to disk
    try:
        from routes.campaigns import sync_campaign_to_disk
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk after message deletion: {e}")
        
    return {"success": True}


