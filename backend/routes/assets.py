import os
import time
import shutil
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Dict, Any, Optional, Tuple
from PIL import Image, ImageDraw

from db.database import get_db
from db.models import Campaign, AgentDirective, Entity, VttAsset
from agents.gm_assistant import GMAssistantAgent
from routes.campaigns import sync_campaign_to_disk
from services.prompt_compiler import compile_agent_system_prompt
from config import settings
from services.keychain import resolve_campaign_api_key
from services.storage import get_campaign_storage_provider, LocalStorageProvider

router = APIRouter(prefix="/api/assets", tags=["Assets"])

# --- Request/Response Models ---

class GenerateAssetRequest(BaseModel):
    image_prompt: str
    s3_path: str

class GenerateAssetResponse(BaseModel):
    success: bool
    message: str
    s3_path: str
    local_url: str
    filename: str

class ConceptRequest(BaseModel):
    campaign_id: str
    subject_description: str
    asset_mode: Optional[str] = "token"
    subject_type: Optional[str] = "Monster"

class AssetConcept(BaseModel):
    option_id: int
    name: str
    image_prompt: str
    s3_path_code_block: str

class ConceptResponse(BaseModel):
    success: bool
    subject: str
    concepts: List[AssetConcept]

class GenerateOptionsRequest(BaseModel):
    prompt: str
    campaign_id: Optional[str] = None
    sketch_base64: Optional[str] = None
    asset_mode: Optional[str] = "token"
    subject_type: Optional[str] = "Monster"

class BillingRequiredException(Exception):
    """Raised when Google GenAI rejects image generation due to billing/tier restrictions."""
    pass

class GenerateOptionsResponse(BaseModel):
    success: bool
    options: List[str]
    billing_required: bool = False
    error_detail: Optional[str] = None

class CropTokenRequest(BaseModel):
    image_path: str

class CropTokenResponse(BaseModel):
    success: bool
    token_url: str

class GenerateTokenRequest(BaseModel):
    image_path: str

class GenerateTokenResponse(BaseModel):
    success: bool
    token_url: str

class SaveMonsterAssetsRequest(BaseModel):
    entity_id: str
    portrait_url: Optional[str] = None
    token_url: Optional[str] = None
    prune_unsaved: bool = False

class SaveMonsterAssetsResponse(BaseModel):
    success: bool
    entity_id: str
    portrait_url: Optional[str] = None
    token_url: Optional[str] = None
    cloud_portrait_url: Optional[str] = None
    cloud_token_url: Optional[str] = None
    pruned_files: int = 0
    freed_bytes: int = 0

class SaveVttAssetRequest(BaseModel):
    campaign_id: str
    name: str
    asset_type: str = "map_object"
    description: Optional[str] = ""
    image_url: str
    token_url: Optional[str] = None
    asset_id: Optional[str] = None
    prune_unsaved: bool = False

class VttAssetResponse(BaseModel):
    id: str
    campaign_id: str
    name: str
    asset_type: str
    description: str
    image_url: str
    token_url: Optional[str] = None
    local_image_url: Optional[str] = None
    local_token_url: Optional[str] = None
    cloud_image_url: Optional[str] = None
    cloud_token_url: Optional[str] = None
    created_at: Optional[str] = None
    pruned_files: int = 0
    freed_bytes: int = 0


def serialize_vtt_asset(va: VttAsset) -> Dict[str, Any]:
    return {
        "id": str(va.id),
        "campaign_id": str(va.campaign_id),
        "name": va.name,
        "asset_type": va.asset_type or "map_object",
        "description": va.description or "",
        "image_url": va.local_image_url or va.image_url or "",
        "token_url": va.local_token_url or va.token_url or va.local_image_url or va.image_url or "",
        "local_image_url": va.local_image_url or va.image_url or "",
        "local_token_url": va.local_token_url or va.token_url or "",
        "cloud_image_url": va.cloud_image_url or None,
        "cloud_token_url": va.cloud_token_url or None,
        "created_at": va.created_at.isoformat() if getattr(va, "created_at", None) else None
    }


def optimize_image_file(filepath: str, max_dim: int = 768, quality: int = 80):
    """Pre-processes and downscales local image files to max dimensions and compressed JPEG/PNG quality."""
    try:
        if not os.path.exists(filepath):
            return
        with Image.open(filepath) as img:
            w, h = img.size
            if w > max_dim or h > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                if img.mode in ("RGBA", "P") and filepath.lower().endswith(".png"):
                    img.save(filepath, "PNG", optimize=True)
                else:
                    if img.mode != "RGB":
                        img = img.convert("RGB")
                    img.save(filepath, "JPEG", quality=quality, optimize=True)
    except Exception as e:
        print(f"[Image Optimization] Failed to optimize image '{filepath}': {e}")


