import re
import uuid
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from db.models import Campaign, Entity, StoryNode, SessionLog, Companion
from services.llm_service import LLMService
from services.keychain import resolve_campaign_api_key

class StatusUpdateProposal(BaseModel):
    target_name: str
    target_type: str # "NPC" or "Location" or "Threat"
    current_status: str
    proposed_status: str # e.g. "Active", "Dead", "Resolved", "Freed", "Party Owned"
    evidence_quote: str
    chronological_note: str # e.g. "Freed after the siege; restored to Mayor duties."
    loop_closed: bool
    matched_id: Optional[str]

class NewDiscoveryProposal(BaseModel):
    name: str
    category: str # "NPC", "Location", "Party Asset", "Significant Relic"
    proposed_status: str
    description: str
    evidence_quote: str

class LoreReconciliationResult(BaseModel):
    status_updates: List[StatusUpdateProposal]
    new_discoveries: List[NewDiscoveryProposal]

def resolve_entity_fuzzy(name: str, campaign_id: str, db: Session) -> Optional[Entity]:
    """Matches an entity by exact name, case-insensitive match, token overlap, or substring to prevent duplicate records."""
    if not name or not name.strip():
        return None
    clean = name.strip()
    clean_lower = clean.lower()

    # 1. Exact match
    entity = db.query(Entity).filter_by(campaign_id=campaign_id, name=clean).first()
    if entity:
        return entity

    # 2. Case-insensitive exact match
    entity = db.query(Entity).filter(Entity.campaign_id == campaign_id, Entity.name.ilike(clean)).first()
    if entity:
        return entity

    all_entities = db.query(Entity).filter_by(campaign_id=campaign_id).all()

    # 3. Substring matching
    for e in all_entities:
        e_lower = e.name.lower()
        if clean_lower in e_lower or e_lower in clean_lower:
            return e

    # 4. Token overlap matching (e.g. 'Brenna Cole' matches 'Brenna Cole, Harbor Master')
    stop_words = {"the", "a", "an", "and", "of", "in", "to", "at", "for", "with", "on", "mayor", "dockmaster", "mr", "mrs", "dr"}
    clean_tokens = set(re.findall(r'\b\w+\b', clean_lower)) - stop_words
    if clean_tokens:
        best_match = None
        best_score = 0
        for e in all_entities:
            e_tokens = set(re.findall(r'\b\w+\b', e.name.lower())) - stop_words
            overlap = len(clean_tokens.intersection(e_tokens))
            if overlap > best_score and overlap >= 2:
                best_score = overlap
                best_match = e
        if best_match:
            return best_match

    return None

def resolve_story_node_fuzzy(name: str, campaign_id: str, db: Session) -> Optional[StoryNode]:
    """Matches a story node / location / asset by exact, case-insensitive, or substring match."""
    if not name or not name.strip():
        return None
    clean = name.strip()
    clean_lower = clean.lower()

    node = db.query(StoryNode).filter_by(campaign_id=campaign_id, name=clean).first()
    if node:
        return node

    node = db.query(StoryNode).filter(StoryNode.campaign_id == campaign_id, StoryNode.name.ilike(clean)).first()
    if node:
        return node

    all_nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).all()
    for n in all_nodes:
        n_lower = n.name.lower()
        if clean_lower in n_lower or n_lower in clean_lower:
            return n

    return None

def analyze_recap_for_lore_updates(
    campaign_id: str,
    session_number: str,
    recap_text: str,
    db: Session,
    api_key: Optional[str] = None,
    raw_transcript: Optional[str] = None
) -> Dict[str, Any]:
    """Scans a newly saved session recap and its underlying session transcript against existing campaign memory, producing staged proposals with loop-closing intelligence."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign or not (recap_text or "").strip():
        return {"status_updates": [], "new_discoveries": []}

    if not raw_transcript:
        log_row = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=str(session_number)).first()
        if log_row and isinstance(log_row.detected_intent, dict):
            raw_transcript = (log_row.detected_intent.get("raw_transcript") or "").strip()

    lore_directives_block = ""
    compiled_lore_prompt = ""
    try:
        from services.prompt_compiler import compile_agent_system_prompt
        lore_info = compile_agent_system_prompt(str(campaign_id), "loremaster", db)
        compiled_lore_prompt = (lore_info.get("compiled_prompt") or "").strip()
        if compiled_lore_prompt:
            lore_directives_block = (
                f"\n=== ACTIVE LOREMASTER DIRECTIVES (STRICTLY ENFORCED) ===\n"
                f"{compiled_lore_prompt}\n"
            )
    except Exception as ex:
        print(f"[Lore Reconciler] Could not compile loremaster directives: {ex}")

    entities = db.query(Entity).filter_by(campaign_id=campaign_id).all()
    nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).all()

    closed_tokens = {
        "dead", "slain", "killed", "defeated", "destroyed", "resolved", "completed",
        "archived", "inactive", "retired", "departed", "banished", "consumed", "sold", "lost"
    }
    def _is_active_status(st: Optional[str]) -> bool:
        if not st:
            return True
        toks = set(re.findall(r'\b\w+\b', st.lower()))
        return not bool(toks & closed_tokens)

    def _ts(obj: Any) -> float:
        dt = getattr(obj, 'created_at', None)
        try:
            return float(dt.timestamp()) if dt else 0.0
        except Exception:
            return 0.0

    entities.sort(
        key=lambda x: (
            bool(getattr(x, 'is_major', False)),
            _is_active_status(getattr(x, 'status', None)),
            _ts(x)
        ),
        reverse=True
    )
    nodes.sort(
        key=lambda x: (
            bool(getattr(x, 'is_major', False)),
            _is_active_status(getattr(x, 'status', None)),
            _ts(x)
        ),
        reverse=True
    )

    entities_context = "\n".join([f"- NPC/Monster: {e.name} | Status: {e.status} | Notes: {e.hidden_secrets or 'None'}" for e in entities[:150]])
    nodes_context = "\n".join([f"- Location/Node: {n.name} ({n.region}) | Status: {n.status} | Details: {n.description or 'None'}" for n in nodes[:150]])

    transcript_block = ""
    if raw_transcript:
        transcript_block = (
            f"\n=== FULL SESSION {session_number} TRANSCRIPT (FOR COMPLETE LORE EXTRACTION) ===\n"
            f"{raw_transcript}\n"
        )

    prompt = f"""Review the following Session {session_number} Recap (and full session transcript, if provided) and compare against current active campaign memory below.
