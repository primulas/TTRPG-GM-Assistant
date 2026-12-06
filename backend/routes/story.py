from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Dict, Any, Optional, List
import uuid
import json
import re
from datetime import datetime

from db.database import get_db
from db.models import Campaign, AgentDirective, SessionLog, ChatMessage, StoryNode, MajorCampaignInfo, Entity, SessionPrepBoard
from agents.gm_assistant import GMAssistantAgent
from routes.campaigns import sync_campaign_to_disk
from routes.chat import compile_campaign_memory, parse_session_sort_key
from services.prompt_compiler import compile_agent_system_prompt
from services.keychain import resolve_campaign_api_key

router = APIRouter(prefix="/api/story", tags=["Story"])

class SavePrepBoardRequest(BaseModel):
    campaign_id: str
    title: Optional[str] = None
    notes: Optional[str] = ""
    cards: Optional[List[Dict[str, Any]]] = None
    compiled_one_pager: Optional[str] = ""

class LoadPrepBoardRequest(BaseModel):
    campaign_id: str
    board_id: str

class ImportMarkdownRequest(BaseModel):
    campaign_id: str
    markdown_text: str
    board_title: Optional[str] = None
    replace_active: bool = True


class StoryboardRequest(BaseModel):
    campaign_id: str
    user_notes: str
    append: bool = False
    preset: Optional[str] = "freeform"
    category_focus: Optional[str] = None

class StoryboardResponse(BaseModel):
    success: bool
    campaign_name: str
    storyboard: str
    cards: List[Dict[str, Any]] = []

class RefineCardRequest(BaseModel):
    campaign_id: str
    card: Dict[str, Any]
    refinement_directive: str
    auto_commit: Optional[bool] = False

class DetectMonstersRequest(BaseModel):
    campaign_id: str
    card: Dict[str, Any]

class ForgeCardMonsterRequest(BaseModel):
    campaign_id: str
    card: Dict[str, Any]
    monster_name: str
    cr: Optional[str] = "1"
    force_new: Optional[bool] = False

class SaveBrainstormStateRequest(BaseModel):
    campaign_id: str
    cards: List[Dict[str, Any]]
    notes: Optional[str] = ""
    compiled_one_pager: Optional[str] = ""

def _format_cards_to_markdown(cards: List[Dict[str, Any]], campaign_name: str = "", preset: str = "freeform") -> str:
    lines = [f"# Session Prep Notes: {campaign_name}".strip()]
    if preset == "lazy_dm":
        lines.append("*Adapted from the Lazy GM's Resource Document (Sly Flourish / Michael E. Shea)*\n")
    else:
        lines.append("")
    for idx, c in enumerate(cards, 1):
        step_type = c.get("step_type", "Potential Scene")
        title = c.get("title", f"Scene {idx}")
        desc = c.get("description", "").strip()
        mech = c.get("mechanical_notes", "").strip()
        lines.append(f"### {idx}. [{step_type}] {title}")
        lines.append(desc)
        if mech:
            lines.append(f"**Mechanics & Checks:** {mech}")
        lines.append("")
    return "\n".join(lines).strip()

