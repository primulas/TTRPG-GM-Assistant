import os
import json
import uuid
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from pydantic import BaseModel
from typing import Dict, Any, List, Optional

from db.database import get_db
from db.models import Campaign, AgentDirective, Entity, Player, Companion, StoryNode
from agents.gm_assistant import GMAssistantAgent
from routes.campaigns import sync_campaign_to_disk
from services.keychain import resolve_campaign_api_key

router = APIRouter(prefix="/api/mechanics", tags=["Mechanics"])

# --- Pydantic Models ---

class MonsterItemResponse(BaseModel):
    id: str
    campaign_id: str
    name: str
    status: str
    cr: str
    stat_block: Dict[str, Any]
    is_major: Optional[bool] = False
    description: Optional[str] = None
    hidden_secrets: Optional[str] = None
    vtt_markdown: Optional[str] = None
    portrait_url: Optional[str] = None
    token_url: Optional[str] = None
    created_at: Optional[str] = None

class MonsterCreateRequest(BaseModel):
    campaign_id: str
    name: str
    status: Optional[str] = "Prepped"
    entity_type: Optional[str] = None
    cr: Optional[str] = "1"
    stat_block: Optional[Dict[str, Any]] = None
    description: Optional[str] = ""
    hidden_secrets: Optional[str] = ""
    vtt_markdown: Optional[str] = None
    portrait_url: Optional[str] = None
    token_url: Optional[str] = None

class MonsterUpdateRequest(BaseModel):
    name: Optional[str] = None
    status: Optional[str] = None
    entity_type: Optional[str] = None
    is_major: Optional[bool] = None
    cr: Optional[str] = None
    stat_block: Optional[Dict[str, Any]] = None
    description: Optional[str] = None
    hidden_secrets: Optional[str] = None
    vtt_markdown: Optional[str] = None
    portrait_url: Optional[str] = None
    token_url: Optional[str] = None

class MonsterGenerateRequest(BaseModel):
    campaign_id: str
    name: str
    cr: str
    description: str

class MonsterGenerateResponse(BaseModel):
    success: bool
    entity_id: str
    name: str
    cr: str
    stat_block: Dict[str, Any]
    vtt_markdown: str

class MonsterSyncRequest(BaseModel):
    campaign_id: str
    name: str
    cr: str
    description: str
    vtt_markdown: Optional[str] = None

def extract_cr_and_vtt(entity: Entity) -> tuple[str, str]:
    """Helper to extract CR and VTT markdown from entity stat_block with smart fallback synthesis."""
    stat_block = entity.stat_block or {}
    cr = str(stat_block.get("cr", "1"))
    vtt = stat_block.get("vtt_markdown", "")
    
    if not vtt and stat_block:
        sb_copy = dict(stat_block)
        if not sb_copy.get("name"):
            sb_copy["name"] = entity.name
        vtt = GMAssistantAgent._synthesize_vtt_markdown(sb_copy)
        
    return cr, vtt


# --- Endpoints ---

