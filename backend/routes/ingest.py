from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from sqlalchemy.orm import Session
from decimal import Decimal
import json
import os
import time
from pydantic import BaseModel
from typing import List, Optional, Dict

from db.database import get_db
from db.models import Campaign, Player, Entity, StoryNode, SessionLog, AgentDirective
from schemas.schemas import TranscriptRequest, TranscriptResponse
from routes.chat import compile_campaign_memory
from agents.gm_assistant import GMAssistantAgent
from services.keychain import resolve_campaign_api_key

router = APIRouter(prefix="/api/ingest", tags=["Ingest"])

@router.post("/transcript", response_model=TranscriptResponse, status_code=status.HTTP_201_CREATED)
async def ingest_transcript(payload: TranscriptRequest, db: Session = Depends(get_db)):
    """Intake endpoint for raw session transcripts.
    Fetches the campaign's active directives from the database, runs the parsing,
    computes 5.5e scaling and variance, generates visuals, and updates the database.
    """
    try:
        # 1. Resolve Campaign
        campaign = None
        if payload.campaign_id:
            campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
            if not campaign:
                raise HTTPException(status_code=404, detail="Campaign not found.")
        
        # Fallback to transcript name matching, first active campaign, or generic Default Campaign
        if not campaign:
            campaign_name = None
            for line in payload.transcript.split("\n"):
                if "campaign name:" in line.lower():
                    candidate_name = line.split(":", 1)[-1].strip()
                    if candidate_name:
                        campaign_name = candidate_name
                        break

            if campaign_name:
                campaign = db.query(Campaign).filter_by(name=campaign_name).first()
            else:
                campaign = db.query(Campaign).first()

            if not campaign:
                campaign = Campaign(
                    name=campaign_name or "Default Campaign",
                    party_level="Tier 1 (Level 1)",
                    active_ruleset="D&D 5.5e (2024 Revision)"
                )
                db.add(campaign)
                db.commit()

        # 2. Retrieve Campaign Directives
        from services.prompt_compiler import compile_agent_system_prompt
        try:
            lore_info = compile_agent_system_prompt(str(campaign.id), "loremaster", db)
            lore_prompt = lore_info.get("compiled_prompt")
        except Exception:
            directives = db.query(AgentDirective).filter_by(campaign_id=campaign.id).all()
            prompt_dict = {d.agent_name: d.system_prompt for d in directives}
            lore_prompt = prompt_dict.get("loremaster") or prompt_dict.get("gm_assistant")

        # 3. Initialize Agents with dynamic system prompts
        gm_assistant = GMAssistantAgent(system_prompt=lore_prompt, api_key=resolve_campaign_api_key(campaign))
        

        # 4. Run Agent Tasks (Parallel execution for Coordinator & gm_assistant, narrative chaining to Artist)
        campaign_context = compile_campaign_memory(campaign.id, db, agent_name="coordinator", user_prompt="")
        
        # Inject context into transcripts so the agents aren't "blind"
        contextual_transcript = f"--- ACTIVE CAMPAIGN CONTEXT ---\n{campaign_context}\n\n--- SESSION TRANSCRIPT ---\n{payload.transcript}"

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            future_coord = executor.submit(gm_assistant.generate_narrative_recap, contextual_transcript)
            
            parsed_data = future_coord.result()
            narrative_data = parsed_data

        smith_data = smith.validate_and_scale_encounter(parsed_data, db)
        assets_data = artist.generate_asset_prompts(parsed_data, narrative_data=narrative_data)

        # Parse gold changes
        gold_txs = smith.parse_gold_transactions(payload.transcript)

        # 5. Update Players (Characters)
        for char_data in parsed_data.get("characters", []):
            name = char_data.get("name")
            class_level = char_data.get("class_level", "Level 8")
            active_state = char_data.get("active_state", "")

            player = db.query(Player).filter_by(campaign_id=campaign.id, character_name=name).first()
            state_item = {"active_state": active_state}
            
            if player:
                # ONLY update active narrative state, NEVER overwrite class_level or create new characters here!
                inv = list(player.inventory) if player.inventory else []
                inv = [item for item in inv if "active_state" not in item]
                inv.append(state_item)
                player.inventory = inv
            
            if player:
                for tx in gold_txs:
                    player.gold = max(Decimal("0.00"), player.gold + Decimal(str(tx["amount"])))
                    smith_data["warnings"].append(
                        f"Applied gold transaction to {name}: {tx['amount']} gp ({tx['reason']})"
                    )

            db.flush()

        # 6. Update Entities
        for se_data in smith_data.get("scaled_entities", []):
            name = se_data.get("name")
            cr = se_data.get("cr")
            
            stat_block = {
                "cr": cr,
                "adjusted_hp": se_data.get("adjusted_hp"),
                "adjusted_ac": se_data.get("adjusted_ac"),
                "adjusted_attack": se_data.get("adjusted_attack"),
                "adjusted_dpr": se_data.get("adjusted_dpr"),
                "mechanics": se_data.get("mechanics", [])
            }

            entity = db.query(Entity).filter_by(campaign_id=campaign.id, name=name).first()
            
            status_val = "Active"
            for orig_ent in parsed_data.get("entities", []):
                if orig_ent.get("name") == name:
                    status_val = orig_ent.get("status", "Active")
                    break

            if not entity:
                entity = Entity(
                    campaign_id=campaign.id,
                    name=name,
                    status=status_val,
                    stat_block=stat_block,
                    hidden_secrets="Scaffolded using active campaign settings."
                )
                db.add(entity)
            else:
                entity.status = status_val
                entity.stat_block = stat_block
            
            db.flush()

        # 7. Update Story Nodes
        for sn_data in parsed_data.get("story_nodes", []):
            name = sn_data.get("name")
            region = sn_data.get("region", "")
            status_val = sn_data.get("status", "Active")
            description = sn_data.get("description", "")
            threats = sn_data.get("active_threats", [])

            formatted_threats = [{"threat": t} if isinstance(t, str) else t for t in threats]

            node = db.query(StoryNode).filter_by(campaign_id=campaign.id, name=name).first()
            if not node:
                node = StoryNode(
                    campaign_id=campaign.id,
                    name=name,
                    region=region,
                    status=status_val,
                    description=description,
                    active_threats=formatted_threats
                )
                db.add(node)
            else:
                node.status = status_val
                node.description = description
                existing_threats = node.active_threats or []
                for ft in formatted_threats:
                    if ft not in existing_threats:
                        existing_threats.append(ft)
                node.active_threats = existing_threats

            db.flush()

        # 8. Create Session Log
        detected_intent = {
            "party_goals": parsed_data.get("session", {}).get("detected_intent", {}).get("party_goals", []),
            "ooc_filtered": True,
            "smith_warnings": smith_data.get("warnings", [])
        }

        session_log = db.query(SessionLog).filter_by(campaign_id=campaign.id, session_number=payload.session_number).first()
        if not session_log:
            session_log = SessionLog(
                campaign_id=campaign.id,
                session_number=payload.session_number,
                generated_recap=narrative_data.get("recap", ""),
                detected_intent=detected_intent
            )
            db.add(session_log)
        else:
            session_log.generated_recap = narrative_data.get("recap", "")
            session_log.detected_intent = detected_intent
        
        db.commit()


        # Sync to disk
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(campaign.id, db)
        except Exception as e:
            print(f"Failed to sync campaign to disk in ingest route: {e}")

        # Trigger background lore reconciliation
        recap_txt = narrative_data.get("recap", "")
        if recap_txt and len(recap_txt.strip()) > 50:
            try:
                from services.lore_reconciler import analyze_recap_for_lore_updates
                analyze_recap_for_lore_updates(str(campaign.id), payload.session_number, recap_txt, db)
            except Exception as e:
                print(f"Lore reconciliation background scan error in ingest route: {e}")

        # Compile response
        smith_validation_response = {
            "valid": smith_data.get("valid", True),
            "errors": smith_data.get("errors", []),
            "warnings": smith_data.get("warnings", []),
            "player_variance_table": smith_data.get("player_variance_table", "")
        }

        return {
            "success": True,
            "message": "Transcript processed successfully under active directives.",
            "campaign": {
                "name": campaign.name,
                "party_level": campaign.party_level,
                "active_ruleset": campaign.active_ruleset
            },
            "gm_assistant_recap": narrative_data.get("recap", ""),
            "smith_validation": smith_validation_response,
            "artist_assets": assets_data
        }

    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process and ingest transcript: {str(e)}"
        )