@router.post("/storyboard", response_model=StoryboardResponse, status_code=status.HTTP_200_OK)
def create_storyboard(payload: StoryboardRequest, db: Session = Depends(get_db)):
    """Generates structured session prep cards based on campaign state and GM notes, supporting append mode."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    # 1. Compile agent system prompts using modern prompt compiler for loremaster and the_smith
    try:
        compiled_info = compile_agent_system_prompt(payload.campaign_id, "loremaster", db)
        system_prompt = compiled_info.get("compiled_prompt")
    except Exception as comp_err:
        print(f"Warning: compile_agent_system_prompt fallback in storyboard: {comp_err}")
        directive = db.query(AgentDirective).filter_by(campaign_id=payload.campaign_id, agent_name="loremaster").first()
        system_prompt = directive.system_prompt if directive else None

    try:
        smith_info = compile_agent_system_prompt(payload.campaign_id, "the_smith", db)
        smith_prompt = smith_info.get("compiled_prompt")
    except Exception:
        smith_dir = db.query(AgentDirective).filter_by(campaign_id=payload.campaign_id, agent_name="the_smith").first()
        smith_prompt = smith_dir.system_prompt if smith_dir else None

    # 2. Retrieve recent logs for context
    logs = db.query(SessionLog).filter_by(campaign_id=payload.campaign_id).all()
    logs.sort(key=parse_session_sort_key, reverse=True)
    logs = logs[:5]
    latest_recap = f"Session {logs[0].session_number}: {logs[0].generated_recap}" if logs else "No past session logs (Session 0/Campaign Start)."
    recap_summary = "\n".join([f"Session {l.session_number}: {l.generated_recap}" for l in logs])

    # 3. Retrieve recent ChatMessage history from loremaster chat tab
    chats = db.query(ChatMessage).filter(
        ChatMessage.campaign_id == payload.campaign_id,
        ChatMessage.agent_name.in_(["loremaster", "gm_assistant"])
    ).order_by(ChatMessage.created_at.desc()).limit(10).all()
    chats.reverse()
    chat_history_str = "\n".join([f"[{c.sender.upper()}]: {c.content}" for c in chats])

    # 4. Compile dynamic campaign memory
    full_memory = compile_campaign_memory(payload.campaign_id, db, "loremaster", payload.user_notes)

    campaign_context = {
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset,
        "latest_recap": latest_recap,
        "recap_summary": recap_summary,
        "chat_history": chat_history_str,
        "full_memory": full_memory
    }

    try:
        preset_mode = payload.preset or "freeform"
        gm_assistant = GMAssistantAgent(
            system_prompt=system_prompt,
            smith_system_prompt=smith_prompt,
            api_key=resolve_campaign_api_key(campaign)
        )
        new_cards = gm_assistant.generate_storyboard(
            campaign_context,
            payload.user_notes,
            category_focus=payload.category_focus,
            preset=preset_mode
        )
        if not isinstance(new_cards, list):
            new_cards = []

        existing_cards = []
        persisted_notes = payload.user_notes
        if payload.append and campaign.brainstorm_state:
            try:
                prev_state = json.loads(campaign.brainstorm_state)
                existing_cards = prev_state.get("cards", [])
                if not payload.user_notes and prev_state.get("notes"):
                    persisted_notes = prev_state.get("notes")
            except Exception as parse_err:
                print(f"Warning: could not parse previous brainstorm_state: {parse_err}")
                existing_cards = []

        final_cards = existing_cards + new_cards if payload.append else new_cards
        compiled_md = _format_cards_to_markdown(final_cards, campaign.name, preset=preset_mode)

        # Persist to campaign.brainstorm_state as private scratchpad
        state_dict = {
            "notes": persisted_notes,
            "cards": final_cards,
            "compiled_one_pager": compiled_md
        }
        campaign.brainstorm_state = json.dumps(state_dict)
        db.commit()

        try:
            sync_campaign_to_disk(payload.campaign_id, db)
        except Exception as sync_err:
            print(f"Warning: disk sync after storyboard failed: {sync_err}")

        return {
            "success": True,
            "campaign_name": campaign.name,
            "storyboard": compiled_md,
            "cards": final_cards
        }
    except Exception as e:
        print(f"Error in create_storyboard: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate session prep seeds: {str(e)}")

@router.post("/brainstorm/refine", status_code=status.HTTP_200_OK)
def refine_storyboard_card(payload: RefineCardRequest, db: Session = Depends(get_db)):
    """Refines a single session prep card in-place using GM feedback without touching chat history."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    try:
        lore_info = compile_agent_system_prompt(payload.campaign_id, "loremaster", db)
        loremaster_prompt = lore_info.get("compiled_prompt")
    except Exception:
        loremaster_prompt = None

    try:
        smith_info = compile_agent_system_prompt(payload.campaign_id, "the_smith", db)
        smith_prompt = smith_info.get("compiled_prompt")
    except Exception:
        smith_prompt = None

    campaign_context = {
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset
    }

    try:
        gm_assistant = GMAssistantAgent(
            system_prompt=loremaster_prompt,
            smith_system_prompt=smith_prompt,
            api_key=resolve_campaign_api_key(campaign)
        )
        refined_card = gm_assistant.refine_brainstorm_idea(
            campaign_context,
            payload.card,
            payload.refinement_directive,
            smith_system_prompt=smith_prompt
        )

        # Only persist to brainstorm_state if explicitly requested (preview by default)
        if payload.auto_commit and campaign.brainstorm_state:
            try:
                state_data = json.loads(campaign.brainstorm_state)
                card_id = payload.card.get("id")
                updated_cards = []
                found = False
                for c in state_data.get("cards", []):
                    if c.get("id") == card_id:
                        updated_cards.append(refined_card)
                        found = True
                    else:
                        updated_cards.append(c)
                if not found:
                    updated_cards.append(refined_card)
                state_data["cards"] = updated_cards
                state_data["compiled_one_pager"] = _format_cards_to_markdown(updated_cards, campaign.name)
                campaign.brainstorm_state = json.dumps(state_data)
                db.commit()
                sync_campaign_to_disk(payload.campaign_id, db)
            except Exception as ex:
                print(f"Warning: failed updating brainstorm_state cache during refine: {ex}")

        return {"success": True, "card": refined_card}
    except Exception as e:
        print(f"Error in refine_storyboard_card: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to refine card: {str(e)}")

