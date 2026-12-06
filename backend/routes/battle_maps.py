import os
import uuid
import base64
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from pydantic import BaseModel, Field

from db.database import get_db
from db.models import Campaign, BattleMap, SessionPrepBoard
from routes.campaigns import sync_campaign_to_disk
from services.keychain import resolve_campaign_api_key
from services.battle_map_service import (
    derive_palette_slots,
    derive_palette_and_stamps,
    enhance_scene_prompt,
    refine_map_prompt_and_descriptors,
    copilot_audit_and_refine_map,
    compile_map_prompt,
    preprocess_conditioning_sketch,
    resolve_target_image_size,
    generate_live_candidates,
    synthesize_master_plate,
    process_final_vtt_map,
    render_battle_map_export_bytes,
    upload_battle_map_plate_to_cloud,
    revert_battle_map_plate_from_cloud,
    generate_read_aloud,
    enhance_inpaint_region_prompt,
    inpaint_battle_map_region,
    step_inpaint_history,
    submit_battle_map_batch,
    poll_battle_map_batch,
    cancel_battle_map_batch,
    archive_active_plate_to_history,
    filter_existing_plate_history,
    restore_plate_from_history,
    prune_battle_map_iterations_files,
    collect_protected_upload_urls,
    unlink_upload_urls_safely,
    _cancel_existing_batch_best_effort,
    BillingRequiredException,
    DEFAULT_PALETTE_SLOTS
)
from config import settings

router = APIRouter(prefix="/api/campaigns/{campaign_id}/battle-maps", tags=["Battle Maps"])

# --- Schemas ---

class EnhancePromptRequest(BaseModel):
    scene_prompt: str
    environment_type: Optional[str] = "outdoor"
    atmosphere: Optional[str] = "daylight"
    art_style: Optional[str] = "inked_watercolor"
    palette_tags: Optional[Dict[str, Any]] = None
    stamps_data: Optional[List[Dict[str, Any]]] = None

class EnhancePromptResponse(BaseModel):
    success: bool
    enhanced_prompt: str
    palette_tags: Optional[Dict[str, Any]] = None
    stamp_directives: Optional[Dict[str, str]] = None

class CopilotAuditRequest(BaseModel):
    scene_prompt: Optional[str] = ""
    palette_tags: Optional[Dict[str, Any]] = None
    stamps_data: Optional[List[Dict[str, Any]]] = None
    scene_stamps: Optional[List[Dict[str, Any]]] = None
    custom_stamps: Optional[List[Dict[str, Any]]] = None
    sketch_data_url: Optional[str] = None
    grid_width: int = 32
    grid_height: int = 32
    environment_type: Optional[str] = "outdoor"
    atmosphere: Optional[str] = "daylight"
    art_style: Optional[str] = "inked_watercolor"
    focus_action: Optional[str] = "audit_ambiguities"
    user_message: Optional[str] = ""
    chat_history: Optional[List[Dict[str, str]]] = None

class CopilotAuditResponse(BaseModel):
    success: bool
    mode: str
    reply: str
    proposal: Optional[Dict[str, Any]] = None

class PaletteGenerateRequest(BaseModel):
    scene_prompt: str
    art_style: str = "inked_watercolor"
    environment_type: Optional[str] = "outdoor"

class PaletteGenerateResponse(BaseModel):
    success: bool
    palette_tags: Dict[str, Any]
    scene_stamps: List[Dict[str, Any]] = []

class BattleMapCreate(BaseModel):
    name: str = "New Battle Map"
    grid_width: int = 32
    grid_height: int = 32
    grid_cell_size: int = 70
    art_style: str = "inked_watercolor"
    environment_type: Optional[str] = "outdoor"
    scene_prompt: Optional[str] = ""
    palette_tags: Optional[Dict[str, Any]] = None
    scene_stamps: Optional[List[Dict[str, Any]]] = None
    custom_stamps: Optional[List[Dict[str, Any]]] = None
    prep_card_id: Optional[str] = None

class BattleMapUpdate(BaseModel):
    name: Optional[str] = None
    grid_width: Optional[int] = None
    grid_height: Optional[int] = None
    grid_cell_size: Optional[int] = None
    art_style: Optional[str] = None
    scene_prompt: Optional[str] = None
    read_aloud_text: Optional[str] = None
    palette_tags: Optional[Dict[str, Any]] = None
    stamps_data: Optional[List[Dict[str, Any]]] = None
    scene_stamps: Optional[List[Dict[str, Any]]] = None
    custom_stamps: Optional[List[Dict[str, Any]]] = None
    atmosphere: Optional[str] = "daylight"
    environment_type: Optional[str] = None
    elevation_data: Optional[List[Dict[str, Any]]] = None
    render_mode: Optional[str] = "single_master"
    layers_json: Optional[Dict[str, Any]] = None
    sketch_data_url: Optional[str] = None
    prep_card_id: Optional[str] = None