@router.get("/monsters/{campaign_id}", response_model=List[MonsterItemResponse])
def get_campaign_monsters(campaign_id: str, db: Session = Depends(get_db)):
    """Retrieves all monsters and NPCs in the campaign bestiary / entities library."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    entities = db.query(Entity).filter_by(campaign_id=campaign_id).order_by(Entity.created_at.desc()).all()
    
    results = []
    for e in entities:
        cr, vtt = extract_cr_and_vtt(e)
        results.append({
            "id": str(e.id),
            "campaign_id": str(e.campaign_id),
            "name": e.name,
            "status": e.status,
            "cr": cr,
            "stat_block": e.stat_block or {},
            "is_major": bool(e.is_major) if hasattr(e, "is_major") and e.is_major is not None else False,
            "description": getattr(e, "description", None) or "",
            "hidden_secrets": e.hidden_secrets,
            "vtt_markdown": vtt,
            "portrait_url": e.stat_block.get("portrait_url") if e.stat_block else None,
            "token_url": e.stat_block.get("token_url") if e.stat_block else None,
            "created_at": e.created_at.isoformat() if getattr(e, "created_at", None) else None
        })
    return results

@router.get("/monsters/{campaign_id}/{entity_id}", response_model=MonsterItemResponse)
def get_monster_detail(campaign_id: str, entity_id: str, db: Session = Depends(get_db)):
    """Retrieves detailed information for a single monster/NPC entity."""
    entity = db.query(Entity).filter_by(id=entity_id, campaign_id=campaign_id).first()
    if not entity:
        raise HTTPException(status_code=404, detail="Monster entity not found.")

    cr, vtt = extract_cr_and_vtt(entity)
    return {
        "id": str(entity.id),
        "campaign_id": str(entity.campaign_id),
        "name": entity.name,
        "status": entity.status,
        "is_major": bool(entity.is_major) if hasattr(entity, "is_major") and entity.is_major is not None else False,
        "cr": cr,
        "stat_block": entity.stat_block or {},
        "description": getattr(entity, "description", None) or "",
        "hidden_secrets": entity.hidden_secrets,
        "vtt_markdown": vtt,
        "portrait_url": entity.stat_block.get("portrait_url") if entity.stat_block else None,
        "token_url": entity.stat_block.get("token_url") if entity.stat_block else None,
        "created_at": entity.created_at.isoformat() if getattr(entity, "created_at", None) else None
    }

@router.post("/monsters", response_model=MonsterItemResponse, status_code=status.HTTP_201_CREATED)
def create_monster(payload: MonsterCreateRequest, db: Session = Depends(get_db)):
    """Creates a new monster or NPC in the campaign bestiary and syncs to disk."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    # If stat block is empty, generate baseline
    stat_block = payload.stat_block or {}
    if not stat_block:
        from services.prompt_compiler import compile_agent_system_prompt
        try:
            smith_info = compile_agent_system_prompt(payload.campaign_id, "the_smith", db)
            smith_prompt = smith_info.get("compiled_prompt")
        except Exception:
            directive = db.query(AgentDirective).filter_by(campaign_id=payload.campaign_id, agent_name="the_smith").first()
            smith_prompt = directive.system_prompt if directive else None
        smith = GMAssistantAgent(smith_system_prompt=smith_prompt, api_key=resolve_campaign_api_key(campaign))
        stat_block = smith.generate_monster_stat_block(
            name=payload.name,
            cr=payload.cr or "1",
            description=payload.description or payload.hidden_secrets or "Custom monster",
            db=db
        )

    if payload.vtt_markdown:
        stat_block["vtt_markdown"] = payload.vtt_markdown
    if payload.cr:
        stat_block["cr"] = payload.cr

    clean_type = (payload.entity_type or stat_block.get("entity_type") or "monster").strip().lower()
    stat_block["entity_type"] = "npc" if clean_type == "npc" else "monster"

    # Inject portrait and token URLs
    if payload.portrait_url is not None:
        stat_block["portrait_url"] = payload.portrait_url
    if payload.token_url is not None:
        stat_block["token_url"] = payload.token_url

    # Check if entity with same name already exists
    entity = db.query(Entity).filter(
        Entity.campaign_id == payload.campaign_id,
        Entity.name.ilike(payload.name.strip())
    ).first()

    if entity:
        entity.status = payload.status or entity.status or "Prepped"
        
        # Merge existing portrait/token urls if not specified in the payload
        existing_sb = dict(entity.stat_block or {})
        if "portrait_url" not in stat_block and "portrait_url" in existing_sb:
            stat_block["portrait_url"] = existing_sb["portrait_url"]
        if "token_url" not in stat_block and "token_url" in existing_sb:
            stat_block["token_url"] = existing_sb["token_url"]
        if not payload.entity_type and "entity_type" in existing_sb:
            stat_block["entity_type"] = existing_sb["entity_type"]

        entity.stat_block = stat_block
        if payload.description is not None:
            entity.description = payload.description
        if payload.hidden_secrets:
            entity.hidden_secrets = payload.hidden_secrets
    else:
        entity = Entity(
            id=uuid.uuid4(),
            campaign_id=payload.campaign_id,
            name=payload.name.strip(),
            status=payload.status or "Prepped",
            stat_block=stat_block,
            description=payload.description or "",
            hidden_secrets=payload.hidden_secrets
        )
        db.add(entity)

    db.commit()
    db.refresh(entity)

    # Sync to disk
    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as e:
        print(f"Disk sync error in create_monster: {e}")

    cr, vtt = extract_cr_and_vtt(entity)
    return {
        "id": str(entity.id),
        "campaign_id": str(entity.campaign_id),
        "name": entity.name,
        "status": entity.status,
        "is_major": entity.is_major if entity.is_major is not None else False,
        "cr": cr,
        "stat_block": entity.stat_block or {},
        "description": getattr(entity, "description", None) or "",
        "hidden_secrets": entity.hidden_secrets,
        "vtt_markdown": vtt,
        "portrait_url": entity.stat_block.get("portrait_url") if entity.stat_block else None,
        "token_url": entity.stat_block.get("token_url") if entity.stat_block else None
    }