Even if the Session Recap is a concise 2-3 paragraph summary, evaluate the FULL SESSION TRANSCRIPT so no important lore discoveries, acquired relics/items, locations, or NPC status changes from the session are missed.
{lore_directives_block}
=== CURRENT ACTIVE & PREPPED NPCs & MONSTERS ===
{entities_context or 'None registered.'}

=== CURRENT ACTIVE LOCATIONS & NODES ===
{nodes_context or 'None registered.'}

=== SESSION {session_number} RECAP ===
{recap_text}
{transcript_block}
=== INSTRUCTIONS ===
1. STRICT DIRECTIVE COMPLIANCE:
   - Honor all rules in ACTIVE LOREMASTER DIRECTIVES above (including loot/relic tracking policies, NPC/Location staging boundaries, and narrative continuity rules). Note: Recap paragraph-length directives apply only to the recap prose itself, NOT to how many lore items you extract here.
2. LOOK TO CLOSE OPEN LOOPS & UPDATE EXISTING RECORDS:
   - If an existing entity or node in CURRENT ACTIVE & PREPPED NPCs & MONSTERS or CURRENT ACTIVE LOCATIONS & NODES had a significant change (e.g. a villain was defeated/slain, a captive was freed, a ship was damaged/stranded, a quest was resolved, or a 'Prepped' creature was encountered in play), propose it under `status_updates` rather than duplicating it in `new_discoveries`.
3. IMMUTABLE PLAYER CHARACTER & COMPANION BOUNDARY:
   - DO NOT propose any updates to Player Characters or Companion/Sidekick sheets.
4. PARTY LOOT & SIGNIFICANT ASSETS:
   - Significant, unique, magical, quest-critical, or narrative-defining items, vessels, vehicles, bases, or relics discovered in the session or transcript should be proposed under `new_discoveries` with category 'Party Asset' or 'Significant Relic' (saved with region 'Party Assets').
   - For mundane consumables, ammunition (arrows, bolts), torches, rations, and pooled coinage/money: DO NOT create individual separate item nodes! Consolidate shared consumables and currency into 'Party Stash & Munitions' under category 'Party Asset', or omit if mundane loot is ignored by directive.
5. CHRONOLOGICAL HISTORY NOTES:
   - For every status update, provide a concise 1-sentence chronological note detailing what occurred in this session to cause the change.
6. PREPPED CREATURES & ONE-OFF COMBAT MOBS (ANTI-BLOAT):
   - DO NOT propose `new_discoveries` for unnamed, generic, one-off combat mobs that were encountered and immediately slain/dispatched in the same session with no lasting plot relevance, UNLESS that creature already exists in CURRENT ACTIVE & PREPPED NPCs & MONSTERS above (in which case propose a `status_update` to transition it from 'Prepped' or 'Active' to 'Dead' / 'Defeated' or 'Active').
   - Only propose `new_discoveries` for creatures/NPCs if they are named characters, recurring threats, boss/mini-boss adversaries, or surviving entities with ongoing story significance.