class BattleMapResponse(BaseModel):
    id: str
    campaign_id: str
    prep_card_id: Optional[str] = None
    name: str
    grid_width: int
    grid_height: int
    grid_cell_size: int
    art_style: str
    environment_type: str = "outdoor"
    scene_prompt: Optional[str] = ""
    read_aloud_text: Optional[str] = ""
    palette_tags: Dict[str, Any]
    stamps_data: List[Dict[str, Any]]
    scene_stamps: List[Dict[str, Any]] = []
    custom_stamps: List[Dict[str, Any]] = []
    layers_json: Dict[str, Any]
    sketch_data_url: Optional[str] = None
    image_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    batch_job_id: Optional[str] = None
    batch_status: str = "none"
    batch_error: Optional[str] = None
    pending_batch_meta: Optional[Dict[str, Any]] = None
    export_webp_bytes: Optional[int] = None
    candidate_images: List[str]
    plate_history: List[Dict[str, Any]] = []
    cloud_image_url: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

class BattleMapCloudUploadRequest(BaseModel):
    include_grid: bool = True

class BattleMapCloudActionResponse(BaseModel):
    success: bool
    map_id: str
    cloud_image_url: Optional[str] = None
    message: str

class RenderLiveRequest(BaseModel):
    sketch_data_url: Optional[str] = None
    scene_prompt: Optional[str] = None
    art_style: Optional[str] = None
    palette_tags: Optional[Dict[str, Any]] = None
    stamps_data: Optional[List[Dict[str, Any]]] = None
    scene_stamps: Optional[List[Dict[str, Any]]] = None
    custom_stamps: Optional[List[Dict[str, Any]]] = None
    atmosphere: Optional[str] = "daylight"
    environment_type: Optional[str] = "outdoor"
    elevation_data: Optional[List[Dict[str, Any]]] = None
    render_mode: Optional[str] = "single_master"
    strict_elevation_chokes: Optional[bool] = True
    resolution_tier: Optional[str] = "auto"

class RenderLiveResponse(BaseModel):
    success: bool
    candidates: List[str]
    prompt_used: str
    resolved_image_size: Optional[str] = None
    billing_required: bool = False
    message: str

class RenderBatchRequest(RenderLiveRequest):
    pass

class RenderBatchResponse(BaseModel):
    success: bool
    batch_job_id: Optional[str] = None
    batch_status: str = "none"
    resolved_image_size: Optional[str] = None
    prompt_used: str = ""
    billing_required: bool = False
    message: str

class BatchStatusResponse(BaseModel):
    batch_status: str = "none"
    batch_job_id: Optional[str] = None
    image_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    file_size_bytes: Optional[int] = None
    read_aloud_text: str = ""
    plate_history: List[Dict[str, Any]] = []
    batch_error: Optional[str] = None
    pending_batch_meta: Optional[Dict[str, Any]] = None
    message: str = ""

class SelectCandidateRequest(BaseModel):
    candidate_url: str
    atmosphere: Optional[str] = "daylight"
    environment_type: Optional[str] = "outdoor"

class SelectCandidateResponse(BaseModel):
    success: bool
    image_url: str
    thumbnail_url: str
    file_size_bytes: int
    read_aloud_text: str
    plate_history: List[Dict[str, Any]] = []

class SelectPlateRequest(BaseModel):
    image_url: Optional[str] = None
    plate_index: Optional[int] = None

class SelectPlateResponse(BaseModel):
    success: bool
    image_url: str
    thumbnail_url: Optional[str] = None
    export_webp_bytes: Optional[int] = None
    plate_history: List[Dict[str, Any]] = []
    inpaint_history_count: int = 0
    inpaint_redo_count: int = 0
    message: str

class PruneIterationsResponse(BaseModel):
    success: bool
    deleted_files: int
    freed_bytes: int
    plate_history: List[Dict[str, Any]] = []
    inpaint_history_count: int = 0
    inpaint_redo_count: int = 0
    message: str

class LinkPrepCardRequest(BaseModel):
    prep_card_id: str

class InpaintRegionRequest(BaseModel):
    col: int
    row: int
    width: int
    height: int
    region_prompt: str
    art_style: Optional[str] = None
    atmosphere: Optional[str] = "daylight"
    strict_elevation_chokes: Optional[bool] = True

class InpaintRegionResponse(BaseModel):
    success: bool
    image_url: str
    message: str
    inpaint_history_count: int = 0
    inpaint_redo_count: int = 0
    export_webp_bytes: Optional[int] = None

class EnhanceInpaintPromptRequest(BaseModel):
    col: int = Field(..., ge=0)
    row: int = Field(..., ge=0)
    width: int = Field(..., ge=1)
    height: int = Field(..., ge=1)
    region_prompt: Optional[str] = ""
    art_style: Optional[str] = "inked_watercolor"
    atmosphere: Optional[str] = "daylight"

class EnhanceInpaintPromptResponse(BaseModel):
    success: bool
    enhanced_prompt: str

class InpaintHistoryActionResponse(BaseModel):
    success: bool
    image_url: str
    inpaint_history_count: int
    inpaint_redo_count: int
    export_webp_bytes: Optional[int] = None
    message: str

# --- Endpoints ---

