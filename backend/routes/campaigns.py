from fastapi import APIRouter, Depends, Form, HTTPException, Request, status, UploadFile, File
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from decimal import Decimal
import uuid
import os
import time
import json
import re
from db.database import get_db
from db.models import Campaign, AgentDirective, Player, Companion, Entity, StoryNode, SessionLog, PresetDirective, MajorCampaignInfo, PendingMemoryProposal, DirectiveBadge, CampaignRulebook, RulebookSection, RulebookAsset, SessionPrepBoard, VttAsset, BattleMap
from schemas.schemas import PlayerImportBatchRequest
import threading
from services.keychain import (
    keychain_service,
    VAULT_PREFIX,
    resolve_api_key_value,
    resolve_campaign_api_key,
    describe_campaign_api_key,
)
from db.database import SessionLocal
from services.prompt_compiler import (
    seed_default_badges_for_campaign,
    compile_agent_system_prompt,
    estimate_tokens,
    normalize_agent_name,
    LOREMASTER_CORE_DEFAULT,
    SMITH_CORE_DEFAULT,
    ARTIST_CORE_DEFAULT,
    PRUNED_TOOL_PRESET_TITLES,
    is_ruleset_compatible,
    SLY_FLOURISH_CR_DEFAULT,
    SMITH_VTT_MARKDOWN_DEFAULT,
    SMITH_ABOVEVTT_FORMAT_DEFAULT,
    DEFAULT_PRESET_DEFINITIONS
)

# The workspace root is the parent directory of backend (three levels up from this file)
WORKSPACE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

router = APIRouter(prefix="/api/campaigns", tags=["Campaigns"])

class CampaignCreate(BaseModel):
    name: str
    active_ruleset: str
    party_level: Optional[str] = "Tier 1 (Level 1)"

class DirectiveUpdate(BaseModel):
    system_prompt: str

class DirectiveResponse(BaseModel):
    agent_name: str
    system_prompt: str

class DirectiveBadgeCreate(BaseModel):
    agent_name: str
    title: str
    content: str
    system_tag: Optional[str] = "Custom"
    conflict_group: Optional[str] = None
    category: Optional[str] = "custom"
    is_active: Optional[bool] = True

class DirectiveBadgeUpdate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    system_tag: Optional[str] = None
    conflict_group: Optional[str] = None
    is_active: Optional[bool] = None

class DirectiveBadgeResponse(BaseModel):
    id: str
    campaign_id: Optional[str] = None
    agent_name: str
    category: str
    title: str
    system_tag: str
    conflict_group: Optional[str] = None
    content: str
    default_content: Optional[str] = None
    is_active: bool
    sort_order: int
    token_estimate: int

class PresetCreate(BaseModel):
    agent_name: str
    title: str
    description: Optional[str] = ""
    content: str
    system_tag: Optional[str] = "Any"

class PresetResponse(BaseModel):
    id: str
    agent_name: str
    title: str
    description: Optional[str] = ""
    content: str
    system_tag: Optional[str] = "Any"
    campaign_id: Optional[str] = None



class CampaignResponse(BaseModel):
    id: str
    name: str
    party_level: str
    active_ruleset: str
    world_map_url: Optional[str] = None
    extracted_map_data: Optional[Dict[str, Any]] = None
    file_name: Optional[str] = None
    file_size_kb: Optional[float] = None
    llm_provider: Optional[str] = "gemini"
    cloud_storage_config: Optional[Dict[str, Any]] = None

class CampaignUpdate(BaseModel):
    name: Optional[str] = None
    party_level: Optional[str] = None
    active_ruleset: Optional[str] = None

class ImportResponse(BaseModel):
    success: bool
    message: str
    campaign_id: str
    campaign_name: str

class InterviewResponse(BaseModel):
    agent_name: str
    questions: List[str]

def _sanitize_cloud_storage_config(cfg: Optional[Dict[str, Any]], for_disk: bool = False) -> Dict[str, Any]:
    """Sanitizes cloud storage configuration for disk storage or API delivery."""
    if not cfg or not isinstance(cfg, dict):
        return {}
    sanitized = dict(cfg)
    if for_disk:
        # Never store raw secrets in campaign JSON files on disk
        sanitized["secret_access_key"] = ""
    else:
        # Mask secrets when delivering over API payloads
        if sanitized.get("secret_access_key"):
            sanitized["secret_access_key"] = "********"
    return sanitized

def sync_campaign_to_disk(campaign_id: str, db: Session, old_name: Optional[str] = None):
    """Saves the entire campaign state back to {campaign_name}.json in the workspace root."""
    try:
        campaign = db.query(Campaign).filter_by(id=campaign_id).first()
        if not campaign:
            return
            
        import json
        from services.app_paths import get_app_paths
        saves_dir = get_app_paths().saves_dir
        os.makedirs(saves_dir, exist_ok=True)

        # Clean up old file if name changed
        if old_name and old_name != campaign.name:
            old_file_path = os.path.join(saves_dir, f"{old_name}.json")
            if os.path.exists(old_file_path):
                try:
                    os.remove(old_file_path)
                    print(f"Removed old campaign file '{old_file_path}' after rename.")
                except Exception as ex:
                    print(f"Failed to remove old file: {ex}")
        
        players = db.query(Player).filter_by(campaign_id=campaign.id).order_by(Player.created_at.asc()).all()
        companions = db.query(Companion).filter_by(campaign_id=campaign.id).order_by(Companion.is_major.desc(), Companion.created_at.desc()).all()
        entities = db.query(Entity).filter_by(campaign_id=campaign.id).order_by(Entity.is_major.desc(), Entity.created_at.desc()).all()
        story_nodes = db.query(StoryNode).filter_by(campaign_id=campaign.id).order_by(StoryNode.is_major.desc(), StoryNode.created_at.desc()).all()
        major_info_nodes = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign.id).order_by(MajorCampaignInfo.created_at.desc()).all()
        session_logs = db.query(SessionLog).filter_by(campaign_id=campaign.id).all()
        directives = db.query(AgentDirective).filter_by(campaign_id=campaign.id).all()
        badges = db.query(DirectiveBadge).filter_by(campaign_id=campaign.id).order_by(DirectiveBadge.sort_order.asc()).all()
        rulebooks = db.query(CampaignRulebook).filter_by(campaign_id=campaign.id).all()
        rulebook_sections = db.query(RulebookSection).filter_by(campaign_id=campaign.id).order_by(RulebookSection.order_index.asc()).all()
        rulebook_assets = db.query(RulebookAsset).filter_by(campaign_id=campaign.id).all()
        prep_boards = db.query(SessionPrepBoard).filter_by(campaign_id=campaign.id).order_by(SessionPrepBoard.created_at.desc()).all()
        vtt_assets = db.query(VttAsset).filter_by(campaign_id=campaign.id).order_by(VttAsset.created_at.desc()).all()
        battle_maps = db.query(BattleMap).filter_by(campaign_id=campaign.id).order_by(BattleMap.created_at.desc()).all()
        
        map_data_parsed = {}
        if campaign.extracted_map_data:
            try:
                map_data_parsed = json.loads(campaign.extracted_map_data)
            except Exception:
                map_data_parsed = {}

        export_data = {
            "campaign": {
                "name": campaign.name,
                "party_level": campaign.party_level,
                "active_ruleset": campaign.active_ruleset,
                "world_map_url": campaign.world_map_url,
                "extracted_map_data": map_data_parsed,
                "discord_speaker_mappings": campaign.discord_speaker_mappings or {},
                "llm_provider": getattr(campaign, "llm_provider", "gemini") or "gemini",
                "forge_state": campaign.forge_state or "",
                "brainstorm_state": campaign.brainstorm_state or "",
                "cloud_storage_config": _sanitize_cloud_storage_config(campaign.cloud_storage_config, for_disk=True)
            },
            "major_info_nodes": [
                {
                    "id": str(mi.id),
                    "title": mi.title,
                    "category": mi.category,
                    "content": mi.content,
                    "created_at": mi.created_at.isoformat() if getattr(mi, "created_at", None) else None
                }
                for mi in major_info_nodes
            ],
            "players": [
                {
                    "id": str(p.id),
                    "character_name": p.character_name,
                    "race": p.race,
                    "class_level": p.class_level,
                    "subclasses": p.subclasses,
                    "discord_handle": p.discord_handle,
                    "gold": float(p.gold) if p.gold else 0.0,
                    "inventory": p.inventory,
                    "created_at": p.created_at.isoformat() if getattr(p, "created_at", None) else None
                }
                for p in players
            ],
            "companions": [
                {
                    "id": str(c.id),
                    "name": c.name,
                    "is_major": bool(c.is_major) if hasattr(c, "is_major") and c.is_major is not None else False,
                    "stat_sheet": c.stat_sheet,
                    "created_at": c.created_at.isoformat() if getattr(c, "created_at", None) else None
                }
                for c in companions
            ],
            "entities": [
                {
                    "id": str(e.id),
                    "name": e.name,
                    "status": e.status,
                    "is_major": bool(e.is_major) if hasattr(e, "is_major") and e.is_major is not None else False,
                    "description": getattr(e, "description", None) or "",
                    "stat_block": e.stat_block,
                    "hidden_secrets": e.hidden_secrets,
                    "created_at": e.created_at.isoformat() if getattr(e, "created_at", None) else None
                }
                for e in entities
            ],
            "story_nodes": [
                {
                    "id": str(sn.id),
                    "name": sn.name,
                    "region": sn.region,
                    "status": sn.status,
                    "description": sn.description,
                    "is_major": bool(sn.is_major) if hasattr(sn, "is_major") and sn.is_major is not None else False,
                    "active_threats": sn.active_threats,
                    "created_at": sn.created_at.isoformat() if getattr(sn, "created_at", None) else None
                }
                for sn in story_nodes
            ],
            "session_logs": [
                {
                    "session_number": sl.session_number,
                    "generated_recap": sl.generated_recap,
                    "detected_intent": sl.detected_intent
                }
                for sl in session_logs
            ],
            "agent_directives": [
                {
                    "agent_name": d.agent_name,
                    "system_prompt": d.system_prompt
                }
                for d in directives
            ],
            "directive_badges": [
                {
                    "id": str(b.id),
                    "agent_name": b.agent_name,
                    "category": b.category,
                    "title": b.title,
                    "system_tag": b.system_tag,
                    "conflict_group": b.conflict_group,
                    "content": b.content,
                    "default_content": b.default_content,
                    "is_active": bool(b.is_active),
                    "sort_order": b.sort_order
                }
                for b in badges
            ],
            "rulebooks": [
                {
                    "id": str(r.id),
                    "title": r.title,
                    "system": r.system,
                    "content": r.content
                }
                for r in rulebooks
            ],
            "rulebook_sections": [
                {
                    "id": str(rs.id),
                    "rulebook_title": rs.rulebook_title,
                    "system": rs.system,
                    "chapter_title": rs.chapter_title,
                    "section_title": rs.section_title,
                    "content": rs.content,
                    "content_html": rs.content_html,
                    "order_index": rs.order_index
                }
                for rs in rulebook_sections
            ],
            "rulebook_assets": [
                {
                    "id": str(ra.id),
                    "rulebook_title": ra.rulebook_title,
                    "asset_hash": ra.asset_hash,
                    "source_url": ra.source_url,
                    "local_path": ra.local_path,
                    "role": ra.role or "spot",
                    "width": ra.width or 0,
                    "height": ra.height or 0,
                    "file_size_bytes": ra.file_size_bytes or 0,
                    "caption": ra.caption or "",
                    "artist_credit": ra.artist_credit or ""
                }
                for ra in rulebook_assets
            ],
            "prep_boards": [
                {
                    "id": str(pb.id),
                    "title": pb.title,
                    "notes": pb.notes or "",
                    "cards": pb.cards or [],
                    "compiled_one_pager": pb.compiled_one_pager or "",
                    "created_at": pb.created_at.isoformat() if getattr(pb, "created_at", None) else None,
                    "updated_at": pb.updated_at.isoformat() if getattr(pb, "updated_at", None) else None
                }
                for pb in prep_boards
            ],
            "vtt_assets": [
                {
                    "id": str(va.id),
                    "name": va.name,
                    "asset_type": va.asset_type,
                    "description": va.description or "",
                    "image_url": va.image_url or "",
                    "token_url": va.token_url or "",
                    "local_image_url": va.local_image_url or "",
                    "local_token_url": va.local_token_url or "",
                    "cloud_image_url": va.cloud_image_url or "",
                    "cloud_token_url": va.cloud_token_url or "",
                    "created_at": va.created_at.isoformat() if getattr(va, "created_at", None) else None
                }
                for va in vtt_assets
            ],
            "battle_maps": [
                {
                    "id": str(bm.id),
                    "prep_card_id": bm.prep_card_id,
                    "name": bm.name,
                    "grid_width": bm.grid_width,
                    "grid_height": bm.grid_height,
                    "grid_cell_size": bm.grid_cell_size,
                    "art_style": bm.art_style,
                    "scene_prompt": bm.scene_prompt or "",
                    "read_aloud_text": bm.read_aloud_text or "",
                    "palette_tags": bm.palette_tags or {},
                    "stamps_data": bm.stamps_data or [],
                    "layers_json": bm.layers_json or {},
                    "sketch_data_url": bm.sketch_data_url or "",
                    "image_url": bm.image_url or "",
                    "thumbnail_url": bm.thumbnail_url or "",
                    "batch_job_id": bm.batch_job_id or "",
                    "batch_status": bm.batch_status or "none",
                    "candidate_images": bm.candidate_images or [],
                    "created_at": bm.created_at.isoformat() if getattr(bm, "created_at", None) else None,
                    "updated_at": bm.updated_at.isoformat() if getattr(bm, "updated_at", None) else None
                }
                for bm in battle_maps
            ]
        }
        
        from services.app_paths import get_app_paths
        saves_dir = get_app_paths().saves_dir
        os.makedirs(saves_dir, exist_ok=True)
        new_file_path = os.path.join(saves_dir, f"{campaign.name}.json")
        with open(new_file_path, "w", encoding="utf-8") as f:
            json.dump(export_data, f, indent=2)
            
        print(f"Synced campaign '{campaign.name}' to disk at '{new_file_path}'")
    except Exception as e:
        print(f"Failed to sync campaign to disk: {e}")