def cleanup_old_generated_images(
    db: Session,
    keep_unreferenced: int = 20,
    uploads_dir: Optional[str] = None,
) -> Tuple[int, int]:
    """Deletes unreferenced Art Studio preview/token files beyond `keep_unreferenced`, checking all campaign tables."""
    deleted_count = 0
    freed_bytes = 0
    try:
        from services.battle_map_service import collect_protected_upload_urls
        from services.app_paths import get_app_paths

        if uploads_dir is None:
            bind = db.get_bind() if hasattr(db, "get_bind") else None
            db_url = str(getattr(bind, "url", "") or "")
            if ":memory:" in db_url:
                raise ValueError("Refusing to scan real static/uploads directory when using an in-memory SQLite session; pass an explicit temp uploads_dir.")
            uploads_dir = get_app_paths().uploads_dir
        if not os.path.exists(uploads_dir):
            return (0, 0)

        protected_urls = collect_protected_upload_urls(db)
        referenced_files = {
            os.path.basename(u).lower()
            for u in protected_urls
            if u
        }

        keep_limit = max(0, int(keep_unreferenced))
        all_files = os.listdir(uploads_dir)
        generated_files = []
        for filename in all_files:
            fn_lower = filename.lower()
            # Only target Art Studio generated previews or cropped tokens in static/uploads root
            if fn_lower.startswith("gen_") or fn_lower.startswith("mock_") or fn_lower.startswith("token_"):
                if fn_lower in referenced_files or f"/static/uploads/{fn_lower}" in {u.lower() for u in protected_urls}:
                    continue
                filepath = os.path.join(uploads_dir, filename)
                if os.path.isfile(filepath):
                    generated_files.append((filepath, os.path.getmtime(filepath)))

        generated_files.sort(key=lambda x: x[1], reverse=True)

        if len(generated_files) > keep_limit:
            files_to_delete = generated_files[keep_limit:]
            for filepath, _ in files_to_delete:
                try:
                    sz = os.path.getsize(filepath)
                    os.remove(filepath)
                    deleted_count += 1
                    freed_bytes += sz
                    print(f"[Cleanup] Deleted old generated file: {os.path.basename(filepath)}")
                except Exception as ex:
                    print(f"[Cleanup] Failed to delete file {filepath}: {ex}")
    except Exception as e:
        print(f"[Cleanup] Error running image cleanup: {e}")
    return (deleted_count, freed_bytes)

def create_mock_gradient_image(prompt: str, option_idx: int, filepath: str):
    """Generates high-quality abstract visual mock images using color gradients and patterns."""
    img = Image.new("RGBA", (512, 512), (0, 0, 0, 255))
    draw = ImageDraw.Draw(img)
    
    # Palette themes based on option index
    themes = [
        ((30, 20, 50), (100, 240, 150)),  # Dark Purple -> Neon Green (Vibrant Mutant vibe)
        ((50, 10, 10), (240, 100, 50)),   # Dark Red -> Flame Orange (Fiery combat style)
        ((10, 30, 50), (50, 180, 240)),   # Dark Blue -> Spell Cyan (Mystical magic style)
        ((20, 20, 20), (212, 175, 55))    # Dark Slate -> Ancient Gold (Legendary boss style)
    ]
    bg_color, accent_color = themes[option_idx % len(themes)]
    
    # Render gradient
    for y in range(512):
        ratio = y / 512.0
        r = int(bg_color[0] * (1 - ratio) + accent_color[0] * ratio)
        g = int(bg_color[1] * (1 - ratio) + accent_color[1] * ratio)
        b = int(bg_color[2] * (1 - ratio) + accent_color[2] * ratio)
        draw.line([(0, y), (512, y)], fill=(r, g, b, 255))
        
    # Draw geometric/token circles
    draw.ellipse([32, 32, 480, 480], outline=accent_color, width=4)
    draw.ellipse([48, 48, 464, 464], outline=(0, 0, 0, 128), width=2)
    draw.ellipse([64, 64, 448, 448], outline=accent_color, width=1)
    
    # Central symbol (diamond/crest)
    draw.polygon([
        (256, 128),
        (384, 256),
        (256, 384),
        (128, 256)
    ], fill=(0, 0, 0, 80), outline=accent_color, width=2)
    
    # Draw visual text options
    text_title = f"Option {option_idx + 1}"
    text_subtitle = prompt[:30] + "..." if len(prompt) > 30 else prompt
    
    # Using text rendering (anchor "mm" for center alignment)
    draw.text((256, 230), text_title, fill=(255, 255, 255, 255), anchor="mm")
    draw.text((256, 270), text_subtitle, fill=(200, 200, 200, 255), anchor="mm")
    
    img.save(filepath, "PNG")


def resolve_local_image_path(image_path: str) -> Optional[str]:
    """Resolves a web path (/static/uploads/...) or filename to an existing absolute path on disk."""
    if not image_path:
        return None
    from services.app_paths import BACKEND_DIR, get_app_paths
    uploads_dir = get_app_paths().uploads_dir
    clean_path = image_path.replace("\\", "/")
    if clean_path.startswith("/static/uploads/"):
        rel_upload = clean_path[len("/static/uploads/"):]
        portable_path = os.path.join(uploads_dir, rel_upload)
        if os.path.exists(portable_path):
            return portable_path
        full_input_path = os.path.join(BACKEND_DIR, "static", "uploads", rel_upload)
    elif clean_path.startswith("/static/"):
        full_input_path = os.path.join(BACKEND_DIR, "static", clean_path[len("/static/"):])
    elif clean_path.startswith("static/"):
        full_input_path = os.path.join(BACKEND_DIR, clean_path)
    elif os.path.isabs(image_path):
        full_input_path = image_path
    else:
        full_input_path = os.path.join(BACKEND_DIR, image_path)

    if os.path.exists(full_input_path):
        return full_input_path

    fallback_path = os.path.join(uploads_dir, os.path.basename(image_path))
    if os.path.exists(fallback_path):
        return fallback_path
    repo_fallback = os.path.join(BACKEND_DIR, "static", "uploads", os.path.basename(image_path))
    if os.path.exists(repo_fallback):
        return repo_fallback
    return None