def _serialize_battle_map(bm: BattleMap) -> BattleMapResponse:
    """Serializes a BattleMap ORM instance into the API response model."""
    layers = bm.layers_json or {}
    return BattleMapResponse(
        id=str(bm.id),
        campaign_id=str(bm.campaign_id),
        prep_card_id=bm.prep_card_id,
        name=bm.name,
        grid_width=bm.grid_width,
        grid_height=bm.grid_height,
        grid_cell_size=bm.grid_cell_size,
        art_style=bm.art_style,
        environment_type=layers.get("environment_type", "outdoor"),
        scene_prompt=bm.scene_prompt or "",
        read_aloud_text=bm.read_aloud_text or "",
        palette_tags=bm.palette_tags or {},
        stamps_data=bm.stamps_data or [],
        scene_stamps=list(layers.get("scene_stamps") or []),
        custom_stamps=list(layers.get("custom_stamps") or []),
        layers_json=layers,
        sketch_data_url=bm.sketch_data_url,
        image_url=bm.image_url,
        thumbnail_url=bm.thumbnail_url,
        batch_job_id=bm.batch_job_id,
        batch_status=bm.batch_status or "none",
        batch_error=layers.get("batch_error"),
        pending_batch_meta=layers.get("pending_batch_meta"),
        export_webp_bytes=layers.get("export_webp_bytes"),
        candidate_images=bm.candidate_images or [],
        plate_history=filter_existing_plate_history(layers, active_image_url=bm.image_url),
        cloud_image_url=layers.get("cloud_image_url"),
        created_at=bm.created_at.isoformat() if getattr(bm, "created_at", None) else None,
        updated_at=bm.updated_at.isoformat() if getattr(bm, "updated_at", None) else None,
    )


@router.get("", response_model=List[BattleMapResponse])
def list_battle_maps(campaign_id: str, db: Session = Depends(get_db)):
    """Lists all saved battle maps for a campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    maps = db.query(BattleMap).filter_by(campaign_id=campaign.id).order_by(BattleMap.created_at.desc()).all()
    return [_serialize_battle_map(m) for m in maps]

@router.post("", response_model=BattleMapResponse, status_code=status.HTTP_201_CREATED)
def create_battle_map(campaign_id: str, payload: BattleMapCreate, db: Session = Depends(get_db)):
    """Creates a new battle map project."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    palette = payload.palette_tags if payload.palette_tags else DEFAULT_PALETTE_SLOTS

    bm = BattleMap(
        id=uuid.uuid4(),
        campaign_id=campaign.id,
        prep_card_id=payload.prep_card_id,
        name=payload.name.strip() or "New Battle Map",
        grid_width=max(10, min(70, payload.grid_width)),
        grid_height=max(10, min(70, payload.grid_height)),
        grid_cell_size=payload.grid_cell_size or 70,
        art_style=payload.art_style or "inked_watercolor",
        scene_prompt=payload.scene_prompt or "",
        palette_tags=palette,
        stamps_data=[],
        layers_json={
            "walls": [],
            "doors": [],
            "lights": [],
            "environment_type": payload.environment_type or "outdoor",
            "scene_stamps": list(payload.scene_stamps or []),
            "custom_stamps": list(payload.custom_stamps or []),
        },
        candidate_images=[]
    )
    db.add(bm)
    db.commit()
    db.refresh(bm)

    sync_campaign_to_disk(str(campaign.id), db)

    return _serialize_battle_map(bm)

@router.get("/{map_id}", response_model=BattleMapResponse)
def get_battle_map(campaign_id: str, map_id: str, db: Session = Depends(get_db)):
    """Retrieves a single battle map record."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    return _serialize_battle_map(bm)

def _merge_layer_metadata(
    bm: BattleMap,
    scene_stamps: Optional[List[Dict[str, Any]]] = None,
    custom_stamps: Optional[List[Dict[str, Any]]] = None,
    environment_type: Optional[str] = None,
) -> None:
    """Safely updates per-map layer metadata without clobbering history, redo, or cloud URLs."""
    if scene_stamps is None and custom_stamps is None and environment_type is None:
        return
    layers = dict(bm.layers_json or {})
    if scene_stamps is not None:
        layers["scene_stamps"] = list(scene_stamps)
    if custom_stamps is not None:
        layers["custom_stamps"] = list(custom_stamps)
    if environment_type is not None:
        layers["environment_type"] = str(environment_type).strip() or "outdoor"
    bm.layers_json = layers
    flag_modified(bm, "layers_json")


def _merge_scene_stamps(bm: BattleMap, scene_stamps: Optional[List[Dict[str, Any]]]) -> None:
    """Safely updates per-map AI scene stamps inside layers_json without clobbering history or cloud URLs."""
    _merge_layer_metadata(bm, scene_stamps=scene_stamps)


@router.put("/{map_id}", response_model=BattleMapResponse)
def update_battle_map(campaign_id: str, map_id: str, payload: BattleMapUpdate, db: Session = Depends(get_db)):
    """Updates battle map properties, sketch data, or tactical annotations."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    if payload.name is not None:
        bm.name = payload.name.strip() or bm.name
    if payload.grid_width is not None:
        bm.grid_width = max(10, min(70, payload.grid_width))
    if payload.grid_height is not None:
        bm.grid_height = max(10, min(70, payload.grid_height))
    if payload.grid_cell_size is not None:
        bm.grid_cell_size = payload.grid_cell_size
    if payload.art_style is not None:
        bm.art_style = payload.art_style
    if payload.scene_prompt is not None:
        bm.scene_prompt = payload.scene_prompt
    if payload.read_aloud_text is not None:
        bm.read_aloud_text = payload.read_aloud_text
    if payload.palette_tags is not None:
        bm.palette_tags = payload.palette_tags
    if payload.stamps_data is not None:
        bm.stamps_data = payload.stamps_data
    if payload.layers_json is not None:
        bm.layers_json = payload.layers_json
    _merge_layer_metadata(
        bm,
        scene_stamps=payload.scene_stamps,
        custom_stamps=payload.custom_stamps,
        environment_type=payload.environment_type,
    )
    if payload.sketch_data_url is not None:
        bm.sketch_data_url = payload.sketch_data_url
    if payload.prep_card_id is not None:
        bm.prep_card_id = payload.prep_card_id.strip() if isinstance(payload.prep_card_id, str) and payload.prep_card_id.strip() else None

    db.commit()
    db.refresh(bm)
    sync_campaign_to_disk(campaign_id, db)

    return _serialize_battle_map(bm)