@router.get("", response_model=List[CampaignResponse])
def list_campaigns(db: Session = Depends(get_db)):
    """Lists all registered campaigns, auto-importing new ones from campaign save/workspace JSON files."""
    import json
    from services.app_paths import get_app_paths

    saves_dir = get_app_paths().saves_dir
    scan_dirs = [saves_dir]
    if os.path.abspath(WORKSPACE_DIR) != os.path.abspath(saves_dir):
        scan_dirs.append(WORKSPACE_DIR)

    # Scan save directory and bundled workspace root for JSON files
    json_files = []
    seen_names = set()
    for scan_dir in scan_dirs:
        if not os.path.exists(scan_dir):
            continue
        for file in os.listdir(scan_dir):
            if file.endswith(".json") and not file.startswith("package"):
                file_path = os.path.join(scan_dir, file)
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict) and "campaign" in data and "name" in data["campaign"]:
                            cname = data["campaign"]["name"]
                            if cname not in seen_names:
                                seen_names.add(cname)
                                json_files.append((file, file_path, data))
                except Exception:
                    continue
                    
    # Auto-import missing campaigns
    for file_name, file_path, data in json_files:
        camp_data = data["campaign"]
        camp_name = camp_data["name"]
        
        campaign = db.query(Campaign).filter_by(name=camp_name).first()
        if not campaign:
            try:
                raw_extracted = camp_data.get("extracted_map_data")
                extracted_str = json.dumps(raw_extracted) if isinstance(raw_extracted, (dict, list)) and raw_extracted else (raw_extracted if isinstance(raw_extracted, str) else None)
                campaign = Campaign(
                    name=camp_name,
                    party_level=camp_data.get("party_level", "Tier 1 (Level 1)"),
                    active_ruleset=camp_data.get("active_ruleset", "D&D 5e"),
                    world_map_url=camp_data.get("world_map_url"),
                    extracted_map_data=extracted_str,
                    discord_speaker_mappings=camp_data.get("discord_speaker_mappings") or {},
                    llm_provider=camp_data.get("llm_provider", "gemini") or "gemini",
                    forge_state=camp_data.get("forge_state"),
                    brainstorm_state=camp_data.get("brainstorm_state")
                )
                db.add(campaign)
                db.flush()
                
                for p_data in data.get("players", []):
                    player = Player(
                        campaign_id=campaign.id,
                        character_name=p_data.get("character_name"),
                        race=p_data.get("race"),
                        class_level=p_data.get("class_level"),
                        subclasses=p_data.get("subclasses"),
                        discord_handle=p_data.get("discord_handle"),
                        gold=Decimal(str(p_data.get("gold", 0.0))),
                        inventory=p_data.get("inventory", [])
                    )
                    db.add(player)
                    
                for comp_data in data.get("companions", []):
                    companion = Companion(
                        campaign_id=campaign.id,
                        name=comp_data.get("name", "Companion"),
                        stat_sheet=comp_data.get("stat_sheet", ""),
                        is_major=bool(comp_data.get("is_major", False))
                    )
                    db.add(companion)
                    
                for e_data in data.get("entities", []):
                    entity = Entity(
                        campaign_id=campaign.id,
                        name=e_data.get("name"),
                        status=e_data.get("status"),
                        stat_block=e_data.get("stat_block", {}),
                        description=e_data.get("description", ""),
                        hidden_secrets=e_data.get("hidden_secrets"),
                        is_major=bool(e_data.get("is_major", False))
                    )
                    db.add(entity)
                    
                for sn_data in data.get("story_nodes", []):
                    node = StoryNode(
                        campaign_id=campaign.id,
                        name=sn_data.get("name"),
                        region=sn_data.get("region"),
                        status=sn_data.get("status"),
                        description=sn_data.get("description"),
                        active_threats=sn_data.get("active_threats", []),
                        is_major=bool(sn_data.get("is_major", False))
                    )
                    db.add(node)
                    
                for sl_data in data.get("session_logs", []):
                    log = SessionLog(
                        campaign_id=campaign.id,
                        session_number=sl_data.get("session_number"),
                        generated_recap=sl_data.get("generated_recap"),
                        detected_intent=sl_data.get("detected_intent", {})
                    )
                    db.add(log)
                    
                for d_data in data.get("agent_directives", []):
                    directive = AgentDirective(
                        campaign_id=campaign.id,
                        agent_name=d_data.get("agent_name"),
                        system_prompt=d_data.get("system_prompt")
                    )
                    db.add(directive)
                    
                for mi_data in data.get("major_info_nodes", []):
                    mi_node = MajorCampaignInfo(
                        campaign_id=campaign.id,
                        title=mi_data.get("title", "Untitled Info"),
                        category=mi_data.get("category", "Key Lore"),
                        content=mi_data.get("content", "")
                    )
                    db.add(mi_node)
                    
                for b_data in data.get("directive_badges", []):
                    try:
                        b_id = uuid.UUID(str(b_data["id"])) if b_data.get("id") else uuid.uuid4()
                    except Exception:
                        b_id = uuid.uuid4()
                    badge = DirectiveBadge(
                        id=b_id,
                        campaign_id=campaign.id,
                        agent_name=b_data.get("agent_name"),
                        category=b_data.get("category", "custom"),
                        title=b_data.get("title"),
                        system_tag=b_data.get("system_tag", "Universal"),
                        conflict_group=b_data.get("conflict_group"),
                        content=b_data.get("content", ""),
                        default_content=b_data.get("default_content"),
                        is_active=bool(b_data.get("is_active", False)),
                        sort_order=b_data.get("sort_order", 0)
                    )
                    db.add(badge)

                for va_data in data.get("vtt_assets", []):
                    try:
                        va_id = uuid.UUID(str(va_data["id"])) if va_data.get("id") else uuid.uuid4()
                    except Exception:
                        va_id = uuid.uuid4()
                    va = VttAsset(
                        id=va_id,
                        campaign_id=campaign.id,
                        name=va_data.get("name", "VTT Asset"),
                        asset_type=va_data.get("asset_type", "map_object"),
                        description=va_data.get("description", ""),
                        image_url=va_data.get("image_url", ""),
                        token_url=va_data.get("token_url", ""),
                        local_image_url=va_data.get("local_image_url", ""),
                        local_token_url=va_data.get("local_token_url", ""),
                        cloud_image_url=va_data.get("cloud_image_url", ""),
                        cloud_token_url=va_data.get("cloud_token_url", "")
                    )
                    db.add(va)

                for rb_data in data.get("rulebooks", []):
                    rb = CampaignRulebook(
                        id=uuid.uuid4(),
                        campaign_id=campaign.id,
                        title=rb_data.get("title", "Untitled Rulebook"),
                        system=rb_data.get("system", "Universal"),
                        content=rb_data.get("content", "")
                    )
                    db.add(rb)

                sections_by_book: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
                for idx, rs_data in enumerate(data.get("rulebook_sections", [])):
                    rb_title = rs_data.get("rulebook_title", "Untitled Rulebook")
                    rb_sys = rs_data.get("system", "D&D 5.5e")
                    rs = RulebookSection(
                        id=uuid.uuid4(),
                        campaign_id=campaign.id,
                        rulebook_title=rb_title,
                        system=rb_sys,
                        chapter_title=rs_data.get("chapter_title", "General"),
                        section_title=rs_data.get("section_title", "General"),
                        content=rs_data.get("content", ""),
                        content_html=rs_data.get("content_html"),
                        order_index=rs_data.get("order_index", idx)
                    )
                    db.add(rs)
                    sections_by_book.setdefault((rb_title, rb_sys), []).append({
                        "chapter_title": rs.chapter_title,
                        "section_title": rs.section_title,
                        "content": rs.content
                    })

                for ra_data in data.get("rulebook_assets", []):
                    if not ra_data.get("asset_hash") or not ra_data.get("local_path"):
                        continue
                    ra = RulebookAsset(
                        id=uuid.uuid4(),
                        campaign_id=campaign.id,
                        rulebook_title=ra_data.get("rulebook_title", "Untitled Rulebook"),
                        asset_hash=ra_data["asset_hash"],
                        source_url=ra_data.get("source_url"),
                        local_path=ra_data["local_path"],
                        role=ra_data.get("role", "spot"),
                        width=int(ra_data.get("width", 0) or 0),
                        height=int(ra_data.get("height", 0) or 0),
                        file_size_bytes=int(ra_data.get("file_size_bytes", 0) or 0),
                        caption=ra_data.get("caption", ""),
                        artist_credit=ra_data.get("artist_credit", "")
                    )
                    db.add(ra)

                for pb_data in data.get("prep_boards", []):
                    try:
                        pb_id = uuid.UUID(str(pb_data["id"])) if pb_data.get("id") else uuid.uuid4()
                    except Exception:
                        pb_id = uuid.uuid4()
                    pb = SessionPrepBoard(
                        id=pb_id,
                        campaign_id=campaign.id,
                        title=pb_data.get("title", "Saved Prep Board"),
                        notes=pb_data.get("notes", ""),
                        cards=pb_data.get("cards", []),
                        compiled_one_pager=pb_data.get("compiled_one_pager", "")
                    )
                    db.add(pb)

                for bm_data in data.get("battle_maps", []):
                    try:
                        bm_id = uuid.UUID(str(bm_data["id"])) if bm_data.get("id") else uuid.uuid4()
                    except Exception:
                        bm_id = uuid.uuid4()
                    bm = BattleMap(
                        id=bm_id,
                        campaign_id=campaign.id,
                        prep_card_id=bm_data.get("prep_card_id"),
                        name=bm_data.get("name", "Untitled Battle Map"),
                        grid_width=int(bm_data.get("grid_width", 32) or 32),
                        grid_height=int(bm_data.get("grid_height", 32) or 32),
                        grid_cell_size=int(bm_data.get("grid_cell_size", 70) or 70),
                        art_style=bm_data.get("art_style", "inked_watercolor"),
                        scene_prompt=bm_data.get("scene_prompt", ""),
                        read_aloud_text=bm_data.get("read_aloud_text", ""),
                        palette_tags=bm_data.get("palette_tags", {}),
                        stamps_data=bm_data.get("stamps_data", []),
                        layers_json=bm_data.get("layers_json", {}),
                        sketch_data_url=bm_data.get("sketch_data_url", ""),
                        image_url=bm_data.get("image_url", ""),
                        thumbnail_url=bm_data.get("thumbnail_url", ""),
                        batch_job_id=bm_data.get("batch_job_id", ""),
                        batch_status=bm_data.get("batch_status", "none"),
                        candidate_images=bm_data.get("candidate_images", [])
                    )
                    db.add(bm)

                db.commit()
                if sections_by_book:
                    try:
                        from services.rag_service import rag_service
                        for (rb_title, rb_sys), sec_list in sections_by_book.items():
                            rag_service.ingest_rulebook_sections(sec_list, str(campaign.id), rb_title, rb_sys)
                    except Exception as rag_ex:
                        print(f"Notice indexing rulebook sections on auto-import for '{camp_name}': {rag_ex}")
                print(f"Auto-imported campaign '{camp_name}' from disk file '{file_name}'")
            except Exception as e:
                db.rollback()
                print(f"Failed to auto-import campaign '{camp_name}': {e}")
        else:
            # Campaign exists. If SQLite has no directive_badges but JSON has them, restore them!
            db_badge_count = db.query(DirectiveBadge).filter_by(campaign_id=campaign.id).count()
            json_badges = data.get("directive_badges", [])
            if db_badge_count == 0 and json_badges:
                for b_data in json_badges:
                    try:
                        b_id = uuid.UUID(str(b_data["id"])) if b_data.get("id") else uuid.uuid4()
                    except Exception:
                        b_id = uuid.uuid4()
                    badge = DirectiveBadge(
                        id=b_id,
                        campaign_id=campaign.id,
                        agent_name=b_data.get("agent_name"),
                        category=b_data.get("category", "custom"),
                        title=b_data.get("title"),
                        system_tag=b_data.get("system_tag", "Universal"),
                        conflict_group=b_data.get("conflict_group"),
                        content=b_data.get("content", ""),
                        default_content=b_data.get("default_content"),
                        is_active=bool(b_data.get("is_active", False)),
                        sort_order=b_data.get("sort_order", 0)
                    )
                    db.add(badge)
                db.commit()
                print(f"Restored {len(json_badges)} directive badges from '{file_name}' for campaign '{camp_name}'")
                
    # Prune campaigns from SQLite that are not present on disk (only when disk JSONs exist)
    disk_names = {data["campaign"]["name"] for _, _, data in json_files}
    if disk_names:
        stale_campaigns = db.query(Campaign).filter(~Campaign.name.in_(disk_names)).all()
        if stale_campaigns:
            for c in stale_campaigns:
                print(f"Pruning stale campaign '{c.name}' from DB (file not found on disk)")
                db.delete(c)
            try:
                db.commit()
            except Exception as e:
                db.rollback()
                print(f"Failed to prune stale campaigns: {e}")

                
    campaigns = db.query(Campaign).order_by(Campaign.created_at.desc()).all()
    
    response_list = []
    for c in campaigns:
        matching_file = None
        size_kb = 0.0
        
        saves_dir = get_app_paths().saves_dir
        file_path = os.path.join(saves_dir, f"{c.name}.json")
        if not os.path.exists(file_path):
            file_path = os.path.join(WORKSPACE_DIR, f"{c.name}.json")
        if os.path.exists(file_path):
            matching_file = f"{c.name}.json"
            size_kb = round(os.path.getsize(file_path) / 1024.0, 1)
        else:
            for file_name, path, data in json_files:
                if data["campaign"]["name"] == c.name:
                    matching_file = file_name
                    size_kb = round(os.path.getsize(path) / 1024.0, 1)
                    break
                    
        map_json = {}
        print(f"[DEBUG list_campaigns] c.extracted_map_data raw: {repr(c.extracted_map_data)}")
        if c.extracted_map_data:
            try:
                map_json = json.loads(c.extracted_map_data)
            except Exception as ex:
                print(f"[DEBUG list_campaigns] JSON parse error: {ex}")
                map_json = {}

        response_list.append({
            "id": str(c.id),
            "name": c.name,
            "party_level": c.party_level,
            "active_ruleset": c.active_ruleset,
            "world_map_url": c.world_map_url,
            "extracted_map_data": map_json,
            "file_name": matching_file,
            "file_size_kb": size_kb,
            "llm_provider": getattr(c, "llm_provider", "gemini") or "gemini",
            "cloud_storage_config": _sanitize_cloud_storage_config(getattr(c, "cloud_storage_config", {}) or {})
        })
        
    return response_list

@router.post("", response_model=CampaignResponse, status_code=status.HTTP_201_CREATED)
def create_campaign(payload: CampaignCreate, db: Session = Depends(get_db)):
    """Creates a new campaign and initializes default raw directives for all agents."""
    existing = db.query(Campaign).filter_by(name=payload.name).first()
    if existing:
        raise HTTPException(status_code=400, detail="Campaign name already exists.")

    campaign = Campaign(
        name=payload.name,
        party_level=payload.party_level,
        active_ruleset=payload.active_ruleset
    )
    db.add(campaign)
    db.flush()

    default_directives = [
        {"agent_name": "gm_assistant", "system_prompt": "Unified GM Assistant. Handle narrative continuity, rules mechanics, and visual prompt generation natively based on the user's intent."}
    ]

    for d in default_directives:
        directive = AgentDirective(
            campaign_id=campaign.id,
            agent_name=d["agent_name"],
            system_prompt=d["system_prompt"]
        )
        db.add(directive)

    db.commit()
    db.refresh(campaign)
    
    # Sync to disk
    sync_campaign_to_disk(str(campaign.id), db)
    
    from services.app_paths import get_app_paths
    file_path = os.path.join(get_app_paths().saves_dir, f"{campaign.name}.json")
    size_kb = round(os.path.getsize(file_path) / 1024.0, 1) if os.path.exists(file_path) else 0.0
    
    return {
        "id": str(campaign.id),
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset,
        "file_name": f"{campaign.name}.json",
        "file_size_kb": size_kb,
        "cloud_storage_config": _sanitize_cloud_storage_config(campaign.cloud_storage_config)
    }