class GenerateRecapRequest(BaseModel):
    campaign_id: Optional[str] = None
    raw_notes: str
    recap_directive: Optional[str] = None
    title_directive: Optional[str] = None

class SaveRecapRequest(BaseModel):
    campaign_id: str
    session_number: str
    title: str
    recap: str

@router.post("/generate-recap")
async def generate_recap(payload: GenerateRecapRequest, db: Session = Depends(get_db)):
    """Generates a theatrical recap and 10 title options based on raw notes and custom directives."""
    api_key = None
    system_prompt = None
    if payload.campaign_id:
        campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
        if campaign:
            api_key = resolve_campaign_api_key(campaign)
            from services.prompt_compiler import compile_agent_system_prompt
            try:
                lore_info = compile_agent_system_prompt(str(campaign.id), "loremaster", db)
                system_prompt = lore_info.get("compiled_prompt")
            except Exception:
                directive_entry = db.query(AgentDirective).filter_by(campaign_id=campaign.id, agent_name="loremaster").first()
                if not directive_entry:
                    directive_entry = db.query(AgentDirective).filter_by(campaign_id=campaign.id, agent_name="gm_assistant").first()
                if directive_entry:
                    system_prompt = directive_entry.system_prompt
    
    # Unified directive: prioritize recap_directive if provided, otherwise title_directive
    unified_directive = payload.recap_directive or payload.title_directive or "Theatrical narrative continuity focusing on dramatic weight with zero mechanics, and 10 titles capturing pivotal events."

    try:
        from agents.gm_assistant import GMAssistantAgent
        agent = GMAssistantAgent(system_prompt=system_prompt, api_key=api_key)
        has_separate_title = bool(payload.title_directive and payload.recap_directive and payload.title_directive != payload.recap_directive)
        result = agent.generate_narrative_recap(
            transcript_text=payload.raw_notes,
            title_directive=payload.title_directive if has_separate_title else None,
            recap_directive=payload.recap_directive,
            directive=unified_directive
        )
        return {
            "recap": result.get("recap", ""),
            "titles": result.get("suggested_titles", [])
        }
    except Exception as e:
        print(f"Recap generation failed: {e}")

    # Offline Fallback Mode
    cleaned_notes = payload.raw_notes.strip()
    words = cleaned_notes.split()
    summary_snippet = " ".join(words[:20]) + "..." if len(words) > 20 else cleaned_notes
    
    recap = (
        f"Theatrical Recap (Offline Fallback):\n\n"
        f"Under a dramatic canvas, the party faced their destiny. Here are the chronicles of their deeds: "
        f"{summary_snippet} With courage in their hearts, they marched forward into the unknown."
    )
    
    base_titles = [
        "Echoes in the Ruins",
        "Shadows at the Crossroads",
        "The Iron Keep's Secret",
        "A Reckoning at Dawn",
        "Storm Over the Harbor",
        "Whispers in the Crypt",
        "Blades in the Fog",
        "The Fallen Banner",
        "Turning the Tide",
        "A Nat 20 Strike at Dawn"
    ]
    
    return {
        "recap": recap,
        "titles": base_titles
    }