"""

    base_sys_instruction = (
        "You are the precise Lore Reconciler for a Tabletop RPG Campaign. "
        "Analyze both the session recap and the full session transcript to detect state changes, resolve open narrative loops, and stage clean updates for GM review. "
        "Never invent events not substantiated by the recap or transcript."
    )
    system_instruction = f"{base_sys_instruction}\n\n{compiled_lore_prompt}" if compiled_lore_prompt else base_sys_instruction

    try:
        effective_api_key = api_key if api_key is not None else resolve_campaign_api_key(campaign)
        raw_res = LLMService.generate_structured(
            prompt=prompt,
            system_instruction=system_instruction,
            response_schema=LoreReconciliationResult,
            api_key=effective_api_key
        )
    except Exception as e:
        print(f"Lore reconciliation LLM call failed: {e}")
        return {"status_updates": [], "new_discoveries": []}

    status_updates = raw_res.get("status_updates", [])
    new_discoveries = raw_res.get("new_discoveries", [])

    # Resolve matched database IDs
    enriched_updates = []
    for su in status_updates:
        t_name = su.get("target_name", "")
        t_type = su.get("target_type", "NPC")
        matched_id = None
        current_db_status = su.get("current_status", "Active")

        if any(kw in t_type.lower() for kw in ["npc", "monster", "creature"]):
            matched_ent = resolve_entity_fuzzy(t_name, campaign_id, db)
            if matched_ent:
                matched_id = str(matched_ent.id)
                t_name = matched_ent.name
                current_db_status = matched_ent.status
            else:
                matched_node = resolve_story_node_fuzzy(t_name, campaign_id, db)
                if matched_node:
                    matched_id = str(matched_node.id)
                    t_name = matched_node.name
                    current_db_status = matched_node.status
        else:
            matched_node = resolve_story_node_fuzzy(t_name, campaign_id, db)
            if matched_node:
                matched_id = str(matched_node.id)
                t_name = matched_node.name
                current_db_status = matched_node.status
            else:
                matched_ent = resolve_entity_fuzzy(t_name, campaign_id, db)
                if matched_ent:
                    matched_id = str(matched_ent.id)
                    t_name = matched_ent.name
                    current_db_status = matched_ent.status

        # Only propose update if the status actually changes
        if matched_id and current_db_status.lower().strip() == su.get("proposed_status", "").lower().strip():
            continue

        su["matched_id"] = matched_id
        su["target_name"] = t_name
        su["current_status"] = current_db_status
        enriched_updates.append(su)

    result = {
        "status_updates": enriched_updates,
        "new_discoveries": new_discoveries,
        "session_number": str(session_number)
    }

    stage_lore_proposals(campaign_id, session_number, result, db)
    return result

def stage_lore_proposals(campaign_id: str, session_number: str, proposals: Dict[str, Any], db: Session) -> None:
    """Attaches pending lore update proposals to the session log."""
    log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=str(session_number)).first()
    if log:
        detected = dict(log.detected_intent or {})
        detected["pending_lore_updates"] = proposals
        log.detected_intent = detected
        flag_modified(log, "detected_intent")
        db.commit()

def apply_lore_proposals(campaign_id: str, session_number: str, approved_updates: List[Dict[str, Any]], approved_discoveries: List[Dict[str, Any]], db: Session, dismiss_all: bool = False) -> Dict[str, Any]:
    """Applies GM-approved lore proposals to database records with append-only chronological history."""
    if dismiss_all:
        log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=str(session_number)).first()
        if log and log.detected_intent:
            detected = dict(log.detected_intent)
            detected.pop("pending_lore_updates", None)
            log.detected_intent = detected
            flag_modified(log, "detected_intent")
            db.commit()
            try:
                from routes.campaigns import sync_campaign_to_disk
                sync_campaign_to_disk(campaign_id, db)
            except Exception as e:
                print(f"Disk sync error in apply_lore_proposals: {e}")
        return {"status": "success", "applied_count": 0, "dismissed": True}

    applied_count = 0

    for upd in approved_updates:
        matched_id = upd.get("matched_id")
        target_name = upd.get("target_name", "").strip()
        target_type = (upd.get("target_type") or "").strip().lower()
        proposed_status = upd.get("proposed_status", "").strip()
        note = upd.get("chronological_note", "").strip()
        s_num = upd.get("session_number", session_number)

        if not proposed_status:
            continue

        target_entity = None
        target_node = None

        # 1. Match by matched_id if available
        if matched_id:
            target_entity = db.query(Entity).filter_by(id=matched_id).first()
            if not target_entity:
                target_node = db.query(StoryNode).filter_by(id=matched_id).first()

        # 2. If not found by matched_id, match by target_name
        if not target_entity and not target_node and target_name:
            if any(kw in target_type for kw in ["npc", "monster", "creature"]):
                target_entity = resolve_entity_fuzzy(target_name, campaign_id, db)
            elif any(kw in target_type for kw in ["location", "node", "asset", "poi"]):
                target_node = resolve_story_node_fuzzy(target_name, campaign_id, db)
            else:
                target_entity = resolve_entity_fuzzy(target_name, campaign_id, db)
                if not target_entity:
                    target_node = resolve_story_node_fuzzy(target_name, campaign_id, db)

        if target_entity:
            target_entity.status = proposed_status
            if note:
                existing_sec = target_entity.hidden_secrets or ""
                target_entity.hidden_secrets = f"{existing_sec}\n- [Session {s_num}]: {note}".strip()
            applied_count += 1
        elif target_node:
            target_node.status = proposed_status
            if note:
                existing_desc = target_node.description or ""
                target_node.description = f"{existing_desc}\n- [Session {s_num}]: {note}".strip()
            applied_count += 1

    for disc in approved_discoveries:
        name = disc.get("name", "").strip()
        cat = (disc.get("category") or "Party Asset").strip()
        cat_lower = cat.lower()
        status_val = disc.get("proposed_status", "Active").strip()
        desc = disc.get("description", "").strip()

        if not name:
            continue

        if any(kw in cat_lower for kw in ["npc", "monster", "creature", "enemy", "boss", "person"]):
            inferred_type = "monster" if any(k in cat_lower for k in ["monster", "creature", "enemy", "boss"]) else "npc"
            existing_ent = resolve_entity_fuzzy(name, campaign_id, db)
            if not existing_ent:
                new_ent = Entity(
                    id=uuid.uuid4(),
                    campaign_id=campaign_id,
                    name=name,
                    status=status_val or "Active",
                    stat_block={"entity_type": inferred_type},
                    description=desc,
                    hidden_secrets=f"- [Session {session_number}]: {desc}" if desc else ""
                )
                db.add(new_ent)
                applied_count += 1
            else:
                if desc and desc.strip():
                    existing_ent.description = desc
                    existing_sec = existing_ent.hidden_secrets or ""
                    if f"[Session {session_number}]" not in existing_sec:
                        existing_ent.hidden_secrets = f"{existing_sec}\n- [Session {session_number}]: {desc}".strip()
                if status_val:
                    existing_ent.status = status_val
                sb = dict(existing_ent.stat_block or {})
                if "entity_type" not in sb:
                    sb["entity_type"] = inferred_type
                    existing_ent.stat_block = sb
                    flag_modified(existing_ent, "stat_block")
                applied_count += 1
        elif any(kw in cat_lower for kw in ["asset", "relic", "item", "loot", "equipment", "stash"]):
            existing_node = resolve_story_node_fuzzy(name, campaign_id, db)
            if not existing_node:
                new_node = StoryNode(
                    id=uuid.uuid4(),
                    campaign_id=campaign_id,
                    name=name,
                    region="Party Assets",
                    status=status_val or "In Possession",
                    description=desc
                )
                db.add(new_node)
                applied_count += 1
            else:
                if desc and desc.strip():
                    existing_node.description = desc
                if status_val:
                    existing_node.status = status_val
                applied_count += 1
        elif any(kw in cat_lower for kw in ["location", "node", "poi", "place", "region", "island"]):
            existing_node = resolve_story_node_fuzzy(name, campaign_id, db)
            if not existing_node:
                new_node = StoryNode(
                    id=uuid.uuid4(),
                    campaign_id=campaign_id,
                    name=name,
                    region="Discovered POI",
                    status=status_val or "Active",
                    description=desc
                )
                db.add(new_node)
                applied_count += 1
            else:
                if desc and desc.strip():
                    existing_node.description = desc
                if status_val:
                    existing_node.status = status_val
                applied_count += 1
        else:
            # Fallback: check existing by name in Entity then StoryNode
            existing_ent = resolve_entity_fuzzy(name, campaign_id, db)
            if existing_ent:
                if desc: existing_ent.description = desc
                if status_val: existing_ent.status = status_val
                applied_count += 1
            else:
                existing_node = resolve_story_node_fuzzy(name, campaign_id, db)
                if existing_node:
                    if desc: existing_node.description = desc
                    if status_val: existing_node.status = status_val
                    applied_count += 1
                else:
                    new_node = StoryNode(
                        id=uuid.uuid4(),
                        campaign_id=campaign_id,
                        name=name,
                        region="Party Assets",
                        status=status_val or "Active",
                        description=desc
                    )
                    db.add(new_node)
                    applied_count += 1

    # Update pending and applied proposals in session log
    log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=str(session_number)).first()
    if log and log.detected_intent:
        detected = dict(log.detected_intent)
        curr_pending = dict(detected.get("pending_lore_updates") or {})
        curr_status = list(curr_pending.get("status_updates") or [])
        curr_disc = list(curr_pending.get("new_discoveries") or [])
        
        # Track applied history
        applied_hist = list(detected.get("applied_lore_updates") or [])
        for u in approved_updates:
            applied_hist.append({"type": "status_update", **u})
        for d in approved_discoveries:
            applied_hist.append({"type": "new_discovery", **d})
        detected["applied_lore_updates"] = applied_hist
        
        # Remove applied items from pending_lore_updates by identity
        approved_target_names = {u.get("target_name", "").strip().lower() for u in approved_updates if u.get("target_name")}
        approved_matched_ids = {str(u.get("matched_id")).strip() for u in approved_updates if u.get("matched_id")}
        approved_disc_names = {d.get("name", "").strip().lower() for d in approved_discoveries if d.get("name")}

        def is_status_retained(u):
            t_name = u.get("target_name", "").strip().lower()
            m_id = str(u.get("matched_id", "")).strip() if u.get("matched_id") else ""
            if t_name and t_name in approved_target_names:
                return False
            if m_id and m_id in approved_matched_ids:
                return False
            return True

        remaining_status = [u for u in curr_status if is_status_retained(u)]
        remaining_disc = [d for d in curr_disc if d.get("name", "").strip().lower() not in approved_disc_names]
        
        if remaining_status or remaining_disc:
            detected["pending_lore_updates"] = {
                "status_updates": remaining_status,
                "new_discoveries": remaining_disc
            }
        else:
            detected.pop("pending_lore_updates", None)
            
        log.detected_intent = detected
        flag_modified(log, "detected_intent")

    db.commit()

    try:
        from routes.campaigns import sync_campaign_to_disk
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Disk sync error in apply_lore_proposals: {e}")

    return {"success": True, "applied_count": applied_count}


class BatchExtractedEntity(BaseModel):
    name: str
    aliases: List[str] = []
    category: str # "NPC", "Monster / Creature", "Location", "Faction", "Party Asset", "Relic / Item", "Quest / Adventure", "Major Campaign Info"
    sub_category: Optional[str] = None # e.g. "Setting", "Global Arc", "Culture / People", "Timeline", "Key Lore", "Rumor"
    region: Optional[str] = None # Parent region for Locations / Quests (e.g. "The Crownlands", "Cinderstep Mountains")
    status: str # "Active", "Dead", "Hostile", "Ally", "Resolved", "In Possession", "Missing", "Historical", etc.
    details: str # Public/observable facts, geography/travel estimates, rarity/level labels, A.C. dates, [Rumor] tags
    gm_secrets: Optional[str] = "" # Strictly GM-only truths, hidden motives, secret identities, unrevealed twists
    certainty: Optional[str] = "Canon" # "Canon", "Rumor", "GM Truth", "Mixed"
    is_major: bool = False # starred / major campaign significance


class BatchLoreExtractionResult(BaseModel):
    entities: List[BatchExtractedEntity]


_CANONICAL_CATEGORIES = {
    "npc": "NPC",
    "monster": "Monster / Creature",
    "monster / creature": "Monster / Creature",
    "creature": "Monster / Creature",
    "location": "Location",
    "faction": "Faction",
    "party asset": "Party Asset",
    "significant relic": "Relic / Item",
    "relic / item": "Relic / Item",
    "relic": "Relic / Item",
    "magic item": "Relic / Item",
    "quest / adventure": "Quest / Adventure",
    "quest": "Quest / Adventure",
    "adventure": "Quest / Adventure",
    "major campaign info": "Major Campaign Info",
    "major lore": "Major Campaign Info",
}

_CATEGORY_PRIORITY = {
    "NPC": 7,
    "Monster / Creature": 6,
    "Faction": 6,
    "Location": 5,
    "Quest / Adventure": 5,
    "Relic / Item": 4,
    "Party Asset": 4,
    "Major Campaign Info": 2,
}


def _normalize_entity_category(raw_cat: Optional[str]) -> str:
    clean = (raw_cat or "NPC").strip().lower()
    if clean in _CANONICAL_CATEGORIES:
        return _CANONICAL_CATEGORIES[clean]
    if "monster" in clean or "creature" in clean:
        return "Monster / Creature"
    if "faction" in clean or "guild" in clean or "order" in clean:
        return "Faction"
    if "quest" in clean or "adventure" in clean:
        return "Quest / Adventure"
    if "relic" in clean or "item" in clean or "treasure" in clean:
        return "Relic / Item"
    if "asset" in clean or "stash" in clean:
        return "Party Asset"
    if "location" in clean or "region" in clean or "settlement" in clean:
        return "Location"
    if "major" in clean or "lore" in clean or "timeline" in clean or "culture" in clean:
        return "Major Campaign Info"
    return "NPC"


def _canonical_alias_keys(name: str) -> List[str]:
    """Produces normalized lookup keys for deduplicating names, leading articles, and parenthetical/dash aliases."""
    raw = (name or "").strip()
    if not raw:
        return []
    candidates = [raw]
    # Split "Name (Alias)" or "Name, the Alias" or "Name — Role"
    paren = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", raw)
    if paren:
        candidates.extend([paren.group(1).strip(), paren.group(2).strip()])
    for sep in (" — ", " – ", " - "):
        if sep in raw:
            left, right = raw.split(sep, 1)
            if len(left.strip()) >= 3:
                candidates.append(left.strip())
            if len(right.strip()) >= 3:
                candidates.append(right.strip())
    if ", " in raw:
        left, right = raw.split(", ", 1)
        if len(left.strip()) >= 3:
            candidates.append(left.strip())
        if right.strip().lower().startswith("the "):
            candidates.append(right.strip())

    title_prefix_re = re.compile(
        r"^(?:keeper|captain|reeve|sister|brother|professor|archivist|elder|ranger|cantor|"
        r"lord-confessor|magistrate|queen|king|prince|princess|chancellor|general|lord|lady|sir)\s+",
        re.IGNORECASE,
    )

    keys: List[str] = []
    seen = set()
    for c in candidates:
        norm = re.sub(r"\s+", " ", re.sub(r"^(?:the|a|an)\s+", "", c.strip(), flags=re.IGNORECASE)).lower()
        norm = re.sub(r"^(?:aka|also\s+known\s+as|also\s+called)\s+", "", norm).strip(" .,:;\"'")
        if norm and norm not in seen:
            seen.add(norm)
            keys.append(norm)
        stripped = title_prefix_re.sub("", norm).strip()
        if stripped and stripped != norm and len(stripped.split()) >= 2 and stripped not in seen:
            seen.add(stripped)
            keys.append(stripped)
    return keys


def _merge_text_blocks(existing: Optional[str], incoming: Optional[str]) -> str:
    """Combines non-empty text blocks while avoiding duplicate sentences or repeated paragraphs."""
    a = (existing or "").strip()
    b = (incoming or "").strip()
    if not a:
        return b
    if not b:
        return a
    if b.lower() in a.lower():
        return a
    if a.lower() in b.lower():
        return b

    existing_parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", a) if p.strip()]
    existing_norm = {p.lower() for p in existing_parts}
    new_parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", b) if p.strip()]
    to_append = [p for p in new_parts if p.lower() not in existing_norm and p.lower() not in a.lower()]
    if not to_append:
        return a
    return f"{a}\n{' '.join(to_append)}".strip()


def _is_meta_noise_name(name: str, exclude_titles: Optional[List[str]] = None) -> bool:
    norm = re.sub(r"\s+", " ", re.sub(r"^(?:the|a|an)\s+", "", (name or "").strip(), flags=re.IGNORECASE)).lower()
    if not norm:
        return True
    noise_exact = {
        "original campaign sample",
        "import test data",
        "import test notes",
        "campaign at a glance",
        "suggested import tests",
        "campaign guide",
        "player character dossiers",
        "party overview",
    }
    if norm in noise_exact:
        return True
    for t in (exclude_titles or []):
        t_norm = re.sub(r"\s+", " ", re.sub(r"^(?:the|a|an)\s+", "", (t or "").strip(), flags=re.IGNORECASE)).lower()
        if t_norm and norm == t_norm:
            return True
    return False


def merge_extracted_entities(
    raw_entities: List[Dict[str, Any]],
    exclude_player_names: Optional[List[str]] = None,
    exclude_titles: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Deduplicates and merges extracted entities across chunks, multiple documents,
    and session notes using canonical names and declared aliases.
    Enforces Party Asset ownership guardrails and filters PC/meta-header noise.
    """
    player_keys = set()
    for p_name in (exclude_player_names or []):
        player_keys.update(_canonical_alias_keys(p_name))

    merged: List[Dict[str, Any]] = []
    key_to_idx: Dict[str, int] = {}

    for raw in (raw_entities or []):
        name = (raw.get("name") or "").strip()
        if not name or _is_meta_noise_name(name, exclude_titles=exclude_titles):
            continue

        raw_aliases = [str(a).strip() for a in (raw.get("aliases") or []) if str(a).strip()]
        all_names = [name] + raw_aliases
        lookup_keys: List[str] = []
        for nm in all_names:
            for k in _canonical_alias_keys(nm):
                if k not in lookup_keys:
                    lookup_keys.append(k)

        # Skip Player Characters so they don't duplicate into NPCs
        if any(k in player_keys for k in lookup_keys):
            continue

        cat = _normalize_entity_category(raw.get("category"))
        status_val = (raw.get("status") or "Active").strip()
        details_val = (raw.get("details") or "").strip()
        secrets_val = (raw.get("gm_secrets") or "").strip()
        sub_cat = (raw.get("sub_category") or "").strip() or None
        region_val = (raw.get("region") or "").strip() or None
        certainty_val = (raw.get("certainty") or "Canon").strip()
        is_major_val = bool(raw.get("is_major", False))
        source_doc = (raw.get("source_doc") or "").strip()

        # Guardrail: Party Asset must actually be owned/carried by the party
        if cat == "Party Asset":
            combined_txt = f"{status_val} {details_val}".lower()
            owned_signals = ("in possession", "party owns", "party carries", "party's ", "carried by", "party stash", "party ship", "party base", "owned by the party")
            unowned_signals = ("missing", "fractured", "lost", "vanished", "unclaimed", "rumored", "sought by", "stolen", "reward", "uncommon", "rare", "very rare", "legendary")
            if any(u in combined_txt for u in unowned_signals) and not any(o in combined_txt for o in owned_signals):
                cat = "Relic / Item"

        # If Culture / People was misclassified as Faction or Location without a clear sub_category, check details
        if sub_cat and "culture" in sub_cat.lower() or "people" in (sub_cat or "").lower():
            cat = "Major Campaign Info"

        matched_idx: Optional[int] = None
        for k in lookup_keys:
            if k in key_to_idx:
                matched_idx = key_to_idx[k]
                break

        if matched_idx is None:
            dedup_aliases = []
            name_norm = set(_canonical_alias_keys(name))
            for al in raw_aliases:
                al_keys = set(_canonical_alias_keys(al))
                if not (al_keys & name_norm) and al not in dedup_aliases:
                    dedup_aliases.append(al)

            entry = {
                "name": name,
                "aliases": dedup_aliases,
                "category": cat,
                "sub_category": sub_cat,
                "region": region_val,
                "status": status_val,
                "details": details_val,
                "gm_secrets": secrets_val,
                "certainty": certainty_val,
                "is_major": is_major_val,
            }
            if source_doc:
                entry["source_doc"] = source_doc
            idx = len(merged)
            merged.append(entry)
            for k in lookup_keys:
                key_to_idx[k] = idx
        else:
            existing = merged[matched_idx]
            # Merge aliases (including incoming primary name if different from existing primary name)
            existing_name_keys = set(_canonical_alias_keys(existing["name"]))
            existing_alias_keys = set()
            for a in existing["aliases"]:
                existing_alias_keys.update(_canonical_alias_keys(a))

            existing_alias_lowers = {a.strip().lower() for a in existing["aliases"]}
            existing_name_lower = existing["name"].strip().lower()

            for candidate_alias in [name] + raw_aliases:
                cand_clean = candidate_alias.strip()
                cand_lower = cand_clean.lower()
                if cand_clean and cand_lower != existing_name_lower and cand_lower not in existing_alias_lowers:
                    existing["aliases"].append(cand_clean)
                    existing_alias_lowers.add(cand_lower)

            # Prefer higher-specificity category unless existing is Major Campaign Info (Culture/People)
            if _CATEGORY_PRIORITY.get(cat, 0) > _CATEGORY_PRIORITY.get(existing["category"], 0):
                if not (existing.get("sub_category") and "culture" in existing["sub_category"].lower()):
                    existing["category"] = cat

            if not existing.get("sub_category") and sub_cat:
                existing["sub_category"] = sub_cat
            if not existing.get("region") and region_val:
                existing["region"] = region_val
            if status_val and status_val.lower() not in ("active", "unknown"):
                existing["status"] = status_val
            existing["details"] = _merge_text_blocks(existing.get("details"), details_val)
            existing["gm_secrets"] = _merge_text_blocks(existing.get("gm_secrets"), secrets_val)
            if existing.get("certainty") != certainty_val and existing.get("gm_secrets"):
                existing["certainty"] = "Mixed"
            existing["is_major"] = bool(existing.get("is_major") or is_major_val)
            if source_doc and source_doc not in (existing.get("source_doc") or ""):
                existing["source_doc"] = f"{existing.get('source_doc')}, {source_doc}".strip(", ")

            for k in lookup_keys:
                key_to_idx[k] = matched_idx

    return merged