@router.get("/{campaign_id}")
def get_campaign_detail(campaign_id: str, db: Session = Depends(get_db)):
    """Returns flat campaign metadata, players, entities, story nodes, major info, and session logs for Wizard Edit Mode and UI clients."""
    try:
        camp_uuid = uuid.UUID(campaign_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    campaign = db.query(Campaign).filter_by(id=camp_uuid).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    players = db.query(Player).filter_by(campaign_id=camp_uuid).order_by(Player.created_at.asc()).all()
    entities = db.query(Entity).filter_by(campaign_id=camp_uuid).all()
    story_nodes = db.query(StoryNode).filter_by(campaign_id=camp_uuid).all()
    major_info_nodes = db.query(MajorCampaignInfo).filter_by(campaign_id=camp_uuid).all()
    session_logs = db.query(SessionLog).filter_by(campaign_id=camp_uuid).all()

    return {
        "id": str(campaign.id),
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset,
        "llm_provider": getattr(campaign, "llm_provider", "gemini") or "gemini",
        "has_gemini_api_key": bool(resolve_campaign_api_key(campaign)),
        "gemini_key_profile_id": describe_campaign_api_key(campaign)["profile_id"],
        "players": [
            {
                "id": str(p.id),
                "character_name": p.character_name,
                "race": p.race,
                "class_level": p.class_level,
                "subclasses": p.subclasses,
                "discord_handle": p.discord_handle,
                "gold": float(p.gold or 0.0),
                "inventory": p.inventory or [],
            }
            for p in players
        ],
        "entities": [
            {
                "id": str(e.id),
                "name": e.name,
                "status": e.status,
                "description": e.description,
                "hidden_secrets": e.hidden_secrets,
                "is_major": bool(e.is_major),
                "stat_block": e.stat_block or {},
            }
            for e in entities
        ],
        "story_nodes": [
            {
                "id": str(sn.id),
                "name": sn.name,
                "region": sn.region,
                "status": sn.status,
                "description": sn.description,
                "is_major": bool(sn.is_major),
            }
            for sn in story_nodes
        ],
        "major_info_nodes": [
            {
                "id": str(mi.id),
                "title": mi.title,
                "category": mi.category,
                "content": mi.content,
            }
            for mi in major_info_nodes
        ],
        "session_logs": [
            {
                "id": str(sl.id),
                "session_number": sl.session_number,
                "generated_recap": sl.generated_recap,
            }
            for sl in session_logs
        ],
    }

@router.put("/{campaign_id}", response_model=CampaignResponse)
def update_campaign(campaign_id: str, payload: CampaignUpdate, db: Session = Depends(get_db)):
    """Updates campaign properties (name, ruleset, level) and syncs changes to disk."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    old_name = campaign.name
    
    if payload.name is not None:
        new_name = payload.name.strip()
        if new_name != campaign.name:
            # Check unique name constraint
            existing = db.query(Campaign).filter_by(name=new_name).first()
            if existing:
                raise HTTPException(status_code=400, detail="Campaign name already exists.")
            campaign.name = new_name
            
    if payload.party_level is not None:
        campaign.party_level = payload.party_level.strip()
        
    if payload.active_ruleset is not None:
        campaign.active_ruleset = payload.active_ruleset.strip()
        
    db.commit()
    db.refresh(campaign)
    
    # Sync to disk
    sync_campaign_to_disk(str(campaign.id), db, old_name)
    
    from services.app_paths import get_app_paths
    file_path = os.path.join(get_app_paths().saves_dir, f"{campaign.name}.json")
    size_kb = round(os.path.getsize(file_path) / 1024.0, 1) if os.path.exists(file_path) else 0.0
    
    return {
        "id": str(campaign.id),
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset,
        "file_name": f"{campaign.name}.json",
        "file_size_kb": size_kb,
        "cloud_storage_config": _sanitize_cloud_storage_config(campaign.cloud_storage_config)
    }

@router.get("/{campaign_id}/directives", response_model=List[DirectiveResponse])
def get_campaign_directives(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches all agent system prompts for a campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    directives = db.query(AgentDirective).filter_by(campaign_id=campaign_id).all()
    return [
        {
            "agent_name": d.agent_name,
            "system_prompt": d.system_prompt
        }
        for d in directives
    ]

@router.put("/{campaign_id}/directives/{agent_name}", response_model=DirectiveResponse)
def update_agent_directives(campaign_id: str, agent_name: str, payload: DirectiveUpdate, db: Session = Depends(get_db)):
    """Updates a specific agent's system directives in the database."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    directive = db.query(AgentDirective).filter_by(campaign_id=campaign_id, agent_name=agent_name).first()
    if not directive:
        directive = AgentDirective(
            campaign_id=campaign_id,
            agent_name=agent_name,
            system_prompt=payload.system_prompt
        )
        db.add(directive)
    else:
        directive.system_prompt = payload.system_prompt

    db.commit()
    sync_campaign_to_disk(campaign_id, db)
    return {
        "agent_name": directive.agent_name,
        "system_prompt": directive.system_prompt
    }

@router.get("/{campaign_id}/presets", response_model=List[PresetResponse])
def get_preset_directives(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches custom preset directives for a campaign (plus global presets)."""
    presets = db.query(PresetDirective).filter(
        (PresetDirective.campaign_id == campaign_id) | (PresetDirective.campaign_id.is_(None))
    ).all()
    return [
        {
            "id": str(p.id),
            "agent_name": p.agent_name,
            "title": p.title,
            "description": p.description or "",
            "content": p.content,
            "system_tag": p.system_tag or "Any",
            "campaign_id": str(p.campaign_id) if p.campaign_id else None
        }
        for p in presets
    ]

@router.post("/{campaign_id}/presets", response_model=PresetResponse)
def create_preset_directive(campaign_id: str, payload: PresetCreate, db: Session = Depends(get_db)):
    """Creates a new custom preset directive."""
    preset = PresetDirective(
        campaign_id=campaign_id,
        agent_name=payload.agent_name,
        title=payload.title,
        description=payload.description,
        content=payload.content,
        system_tag=payload.system_tag or "Any"
    )
    db.add(preset)
    db.commit()
    db.refresh(preset)
    return {
        "id": str(preset.id),
        "agent_name": preset.agent_name,
        "title": preset.title,
        "description": preset.description or "",
        "content": preset.content,
        "system_tag": preset.system_tag or "Any",
        "campaign_id": str(preset.campaign_id)
    }


@router.delete("/{campaign_id}/presets/{preset_id}")
def delete_preset_directive(campaign_id: str, preset_id: str, db: Session = Depends(get_db)):
    """Deletes a custom preset directive."""
    preset = db.query(PresetDirective).filter_by(id=preset_id).first()
    if not preset:
        raise HTTPException(status_code=404, detail="Preset directive not found.")
    db.delete(preset)
    db.commit()
    return {"success": True, "message": "Preset deleted successfully."}


# --- Directive Badge Modular Studio Endpoints ---

def serialize_directive_badge(b: DirectiveBadge) -> Dict[str, Any]:
    return {
        "id": str(b.id),
        "campaign_id": str(b.campaign_id) if b.campaign_id else None,
        "agent_name": b.agent_name,
        "category": b.category,
        "title": b.title,
        "system_tag": b.system_tag or "Universal",
        "conflict_group": b.conflict_group,
        "content": b.content,
        "default_content": b.default_content,
        "is_active": bool(b.is_active),
        "sort_order": b.sort_order,
        "token_estimate": estimate_tokens(b.content)
    }

@router.get("/{campaign_id}/directive-badges", response_model=List[DirectiveBadgeResponse])
def get_campaign_directive_badges(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches all modular directive badges for a campaign, seeding defaults if empty."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    badges = db.query(DirectiveBadge).filter_by(campaign_id=campaign_id).order_by(DirectiveBadge.sort_order.asc(), DirectiveBadge.created_at.asc()).all()
    if not badges:
        badges = seed_default_badges_for_campaign(campaign_id, db)
    else:
        pruned = False
        preset_default_map = {
            (p["agent_name"], p["title"]): p.get("default_content")
            for p in DEFAULT_PRESET_DEFINITIONS
        }
        for b in list(badges):
            if b.category == "ruleset_preset" and (b.title in PRUNED_TOOL_PRESET_TITLES or not is_ruleset_compatible(b.system_tag, campaign.active_ruleset)):
                db.delete(b)
                badges.remove(b)
                pruned = True
            elif b.agent_name == "the_artist" and b.category == "core":
                b.default_content = ARTIST_CORE_DEFAULT
                if "Painterly digital art with rich moody lighting" in (b.content or ""):
                    b.content = ARTIST_CORE_DEFAULT
                    pruned = True
                elif not b.default_content:
                    b.default_content = ARTIST_CORE_DEFAULT
                    pruned = True
            elif b.agent_name == "the_smith" and b.category == "core":
                if (b.content == b.default_content and b.content != SMITH_CORE_DEFAULT) or "Monster Constraints (DM Friendly)" in (b.content or ""):
                    b.content = SMITH_CORE_DEFAULT
                    pruned = True
                if b.default_content != SMITH_CORE_DEFAULT:
                    b.default_content = SMITH_CORE_DEFAULT
                    pruned = True
            elif b.agent_name == "the_smith" and b.category == "ruleset_preset" and b.title == "Standard Markdown VTT Stat Block Format":
                if (not b.content or b.content == b.default_content) and b.content != SMITH_VTT_MARKDOWN_DEFAULT:
                    b.content = SMITH_VTT_MARKDOWN_DEFAULT
                    pruned = True
                if b.default_content != SMITH_VTT_MARKDOWN_DEFAULT:
                    b.default_content = SMITH_VTT_MARKDOWN_DEFAULT
                    pruned = True
            elif b.agent_name == "the_smith" and b.category == "ruleset_preset" and b.title == "AboveVTT Custom Stat Block Format":
                if (not b.content or b.content == b.default_content) and b.content != SMITH_ABOVEVTT_FORMAT_DEFAULT:
                    b.content = SMITH_ABOVEVTT_FORMAT_DEFAULT
                    pruned = True
                if b.default_content != SMITH_ABOVEVTT_FORMAT_DEFAULT:
                    b.default_content = SMITH_ABOVEVTT_FORMAT_DEFAULT
                    pruned = True
            elif b.agent_name == "loremaster" and b.category == "core":
                if not b.default_content:
                    b.default_content = LOREMASTER_CORE_DEFAULT
                    pruned = True
            elif b.agent_name == "the_smith" and ("CR Benchmarks" in b.title or "Sly Flourish" in b.title):
                b.title = "Sly Flourish: 5e / 5.5e Monster Stats by CR"
                b.system_tag = "D&D 5e / 5.5e"
                if not b.content or "/static/docs/monster_statistics_by_cr.html#monster-statistics-by-challenge-rating" not in b.content:
                    b.content = SLY_FLOURISH_CR_DEFAULT
                b.default_content = SLY_FLOURISH_CR_DEFAULT
                pruned = True
            elif not b.default_content and (b.agent_name, b.title) in preset_default_map:
                b.default_content = preset_default_map[(b.agent_name, b.title)]
                pruned = True

        # Check and seed newly registered presets if not present
        existing_badge_keys = {(b.agent_name, b.title) for b in badges}
        for preset in DEFAULT_PRESET_DEFINITIONS:
            if is_ruleset_compatible(preset.get("system_tag"), campaign.active_ruleset):
                if (preset["agent_name"], preset["title"]) not in existing_badge_keys:
                    new_badge = DirectiveBadge(
                        id=uuid.uuid4(),
                        campaign_id=campaign.id,
                        agent_name=preset["agent_name"],
                        category=preset["category"],
                        title=preset["title"],
                        system_tag=preset.get("system_tag", "Universal"),
                        conflict_group=preset.get("conflict_group"),
                        content=preset["content"],
                        default_content=preset.get("default_content"),
                        is_active=preset.get("is_active", True),
                        sort_order=preset.get("sort_order", 10)
                    )
                    db.add(new_badge)
                    badges.append(new_badge)
                    existing_badge_keys.add((preset["agent_name"], preset["title"]))
                    pruned = True

        if pruned:
            db.commit()
            for agent in ["loremaster", "the_smith", "the_artist"]:
                compile_agent_system_prompt(campaign_id, agent, db)
            sync_campaign_to_disk(campaign_id, db)
        
    return [serialize_directive_badge(b) for b in badges]

@router.post("/{campaign_id}/directive-badges", response_model=DirectiveBadgeResponse)
def create_campaign_directive_badge(campaign_id: str, payload: DirectiveBadgeCreate, db: Session = Depends(get_db)):
    """Creates a new custom directive badge for an agent and re-compiles the agent prompt."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    norm_agent = normalize_agent_name(payload.agent_name)
    max_sort = db.query(DirectiveBadge).filter_by(campaign_id=campaign_id, agent_name=norm_agent).count()

    badge = DirectiveBadge(
        id=uuid.uuid4(),
        campaign_id=campaign_id,
        agent_name=norm_agent,
        category=payload.category or "custom",
        title=payload.title.strip(),
        system_tag=payload.system_tag or "Custom",
        conflict_group=payload.conflict_group.strip() if payload.conflict_group else None,
        content=payload.content.strip(),
        default_content=None,
        is_active=bool(payload.is_active),
        sort_order=max_sort + 1
    )
    db.add(badge)
    db.commit()
    db.refresh(badge)

    # Recompile prompt and sync disk
    compile_agent_system_prompt(campaign_id, norm_agent, db)
    sync_campaign_to_disk(campaign_id, db)
    return serialize_directive_badge(badge)

@router.put("/{campaign_id}/directive-badges/{badge_id}", response_model=DirectiveBadgeResponse)
def update_campaign_directive_badge(campaign_id: str, badge_id: str, payload: DirectiveBadgeUpdate, db: Session = Depends(get_db)):
    """Updates badge metadata, content, or toggles active state with silent auto-swap on conflicts."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    badge = db.query(DirectiveBadge).filter_by(id=badge_id, campaign_id=campaign_id).first()
    if not badge:
        raise HTTPException(status_code=404, detail="Directive badge not found.")

    if payload.title is not None:
        badge.title = payload.title.strip()
    if payload.content is not None:
        badge.content = payload.content.strip()
    if payload.system_tag is not None:
        badge.system_tag = payload.system_tag.strip()
    if payload.conflict_group is not None:
        badge.conflict_group = payload.conflict_group.strip() if payload.conflict_group else None
    
    if payload.is_active is not None:
        badge.is_active = bool(payload.is_active)
        # If toggled ON and belongs to a conflict group, auto-swap (deactivate conflicting badges)
        if badge.is_active and badge.conflict_group:
            conflicting = db.query(DirectiveBadge).filter(
                DirectiveBadge.campaign_id == campaign_id,
                DirectiveBadge.agent_name == badge.agent_name,
                DirectiveBadge.conflict_group == badge.conflict_group,
                DirectiveBadge.id != badge.id,
                DirectiveBadge.is_active == True
            ).all()
            for cb in conflicting:
                cb.is_active = False

    db.commit()
    db.refresh(badge)

    compile_agent_system_prompt(campaign_id, badge.agent_name, db)
    sync_campaign_to_disk(campaign_id, db)
    return serialize_directive_badge(badge)

@router.post("/{campaign_id}/directive-badges/{badge_id}/revert", response_model=DirectiveBadgeResponse)
def revert_campaign_directive_badge(campaign_id: str, badge_id: str, db: Session = Depends(get_db)):
    """Reverts a directive badge back to its default template content."""
    badge = db.query(DirectiveBadge).filter_by(id=badge_id, campaign_id=campaign_id).first()
    if not badge:
        raise HTTPException(status_code=404, detail="Directive badge not found.")
    if not badge.default_content:
        raise HTTPException(status_code=400, detail="Badge does not have baseline default content.")

    badge.content = badge.default_content
    db.commit()
    db.refresh(badge)

    compile_agent_system_prompt(campaign_id, badge.agent_name, db)
    sync_campaign_to_disk(campaign_id, db)
    return serialize_directive_badge(badge)

@router.delete("/{campaign_id}/directive-badges/{badge_id}")
def delete_campaign_directive_badge(campaign_id: str, badge_id: str, db: Session = Depends(get_db)):
    """Deletes a custom directive badge."""
    badge = db.query(DirectiveBadge).filter_by(id=badge_id, campaign_id=campaign_id).first()
    if not badge:
        raise HTTPException(status_code=404, detail="Directive badge not found.")
    if badge.category == "core":
        raise HTTPException(status_code=400, detail="Cannot delete core baseline directive badge.")

    agent_name = badge.agent_name
    db.delete(badge)
    db.commit()

    compile_agent_system_prompt(campaign_id, agent_name, db)
    sync_campaign_to_disk(campaign_id, db)
    return {"success": True, "message": "Directive badge deleted."}

@router.get("/{campaign_id}/directive-badges/compiled/{agent_name}")
def get_compiled_directive(campaign_id: str, agent_name: str, db: Session = Depends(get_db)):
    """Returns the compiled runtime system instruction and token telemetry for an agent."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return compile_agent_system_prompt(campaign_id, agent_name, db)

@router.get("/{campaign_id}/directive-badges/export")
def export_custom_directive_badges(campaign_id: str, agent_name: Optional[str] = None, db: Session = Depends(get_db)):
    """Exports custom directive badges formatted as portable JSON templates."""
    query = db.query(DirectiveBadge).filter_by(campaign_id=campaign_id, category="custom")
    if agent_name:
        query = query.filter_by(agent_name=normalize_agent_name(agent_name))
    badges = query.all()
    return [
        {
            "agent_name": b.agent_name,
            "category": "custom",
            "title": b.title,
            "system_tag": b.system_tag,
            "conflict_group": b.conflict_group,
            "content": b.content,
            "is_active": b.is_active
        }
        for b in badges
    ]

@router.post("/{campaign_id}/directive-badges/import")
def import_custom_directive_badges(campaign_id: str, badges_payload: List[Dict[str, Any]], db: Session = Depends(get_db)):
    """Imports custom directive badges into a campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    imported_count = 0
    agents_to_recompile = set()
    for item in badges_payload:
        if not item.get("title") or not item.get("content"):
            continue
        agent = normalize_agent_name(item.get("agent_name", "loremaster"))
        agents_to_recompile.add(agent)
        badge = DirectiveBadge(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            agent_name=agent,
            category="custom",
            title=item["title"].strip(),
            system_tag=item.get("system_tag", "Custom"),
            conflict_group=item.get("conflict_group"),
            content=item["content"].strip(),
            default_content=None,
            is_active=bool(item.get("is_active", True)),
            sort_order=50
        )
        db.add(badge)
        imported_count += 1

    db.commit()
    for a in agents_to_recompile:
        compile_agent_system_prompt(campaign_id, a, db)
    sync_campaign_to_disk(campaign_id, db)
    return {"success": True, "imported_count": imported_count}

@router.post("/{campaign_id}/reset", response_model=List[DirectiveResponse])
def reset_campaign_directives(campaign_id: str, agent_name: Optional[str] = None, db: Session = Depends(get_db)):
    """Resets agent prompts and badges back to default templates."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    agents = [normalize_agent_name(agent_name)] if agent_name else ["loremaster", "the_smith", "the_artist"]

    # Revert all badges for target agents that have default_content
    badges = db.query(DirectiveBadge).filter(
        DirectiveBadge.campaign_id == campaign_id,
        DirectiveBadge.agent_name.in_(agents)
    ).all()

    # Map default active states from DEFAULT_PRESET_DEFINITIONS
    preset_active_map = {
        (p["agent_name"], p["title"]): p.get("is_active", True)
        for p in DEFAULT_PRESET_DEFINITIONS
    }

    for b in badges:
        if b.default_content:
            b.content = b.default_content
        if b.category == "core":
            b.is_active = True
        elif b.category == "ruleset_preset":
            b.is_active = preset_active_map.get((b.agent_name, b.title), False)

    db.commit()

    # Recompile for affected agents
    for a in agents:
        compile_agent_system_prompt(campaign_id, a, db)

    sync_campaign_to_disk(campaign_id, db)
    
    updated_directives = db.query(AgentDirective).filter(
        AgentDirective.campaign_id == campaign_id,
        AgentDirective.agent_name.in_(agents)
    ).all()
    return [
        {
            "agent_name": d.agent_name,
            "system_prompt": d.system_prompt
        }
        for d in updated_directives
    ]

# --- Save/Load (Export/Import) Endpoints ---

@router.get("/{campaign_id}/export")
def export_campaign(campaign_id: str, db: Session = Depends(get_db)):
    """Exports the entire state of a campaign (Campaign, Players, Entities, StoryNodes, Logs, and Prompts) to JSON."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    players = db.query(Player).filter_by(campaign_id=campaign_id).order_by(Player.created_at.asc()).all()
    companions = db.query(Companion).filter_by(campaign_id=campaign_id).order_by(Companion.is_major.desc(), Companion.created_at.desc()).all()
    entities = db.query(Entity).filter_by(campaign_id=campaign_id).order_by(Entity.is_major.desc(), Entity.created_at.desc()).all()
    story_nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).order_by(StoryNode.is_major.desc(), StoryNode.created_at.desc()).all()
    session_logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).all()
    directives = db.query(AgentDirective).filter_by(campaign_id=campaign_id).all()
    badges = db.query(DirectiveBadge).filter_by(campaign_id=campaign_id).order_by(DirectiveBadge.sort_order.asc()).all()

    from db.models import MajorCampaignInfo
    major_info_nodes = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign_id).order_by(MajorCampaignInfo.created_at.desc()).all()
    rulebooks = db.query(CampaignRulebook).filter_by(campaign_id=campaign_id).all()
    rulebook_sections = db.query(RulebookSection).filter_by(campaign_id=campaign_id).order_by(RulebookSection.order_index.asc()).all()
    rulebook_assets = db.query(RulebookAsset).filter_by(campaign_id=campaign_id).all()
    prep_boards = db.query(SessionPrepBoard).filter_by(campaign_id=campaign_id).order_by(SessionPrepBoard.created_at.desc()).all()
    vtt_assets = db.query(VttAsset).filter_by(campaign_id=campaign_id).order_by(VttAsset.created_at.desc()).all()
    battle_maps = db.query(BattleMap).filter_by(campaign_id=campaign_id).order_by(BattleMap.created_at.desc()).all()

    map_data_parsed = {}
    if campaign.extracted_map_data:
        try:
            map_data_parsed = json.loads(campaign.extracted_map_data)
        except Exception:
            map_data_parsed = {}

    # Format JSON payload
    export_data = {
        "campaign": {
            "name": campaign.name,
            "party_level": campaign.party_level,
            "active_ruleset": campaign.active_ruleset,
            "world_map_url": campaign.world_map_url,
            "extracted_map_data": map_data_parsed,
            "discord_speaker_mappings": campaign.discord_speaker_mappings or {},
            "llm_provider": getattr(campaign, "llm_provider", "gemini") or "gemini",
            "forge_state": campaign.forge_state or "",
            "brainstorm_state": campaign.brainstorm_state or ""
        },
        "major_info_nodes": [
            {
                "id": str(mi.id),
                "title": mi.title,
                "category": mi.category,
                "content": mi.content,
                "created_at": mi.created_at.isoformat() if getattr(mi, "created_at", None) else None
            }
            for mi in major_info_nodes
        ],

        "players": [
            {
                "id": str(p.id),
                "character_name": p.character_name,
                "race": p.race,
                "class_level": p.class_level,
                "subclasses": p.subclasses,
                "discord_handle": p.discord_handle,
                "gold": float(p.gold) if p.gold else 0.0,
                "inventory": p.inventory,
                "created_at": p.created_at.isoformat() if getattr(p, "created_at", None) else None
            }
            for p in players
        ],
        "companions": [
            {
                "id": str(c.id),
                "name": c.name,
                "is_major": bool(c.is_major) if hasattr(c, "is_major") and c.is_major is not None else False,
                "stat_sheet": c.stat_sheet,
                "created_at": c.created_at.isoformat() if getattr(c, "created_at", None) else None
            }
            for c in companions
        ],
        "entities": [
            {
                "id": str(e.id),
                "name": e.name,
                "status": e.status,
                "is_major": bool(e.is_major) if hasattr(e, "is_major") and e.is_major is not None else False,
                "description": getattr(e, "description", None) or "",
                "stat_block": e.stat_block,
                "hidden_secrets": e.hidden_secrets,
                "created_at": e.created_at.isoformat() if getattr(e, "created_at", None) else None
            }
            for e in entities
        ],
        "story_nodes": [
            {
                "id": str(sn.id),
                "name": sn.name,
                "region": sn.region,
                "status": sn.status,
                "description": sn.description,
                "is_major": bool(sn.is_major) if hasattr(sn, "is_major") and sn.is_major is not None else False,
                "active_threats": sn.active_threats,
                "created_at": sn.created_at.isoformat() if getattr(sn, "created_at", None) else None
            }
            for sn in story_nodes
        ],
        "session_logs": [
            {
                "session_number": sl.session_number,
                "generated_recap": sl.generated_recap,
                "detected_intent": sl.detected_intent
            }
            for sl in session_logs
        ],
        "agent_directives": [
            {
                "agent_name": d.agent_name,
                "system_prompt": d.system_prompt
            }
            for d in directives
        ],
        "directive_badges": [
            {
                "id": str(b.id),
                "agent_name": b.agent_name,
                "category": b.category,
                "title": b.title,
                "system_tag": b.system_tag,
                "conflict_group": b.conflict_group,
                "content": b.content,
                "default_content": b.default_content,
                "is_active": bool(b.is_active),
                "sort_order": b.sort_order
            }
            for b in badges
        ],
        "rulebooks": [
            {
                "id": str(r.id),
                "title": r.title,
                "system": r.system,
                "content": r.content
            }
            for r in rulebooks
        ],
        "rulebook_sections": [
            {
                "id": str(rs.id),
                "rulebook_title": rs.rulebook_title,
                "system": rs.system,
                "chapter_title": rs.chapter_title,
                "section_title": rs.section_title,
                "content": rs.content,
                "content_html": rs.content_html,
                "order_index": rs.order_index
            }
            for rs in rulebook_sections
        ],
        "rulebook_assets": [
            {
                "id": str(ra.id),
                "rulebook_title": ra.rulebook_title,
                "asset_hash": ra.asset_hash,
                "source_url": ra.source_url,
                "local_path": ra.local_path,
                "role": ra.role or "spot",
                "width": ra.width or 0,
                "height": ra.height or 0,
                "file_size_bytes": ra.file_size_bytes or 0,
                "caption": ra.caption or "",
                "artist_credit": ra.artist_credit or ""
            }
            for ra in rulebook_assets
        ],
        "prep_boards": [
            {
                "id": str(pb.id),
                "title": pb.title,
                "notes": pb.notes or "",
                "cards": pb.cards or [],
                "compiled_one_pager": pb.compiled_one_pager or "",
                "created_at": pb.created_at.isoformat() if getattr(pb, "created_at", None) else None,
                "updated_at": pb.updated_at.isoformat() if getattr(pb, "updated_at", None) else None
            }
            for pb in prep_boards
        ],
        "vtt_assets": [
            {
                "id": str(va.id),
                "name": va.name,
                "asset_type": va.asset_type,
                "description": va.description or "",
                "image_url": va.image_url or "",
                "token_url": va.token_url or "",
                "local_image_url": va.local_image_url or "",
                "local_token_url": va.local_token_url or "",
                "cloud_image_url": va.cloud_image_url or "",
                "cloud_token_url": va.cloud_token_url or "",
                "created_at": va.created_at.isoformat() if getattr(va, "created_at", None) else None
            }
            for va in vtt_assets
        ],
        "battle_maps": [
            {
                "id": str(bm.id),
                "prep_card_id": bm.prep_card_id,
                "name": bm.name,
                "grid_width": bm.grid_width,
                "grid_height": bm.grid_height,
                "grid_cell_size": bm.grid_cell_size,
                "art_style": bm.art_style,
                "scene_prompt": bm.scene_prompt or "",
                "read_aloud_text": bm.read_aloud_text or "",
                "palette_tags": bm.palette_tags or {},
                "stamps_data": bm.stamps_data or [],
                "layers_json": bm.layers_json or {},
                "sketch_data_url": bm.sketch_data_url or "",
                "image_url": bm.image_url or "",
                "thumbnail_url": bm.thumbnail_url or "",
                "batch_job_id": bm.batch_job_id or "",
                "batch_status": bm.batch_status or "none",
                "candidate_images": bm.candidate_images or [],
                "created_at": bm.created_at.isoformat() if getattr(bm, "created_at", None) else None,
                "updated_at": bm.updated_at.isoformat() if getattr(bm, "updated_at", None) else None
            }
            for bm in battle_maps
        ]
    }

    return export_data

@router.post("/import", response_model=ImportResponse, status_code=status.HTTP_201_CREATED)
def import_campaign(payload: Dict[str, Any], db: Session = Depends(get_db)):
    """Imports a campaign state from a JSON payload and registers it as a new campaign."""
    try:
        camp_data = payload.get("campaign", {})
        file_name = payload.get("file_name")
        camp_name = file_name if file_name else camp_data.get("name", "Imported Campaign")
        
        # Check for naming conflict and rename
        suffix_count = 0
        original_name = camp_name
        while db.query(Campaign).filter_by(name=camp_name).first() is not None:
            suffix_count += 1
            camp_name = f"{original_name} (Imported {suffix_count})"

        raw_extracted = camp_data.get("extracted_map_data")
        extracted_str = json.dumps(raw_extracted) if isinstance(raw_extracted, (dict, list)) and raw_extracted else (raw_extracted if isinstance(raw_extracted, str) else None)

        # Create Campaign
        campaign = Campaign(
            name=camp_name,
            party_level=camp_data.get("party_level", "Tier 1 (Level 1)"),
            active_ruleset=camp_data.get("active_ruleset", "D&D 5e"),
            world_map_url=camp_data.get("world_map_url"),
            extracted_map_data=extracted_str,
            discord_speaker_mappings=camp_data.get("discord_speaker_mappings") or {},
            llm_provider=camp_data.get("llm_provider", "gemini") or "gemini",
            forge_state=camp_data.get("forge_state"),
            brainstorm_state=camp_data.get("brainstorm_state")
        )
        db.add(campaign)
        db.flush()

        # Import Major Campaign Info
        from db.models import MajorCampaignInfo
        for mi_data in payload.get("major_info_nodes", []):
            mi_node = MajorCampaignInfo(
                campaign_id=campaign.id,
                title=mi_data.get("title", "Untitled Info"),
                category=mi_data.get("category", "Setting"),
                content=mi_data.get("content", "")
            )
            db.add(mi_node)

        # Import Players
        for p_data in payload.get("players", []):
            player = Player(
                campaign_id=campaign.id,
                character_name=p_data.get("character_name"),
                race=p_data.get("race"),
                class_level=p_data.get("class_level"),
                subclasses=p_data.get("subclasses"),
                discord_handle=p_data.get("discord_handle"),
                gold=Decimal(str(p_data.get("gold", 0.0))),
                inventory=p_data.get("inventory", [])
            )
            db.add(player)

        # Import Companions
        for comp_data in payload.get("companions", []):
            companion = Companion(
                campaign_id=campaign.id,
                name=comp_data.get("name", "Companion"),
                stat_sheet=comp_data.get("stat_sheet", ""),
                is_major=bool(comp_data.get("is_major", False))
            )
            db.add(companion)

        # Import Entities
        for e_data in payload.get("entities", []):
            entity = Entity(
                campaign_id=campaign.id,
                name=e_data.get("name"),
                status=e_data.get("status"),
                stat_block=e_data.get("stat_block", {}),
                description=e_data.get("description", ""),
                hidden_secrets=e_data.get("hidden_secrets"),
                is_major=bool(e_data.get("is_major", False))
            )
            db.add(entity)

        # Import Story Nodes
        for sn_data in payload.get("story_nodes", []):
            node = StoryNode(
                campaign_id=campaign.id,
                name=sn_data.get("name"),
                region=sn_data.get("region"),
                status=sn_data.get("status"),
                description=sn_data.get("description"),
                active_threats=sn_data.get("active_threats", []),
                is_major=bool(sn_data.get("is_major", False))
            )
            db.add(node)

        # Import Session Logs
        for sl_data in payload.get("session_logs", []):
            log = SessionLog(
                campaign_id=campaign.id,
                session_number=sl_data.get("session_number"),
                generated_recap=sl_data.get("generated_recap"),
                detected_intent=sl_data.get("detected_intent", {})
            )
            db.add(log)

        # Import Agent Directives
        for d_data in payload.get("agent_directives", []):
            directive = AgentDirective(
                campaign_id=campaign.id,
                agent_name=d_data.get("agent_name"),
                system_prompt=d_data.get("system_prompt")
            )
            db.add(directive)

        # Import Directive Badges
        raw_badges = payload.get("directive_badges", [])
        if raw_badges:
            for b_data in raw_badges:
                b = DirectiveBadge(
                    id=uuid.uuid4(),
                    campaign_id=campaign.id,
                    agent_name=b_data.get("agent_name"),
                    category=b_data.get("category", "custom"),
                    title=b_data.get("title", "Untitled"),
                    system_tag=b_data.get("system_tag", "Universal"),
                    conflict_group=b_data.get("conflict_group"),
                    content=b_data.get("content", ""),
                    default_content=b_data.get("default_content"),
                    is_active=bool(b_data.get("is_active", False)),
                    sort_order=int(b_data.get("sort_order", 0))
                )
                db.add(b)
        else:
            seed_default_badges_for_campaign(str(campaign.id), db)

        # Import Rulebooks
        for rb_data in payload.get("rulebooks", []):
            rb = CampaignRulebook(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                title=rb_data.get("title", "Untitled Rulebook"),
                system=rb_data.get("system", "Universal"),
                content=rb_data.get("content", "")
            )
            db.add(rb)

        # Import Structured Rulebook Sections & Assets
        sections_by_book: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for idx, rs_data in enumerate(payload.get("rulebook_sections", [])):
            rb_title = rs_data.get("rulebook_title", "Untitled Rulebook")
            rb_sys = rs_data.get("system", "D&D 5.5e")
            rs = RulebookSection(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                rulebook_title=rb_title,
                system=rb_sys,
                chapter_title=rs_data.get("chapter_title", "General"),
                section_title=rs_data.get("section_title", "General"),
                content=rs_data.get("content", ""),
                content_html=rs_data.get("content_html"),
                order_index=rs_data.get("order_index", idx)
            )
            db.add(rs)
            sections_by_book.setdefault((rb_title, rb_sys), []).append({
                "chapter_title": rs.chapter_title,
                "section_title": rs.section_title,
                "content": rs.content
            })

        for ra_data in payload.get("rulebook_assets", []):
            if not ra_data.get("asset_hash") or not ra_data.get("local_path"):
                continue
            ra = RulebookAsset(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                rulebook_title=ra_data.get("rulebook_title", "Untitled Rulebook"),
                asset_hash=ra_data["asset_hash"],
                source_url=ra_data.get("source_url"),
                local_path=ra_data["local_path"],
                role=ra_data.get("role", "spot"),
                width=int(ra_data.get("width", 0) or 0),
                height=int(ra_data.get("height", 0) or 0),
                file_size_bytes=int(ra_data.get("file_size_bytes", 0) or 0),
                caption=ra_data.get("caption", ""),
                artist_credit=ra_data.get("artist_credit", "")
            )
            db.add(ra)

        # Import Prep Boards
        for pb_data in payload.get("prep_boards", []):
            try:
                pb_id = uuid.UUID(str(pb_data["id"])) if pb_data.get("id") else uuid.uuid4()
            except Exception:
                pb_id = uuid.uuid4()
            pb = SessionPrepBoard(
                id=pb_id,
                campaign_id=campaign.id,
                title=pb_data.get("title", "Saved Prep Board"),
                notes=pb_data.get("notes", ""),
                cards=pb_data.get("cards", []),
                compiled_one_pager=pb_data.get("compiled_one_pager", "")
            )
            db.add(pb)

        # Import VTT Assets
        for va_data in payload.get("vtt_assets", []):
            try:
                va_id = uuid.UUID(str(va_data["id"])) if va_data.get("id") else uuid.uuid4()
            except Exception:
                va_id = uuid.uuid4()
            va = VttAsset(
                id=va_id,
                campaign_id=campaign.id,
                name=va_data.get("name", "VTT Asset"),
                asset_type=va_data.get("asset_type", "map_object"),
                description=va_data.get("description", ""),
                image_url=va_data.get("image_url", ""),
                token_url=va_data.get("token_url", ""),
                local_image_url=va_data.get("local_image_url", ""),
                local_token_url=va_data.get("local_token_url", ""),
                cloud_image_url=va_data.get("cloud_image_url", ""),
                cloud_token_url=va_data.get("cloud_token_url", "")
            )
            db.add(va)

        # Import Battle Maps
        for bm_data in payload.get("battle_maps", []):
            try:
                bm_id = uuid.UUID(str(bm_data["id"])) if bm_data.get("id") else uuid.uuid4()
            except Exception:
                bm_id = uuid.uuid4()
            bm = BattleMap(
                id=bm_id,
                campaign_id=campaign.id,
                prep_card_id=bm_data.get("prep_card_id"),
                name=bm_data.get("name", "Untitled Battle Map"),
                grid_width=int(bm_data.get("grid_width", 32) or 32),
                grid_height=int(bm_data.get("grid_height", 32) or 32),
                grid_cell_size=int(bm_data.get("grid_cell_size", 70) or 70),
                art_style=bm_data.get("art_style", "inked_watercolor"),
                scene_prompt=bm_data.get("scene_prompt", ""),
                read_aloud_text=bm_data.get("read_aloud_text", ""),
                palette_tags=bm_data.get("palette_tags", {}),
                stamps_data=bm_data.get("stamps_data", []),
                layers_json=bm_data.get("layers_json", {}),
                sketch_data_url=bm_data.get("sketch_data_url", ""),
                image_url=bm_data.get("image_url", ""),
                thumbnail_url=bm_data.get("thumbnail_url", ""),
                batch_job_id=bm_data.get("batch_job_id", ""),
                batch_status=bm_data.get("batch_status", "none"),
                candidate_images=bm_data.get("candidate_images", [])
            )
            db.add(bm)

        db.commit()
        if sections_by_book:
            try:
                from services.rag_service import rag_service
                for (rb_title, rb_sys), sec_list in sections_by_book.items():
                    rag_service.ingest_rulebook_sections(sec_list, str(campaign.id), rb_title, rb_sys)
            except Exception as rag_ex:
                print(f"Notice indexing rulebook sections on campaign import: {rag_ex}")
        sync_campaign_to_disk(str(campaign.id), db)
        return {
            "success": True,
            "message": "Campaign successfully imported from save state.",
            "campaign_id": str(campaign.id),
            "campaign_name": campaign.name
        }

    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Import failed: {str(e)}"
        )

# --- Agent Interview Endpoint ---

@router.post("/{campaign_id}/agents/{agent_name}/interview", response_model=InterviewResponse)
def run_agent_interview(campaign_id: str, agent_name: str, db: Session = Depends(get_db)):
    """Runs a self-audit on the campaign state and directives to generate clarifying questions for the GM."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    # Retrieve campaign context data
    players = db.query(Player).filter_by(campaign_id=campaign_id).all()
    entities = db.query(Entity).filter_by(campaign_id=campaign_id).all()
    story_nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).all()
    directives = db.query(AgentDirective).filter_by(campaign_id=campaign_id).all()

    # Get system prompt for the requested agent
    directive = db.query(AgentDirective).filter_by(campaign_id=campaign_id, agent_name=agent_name).first()
    system_prompt = directive.system_prompt if directive else None

    campaign_context = {
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset,
        "players": players,
        "entities": entities,
        "story_nodes": story_nodes
    }

    # Initialize requested agent
    questions = []
    if agent_name == "gm_assistant":
        agent = GMAssistantAgent(system_prompt=system_prompt, api_key=resolve_campaign_api_key(campaign))
        questions = agent.generate_interview_questions(campaign_context)
    elif agent_name == "coordinator":
        # Coordinator has no specific interview questions, return generic
        questions = [
            "What session transcript parsing rules would you like me to refine?",
            "Are there custom formatting conventions for log inputs you prefer?"
        ]
    else:
        raise HTTPException(status_code=400, detail="Invalid agent name.")

    return {
        "agent_name": agent_name,
        "questions": questions
    }

class ApiKeyPayload(BaseModel):
    api_key: Optional[str] = None
    label: Optional[str] = None
    profile_id: Optional[str] = None
    clear: bool = False


class VaultApiKeyCreate(BaseModel):
    api_key: str
    label: Optional[str] = None


def _apply_campaign_key_selection(
    campaign: Campaign,
    db: Session,
    *,
    raw_key: Optional[str] = None,
    label: Optional[str] = None,
    profile_id: Optional[str] = None,
    clear: bool = False,
) -> Dict[str, Any]:
    """Attach a saved vault key, save & attach a new key, or disconnect a campaign cleanly."""
    if clear or (profile_id is None and raw_key is not None and not raw_key.strip()):
        campaign.gemini_api_key = None
    elif profile_id and profile_id.strip():
        pid = profile_id.strip()
        if not keychain_service.get_api_key_profile(pid) or not keychain_service.get_api_key_profile_secret(pid):
            raise HTTPException(status_code=404, detail="Selected vault API key profile was not found.")
        campaign.gemini_api_key = f"{VAULT_PREFIX}{pid}"
    elif raw_key and raw_key.strip():
        cleaned = raw_key.strip()
        if cleaned.startswith(VAULT_PREFIX):
            pid = cleaned[len(VAULT_PREFIX):].strip()
            if not keychain_service.get_api_key_profile(pid) or not keychain_service.get_api_key_profile_secret(pid):
                raise HTTPException(status_code=404, detail="Selected vault API key profile was not found.")
            campaign.gemini_api_key = f"{VAULT_PREFIX}{pid}"
        else:
            try:
                prof = keychain_service.save_api_key_profile(cleaned, label=label)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            campaign.gemini_api_key = f"{VAULT_PREFIX}{prof['id']}"
    else:
        raise HTTPException(status_code=400, detail="Provide an API key, select a saved vault profile, or set clear=true.")
    db.commit()
    return describe_campaign_api_key(campaign)


@router.get("/vault/api-keys")
def list_vault_api_keys():
    """List saved named API key profiles (labels and last-4 hints only; no raw secrets)."""
    return {
        "profiles": keychain_service.list_api_key_profiles(),
        "keychain_available": keychain_service.is_available(),
    }


@router.post("/vault/api-keys")
def create_vault_api_key(payload: VaultApiKeyCreate):
    """Save a labeled Gemini API key profile into the OS Keyring vault."""
    try:
        profile = keychain_service.save_api_key_profile(payload.api_key, label=payload.label)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "success": True,
        "profile": profile,
        "profiles": keychain_service.list_api_key_profiles(),
    }