@router.put("/monsters/{entity_id}", response_model=MonsterItemResponse)
def update_monster(entity_id: str, payload: MonsterUpdateRequest, db: Session = Depends(get_db)):
    """Updates an existing monster's stat block, CR, traits, description, or GM secrets."""
    entity = db.query(Entity).filter_by(id=entity_id).first()
    if not entity:
        raise HTTPException(status_code=404, detail="Monster entity not found.")

    if payload.name is not None:
        entity.name = payload.name
    if payload.status is not None:
        entity.status = payload.status
    if payload.is_major is not None:
        entity.is_major = payload.is_major
    if payload.description is not None:
        entity.description = payload.description
    if payload.hidden_secrets is not None:
        entity.hidden_secrets = payload.hidden_secrets

    # Update stat block
    current_sb = dict(entity.stat_block or {})
    if payload.stat_block is not None:
        current_sb.update(payload.stat_block)
    if payload.entity_type is not None:
        current_sb["entity_type"] = "npc" if payload.entity_type.strip().lower() == "npc" else "monster"
    if payload.cr is not None:
        current_sb["cr"] = payload.cr
    if payload.vtt_markdown is not None:
        current_sb["vtt_markdown"] = payload.vtt_markdown
        # Synchronize structured fields with VTT markdown
        from agents.gm_assistant import GMAssistantAgent
        parsed_fields = GMAssistantAgent.parse_vtt_markdown_to_dict(payload.vtt_markdown)
        if parsed_fields:
            for k in ["ac", "armor_type", "hp", "hp_formula", "speed", "stats", "traits", "actions", "reactions", "saving_throws", "skills", "damage_vulnerabilities", "damage_resistances", "damage_immunities", "condition_immunities", "senses", "languages"]:
                if k in parsed_fields and parsed_fields[k]:
                    current_sb[k] = parsed_fields[k]
    if payload.portrait_url is not None:
        current_sb["portrait_url"] = payload.portrait_url
    if payload.token_url is not None:
        current_sb["token_url"] = payload.token_url

    entity.stat_block = current_sb
    flag_modified(entity, "stat_block")
    db.commit()
    db.refresh(entity)

    # Sync to disk
    try:
        sync_campaign_to_disk(str(entity.campaign_id), db)
    except Exception as e:
        print(f"Disk sync error in update_monster: {e}")

    cr, vtt = extract_cr_and_vtt(entity)
    return {
        "id": str(entity.id),
        "campaign_id": str(entity.campaign_id),
        "name": entity.name,
        "status": entity.status,
        "is_major": entity.is_major if entity.is_major is not None else False,
        "cr": cr,
        "stat_block": entity.stat_block or {},
        "description": getattr(entity, "description", None) or "",
        "hidden_secrets": entity.hidden_secrets,
        "vtt_markdown": vtt,
        "portrait_url": entity.stat_block.get("portrait_url") if entity.stat_block else None,
        "token_url": entity.stat_block.get("token_url") if entity.stat_block else None
    }