@router.delete("/{map_id}")
def delete_battle_map(campaign_id: str, map_id: str, db: Session = Depends(get_db)):
    """Deletes a battle map and its associated local image files."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    api_key = resolve_campaign_api_key(campaign)
    _cancel_existing_batch_best_effort(bm, api_key)

    # Cleanup local files across active plate, candidates, inpaint stacks, and plate_history
    layers = bm.layers_json if isinstance(bm.layers_json, dict) else {}
    all_urls: List[Optional[str]] = (
        [bm.image_url, bm.thumbnail_url]
        + list(bm.candidate_images or [])
        + list(layers.get("inpaint_history") or [])
        + list(layers.get("inpaint_redo") or [])
        + list(layers.get("stale_plate_files") or [])
    )
    for entry in (layers.get("plate_history") or []):
        if isinstance(entry, dict):
            all_urls.extend([entry.get("image_url"), entry.get("thumbnail_url"), entry.get("candidate_url")])
    protected = collect_protected_upload_urls(db, exclude_map_id=str(bm.id))
    unlink_upload_urls_safely(all_urls, protected, battle_maps_only=True)

    db.delete(bm)
    db.commit()
    sync_campaign_to_disk(campaign_id, db)
    return {"success": True, "message": f"Battle map '{bm.name}' deleted successfully"}

@router.post("/enhance-prompt", response_model=EnhancePromptResponse)
def enhance_prompt_endpoint(campaign_id: str, payload: EnhancePromptRequest, db: Session = Depends(get_db)):
    """AI Cartographer assistant to enhance scene description, brush textures, and stamp directives."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    api_key = resolve_campaign_api_key(campaign)
    result = refine_map_prompt_and_descriptors(
        scene_prompt=payload.scene_prompt,
        palette_tags=payload.palette_tags,
        stamps_data=payload.stamps_data,
        environment_type=payload.environment_type or "outdoor",
        atmosphere=payload.atmosphere or "daylight",
        art_style=payload.art_style or "inked_watercolor",
        api_key=api_key
    )
    return EnhancePromptResponse(
        success=True,
        enhanced_prompt=result["enhanced_prompt"],
        palette_tags=result.get("palette_tags"),
        stamp_directives=result.get("stamp_directives")
    )

@router.post("/copilot-audit", response_model=CopilotAuditResponse)
def copilot_audit_endpoint(campaign_id: str, payload: CopilotAuditRequest, db: Session = Depends(get_db)):
    """Pre-render Cartographer Co-Pilot: asks probing audit questions or returns surgical descriptor patches."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    api_key = resolve_campaign_api_key(campaign)
    combined_scene_stamps = list(payload.scene_stamps or []) + list(payload.custom_stamps or [])
    result = copilot_audit_and_refine_map(
        scene_prompt=payload.scene_prompt or "",
        palette_tags=payload.palette_tags,
        stamps_data=payload.stamps_data,
        scene_stamps=combined_scene_stamps,
        sketch_data_url=payload.sketch_data_url,
        grid_width=max(10, min(70, payload.grid_width or 32)),
        grid_height=max(10, min(70, payload.grid_height or 32)),
        environment_type=payload.environment_type or "outdoor",
        atmosphere=payload.atmosphere or "daylight",
        art_style=payload.art_style or "inked_watercolor",
        focus_action=payload.focus_action or "audit_ambiguities",
        user_message=payload.user_message or "",
        chat_history=payload.chat_history,
        api_key=api_key,
    )
    return CopilotAuditResponse(
        success=True,
        mode=result.get("mode", "probe"),
        reply=result.get("reply", ""),
        proposal=result.get("proposal"),
    )

@router.post("/generate-palette", response_model=PaletteGenerateResponse)
def generate_palette(campaign_id: str, payload: PaletteGenerateRequest, db: Session = Depends(get_db)):
    """Derives 6-10 dynamic semantic palette slots and 4-8 scene stamps from the scene description."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    api_key = resolve_campaign_api_key(campaign)

    res = derive_palette_and_stamps(
        payload.scene_prompt,
        payload.art_style,
        environment_type=payload.environment_type or "outdoor",
        api_key=api_key,
    )
    return PaletteGenerateResponse(
        success=True,
        palette_tags=res["palette_tags"],
        scene_stamps=res.get("scene_stamps") or [],
    )