@router.delete("/vault/api-keys/{profile_id}")
def delete_vault_api_key(profile_id: str, db: Session = Depends(get_db)):
    """Delete a saved API key profile from OS Keyring and unlink any referencing campaigns."""
    deleted = keychain_service.delete_api_key_profile(profile_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved API key profile not found.")
    vault_ref = f"{VAULT_PREFIX}{profile_id.strip()}"
    referencing = db.query(Campaign).filter(Campaign.gemini_api_key == vault_ref).all()
    unlinked_count = 0
    for camp in referencing:
        camp.gemini_api_key = None
        unlinked_count += 1
    db.commit()
    for camp in referencing:
        try:
            sync_campaign_to_disk(str(camp.id), db)
        except Exception as e:
            print(f"Disk sync error after unlinking vault key for {camp.id}: {e}")
    return {
        "success": True,
        "unlinked_campaigns": unlinked_count,
        "profiles": keychain_service.list_api_key_profiles(),
    }


@router.get("/{campaign_id}/settings/status")
def get_settings_status(campaign_id: str, db: Session = Depends(get_db)):
    """Checks explicit per-campaign Gemini API key status and available OS Keyring vault profiles."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    info = describe_campaign_api_key(campaign)
    return {
        "api_key_configured": info["configured"],
        "mode": info["mode"],
        "active_profile_id": info["profile_id"],
        "active_label": info["label"],
        "active_hint": info["hint"],
        "vault_profiles": keychain_service.list_api_key_profiles(),
    }


@router.post("/{campaign_id}/settings/api_key")
def update_api_key(campaign_id: str, payload: ApiKeyPayload, db: Session = Depends(get_db)):
    """Updates, attaches, or clears the active Gemini API key for a single campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    info = _apply_campaign_key_selection(
        campaign,
        db,
        raw_key=payload.api_key,
        label=payload.label,
        profile_id=payload.profile_id,
        clear=payload.clear,
    )
    try:
        sync_campaign_to_disk(str(campaign.id), db)
    except Exception as e:
        print(f"Disk sync error after API key update: {e}")

    msg = (
        "Campaign disconnected from API key (Offline mode)."
        if not info["configured"]
        else f"Attached vault key '{info['label']}' ({info['hint']}) to campaign."
    )
    return {
        "success": True,
        "message": msg,
        "status": info,
        "vault_profiles": keychain_service.list_api_key_profiles(),
    }


class CloudStoragePayload(BaseModel):
    enabled: bool = False
    provider: str = "s3"
    bucket_name: Optional[str] = ""
    region: Optional[str] = "us-east-1"
    region_name: Optional[str] = None
    endpoint_url: Optional[str] = ""
    public_base_url: Optional[str] = ""
    auth_mode: str = "env"
    access_key_id: Optional[str] = ""
    secret_access_key: Optional[str] = ""
    paths: Optional[Dict[str, str]] = None
    folder_paths: Optional[Dict[str, str]] = None
    auto_upload_on_save: Optional[bool] = False

@router.get("/{campaign_id}/cloud-storage")
def get_campaign_cloud_storage(campaign_id: str, db: Session = Depends(get_db)):
    """Retrieves the cloud storage configuration for a campaign, masking sensitive credentials."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    cfg = dict(campaign.cloud_storage_config or {})
    
    from config import settings
    from services.keychain import keychain_service
    has_env_credentials = bool(keychain_service.get_secret("AWS_ACCESS_KEY_ID") and keychain_service.get_secret("AWS_SECRET_ACCESS_KEY")) or bool(settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY)
    
    custom_secret = keychain_service.get_secret("secret_access_key", namespace=f"AntiGravityDND_custom_{campaign.id}")
    has_custom_secret = bool(custom_secret or cfg.get("secret_access_key"))

    safe_cfg = dict(cfg)
    if has_custom_secret:
        safe_cfg["secret_access_key"] = "********"

    # Ensure folder_paths is populated if paths exists or vice versa
    raw_paths = safe_cfg.get("paths") or safe_cfg.get("folder_paths") or {}
    safe_cfg["paths"] = raw_paths
    safe_cfg["folder_paths"] = raw_paths

    return {
        "config": safe_cfg,
        "has_env_credentials": has_env_credentials,
        "has_custom_secret": has_custom_secret,
        "env_bucket_fallback": settings.S3_BUCKET_NAME or "",
        "env_region_fallback": settings.AWS_REGION or "us-east-1"
    }

@router.post("/{campaign_id}/cloud-storage")
def update_campaign_cloud_storage(campaign_id: str, payload: CloudStoragePayload, db: Session = Depends(get_db)):
    """Saves cloud storage configuration for the campaign and syncs to disk."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    from services.keychain import keychain_service
    existing_cfg = dict(campaign.cloud_storage_config or {})
    new_cfg = payload.dict()

    # Normalize region
    resolved_region = new_cfg.get("region") or new_cfg.get("region_name") or "us-east-1"
    new_cfg["region"] = resolved_region
    new_cfg["region_name"] = resolved_region

    # Normalize custom folder paths
    raw_folders = new_cfg.get("folder_paths") or new_cfg.get("paths") or {}
    clean_folders = {}
    for k, v in raw_folders.items():
        if isinstance(v, str):
            clean_val = v.strip().lstrip("/\\")
            if clean_val and not clean_val.endswith("/"):
                clean_val += "/"
            clean_folders[k] = clean_val
        else:
            clean_folders[k] = v

    # Canonicalize token_art <-> creature_tokens
    if "token_art" in clean_folders and "creature_tokens" not in clean_folders:
        clean_folders["creature_tokens"] = clean_folders["token_art"]
    elif "creature_tokens" in clean_folders and "token_art" not in clean_folders:
        clean_folders["token_art"] = clean_folders["creature_tokens"]

    new_cfg["paths"] = clean_folders
    new_cfg["folder_paths"] = clean_folders

    if new_cfg.get("auth_mode") == "custom":
        raw_secret = new_cfg.get("secret_access_key", "").strip()
        if raw_secret and raw_secret != "********":
            # Save sensitive secret directly to native OS Keyring (encrypted at rest)
            keychain_service.set_secret("secret_access_key", raw_secret, namespace=f"AntiGravityDND_custom_{campaign.id}")
        # Scrub secret from SQLite and campaign JSON save files
        new_cfg["secret_access_key"] = ""
    else: # auth_mode == "env"
        # Purge any campaign-specific custom secret from OS Keyring
        keychain_service.delete_secret("secret_access_key", namespace=f"AntiGravityDND_custom_{campaign.id}")
        new_cfg["access_key_id"] = ""
        new_cfg["secret_access_key"] = ""

    campaign.cloud_storage_config = new_cfg
    db.commit()
    db.refresh(campaign)

    sync_campaign_to_disk(str(campaign.id), db)

    return {
        "success": True,
        "message": "Cloud storage configuration saved successfully.",
        "config": _sanitize_cloud_storage_config(new_cfg)
    }

@router.post("/{campaign_id}/cloud-storage/test")
def test_campaign_cloud_storage(campaign_id: str, payload: Optional[CloudStoragePayload] = None, db: Session = Depends(get_db)):
    """Tests connection, read, and write permissions for the specified or saved cloud storage configuration."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    from services.storage import create_storage_provider_from_config
    from services.keychain import keychain_service

    if payload:
        cfg = payload.dict()
        if cfg.get("secret_access_key") == "********":
            custom_secret = keychain_service.get_secret("secret_access_key", namespace=f"AntiGravityDND_custom_{campaign.id}")
            existing = dict(campaign.cloud_storage_config or {})
            cfg["secret_access_key"] = custom_secret or existing.get("secret_access_key", "")
    else:
        cfg = dict(campaign.cloud_storage_config or {})
        custom_secret = keychain_service.get_secret("secret_access_key", namespace=f"AntiGravityDND_custom_{campaign.id}")
        if custom_secret:
            cfg["secret_access_key"] = custom_secret

    test_cfg = dict(cfg)
    if test_cfg.get("provider") and test_cfg.get("provider") != "local":
        test_cfg["enabled"] = True

    provider = create_storage_provider_from_config(test_cfg, campaign_id=str(campaign.id))
    result = provider.test_connection()
    return result

# --- Session Logs Management Endpoints ---

class SessionLogResponse(BaseModel):
    session_number: str
    generated_recap: str
    detected_intent: Optional[Dict[str, Any]] = None

class SessionLogUpdate(BaseModel):
    session_number: Optional[str] = None
    generated_recap: Optional[str] = None
    chosen_title: Optional[str] = None

@router.get("/{campaign_id}/sessions", response_model=List[SessionLogResponse])
def get_campaign_sessions(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches all session logs for a specific campaign, sorted chronologically."""
    logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).all()
    
    def get_sort_key(log_item):
        try:
            num_str = log_item.session_number.split("-")[0].split(",")[0].strip()
            return int(num_str)
        except ValueError:
            return 9999
            
    logs.sort(key=get_sort_key)
    
    return [
        SessionLogResponse(
            session_number=l.session_number,
            generated_recap=l.generated_recap,
            detected_intent=l.detected_intent
        )
        for l in logs
    ]

@router.get("/{campaign_id}/sessions/{session_num}", response_model=SessionLogResponse)
def get_campaign_session_detail(campaign_id: str, session_num: str, db: Session = Depends(get_db)):
    """Fetches details for a single session log."""
    log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=session_num).first()
    if not log:
        raise HTTPException(status_code=404, detail=f"Session log {session_num} not found.")
    return SessionLogResponse(
        session_number=log.session_number,
        generated_recap=log.generated_recap,
        detected_intent=log.detected_intent
    )

@router.put("/{campaign_id}/sessions/{session_num}")
def update_campaign_session(campaign_id: str, session_num: str, payload: SessionLogUpdate, db: Session = Depends(get_db)):
    """Updates a session log's recap, chosen title, and/or session number."""
    from sqlalchemy.orm.attributes import flag_modified

    log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=session_num).first()
    if not log:
        raise HTTPException(status_code=404, detail=f"Session log {session_num} not found.")
        
    if payload.generated_recap is not None:
        log.generated_recap = payload.generated_recap

    if payload.chosen_title is not None and payload.chosen_title.strip():
        intent = dict(log.detected_intent or {})
        intent["chosen_title"] = payload.chosen_title.strip()
        log.detected_intent = intent
        flag_modified(log, "detected_intent")
        
    if payload.session_number is not None and payload.session_number != log.session_number:
        exists = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=payload.session_number).first()
        if exists:
            raise HTTPException(status_code=400, detail=f"Session number {payload.session_number} already exists.")
        log.session_number = payload.session_number
        
    db.commit()
    
    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk in update_campaign_session: {e}")
    return {"success": True, "message": "Session log updated successfully."}