@router.post("/save-recap", status_code=status.HTTP_201_CREATED)
async def save_recap(payload: SaveRecapRequest, db: Session = Depends(get_db)):
    """Saves the final theatrical recap and selected title to the database and syncs to disk."""
    try:
        campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found.")
            
        # Format the combined text with title at the top
        combined_recap = f"{payload.title}\n\n{payload.recap}"
        
        # Check if recap already exists for this session number
        log = db.query(SessionLog).filter_by(campaign_id=campaign.id, session_number=payload.session_number).first()
        if not log:
            import uuid
            log = SessionLog(
                id=str(uuid.uuid4()),
                campaign_id=campaign.id,
                session_number=payload.session_number,
                generated_recap=combined_recap,
                detected_intent={}
            )
            db.add(log)
            action = "created"
        else:
            log.generated_recap = combined_recap
            action = "updated"
            
        db.commit()

        try:
            from services.lore_reconciler import analyze_recap_for_lore_updates
            analyze_recap_for_lore_updates(str(campaign.id), str(payload.session_number), combined_recap, db)
        except Exception as e:
            print(f"Lore reconciliation error in save-recap route: {e}")
        
        # Sync to disk
        try:
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(campaign.id, db)
        except Exception as e:
            print(f"Failed to sync campaign to disk in save-recap route: {e}")
            
        return {
            "success": True,
            "message": f"Successfully {action} recap for Session {payload.session_number}."
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to save session recap: {str(e)}"
        )