def _prepare_render_context(
    campaign_id: str,
    map_id: str,
    payload: RenderLiveRequest,
    db: Session,
) -> Dict[str, Any]:
    """Loads campaign/map, persists incoming canvas & descriptor edits, and compiles the rendering prompt."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    sketch_url = payload.sketch_data_url or bm.sketch_data_url
    scene_prompt = payload.scene_prompt if payload.scene_prompt is not None else bm.scene_prompt
    if not sketch_url and not scene_prompt:
        raise HTTPException(status_code=400, detail="Please provide either a scene description or a sketch blueprint to generate a battle map.")

    art_style = payload.art_style or bm.art_style
    palette_tags = payload.palette_tags or bm.palette_tags or DEFAULT_PALETTE_SLOTS
    stamps_data = payload.stamps_data if payload.stamps_data is not None else bm.stamps_data

    bm.sketch_data_url = sketch_url
    bm.scene_prompt = scene_prompt
    bm.art_style = art_style
    bm.palette_tags = palette_tags
    bm.stamps_data = stamps_data
    _merge_layer_metadata(
        bm,
        scene_stamps=payload.scene_stamps,
        custom_stamps=payload.custom_stamps,
        environment_type=payload.environment_type or "outdoor",
    )

    atmosphere = payload.atmosphere or "daylight"
    environment_type = payload.environment_type or "outdoor"
    elevation_data = payload.elevation_data or []

    sketch_bytes = preprocess_conditioning_sketch(
        sketch_url,
        palette_tags,
        stamps_data=stamps_data,
        grid_width=bm.grid_width,
        grid_height=bm.grid_height,
    )
    has_sketch = bool(sketch_bytes)

    compiled_prompt = compile_map_prompt(
        scene_prompt=scene_prompt or "",
        art_style=art_style,
        grid_width=bm.grid_width,
        grid_height=bm.grid_height,
        palette_tags=palette_tags,
        stamps_data=stamps_data,
        multi_candidate=False,
        atmosphere=atmosphere,
        environment_type=environment_type,
        elevation_data=elevation_data,
        has_sketch=has_sketch,
        strict_elevation_chokes=bool(payload.strict_elevation_chokes if payload.strict_elevation_chokes is not None else True),
        sketch_bytes=sketch_bytes,
    )

    api_key = resolve_campaign_api_key(campaign)
    return {
        "campaign": campaign,
        "bm": bm,
        "sketch_url": sketch_url,
        "palette_tags": palette_tags,
        "stamps_data": stamps_data,
        "atmosphere": atmosphere,
        "environment_type": environment_type,
        "compiled_prompt": compiled_prompt,
        "api_key": api_key,
    }


@router.post("/{map_id}/render-live", response_model=RenderLiveResponse)
def render_live_candidates(campaign_id: str, map_id: str, payload: RenderLiveRequest, db: Session = Depends(get_db)):
    """Synthesizes a full-resolution master battle map plate synchronously."""
    ctx = _prepare_render_context(campaign_id, map_id, payload, db)
    campaign = ctx["campaign"]
    bm = ctx["bm"]
    compiled_prompt = ctx["compiled_prompt"]
    api_key = ctx["api_key"]
    resolution_tier = payload.resolution_tier or "auto"
    resolved_size = resolve_target_image_size(
        bm.grid_width, bm.grid_height, resolution_tier=resolution_tier, is_batch=False
    )

    _cancel_existing_batch_best_effort(bm, api_key)

    try:
        candidates = generate_live_candidates(
            sketch_data_url=ctx["sketch_url"],
            prompt=compiled_prompt,
            campaign_id=str(campaign.id),
            grid_width=bm.grid_width,
            grid_height=bm.grid_height,
            api_key=api_key,
            render_mode="single_master",
            palette_tags=ctx["palette_tags"],
            stamps_data=ctx["stamps_data"],
            resolution_tier=resolution_tier,
        )
        layers = dict(bm.layers_json or {})
        active_cand = layers.get("active_candidate_url")
        stale = list(layers.get("stale_plate_files") or [])
        for old_c in (bm.candidate_images or []):
            if old_c and old_c != active_cand and old_c not in candidates and old_c not in stale:
                stale.append(old_c)
        layers["stale_plate_files"] = stale
        layers["last_render_meta"] = {"resolved_image_size": resolved_size, "mode": "live"}
        bm.layers_json = layers
        flag_modified(bm, "layers_json")
        bm.candidate_images = candidates
        db.commit()
        sync_campaign_to_disk(campaign_id, db)

        return RenderLiveResponse(
            success=True,
            candidates=candidates,
            prompt_used=compiled_prompt,
            resolved_image_size=resolved_size,
            billing_required=False,
            message=f"Successfully generated {resolved_size} master battle map!"
        )

    except BillingRequiredException as b_err:
        return RenderLiveResponse(
            success=False,
            candidates=[],
            prompt_used=compiled_prompt,
            resolved_image_size=resolved_size,
            billing_required=True,
            message=str(b_err)
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Battle map generation error: {str(e)}")


@router.post("/{map_id}/render-batch", response_model=RenderBatchResponse)
def render_batch_candidates(campaign_id: str, map_id: str, payload: RenderBatchRequest, db: Session = Depends(get_db)):
    """Queues an asynchronous Gemini Batch API battle map generation job (50% cost discount)."""
    ctx = _prepare_render_context(campaign_id, map_id, payload, db)
    bm = ctx["bm"]
    compiled_prompt = ctx["compiled_prompt"]
    api_key = ctx["api_key"]
    resolution_tier = payload.resolution_tier or "auto"

    try:
        res = submit_battle_map_batch(
            bm=bm,
            campaign_id=campaign_id,
            compiled_prompt=compiled_prompt,
            sketch_data_url=ctx["sketch_url"],
            palette_tags=ctx["palette_tags"],
            stamps_data=ctx["stamps_data"],
            atmosphere=ctx["atmosphere"],
            environment_type=ctx["environment_type"],
            resolution_tier=resolution_tier,
            api_key=api_key,
            db_session=db,
        )
        sync_campaign_to_disk(campaign_id, db)
        return RenderBatchResponse(
            success=True,
            batch_job_id=res.get("batch_job_id"),
            batch_status=res.get("batch_status", "queued"),
            resolved_image_size=res.get("resolved_image_size"),
            prompt_used=compiled_prompt,
            billing_required=False,
            message=res.get("message", "Batch job queued."),
        )
    except BillingRequiredException as b_err:
        return RenderBatchResponse(
            success=False,
            batch_status="none",
            prompt_used=compiled_prompt,
            billing_required=True,
            message=str(b_err),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to submit batch battle map job: {str(e)}")


@router.get("/{map_id}/batch-status", response_model=BatchStatusResponse)
def get_batch_status_endpoint(campaign_id: str, map_id: str, db: Session = Depends(get_db)):
    """Checks Gemini Batch API job status and automatically finalizes the master plate when complete."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    prev_status = (bm.batch_status or "none").lower()
    api_key = resolve_campaign_api_key(campaign)
    try:
        res = poll_battle_map_batch(bm=bm, campaign_id=campaign_id, api_key=api_key, db_session=db)
        new_status = (res.get("batch_status") or "none").lower()
        if new_status != prev_status and new_status in ("completed", "failed", "cancelled"):
            sync_campaign_to_disk(campaign_id, db)
        return BatchStatusResponse(**res)
    except BillingRequiredException as b_err:
        raise HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(b_err))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to check batch status: {str(e)}")