def batch_extract_campaign_memory(
    session_records: List[Dict[str, Any]],
    setting_blurb: Optional[str] = None,
    api_key: Optional[str] = None,
    chunk_size: int = 5,
    directives_prompt: Optional[str] = None,
    exclude_player_names: Optional[List[str]] = None,
    campaign_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Scans a chronological series of historical session notes in rolling chunks (default 5 sessions)
    to discover NPCs, locations, factions, party assets, relics, quests, and major lore while
    tracking status progression and merging aliases cleanly.
    """
    import time
    if not session_records:
        return []

    raw_accumulated: List[Dict[str, Any]] = []
    clean_directives = (directives_prompt or "").strip()
    directives_section = (
        f"\nACTIVE LOREMASTER DIRECTIVES (STRICTLY ENFORCED):\n{clean_directives}\n"
        if clean_directives else ""
    )

    def get_sort_key(s):
        raw = str(s.get("session_number", "1"))
        match = re.search(r'\d+', raw)
        return int(match.group()) if match else 9999

    sorted_sessions = sorted(session_records, key=get_sort_key)

    total = len(sorted_sessions)
    for start_idx in range(0, total, chunk_size):
        chunk = sorted_sessions[start_idx:start_idx + chunk_size]
        chunk_sessions_text = "\n\n".join([
            f"=== SESSION {s.get('session_number', '?')}: {s.get('title', 'Recap')} ===\n{s.get('content', '')}"
            for s in chunk
        ])

        known_merged = merge_extracted_entities(
            raw_accumulated,
            exclude_player_names=exclude_player_names,
            exclude_titles=[campaign_name] if campaign_name else None,
        )
        known_summary = ""
        if known_merged:
            lines = [
                f"- {item['name']} ({item['category']})"
                + (f" [Aliases: {', '.join(item['aliases'])}]" if item.get("aliases") else "")
                + f": Status='{item['status']}'. {item['details'][:100]}"
                for item in known_merged[:80]
            ]
            known_summary = "\n".join(lines)

        prompt = f"""You are the campaign lore extractor helping catch up an existing TTRPG campaign.
Analyze these historical session notes and extract key campaign elements:
1. 'NPC' / 'Monster / Creature': Named villains, allies, quest givers, recurring figures, or notable monsters.
2. 'Location': Towns, regions, dungeons, strongholds, taverns, realms (include parent `region` and relative travel/geography in `details`).
3. 'Faction': Guilds, orders, royal courts, cults, syndicates (include aliases in `aliases`).
4. 'Party Asset': ONLY items, ships, strongholds, or relics actively owned/carried by the party.
5. 'Relic / Item': Significant magic items, plot relics, or treasure NOT currently owned by the party (preserve rarity like Uncommon/Rare).
6. 'Quest / Adventure': Named quests, adventures, or mysteries (preserve Recommended Level if stated).
7. 'Major Campaign Info': World lore, historical events, peoples/cultures (sub_category='Culture / People'), timelines (preserve A.C./calendar dates), cosmology.

CRITICAL RULES:
- ALIASES: If a character or faction has multiple names/titles, output ONE entity with `aliases` populated — NEVER duplicate into two entries.
- STATUS TRACKING: Note the CURRENT/FINAL status based on chronological events (e.g. Ally -> Dead / Hostile).
- EPSTEMIC SEPARATION: Put public/observable facts and `[Rumor]`-prefixed rumors in `details`; put GM-only truths and unrevealed secrets in `gm_secrets`.
- ANTI-BLOAT: Omit generic one-off mooks ('bandit 1', 'random guard') and do NOT extract Player Characters as NPCs.
{directives_section}
{"OVERARCHING SETTING CONTEXT:" + chr(10) + setting_blurb if setting_blurb else ""}

{"KNOWN ENTITIES FROM PREVIOUS SESSIONS (REUSE CANONICAL NAME, UPDATE STATUS/DETAILS IF CHANGED):" + chr(10) + known_summary if known_summary else ""}

CHRONOLOGICAL SESSIONS:
{chunk_sessions_text}
"""

        base_sys_instruction = (
            "You are a rigorous tabletop campaign archivist. Extract canonical, alias-deduplicated entities. "
            "Categories must strictly be one of: 'NPC', 'Monster / Creature', 'Location', 'Faction', 'Party Asset', 'Relic / Item', 'Quest / Adventure', 'Major Campaign Info'."
        )
        system_instruction = f"{base_sys_instruction}\n\n{clean_directives}" if clean_directives else base_sys_instruction

        try:
            result = LLMService.generate_structured(
                prompt=prompt,
                system_instruction=system_instruction,
                response_schema=BatchLoreExtractionResult,
                api_key=api_key
            )
            raw_accumulated.extend(result.get("entities", []))
        except Exception as e:
            print(f"[batch_extract_campaign_memory] Extraction error on chunk {start_idx}-{start_idx+chunk_size}: {e}")
            break

        if start_idx + chunk_size < total:
            time.sleep(1.0)

    return merge_extracted_entities(
        raw_accumulated,
        exclude_player_names=exclude_player_names,
        exclude_titles=[campaign_name] if campaign_name else None,
    )


def seed_world_starter_entities(
    setting_blurb: str,
    starting_location: Optional[str] = None,
    active_ruleset: Optional[str] = "D&D 5.5e (2024 Revision)",
    api_key: Optional[str] = None,
    directives_prompt: Optional[str] = None,
    exclude_player_names: Optional[List[str]] = None,
    campaign_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Derives starter NPCs, local factions/POIs, and rumors from setting premise and starting location
    to seed Layer 1 and Layer 2 memory for a fresh campaign.
    """
    clean_setting = (setting_blurb or "").strip()
    clean_location = (starting_location or "").strip()
    clean_directives = (directives_prompt or "").strip()
    directives_section = (
        f"\nACTIVE LOREMASTER DIRECTIVES (STRICTLY ENFORCED):\n{clean_directives}\n"
        if clean_directives else ""
    )

    if not clean_setting and not clean_location:
        return []

    prompt = f"""You are a tabletop RPG campaign worldbuilder seeding a brand new campaign.
Based on the campaign setting and starting location, generate 4-6 essential starter entities to populate the campaign world:
1. 2 Starter NPCs (local quest giver, tavern owner, authority figure, or mysterious ally).
2. 1-2 Key Locations (central tavern/hub, looming dungeon, or regional landmark in/near the starting location; set `region`).
3. 1 Local Faction or Threat (use category='Faction' for guilds/orders/groups).
4. 1 Major Campaign Hook / Key Lore element (use category='Major Campaign Info').

Rules:
- Categories must strictly be one of: 'NPC', 'Monster / Creature', 'Location', 'Faction', 'Party Asset', 'Relic / Item', 'Quest / Adventure', 'Major Campaign Info'.
- Put observable details in `details` and any GM-only twists in `gm_secrets`.
- Set is_major=true for the most critical central figure or primary starting location.
{directives_section}
Campaign Ruleset: {active_ruleset}
Starting Location / Region: {clean_location or 'Frontier Settlement'}
World Setting & Premise:
{clean_setting or 'A classic fantasy world on the brink of conflict.'}
"""

    base_sys_instruction = (
        "You are an expert TTRPG worldbuilder. Extract concise, vivid starter entities for campaign memory. "
        "Categories must strictly be: 'NPC', 'Monster / Creature', 'Location', 'Faction', 'Party Asset', 'Relic / Item', 'Quest / Adventure', or 'Major Campaign Info'."
    )
    system_instruction = f"{base_sys_instruction}\n\n{clean_directives}" if clean_directives else base_sys_instruction

    try:
        result = LLMService.generate_structured(
            prompt=prompt,
            system_instruction=system_instruction,
            response_schema=BatchLoreExtractionResult,
            api_key=api_key
        )
        raw_entities = result.get("entities", [])
        if raw_entities:
            return merge_extracted_entities(
                raw_entities,
                exclude_player_names=exclude_player_names,
                exclude_titles=[campaign_name] if campaign_name else None,
            )
    except Exception as e:
        print(f"[seed_world_starter_entities] LLM generation error: {e}")

    loc_name = clean_location if clean_location else "The Crossroads Haven"
    return [
        {
            "name": loc_name,
            "aliases": [],
            "category": "Location",
            "region": "Starting Region",
            "status": "Active",
            "details": f"The primary starting hub for the party. {clean_setting[:120] if clean_setting else 'A bustling settlement full of rumors and intrigue.'}",
            "gm_secrets": "",
            "certainty": "Canon",
            "is_major": True
        },
        {
            "name": "The Rusty Flagon Tavern",
            "aliases": [],
            "category": "Location",
            "region": loc_name,
            "status": "Active",
            "details": f"A local watering hole in {loc_name} where adventurers and travelers trade rumors and contracts.",
            "gm_secrets": "",
            "certainty": "Canon",
            "is_major": False
        },
        {
            "name": "Barkeep Tobin",
            "aliases": [],
            "category": "NPC",
            "status": "Active",
            "details": f"The genial proprietor of the local tavern in {loc_name}, always keeping an ear to the ground for whispers of trouble.",
            "gm_secrets": "",
            "certainty": "Canon",
            "is_major": False
        },
        {
            "name": "Initial Rumor & Quest Lead",
            "aliases": [],
            "category": "Major Campaign Info",
            "sub_category": "Key Lore",
            "status": "Active",
            "details": f"Strange events have been reported just outside {loc_name}. Locals speak of ominous tracks and travelers gone missing.",
            "gm_secrets": "",
            "certainty": "Rumor",
            "is_major": True
        }
    ]


def extract_document_lore_entities(
    document_text: str,
    document_title: str = "",
    api_key: Optional[str] = None,
    chunk_size_chars: int = 50000,
    directives_prompt: Optional[str] = None,
    known_entities: Optional[List[Dict[str, Any]]] = None,
    exclude_player_names: Optional[List[str]] = None,
    campaign_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Scans raw campaign source documentation (world guides, gazetteers, faction dossiers, pantheons, compendiums)
    in rolling character windows to discover canonical, alias-deduplicated entities with GM-secret separation,
    regional geography, and ownership accuracy.
    """
    import time
    clean_text = (document_text or "").strip()
    if not clean_text:
        return []

    clean_title = (document_title or "Campaign Source Document").strip()
    clean_directives = (directives_prompt or "").strip()
    directives_section = (
        f"\nACTIVE LOREMASTER DIRECTIVES (STRICTLY ENFORCED):\n{clean_directives}\n"
        if clean_directives else ""
    )

    paragraphs = re.split(r"\n{2,}|\n", clean_text)
    chunks: List[str] = []
    current_chunk: List[str] = []
    current_len = 0

    for p in paragraphs:
        p = p.strip()
        if not p:
            continue
        p_len = len(p)
        if current_len + p_len > chunk_size_chars and current_chunk:
            chunks.append("\n\n".join(current_chunk))
            current_chunk = [p]
            current_len = p_len
        else:
            current_chunk.append(p)
            current_len += p_len + 2

    if current_chunk:
        chunks.append("\n\n".join(current_chunk))

    raw_accumulated: List[Dict[str, Any]] = list(known_entities or [])
    total_chunks = len(chunks)
    exclude_titles = [clean_title] + ([campaign_name] if campaign_name else [])

    for idx, chunk_content in enumerate(chunks):
        merged_so_far = merge_extracted_entities(
            raw_accumulated,
            exclude_player_names=exclude_player_names,
            exclude_titles=exclude_titles,
        )
        known_summary = ""
        if merged_so_far:
            lines = [
                f"- {item['name']} ({item['category']})"
                + (f" [Aliases: {', '.join(item['aliases'])}]" if item.get("aliases") else "")
                + f": {item['details'][:90]}"
                for item in merged_so_far[:100]
            ]
            known_summary = "\n".join(lines)

        prompt = f"""You are an expert TTRPG world archivist and lore reconciler.
Analyze this excerpt from campaign documentation ('{clean_title}', Part {idx + 1} of {total_chunks}) and extract canonical, high-signal campaign elements:

CATEGORIES (strictly choose one):
1. 'NPC': Named individual characters (allies, villains, faction leaders, patrons, minor NPCs). Do NOT extract Player Characters (PCs) listed under Player Character Dossiers!
2. 'Monster / Creature': Distinct adversary/creature concepts, beasts, undead, or supernatural threats.
3. 'Location': Continents, regions, cities, towns, villages, dungeons, landmarks. Populate `region` with parent region/continent, and preserve relative placement & travel-time estimates in `details`.
4. 'Faction': Organized guilds, royal courts, orders, cults, merchant compacts (e.g. 'The Lantern Order', 'The Veyr Remnant').
5. 'Party Asset': ONLY items, ships, or strongholds actively owned or carried by the party. NEVER put missing/unclaimed quest artifacts or world magic items here!
6. 'Relic / Item': World magic items, missing artifacts, or adventure treasure NOT currently owned by the party. Preserve rarity & item type (e.g. 'Uncommon, wondrous item', 'Rare, shield') verbatim in `details`.
7. 'Quest / Adventure': Opening adventures or adventure seeds. Preserve Recommended Level, key scenes, and rewards in `details` and twists in `gm_secrets`.
8. 'Major Campaign Info': Core world lore, overarching arcs, historical events, timelines (preserve A.C. or calendar dates), peoples/cultures (use `sub_category='Culture / People'` — e.g., an ethnic culture/people is NOT a Faction or Location!), rumors (group local town rumors cleanly with `[Rumor]` tags), and glossary terms.

CRITICAL ACCURACY RULES:
- ALIAS DEDUPLICATION: If an NPC or Faction is known by another name (e.g. 'Odran Vale' / 'Cinder Regent', 'The Lantern Order' / 'Keepers of the Flame'), output ONE entity under its primary name and list the other name(s) in `aliases`. Do NOT create separate entries for aliases!
- PUBLIC VS RUMOR VS GM TRUTH: Put public history, observable traits, geography, travel times, rarity, and dates in `details`. Prefix uncertain claims with `[Rumor]`. Put `GM Truth`, `GM Only`, `True Goal`, hidden motives, and `Secret 1..N` strictly in `gm_secrets` (and set `certainty='GM Truth'` or `'Mixed'`).
- NO META-NOISE: Do NOT extract the campaign/document title itself (e.g. '{clean_title}'), generic test notes, or formatting labels.
- STARRING: Set `is_major=true` only for top-tier campaign pillars (primary antagonist, major factions, core continent/capital, central arc/artifact). Keep `is_major=false` for minor NPCs, local rumors, and sub-locations.
{directives_section}
{"ALREADY EXTRACTED ENTITIES (REUSE EXACT CANONICAL NAME WHEN ADDING NEW DETAILS OR SECRETS; DO NOT DUPLICATE):" + chr(10) + known_summary if known_summary else ""}

DOCUMENT EXCERPT:
{chunk_content}
"""

        base_sys_instruction = (
            "You are a rigorous tabletop campaign archivist. Extract concrete, canonical, alias-deduplicated entities "
            "while strictly separating public lore/rumors (`details`) from GM-only secrets (`gm_secrets`)."
        )
        system_instruction = f"{base_sys_instruction}\n\n{clean_directives}" if clean_directives else base_sys_instruction

        try:
            result = LLMService.generate_structured(
                prompt=prompt,
                system_instruction=system_instruction,
                response_schema=BatchLoreExtractionResult,
                api_key=api_key
            )
            for ent in result.get("entities", []):
                ent["source_doc"] = clean_title
                raw_accumulated.append(ent)
        except Exception as e:
            print(f"[extract_document_lore_entities] Error on chunk {idx + 1}/{total_chunks}: {e}")
            break

        if idx + 1 < total_chunks:
            time.sleep(1.0)

    final_merged = merge_extracted_entities(
        raw_accumulated,
        exclude_player_names=exclude_player_names,
        exclude_titles=exclude_titles,
    )
    return final_merged