def crop_circular_token(image_path: str) -> str:
    """Crops a full portrait image to a centered 128x128px circular token with transparent background."""
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    
    full_input_path = resolve_local_image_path(image_path)
    if not full_input_path:
        raise FileNotFoundError(f"Source portrait image not found at: {image_path}")
            
    # Open image and convert to RGBA
    img = Image.open(full_input_path).convert("RGBA")
    width, height = img.size
    
    # Center crop to a square
    size = min(width, height)
    left = (width - size) // 2
    top = (height - size) // 2
    right = left + size
    bottom = top + size
    
    square_img = img.crop((left, top, right, bottom))
    # Resize to 128x128px
    resized_img = square_img.resize((128, 128), Image.Resampling.LANCZOS)
    
    # Build circular mask
    mask = Image.new("L", (128, 128), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, 128, 128), fill=255)
    
    # Assemble transparent circular token image
    circular_img = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    circular_img.paste(resized_img, (0, 0), mask=mask)
    
    # Output to uploads folder
    from services.app_paths import get_app_paths
    uploads_dir = get_app_paths().uploads_dir
    os.makedirs(uploads_dir, exist_ok=True)
    
    timestamp = int(time.time())
    base_name = os.path.splitext(os.path.basename(full_input_path))[0]
    output_filename = f"token_{timestamp}_{base_name}.png"
    output_filepath = os.path.join(uploads_dir, output_filename)
    
    circular_img.save(output_filepath, "PNG")
    return f"/static/uploads/{output_filename}"


# --- Endpoints ---

@router.post("/generate", response_model=GenerateAssetResponse, status_code=status.HTTP_201_CREATED)
def generate_asset(payload: GenerateAssetRequest):
    """Simulates/mocks actual visual token or map generation based on Artist prompts.
    Saves a valid tiny PNG image under the backend static files directory.
    """
    s3_url = payload.s3_path.strip()
    s3_url = s3_url.replace("`", "").replace("s3_path_code_block", "").strip()
    
    filename = s3_url.split("/")[-1] if "/" in s3_url else "token.jpg"
    
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    static_dir = os.path.join(backend_dir, "static")
    os.makedirs(static_dir, exist_ok=True)
    
    filepath = os.path.join(static_dir, filename)
    
    tiny_png = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
    )
    
    try:
        with open(filepath, "wb") as f:
            f.write(tiny_png)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to write visual asset file: {str(e)}"
        )
        
    local_url = f"/static/{filename}"
    return {
        "success": True,
        "message": f"Successfully generated visual asset for: {payload.image_prompt[:50]}...",
        "s3_path": s3_url,
        "local_url": local_url,
        "filename": filename
    }