@router.post("/{map_id}/cancel-batch", response_model=BatchStatusResponse)
def cancel_batch_endpoint(campaign_id: str, map_id: str, db: Session = Depends(get_db)):
    """Cancels an active queued/running Gemini Batch API battle map job."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    api_key = resolve_campaign_api_key(campaign)
    try:
        res = cancel_battle_map_batch(bm=bm, api_key=api_key, db_session=db)
        sync_campaign_to_disk(campaign_id, db)
        return BatchStatusResponse(**res)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to cancel batch job: {str(e)}")


@router.post("/{map_id}/select-candidate", response_model=SelectCandidateResponse)
def select_candidate(campaign_id: str, map_id: str, payload: SelectCandidateRequest, db: Session = Depends(get_db)):
    """Selects one of the candidate images, rescales to integer VTT pitch as lossless PNG, measures WebP VTT size, and generates read-aloud text."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    api_key = resolve_campaign_api_key(campaign)

    # Check if candidate is already a single master (i.e. was rendered in single_master mode)
    # If chosen from a 4-pack preview, synthesize a high-detail master plate using Gemini
    master_candidate_url = payload.candidate_url
    if "_master" not in payload.candidate_url:
        sketch_bytes = preprocess_conditioning_sketch(
            bm.sketch_data_url,
            bm.palette_tags,
            stamps_data=bm.stamps_data,
            grid_width=bm.grid_width,
            grid_height=bm.grid_height,
        )
        has_sketch = bool(sketch_bytes)
        compiled_master_prompt = compile_map_prompt(
            scene_prompt=bm.scene_prompt or "",
            art_style=bm.art_style or "inked_watercolor",
            grid_width=bm.grid_width,
            grid_height=bm.grid_height,
            palette_tags=bm.palette_tags or {},
            stamps_data=bm.stamps_data or [],
            multi_candidate=False,
            atmosphere=payload.atmosphere or "daylight",
            environment_type=payload.environment_type or "outdoor",
            has_sketch=has_sketch,
            sketch_bytes=sketch_bytes,
        )
        master_candidate_url = synthesize_master_plate(
            sketch_data_url=bm.sketch_data_url,
            candidate_url=payload.candidate_url,
            prompt=compiled_master_prompt,
            campaign_id=str(campaign.id),
            grid_width=bm.grid_width,
            grid_height=bm.grid_height,
            api_key=api_key,
            palette_tags=bm.palette_tags,
            stamps_data=bm.stamps_data,
        )

    # Save lossless PNG master plate & calculate optimized WebP export size (<5 MB AboveVTT standard)
    final_url, thumb_url, file_size = process_final_vtt_map(
        candidate_url=master_candidate_url,
        grid_width=bm.grid_width,
        grid_height=bm.grid_height,
        grid_cell_size=bm.grid_cell_size or 70,
        campaign_id=str(campaign.id)
    )

    # Generate 2-sentence read-aloud sensory text
    read_aloud = generate_read_aloud(bm.scene_prompt or "", bm.art_style, api_key=api_key)

    layers = dict(bm.layers_json or {})
    if bm.image_url and bm.image_url != final_url:
        archive_active_plate_to_history(bm, layers, db_session=db)

    bm.image_url = final_url
    bm.thumbnail_url = thumb_url
    bm.read_aloud_text = read_aloud
    layers["inpaint_history"] = []
    layers["inpaint_redo"] = []
    layers["active_candidate_url"] = master_candidate_url
    layers["export_webp_bytes"] = file_size
    plate_sizes = dict(layers.get("plate_webp_sizes") or {})
    plate_sizes[final_url] = file_size
    layers["plate_webp_sizes"] = plate_sizes
    bm.layers_json = layers
    flag_modified(bm, "layers_json")

    db.commit()
    db.refresh(bm)
    sync_campaign_to_disk(campaign_id, db)

    return SelectCandidateResponse(
        success=True,
        image_url=final_url,
        thumbnail_url=thumb_url,
        file_size_bytes=file_size,
        read_aloud_text=read_aloud,
        plate_history=filter_existing_plate_history(layers, active_image_url=final_url),
    )