class ApplyLoreProposalsRequest(BaseModel):
    session_number: str
    approved_updates: List[Dict[str, Any]] = []
    approved_discoveries: List[Dict[str, Any]] = []
    dismiss_all: Optional[bool] = False

@router.get("/{campaign_id}/pending-lore")
def get_pending_lore_proposals(campaign_id: str, db: Session = Depends(get_db)):
    """Returns all pending lore proposals staged across session logs."""
    logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).all()
    proposals = []
    for l in logs:
        if l.detected_intent and "pending_lore_updates" in l.detected_intent:
            p_data = l.detected_intent["pending_lore_updates"]
            if p_data.get("status_updates") or p_data.get("new_discoveries"):
                proposals.append({
                    "session_number": l.session_number,
                    "proposals": p_data
                })
    return {"pending": proposals}

class RegenerateSessionRecapRequest(BaseModel):
    recap_directive: Optional[str] = None
    title_directive: Optional[str] = None

@router.post("/{campaign_id}/sessions/{session_number}/regenerate-recap")
def regenerate_session_recap_endpoint(
    campaign_id: str,
    session_number: str,
    payload: Optional[RegenerateSessionRecapRequest] = None,
    db: Session = Depends(get_db)
):
    """Regenerates a session's narrative recap and title options from its saved raw transcript (or existing recap text) under current active Loremaster directives."""
    from sqlalchemy.orm.attributes import flag_modified
    from agents.gm_assistant import GMAssistantAgent
    from routes.chat import compile_campaign_memory

    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=str(session_number)).first()
    if not log:
        raise HTTPException(status_code=404, detail=f"Session {session_number} log not found.")

    intent = dict(log.detected_intent or {})
    raw_transcript = (intent.get("raw_transcript") or "").strip()
    used_raw_transcript = bool(raw_transcript)

    if used_raw_transcript:
        campaign_context = compile_campaign_memory(str(campaign_id), db, agent_name="loremaster", user_prompt="")
        # Strip the target session's own prior recap from background context so it cannot contaminate fresh transcript distillation
        campaign_context = re.sub(
            rf"\[Session\s+{re.escape(str(log.session_number))}\]:.*?(?=\n\[Session\s+|\n=== LAYER 3:|\Z)",
            "",
            campaign_context,
            flags=re.DOTALL | re.IGNORECASE
        )
        source_text = (
            f"--- BACKGROUND CAMPAIGN LORE & ENTITY REFERENCE (FOR CANONICAL NAME/SPELLING & CONTINUITY ONLY — DO NOT IMITATE HISTORICAL RECAP LENGTHS) ---\n"
            f"{campaign_context}\n\n"
            f"--- SESSION TRANSCRIPT ---\n"
            f"{raw_transcript}"
        )
    else:
        source_text = (log.generated_recap or "").strip()
        if not source_text:
            raise HTTPException(status_code=400, detail="Session log has neither a saved raw transcript nor existing recap text.")

    try:
        lore_info = compile_agent_system_prompt(str(campaign_id), "loremaster", db)
        sys_prompt = lore_info.get("compiled_prompt")
    except Exception:
        directive_entry = db.query(AgentDirective).filter_by(campaign_id=campaign_id, agent_name="loremaster").first()
        sys_prompt = directive_entry.system_prompt if directive_entry else None

    saved_tone_entry = db.query(AgentDirective).filter_by(campaign_id=campaign_id, agent_name="recap_tone_directive").first()
    saved_tone_dir = (saved_tone_entry.system_prompt or "").strip() if saved_tone_entry else ""
    explicit_r_dir = payload.recap_directive.strip() if (payload and payload.recap_directive and payload.recap_directive.strip()) else ""

    r_dir = (
        explicit_r_dir
        or saved_tone_dir
        or intent.get("recap_directive")
        or "Theatrical narrative continuity focusing on dramatic weight with zero mechanics, and 10 strong titles capturing pivotal events."
    )
    t_dir = payload.title_directive.strip() if payload and payload.title_directive and payload.title_directive.strip() else None

    loremaster = GMAssistantAgent(system_prompt=sys_prompt, api_key=resolve_campaign_api_key(campaign))
    has_separate_title = bool(t_dir and r_dir and t_dir != r_dir)
    narrative_data = loremaster.generate_narrative_recap(
        transcript_text=source_text,
        title_directive=t_dir if has_separate_title else None,
        recap_directive=r_dir,
        directive=r_dir
    )

    new_body = (narrative_data.get("recap") or "").strip()
    if not new_body:
        raise HTTPException(status_code=500, detail="Loremaster returned an empty recap.")

    suggested_titles = narrative_data.get("suggested_titles") or intent.get("suggested_titles") or []
    active_title = (intent.get("chosen_title") or "").strip()
    if not active_title and suggested_titles:
        active_title = suggested_titles[0].strip()

    if active_title and not new_body.lower().startswith(f"session {log.session_number}".lower()):
        final_recap = f"Session {log.session_number}: {active_title}\n\n{new_body}"
    else:
        final_recap = new_body

    log.generated_recap = final_recap
    intent["suggested_titles"] = suggested_titles
    if active_title:
        intent["chosen_title"] = active_title
    intent["recap_directive"] = r_dir
    intent["dramatic_arc_beats"] = narrative_data.get("dramatic_arc_beats", [])
    intent["omitted_minor_filler"] = narrative_data.get("omitted_minor_filler", [])
    log.detected_intent = intent
    flag_modified(log, "detected_intent")
    db.commit()

    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk in regenerate_session_recap_endpoint: {e}")

    return {
        "success": True,
        "session_number": str(log.session_number),
        "recap": final_recap,
        "generated_recap": final_recap,
        "body_word_count": len(new_body.split()),
        "total_word_count": len(final_recap.split()),
        "suggested_titles": suggested_titles,
        "chosen_title": active_title,
        "used_raw_transcript": used_raw_transcript,
        "dramatic_arc_beats": narrative_data.get("dramatic_arc_beats", [])
    }

@router.post("/{campaign_id}/sessions/{session_number}/rescan-lore")
def rescan_session_lore_proposals(campaign_id: str, session_number: str, db: Session = Depends(get_db)):
    """Re-runs full-transcript + recap lore reconciliation for a specific session log."""
    log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=str(session_number)).first()
    if not log:
        raise HTTPException(status_code=404, detail="Session log not found.")
    from services.lore_reconciler import analyze_recap_for_lore_updates
    res = analyze_recap_for_lore_updates(campaign_id, str(log.session_number), log.generated_recap or "", db)
    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk in rescan_session_lore_proposals: {e}")
    return {"success": True, "proposals": res}

@router.post("/{campaign_id}/apply-lore-proposals")
def apply_campaign_lore_proposals(campaign_id: str, payload: ApplyLoreProposalsRequest, db: Session = Depends(get_db)):
    """Applies GM-approved lore proposals to database records with chronological history."""
    from services.lore_reconciler import apply_lore_proposals
    res = apply_lore_proposals(
        campaign_id=campaign_id,
        session_number=payload.session_number,
        approved_updates=payload.approved_updates,
        approved_discoveries=payload.approved_discoveries,
        db=db,
        dismiss_all=bool(payload.dismiss_all)
    )
    return res

def execute_memory_proposal_application(proposal: PendingMemoryProposal, db: Session) -> Dict[str, Any]:
    """Applies a single PendingMemoryProposal directly to the corresponding database model and marks it approved."""
    if proposal.status != "pending":
        return {"success": False, "message": f"Proposal for '{proposal.target_name}' is already {proposal.status}."}

    sec = (proposal.target_section or "").lower().strip()
    act = (proposal.action or "").lower().strip()
    name = proposal.target_name.strip()
    content = proposal.proposed_content.strip() if proposal.proposed_content else ""

    # 1. Major Campaign Information
    if "major" in sec or "core" in sec:
        node = None
        if proposal.target_id:
            node = db.query(MajorCampaignInfo).filter_by(id=proposal.target_id).first()
        if not node:
            node = db.query(MajorCampaignInfo).filter(
                MajorCampaignInfo.campaign_id == proposal.campaign_id,
                MajorCampaignInfo.title.ilike(name)
            ).first()

        if act in ["create", "update"]:
            if not node:
                node = MajorCampaignInfo(
                    id=uuid.uuid4(),
                    campaign_id=proposal.campaign_id,
                    title=name,
                    category="Key Lore",
                    content=content
                )
                db.add(node)
            else:
                node.content = content
                if name:
                    node.title = name
        elif act == "delete" and node:
            db.delete(node)

    # 2. NPCs & Monsters
    elif "npc" in sec or "monster" in sec or "bestiary" in sec:
        entity = None
        if proposal.target_id:
            entity = db.query(Entity).filter_by(id=proposal.target_id).first()
        if not entity:
            entity = db.query(Entity).filter(
                Entity.campaign_id == proposal.campaign_id,
                Entity.name.ilike(f"%{name}%")
            ).first()

        if act == "create":
            if not entity:
                is_secret = content.strip().lower().startswith("[secret]") or content.strip().lower().startswith("[gm secret]")
                entity = Entity(
                    id=uuid.uuid4(),
                    campaign_id=proposal.campaign_id,
                    name=name,
                    status="Active",
                    description="" if is_secret else content,
                    hidden_secrets=content if is_secret else ""
                )
                db.add(entity)
            else:
                if content.strip().lower().startswith("[secret]") or content.strip().lower().startswith("[gm secret]"):
                    entity.hidden_secrets = content
                else:
                    entity.description = content
        elif act == "status_change":
            if entity:
                entity.status = content
                if proposal.summary:
                    existing_sec = entity.hidden_secrets or ""
                    entity.hidden_secrets = f"{existing_sec}\n- [Update]: {proposal.summary}".strip()
        elif act == "update":
            if entity:
                if content.strip().lower().startswith("[secret]") or content.strip().lower().startswith("[gm secret]"):
                    entity.hidden_secrets = content
                else:
                    entity.description = content
        elif act == "delete" and entity:
            db.delete(entity)

    # 3. Campaign Locations
    elif "location" in sec or "poi" in sec:
        loc = None
        if proposal.target_id:
            loc = db.query(StoryNode).filter_by(id=proposal.target_id).first()
        if not loc:
            loc = db.query(StoryNode).filter(
                StoryNode.campaign_id == proposal.campaign_id,
                StoryNode.region != "Party Assets",
                StoryNode.name.ilike(f"%{name}%")
            ).first()

        if act in ["create", "update"]:
            if not loc:
                loc = StoryNode(
                    id=str(uuid.uuid4()),
                    campaign_id=proposal.campaign_id,
                    name=name,
                    region="Campaign Region",
                    status="Active",
                    description=content
                )
                db.add(loc)
            else:
                loc.description = content
        elif act == "status_change":
            if loc:
                loc.status = content
        elif act == "delete" and loc:
            db.delete(loc)

    # 4. Party Assets & Notable Loot
    elif "asset" in sec or "loot" in sec or "item" in sec or "stash" in sec:
        if "gold" in name.lower() or "gold" in sec:
            char_name = re.sub(r'\bgold\b', '', name, flags=re.IGNORECASE).strip()
            player = db.query(Player).filter(
                Player.campaign_id == proposal.campaign_id,
                Player.character_name.ilike(f"%{char_name}%")
            ).first() if char_name else None
            if player:
                num_match = re.search(r'(\d+(?:\.\d+)?)', content)
                if num_match:
                    player.gold = Decimal(num_match.group(1))
            asset = None
        else:
            asset = None
            if proposal.target_id:
                asset = db.query(StoryNode).filter_by(id=proposal.target_id).first()
            if not asset:
                asset = db.query(StoryNode).filter(
                    StoryNode.campaign_id == proposal.campaign_id,
                    StoryNode.region == "Party Assets",
                    StoryNode.name.ilike(f"%{name}%")
                ).first()

            if act in ["create", "update"]:
                if not asset:
                    asset = StoryNode(
                        id=str(uuid.uuid4()),
                        campaign_id=proposal.campaign_id,
                        name=name,
                        region="Party Assets",
                        status="In Possession",
                        description=content
                    )
                    db.add(asset)
                else:
                    asset.description = content
            elif act == "status_change":
                if asset:
                    asset.status = content
            elif act == "delete" and asset:
                db.delete(asset)

    # 5. Session Recaps
    elif "recap" in sec or "session" in sec:
        from sqlalchemy.orm.attributes import flag_modified
        num_match = re.search(r'\d+', name)
        s_num = num_match.group() if num_match else name
        log = None
        if proposal.target_id:
            log = db.query(SessionLog).filter_by(id=proposal.target_id, campaign_id=proposal.campaign_id).first()
        if not log:
            log = db.query(SessionLog).filter_by(campaign_id=proposal.campaign_id, session_number=str(s_num)).first()
        if act == "delete" and log:
            db.delete(log)
        else:
            extracted_title = None
            if content:
                first_line = content.strip().splitlines()[0].strip() if content.strip().splitlines() else ""
                header_match = re.match(r"^#*\s*Session\s*\d+\s*[:\-]\s*(.+)$", first_line, flags=re.IGNORECASE)
                if header_match and header_match.group(1).strip():
                    extracted_title = header_match.group(1).strip()
            if not log:
                intent = {"chosen_title": extracted_title} if extracted_title else {}
                log = SessionLog(
                    id=str(uuid.uuid4()),
                    campaign_id=proposal.campaign_id,
                    session_number=str(s_num),
                    generated_recap=content,
                    detected_intent=intent
                )
                db.add(log)
            else:
                log.generated_recap = content
                if extracted_title:
                    intent = dict(log.detected_intent or {})
                    intent["chosen_title"] = extracted_title
                    log.detected_intent = intent
                    flag_modified(log, "detected_intent")

    # 6. Player Characters & Companions
    elif "player" in sec or "character" in sec or "companion" in sec:
        player = db.query(Player).filter(
            Player.campaign_id == proposal.campaign_id,
            Player.character_name.ilike(name.strip())
        ).first()
        if act == "delete" and player:
            db.delete(player)
        elif act in ["create", "update"]:
            if not player:
                player = Player(
                    id=uuid.uuid4(),
                    campaign_id=proposal.campaign_id,
                    character_name=name.strip(),
                    class_level=content.strip() or "Adventurer",
                    gold=Decimal("0.00"),
                    inventory=[]
                )
                db.add(player)
            else:
                if content:
                    player.class_level = content.strip()

    proposal.status = "approved"
    db.commit()

    try:
        sync_campaign_to_disk(proposal.campaign_id, db)
    except Exception as e:
        print(f"Disk sync error in execute_memory_proposal_application: {e}")

    return {
        "success": True,
        "message": f"Successfully applied update for '{proposal.target_name}' to {proposal.target_section}!",
        "proposal_id": str(proposal.id)
    }

@router.get("/{campaign_id}/memory-proposals/pending")
def get_pending_chat_memory_proposals(campaign_id: str, db: Session = Depends(get_db)):
    """Returns all pending chat memory proposals for a campaign."""
    proposals = db.query(PendingMemoryProposal).filter_by(
        campaign_id=campaign_id,
        status="pending"
    ).order_by(PendingMemoryProposal.created_at.asc()).all()
    return {
        "proposals": [
            {
                "id": str(p.id),
                "chat_message_id": str(p.chat_message_id) if p.chat_message_id else None,
                "target_section": p.target_section,
                "target_name": p.target_name,
                "action": p.action,
                "proposed_content": p.proposed_content,
                "summary": p.summary,
                "status": p.status,
                "created_at": p.created_at.isoformat() if p.created_at else None
            }
            for p in proposals
        ]
    }

@router.post("/{campaign_id}/memory-proposals/{proposal_id}/apply")
def apply_single_memory_proposal(campaign_id: str, proposal_id: str, db: Session = Depends(get_db)):
    """Applies a single pending memory proposal to the database and syncs to disk."""
    proposal = db.query(PendingMemoryProposal).filter_by(
        id=proposal_id,
        campaign_id=campaign_id
    ).first()
    if not proposal:
        raise HTTPException(status_code=404, detail="Memory proposal not found.")

    res = execute_memory_proposal_application(proposal, db)
    return res

@router.post("/{campaign_id}/memory-proposals/{proposal_id}/reject")
def reject_single_memory_proposal(campaign_id: str, proposal_id: str, db: Session = Depends(get_db)):
    """Rejects a single pending memory proposal without touching the database records."""
    proposal = db.query(PendingMemoryProposal).filter_by(
        id=proposal_id,
        campaign_id=campaign_id
    ).first()
    if not proposal:
        raise HTTPException(status_code=404, detail="Memory proposal not found.")

    proposal.status = "rejected"
    db.commit()
    return {"success": True, "message": f"Declined memory update for '{proposal.target_name}'."}

@router.post("/{campaign_id}/memory-proposals/message/{message_id}/apply-all")
def apply_all_message_memory_proposals(campaign_id: str, message_id: str, db: Session = Depends(get_db)):
    """Applies all pending memory proposals associated with a specific chat message."""
    proposals = db.query(PendingMemoryProposal).filter_by(
        campaign_id=campaign_id,
        chat_message_id=message_id,
        status="pending"
    ).all()
    if not proposals:
        return {"success": True, "applied_count": 0, "message": "No pending proposals for this message."}

    applied = 0
    for p in proposals:
        res = execute_memory_proposal_application(p, db)
        if res.get("success"):
            applied += 1

    return {"success": True, "applied_count": applied, "message": f"Successfully applied {applied} memory updates!"}


@router.delete("/{campaign_id}/sessions/{session_num}")
def delete_campaign_session(campaign_id: str, session_num: str, db: Session = Depends(get_db)):
    """Deletes a session log."""
    log = db.query(SessionLog).filter_by(campaign_id=campaign_id, session_number=session_num).first()
    if not log:
        raise HTTPException(status_code=404, detail=f"Session log {session_num} not found.")
        
    db.delete(log)
    db.commit()
    
    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk in delete_campaign_session: {e}")
        
    return {"success": True, "message": "Session log deleted successfully."}

# --- World Map Upload Endpoint ---
from fastapi import UploadFile, File

@router.post("/{campaign_id}/world-map")
async def upload_world_map_endpoint(campaign_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Uploads and saves a campaign world map image."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    from services.app_paths import get_app_paths
    maps_upload_dir = os.path.join(get_app_paths().uploads_dir, "maps")
    os.makedirs(maps_upload_dir, exist_ok=True)

    ext = os.path.splitext(file.filename)[1] or ".png"
    safe_filename = f"world_map_{campaign_id}_{int(time.time())}{ext}"
    target_filepath = os.path.join(maps_upload_dir, safe_filename)

    content = await file.read()
    with open(target_filepath, "wb") as f:
        f.write(content)

    map_url = f"/static/uploads/maps/{safe_filename}"
    campaign.world_map_url = map_url

    # Run Gemini Vision OCR to extract text labels, place names, and landmarks
    extracted_data = {}
    api_key = resolve_campaign_api_key(campaign)
    if api_key:
        try:
            from google import genai
            from PIL import Image
            from services.model_registry import create_genai_client, model_registry

            client = create_genai_client(api_key, timeout_ms=60_000, max_attempts=2)
            img = Image.open(target_filepath)

            # Fetch known lore to assist OCR
            story_nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).all()
            session_logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).all()

            known_locations = [node.name for node in story_nodes if node.name]
            known_regions = [node.region for node in story_nodes if node.region]
            recent_lore = "\n".join([l.generated_recap for l in session_logs if l.generated_recap])

            context_str = f"KNOWN LOCATIONS: {', '.join(known_locations)}\nKNOWN REGIONS: {', '.join(known_regions)}\nRECENT LORE: {recent_lore}"

            prompt = (
                "Examine this fantasy world map image. Extract all readable text labels and place names.\n"
                "CRITICAL INSTRUCTION: You have access to the campaign's known lore below. Cross-reference any blurry, stylized, or hard-to-read text on the map with the Known Locations and Recent Lore to ensure spelling is perfectly accurate to the campaign context.\n\n"
                f"{context_str}\n\n"
                "Return a valid JSON object with keys:\n"
                "- 'regions_and_territories': list of region/kingdom names\n"
                "- 'cities_and_settlements': list of town/city names\n"
                "- 'geographical_features': list of mountains, seas, rivers, forests\n"
                "- 'landmarks_and_poi': list of points of interest, ruins, towers\n"
                "- 'map_notes': 1-2 sentence summary of overall map layout and style."
            )
            response, _ = model_registry.call_with_model_fallback(
                "text_primary",
                lambda mid: client.models.generate_content(model=mid, contents=[prompt, img]),
                client=client,
            )
            txt = (response.text or "").strip()
            match = re.search(r"\{.*\}", txt, re.DOTALL)
            if match:
                txt = match.group(0)
            extracted_data = json.loads(txt)
            campaign.extracted_map_data = json.dumps(extracted_data)
            print(f"[WorldMapVision] Extracted map data: {json.dumps(extracted_data, indent=2)}")
        except Exception as ex:
            import traceback
            print(f"[WorldMapVision] Vision extraction note: {ex}")
            traceback.print_exc()

    db.commit()
    db.refresh(campaign)

    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as ex:
        print(f"Failed to sync campaign disk after map upload: {ex}")

    return {
        "success": True, 
        "world_map_url": map_url, 
        "extracted_map_data": extracted_data,
        "message": "World Map uploaded and scanned successfully!"
    }