@router.post("/concepts", response_model=ConceptResponse, status_code=status.HTTP_200_OK)
def get_visual_concepts(payload: ConceptRequest, db: Session = Depends(get_db)):
    """Generates three visual concept options for a creature or VTT map asset, to choose from in the GUI."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    # Compile The Artist's active directive badges and system prompt
    system_prompt = None
    try:
        compiled = compile_agent_system_prompt(payload.campaign_id, "the_artist", db)
        if isinstance(compiled, dict):
            system_prompt = compiled.get("compiled_prompt")
        elif isinstance(compiled, str):
            system_prompt = compiled
    except Exception as ex:
        print(f"[Assets API] Failed to compile the_artist prompt: {ex}")

    if not system_prompt:
        directive = db.query(AgentDirective).filter_by(campaign_id=payload.campaign_id, agent_name="the_artist").first()
        if not directive:
            directive = db.query(AgentDirective).filter_by(campaign_id=payload.campaign_id, agent_name="gm_assistant").first()
        system_prompt = directive.system_prompt if directive else None

    api_key = resolve_campaign_api_key(campaign)
    artist = GMAssistantAgent(system_prompt=system_prompt, api_key=api_key)
    concepts = artist.generate_art_concepts(
        payload.subject_description,
        payload.campaign_id,
        asset_mode=payload.asset_mode or "token",
        subject_type=payload.subject_type or "Monster"
    )

    return {
        "success": True,
        "subject": payload.subject_description,
        "concepts": concepts
    }

@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_asset(file: UploadFile = File(...)):
    """Uploads an image or media file and saves it in the local static uploads folder."""
    try:
        from services.app_paths import get_app_paths, is_path_within_root, sanitize_upload_filename
        uploads_dir = get_app_paths().uploads_dir
        os.makedirs(uploads_dir, exist_ok=True)
        
        # Sanitize filename and prepend timestamp to prevent collisions or traversal
        clean_name = sanitize_upload_filename(file.filename, "asset")
        safe_filename = f"{int(time.time())}_{clean_name}"
        filepath = os.path.abspath(os.path.join(uploads_dir, safe_filename))
        if not is_path_within_root(filepath, uploads_dir):
            raise HTTPException(status_code=400, detail="Invalid upload path.")
        
        # Save file to disk
        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # Optimize and downscale uploaded image
        optimize_image_file(filepath, max_dim=768, quality=80)
            
        local_url = f"/static/uploads/{safe_filename}"
        return {
            "success": True,
            "filename": file.filename,
            "local_url": local_url
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload file: {str(e)}"
        )


def build_multipane_grid_prompt(
    prompt: str,
    asset_mode: str = "token",
    subject_type: str = "Monster",
    artist_directives: Optional[str] = None
) -> str:
    """Constructs a 3x3 multipane single-call image generation prompt tailored to the asset mode and active Artist directives."""
    mode_norm = (asset_mode or "token").strip().lower()
    subj_norm = (subject_type or "Monster").strip()
    if mode_norm == "map_object":
        base_prompt = (
            f"A 3x3 grid containing 9 highly distinct top-down 90-degree orthographic VTT tabletop battlemap prop objects of: {prompt}. "
            "Each of the 9 panels/quadrants of the grid must show a unique variation (intact, ornate, weathered, damaged, or glowing/activated) isolated on a clean dark charcoal background for VTT placement. "
            "Ensure clean borders between all nine panels, with no text overlays."
        )
    elif mode_norm == "trap":
        base_prompt = (
            f"A 3x3 grid containing 9 highly distinct top-down 90-degree orthographic VTT tabletop floor traps and hazard overlays of: {prompt}. "
            "Each of the 9 panels/quadrants of the grid must show a unique variation (concealed trigger, armed mechanical/glyph hazard, or sprung/detonated state) on a clean dark stone or neutral background. "
            "Ensure clean borders between all nine panels, with no text overlays."
        )
    elif mode_norm == "loot_item":
        base_prompt = (
            f"A 3x3 grid containing 9 highly distinct RPG magic item and loot inventory icons of: {prompt}. "
            "Each of the 9 panels/quadrants of the grid must show a unique design, angle, material finish, or magical aura isolated on a clean dark vignette background. "
            "Ensure clean borders between all nine panels, with no text overlays."
        )
    elif mode_norm == "aoe_marker":
        base_prompt = (
            f"A 3x3 grid containing 9 highly distinct top-down 90-degree orthographic VTT spell templates, area-of-effect zones, or map markers of: {prompt}. "
            "Each of the 9 panels/quadrants of the grid must show a unique arcane geometry, elemental vortex, or glowing beacon isolated on a pitch-dark background. "
            "Ensure clean borders between all nine panels, with no text overlays."
        )
    else:
        base_prompt = (
            f"A 3x3 grid containing 9 highly distinct and unique {subj_norm} character portraits of: {prompt}. "
            "Each of the 9 panels/quadrants of the grid must show a completely different angle, color scheme, background, or action pose to maximize variance. "
            "Ensure clean borders between all nine panels, with no text overlays."
        )

    if artist_directives and artist_directives.strip():
        return f"{base_prompt}\n\nMANDATORY CAMPAIGN ART & VISUAL STYLE DIRECTIVES (STRICTLY ENFORCED):\n{artist_directives.strip()}"
    return base_prompt


def generate_multipane_options(
    prompt: str,
    campaign_id: Optional[str],
    db: Session,
    asset_mode: str = "token",
    subject_type: str = "Monster"
) -> List[str]:
    """Generates 9 512x512 option images via a single 3x3 multipane Gemini call (or mock fallback)."""
    options: List[str] = []
    campaign = db.query(Campaign).filter_by(id=campaign_id).first() if campaign_id else None
    api_key = resolve_campaign_api_key(campaign)

    artist_directives_text: Optional[str] = None
    if campaign_id and db is not None:
        try:
            compiled = compile_agent_system_prompt(str(campaign_id), "the_artist", db)
            if isinstance(compiled, dict):
                active_badges = compiled.get("active_badges") or []
                badge_lines = [
                    f"- [{b.get('title', 'Directive')}]: {b.get('content', '').strip()}"
                    for b in active_badges
                    if isinstance(b, dict) and b.get("content")
                ]
                if badge_lines:
                    artist_directives_text = "\n".join(badge_lines)
                else:
                    artist_directives_text = compiled.get("compiled_prompt")
            elif isinstance(compiled, str):
                artist_directives_text = compiled
        except Exception as ex:
            print(f"[Assets API] Could not compile the_artist directives for multipane grid: {ex}")

    if api_key:
        try:
            from google import genai
            from services.battle_map_service import (
                _call_image_model_with_fallback,
                _is_billing_or_quota_error,
            )

            client = genai.Client(api_key=api_key)
            grid_prompt = build_multipane_grid_prompt(
                prompt,
                asset_mode=asset_mode,
                subject_type=subject_type,
                artist_directives=artist_directives_text
            )

            grid_img, last_model_err, _used_model = _call_image_model_with_fallback(
                client=client,
                contents=[grid_prompt],
                ratio_w=1,
                ratio_h=1,
                image_size="2K",
                thinking_level="MINIMAL",
            )

            if grid_img is None:
                if _is_billing_or_quota_error(last_model_err) or (
                    last_model_err and "not enabled" in str(last_model_err).lower()
                ):
                    raise BillingRequiredException(
                        "Google Gemini Image Generation requires a billing-enabled Google AI Studio API key (~$0.03–$0.05 per 3x3 grid). Text features (The Loremaster and The Smith) remain 100% free."
                    )

            if grid_img is not None:
                w, h = grid_img.size

                w_third = w // 3
                h_third = h // 3
                quadrants = []
                for row in range(3):
                    for col in range(3):
                        left = col * w_third
                        top = row * h_third
                        right = left + w_third
                        bottom = top + h_third
                        quadrants.append(grid_img.crop((left, top, right, bottom)))

                from services.app_paths import get_app_paths
                uploads_dir = get_app_paths().uploads_dir
                os.makedirs(uploads_dir, exist_ok=True)

                timestamp = int(time.time())
                for i, q_img in enumerate(quadrants):
                    filename = f"gen_{timestamp}_{i}.png"
                    filepath = os.path.join(uploads_dir, filename)
                    img_to_save = q_img.resize((512, 512), Image.Resampling.LANCZOS)
                    img_to_save.save(filepath, "PNG")
                    options.append(f"/static/uploads/{filename}")

        except BillingRequiredException:
            raise
        except Exception as e:
            err_str = str(e).lower()
            if any(kw in err_str for kw in ["billing", "permission_denied", "permissiondenied", "403", "quota", "resource_exhausted", "resourceexhausted", "not enabled", "tier"]):
                raise BillingRequiredException(
                    "Google Gemini Image Generation requires a billing-enabled Google AI Studio API key (~$0.03–$0.05 per 3x3 grid). Text features (The Loremaster and The Smith) remain 100% free."
                )
            print(f"[Assets API] Google Gemini Image Gen offline or failed: {e}. Generating high-quality mock options.")
            options = []

    if not options:
        from services.app_paths import get_app_paths
        uploads_dir = get_app_paths().uploads_dir
        os.makedirs(uploads_dir, exist_ok=True)

        timestamp = int(time.time())
        for i in range(9):
            filename = f"mock_{timestamp}_{i}.png"
            filepath = os.path.join(uploads_dir, filename)
            create_mock_gradient_image(prompt, i, filepath)
            options.append(f"/static/uploads/{filename}")

    cleanup_old_generated_images(db)
    return options


@router.post("/generate-options", response_model=GenerateOptionsResponse)
def generate_options(payload: GenerateOptionsRequest, db: Session = Depends(get_db)):
    """Delivers 9 concept image options (512x512px) using single-call 3x3 multipane Gemini generation or fallback."""
    try:
        options = generate_multipane_options(
            prompt=payload.prompt,
            campaign_id=payload.campaign_id,
            db=db,
            asset_mode=payload.asset_mode or "token",
            subject_type=payload.subject_type or "Monster"
        )
        return {
            "success": True,
            "options": options,
            "billing_required": False,
            "error_detail": None
        }
    except BillingRequiredException as bre:
        return {
            "success": False,
            "options": [],
            "billing_required": True,
            "error_detail": str(bre)
        }
    except Exception as e:
        return {
            "success": False,
            "options": [],
            "billing_required": False,
            "error_detail": str(e)
        }

@router.post("/crop-token", response_model=CropTokenResponse)
def crop_token_endpoint(payload: CropTokenRequest, db: Session = Depends(get_db)):
    """Crops a full portrait image to a centered 128x128px circular token with transparent background."""
    try:
        token_url = crop_circular_token(payload.image_path)
        cleanup_old_generated_images(db)
        return {
            "success": True,
            "token_url": token_url
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to crop token: {str(e)}"
        )

@router.post("/generate-token", response_model=GenerateTokenResponse)
def generate_token_endpoint(payload: GenerateTokenRequest, db: Session = Depends(get_db)):
    """Creates a circular cropped 128x128px token from a selected full portrait image."""
    try:
        token_url = crop_circular_token(payload.image_path)
        cleanup_old_generated_images(db)
        return {
            "success": True,
            "token_url": token_url
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate token: {str(e)}"
        )

@router.post("/save-monster-assets", response_model=SaveMonsterAssetsResponse)
def save_monster_assets(payload: SaveMonsterAssetsRequest, db: Session = Depends(get_db)):
    """Commits local portrait_url and token_url to the Entity's stat_block, auto-uploads to cloud storage if enabled, and syncs to disk."""
    entity = db.query(Entity).filter_by(id=payload.entity_id).first()
    if not entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Monster entity with ID {payload.entity_id} not found."
        )

    stat_block = dict(entity.stat_block or {})
    
    storage = get_campaign_storage_provider(str(entity.campaign_id), db)
    campaign = db.query(Campaign).filter_by(id=entity.campaign_id).first()
    cfg = dict(campaign.cloud_storage_config or {}) if campaign else {}
    auto_upload_on_save = bool(cfg.get("auto_upload_on_save", False))
    is_cloud_active = storage.is_configured() and not isinstance(storage, LocalStorageProvider) and auto_upload_on_save

    target_portrait = payload.portrait_url
    target_token = payload.token_url

    if target_portrait is not None:
        stat_block["portrait_url"] = target_portrait
        if target_portrait.startswith("/static/"):
            stat_block["local_portrait_url"] = target_portrait

    if target_token is not None:
        stat_block["token_url"] = target_token
        if target_token.startswith("/static/"):
            stat_block["local_token_url"] = target_token

    if is_cloud_active:
        if target_portrait and target_portrait.startswith("/static/"):
            local_p = resolve_local_image_path(target_portrait)
            if local_p and os.path.exists(local_p):
                try:
                    cloud_p = storage.upload_file(local_p, category="creature_art")
                    stat_block["cloud_portrait_url"] = cloud_p
                except Exception as ex:
                    print(f"[Assets API] Portrait cloud upload failed: {ex}")

        if target_token and target_token.startswith("/static/"):
            local_t = resolve_local_image_path(target_token)
            if local_t and os.path.exists(local_t):
                try:
                    cloud_t = storage.upload_file(local_t, category="creature_tokens")
                    stat_block["cloud_token_url"] = cloud_t
                except Exception as ex:
                    print(f"[Assets API] Token cloud upload failed: {ex}")

    # Only update an existing leading ![Token](...) tag if one was explicitly placed in vtt_markdown
    vtt_token_url = stat_block.get("cloud_token_url") or stat_block.get("token_url")
    if vtt_token_url and stat_block.get("vtt_markdown"):
        md = stat_block["vtt_markdown"]
        lines = md.split("\n\n", 1)
        if len(lines) > 1 and lines[0].startswith("![Token]"):
            stat_block["vtt_markdown"] = f"![Token]({vtt_token_url})\n\n{lines[1]}"

    entity.stat_block = stat_block
    db.commit()
    db.refresh(entity)

    pruned_files, freed_bytes = cleanup_old_generated_images(
        db, keep_unreferenced=0 if payload.prune_unsaved else 20
    )

    try:
        sync_campaign_to_disk(str(entity.campaign_id), db)
    except Exception as e:
        print(f"[Assets API] Failed to sync campaign to disk: {e}")

    return {
        "success": True,
        "entity_id": str(entity.id),
        "portrait_url": stat_block.get("portrait_url"),
        "token_url": stat_block.get("token_url"),
        "cloud_portrait_url": stat_block.get("cloud_portrait_url"),
        "cloud_token_url": stat_block.get("cloud_token_url"),
        "pruned_files": pruned_files,
        "freed_bytes": freed_bytes,
    }