@router.post("/{map_id}/select-plate", response_model=SelectPlateResponse)
def select_plate_endpoint(
    campaign_id: str,
    map_id: str,
    payload: SelectPlateRequest,
    db: Session = Depends(get_db),
):
    """Restores a saved past plate render from plate_history as the active master plate."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")
    try:
        res = restore_plate_from_history(
            bm,
            target_image_url=payload.image_url,
            plate_index=payload.plate_index,
            db_session=db,
        )
        sync_campaign_to_disk(campaign_id, db)
        return SelectPlateResponse(**res)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to switch plate version: {str(e)}")


@router.post("/{map_id}/prune-iterations", response_model=PruneIterationsResponse)
def prune_battle_map_iterations_endpoint(
    campaign_id: str,
    map_id: str,
    db: Session = Depends(get_db),
):
    """Deletes non-active past renders and inpaint snapshots for this battle map to reclaim disk space."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")
    try:
        res = prune_battle_map_iterations_files(bm, db)
        sync_campaign_to_disk(campaign_id, db)
        return PruneIterationsResponse(**res)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to prune battle map iterations: {str(e)}")

@router.post("/{map_id}/link-prep-card")
def link_prep_card(campaign_id: str, map_id: str, payload: LinkPrepCardRequest, db: Session = Depends(get_db)):
    """Attaches a battle map to a Session Prep Card or removes attachment."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    bm.prep_card_id = payload.prep_card_id.strip() if payload.prep_card_id else None
    db.commit()
    sync_campaign_to_disk(campaign_id, db)

    return {"success": True, "prep_card_id": bm.prep_card_id, "message": f"Battle map linked to prep card '{bm.prep_card_id}'"}

class ConditioningPreviewRequest(BaseModel):
    sketch_data_url: Optional[str] = None
    palette_tags: Optional[Dict[str, Any]] = None

@router.post("/{map_id}/conditioning-preview")
def preview_conditioning_mask(campaign_id: str, map_id: str, payload: ConditioningPreviewRequest, db: Session = Depends(get_db)):
    """Returns the exact sanitized, composited, softened conditioning mask image sent to the generative model."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    sketch_url = payload.sketch_data_url or bm.sketch_data_url
    palette = payload.palette_tags or bm.palette_tags or DEFAULT_PALETTE_SLOTS
    sketch_bytes = preprocess_conditioning_sketch(
        sketch_url,
        palette,
        stamps_data=bm.stamps_data,
        grid_width=bm.grid_width,
        grid_height=bm.grid_height,
    )

    if not sketch_bytes:
        return {
            "has_conditioning": False,
            "mask_data_url": None,
            "message": "Pure text mode active (canvas is uniform base terrain; no blueprint constraints sent to AI)."
        }

    b64_str = base64.b64encode(sketch_bytes).decode("ascii")
    return {
        "has_conditioning": True,
        "mask_data_url": f"data:image/png;base64,{b64_str}",
        "message": "Sanitized conditioning mask active (base-composited, micro-gaps sealed, 1.5px Gaussian soften)."
    }