@router.delete("/monsters/{entity_id}")
def delete_monster(entity_id: str, delete_cloud_assets: bool = False, db: Session = Depends(get_db)):
    """Deletes a monster/NPC entity from the bestiary, optionally cleans up cloud assets, and syncs to disk."""
    entity = db.query(Entity).filter_by(id=entity_id).first()
    if not entity:
        raise HTTPException(status_code=404, detail="Monster entity not found.")

    campaign_id = str(entity.campaign_id)
    entity_name = entity.name

    # Optionally delete associated cloud/local image assets
    if delete_cloud_assets and entity.stat_block:
        try:
            from services.storage import get_campaign_storage_provider
            storage = get_campaign_storage_provider(campaign_id, db)
            portrait_url = entity.stat_block.get("portrait_url")
            token_url = entity.stat_block.get("token_url")
            if portrait_url:
                storage.delete_file_by_url(portrait_url)
            if token_url:
                storage.delete_file_by_url(token_url)
        except Exception as storage_err:
            print(f"[Mechanics API] Error deleting cloud assets for '{entity_name}': {storage_err}")

    db.delete(entity)
    db.commit()

    # Sync to disk
    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Disk sync error in delete_monster: {e}")

    return {
        "success": True,
        "message": f"Successfully deleted monster '{entity_name}'."
    }

class EntityConvertRequest(BaseModel):
    target_type: str # "companion" or "story_node" or "entity"

@router.post("/entities/{entity_id}/convert")
def convert_entity_category(entity_id: str, payload: EntityConvertRequest, db: Session = Depends(get_db)):
    """Converts an Entity to a Companion, StoryNode/Asset, or vice versa."""
    entity = db.query(Entity).filter_by(id=entity_id).first()
    if not entity:
        raise HTTPException(status_code=404, detail="Entity not found.")

    campaign_id = entity.campaign_id
    target = payload.target_type.lower().strip()
    
    if target == "companion":
        sb = dict(entity.stat_block or {})
        sheet_text = entity.hidden_secrets or ""
        if sb:
            vtt = sb.get("vtt_markdown", "")
            if vtt:
                sheet_text = f"{sheet_text}\n{vtt}".strip()
            else:
                sheet_text = f"{sheet_text}\n{json.dumps(sb, indent=2)}".strip()
        companion = Companion(
            id=str(uuid.uuid4()),
            campaign_id=campaign_id,
            name=entity.name,
            stat_sheet=sheet_text or "No stat sheet recorded.",
            is_major=entity.is_major if entity.is_major is not None else False
        )
        db.add(companion)
        db.delete(entity)
        db.commit()
        sync_campaign_to_disk(str(campaign_id), db)
        return {"success": True, "converted_to": "companion", "id": str(companion.id)}

    elif target in ["story_node", "location", "asset"]:
        node = StoryNode(
            id=str(uuid.uuid4()),
            campaign_id=campaign_id,
            name=entity.name,
            region="Party Assets" if "asset" in target else "World POI",
            status=entity.status or "Active",
            description=entity.hidden_secrets or "Migrated from NPC entity.",
            active_threats=[],
            is_major=entity.is_major if entity.is_major is not None else False
        )
        db.add(node)
        db.delete(entity)
        db.commit()
        sync_campaign_to_disk(str(campaign_id), db)
        return {"success": True, "converted_to": "story_node", "id": str(node.id)}

    raise HTTPException(status_code=400, detail=f"Unsupported target category: {payload.target_type}")