class UploadCreatureCloudRequest(BaseModel):
    entity_id: str

class UploadCreatureCloudResponse(BaseModel):
    success: bool
    message: str
    entity_id: str
    portrait_url: Optional[str] = None
    token_url: Optional[str] = None
    cloud_portrait_url: Optional[str] = None
    cloud_token_url: Optional[str] = None

@router.post("/upload-creature-cloud", response_model=UploadCreatureCloudResponse)
def upload_creature_to_cloud(payload: UploadCreatureCloudRequest, db: Session = Depends(get_db)):
    """Uploads an existing monster's local portrait and token images to cloud storage and updates its stat_block."""
    entity = db.query(Entity).filter_by(id=payload.entity_id).first()
    if not entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Monster entity with ID {payload.entity_id} not found."
        )

    storage = get_campaign_storage_provider(str(entity.campaign_id), db)
    if not storage.is_configured() or isinstance(storage, LocalStorageProvider):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cloud storage is not configured for this campaign. Please configure your bucket in Campaign Settings."
        )

    stat_block = dict(entity.stat_block or {})
    portrait_url = stat_block.get("local_portrait_url") or stat_block.get("portrait_url")
    token_url = stat_block.get("local_token_url") or stat_block.get("token_url")
    upload_count = 0

    if portrait_url and portrait_url.startswith("/static/"):
        stat_block["local_portrait_url"] = portrait_url
        local_p = resolve_local_image_path(portrait_url)
        if local_p and os.path.exists(local_p):
            try:
                cloud_p = storage.upload_file(local_p, category="creature_art")
                stat_block["cloud_portrait_url"] = cloud_p
                stat_block["portrait_url"] = portrait_url  # In-app display always stays local
                upload_count += 1
            except Exception as e:
                print(f"[Assets API] Failed to upload creature portrait: {e}")

    if token_url and token_url.startswith("/static/"):
        stat_block["local_token_url"] = token_url
        local_t = resolve_local_image_path(token_url)
        if local_t and os.path.exists(local_t):
            try:
                cloud_t = storage.upload_file(local_t, category="creature_tokens")
                stat_block["cloud_token_url"] = cloud_t
                stat_block["token_url"] = token_url  # In-app display always stays local
                upload_count += 1
            except Exception as e:
                print(f"[Assets API] Failed to upload creature token: {e}")

    if upload_count > 0:
        target_vtt_token = stat_block.get("cloud_token_url") or stat_block.get("token_url")
        if target_vtt_token and stat_block.get("vtt_markdown"):
            vtt = stat_block["vtt_markdown"]
            lines = vtt.split("\n\n", 1)
            if len(lines) > 1 and lines[0].startswith("![Token]"):
                stat_block["vtt_markdown"] = f"![Token]({target_vtt_token})\n\n{lines[1]}"

        entity.stat_block = stat_block
        db.commit()
        db.refresh(entity)
        try:
            sync_campaign_to_disk(str(entity.campaign_id), db)
        except Exception as e:
            print(f"[Assets API] Failed to sync campaign to disk: {e}")

    return {
        "success": True,
        "message": f"Successfully synced {upload_count} asset(s) for '{entity.name}' to cloud storage.",
        "entity_id": str(entity.id),
        "portrait_url": stat_block.get("portrait_url"),
        "token_url": stat_block.get("token_url"),
        "cloud_portrait_url": stat_block.get("cloud_portrait_url"),
        "cloud_token_url": stat_block.get("cloud_token_url")
    }