@router.post("/{map_id}/inpaint-region", response_model=InpaintRegionResponse)
def inpaint_region(
    campaign_id: str,
    map_id: str,
    payload: InpaintRegionRequest,
    db: Session = Depends(get_db)
):
    """Executes localized regional inpainting on an existing battle map master plate."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    if not bm.image_url:
        raise HTTPException(status_code=400, detail="Cannot inpaint: battle map does not have a rendered master plate yet.")

    api_key = resolve_campaign_api_key(campaign)
    if not api_key:
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY is required for localized inpainting.")

    try:
        res = inpaint_battle_map_region(
            map_id=map_id,
            campaign_id=campaign_id,
            col=payload.col,
            row=payload.row,
            width=payload.width,
            height=payload.height,
            region_prompt=payload.region_prompt,
            api_key=api_key,
            art_style=payload.art_style or bm.art_style or "inked_watercolor",
            atmosphere=payload.atmosphere or "daylight",
            strict_elevation_chokes=bool(payload.strict_elevation_chokes if payload.strict_elevation_chokes is not None else True),
            db_session=db
        )
        sync_campaign_to_disk(campaign_id, db)
        return InpaintRegionResponse(
            success=True,
            image_url=res["image_url"],
            message=res.get("message", "Region successfully inpainted."),
            inpaint_history_count=res.get("inpaint_history_count", 0),
            inpaint_redo_count=res.get("inpaint_redo_count", 0),
            export_webp_bytes=res.get("export_webp_bytes"),
        )
    except BillingRequiredException:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Image generation requires a billing-enabled Google AI Studio API key."
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to inpaint region: {str(e)}")


@router.post("/{map_id}/enhance-inpaint-prompt", response_model=EnhanceInpaintPromptResponse)
def enhance_inpaint_prompt_endpoint(
    campaign_id: str,
    map_id: str,
    payload: EnhanceInpaintPromptRequest,
    db: Session = Depends(get_db)
):
    """Inspects the selected cropped sub-region with Gemini vision and polishes rough GM notes into a detailed top-down inpainting directive."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")

    if not bm.image_url:
        raise HTTPException(status_code=400, detail="Cannot polish inpaint prompt: battle map does not have a rendered master plate yet.")

    api_key = resolve_campaign_api_key(campaign)
    try:
        res = enhance_inpaint_region_prompt(
            map_id=map_id,
            campaign_id=campaign_id,
            col=payload.col,
            row=payload.row,
            width=payload.width,
            height=payload.height,
            region_prompt=payload.region_prompt or "",
            api_key=api_key,
            art_style=payload.art_style or bm.art_style or "inked_watercolor",
            atmosphere=payload.atmosphere or "daylight",
            db_session=db,
        )
        return EnhanceInpaintPromptResponse(
            success=True,
            enhanced_prompt=res["enhanced_prompt"],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to polish inpaint prompt: {str(e)}")


def _run_inpaint_history_step(campaign_id: str, map_id: str, direction: str, db: Session) -> InpaintHistoryActionResponse:
    """Shared handler for stepping backward or forward through persistent battle map inpaint history."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")
    try:
        res = step_inpaint_history(bm, direction, db)
        sync_campaign_to_disk(campaign_id, db)
        return InpaintHistoryActionResponse(**res)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to {direction} inpaint: {str(e)}")


@router.post("/{map_id}/undo-inpaint", response_model=InpaintHistoryActionResponse)
def undo_inpaint_endpoint(campaign_id: str, map_id: str, db: Session = Depends(get_db)):
    """Restores the previous master plate prior to the latest regional inpaint pass."""
    return _run_inpaint_history_step(campaign_id, map_id, "undo", db)


@router.post("/{map_id}/redo-inpaint", response_model=InpaintHistoryActionResponse)
def redo_inpaint_endpoint(campaign_id: str, map_id: str, db: Session = Depends(get_db)):
    """Reapplies a previously undone regional inpaint plate revision."""
    return _run_inpaint_history_step(campaign_id, map_id, "redo", db)


@router.get("/{map_id}/download")
def download_battle_map(campaign_id: str, map_id: str, include_grid: bool = True, db: Session = Depends(get_db)):
    """Streams the battle map as an optimized (<5 MB) WebP file with optional baked 5ft tactical grid lines."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")
    try:
        webp_bytes, filename = render_battle_map_export_bytes(bm, include_grid=include_grid)
        return Response(
            content=webp_bytes,
            media_type="image/webp",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to export battle map: {str(e)}")


@router.post("/{map_id}/upload-cloud", response_model=BattleMapCloudActionResponse)
def upload_battle_map_cloud_endpoint(
    campaign_id: str,
    map_id: str,
    payload: Optional[BattleMapCloudUploadRequest] = None,
    db: Session = Depends(get_db),
):
    """Uploads the battle map WebP (with optional 5ft grid) to the campaign's configured Cloud Storage 'maps' folder."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")
    include_grid = payload.include_grid if payload is not None else True
    try:
        res = upload_battle_map_plate_to_cloud(bm, db, include_grid=include_grid)
        sync_campaign_to_disk(campaign_id, db)
        return BattleMapCloudActionResponse(**res)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to upload battle map to cloud storage: {str(e)}")


@router.post("/{map_id}/revert-cloud", response_model=BattleMapCloudActionResponse)
def revert_battle_map_cloud_endpoint(campaign_id: str, map_id: str, db: Session = Depends(get_db)):
    """Deletes the battle map's cloud file from remote Cloud Storage while keeping the local plate intact."""
    bm = db.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm:
        raise HTTPException(status_code=404, detail="Battle map not found")
    try:
        res = revert_battle_map_plate_from_cloud(bm, db)
        sync_campaign_to_disk(campaign_id, db)
        return BattleMapCloudActionResponse(**res)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to revert battle map from cloud storage: {str(e)}")