# --- Discord Audio & Speaker Mapping Endpoints ---

class SaveSpeakerMappingsRequest(BaseModel):
    campaign_id: str
    speaker_mappings: Dict[str, str]

from sqlalchemy.orm.attributes import flag_modified

@router.post("/save-speaker-mappings")
async def save_speaker_mappings_endpoint(payload: SaveSpeakerMappingsRequest, db: Session = Depends(get_db)):
    """Saves Discord username to Character mapping matrix on Campaign and syncs player profiles."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    campaign.discord_speaker_mappings = payload.speaker_mappings or {}
    flag_modified(campaign, "discord_speaker_mappings")

    # Sync to Player records
    players = db.query(Player).filter_by(campaign_id=campaign.id).all()
    # Invert mapping matrix: char_name -> handle
    char_to_handle = {}
    for h, c in (payload.speaker_mappings or {}).items():
        if c and c not in ("DM", "IGNORE"):
            char_to_handle[c.strip().lower()] = h.strip()

    for p in players:
        p_name = p.character_name.strip().lower()
        if p_name in char_to_handle:
            p.discord_handle = char_to_handle[p_name]

    db.commit()
    db.refresh(campaign)

    try:
        from routes.campaigns import sync_campaign_to_disk
        sync_campaign_to_disk(campaign.id, db)
    except Exception as ex:
        print(f"[Speaker Mappings] Disk sync warning: {ex}")

    return {"success": True, "message": "Updated Discord speaker to character mappings."}


@router.get("/speaker-mappings/{campaign_id}")
async def get_speaker_mappings_endpoint(campaign_id: str, db: Session = Depends(get_db)):
    """Returns saved Discord speaker to character mappings for a campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        return {"speaker_mappings": {}}
    return {"speaker_mappings": campaign.discord_speaker_mappings or {}}