class RevertCreatureCloudRequest(BaseModel):
    entity_id: str

class RevertCreatureCloudResponse(BaseModel):
    success: bool
    message: str
    entity_id: str
    portrait_url: Optional[str] = None
    token_url: Optional[str] = None

@router.post("/revert-creature-cloud", response_model=RevertCreatureCloudResponse)
def revert_creature_from_cloud(payload: RevertCreatureCloudRequest, db: Session = Depends(get_db)):
    """Deletes an existing monster's cloud portrait and token images from remote cloud storage and restores local URLs."""
    entity = db.query(Entity).filter_by(id=payload.entity_id).first()
    if not entity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Monster entity with ID {payload.entity_id} not found."
        )

    storage = get_campaign_storage_provider(str(entity.campaign_id), db)
    stat_block = dict(entity.stat_block or {})
    deleted_count = 0

    cloud_p = stat_block.pop("cloud_portrait_url", None)
    cloud_t = stat_block.pop("cloud_token_url", None)

    if cloud_p and storage and not isinstance(storage, LocalStorageProvider):
        try:
            if storage.delete_file_by_url(cloud_p):
                deleted_count += 1
        except Exception as e:
            print(f"[Assets API] Error deleting cloud portrait for '{entity.name}': {e}")

    if cloud_t and storage and not isinstance(storage, LocalStorageProvider):
        try:
            if storage.delete_file_by_url(cloud_t):
                deleted_count += 1
        except Exception as e:
            print(f"[Assets API] Error deleting cloud token for '{entity.name}': {e}")

    # Restore local URLs
    local_p = stat_block.get("local_portrait_url")
    if local_p:
        stat_block["portrait_url"] = local_p
    local_t = stat_block.get("local_token_url")
    if local_t:
        stat_block["token_url"] = local_t

    # Revert VTT markdown to local token
    target_token = stat_block.get("token_url")
    if target_token and stat_block.get("vtt_markdown"):
        vtt = stat_block["vtt_markdown"]
        lines = vtt.split("\n\n", 1)
        if len(lines) > 1 and lines[0].startswith("![Token]"):
            stat_block["vtt_markdown"] = f"![Token]({target_token})\n\n{lines[1]}"

    entity.stat_block = stat_block
    db.commit()
    db.refresh(entity)
    try:
        sync_campaign_to_disk(str(entity.campaign_id), db)
    except Exception as e:
        print(f"[Assets API] Failed to sync campaign to disk: {e}")

    return {
        "success": True,
        "message": f"Successfully removed cloud assets for '{entity.name}' and reverted to local storage.",
        "entity_id": str(entity.id),
        "portrait_url": stat_block.get("portrait_url"),
        "token_url": stat_block.get("token_url")
    }