@router.post("/monsters/generate", response_model=MonsterGenerateResponse, status_code=status.HTTP_201_CREATED)
def generate_monster(payload: MonsterGenerateRequest, db: Session = Depends(get_db)):
    """Generates a monster stat block according to active directives and CR lookup memory,
    creates the entity in the database, and returns the structured block and copyable VTT sheet.
    """
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    # Get The Smith directives
    from services.prompt_compiler import compile_agent_system_prompt
    try:
        smith_info = compile_agent_system_prompt(payload.campaign_id, "the_smith", db)
        smith_prompt = smith_info.get("compiled_prompt")
    except Exception:
        directive = db.query(AgentDirective).filter_by(campaign_id=payload.campaign_id, agent_name="the_smith").first()
        smith_prompt = directive.system_prompt if directive else None

    # Initialize The Smith
    smith = GMAssistantAgent(smith_system_prompt=smith_prompt, api_key=resolve_campaign_api_key(campaign))
    stat_block = smith.generate_monster_stat_block(payload.name, payload.cr, payload.description, db)
    if isinstance(stat_block, dict) and "entity_type" not in stat_block:
        stat_block["entity_type"] = "monster"

    # Check if entity already exists by name
    entity = db.query(Entity).filter(
        Entity.campaign_id == payload.campaign_id,
        Entity.name.ilike(payload.name.strip())
    ).first()

    phys_desc = stat_block.get("physical_description") or payload.description or ""
    if entity:
        old_sb = dict(entity.stat_block or {})
        if "entity_type" in old_sb and isinstance(stat_block, dict):
            stat_block["entity_type"] = old_sb["entity_type"]
        entity.stat_block = stat_block
        flag_modified(entity, "stat_block")
        if phys_desc:
            entity.description = phys_desc
        if payload.description:
            entity.hidden_secrets = payload.description
    else:
        entity = Entity(
            id=uuid.uuid4(),
            campaign_id=payload.campaign_id,
            name=payload.name.strip(),
            status="Prepped",
            stat_block=stat_block,
            description=phys_desc,
            hidden_secrets=payload.description
        )
        db.add(entity)
    
    # Save the active forge state to the campaign
    forge_data = {
        "name": payload.name,
        "cr": payload.cr,
        "description": payload.description,
        "vtt_markdown": stat_block.get("vtt_markdown", "")
    }
    campaign.forge_state = json.dumps(forge_data)
    
    db.commit()
    db.refresh(entity)

    # Sync to disk
    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk in mechanics route: {e}")

    return {
        "success": True,
        "entity_id": str(entity.id),
        "name": payload.name,
        "cr": payload.cr,
        "stat_block": stat_block,
        "vtt_markdown": stat_block.get("vtt_markdown", "")
    }

@router.post("/monsters/sync")
def sync_forge_workspace(payload: MonsterSyncRequest, db: Session = Depends(get_db)):
    """Auto-saves the GUI inputs and current workspace output to campaign memory."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    existing_vtt = None
    if campaign.forge_state:
        try:
            existing_data = json.loads(campaign.forge_state)
            existing_vtt = existing_data.get("vtt_markdown")
        except Exception:
            pass
            
    vtt = payload.vtt_markdown if payload.vtt_markdown is not None else existing_vtt
    
    forge_data = {
        "name": payload.name,
        "cr": payload.cr,
        "description": payload.description,
        "vtt_markdown": vtt
    }
    campaign.forge_state = json.dumps(forge_data)
    db.commit()
    
    # Sync to disk
    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk in mechanics sync: {e}")
        
    return {"success": True}


# --- Player Party Member Schemas & CRUD Endpoints ---

class PlayerItemResponse(BaseModel):
    id: str
    campaign_id: str
    character_name: str
    race: Optional[str] = None
    class_level: str
    subclasses: Optional[str] = None
    discord_handle: Optional[str] = None
    gold: float = 0.0
    inventory: List[Any] = []

class PlayerCreateRequest(BaseModel):
    campaign_id: str
    character_name: str
    race: Optional[str] = None
    class_level: str
    subclasses: Optional[str] = None
    discord_handle: Optional[str] = None
    gold: Optional[float] = 0.0
    inventory: Optional[List[Any]] = []

class PlayerUpdateRequest(BaseModel):
    character_name: Optional[str] = None
    race: Optional[str] = None
    class_level: Optional[str] = None
    subclasses: Optional[str] = None
    discord_handle: Optional[str] = None
    gold: Optional[float] = None
    inventory: Optional[List[Any]] = None

def serialize_player(p: Player) -> Dict[str, Any]:
    return {
        "id": str(p.id),
        "campaign_id": str(p.campaign_id),
        "character_name": p.character_name,
        "race": p.race,
        "class_level": p.class_level,
        "subclasses": p.subclasses,
        "discord_handle": p.discord_handle,
        "gold": float(p.gold or 0.0),
        "inventory": p.inventory or []
    }

@router.get("/players/{campaign_id}", response_model=List[PlayerItemResponse])
def get_campaign_players(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches all player party members for a campaign."""
    players = db.query(Player).filter_by(campaign_id=campaign_id).all()
    return [serialize_player(p) for p in players]

import re
import math