class MapDataUpdatePayload(BaseModel):
    extracted_map_data: Dict[str, Any]

@router.put("/{campaign_id}/world-map-data")
def update_world_map_data_endpoint(campaign_id: str, payload: MapDataUpdatePayload, db: Session = Depends(get_db)):
    """Updates extracted map place names/landmarks JSON and syncs changes to disk."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    campaign.extracted_map_data = json.dumps(payload.extracted_map_data)
    db.commit()
    db.refresh(campaign)
    
    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as ex:
        print(f"Failed to sync campaign disk after map data edit: {ex}")
        
    return {
        "success": True,
        "extracted_map_data": payload.extracted_map_data,
        "message": "Campaign map data updated successfully!"
    }

@router.post("/{campaign_id}/regenerate-map-notes")
def regenerate_map_notes_endpoint(campaign_id: str, db: Session = Depends(get_db)):
    """Synthesizes a cohesive 2-3 sentence map_notes description based on verified place names and session recaps."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    map_data = {}
    if campaign.extracted_map_data:
        try:
            map_data = json.loads(campaign.extracted_map_data)
        except Exception:
            map_data = {}
            
    session_logs = db.query(SessionLog).filter_by(campaign_id=campaign_id).all()
    recaps = [l.generated_recap for l in session_logs if l.generated_recap]
    recent_recap_text = "\n".join(recaps[-3:]) if recaps else "No recorded session logs yet."
    
    api_key = resolve_campaign_api_key(campaign)
    synthesized_notes = "A fantasy world map featuring diverse settlements, geographical landmarks, and regional territories."
    
    if api_key:
        try:
            from google import genai
            from services.model_registry import create_genai_client, model_registry

            client = create_genai_client(api_key, timeout_ms=60_000, max_attempts=2)
            prompt = (
                f"You are the gm_assistant Agent for the campaign '{campaign.name}'.\n"
                f"Given these verified map features:\n{json.dumps(map_data, indent=2)}\n\n"
                f"And recent campaign session recaps:\n{recent_recap_text}\n\n"
                "Synthesize a concise, evocative 2-3 sentence overview for the 'map_notes' field summarizing the campaign world layout, major regions, and narrative tone. Do NOT include markdown code blocks or quotes."
            )
            response, _ = model_registry.call_with_model_fallback(
                "text_primary",
                lambda mid: client.models.generate_content(model=mid, contents=prompt),
                client=client,
            )
            synthesized_notes = (response.text or "").strip() or synthesized_notes
        except Exception as ex:
            print(f"[RegenerateMapNotes] Error: {ex}")
            
    map_data["map_notes"] = synthesized_notes
    campaign.extracted_map_data = json.dumps(map_data)
    db.commit()
    db.refresh(campaign)
    
    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as ex:
        print(f"Failed to sync campaign disk after map notes regeneration: {ex}")
        
    return {
        "success": True,
        "extracted_map_data": map_data,
        "message": "Map notes synthesized successfully!"
    }

from fastapi import UploadFile, File
import shutil
from services.rag_service import rag_service