# --- VTT Map Objects, Traps, Loot & Markers Library Endpoints ---

def _upload_vtt_asset_files_to_cloud(va: VttAsset, storage) -> int:
    """Uploads a VttAsset's local image and token files to cloud storage while preserving local display URLs."""
    upload_count = 0
    img_url = va.local_image_url or va.image_url
    tok_url = va.local_token_url or va.token_url

    img_category = "creature_art" if va.asset_type == "loot_item" else "maps"
    tok_category = "creature_tokens" if (tok_url and tok_url != img_url) else img_category

    if img_url and img_url.startswith("/static/"):
        va.local_image_url = img_url
        va.image_url = img_url
        local_p = resolve_local_image_path(img_url)
        if local_p and os.path.exists(local_p):
            try:
                va.cloud_image_url = storage.upload_file(local_p, category=img_category)
                upload_count += 1
            except Exception as e:
                print(f"[Assets API] Failed to upload VTT asset image for '{va.name}': {e}")

    if tok_url and tok_url.startswith("/static/"):
        va.local_token_url = tok_url
        va.token_url = tok_url
        if tok_url == img_url and va.cloud_image_url:
            va.cloud_token_url = va.cloud_image_url
        else:
            local_t = resolve_local_image_path(tok_url)
            if local_t and os.path.exists(local_t):
                try:
                    va.cloud_token_url = storage.upload_file(local_t, category=tok_category)
                    upload_count += 1
                except Exception as e:
                    print(f"[Assets API] Failed to upload VTT asset token for '{va.name}': {e}")

    return upload_count