@router.post("/start-audio-transcription")
async def start_audio_transcription_endpoint(
    campaign_id: str = Form(...),
    session_number: str = Form(...),
    audio_file: UploadFile = File(...),
    title_directive: str = Form(None),
    recap_directive: str = Form(None),
    db: Session = Depends(get_db)
):
    """Uploads session audio file, creates a Draft SessionLog, and launches low-priority background Whisper processing."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
        
    from services.app_paths import get_app_paths, is_path_within_root, sanitize_upload_filename
    uploads_dir = get_app_paths().uploads_dir
    os.makedirs(uploads_dir, exist_ok=True)
    
    timestamp = int(time.time())
    clean_name = sanitize_upload_filename(audio_file.filename, "audio.wav")
    safe_filename = f"audio_sess{session_number}_{timestamp}_{clean_name}"
    filepath = os.path.abspath(os.path.join(uploads_dir, safe_filename))
    if not is_path_within_root(filepath, uploads_dir):
        raise HTTPException(status_code=400, detail="Invalid audio upload path.")
    
    import shutil
    with open(filepath, "wb") as f:
        shutil.copyfileobj(audio_file.file, f)
        
    local_audio_url = f"/static/uploads/{safe_filename}"
    
    # Create draft SessionLog entry
    import uuid
    is_zip = audio_file.filename.lower().endswith(".zip")
    initial_recap = f"Session {session_number} Craig Multi-Track audio processing in progress..." if is_zip else f"Session {session_number} Audio Transcription in progress..."
    log = SessionLog(
        id=str(uuid.uuid4()),
        campaign_id=campaign.id,
        session_number=session_number,
        generated_recap=initial_recap,
        detected_intent={},
        is_draft=True,
        audio_file_path=filepath,
        transcription_status="transcribing",
        transcription_progress=5
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    
    # Trigger low-priority background Whisper worker
    from services.whisper_service import run_async_whisper_transcription
    mappings = campaign.discord_speaker_mappings or {}
    run_async_whisper_transcription(log.id, filepath, mappings, title_directive, recap_directive)
    
    return {
        "success": True,
        "session_log_id": log.id,
        "session_number": session_number,
        "local_audio_url": local_audio_url,
        "is_zip": is_zip,
        "message": f"Session {session_number} audio uploaded. Background Whisper transcription started in low-resource mode."
    }

@router.post("/inspect-craig-zip")
async def inspect_craig_zip_endpoint(
    audio_file: UploadFile = File(...)
):
    """Inspects a Craig Bot multi-track zip archive without transcribing, extracting the active Discord handles from info.txt and filenames."""
    import zipfile
    import io
    import re

    try:
        content = await audio_file.read()
        z = zipfile.ZipFile(io.BytesIO(content))
        
        detected_handles = []
        guild = ""
        channel = ""
        requester = ""

        # 1. Parse info.txt if present
        if "info.txt" in z.namelist():
            try:
                info_text = z.read("info.txt").decode("utf-8", errors="ignore")
                in_tracks = False
                for line in info_text.splitlines():
                    clean_l = line.strip()
                    if clean_l.startswith("Guild:"):
                        guild = clean_l.split("Guild:")[-1].strip()
                    elif clean_l.startswith("Channel:"):
                        channel = clean_l.split("Channel:")[-1].strip()
                    elif clean_l.startswith("Requester:"):
                        requester = clean_l.split("Requester:")[-1].strip()
                    elif clean_l.startswith("Tracks:"):
                        in_tracks = True
                        continue
                    elif in_tracks and clean_l:
                        m = re.match(r"^\s*([^\(\)]+?)(?:#\d+)?\s*(?:\((\d+)\))?$", clean_l)
                        if m:
                            handle = m.group(1).strip()
                            formatted = f"@{handle.lstrip('@')}"
                            if formatted not in detected_handles:
                                detected_handles.append(formatted)
            except Exception as ex:
                print(f"[InspectCraig] info.txt parse error: {ex}")

        # 2. Inspect audio file names as fallback or augmentation
        audio_extensions = (".aac", ".flac", ".wav", ".ogg", ".mp3", ".m4a")
        for fname in z.namelist():
            ext = os.path.splitext(fname)[1].lower()
            if ext in audio_extensions:
                base = os.path.basename(fname)
                m = re.match(r"^\d+[\-_](.+?)\.[a-zA-Z0-9]+$", base)
                if m:
                    raw_h = m.group(1).strip()
                    formatted = f"@{raw_h.lstrip('@')}"
                    if formatted not in detected_handles:
                        detected_handles.append(formatted)
                else:
                    raw_base = os.path.splitext(base)[0].strip()
                    if raw_base and not raw_base.isdigit():
                        formatted = f"@{raw_base.lstrip('@')}"
                        if formatted not in detected_handles:
                            detected_handles.append(formatted)

        return {
            "success": True,
            "detected_handles": detected_handles,
            "guild": guild,
            "channel": channel,
            "requester": requester,
            "file_count": len(z.namelist())
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to inspect zip archive: {str(e)}"
        )

@router.get("/transcription-status/{session_log_id}")
async def get_transcription_status(session_log_id: str, db: Session = Depends(get_db)):
    """Polls progress for an ongoing low-priority background Whisper job."""
    log = db.query(SessionLog).filter_by(id=session_log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="SessionLog not found.")
        
    return {
        "success": True,
        "session_log_id": log.id,
        "session_number": log.session_number,
        "transcription_status": log.transcription_status,
        "transcription_progress": log.transcription_progress,
        "is_draft": log.is_draft,
        "recap": log.generated_recap
    }

@router.post("/publish-session-log/{session_log_id}")
async def publish_session_log(session_log_id: str, db: Session = Depends(get_db)):
    """Marks a draft session log as canon (is_draft=False) and syncs campaign state to disk."""
    log = db.query(SessionLog).filter_by(id=session_log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="SessionLog not found.")
        
    log.is_draft = False
    log.transcription_status = "completed"
    log.transcription_progress = 100
    db.commit()
    
    try:
        from routes.campaigns import sync_campaign_to_disk
        sync_campaign_to_disk(log.campaign_id, db)
    except Exception as e:
        print(f"Failed to sync campaign to disk: {e}")
        
    return {"success": True, "message": f"Session {log.session_number} recap published to canon!"}


# --- Discord Bot Controls Endpoints ---

discord_router = APIRouter(prefix="/api/discord", tags=["Discord Bot"])

class DiscordJoinRequest(BaseModel):
    campaign_id: str
    channel_id: str

class DiscordRecordRequest(BaseModel):
    campaign_id: str
    session_number: Optional[str] = "1"

@discord_router.post("/join-channel")
def discord_join_channel(payload: DiscordJoinRequest, db: Session = Depends(get_db)):
    """Connects Discord Bot to specified voice channel."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    from config import settings
    from services.keychain import keychain_service
    effective_token = (
        campaign.discord_bot_token
        or settings.DISCORD_BOT_TOKEN
        or keychain_service.get_secret("DISCORD_BOT_TOKEN")
    )
    if not effective_token:
        raise HTTPException(status_code=400, detail="Discord bot token not configured for this campaign.")
    from services.discord_bot import discord_bot_manager
    return discord_bot_manager.join_voice_channel(payload.campaign_id, payload.channel_id, effective_token)