@router.post("/{campaign_id}/upload-ruleset")
async def upload_ruleset(campaign_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    campaign = db.query(Campaign).filter(Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    # Save uploaded file temporarily inside sanitized uploads root
    from services.app_paths import get_app_paths, is_path_within_root, sanitize_upload_filename
    upload_dir = get_app_paths().uploads_dir
    os.makedirs(upload_dir, exist_ok=True)
    clean_name = sanitize_upload_filename(file.filename, "ruleset.pdf")
    file_path = os.path.abspath(os.path.join(upload_dir, f"{int(time.time())}_{clean_name}"))
    if not is_path_within_root(file_path, upload_dir):
        raise HTTPException(status_code=400, detail="Invalid upload filename.")
    
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
        
    # Process PDF with RAG Service
    try:
        chunks_added = rag_service.ingest_pdf(file_path, campaign_id)
        return {"success": True, "message": f"PDF Processed. {chunks_added} searchable rule chunks added."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# CAMPAIGN ONBOARDING & MID-CAMPAIGN CATCH-UP WIZARD ENDPOINTS
# ============================================================================

from config import settings
from services.lore_reconciler import (
    batch_extract_campaign_memory,
    seed_world_starter_entities,
    extract_document_lore_entities,
    merge_extracted_entities,
)
from services.doc_parser import extract_text_from_bytes, parse_roster_text


class ProviderStatusResponse(BaseModel):
    gemini_configured: bool
    gemini_source: str
    openai_configured: bool
    ollama_configured: bool
    active_backend: str
    vault_profiles: List[Dict[str, Any]] = []


class ParseSessionsRequest(BaseModel):
    raw_text: Optional[str] = None
    files: Optional[List[Dict[str, str]]] = None # [{"filename": "...", "content": "..."}]


class ParsedSessionItem(BaseModel):
    session_number: str
    title: str
    content: str
    word_count: int


class ParseRosterRequest(BaseModel):
    raw_text: str
    api_key: Optional[str] = None
    default_level: Optional[str] = "Level 1"


class MergeEntitiesRequest(BaseModel):
    entities: List[Dict[str, Any]]
    exclude_player_names: Optional[List[str]] = []
    exclude_titles: Optional[List[str]] = []


class ExtractLoreWizardRequest(BaseModel):
    sessions: List[Dict[str, Any]]
    setting_blurb: Optional[str] = None
    api_key: Optional[str] = None
    provider: Optional[str] = "gemini"
    player_names: Optional[List[str]] = []
    campaign_name: Optional[str] = None


class ExtractDocumentMemoryRequest(BaseModel):
    document_text: str
    document_title: Optional[str] = ""
    api_key: Optional[str] = None
    provider: Optional[str] = "gemini"
    known_entities: Optional[List[Dict[str, Any]]] = []
    player_names: Optional[List[str]] = []
    campaign_name: Optional[str] = None


class ApiKeyUpdateRequest(BaseModel):
    gemini_api_key: Optional[str] = None
    label: Optional[str] = None
    profile_id: Optional[str] = None
    clear: bool = False


class CommitScannedEntitiesRequest(BaseModel):
    approved_entities: List[Dict[str, Any]]


class SeedWorldWizardRequest(BaseModel):
    setting_blurb: Optional[str] = ""
    starting_location: Optional[str] = ""
    active_ruleset: Optional[str] = "D&D 5.5e (2024 Revision)"
    api_key: Optional[str] = None
    provider: Optional[str] = "gemini"
    player_names: Optional[List[str]] = []
    campaign_name: Optional[str] = None


class WizardCommitRequest(BaseModel):
    campaign_name: str
    active_ruleset: str
    party_level: str
    setting_blurb: Optional[str] = None
    llm_provider: Optional[str] = "gemini"
    api_key: Optional[str] = None
    api_key_label: Optional[str] = None
    campaign_type: Optional[str] = "fresh"
    starting_location: Optional[str] = None
    starting_location_desc: Optional[str] = None
    house_rules: Optional[str] = None
    initial_hook: Optional[str] = None
    party_overview: Optional[str] = None
    character_dossiers: Optional[List[Dict[str, Any]]] = []
    rulebooks: Optional[List[Dict[str, Any]]] = []
    campaign_documents: Optional[List[Dict[str, Any]]] = []
    players: Optional[List[Dict[str, Any]]] = []
    sessions: Optional[List[Dict[str, Any]]] = []
    approved_entities: Optional[List[Dict[str, Any]]] = []


class WizardUpdateRequest(BaseModel):
    active_ruleset: Optional[str] = None
    party_level: Optional[str] = None
    setting_blurb: Optional[str] = None
    house_rules: Optional[str] = None
    starting_location: Optional[str] = None
    starting_location_desc: Optional[str] = None
    gemini_api_key: Optional[str] = None
    api_key_label: Optional[str] = None
    party_overview: Optional[str] = None
    character_dossiers: Optional[List[Dict[str, Any]]] = []
    rulebooks: Optional[List[Dict[str, Any]]] = []
    campaign_documents: Optional[List[Dict[str, Any]]] = []
    players: Optional[List[Dict[str, Any]]] = []
    sessions: Optional[List[Dict[str, Any]]] = []
    approved_entities: Optional[List[Dict[str, Any]]] = []



@router.get("/wizard/provider-status", response_model=ProviderStatusResponse)
def get_wizard_provider_status():
    """Returns AI model provider availability; Gemini vault keys require explicit per-campaign opt-in."""
    has_openai = bool(settings.OPENAI_API_KEY and settings.OPENAI_API_KEY.strip())
    has_ollama = bool(settings.OLLAMA_URL and settings.OLLAMA_URL.strip())
    profiles = keychain_service.list_api_key_profiles()
    return {
        "gemini_configured": False,
        "gemini_source": "vault_opt_in" if profiles else "none",
        "openai_configured": has_openai,
        "ollama_configured": has_ollama,
        "active_backend": getattr(settings, "LLM_BACKEND", "gemini"),
        "vault_profiles": profiles,
    }


@router.post("/wizard/parse-file")
async def parse_wizard_uploaded_file(file: UploadFile = File(...)):
    """Extracts clean plain text from uploaded .docx, .pdf, .txt, .md, .csv, or .json files."""
    try:
        raw_bytes = await file.read()
        result = extract_text_from_bytes(file.filename or "document.txt", raw_bytes)
        return {"success": True, **result}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to parse uploaded file: {exc}")


@router.post("/wizard/parse-roster")
def parse_wizard_roster(payload: ParseRosterRequest):
    """Parses CSV or prose character dossiers into clean Player records, Party Overview, and Character Dossiers."""
    try:
        api_key_to_use = resolve_api_key_value(payload.api_key)
        result = parse_roster_text(
            raw_text=payload.raw_text,
            api_key=api_key_to_use,
            default_level=payload.default_level or "Level 1",
        )
        return {"success": True, **result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Roster parsing failed: {exc}")


@router.post("/wizard/merge-entities")
def merge_wizard_entities_endpoint(payload: MergeEntitiesRequest):
    """Deduplicates and merges extracted entities across sessions, documents, and character dossiers by name and alias."""
    try:
        merged = merge_extracted_entities(
            raw_entities=payload.entities or [],
            exclude_player_names=payload.exclude_player_names or [],
            exclude_titles=payload.exclude_titles or [],
        )
        return {"success": True, "entities": merged}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Entity merge failed: {exc}")


@router.post("/wizard/parse-sessions", response_model=List[ParsedSessionItem])
def parse_wizard_sessions(payload: ParseSessionsRequest):
    """
    Parses uploaded session note files or monolithic text dumps into structured,
    chronological session objects with word counts and session numbers.
    """
    parsed: List[Dict[str, Any]] = []

    # 1. Multi-file upload path
    if payload.files and len(payload.files) > 0:
        for f in payload.files:
            fname = f.get("filename", "")
            content = (f.get("content") or "").strip()
            if not content:
                continue

            # Extract session number from filename (e.g., Session 1, Sess_02, S14, 05)
            s_num = None
            m = re.search(r'(?:session|sess|s|ep|episode)[\s_\-]*(\d+)', fname, re.IGNORECASE)
            if m:
                s_num = str(int(m.group(1)))
            else:
                m2 = re.search(r'(\d+)', fname)
                if m2:
                    s_num = str(int(m2.group(1)))

            # Extract title: first Markdown header or clean filename
            lines = [l.strip() for l in content.split("\n") if l.strip()]
            title = fname.replace(".txt", "").replace(".md", "").strip()
            if lines and lines[0].startswith("#"):
                clean_header = re.sub(r'^#+\s*', '', lines[0]).strip()
                if clean_header:
                    title = clean_header

            parsed.append({
                "session_number": s_num or "999",
                "title": title,
                "content": content,
                "word_count": len(content.split())
            })

        # Sort files chronologically by session number
        def file_sort_key(item):
            try:
                return int(item["session_number"])
            except ValueError:
                return 9999

        parsed.sort(key=file_sort_key)

        # Re-number any non-numbered sessions sequentially
        for idx, item in enumerate(parsed):
            if item["session_number"] == "999":
                item["session_number"] = str(idx + 1)
                if not item["title"] or item["title"].lower().startswith("session"):
                    item["title"] = f"Session {item['session_number']}"

        return parsed

    # 2. Monolithic text dump path
    raw = (payload.raw_text or "").strip()
    if not raw:
        return []

    # Regex header detection (e.g., "# Session 1", "### Session 2: The Crypt", "Session 3 - May 4", "Episode 4")
    pattern = r'(?m)^(?:#{1,4}\s*)?(?:Session|Episode|Chapter|Act)\s*(\d+)[:\s\-–—]*(.*?)$'
    matches = list(re.finditer(pattern, raw, re.IGNORECASE))

    if matches:
        for i in range(len(matches)):
            curr_match = matches[i]
            s_num = curr_match.group(1)
            raw_title = curr_match.group(2).strip()
            title = raw_title if raw_title else f"Session {s_num}"

            # Content runs until the start of the next session header or end of string
            start_pos = curr_match.end()
            end_pos = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
            chunk_content = raw[start_pos:end_pos].strip()

            parsed.append({
                "session_number": str(int(s_num)),
                "title": title,
                "content": chunk_content,
                "word_count": len(chunk_content.split())
            })
    else:
        # Fallback: check for horizontal divider '---'
        divider_chunks = [c.strip() for c in re.split(r'(?m)^---+\s*$', raw) if c.strip()]
        if len(divider_chunks) > 1:
            for idx, chunk in enumerate(divider_chunks):
                lines = [l.strip() for l in chunk.split("\n") if l.strip()]
                first_line = lines[0] if lines else f"Session {idx + 1}"
                title = re.sub(r'^#+\s*', '', first_line).strip()
                parsed.append({
                    "session_number": str(idx + 1),
                    "title": title,
                    "content": chunk,
                    "word_count": len(chunk.split())
                })
        else:
            # Single undivided session
            parsed.append({
                "session_number": "1",
                "title": "Session 1",
                "content": raw,
                "word_count": len(raw.split())
            })

    def num_sort_key(item):
        try:
            return int(item["session_number"])
        except ValueError:
            return 9999

    parsed.sort(key=num_sort_key)
    return parsed


@router.post("/wizard/extract-lore")
def extract_wizard_lore(payload: ExtractLoreWizardRequest):
    """
    Executes AI entity and lore extraction across chronological session records
    in rolling chunks, deduplicating entities and tracking status progression.
    """
    api_key_to_use = resolve_api_key_value(payload.api_key)
    if not api_key_to_use:
        raise HTTPException(
            status_code=400,
            detail="No API Key selected for this wizard session. Pick a saved key or paste one in Step 1."
        )

    try:
        entities = batch_extract_campaign_memory(
            session_records=payload.sessions,
            setting_blurb=payload.setting_blurb,
            api_key=api_key_to_use,
            chunk_size=5,
            exclude_player_names=payload.player_names or [],
            campaign_name=payload.campaign_name,
        )
        return {"success": True, "entities": entities}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lore extraction failed: {str(e)}")


@router.post("/wizard/extract-document-memory")
def extract_wizard_document_memory(payload: ExtractDocumentMemoryRequest):
    """
    Scans raw campaign source documentation (world guides, gazetteers, faction dossiers)
    and extracts proposed memories (Major Lore, Locations, NPCs, Factions, Relics, Quests) for GM review.
    """
    api_key_to_use = resolve_api_key_value(payload.api_key)
    if not api_key_to_use:
        raise HTTPException(
            status_code=400,
            detail="No API Key selected for this wizard session. Pick a saved key or paste one in Step 1."
        )

    try:
        entities = extract_document_lore_entities(
            document_text=payload.document_text,
            document_title=payload.document_title or "Campaign Source Document",
            api_key=api_key_to_use,
            known_entities=payload.known_entities or [],
            exclude_player_names=payload.player_names or [],
            campaign_name=payload.campaign_name,
        )
        return {"success": True, "entities": entities}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Document memory extraction failed: {str(e)}")


@router.post("/wizard/seed-world")
def wizard_seed_world(payload: SeedWorldWizardRequest):
    """
    Generates starter NPCs, local factions/POIs, and rumors from setting premise and starting location
    to seed Layer 1 and Layer 2 memory for a fresh campaign.
    """
    api_key_to_use = resolve_api_key_value(payload.api_key)
    try:
        entities = seed_world_starter_entities(
            setting_blurb=payload.setting_blurb or "",
            starting_location=payload.starting_location or "",
            active_ruleset=payload.active_ruleset or "D&D 5.5e (2024 Revision)",
            api_key=api_key_to_use,
            exclude_player_names=payload.player_names or [],
            campaign_name=payload.campaign_name,
        )
        return {"success": True, "entities": entities}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"World seeding failed: {str(e)}")


def _index_wizard_rulebook(campaign: Campaign, rb_title: str, rb_content: str, db: Session) -> None:
    """Parses raw markdown/text rulebook into RulebookSection rows and indexes into ChromaDB."""
    lines = rb_content.strip().split("\n")
    parsed_sections: List[Dict[str, str]] = []
    cur_chapter = "General Rules"
    cur_section = "Overview"
    cur_lines: List[str] = []

    for line in lines:
        ch_match = re.match(r"^#\s+(.+)$", line)
        sec_match = re.match(r"^#{2,3}\s+(.+)$", line)
        if ch_match:
            if cur_lines:
                parsed_sections.append({
                    "chapter_title": cur_chapter,
                    "section_title": cur_section,
                    "content": "\n".join(cur_lines).strip(),
                })
                cur_lines = []
            cur_chapter = ch_match.group(1).strip()
            cur_section = cur_chapter
        elif sec_match:
            if cur_lines:
                parsed_sections.append({
                    "chapter_title": cur_chapter,
                    "section_title": cur_section,
                    "content": "\n".join(cur_lines).strip(),
                })
                cur_lines = []
            cur_section = sec_match.group(1).strip()
        else:
            cur_lines.append(line)

    if cur_lines:
        parsed_sections.append({
            "chapter_title": cur_chapter,
            "section_title": cur_section,
            "content": "\n".join(cur_lines).strip(),
        })

    parsed_sections = [s for s in parsed_sections if s["content"]]
    if not parsed_sections:
        return

    for idx, sec in enumerate(parsed_sections):
        db.add(RulebookSection(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            rulebook_title=rb_title,
            system=campaign.active_ruleset,
            chapter_title=sec["chapter_title"],
            section_title=sec["section_title"],
            content=sec["content"],
            order_index=idx,
        ))
    try:
        from services.rag_service import rag_service
        rag_service.delete_rulebook_vectors(str(campaign.id), rb_title)
        rag_service.ingest_rulebook_sections(parsed_sections, str(campaign.id), rb_title, campaign.active_ruleset)
    except Exception as rag_ex:
        print(f"Notice indexing wizard rulebook '{rb_title}': {rag_ex}")


def _persist_wizard_party_dossiers(
    campaign_id: uuid.UUID,
    party_overview: Optional[str],
    character_dossiers: Optional[List[Dict[str, Any]]],
    db: Session,
    deduplicate: bool = False,
) -> None:
    """Persists Party Overview and individual Character Dossiers into MajorCampaignInfo cleanly."""
    if party_overview and party_overview.strip():
        existing_ov = db.query(MajorCampaignInfo).filter_by(
            campaign_id=campaign_id, title="Party Overview & Group Identity"
        ).first() if deduplicate else None
        if existing_ov:
            existing_ov.content = party_overview.strip()
        else:
            db.add(MajorCampaignInfo(
                campaign_id=campaign_id,
                title="Party Overview & Group Identity",
                category="Party Overview",
                content=party_overview.strip(),
            ))

    for d in (character_dossiers or []):
        d_title = (d.get("title") or "").strip()
        d_content = (d.get("content") or "").strip()
        if not d_title or not d_content:
            continue
        existing_dos = db.query(MajorCampaignInfo).filter_by(
            campaign_id=campaign_id, title=d_title
        ).first() if deduplicate else None
        if existing_dos:
            existing_dos.content = d_content
        else:
            db.add(MajorCampaignInfo(
                campaign_id=campaign_id,
                title=d_title,
                category="Character Dossier",
                content=d_content,
            ))


def _persist_approved_wizard_entities(
    campaign: Campaign,
    approved_entities: List[Dict[str, Any]],
    db: Session,
    deduplicate: bool = False,
) -> int:
    """
    Persists approved extracted entities into MajorCampaignInfo, StoryNode, or Entity
    with alias metadata, GM secret separation, regional hierarchy, and ownership accuracy.
    Also seeds campaign.extracted_map_data when empty.
    """
    added_count = 0
    discovered_regions: List[str] = []
    discovered_settlements: List[str] = []

    for ent in (approved_entities or []):
        ent_name = (ent.get("name") or "").strip()
        if not ent_name:
            continue
        cat = (ent.get("category") or "NPC").strip()
        sub_cat = (ent.get("sub_category") or "").strip()
        region_val = (ent.get("region") or "").strip()
        status_val = (ent.get("status") or "Active").strip()
        details_val = (ent.get("details") or "").strip()
        secrets_val = (ent.get("gm_secrets") or "").strip()
        aliases = [str(a).strip() for a in (ent.get("aliases") or []) if str(a).strip()]
        certainty_val = (ent.get("certainty") or "").strip()
        is_major_val = bool(ent.get("is_major", False))

        alias_prefix = f"[Aliases: {', '.join(aliases)}]\n" if aliases else ""

        if cat in ["Major Campaign Info", "Major Lore", "Faction", "Relic / Item"]:
            if cat == "Faction":
                node_cat = "Faction"
            elif cat == "Relic / Item":
                node_cat = "Relic / Lore"
            else:
                node_cat = sub_cat or "Key Lore"

            parts = []
            if alias_prefix:
                parts.append(alias_prefix.strip())
            if status_val and status_val.lower() not in ("active", "historical"):
                parts.append(f"Status: {status_val}")
            if certainty_val and certainty_val.lower() not in ("canon", ""):
                parts.append(f"Certainty: {certainty_val}")
            if details_val:
                parts.append(details_val)
            if secrets_val:
                parts.append(f"[GM Secret / Truth]: {secrets_val}")
            combined_content = "\n".join(parts).strip()

            existing_m = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign.id, title=ent_name).first() if deduplicate else None
            if not existing_m:
                db.add(MajorCampaignInfo(
                    campaign_id=campaign.id,
                    title=ent_name,
                    category=node_cat,
                    content=combined_content,
                ))
                added_count += 1

        elif cat in ["Party Asset", "Significant Relic", "Shared Stash"]:
            desc_parts = [p for p in [alias_prefix.strip(), details_val, f"[GM Secret]: {secrets_val}" if secrets_val else ""] if p]
            existing_asset = db.query(StoryNode).filter_by(campaign_id=campaign.id, name=ent_name).first() if deduplicate else None
            if not existing_asset:
                db.add(StoryNode(
                    id=uuid.uuid4(),
                    campaign_id=campaign.id,
                    name=ent_name,
                    region="Party Assets",
                    status=status_val or "In Possession",
                    description="\n".join(desc_parts),
                    is_major=is_major_val,
                ))
                added_count += 1

        elif cat in ["Location", "Quest / Adventure"]:
            target_region = region_val or ("Active Quests & Hooks" if cat == "Quest / Adventure" else "Campaign Region")
            desc_parts = [p for p in [alias_prefix.strip(), details_val, f"[GM Secret]: {secrets_val}" if secrets_val else ""] if p]
            existing_loc = db.query(StoryNode).filter_by(campaign_id=campaign.id, name=ent_name).first() if deduplicate else None
            if not existing_loc:
                db.add(StoryNode(
                    id=uuid.uuid4(),
                    campaign_id=campaign.id,
                    name=ent_name,
                    region=target_region,
                    status=status_val or "Active",
                    description="\n".join(desc_parts),
                    is_major=is_major_val,
                ))
                added_count += 1
            if cat == "Location":
                if region_val and region_val not in ("Campaign Region", "Starting Region") and region_val not in discovered_regions:
                    discovered_regions.append(region_val)
                if ent_name not in discovered_settlements:
                    discovered_settlements.append(ent_name)

        else:  # NPC or Monster / Creature
            is_monster = "monster" in cat.lower() or "creature" in cat.lower()
            stat_block: Dict[str, Any] = {
                "entity_type": "monster" if is_monster else "npc",
            }
            if aliases:
                stat_block["aliases"] = aliases
            if region_val:
                stat_block["location"] = region_val

            public_desc = f"{alias_prefix}{details_val}".strip()
            existing_ent = db.query(Entity).filter_by(campaign_id=campaign.id, name=ent_name).first() if deduplicate else None
            if not existing_ent:
                db.add(Entity(
                    id=uuid.uuid4(),
                    campaign_id=campaign.id,
                    name=ent_name,
                    status=status_val or "Active",
                    stat_block=stat_block,
                    description=public_desc,
                    hidden_secrets=secrets_val,
                    is_major=is_major_val,
                ))
                added_count += 1

    # Seed extracted_map_data if not already populated
    if not campaign.extracted_map_data and (discovered_regions or discovered_settlements):
        map_payload = {
            "regions_and_territories": discovered_regions,
            "cities_and_settlements": discovered_settlements,
            "geographical_features": [],
            "landmarks_and_poi": [],
            "map_notes": "Seeded from Campaign Wizard geographic extraction.",
        }
        campaign.extracted_map_data = json.dumps(map_payload)

    return added_count


@router.post("/wizard/commit", status_code=status.HTTP_201_CREATED)
def wizard_commit_campaign(payload: WizardCommitRequest, db: Session = Depends(get_db)):
    """
    Transactionally commits the new campaign, party members, chronological session logs,
    rulebooks, and approved memory entities, seeding directive presets and syncing {Campaign Name}.json to disk.
    """
    camp_name = payload.campaign_name.strip()
    if not camp_name:
        raise HTTPException(status_code=400, detail="Campaign name cannot be empty.")

    # Unique campaign name resolution
    suffix = 0
    orig_name = camp_name
    while db.query(Campaign).filter_by(name=camp_name).first() is not None:
        suffix += 1
        camp_name = f"{orig_name} ({suffix})"

    clean_provider = (payload.llm_provider or "gemini").lower().strip()
    api_key_val: Optional[str] = None
    raw_wizard_key = (payload.api_key or "").strip()
    if raw_wizard_key:
        if raw_wizard_key.startswith(VAULT_PREFIX):
            pid = raw_wizard_key[len(VAULT_PREFIX):].strip()
            if not keychain_service.get_api_key_profile(pid) or not keychain_service.get_api_key_profile_secret(pid):
                raise HTTPException(status_code=404, detail="Selected vault API key profile was not found.")
            api_key_val = f"{VAULT_PREFIX}{pid}"
        else:
            prof = keychain_service.save_api_key_profile(raw_wizard_key, label=payload.api_key_label)
            api_key_val = f"{VAULT_PREFIX}{prof['id']}"

    # 1. Create Campaign
    campaign = Campaign(
        name=camp_name,
        party_level=payload.party_level.strip() if payload.party_level else "Tier 1 (Level 1)",
        active_ruleset=payload.active_ruleset.strip() if payload.active_ruleset else "D&D 5.5e (2024 Revision)",
        llm_provider=clean_provider,
        gemini_api_key=api_key_val
    )
    db.add(campaign)
    db.flush()

    # 2. Add Setting Blurb as MajorCampaignInfo
    if payload.setting_blurb and payload.setting_blurb.strip():
        db.add(MajorCampaignInfo(
            campaign_id=campaign.id,
            title="World Setting & Overview",
            category="Setting",
            content=payload.setting_blurb.strip()
        ))

    # 2b. Add House Rules if provided
    if payload.house_rules and payload.house_rules.strip():
        db.add(MajorCampaignInfo(
            campaign_id=campaign.id,
            title="House Rules & Table Tenets",
            category="House Rules",
            content=payload.house_rules.strip()
        ))

    # 2c. Add Initial Hook if provided
    if payload.initial_hook and payload.initial_hook.strip():
        db.add(MajorCampaignInfo(
            campaign_id=campaign.id,
            title="Starting Quest & Active Hook",
            category="Campaign Hook",
            content=payload.initial_hook.strip()
        ))

    # 2d. Add Starting Location as StoryNode
    if payload.starting_location and payload.starting_location.strip():
        db.add(StoryNode(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            name=payload.starting_location.strip(),
            region="Starting Region",
            status="Active",
            description=payload.starting_location_desc or "Primary starting settlement or region.",
            is_major=True
        ))

    # 2e. Ingest Uploaded Campaign Rulebooks + index into RulebookSection/ChromaDB
    for rb in (payload.rulebooks or []):
        rb_title = (rb.get("title") or "Custom Rulebook").strip()
        rb_content = (rb.get("content") or "").strip()
        if not rb_content:
            continue
        db.add(CampaignRulebook(
            campaign_id=campaign.id,
            title=rb_title,
            system=campaign.active_ruleset,
            content=rb_content
        ))
        _index_wizard_rulebook(campaign, rb_title, rb_content, db)

    # 2f. Ingest Uploaded Campaign Documents & World Dossiers
    for doc in (payload.campaign_documents or []):
        doc_title = (doc.get("title") or "Campaign Source Document").strip()
        doc_content = (doc.get("content") or "").strip()
        if not doc_content:
            continue
        db.add(MajorCampaignInfo(
            campaign_id=campaign.id,
            title=doc_title,
            category="Campaign Document",
            content=doc_content
        ))

    # 2g. Persist Party Overview & Character Dossiers
    _persist_wizard_party_dossiers(campaign.id, payload.party_overview, payload.character_dossiers, db, deduplicate=False)

    # 3. Insert Players
    added_players = 0
    for p in (payload.players or []):
        p_name = p.get("character_name") or p.get("name")
        if not p_name or not p_name.strip():
            continue
        gold_val = Decimal("0.00")
        try:
            gold_val = Decimal(str(p.get("gold", 0.0)))
        except Exception:
            gold_val = Decimal("0.00")

        db.add(Player(
            campaign_id=campaign.id,
            character_name=p_name.strip()[:255],
            race=(p.get("race") or "")[:100],
            class_level=(p.get("class_level") or "Level 1")[:255],
            subclasses=(p.get("subclasses") or "")[:255],
            discord_handle=(p.get("discord_handle") or "")[:255],
            gold=gold_val,
            inventory=p.get("inventory", [])
        ))
        added_players += 1

    # 4. Insert Session Logs
    for s in (payload.sessions or []):
        s_num = str(s.get("session_number", "1")).strip()
        s_content = s.get("content", "").strip()
        s_title = s.get("title", f"Session {s_num}").strip()
        db.add(SessionLog(
            campaign_id=campaign.id,
            session_number=s_num,
            generated_recap=s_content,
            detected_intent={"title": s_title}
        ))

    # 5. Insert Approved Lore Entities
    added_entities = _persist_approved_wizard_entities(campaign, payload.approved_entities or [], db, deduplicate=True)

    # 6. Seed Directives & Badges
    seed_default_badges_for_campaign(campaign.id, db)
    default_directives = [
        {"agent_name": "gm_assistant", "system_prompt": "Unified GM Assistant. Handle narrative continuity, rules mechanics, and visual prompt generation natively based on the user's intent."}
    ]
    for d in default_directives:
        db.add(AgentDirective(
            campaign_id=campaign.id,
            agent_name=d["agent_name"],
            system_prompt=d["system_prompt"]
        ))

    db.commit()
    db.refresh(campaign)

    # 7. Sync to workspace disk
    sync_campaign_to_disk(str(campaign.id), db)

    from services.app_paths import get_app_paths
    file_path = os.path.join(get_app_paths().saves_dir, f"{campaign.name}.json")
    size_kb = round(os.path.getsize(file_path) / 1024.0, 1) if os.path.exists(file_path) else 0.0

    return {
        "success": True,
        "campaign_id": str(campaign.id),
        "campaign_name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset,
        "file_name": f"{campaign.name}.json",
        "file_size_kb": size_kb,
        "sessions_count": len(payload.sessions or []),
        "players_count": added_players,
        "entities_count": added_entities
    }


@router.put("/wizard/update/{campaign_id}")
@router.put("/{campaign_id}/wizard/update")
def wizard_update_campaign(campaign_id: str, payload: WizardUpdateRequest, db: Session = Depends(get_db)):
    """
    Non-destructively updates an existing campaign with newly added rulebooks, players,
    appended sessions, and memory entities, keeping all prior notes, chat logs, and state intact.
    """
    camp_uuid = uuid.UUID(campaign_id) if isinstance(campaign_id, str) else campaign_id
    campaign = db.query(Campaign).filter_by(id=camp_uuid).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    if payload.active_ruleset and payload.active_ruleset.strip():
        campaign.active_ruleset = payload.active_ruleset.strip()
    if payload.party_level and payload.party_level.strip():
        campaign.party_level = payload.party_level.strip()
    if payload.gemini_api_key is not None:
        cleaned_update_key = payload.gemini_api_key.strip()
        if not cleaned_update_key:
            campaign.gemini_api_key = None
        elif cleaned_update_key.startswith(VAULT_PREFIX):
            pid = cleaned_update_key[len(VAULT_PREFIX):].strip()
            if not keychain_service.get_api_key_profile(pid) or not keychain_service.get_api_key_profile_secret(pid):
                raise HTTPException(status_code=404, detail="Selected vault API key profile was not found.")
            campaign.gemini_api_key = f"{VAULT_PREFIX}{pid}"
        else:
            prof = keychain_service.save_api_key_profile(cleaned_update_key, label=payload.api_key_label)
            campaign.gemini_api_key = f"{VAULT_PREFIX}{prof['id']}"

    # Update or add Setting Blurb
    if payload.setting_blurb and payload.setting_blurb.strip():
        setting_node = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign.id, category="Setting").first()
        if setting_node:
            setting_node.content = payload.setting_blurb.strip()
        else:
            db.add(MajorCampaignInfo(
                campaign_id=campaign.id,
                title="World Setting & Overview",
                category="Setting",
                content=payload.setting_blurb.strip()
            ))

    # Update or add House Rules
    if payload.house_rules and payload.house_rules.strip():
        hr_node = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign.id, category="House Rules").first()
        if hr_node:
            hr_node.content = payload.house_rules.strip()
        else:
            db.add(MajorCampaignInfo(
                campaign_id=campaign.id,
                title="House Rules & Table Tenets",
                category="House Rules",
                content=payload.house_rules.strip()
            ))

    # Update or add Starting Location
    if payload.starting_location and payload.starting_location.strip():
        loc_node = db.query(StoryNode).filter_by(campaign_id=campaign.id, name=payload.starting_location.strip()).first()
        if not loc_node:
            db.add(StoryNode(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                name=payload.starting_location.strip(),
                region="Starting Region",
                status="Active",
                description=payload.starting_location_desc or "Starting hub/region.",
                is_major=True
            ))

    # Insert any new Rulebooks
    added_rulebooks = 0
    for rb in (payload.rulebooks or []):
        rb_title = (rb.get("title") or "Custom Rulebook").strip()
        rb_content = (rb.get("content") or "").strip()
        if not rb_content:
            continue
        existing_rb = db.query(CampaignRulebook).filter_by(campaign_id=campaign.id, title=rb_title).first()
        if not existing_rb:
            db.add(CampaignRulebook(
                campaign_id=campaign.id,
                title=rb_title,
                system=campaign.active_ruleset,
                content=rb_content
            ))
            _index_wizard_rulebook(campaign, rb_title, rb_content, db)
            added_rulebooks += 1

    # Insert any new Campaign Documents
    added_documents = 0
    for doc in (payload.campaign_documents or []):
        doc_title = (doc.get("title") or "Campaign Source Document").strip()
        doc_content = (doc.get("content") or "").strip()
        if not doc_content:
            continue
        existing_doc = db.query(MajorCampaignInfo).filter_by(
            campaign_id=campaign.id,
            title=doc_title,
            category="Campaign Document"
        ).first()
        if not existing_doc:
            db.add(MajorCampaignInfo(
                campaign_id=campaign.id,
                title=doc_title,
                category="Campaign Document",
                content=doc_content
            ))
            added_documents += 1

    # Persist Party Overview & Character Dossiers
    _persist_wizard_party_dossiers(campaign.id, payload.party_overview, payload.character_dossiers, db, deduplicate=True)

    # Insert any new Players
    added_players = 0
    for p in (payload.players or []):
        p_name = p.get("character_name") or p.get("name")
        if not p_name or not p_name.strip():
            continue
        existing_p = db.query(Player).filter_by(campaign_id=campaign.id, character_name=p_name.strip()).first()
        if not existing_p:
            gold_val = Decimal("0.00")
            try:
                gold_val = Decimal(str(p.get("gold", 0.0)))
            except Exception:
                gold_val = Decimal("0.00")
            db.add(Player(
                campaign_id=campaign.id,
                character_name=p_name.strip()[:255],
                race=(p.get("race") or "")[:100],
                class_level=(p.get("class_level") or campaign.party_level)[:255],
                subclasses=(p.get("subclasses") or "")[:255],
                discord_handle=(p.get("discord_handle") or "")[:255],
                gold=gold_val,
                inventory=p.get("inventory", [])
            ))
            added_players += 1

    # Insert newly appended Session Logs with collision-free numbering
    existing_sessions = db.query(SessionLog).filter_by(campaign_id=campaign.id).all()
    max_num = 0
    for es in existing_sessions:
        m = re.search(r'\d+', str(es.session_number))
        if m:
            max_num = max(max_num, int(m.group()))

    added_sessions = 0
    for s in (payload.sessions or []):
        s_content = (s.get("content") or "").strip()
        if not s_content:
            continue
        raw_s_num = str(s.get("session_number", "")).strip()
        int_match = re.search(r'\d+', raw_s_num)
        target_num = int_match.group() if int_match else str(max_num + 1)
        if any(str(es.session_number) == str(target_num) for es in existing_sessions):
            max_num += 1
            target_num = str(max_num)
        else:
            if int_match:
                max_num = max(max_num, int(target_num))

        s_title = s.get("title", f"Session {target_num}").strip()
        new_log = SessionLog(
            campaign_id=campaign.id,
            session_number=str(target_num),
            generated_recap=s_content,
            detected_intent={"title": s_title}
        )
        db.add(new_log)
        existing_sessions.append(new_log)
        added_sessions += 1

    # Insert Approved Lore Entities
    added_entities = _persist_approved_wizard_entities(campaign, payload.approved_entities or [], db, deduplicate=True)

    db.commit()
    db.refresh(campaign)
    sync_campaign_to_disk(str(campaign.id), db)

    return {
        "success": True,
        "campaign_id": str(campaign.id),
        "campaign_name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset,
        "added_rulebooks": added_rulebooks,
        "added_documents": added_documents,
        "added_players": added_players,
        "added_sessions": added_sessions,
        "added_entities": added_entities
    }