@router.get("/vtt-assets/{campaign_id}", response_model=List[VttAssetResponse])
def list_vtt_assets(campaign_id: str, db: Session = Depends(get_db)):
    """Lists all non-creature VTT assets (map objects, traps, loot items, AoE markers) for a campaign."""
    campaign = db.query(Campaign).filter_by(id=campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    assets = db.query(VttAsset).filter_by(campaign_id=campaign_id).order_by(VttAsset.created_at.desc()).all()
    return [serialize_vtt_asset(va) for va in assets]


@router.post("/vtt-assets", response_model=VttAssetResponse, status_code=status.HTTP_201_CREATED)
def save_vtt_asset(payload: SaveVttAssetRequest, db: Session = Depends(get_db)):
    """Saves or updates a VTT map asset (map_object, trap, loot_item, aoe_marker) with local-first display and optional auto-upload."""
    campaign = db.query(Campaign).filter_by(id=payload.campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found.")

    clean_name = (payload.name or "").strip() or "Untitled VTT Asset"
    clean_type = (payload.asset_type or "map_object").strip().lower()
    if clean_type not in ("map_object", "trap", "loot_item", "aoe_marker"):
        clean_type = "map_object"

    va = None
    if payload.asset_id:
        va = db.query(VttAsset).filter_by(id=payload.asset_id, campaign_id=payload.campaign_id).first()
    if not va:
        va = db.query(VttAsset).filter(
            VttAsset.campaign_id == payload.campaign_id,
            VttAsset.name.ilike(clean_name),
            VttAsset.asset_type == clean_type
        ).first()

    img_url = payload.image_url.strip()
    tok_url = (payload.token_url or payload.image_url).strip()

    if not va:
        va = VttAsset(
            campaign_id=payload.campaign_id,
            name=clean_name,
            asset_type=clean_type,
            description=(payload.description or "").strip(),
            image_url=img_url,
            token_url=tok_url,
            local_image_url=img_url if img_url.startswith("/static/") else None,
            local_token_url=tok_url if tok_url.startswith("/static/") else None
        )
        db.add(va)
    else:
        va.name = clean_name
        va.asset_type = clean_type
        if payload.description is not None:
            va.description = payload.description.strip()
        va.image_url = img_url
        va.token_url = tok_url
        if img_url.startswith("/static/"):
            va.local_image_url = img_url
        if tok_url.startswith("/static/"):
            va.local_token_url = tok_url

    storage = get_campaign_storage_provider(str(payload.campaign_id), db)
    cfg = dict(campaign.cloud_storage_config or {})
    auto_upload_on_save = bool(cfg.get("auto_upload_on_save", False))
    if storage.is_configured() and not isinstance(storage, LocalStorageProvider) and auto_upload_on_save:
        _upload_vtt_asset_files_to_cloud(va, storage)

    db.commit()
    db.refresh(va)
    pruned_files, freed_bytes = cleanup_old_generated_images(
        db, keep_unreferenced=0 if payload.prune_unsaved else 20
    )

    try:
        sync_campaign_to_disk(str(payload.campaign_id), db)
    except Exception as e:
        print(f"[Assets API] Failed to sync campaign to disk: {e}")

    serialized = serialize_vtt_asset(va)
    serialized["pruned_files"] = pruned_files
    serialized["freed_bytes"] = freed_bytes
    return serialized


@router.delete("/vtt-assets/{asset_id}")
def delete_vtt_asset(asset_id: str, db: Session = Depends(get_db)):
    """Deletes a VTT map asset from the library and syncs the campaign JSON."""
    va = db.query(VttAsset).filter_by(id=asset_id).first()
    if not va:
        raise HTTPException(status_code=404, detail="VTT asset not found.")
    campaign_id = str(va.campaign_id)
    name = va.name
    db.delete(va)
    db.commit()

    try:
        sync_campaign_to_disk(campaign_id, db)
    except Exception as e:
        print(f"[Assets API] Failed to sync campaign to disk: {e}")

    return {"success": True, "message": f"Deleted VTT asset '{name}'.", "id": asset_id}


@router.post("/vtt-assets/{asset_id}/upload-cloud")
def upload_vtt_asset_to_cloud_endpoint(asset_id: str, db: Session = Depends(get_db)):
    """1-click uploads a VTT asset's local image and token to cloud storage while keeping in-app display local."""
    va = db.query(VttAsset).filter_by(id=asset_id).first()
    if not va:
        raise HTTPException(status_code=404, detail="VTT asset not found.")

    storage = get_campaign_storage_provider(str(va.campaign_id), db)
    if not storage.is_configured() or isinstance(storage, LocalStorageProvider):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cloud storage is not configured for this campaign. Please configure your bucket in Campaign Settings."
        )

    upload_count = _upload_vtt_asset_files_to_cloud(va, storage)
    db.commit()
    db.refresh(va)

    try:
        sync_campaign_to_disk(str(va.campaign_id), db)
    except Exception as e:
        print(f"[Assets API] Failed to sync campaign to disk: {e}")

    return {
        "success": True,
        "message": f"Successfully uploaded {upload_count} file(s) for '{va.name}' to cloud storage.",
        "asset": serialize_vtt_asset(va)
    }


@router.post("/vtt-assets/{asset_id}/revert-cloud")
def revert_vtt_asset_from_cloud_endpoint(asset_id: str, db: Session = Depends(get_db)):
    """Deletes a VTT asset's cloud files from S3/R2 and clears its cloud URLs while preserving local files."""
    va = db.query(VttAsset).filter_by(id=asset_id).first()
    if not va:
        raise HTTPException(status_code=404, detail="VTT asset not found.")

    storage = get_campaign_storage_provider(str(va.campaign_id), db)
    deleted_count = 0

    for url in {u for u in (va.cloud_image_url, va.cloud_token_url) if u}:
        if storage and not isinstance(storage, LocalStorageProvider):
            try:
                if storage.delete_file_by_url(url):
                    deleted_count += 1
            except Exception as e:
                print(f"[Assets API] Error deleting cloud VTT asset file for '{va.name}': {e}")

    va.cloud_image_url = None
    va.cloud_token_url = None
    if va.local_image_url:
        va.image_url = va.local_image_url
    if va.local_token_url:
        va.token_url = va.local_token_url

    db.commit()
    db.refresh(va)

    try:
        sync_campaign_to_disk(str(va.campaign_id), db)
    except Exception as e:
        print(f"[Assets API] Failed to sync campaign to disk: {e}")

    return {
        "success": True,
        "message": f"Removed cloud files for '{va.name}' and reverted to local storage.",
        "asset": serialize_vtt_asset(va)
    }