def recalculate_party_level(campaign_id: str, db: Session):
    """Calculates average party level from registered Player characters, rounded to the nearest whole number, and updates Campaign.party_level."""
    try:
        players = db.query(Player).filter_by(campaign_id=campaign_id).all()
        if not players:
            return
        levels = []
        for p in players:
            if p.class_level:
                nums = [int(n) for n in re.findall(r'\b\d+\b', p.class_level)]
                if nums:
                    levels.append(sum(nums) if " / " in p.class_level else nums[0])
        if levels:
            avg_raw = sum(levels) / len(levels)
            avg_lvl = int(math.floor(avg_raw + 0.5))
            avg_lvl = max(1, min(20, avg_lvl))
            tier = 1 if avg_lvl <= 4 else (2 if avg_lvl <= 10 else (3 if avg_lvl <= 16 else 4))
            new_level_str = f"Tier {tier} (Level {avg_lvl})"
            campaign = db.query(Campaign).filter_by(id=campaign_id).first()
            if campaign and campaign.party_level != new_level_str:
                campaign.party_level = new_level_str
                db.commit()
    except Exception as ex:
        print(f"Error recalculating party level: {ex}")


@router.post("/players", response_model=PlayerItemResponse, status_code=status.HTTP_201_CREATED)
def create_player(payload: PlayerCreateRequest, db: Session = Depends(get_db)):
    """Creates a new player party character in the campaign."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    player = Player(
        id=uuid.uuid4(),
        campaign_id=payload.campaign_id,
        character_name=payload.character_name.strip(),
        race=payload.race.strip() if payload.race else None,
        class_level=payload.class_level.strip(),
        subclasses=payload.subclasses.strip() if payload.subclasses else None,
        discord_handle=payload.discord_handle.strip() if payload.discord_handle else None,
        gold=Decimal(str(payload.gold or 0.0)),
        inventory=payload.inventory or []
    )
    db.add(player)

    # Sync to campaign speaker mappings
    if player.discord_handle:
        handle = player.discord_handle.strip()
        if not handle.startswith("@"): handle = f"@{handle}"
        mappings = dict(campaign.discord_speaker_mappings or {})
        mappings[handle] = player.character_name
        campaign.discord_speaker_mappings = mappings
        flag_modified(campaign, "discord_speaker_mappings")

    db.commit()
    db.refresh(player)

    recalculate_party_level(str(payload.campaign_id), db)

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after create_player: {e}")

    return serialize_player(player)


@router.put("/players/{player_id}", response_model=PlayerItemResponse)
def update_player(player_id: str, payload: PlayerUpdateRequest, db: Session = Depends(get_db)):
    """Updates an existing player party character's details."""
    player = db.query(Player).filter_by(id=player_id).first()
    if not player:
        raise HTTPException(status_code=404, detail="Player character not found.")

    old_handle = player.discord_handle
    old_name = player.character_name

    if payload.character_name is not None:
        player.character_name = payload.character_name.strip()
    if payload.race is not None:
        player.race = payload.race.strip() if payload.race else None
    if payload.class_level is not None:
        player.class_level = payload.class_level.strip()
    if payload.subclasses is not None:
        player.subclasses = payload.subclasses.strip() if payload.subclasses else None
    if payload.discord_handle is not None:
        player.discord_handle = payload.discord_handle.strip() if payload.discord_handle else None
    if payload.gold is not None:
        player.gold = Decimal(str(payload.gold))
    if payload.inventory is not None:
        player.inventory = payload.inventory

    # Sync to campaign speaker mappings
    campaign = db.query(Campaign).filter_by(id=player.campaign_id).first()
    if campaign:
        mappings = dict(campaign.discord_speaker_mappings or {})
        # Remove old handle mapping if handle changed
        if old_handle and old_handle != player.discord_handle:
            mappings.pop(old_handle, None)
            if not old_handle.startswith("@"):
                mappings.pop(f"@{old_handle}", None)

        if player.discord_handle:
            handle = player.discord_handle.strip()
            if not handle.startswith("@"): handle = f"@{handle}"
            mappings[handle] = player.character_name
        elif old_name in mappings.values():
            # If handle removed, remove mapping pointing to this char
            mappings = {h: c for h, c in mappings.items() if c != old_name}

        campaign.discord_speaker_mappings = mappings
        flag_modified(campaign, "discord_speaker_mappings")

    db.commit()
    db.refresh(player)

    recalculate_party_level(str(player.campaign_id), db)

    try:
        sync_campaign_to_disk(str(player.campaign_id), db)
    except Exception as e:
        print(f"Failed to sync campaign disk after update_player: {e}")

    return serialize_player(player)