@router.get("/brainstorm/{campaign_id}", status_code=status.HTTP_200_OK)
def get_brainstorm_state(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches the persisted prep cards and scratchpad state for a campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    if not campaign.brainstorm_state:
        return {"notes": "", "cards": [], "compiled_one_pager": ""}

    try:
        return json.loads(campaign.brainstorm_state)
    except Exception:
        return {"notes": "", "cards": [], "compiled_one_pager": ""}

@router.post("/brainstorm/save-state", status_code=status.HTTP_200_OK)
def save_brainstorm_state(payload: SaveBrainstormStateRequest, db: Session = Depends(get_db)):
    """Saves current curated prep cards or manual edits to the campaign scratchpad state."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    compiled_md = payload.compiled_one_pager or _format_cards_to_markdown(payload.cards, campaign.name)
    state_dict = {
        "notes": payload.notes or "",
        "cards": payload.cards or [],
        "compiled_one_pager": compiled_md
    }
    campaign.brainstorm_state = json.dumps(state_dict)
    db.commit()

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as ex:
        print(f"Warning: sync_campaign_to_disk failed in save_brainstorm_state: {ex}")

    return {"success": True, "compiled_one_pager": compiled_md}

def parse_markdown_to_prep_cards(md_text: str) -> List[Dict[str, Any]]:
    """Parses compiled session prep Markdown into structured prep card objects."""
    if not md_text or not md_text.strip():
        return []

    cards = []
    lines = md_text.splitlines()
    
    current_card = None
    desc_lines = []
    
    VALID_CATEGORIES = [
        "Potential Scene", "Combat / Encounter", "Social / NPC",
        "Exploration / Location", "Secret / Clue", "Hazard / Dilemma",
        "Strong Start", "Side Hook", "Custom / Other"
    ]
    
    def finalize_card(card, desc_list):
        if not card:
            return
        full_text = "\n".join(desc_list).strip()
        mech_pattern = re.compile(r'(?:\*+|\b)(?:Mechanics & Checks|Mechanics and Checks|Mechanics|Checks):(?:\*+|\b)?\s*(.*)', re.IGNORECASE | re.DOTALL)
        mech_match = mech_pattern.search(full_text)
        if mech_match:
            card["mechanical_notes"] = mech_match.group(1).strip()
            card["description"] = full_text[:mech_match.start()].strip()
        else:
            card["description"] = full_text
            if "mechanical_notes" not in card:
                card["mechanical_notes"] = ""
        cards.append(card)

    header_regex = re.compile(r'^(#{1,4})\s+(.*)$')
    step_pattern = re.compile(r'^(?:\d+[\.\)]\s*)?(?:\[([^\]]+)\]\s*)?(.*)$')

    for line in lines:
        stripped = line.strip()
        if stripped.lower().startswith("# session prep notes") or stripped.lower().startswith("*adapted from"):
            continue

        header_match = header_regex.match(stripped)
        if header_match:
            level = len(header_match.group(1))
            header_content = header_match.group(2).strip()
            
            if level >= 2:
                if current_card:
                    finalize_card(current_card, desc_lines)
                    desc_lines = []
                
                sub_match = step_pattern.match(header_content)
                cat_tag = sub_match.group(1) if sub_match and sub_match.group(1) else ""
                title_text = sub_match.group(2) if sub_match and sub_match.group(2) else header_content
                
                step_type = "Potential Scene"
                if cat_tag:
                    cat_lower = cat_tag.lower()
                    for vc in VALID_CATEGORIES:
                        if cat_lower in vc.lower() or vc.lower() in cat_lower:
                            step_type = vc
                            break
                    if step_type == "Potential Scene" and cat_tag.strip():
                        step_type = cat_tag.strip()
                else:
                    tl = title_text.lower()
                    if any(w in tl for w in ["combat", "encounter", "fight", "battle", "monster", "ambush"]):
                        step_type = "Combat / Encounter"
                    elif any(w in tl for w in ["npc", "social", "dialogue", "conversation", "parley"]):
                        step_type = "Social / NPC"
                    elif any(w in tl for w in ["clue", "secret", "discovery", "lore", "mystery"]):
                        step_type = "Secret / Clue"
                    elif any(w in tl for w in ["hazard", "trap", "dilemma", "obstacle", "environmental"]):
                        step_type = "Hazard / Dilemma"
                    elif "start" in tl:
                        step_type = "Strong Start"
                    elif "hook" in tl:
                        step_type = "Side Hook"
                    elif any(w in tl for w in ["location", "exploration", "ruin", "dungeon", "temple"]):
                        step_type = "Exploration / Location"

                current_card = {
                    "id": f"card-{uuid.uuid4().hex[:8]}",
                    "step_type": step_type,
                    "title": title_text.strip() or f"Scene {len(cards) + 1}",
                    "description": "",
                    "mechanical_notes": "",
                    "prompt": ""
                }
                continue

        if current_card:
            desc_lines.append(line)
        else:
            if stripped.startswith("- ") or stripped.startswith("* ") or re.match(r'^\d+\.', stripped):
                clean_bullet = re.sub(r'^(?:[-*]|\d+\.)\s*', '', stripped)
                if clean_bullet:
                    cards.append({
                        "id": f"card-{uuid.uuid4().hex[:8]}",
                        "step_type": "Potential Scene",
                        "title": clean_bullet[:50] + ("..." if len(clean_bullet) > 50 else ""),
                        "description": clean_bullet,
                        "mechanical_notes": "",
                        "prompt": ""
                    })

    if current_card:
        finalize_card(current_card, desc_lines)

    return cards

@router.get("/prep-boards/{campaign_id}", status_code=status.HTTP_200_OK)
def list_saved_prep_boards(campaign_id: str, db: Session = Depends(get_db)):
    """Lists all saved session prep board snapshots for a campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    boards = db.query(SessionPrepBoard).filter_by(campaign_id=campaign.id).order_by(SessionPrepBoard.created_at.desc()).all()
    res = []
    for pb in boards:
        card_list = pb.cards if isinstance(pb.cards, list) else []
        notes_str = pb.notes or ""
        snippet = (notes_str[:80] + "...") if len(notes_str) > 80 else notes_str
        res.append({
            "id": str(pb.id),
            "campaign_id": str(pb.campaign_id),
            "title": pb.title,
            "notes": notes_str,
            "notes_snippet": snippet,
            "card_count": len(card_list),
            "compiled_one_pager": pb.compiled_one_pager or "",
            "created_at": pb.created_at.isoformat() if pb.created_at else None,
            "updated_at": pb.updated_at.isoformat() if pb.updated_at else None
        })
    return {"success": True, "boards": res}

@router.post("/prep-boards/save", status_code=status.HTTP_201_CREATED)
def save_prep_board_snapshot(payload: SavePrepBoardRequest, db: Session = Depends(get_db)):
    """Saves the current scratchpad cards or provided cards as a persistent prep board snapshot."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    cards = payload.cards
    notes = payload.notes or ""
    compiled_md = payload.compiled_one_pager or ""

    if cards is None and campaign.brainstorm_state:
        try:
            state_data = json.loads(campaign.brainstorm_state)
            cards = state_data.get("cards", [])
            if not notes:
                notes = state_data.get("notes", "")
            if not compiled_md:
                compiled_md = state_data.get("compiled_one_pager", "")
        except Exception:
            cards = []

    if cards is None:
        cards = []

    if not compiled_md and cards:
        compiled_md = _format_cards_to_markdown(cards, campaign.name)

    title = payload.title.strip() if payload.title and payload.title.strip() else f"Prep Board - {datetime.now().strftime('%Y-%m-%d %H:%M')}"

    board = SessionPrepBoard(
        id=uuid.uuid4(),
        campaign_id=campaign.id,
        title=title,
        notes=notes,
        cards=cards,
        compiled_one_pager=compiled_md
    )
    db.add(board)
    db.commit()

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as ex:
        print(f"Warning: sync_campaign_to_disk in save_prep_board_snapshot: {ex}")

    return {
        "success": True,
        "message": f"Saved prep board snapshot '{title}'.",
        "board": {
            "id": str(board.id),
            "title": board.title,
            "card_count": len(cards),
            "created_at": board.created_at.isoformat() if board.created_at else None
        }
    }

@router.post("/prep-boards/load", status_code=status.HTTP_200_OK)
def load_saved_prep_board(payload: LoadPrepBoardRequest, db: Session = Depends(get_db)):
    """Loads a saved prep board snapshot into the active scratchpad state."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    board = db.query(SessionPrepBoard).filter_by(id=uuid.UUID(payload.board_id), campaign_id=campaign.id).first()
    if not board:
        raise HTTPException(status_code=404, detail="Saved prep board snapshot not found.")

    cards = board.cards if isinstance(board.cards, list) else []
    notes = board.notes or ""
    compiled_md = board.compiled_one_pager or _format_cards_to_markdown(cards, campaign.name)

    state_dict = {
        "notes": notes,
        "cards": cards,
        "compiled_one_pager": compiled_md
    }
    campaign.brainstorm_state = json.dumps(state_dict)
    db.commit()

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as ex:
        print(f"Warning: sync_campaign_to_disk in load_saved_prep_board: {ex}")

    return {
        "success": True,
        "title": board.title,
        "cards": cards,
        "notes": notes,
        "compiled_one_pager": compiled_md
    }

@router.delete("/prep-boards/{board_id}", status_code=status.HTTP_200_OK)
def delete_saved_prep_board(board_id: str, db: Session = Depends(get_db)):
    """Deletes a saved prep board snapshot to maintain a lean database."""
    board = db.query(SessionPrepBoard).filter_by(id=uuid.UUID(board_id)).first()
    if not board:
        raise HTTPException(status_code=404, detail="Saved prep board not found.")

    camp_id = str(board.campaign_id)
    title = board.title
    db.delete(board)
    db.commit()

    try:
        sync_campaign_to_disk(camp_id, db)
    except Exception as ex:
        print(f"Warning: sync_campaign_to_disk in delete_saved_prep_board: {ex}")

    return {"success": True, "message": f"Successfully deleted prep board snapshot '{title}'."}

@router.post("/prep-boards/import-markdown", status_code=status.HTTP_200_OK)
def import_markdown_to_prep_board(payload: ImportMarkdownRequest, db: Session = Depends(get_db)):
    """Parses session prep Markdown into cards, optionally replacing active scratchpad and archiving as a board."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    if not payload.markdown_text or not payload.markdown_text.strip():
        raise HTTPException(status_code=400, detail="Markdown content cannot be empty.")

    parsed_cards = parse_markdown_to_prep_cards(payload.markdown_text)
    if not parsed_cards:
        raise HTTPException(status_code=400, detail="Could not extract any prep cards from the provided Markdown.")

    existing_cards = []
    persisted_notes = ""
    if not payload.replace_active and campaign.brainstorm_state:
        try:
            prev_state = json.loads(campaign.brainstorm_state)
            existing_cards = prev_state.get("cards", [])
            persisted_notes = prev_state.get("notes", "")
        except Exception:
            existing_cards = []

    final_cards = existing_cards + parsed_cards if not payload.replace_active else parsed_cards
    compiled_md = _format_cards_to_markdown(final_cards, campaign.name)

    state_dict = {
        "notes": persisted_notes,
        "cards": final_cards,
        "compiled_one_pager": compiled_md
    }
    campaign.brainstorm_state = json.dumps(state_dict)

    saved_board_id = None
    if payload.board_title and payload.board_title.strip():
        board = SessionPrepBoard(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            title=payload.board_title.strip(),
            notes=persisted_notes,
            cards=final_cards,
            compiled_one_pager=compiled_md
        )
        db.add(board)
        saved_board_id = str(board.id)

    db.commit()

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as ex:
        print(f"Warning: sync_campaign_to_disk in import_markdown_to_prep_board: {ex}")

    return {
        "success": True,
        "cards": final_cards,
        "card_count": len(final_cards),
        "imported_count": len(parsed_cards),
        "compiled_one_pager": compiled_md,
        "saved_board_id": saved_board_id
    }


@router.post("/brainstorm/detect-monsters", status_code=status.HTTP_200_OK)
def detect_card_monsters(payload: DetectMonstersRequest, db: Session = Depends(get_db)):
    """Detects distinct monsters in a prep card and checks existing Bestiary entities."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    # Fetch existing monsters in this campaign's Bestiary
    existing_entities = db.query(Entity).filter_by(campaign_id=payload.campaign_id).all()
    existing_map = {e.name.lower().strip(): str(e.id) for e in existing_entities if e.name}
    existing_names = [e.name.strip() for e in existing_entities if e.name]

    try:
        smith_info = compile_agent_system_prompt(payload.campaign_id, "the_smith", db)
        smith_prompt = smith_info.get("compiled_prompt")
    except Exception:
        smith_prompt = None

    campaign_context = {
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset
    }

    gm_assistant = GMAssistantAgent(smith_system_prompt=smith_prompt, api_key=resolve_campaign_api_key(campaign))
    detected = gm_assistant.detect_monsters_in_prep_card(campaign_context, payload.card, existing_names)

    # Attach entity_id for matched monsters
    for m in detected:
        m_name = (m.get("matched_bestiary_name") or m.get("name") or "").lower().strip()
        if m_name in existing_map:
            m["entity_id"] = existing_map[m_name]
            m["in_bestiary"] = True
        else:
            m["entity_id"] = None

    return {"success": True, "monsters": detected}

@router.post("/brainstorm/forge-card-monster", status_code=status.HTTP_201_CREATED)
def forge_card_monster(payload: ForgeCardMonsterRequest, db: Session = Depends(get_db)):
    """Forges a standalone stat block for a monster in a prep card or links an existing Bestiary entry."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    m_name = payload.monster_name.strip()
    m_cr = payload.cr or "1"

    # Check if existing entity can be reused
    existing = None
    if not payload.force_new:
        existing = db.query(Entity).filter(
            Entity.campaign_id == payload.campaign_id,
            Entity.name.ilike(m_name)
        ).first()
        if existing:
            sb = existing.stat_block or {}
            vtt = sb.get("vtt_markdown") or ""
            actions = sb.get("actions") or []
            is_hollow = (not actions) and (sb.get("ac") == 10) and (sb.get("hp") == 10) and ("ACTIONS" not in vtt.upper())
            if not is_hollow:
                return {
                    "success": True,
                    "reused": True,
                    "entity_id": str(existing.id),
                    "name": existing.name,
                    "cr": str(sb.get("cr", m_cr)),
                    "stat_block": sb,
                    "vtt_markdown": vtt
                }

    # Generate via The Smith
    try:
        smith_info = compile_agent_system_prompt(payload.campaign_id, "the_smith", db)
        smith_prompt = smith_info.get("compiled_prompt")
    except Exception:
        smith_prompt = None

    campaign_context = {
        "name": campaign.name,
        "party_level": campaign.party_level,
        "active_ruleset": campaign.active_ruleset
    }

    gm_assistant = GMAssistantAgent(smith_system_prompt=smith_prompt, api_key=resolve_campaign_api_key(campaign))
    stat_block = gm_assistant.forge_single_monster_for_card(campaign_context, payload.card, m_name, m_cr, db)
    if isinstance(stat_block, dict) and "entity_type" not in stat_block:
        stat_block["entity_type"] = "monster"

    # Ensure vtt_markdown and physical_description exist cleanly
    from routes.mechanics import extract_cr_and_vtt
    desc = (stat_block.get("physical_description") or "").strip()
    if not desc or "Encounter adversary from prep beat" in desc:
        desc = f"A distinctive {stat_block.get('size', 'Medium').lower()} {stat_block.get('type', 'creature')} known as the {m_name}, radiating an unmistakable presence."
        stat_block["physical_description"] = desc

    target_entity = existing if existing else Entity(
        id=uuid.uuid4(),
        campaign_id=payload.campaign_id,
        name=m_name,
        status="Prepped",
        hidden_secrets=f"Prep Card: {payload.card.get('title', '')} ({payload.card.get('step_type', '')})"
    )

    # If updating an existing entity, preserve all existing visual asset paths
    if existing and existing.stat_block:
        old_sb = existing.stat_block
        for asset_key in ["portrait_url", "token_url", "local_portrait_url", "local_token_url", "cloud_portrait_url", "cloud_token_url", "entity_type"]:
            if asset_key in old_sb and asset_key not in stat_block:
                stat_block[asset_key] = old_sb[asset_key]

    target_entity.stat_block = stat_block
    target_entity.description = desc
    if not existing:
        db.add(target_entity)
    db.commit()
    db.refresh(target_entity)

    cr, vtt = extract_cr_and_vtt(target_entity)
    if not stat_block.get("vtt_markdown"):
        stat_block["vtt_markdown"] = vtt
        target_entity.stat_block = stat_block
        db.commit()

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as ex:
        print(f"Warning: sync_campaign_to_disk failed in forge_card_monster: {ex}")

    return {
        "success": True,
        "reused": False,
        "entity_id": str(target_entity.id),
        "name": target_entity.name,
        "cr": cr,
        "stat_block": stat_block,
        "vtt_markdown": stat_block.get("vtt_markdown", vtt)
    }

class StoryNodeResponse(BaseModel):
    id: str
    campaign_id: str
    name: str
    region: Optional[str] = None
    status: Optional[str] = None
    is_major: Optional[bool] = None
    description: Optional[str] = None
    active_threats: List[Any] = []
    created_at: Optional[str] = None

class StoryNodeCreateRequest(BaseModel):
    campaign_id: str
    name: str
    region: Optional[str] = "Unknown"
    status: Optional[str] = "Active"
    description: Optional[str] = ""
    active_threats: Optional[List[Any]] = []

class StoryNodeUpdateRequest(BaseModel):
    name: Optional[str] = None
    region: Optional[str] = None
    status: Optional[str] = None
    is_major: Optional[bool] = None
    description: Optional[str] = None
    active_threats: Optional[List[Any]] = None

def serialize_story_node(sn: StoryNode) -> Dict[str, Any]:
    return {
        "id": str(sn.id),
        "campaign_id": str(sn.campaign_id),
        "name": sn.name,
        "is_major": bool(sn.is_major) if hasattr(sn, "is_major") and sn.is_major is not None else False,
        "region": sn.region or "Unknown",
        "status": sn.status or "Active",
        "description": sn.description or "",
        "active_threats": sn.active_threats or [],
        "created_at": sn.created_at.isoformat() if getattr(sn, "created_at", None) else None
    }

@router.get("/nodes/{campaign_id}", response_model=List[StoryNodeResponse])
def get_story_nodes(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches all locations and story nodes for a campaign, ordered by starred first, then newest first."""
    nodes = db.query(StoryNode).filter_by(campaign_id=campaign_id).order_by(StoryNode.is_major.desc(), StoryNode.created_at.desc()).all()
    return [serialize_story_node(n) for n in nodes]

@router.post("/nodes", response_model=StoryNodeResponse, status_code=status.HTTP_201_CREATED)
def create_story_node(payload: StoryNodeCreateRequest, db: Session = Depends(get_db)):
    """Creates a new location / story node in campaign memory."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    node = StoryNode(
        id=uuid.uuid4(),
        campaign_id=payload.campaign_id,
        name=payload.name.strip(),
        region=payload.region.strip() if payload.region else "Unknown",
        status=payload.status.strip() if payload.status else "Active",
        description=payload.description.strip() if payload.description else "",
        active_threats=payload.active_threats or []
    )
    db.add(node)
    db.commit()
    db.refresh(node)

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after create_story_node: {e}")

    return serialize_story_node(node)

@router.put("/nodes/{node_id}", response_model=StoryNodeResponse)
def update_story_node(node_id: str, payload: StoryNodeUpdateRequest, db: Session = Depends(get_db)):
    """Updates an existing location / story node."""
    node = db.query(StoryNode).filter_by(id=node_id).first()
    if not node:
        raise HTTPException(status_code=404, detail="Story node not found.")

    if payload.name is not None:
        node.name = payload.name.strip()
    if payload.region is not None:
        node.region = payload.region.strip()
    if payload.status is not None:
        node.status = payload.status.strip()
    if payload.description is not None:
        node.description = payload.description.strip()
    if payload.active_threats is not None:
        node.active_threats = payload.active_threats
    if payload.is_major is not None:
        node.is_major = payload.is_major

    db.commit()
    db.refresh(node)

    try:
        sync_campaign_to_disk(str(node.campaign_id), db)
    except Exception as e:
        print(f"Failed to sync campaign disk after update_story_node: {e}")

    return serialize_story_node(node)

@router.delete("/nodes/{node_id}")
def delete_story_node(node_id: str, db: Session = Depends(get_db)):
    """Deletes a location / story node."""
    node = db.query(StoryNode).filter_by(id=node_id).first()
    if not node:
        raise HTTPException(status_code=404, detail="Story node not found.")

    cid = str(node.campaign_id)
    name = node.name
    db.delete(node)
    db.commit()

    try:
        sync_campaign_to_disk(cid, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after delete_story_node: {e}")

    return {"success": True, "message": f"Successfully deleted location/node '{name}'."}


# --- Major Campaign Information Nodes CRUD ---

class MajorInfoResponse(BaseModel):
    id: str
    campaign_id: str
    title: str
    category: str
    content: str
    created_at: Optional[str] = None

class MajorInfoCreateRequest(BaseModel):
    campaign_id: str
    title: str
    category: Optional[str] = "Setting"
    content: str

class MajorInfoUpdateRequest(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    content: Optional[str] = None

def serialize_major_info(mi: MajorCampaignInfo) -> Dict[str, Any]:
    return {
        "id": str(mi.id),
        "campaign_id": str(mi.campaign_id),
        "title": mi.title,
        "category": mi.category or "Setting",
        "content": mi.content or "",
        "created_at": mi.created_at.isoformat() if getattr(mi, "created_at", None) else None
    }

@router.get("/major-info/{campaign_id}", response_model=List[MajorInfoResponse])
def get_major_info_nodes(campaign_id: str, db: Session = Depends(get_db)):
    """Fetches all major campaign info nodes ordered newest first."""
    info_nodes = db.query(MajorCampaignInfo).filter_by(campaign_id=campaign_id).order_by(MajorCampaignInfo.created_at.desc()).all()
    return [serialize_major_info(n) for n in info_nodes]

@router.post("/major-info", response_model=MajorInfoResponse, status_code=status.HTTP_201_CREATED)
def create_major_info_node(payload: MajorInfoCreateRequest, db: Session = Depends(get_db)):
    """Creates a new major campaign info node."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    node = MajorCampaignInfo(
        id=uuid.uuid4(),
        campaign_id=payload.campaign_id,
        title=payload.title.strip(),
        category=payload.category.strip() if payload.category else "Setting",
        content=payload.content.strip()
    )
    db.add(node)
    db.commit()
    db.refresh(node)

    try:
        sync_campaign_to_disk(payload.campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after create_major_info: {e}")

    return serialize_major_info(node)

@router.put("/major-info/{info_id}", response_model=MajorInfoResponse)
def update_major_info_node(info_id: str, payload: MajorInfoUpdateRequest, db: Session = Depends(get_db)):
    """Updates an existing major campaign info node."""
    node = db.query(MajorCampaignInfo).filter_by(id=info_id).first()
    if not node:
        raise HTTPException(status_code=404, detail="Major info node not found.")

    if payload.title is not None:
        node.title = payload.title.strip()
    if payload.category is not None:
        node.category = payload.category.strip()
    if payload.content is not None:
        node.content = payload.content.strip()

    db.commit()
    db.refresh(node)

    try:
        sync_campaign_to_disk(str(node.campaign_id), db)
    except Exception as e:
        print(f"Failed to sync campaign disk after update_major_info: {e}")

    return serialize_major_info(node)

@router.delete("/major-info/{info_id}")
def delete_major_info_node(info_id: str, db: Session = Depends(get_db)):
    """Deletes a major campaign info node."""
    node = db.query(MajorCampaignInfo).filter_by(id=info_id).first()
    if not node:
        raise HTTPException(status_code=404, detail="Major info node not found.")

    cid = str(node.campaign_id)
    title = node.title
    db.delete(node)
    db.commit()

    try:
        sync_campaign_to_disk(cid, db)
    except Exception as e:
        print(f"Failed to sync campaign disk after delete_major_info: {e}")

    return {"success": True, "message": f"Successfully deleted major campaign info node '{title}'."}