@discord_router.post("/leave-channel")
def discord_leave_channel():
    """Disconnects Discord Bot from voice channel."""
    from services.discord_bot import discord_bot_manager
    return discord_bot_manager.leave_voice_channel()

@discord_router.post("/start-recording")
def discord_start_recording(payload: DiscordRecordRequest):
    """Begins recording live voice audio stream."""
    from services.discord_bot import discord_bot_manager
    return discord_bot_manager.start_recording(payload.campaign_id)

@discord_router.post("/stop-recording")
def discord_stop_recording(payload: DiscordRecordRequest, db: Session = Depends(get_db)):
    """Stops recording, saves raw per-user session audio, and marks data pending for manual processing."""
    from services.discord_bot import discord_bot_manager
    return discord_bot_manager.stop_recording(payload.campaign_id, payload.session_number or "1", db)

@discord_router.post("/process-last-recording")
def discord_process_last_recording(payload: DiscordRecordRequest, db: Session = Depends(get_db)):
    """Triggers per-user audio decoding and Whisper transcription for the last recorded session."""
    from services.discord_bot import discord_bot_manager
    return discord_bot_manager.process_pending_recording(payload.campaign_id, db)

@discord_router.get("/{campaign_id}/status")
def discord_bot_status(campaign_id: str, db: Session = Depends(get_db)):
    """Returns Discord bot connection and recording status for the campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    from config import settings
    from services.keychain import keychain_service
    has_token = bool(
        (campaign and campaign.discord_bot_token)
        or settings.DISCORD_BOT_TOKEN
        or keychain_service.get_secret("DISCORD_BOT_TOKEN")
    )
    from services.discord_bot import discord_bot_manager
    status_data = discord_bot_manager.get_status()
    status_data["has_token"] = has_token
    return status_data

class DiscordTokenRequest(BaseModel):
    token: str

@discord_router.post("/save-token")
@discord_router.post("/{campaign_id}/save-token")
def discord_save_token(
    payload: DiscordTokenRequest,
    campaign_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """Saves DISCORD_BOT_TOKEN securely to OS Keyring and updates runtime/campaign state."""
    token = payload.token.strip()
    if not token:
        raise HTTPException(status_code=400, detail="Token cannot be empty.")
    if token.isdigit():
        raise HTTPException(status_code=400, detail="That looks like a Voice Channel ID (all numbers). Please paste your long Bot Token from the Discord Developer Portal instead (e.g. MTU1...)." )

    os.environ["DISCORD_BOT_TOKEN"] = token
    from config import settings
    from services.keychain import keychain_service
    settings.DISCORD_BOT_TOKEN = token
    keychain_service.set_secret("DISCORD_BOT_TOKEN", token)

    # Persist to campaign if campaign_id provided
    if campaign_id:
        campaign = db.query(Campaign).filter_by(id=campaign_id).first()
        if campaign:
            campaign.discord_bot_token = token
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(campaign, "discord_bot_token")
            db.commit()
            from routes.campaigns import sync_campaign_to_disk
            sync_campaign_to_disk(campaign.id, db)

    return {"success": True, "message": "Discord Bot Token saved successfully!"}


import importlib
import importlib.util
import sys
import threading
import subprocess
from services.app_paths import get_app_paths
from services.whisper_service import get_recommended_whisper_model

_INSTALLATION_LOCK = threading.Lock()
_IS_INSTALLING_AUDIO_MODULE = False
_INSTALL_ERROR = None

@router.get("/audio-module-status")
def get_audio_module_status():
    """Checks whether faster-whisper and imageio-ffmpeg are installed and detects hardware profile."""
    paths = get_app_paths()
    if paths.opt_packages_dir not in sys.path:
        sys.path.insert(0, paths.opt_packages_dir)
    importlib.invalidate_caches()

    whisper_available = False
    cuda_available = False
    ffmpeg_available = False

    try:
        import faster_whisper
        whisper_available = True
    except ImportError:
        pass

    try:
        import ctranslate2
        if ctranslate2.get_cuda_device_count() > 0:
            cuda_available = True
    except Exception:
        pass

    try:
        import imageio_ffmpeg
        ffmpeg_available = bool(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        pass

    if not ffmpeg_available:
        import shutil
        ffmpeg_available = bool(shutil.which("ffmpeg") or os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ffmpeg.exe")))

    cpu_cores = os.cpu_count() or 4
    recommended_threads = max(1, cpu_cores - 2)

    return {
        "installed": whisper_available and ffmpeg_available,
        "whisper_available": whisper_available,
        "ffmpeg_available": ffmpeg_available,
        "cuda_available": cuda_available,
        "device": "cuda" if cuda_available else "cpu",
        "recommended_model": get_recommended_whisper_model(cuda_available),
        "cpu_cores": cpu_cores,
        "recommended_threads": recommended_threads,
        "is_installing": _IS_INSTALLING_AUDIO_MODULE,
        "install_error": _INSTALL_ERROR
    }

@router.post("/install-audio-module")
def install_audio_module():
    """Installs faster-whisper and imageio-ffmpeg into the active Python or portable opt_packages runtime."""
    global _IS_INSTALLING_AUDIO_MODULE, _INSTALL_ERROR

    with _INSTALLATION_LOCK:
        if _IS_INSTALLING_AUDIO_MODULE:
            return {"success": True, "message": "Installation is already in progress."}
        if importlib.util.find_spec("pip") is None:
            _INSTALL_ERROR = "pip is unavailable in this Python runtime. Use the latest installer or install faster-whisper and imageio-ffmpeg manually."
            return {"success": False, "message": _INSTALL_ERROR}
        _IS_INSTALLING_AUDIO_MODULE = True
        _INSTALL_ERROR = None

    def _installer():
        global _IS_INSTALLING_AUDIO_MODULE, _INSTALL_ERROR
        try:
            print("[AudioModule] Starting on-demand installation of imageio-ffmpeg and faster-whisper...")
            paths = get_app_paths()
            paths.ensure_dirs()
            cmd = [sys.executable, "-m", "pip", "install", "--no-cache-dir"]
            if paths.mode == "portable":
                cmd.extend(["--target", paths.opt_packages_dir, "--upgrade"])
            cmd.extend(["imageio-ffmpeg>=0.4.9", "faster-whisper>=1.0.0"])
            subprocess.run(cmd, capture_output=True, text=True, check=True)
            if paths.opt_packages_dir not in sys.path:
                sys.path.insert(0, paths.opt_packages_dir)
            importlib.invalidate_caches()
            print("[AudioModule] Successfully installed audio transcription packages.")
        except subprocess.CalledProcessError as e:
            err_tail = (e.stderr or str(e)).strip()[-400:]
            _INSTALL_ERROR = err_tail or f"pip exited with code {e.returncode}"
            print(f"[AudioModule] Installation error: {_INSTALL_ERROR}")
        except Exception as e:
            _INSTALL_ERROR = str(e)
            print(f"[AudioModule] Installation error: {e}")
        finally:
            with _INSTALLATION_LOCK:
                _IS_INSTALLING_AUDIO_MODULE = False

    t = threading.Thread(target=_installer, daemon=True)
    t.start()
    return {"success": True, "message": "Audio transcription module installation started in background."}