@router.delete("/players/{player_id}")
def delete_player(player_id: str, db: Session = Depends(get_db)):
    """Deletes a player character from the campaign."""
    player = db.query(Player).filter_by(id=player_id).first()
    if not player:
        raise HTTPException(status_code=404, detail="Player character not found.")

    campaign_id = str(player.campaign_id)
    char_name = player.character_name
    db.delete(player)
    db.commit()

    recalculate_party_level(campaign_id, db)

    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after delete_player: {e}")

    return {"success": True, "message": f"Successfully deleted player character '{char_name}'."}



# --- Party Companion Schemas & Endpoints ---

class CompanionItemResponse(BaseModel):
    id: str
    campaign_id: str
    name: str
    stat_sheet: Optional[str] = None
    is_major: Optional[bool] = False
    created_at: Optional[str] = None

class CompanionCreateRequest(BaseModel):
    campaign_id: str
    name: str
    stat_sheet: Optional[str] = ""

class CompanionUpdateRequest(BaseModel):
    name: Optional[str] = None
    stat_sheet: Optional[str] = None
    is_major: Optional[bool] = None

def serialize_companion(c: Companion) -> Dict[str, Any]:
    return {
        "id": str(c.id),
        "campaign_id": str(c.campaign_id),
        "name": c.name,
        "is_major": bool(c.is_major) if hasattr(c, "is_major") and c.is_major is not None else False,
        "stat_sheet": c.stat_sheet or "",
        "created_at": c.created_at.isoformat() if getattr(c, "created_at", None) else None
    }

@router.get("/companions/{campaign_id}", response_model=List[CompanionItemResponse])
def get_campaign_companions(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches all party companions for a campaign."""
    companions = db.query(Companion).filter_by(campaign_id=campaign_id).order_by(Companion.is_major.desc(), Companion.created_at.desc()).all()
    return [serialize_companion(c) for c in companions]

@router.post("/companions", response_model=CompanionItemResponse, status_code=status.HTTP_201_CREATED)
def create_companion(payload: CompanionCreateRequest, db: Session = Depends(get_db)):
    """Creates a new party companion in the campaign."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    companion = Companion(
        id=uuid.uuid4(),
        campaign_id=payload.campaign_id,
        name=payload.name.strip(),
        stat_sheet=payload.stat_sheet.strip() if payload.stat_sheet else ""
    )
    db.add(companion)
    db.commit()
    db.refresh(companion)

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after create_companion: {e}")

    return serialize_companion(companion)

@router.put("/companions/{companion_id}", response_model=CompanionItemResponse)
def update_companion(companion_id: str, payload: CompanionUpdateRequest, db: Session = Depends(get_db)):
    """Updates an existing party companion's details."""
    companion = db.query(Companion).filter_by(id=companion_id).first()
    if not companion:
        raise HTTPException(status_code=404, detail="Companion not found.")

    if payload.name is not None:
        companion.name = payload.name.strip()
    if payload.stat_sheet is not None:
        companion.stat_sheet = payload.stat_sheet
    if payload.is_major is not None:
        companion.is_major = payload.is_major

    db.commit()
    db.refresh(companion)

    try:
        sync_campaign_to_disk(str(companion.campaign_id), db)
    except Exception as e:
        print(f"Failed to sync campaign disk after update_companion: {e}")

    return serialize_companion(companion)

@router.delete("/companions/{companion_id}")
def delete_companion(companion_id: str, db: Session = Depends(get_db)):
    """Deletes a party companion from the campaign."""
    companion = db.query(Companion).filter_by(id=companion_id).first()
    if not companion:
        raise HTTPException(status_code=404, detail="Companion not found.")

    campaign_id = str(companion.campaign_id)
    comp_name = companion.name
    db.delete(companion)
    db.commit()

    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after delete_companion: {e}")

    return {"success": True, "message": f"Successfully deleted party companion '{comp_name}'."}