@router.post("/{campaign_id}/documents/{document_id}/scan-memories")
def scan_saved_document_memories(campaign_id: str, document_id: str, db: Session = Depends(get_db)):
    """
    Scans a previously uploaded raw campaign source document (MajorCampaignInfo)
    to discover NPCs, locations, factions, relics, and major lore.
    """
    camp_uuid = uuid.UUID(campaign_id) if isinstance(campaign_id, str) else campaign_id
    campaign = db.query(Campaign).filter_by(id=camp_uuid).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    doc_uuid = uuid.UUID(document_id) if isinstance(document_id, str) else document_id
    doc = db.query(MajorCampaignInfo).filter_by(id=doc_uuid, campaign_id=campaign.id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Campaign document not found.")

    api_key_to_use = resolve_campaign_api_key(campaign)
    if not api_key_to_use:
        raise HTTPException(
            status_code=400,
            detail="No Gemini API Key attached to this campaign. Select a saved vault key or add one in Campaign Settings or the Wizard."
        )

    player_names = [p.character_name for p in db.query(Player).filter_by(campaign_id=campaign.id).all()]
    try:
        entities = extract_document_lore_entities(
            document_text=doc.content or "",
            document_title=doc.title,
            api_key=api_key_to_use,
            exclude_player_names=player_names,
            campaign_name=campaign.name,
        )
        return {"success": True, "document_title": doc.title, "entities": entities}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Document memory extraction failed: {str(e)}")


@router.post("/{campaign_id}/commit-scanned-entities")
def commit_scanned_entities(campaign_id: str, payload: CommitScannedEntitiesRequest, db: Session = Depends(get_db)):
    """
    Commits approved entities discovered from document scanning directly into campaign memory
    (Major Lore, Factions, Locations, Assets, NPCs) and syncs campaign state to disk.
    """
    camp_uuid = uuid.UUID(campaign_id) if isinstance(campaign_id, str) else campaign_id
    campaign = db.query(Campaign).filter_by(id=camp_uuid).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    added_count = _persist_approved_wizard_entities(campaign, payload.approved_entities or [], db, deduplicate=True)

    db.commit()
    try:
        sync_campaign_to_disk(str(campaign.id), db)
    except Exception as e:
        print(f"Failed to sync campaign disk after commit_scanned_entities: {e}")

    return {"success": True, "added_count": added_count}


@router.put("/{campaign_id}/settings/api-key")
def update_campaign_api_key(campaign_id: str, payload: ApiKeyUpdateRequest, db: Session = Depends(get_db)):
    """Saves, selects, or disconnects the campaign-specific Gemini API key."""
    camp_uuid = uuid.UUID(campaign_id) if isinstance(campaign_id, str) else campaign_id
    campaign = db.query(Campaign).filter_by(id=camp_uuid).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    info = _apply_campaign_key_selection(
        campaign,
        db,
        raw_key=payload.gemini_api_key,
        label=payload.label,
        profile_id=payload.profile_id,
        clear=payload.clear,
    )

    try:
        sync_campaign_to_disk(str(campaign.id), db)
    except Exception as e:
        print(f"Disk sync error after API key update: {e}")

    return {"success": True, "message": "API key successfully updated and saved.", "status": info}



# --- Campaign Rulebooks Endpoints ---

class CampaignRulebookCreate(BaseModel):
    title: str
    content: str
    system: Optional[str] = "Universal"

class CampaignRulebookResponse(BaseModel):
    id: str
    campaign_id: str
    title: str
    system: str
    content: str
    created_at: Optional[str] = None

@router.get("/{campaign_id}/rulebooks", response_model=List[CampaignRulebookResponse])
def get_campaign_rulebooks(campaign_id: str, db: Session = Depends(get_db)):
    """Lists all uploaded/custom rulebooks for a campaign."""
    camp = db.query(Campaign).filter_by(id=campaign_id).first()
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    docs = db.query(CampaignRulebook).filter_by(campaign_id=campaign_id).order_by(CampaignRulebook.created_at.desc()).all()
    return [
        {
            "id": str(d.id),
            "campaign_id": str(d.campaign_id),
            "title": d.title,
            "system": d.system,
            "content": d.content,
            "created_at": d.created_at.isoformat() if d.created_at else None
        }
        for d in docs
    ]

@router.post("/{campaign_id}/rulebooks", response_model=CampaignRulebookResponse, status_code=status.HTTP_201_CREATED)
def create_campaign_rulebook(campaign_id: str, payload: CampaignRulebookCreate, db: Session = Depends(get_db)):
    """Uploads or registers a custom rulebook document for a campaign."""
    camp = db.query(Campaign).filter_by(id=campaign_id).first()
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    if not payload.title.strip() or not payload.content.strip():
        raise HTTPException(status_code=400, detail="Title and content are required.")

    doc = CampaignRulebook(
        id=uuid.uuid4(),
        campaign_id=campaign_id,
        title=payload.title.strip(),
        system=payload.system.strip() if payload.system else "Universal",
        content=payload.content.strip()
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    sync_campaign_to_disk(campaign_id, db)

    return {
        "id": str(doc.id),
        "campaign_id": str(doc.campaign_id),
        "title": doc.title,
        "system": doc.system,
        "content": doc.content,
        "created_at": doc.created_at.isoformat() if doc.created_at else None
    }

@router.delete("/{campaign_id}/rulebooks/by-title")
def delete_structured_rulebook(campaign_id: str, title: str, db: Session = Depends(get_db)):
    """Deletes an entire multi-chapter rulebook or rulebook document and removes its vector embeddings from ChromaDB."""
    camp = db.query(Campaign).filter_by(id=campaign_id).first()
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    title_clean = (title or "").strip()
    if not title_clean:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")

    # 1. Resolve actual title preferring exact case-insensitive match before substring match
    exact_sections = db.query(RulebookSection).filter(
        RulebookSection.campaign_id == campaign_id,
        RulebookSection.rulebook_title.ilike(title_clean)
    ).all()
    if exact_sections:
        sections = exact_sections
    else:
        sections = db.query(RulebookSection).filter(
            RulebookSection.campaign_id == campaign_id,
            RulebookSection.rulebook_title.ilike(f"%{title_clean}%")
        ).all()

    actual_title = sections[0].rulebook_title if sections else title_clean

    # 2. Delete sections and assets
    deleted_sec = db.query(RulebookSection).filter(
        RulebookSection.campaign_id == campaign_id,
        RulebookSection.rulebook_title == actual_title
    ).delete(synchronize_session=False)

    deleted_ast = db.query(RulebookAsset).filter(
        RulebookAsset.campaign_id == campaign_id,
        RulebookAsset.rulebook_title == actual_title
    ).delete(synchronize_session=False)

    # 3. Also check single-doc custom rulebooks in CampaignRulebook
    deleted_docs = db.query(CampaignRulebook).filter(
        CampaignRulebook.campaign_id == campaign_id,
        CampaignRulebook.title.ilike(actual_title)
    ).delete(synchronize_session=False)
    if deleted_docs == 0 and deleted_sec == 0:
        deleted_docs = db.query(CampaignRulebook).filter(
            CampaignRulebook.campaign_id == campaign_id,
            CampaignRulebook.title.ilike(f"%{title_clean}%")
        ).delete(synchronize_session=False)

    db.commit()

    # 4. Remove ChromaDB vectors
    try:
        from services.rag_service import rag_service
        rag_service.delete_rulebook_vectors(str(campaign_id), actual_title)
        if actual_title != title_clean:
            rag_service.delete_rulebook_vectors(str(campaign_id), title_clean)
    except Exception as e:
        print(f"Notice deleting rulebook vectors for {actual_title}: {e}")

    # 5. Clean up local asset cache on disk
    try:
        import shutil
        safe_title = re.sub(r'[^a-zA-Z0-9_\-]', '_', actual_title)
        asset_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "data", "rulebooks", str(campaign_id), safe_title
        )
        if os.path.exists(asset_dir):
            shutil.rmtree(asset_dir, ignore_errors=True)
    except Exception as e:
        print(f"Notice cleaning asset directory for {actual_title}: {e}")

    sync_campaign_to_disk(campaign_id, db)
    return {
        "success": True,
        "message": f"Successfully deleted '{actual_title}' ({deleted_sec} sections, {deleted_ast} assets, {deleted_docs} documents removed)."
    }


@router.delete("/{campaign_id}/rulebooks/{doc_id}")
def delete_campaign_rulebook(campaign_id: str, doc_id: str, title: Optional[str] = None, db: Session = Depends(get_db)):
    """Deletes an uploaded rulebook document from a campaign."""
    if doc_id == "by-title" and title:
        return delete_structured_rulebook(campaign_id, title=title, db=db)

    doc = db.query(CampaignRulebook).filter_by(id=doc_id, campaign_id=campaign_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Rulebook not found.")
    doc_title = doc.title
    db.delete(doc)
    db.commit()

    try:
        from services.rag_service import rag_service
        rag_service.delete_rulebook_vectors(str(campaign_id), doc_title)
    except Exception as e:
        print(f"Notice deleting rulebook vectors for {doc_title}: {e}")

    sync_campaign_to_disk(campaign_id, db)
    return {"success": True, "message": f"Successfully deleted rulebook '{doc_title}'."}

# --- Multi-Chapter Rulebook Compendium & PDF Endpoints ---

class RulebookSectionItem(BaseModel):
    chapter_title: str
    section_title: str
    content: str

class RulebookImportPayload(BaseModel):
    title: str
    system: Optional[str] = "D&D 5.5e"
    sections: Optional[List[RulebookSectionItem]] = []
    raw_markdown: Optional[str] = None

@router.post("/{campaign_id}/rulebooks/import")
def import_structured_rulebook(campaign_id: str, payload: RulebookImportPayload, db: Session = Depends(get_db)):
    """Imports multi-chapter compendiums (e.g., from Markdown or JSON bundles), indexes them in ChromaDB, and saves structured sections for rule lawyering and PDF generation."""
    camp = db.query(Campaign).filter_by(id=campaign_id).first()
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Rulebook title is required.")

    system = (payload.system or camp.active_ruleset or "D&D 5.5e").strip()

    parsed_sections: List[Dict[str, Any]] = []
    if payload.sections:
        for s in payload.sections:
            if s.content.strip():
                parsed_sections.append({
                    "chapter_title": s.chapter_title.strip() or "General Rules",
                    "section_title": s.section_title.strip() or "Overview",
                    "content": s.content.strip()
                })
    elif payload.raw_markdown and payload.raw_markdown.strip():
        # Parse raw markdown by headers
        lines = payload.raw_markdown.strip().split("\n")
        cur_chapter = "General Rules"
        cur_section = "Overview"
        cur_lines = []
        for line in lines:
            ch_match = re.match(r"^#\s+(.+)$", line)
            sec_match = re.match(r"^#{2,3}\s+(.+)$", line)
            if ch_match:
                if cur_lines:
                    parsed_sections.append({
                        "chapter_title": cur_chapter,
                        "section_title": cur_section,
                        "content": "\n".join(cur_lines).strip()
                    })
                    cur_lines = []
                cur_chapter = ch_match.group(1).strip()
                cur_section = cur_chapter
            elif sec_match:
                if cur_lines:
                    parsed_sections.append({
                        "chapter_title": cur_chapter,
                        "section_title": cur_section,
                        "content": "\n".join(cur_lines).strip()
                    })
                    cur_lines = []
                cur_section = sec_match.group(1).strip()
            else:
                cur_lines.append(line)
        if cur_lines:
            parsed_sections.append({
                "chapter_title": cur_chapter,
                "section_title": cur_section,
                "content": "\n".join(cur_lines).strip()
            })

    if not parsed_sections:
        raise HTTPException(status_code=400, detail="No sections or valid markdown content provided for import.")

    # Remove existing sections for this book title to allow clean overwrite/re-import
    db.query(RulebookSection).filter_by(campaign_id=campaign_id, rulebook_title=title).delete()

    # Save to SQLite
    for idx, s in enumerate(parsed_sections):
        sec_record = RulebookSection(
            id=uuid.uuid4(),
            campaign_id=campaign_id,
            rulebook_title=title,
            system=system,
            chapter_title=s["chapter_title"],
            section_title=s["section_title"],
            content=s["content"],
            order_index=idx
        )
        db.add(sec_record)
    db.commit()

    # Index into ChromaDB vector database with citation metadata
    from services.rag_service import rag_service
    # Clear prior vectors for this book first
    rag_service.delete_rulebook_vectors(str(campaign_id), title)
    chunks_indexed = rag_service.ingest_rulebook_sections(parsed_sections, str(campaign_id), title, system)

    sync_campaign_to_disk(campaign_id, db)

    return {
        "success": True,
        "title": title,
        "system": system,
        "sections_count": len(parsed_sections),
        "chunks_indexed": chunks_indexed,
        "message": f"Successfully imported '{title}' ({len(parsed_sections)} sections, {chunks_indexed} vector chunks indexed for The Smith)."
    }

@router.get("/{campaign_id}/rulebooks/structured")
def get_structured_rulebooks(campaign_id: str, db: Session = Depends(get_db)):
    """Returns all imported multi-chapter rulebooks, section counts, and chapter breakdowns for a campaign."""
    camp = db.query(Campaign).filter_by(id=campaign_id).first()
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    sections = db.query(RulebookSection).filter_by(campaign_id=campaign_id).order_by(RulebookSection.order_index.asc()).all()

    # Group by title
    books_map: Dict[str, Dict[str, Any]] = {}
    for s in sections:
        if s.rulebook_title not in books_map:
            books_map[s.rulebook_title] = {
                "title": s.rulebook_title,
                "system": s.system,
                "chapters": [],
                "section_count": 0,
                "created_at": s.created_at.isoformat() if s.created_at else None
            }
        b = books_map[s.rulebook_title]
        b["section_count"] += 1
        if s.chapter_title not in b["chapters"]:
            b["chapters"].append(s.chapter_title)

    return list(books_map.values())

def _verify_local_origin(request: Request) -> None:
    """Rejects cross-site requests to sensitive credential or crawler endpoints."""
    import urllib.parse
    for hdr in ("origin", "referer"):
        val = request.headers.get(hdr)
        if val:
            parsed = urllib.parse.urlparse(val)
            host = (parsed.hostname or "").lower()
            if host not in ("localhost", "127.0.0.1", "testserver"):
                raise HTTPException(status_code=403, detail="Cross-origin requests are not permitted.")


@router.get("/{campaign_id}/rulebooks/assets/{asset_hash}")
def get_rulebook_asset(campaign_id: str, asset_hash: str, db: Session = Depends(get_db)):
    """Serves a locally cached rulebook illustration by its 16-char hex hash."""
    if not re.match(r"^[0-9a-fA-F]{16}$", asset_hash or ""):
        raise HTTPException(status_code=400, detail="Invalid asset hash.")

    asset = db.query(RulebookAsset).filter_by(campaign_id=campaign_id, asset_hash=asset_hash.lower()).first()
    if not asset or not asset.local_path:
        raise HTTPException(status_code=404, detail="Rulebook asset not found.")

    from services.app_paths import get_app_paths, is_path_within_root
    abs_path = os.path.abspath(asset.local_path)
    legacy_root = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "rulebooks"))
    portable_root = os.path.abspath(os.path.join(get_app_paths().data_dir, "rulebooks"))
    in_allowed_root = is_path_within_root(abs_path, legacy_root) or is_path_within_root(abs_path, portable_root)
    if not in_allowed_root or not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="Rulebook asset file missing.")

    media_type = "image/jpeg" if abs_path.lower().endswith((".jpg", ".jpeg")) else "image/png"
    return FileResponse(path=abs_path, media_type=media_type)


def upsert_campaign_players(
    campaign_id: str,
    entries: List[Dict[str, Any]],
    db: Session,
    update_existing: bool = True,
) -> Dict[str, Any]:
    """Create or update Player records (and optional Character Dossier notes) cleanly."""
    camp = db.query(Campaign).filter_by(id=campaign_id).first()
    if not camp:
        raise LookupError("Campaign not found.")

    created = 0
    updated = 0
    skipped = 0
    saved_players: List[Dict[str, Any]] = []
    seen_names: set[str] = set()

    for raw in entries or []:
        c_name = str(raw.get("character_name") or raw.get("name") or "").strip()[:255]
        if not c_name:
            continue
        norm_key = c_name.lower()
        if norm_key in seen_names:
            continue
        seen_names.add(norm_key)

        race = str(raw.get("race") or "").strip()[:100]
        class_level = str(raw.get("class_level") or "Level 1").strip()[:255] or "Level 1"
        subclasses = str(raw.get("subclasses") or "").strip()[:255]
        discord_handle = str(raw.get("discord_handle") or "").strip()[:255]
        try:
            gold_val = Decimal(str(raw.get("gold", 0.0)))
        except Exception:
            gold_val = Decimal("0.00")
        inv_raw = raw.get("inventory") if isinstance(raw.get("inventory"), list) else []
        inv_clean = [str(item).strip() for item in inv_raw if str(item).strip()]
        dossier_notes = str(raw.get("dossier_notes") or "").strip()

        existing = (
            db.query(Player)
            .filter(Player.campaign_id == camp.id, Player.character_name.ilike(c_name))
            .first()
        )
        if existing:
            if not update_existing:
                skipped += 1
                continue
            if race:
                existing.race = race
            if class_level:
                existing.class_level = class_level
            if subclasses:
                existing.subclasses = subclasses
            if discord_handle:
                existing.discord_handle = discord_handle
            if raw.get("gold") is not None:
                existing.gold = gold_val
            if inv_clean:
                existing.inventory = inv_clean
            updated += 1
            action = "updated"
            player_row = existing
        else:
            player_row = Player(
                id=uuid.uuid4(),
                campaign_id=camp.id,
                character_name=c_name,
                race=race,
                class_level=class_level,
                subclasses=subclasses,
                discord_handle=discord_handle,
                gold=gold_val,
                inventory=inv_clean,
            )
            db.add(player_row)
            created += 1
            action = "created"

        if dossier_notes:
            dossier_title = f"{c_name} — Character Dossier"
            existing_dossier = (
                db.query(MajorCampaignInfo)
                .filter_by(campaign_id=camp.id, title=dossier_title)
                .first()
            )
            if existing_dossier:
                existing_dossier.category = "Character Dossier"
                existing_dossier.content = dossier_notes
            else:
                db.add(
                    MajorCampaignInfo(
                        campaign_id=camp.id,
                        title=dossier_title,
                        category="Character Dossier",
                        content=dossier_notes,
                    )
                )

        db.flush()
        saved_players.append(
            {
                "id": str(player_row.id),
                "character_name": player_row.character_name,
                "race": player_row.race or "",
                "class_level": player_row.class_level,
                "subclasses": player_row.subclasses or "",
                "gold": float(player_row.gold or 0.0),
                "inventory": player_row.inventory or [],
                "action": action,
            }
        )

    db.commit()
    try:
        sync_campaign_to_disk(str(camp.id), db)
    except Exception as exc:
        print(f"[upsert_campaign_players] Disk sync error: {exc}")

    return {
        "success": True,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "players": saved_players,
    }


@router.post("/{campaign_id}/players/import-sheet")
async def import_player_sheet_file(
    campaign_id: str,
    file: UploadFile = File(...),
    dry_run: bool = Form(True),
    update_existing: bool = Form(True),
    db: Session = Depends(get_db),
):
    """Parse an exported character sheet (.pdf, .json, .md, .txt, .docx) and preview or upsert PCs."""
    camp = db.query(Campaign).filter_by(id=campaign_id).first()
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    filename = (file.filename or "character_sheet.txt").strip()
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    allowed_exts = {".pdf", ".json", ".md", ".markdown", ".txt", ".docx"}
    if ext not in allowed_exts:
        raise HTTPException(
            status_code=400,
            detail="Unsupported sheet format. Allowed formats: .pdf, .json, .md, .txt, .docx.",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded character sheet file is empty.")
    if len(raw_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Character sheet file exceeds the 10 MB limit.")

    from services.doc_parser import extract_text_from_bytes, parse_character_json_bytes, parse_roster_text

    entries: List[Dict[str, Any]] = []
    if ext == ".json":
        try:
            entries = parse_character_json_bytes(raw_bytes)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
    else:
        try:
            extracted = extract_text_from_bytes(filename, raw_bytes)
        except ValueError as exc:
            detail_msg = str(exc)
            if ext == ".pdf" and "No readable text" in detail_msg:
                detail_msg = (
                    "This PDF appears to be an image-only scan with no selectable text. "
                    "Please export a text-based PDF, JSON, or Markdown character sheet."
                )
            raise HTTPException(status_code=422, detail=detail_msg)

        parsed_res = parse_roster_text(
            extracted["text"],
            api_key=resolve_campaign_api_key(camp),
            default_level=camp.party_level or "Level 1",
        )
        dossiers_by_name: Dict[str, str] = {}
        for dos in parsed_res.get("character_dossiers") or []:
            d_title = str(dos.get("title") or "")
            c_key = d_title.split(" — ")[0].strip().lower()
            if c_key and dos.get("content"):
                dossiers_by_name[c_key] = str(dos["content"]).strip()

        for p in parsed_res.get("players") or []:
            c_name = str(p.get("character_name") or "").strip()
            if not c_name:
                continue
            entries.append(
                {
                    "character_name": c_name,
                    "race": str(p.get("race") or "").strip(),
                    "class_level": str(p.get("class_level") or "Level 1").strip(),
                    "subclasses": str(p.get("subclasses") or "").strip(),
                    "discord_handle": str(p.get("discord_handle") or "").strip(),
                    "gold": float(p.get("gold") or 0.0),
                    "inventory": p.get("inventory") or [],
                    "dossier_notes": dossiers_by_name.get(c_name.lower(), ""),
                }
            )

    deduped: List[Dict[str, Any]] = []
    seen_names: set[str] = set()
    for ent in entries:
        c_name = str(ent.get("character_name") or "").strip()
        if not c_name or c_name.lower() in seen_names:
            continue
        seen_names.add(c_name.lower())
        existing = (
            db.query(Player)
            .filter(Player.campaign_id == camp.id, Player.character_name.ilike(c_name))
            .first()
        )
        ent_copy = dict(ent)
        ent_copy["match_action"] = "update" if existing else "create"
        ent_copy["existing_player_id"] = str(existing.id) if existing else None
        deduped.append(ent_copy)

    if not deduped:
        raise HTTPException(
            status_code=422,
            detail="Could not extract any player character records from the uploaded file.",
        )

    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "filename": filename,
            "players": deduped,
        }

    return upsert_campaign_players(str(camp.id), deduped, db, update_existing=update_existing)


@router.post("/{campaign_id}/players/import-json")
def import_player_sheet_json(
    campaign_id: str,
    payload: PlayerImportBatchRequest,
    db: Session = Depends(get_db),
):
    """Structured batch endpoint to create or update campaign player characters from JSON."""
    try:
        entries = [entry.model_dump() for entry in payload.players]
        return upsert_campaign_players(
            campaign_id,
            entries,
            db,
            update_existing=payload.update_existing,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))








