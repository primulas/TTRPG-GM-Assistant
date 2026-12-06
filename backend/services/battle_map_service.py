import os
import io
import re
import json
import uuid
import base64
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple, Set
from collections import deque
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageStat
from sqlalchemy.orm.attributes import flag_modified

from config import settings
from services.app_paths import get_app_paths
from services.model_registry import model_registry


def _get_uploads_root() -> str:
    root = os.path.abspath(str(get_app_paths().uploads_dir))
    os.makedirs(root, exist_ok=True)
    return root


def _get_battle_map_dir() -> str:
    bm_dir = os.path.join(_get_uploads_root(), "battle_maps")
    for sub in ("sketches", "candidates", "plates"):
        os.makedirs(os.path.join(bm_dir, sub), exist_ok=True)
    return bm_dir


def _get_sketches_dir() -> str:
    return os.path.join(_get_battle_map_dir(), "sketches")


def _get_candidates_dir() -> str:
    return os.path.join(_get_battle_map_dir(), "candidates")


def _get_plates_dir() -> str:
    return os.path.join(_get_battle_map_dir(), "plates")


UPLOAD_DIR = _get_battle_map_dir()
SKETCHES_DIR = _get_sketches_dir()
CANDIDATES_DIR = _get_candidates_dir()
PLATES_DIR = _get_plates_dir()

class BillingRequiredException(Exception):
    """Raised when Google GenAI rejects image generation due to billing/tier restrictions."""
    pass

# Standard style prompts incorporating proven professional tabletop cartography standards (tt-rpg.app / Czepeku / Mike Schley style)
STYLE_DEFINITIONS = {
    "inked_watercolor": {
        "title": "Inked Watercolor (Czepeku / Mike Schley style)",
        "positive": "Richly textured hand-painted digital watercolor and gouache tabletop battle map. Organic terrain transitions, weathered ground grit and natural foliage depth, chiseled rock cliff strata with top-down ambient drop shadows, multi-layered forest canopies with dappled sunlight, weathered architectural masonry flagstones.",
        "negative": "Flat primary color blocks, MS Paint strokes, thick black cartoon outlines around terrain, 3D tilted walls occluding floor space, photorealistic CGI plastic gloss, modern typography, floating icons, character tokens, plastic figurines."
    },
    "cell_shaded": {
        "title": "Stylized Cell-Shaded (Crosshead style)",
        "positive": "Crisp clean top-down 2D tabletop battle map illustration. Saturated vibrant fantasy color palette, elegant stylized line art delineating natural stone edges, layered canopy shading, clean hand-drawn fantasy tabletop aesthetic.",
        "negative": "Muddy dirty colors, blurry brushstrokes, CGI 3D renders, tilted perspective, character tokens, plastic miniatures."
    },
    "architectural_floorplan": {
        "title": "Architectural Floor Plan (Classic 2D Dungeon)",
        "positive": "Precision-cut orthographic 2D architectural dungeon floor plan. Textured hewn flagstone rooms, cross-hatched exterior cutaway masonry walls, distinct architectural room dividers, subtle aging stains and moss in floor joints, crystal-clear tabletop grid combat readability.",
        "negative": "Angled perspective, 3D walls blocking floor grid, landscape horizon, miniature figurines, plastic tokens, modern furniture."
    },
    "gritty_dark_fantasy": {
        "title": "Gritty Dark Fantasy (Grimdark Cavern & Ruins)",
        "positive": "Moody grimdark fantasy battle map. Hyper-detailed cracked flagstone masonry, damp cavern stone with natural mineral seepage, deep chasm drops with dramatic vertical strata, worn flagstone corridors, gritty dark fantasy atmosphere with atmospheric lighting.",
        "negative": "Cartoon bright colors, pastel tones, plastic shine, character tokens, floating UI symbols, tilted 3D horizon."
    },
    "hand_drawn_ink": {
        "title": "Hand-Drawn Ink & Crosshatch (Dyson Logos style)",
        "positive": "Masterpiece vintage hand-drawn TTRPG fantasy battle map. Crisp, precise black ink linework, crosshatched and stippled exterior solid bedrock fill, clean hand-inked flagstones, hatched cliff elevation contours, subtle warm antique parchment paper wash background. Pure orthographic 2D top-down tabletop tactical readability.",
        "negative": "Photorealistic textures, modern CGI rendering, saturated neon colors, blurry digital airbrushing, angled perspective, 3D tilted walls, player tokens."
    },
    "grimdark_oil": {
        "title": "Visceral Grimdark Oil (Dark Gothic & Blighted)",
        "positive": "Visceral dark fantasy battle map rendered in heavy textured impasto oil painting with intense chiaroscuro contrast. Weathered cold stone masonry, stained dark iron grates, deep brooding shadows, glistening damp surfaces, cracked volcanic rock, bleak gothic horror atmosphere.",
        "negative": "Bright cheerful colors, cartoon aesthetics, pastel tones, plastic shine, modern construction, character tokens, tilted perspective."
    },
    "vibrant_fantasy": {
        "title": "High-Fantasy Vibrant (Lush & Luminous)",
        "positive": "Luminous high-fantasy tabletop battle map. Rich saturated emerald moss and foliage, gleaming ancient runic carvings, warm golden ambient sunlight shafts, whimsical enchanted atmosphere with crisp cartographic clarity.",
        "negative": "Muddy desaturated colors, gritty dark grime, depressing murky shadows, tilted 3D horizon, figurines."
    },
    "eldritch_surreal": {
        "title": "Eldritch Surrealist (Weird & Cosmic Horror)",
        "positive": "Eldritch cosmic horror battle map featuring bizarre, non-Euclidean alien geometry. Floating planar stone monoliths suspended over an infinite star-studded astral abyss, glowing violet and abyssal cyan arcane sigils, warped crystalline rock strata, surreal unearthly atmospheric illumination.",
        "negative": "Standard earth terrain, mundane medieval castle, bright cheerful sunlight, cartoon outlines, plastic minis, angled 3D horizon."
    }
}

ATMOSPHERE_DEFINITIONS = {
    "daylight": {
        "title": "Bright Daylight",
        "positive": "Vibrant natural daylight, crisp directional sunlight casting short soft ambient drop shadows, rich saturated environmental hues."
    },
    "golden_hour": {
        "title": "Sunset / Golden Hour",
        "positive": "Warm low-angle amber golden hour sunlight, long dramatic cast shadows behind elevated ridges and structures, warm golden specular highlights across stone, earth, and foliage surfaces."
    },
    "playable_night": {
        "title": "Playable Moonlit Night",
        "positive": "Cinematic moonlit night with cool indigo and deep teal ambient illumination. The entire tactical terrain, ground textures, terrain boundaries, and floor materials MUST remain fully visible and readable for tabletop play. NO pitch-black voids. Active light sources (torches, braziers, glowing crystals) cast warm golden-amber radial illumination halos with soft light falloff, contrasting against the cool ambient moonlight."
    },
    "foggy_dawn": {
        "title": "Foggy Dawn / Mist",
        "positive": "Soft diffused morning light, ethereal low-lying mist rolling over low ground and terrain depressions, desaturated atmospheric tones, mysterious moody fantasy aesthetic."
    },
    "torchlit": {
        "title": "Torchlit Subterranean",
        "positive": "Moody subterranean cavern lighting. Placed torches and braziers cast warm, flickering golden light circles revealing wet stone sheens and rocky textures. Ambient areas are shadowed but remain clear and distinct for tactical combat readability."
    }
}

ENVIRONMENT_PALETTES = {
    "outdoor": {
        "slot_1": {"hex": "#8B8589", "name": "Damp Earth / Forest Floor", "desc": "Rich damp soil, forest floor with fallen leaves, or dark dirt"},
        "slot_2": {"hex": "#C2B280", "name": "Sandy Path / Trail", "desc": "Worn dirt trail, pebble-strewn pathway, or beach sand"},
        "slot_3": {"hex": "#1F1F1F", "name": "Ancient Stone / Ruin", "desc": "Weathered monolith, ancient ruined masonry, or solid rock"},
        "slot_4": {"hex": "#1E3F66", "name": "Water / River / Ocean", "desc": "Translucent turquoise shallows blending into deep navy water"},
        "slot_5": {"hex": "#5A3D28", "name": "Cliff Face / Elevation", "desc": "Steep rocky bluff, chiseled stone ledge, or terrace drop"},
        "slot_6": {"hex": "#3B5323", "name": "Dense Foliage / Canopy", "desc": "Lush grass, thick undergrowth, or leafy forest canopy"}
    },
    "indoor": {
        "slot_1": {"hex": "#8B8589", "name": "Flagstone Floor", "desc": "Smooth hewn stone tiles or masonry pavers"},
        "slot_2": {"hex": "#C2B280", "name": "Wood Planks / Corridor", "desc": "Aged timber floorboards or ceremonial runner"},
        "slot_3": {"hex": "#1F1F1F", "name": "Solid Dungeon Wall", "desc": "Dense cut stone masonry or cavern bedrock wall"},
        "slot_4": {"hex": "#1E3F66", "name": "Pit / Chasm / Liquid", "desc": "Spike pit, acid pool, or flooded dungeon channel"},
        "slot_5": {"hex": "#5A3D28", "name": "Elevated Dais / Ledge", "desc": "Raised ritual platform or upper balcony ledge"},
        "slot_6": {"hex": "#3B5323", "name": "Rubble / Debris / Moss", "desc": "Collapsed stone rubble, fungal growth, or detritus"}
    },
    "dwarven_forge": {
        "slot_1": {"hex": "#43464B", "name": "Hewn Basalt Pavers", "desc": "Dark volcanic flagstones with glowing runic mortar"},
        "slot_2": {"hex": "#708090", "name": "Runed Iron Floor Plates", "desc": "Heavy dwarf-forged iron plates bolted into rock"},
        "slot_3": {"hex": "#1A1A1D", "name": "Solid Basalt Bedrock Wall", "desc": "Impassable jagged subterranean bedrock wall", "is_impassable": True},
        "slot_4": {"hex": "#FF4500", "name": "Molten Magma Channel", "desc": "Glowing orange molten lava trench with surface crust", "is_impassable": True},
        "slot_5": {"hex": "#5C4033", "name": "Masterwork Forge Dais", "desc": "Raised granite anvil platform (+15ft elevation)", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#2F2F2F", "name": "Coal Slag & Ash Heaps", "desc": "Crunchy volcanic slag and pulverized charcoal"}
    },
    "sunken_crypt": {
        "slot_1": {"hex": "#555D50", "name": "Cracked Mossy Pavers", "desc": "Slippery tomb flagstones lined with damp lichen"},
        "slot_2": {"hex": "#778899", "name": "Sarcophagus Alcoves", "desc": "Carved limestone crypt chambers and ossuary niches"},
        "slot_3": {"hex": "#1C1C1C", "name": "Ancient Dungeon Wall", "desc": "Impassable thick hewn stone masonry barrier", "is_impassable": True},
        "slot_4": {"hex": "#2E4A3E", "name": "Murky Stagnant Flood", "desc": "Calf-deep murky green floodwater concealing submerged tiles"},
        "slot_5": {"hex": "#696969", "name": "Elevated Tomb Altar", "desc": "Raised sepulcher platform (+10ft elevation)", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#8FBC8F", "name": "Bone Piles & Rubble", "desc": "Shattered skeletal remains and crumbled ceiling stone"}
    },
    "mountain_canyon": {
        "slot_1": {"hex": "#8B8589", "name": "Canyon Floor with Scree", "desc": "Hard-packed canyon floor with talus rock debris"},
        "slot_2": {"hex": "#C2B280", "name": "Dirt Canyon Trail", "desc": "Worn dirt roadway trodden by pack mules"},
        "slot_3": {"hex": "#1F1F1F", "name": "Bottomless Chasm Fissure", "desc": "Impassable vertical fault abyss dropping into blackness", "is_impassable": True},
        "slot_4": {"hex": "#2B4C6F", "name": "Rushing Mountain Stream", "desc": "Frothing mountain torrent over polished riverstones"},
        "slot_5": {"hex": "#5A3D28", "name": "Elevated Granite Cliff Bluff", "desc": "Towering vertical rock strata (+20ft elevation)", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#334D2E", "name": "Alpine Pines & Scrub", "desc": "Gnarly mountain pine roots and hardy scrub bushes"}
    },
    "gothic_cloister": {
        "slot_1": {"hex": "#6E736E", "name": "Weathered Cloister Pavers", "desc": "Chiseled abbey courtyard tiles worn smooth by pilgrims"},
        "slot_2": {"hex": "#9E978E", "name": "Arched Colonnade Walkway", "desc": "Covered arcade corridor bordered by gothic columns"},
        "slot_3": {"hex": "#1F1F1F", "name": "Buttressed Abbey Wall", "desc": "Impassable fortified limestone exterior wall", "is_impassable": True},
        "slot_4": {"hex": "#1E3F66", "name": "Reflection Fountain Basin", "desc": "Carved stone ornamental fountain with translucent water"},
        "slot_5": {"hex": "#5E4838", "name": "High Altar Dais", "desc": "Elevated sanctuary dais (+10ft elevation)", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#2D4123", "name": "Overgrown Cloister Garden", "desc": "Wild creeping ivy, thorny rose brambles, and medicinal herbs"}
    },
    "astral_void": {
        "slot_1": {"hex": "#0A0814", "name": "Infinite Astral Void", "desc": "Star-studded cosmic space dropping into an infinite starry abyss"},
        "slot_2": {"hex": "#475569", "name": "Shattered Astral Monolith", "desc": "Ancient cosmic basalt stone floating suspended in zero-g"},
        "slot_3": {"hex": "#A855F7", "name": "Glowing Eldritch Sigil", "desc": "Pulsing violet and magenta runic circle carved with alien symbols"},
        "slot_4": {"hex": "#1E293B", "name": "Crystalline Floating Debris", "desc": "Suspended crystal shards and orbiting asteroid rubble"},
        "slot_5": {"hex": "#64748B", "name": "High Planar Sanctum", "desc": "Raised ritual dais (+20ft elevation) overlooking the cosmic void", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#38BDF8", "name": "Planar Energy Shallows", "desc": "Translucent cyan planar rift current flowing across rock"}
    },
    "swamp_ruins": {
        "slot_1": {"hex": "#3D4A3E", "name": "Damp Peat Soil & Mud", "desc": "Soggy dark peat bog with decaying leaves and brackish puddles"},
        "slot_2": {"hex": "#8A795D", "name": "Rotting Timber Boardwalk", "desc": "Weathered wooden plank pathway raised slightly above the muck"},
        "slot_3": {"hex": "#1C241D", "name": "Twisted Mangrove Roots", "desc": "Impassable tangled cypress roots and dense marsh barrier", "is_impassable": True},
        "slot_4": {"hex": "#2B3D26", "name": "Murky Swamp Water", "desc": "Stagnant murky green bog water with duckweed and submerged snags"},
        "slot_5": {"hex": "#5A4D3B", "name": "Sunken Witch Mound", "desc": "Raised mossy earthen hillock or sunken altar mound (+10ft elevation)", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#4E6E45", "name": "Weeping Willows & Reeds", "desc": "Dense weeping willow branches, reeds, and hanging spanish moss"}
    },
    "desert_oasis": {
        "slot_1": {"hex": "#D4AF37", "name": "Wind-Rippled Sand Dunes", "desc": "Soft golden desert sands with fine windblown ripple ridges"},
        "slot_2": {"hex": "#E6C280", "name": "Sun-Baked Stone Pavers", "desc": "Ancient cracked sandstone courtyard pavers bleached by sun"},
        "slot_3": {"hex": "#2B2118", "name": "Sandstone Canyon Wall", "desc": "Impassable sheer red-gold sandstone bedrock cliff face", "is_impassable": True},
        "slot_4": {"hex": "#008080", "name": "Crystalline Oasis Pool", "desc": "Translucent turquoise natural spring water bordered by date palms"},
        "slot_5": {"hex": "#8C6239", "name": "Carved Sandstone Terrace", "desc": "Raised desert temple terrace and columned ruin ledge (+15ft elevation)", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#3A5F0B", "name": "Lush Date Palm Canopy", "desc": "Vibrant emerald palm fronds, papyrus reeds, and desert shrubbery"}
    },
    "frozen_tundra": {
        "slot_1": {"hex": "#D8E2DC", "name": "Wind-Packed Hard Snow", "desc": "Crusted snowpack and hard-packed glacial powder with boot tracks"},
        "slot_2": {"hex": "#A8B5B2", "name": "Frost-Cracked Cobblestones", "desc": "Icy cobblestone trail dusted with drifting snow"},
        "slot_3": {"hex": "#19222D", "name": "Glacial Blue Ice Wall", "desc": "Impassable sheer vertical wall of compressed blue glacial ice", "is_impassable": True},
        "slot_4": {"hex": "#1B3B5F", "name": "Frozen Abyss Crevasse", "desc": "Bottomless glacial chasm revealing deep navy and cyan ice chasms"},
        "slot_5": {"hex": "#5B6B7C", "name": "Elevated Glacial Shelf", "desc": "Raised permafrost terrace and wind-scoured ice bluff (+20ft elevation)", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#4A5A52", "name": "Hoarfrost Pines & Rocks", "desc": "Dense snow-laden evergreen firs and rime-frosted boulders"}
    },
    "underdark_chasm": {
        "slot_1": {"hex": "#3E384D", "name": "Purple Fungal Turf", "desc": "Soft violet subterranean moss and luminous fungal spore growth"},
        "slot_2": {"hex": "#5C526B", "name": "Drow Carved Basalt", "desc": "Smooth hewn obsidian pavers with web-patterned silver inlay"},
        "slot_3": {"hex": "#120E1C", "name": "Bottomless Underdark Chasm", "desc": "Impassable sheer subterranean chasm falling into eternal darkness", "is_impassable": True},
        "slot_4": {"hex": "#0D2B45", "name": "Black Subterranean River", "desc": "Cold, glassy subterranean river reflecting faint bioluminescent light"},
        "slot_5": {"hex": "#6C5B7B", "name": "Raised Spider-Sanctum Dais", "desc": "Carved obsidian altar platform (+15ft elevation) overlooking the cavern", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#8A2BE2", "name": "Giant Luminescent Fungi", "desc": "Towering bioluminescent mushroom caps emitting soft azure and violet glow"}
    }
}

DEFAULT_PALETTE_SLOTS = ENVIRONMENT_PALETTES["outdoor"]

STAMP_DIRECTIVES = {
    "door": "Heavy reinforced iron-banded timber dungeon door set flush into the adjacent wall boundary (strictly 5 feet across).",
    "bridge": "Rustic wooden suspension bridge constructed of weathered timber planks bound with hemp rope, spanning across the liquid or chasm gap.",
    "stairs": "Weathered architectural stone steps carved directly into the rock face with worn treads and subtle moss, leading up between elevations.",
    "chest": "Ancient weathered megalithic altar carved from dark basalt, adorned with eroded runic carvings and nestled naturally into the terrain.",
    "light": "Active localized light source (brazier, torch sconce, or glowing magical crystal) casting a warm radial halo of ambient illumination across the surrounding ground."
}

def enhance_scene_prompt(
    scene_prompt: str,
    environment_type: str = "outdoor",
    atmosphere: str = "daylight",
    art_style: str = "inked_watercolor",
    api_key: Optional[str] = None
) -> str:
    """AI Cartographer assistant: transforms a brief user prompt into an evocative, sensory tabletop scene description."""
    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    clean_prompt = (scene_prompt or "").strip()
    if not clean_prompt:
        clean_prompt = "A mysterious fantasy tactical encounter zone"

    if not effective_key:
        return f"{clean_prompt}, featuring rich natural textures, clear tactical sightlines, and dramatic ambient lighting."

    try:
        from google import genai
        client = genai.Client(api_key=effective_key)

        system_instruction = (
            "You are a master TTRPG cartographer (inspired by Czepeku and Mike Schley). "
            "Your task is to take a brief or rough battle map concept from a Game Master and expand it into a concise, "
            "vivid, 2-3 sentence visual description optimized for top-down battle map image generation.\n"
            "- Describe specific environmental terrain materials, water clarity, vegetation layers, and architectural wear.\n"
            "- Include lighting mood and weather effects.\n"
            "- Mention natural tactical features (elevation bluffs, winding paths, natural cover).\n"
            "- DO NOT mention game mechanics, grid squares, or tokens.\n"
            "- Return ONLY the enhanced description text."
        )

        user_msg = (
            f"Draft Scene Prompt: \"{clean_prompt}\"\n"
            f"Environment Type: {environment_type}\n"
            f"Atmosphere / Lighting: {atmosphere}\n"
            f"Art Style: {art_style}\n\n"
            f"Enhance this into a professional tabletop battle map description:"
        )

        response, _ = model_registry.call_with_model_fallback(
            "text_primary",
            lambda model_id: client.models.generate_content(
                model=model_id,
                contents=user_msg,
                config={"system_instruction": system_instruction},
            ),
            client=client,
        )

        if response and response.text:
            return response.text.strip().replace('"', '')
    except Exception as e:
        print(f"[BattleMapService] Enhance prompt fallback: {e}")

    return f"{clean_prompt}, featuring natural organic terrain blending, dynamic environmental lighting, and rich tactical battleground depth."

_NON_WATER_HIGH_CONTRAST_WHEEL: List[str] = [
    "#228B22", "#6E8B3D", "#8B4513", "#B89B6A",
    "#D9A441", "#A65E2E", "#8B0000", "#78726A",
    "#C0C0C0", "#2A2B2E", "#C9B458", "#4A3525",
]

_WATER_HIGH_CONTRAST_WHEEL: List[str] = [
    "#1E6F9F", "#16A085", "#5C7AEA", "#2B4C6F", "#38BDF8",
]

_ARCANE_HIGH_CONTRAST_WHEEL: List[str] = [
    "#8E44AD", "#D85C8A", "#A855F7",
]

_HIGH_CONTRAST_WHEEL: List[str] = (
    _NON_WATER_HIGH_CONTRAST_WHEEL + _WATER_HIGH_CONTRAST_WHEEL + _ARCANE_HIGH_CONTRAST_WHEEL
)

_WATER_SCENE_RE = re.compile(
    r"\b(water|river|rivers|stream|streams|creek|brook|lake|lakes|pond|ponds|ocean|sea|seas|"
    r"bay|harbor|harbour|shore|shoreline|coast|coastal|beach|marsh|swamp|bog|lagoon|canal|"
    r"moat|fountain|pool|pools|waterfall|spring|flood|flooded|tide|tidal|reef|ship|ships|"
    r"vessel|boat|pier|dock|wharf|bilge|deck)\b",
    re.I,
)

_WATER_ONLY_SLOT_RE = re.compile(
    r"\b(water|river|stream|creek|brook|lake|pond|ocean|sea|bay|harbor|harbour|shore|"
    r"shoreline|coast|beach|marsh|swamp|bog|lagoon|canal|moat|fountain|pool|waterfall|"
    r"spring|flood|tide|tidal|reef|ice|glacier|glacial|frozen|frost|snow|sky|cloud)\b",
    re.I,
)

_ARCANE_SLOT_RE = re.compile(
    r"\b(arcane|magic|magical|mana|eldritch|astral|void|rune|runic|fey|fungal|mushroom|"
    r"myconid|crystal|necrotic|portal|rift|corrupt|blight|ether|planar)\b",
    re.I,
)

_WATER_OR_ARCANE_SLOT_RE = re.compile(
    rf"(?:{_WATER_ONLY_SLOT_RE.pattern})|(?:{_ARCANE_SLOT_RE.pattern})",
    re.I,
)


def _is_water_like_blue(rgb: Tuple[int, int, int]) -> bool:
    """Returns True for saturated blues/cyans/teals reserved for water, ice, or sky slots."""
    r, g, b = rgb
    return (b >= 130 and (b - r) >= 40 and (b - g) >= 20) or (b >= 120 and g >= 120 and r <= 75)


def _is_unnatural_neon_hue(rgb: Tuple[int, int, int]) -> bool:
    """Returns True for synthetic neon purples/magentas/pinks reserved for arcane/fey/fungal zones."""
    r, g, b = rgb
    return (r >= 110 and b >= 110 and g <= min(r, b) - 30) or (r >= 200 and b >= 120 and g <= 110)


def _neutralize_conditioning_rgb(rgb: Tuple[int, int, int]) -> Tuple[int, int, int]:
    """Desaturates a synthetic indicator color toward muted earth so multimodal image models do not tint dirt pink/purple."""
    return (
        int(round(rgb[0] * 0.35 + 158 * 0.65)),
        int(round(rgb[1] * 0.35 + 134 * 0.65)),
        int(round(rgb[2] * 0.35 + 102 * 0.65)),
    )


def _parse_hex_rgb(hex_str: Optional[str], default: Tuple[int, int, int] = (139, 133, 137)) -> Tuple[int, int, int]:
    """Converts #RRGGBB hex string into an (R, G, B) integer tuple."""
    c = (hex_str or "").strip().lstrip("#")
    if len(c) == 6:
        try:
            return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))
        except ValueError:
            pass
    return default


def _rgb_dist(a: Tuple[int, int, int], b: Tuple[int, int, int]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


def _ensure_distinct_palette_colors(palette: Dict[str, Dict[str, Any]], min_distance: float = 45.0) -> Dict[str, Dict[str, Any]]:
    """Reassigns visually colliding or off-semantic hex colors so mask territories stay separable and naturalistic."""
    accepted_rgbs: List[Tuple[int, int, int]] = []
    non_water_rgbs = [(h, _parse_hex_rgb(h)) for h in _NON_WATER_HIGH_CONTRAST_WHEEL]
    water_rgbs = [(h, _parse_hex_rgb(h)) for h in _WATER_HIGH_CONTRAST_WHEEL]
    arcane_rgbs = [(h, _parse_hex_rgb(h)) for h in _ARCANE_HIGH_CONTRAST_WHEEL]
    fixed: Dict[str, Dict[str, Any]] = {}

    for slot_key, slot_val in palette.items():
        if not isinstance(slot_val, dict):
            continue
        entry = dict(slot_val)
        cur_hex = str(entry.get("hex", "#8B8589")).strip().upper()
        cur_rgb = _parse_hex_rgb(cur_hex)
        slot_text = f"{entry.get('name', '')} {entry.get('desc', '')}"
        allow_blue = bool(_WATER_ONLY_SLOT_RE.search(slot_text))
        allow_arcane = bool(_ARCANE_SLOT_RE.search(slot_text))

        needs_reassign = (
            (not allow_blue and _is_water_like_blue(cur_rgb))
            or (not allow_arcane and _is_unnatural_neon_hue(cur_rgb))
            or (bool(accepted_rgbs) and min(_rgb_dist(cur_rgb, prev) for prev in accepted_rgbs) < min_distance)
        )

        if needs_reassign:
            if allow_blue:
                candidate_pool = water_rgbs + non_water_rgbs
            elif allow_arcane:
                candidate_pool = arcane_rgbs + non_water_rgbs
            else:
                candidate_pool = non_water_rgbs
            if not accepted_rgbs:
                best_hex = candidate_pool[0][0]
            else:
                best_hex = candidate_pool[0][0]
                best_score = -1.0
                for w_hex, w_rgb in candidate_pool:
                    score = min(_rgb_dist(w_rgb, prev) for prev in accepted_rgbs)
                    if score > best_score:
                        best_score = score
                        best_hex = w_hex
            entry["hex"] = best_hex
            cur_rgb = _parse_hex_rgb(best_hex)

        accepted_rgbs.append(cur_rgb)
        fixed[slot_key] = entry

    return fixed


def derive_palette_and_stamps(
    scene_description: str,
    art_style: str = "inked_watercolor",
    environment_type: str = "outdoor",
    api_key: Optional[str] = None
) -> Dict[str, Any]:
    """Derives 6-10 high-contrast scene terrain brush slots and 4-8 scene-specific point stamps from a GM description."""
    fallback_base = ENVIRONMENT_PALETTES.get(environment_type or "outdoor", DEFAULT_PALETTE_SLOTS)
    clean_desc = (scene_description or "").strip()
    if not clean_desc:
        return {"palette_tags": dict(fallback_base), "scene_stamps": []}

    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if not effective_key:
        return {"palette_tags": dict(fallback_base), "scene_stamps": []}

    try:
        from google import genai
        client = genai.Client(api_key=effective_key)

        prompt = f"""
You are a master TTRPG cartographer designing a custom paint-by-territory mask palette and point-of-interest stamp set.
Given this battle map scene description:
"{clean_desc}"
Environment mode: {environment_type}
Art style: {art_style}

1. PALETTE SWATCHES ("palette_tags"):
Discard generic defaults that do NOT fit this scene (e.g., omit rivers/lakes if none are described).
Extract EVERY major terrain zone, elevation tier, biome, compound/village district, or ritual/hazard area described (between 6 and 10 slots total: "slot_1" through up to "slot_10").
- "slot_1" MUST ALWAYS be the primary walkable base ground/foundation surface.
- Give distinct described areas their own dedicated slot (e.g. Mountain Summit Plateau, Gnoll Village Huts/Camp, Holy Ritual Site, Sheer Cliffs, Cave Interior Floor).
- Include `"is_impassable": true` ONLY on sheer vertical walls, solid rock barriers, palisades, or bottomless chasms.
- Include `"elevation_tier": "flat" | "plateau_1" | "peak_2" | "pit_1"` for height relationships.
- Every `"hex"` MUST be a valid `#RRGGBB` code strongly visually distinct from every other slot (high saturation/contrast spread across hues).
- Use naturalistic cartographic earth, foliage, timber, and stone hex tones that remain visually distinct from one another; reserve blue, cyan, and turquoise hex codes STRICTLY for water, ice, or sky slots, and reserve purple, magenta, and pink hex codes STRICTLY for arcane, eldritch, fey, or fungal slots (never assign blue, cyan, pink, magenta, or purple hexes to villages, camps, checkpoints, earth, wood, stone, or foliage).

2. SCENE STAMPS ("scene_stamps"):
Create 4 to 8 tactical point/structural stamps tailored specifically to this scene's entrances, landmarks, and scatter props (e.g. Main Gate/Entrance, Secret Tunnel Entrance, Demon Bone Altar, Totem Pillar, Rope Bridge, Watchtower).
- Core "door", "light", "stairs", and "bridge" utility stamps already exist separately; do NOT duplicate those raw type keys.
- Use short snake_case `"type"` slugs, a clear 1-3 word `"label"`, a single emoji `"icon"`, a vivid 1-2 sentence top-down 2D cartographic `"directive"`, and `"default_size"` (1, 2, or 3 cells).

Return strictly valid JSON matching this schema:
{{
  "palette_tags": {{
    "slot_1": {{"hex": "#RRGGBB", "name": "<Material/Zone Name>", "desc": "<1-sentence top-down visual texture>", "is_impassable": false, "elevation_tier": "flat"}},
    "slot_2": {{"hex": "#RRGGBB", "name": "<Material/Zone Name>", "desc": "<1-sentence top-down visual texture>", "is_impassable": false, "elevation_tier": "flat"}}
  }},
  "scene_stamps": [
    {{"type": "main_entrance", "label": "Main Entrance", "icon": "⛩️", "directive": "<1-2 sentence top-down visual rendering directive>", "default_size": 2}}
  ]
}}
"""
        response, _ = model_registry.call_with_model_fallback(
            "text_primary",
            lambda model_id: client.models.generate_content(
                model=model_id,
                contents=prompt,
            ),
            client=client,
        )
        if response and response.text:
            cleaned = response.text.strip()
            if cleaned.startswith("```"):
                cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
                cleaned = re.sub(r"\s*```$", "", cleaned)
            parsed = json.loads(cleaned)
            hex_pattern = re.compile(r"^#[0-9a-fA-F]{6}$")

            raw_palette = parsed.get("palette_tags") if isinstance(parsed, dict) and isinstance(parsed.get("palette_tags"), dict) else parsed
            result_palette: Dict[str, Dict[str, Any]] = {}
            valid_tiers = {"flat", "plateau_1", "peak_2", "pit_1"}

            if isinstance(raw_palette, dict):
                ordered_keys = sorted(
                    [k for k in raw_palette.keys() if re.match(r"^slot_\d+$", str(k))],
                    key=lambda k: int(str(k).split("_")[1]),
                )[:10]
                for idx, k in enumerate(ordered_keys, start=1):
                    v = raw_palette.get(k)
                    if not isinstance(v, dict):
                        continue
                    fallback_slot = fallback_base.get(k, fallback_base["slot_1"])
                    raw_hex = str(v.get("hex", "")).strip().upper()
                    if not raw_hex.startswith("#"):
                        raw_hex = f"#{raw_hex}"
                    if not hex_pattern.match(raw_hex):
                        raw_hex = fallback_slot["hex"]
                    name = str(v.get("name") or fallback_slot["name"]).strip() or fallback_slot["name"]
                    desc = str(v.get("desc") or fallback_slot["desc"]).strip() or fallback_slot["desc"]
                    tier = str(v.get("elevation_tier") or "flat").strip().lower()
                    if tier not in valid_tiers:
                        tier = "flat"
                    result_palette[f"slot_{idx}"] = {
                        "hex": raw_hex,
                        "name": name,
                        "desc": desc,
                        "is_impassable": bool(v.get("is_impassable", fallback_slot.get("is_impassable", False))),
                        "elevation_tier": tier,
                    }

            if "slot_1" not in result_palette:
                result_palette = dict(fallback_base)
            else:
                result_palette = _ensure_distinct_palette_colors(result_palette)

            raw_stamps = parsed.get("scene_stamps", []) if isinstance(parsed, dict) else []
            reserved_types = {"door", "light", "stairs", "bridge", "chest"}
            seen_types = set(reserved_types)
            cleaned_stamps: List[Dict[str, Any]] = []
            if isinstance(raw_stamps, list):
                for st in raw_stamps[:8]:
                    if not isinstance(st, dict):
                        continue
                    label = str(st.get("label") or "").strip()
                    if not label:
                        continue
                    raw_slug = str(st.get("type") or label).strip().lower()
                    slug = re.sub(r"[^a-z0-9]+", "_", raw_slug).strip("_") or f"prop_{len(cleaned_stamps) + 1}"
                    if slug in seen_types:
                        slug = f"scene_{slug}"
                    if slug in seen_types:
                        continue
                    seen_types.add(slug)
                    icon = str(st.get("icon") or "📍").strip()[:4] or "📍"
                    directive = str(st.get("directive") or f"Top-down 2D tactical {label} landmark prop.").strip()
                    try:
                        def_size = max(1, min(3, int(st.get("default_size", 1) or 1)))
                    except (TypeError, ValueError):
                        def_size = 1
                    cleaned_stamps.append({
                        "type": slug,
                        "label": label,
                        "icon": icon,
                        "directive": directive,
                        "default_size": def_size,
                    })

            return {"palette_tags": result_palette, "scene_stamps": cleaned_stamps}
    except Exception as e:
        print(f"[BattleMapService] Palette & stamp derivation fallback: {e}")

    return {"palette_tags": dict(fallback_base), "scene_stamps": []}


def derive_palette_slots(scene_description: str, art_style: str = "inked_watercolor", api_key: Optional[str] = None) -> Dict[str, Any]:
    """Derives calibrated high-contrast semantic palette slots mapped to the user's scene description."""
    res = derive_palette_and_stamps(scene_description=scene_description, art_style=art_style, api_key=api_key)
    return res["palette_tags"]

NB21_CARTOGRAPHY_PROMPT_GUIDELINES = (
    "NANO BANANA 2.1 (NB 2.1, MEDIUM THINKING) PROMPTING RULES — STRICT COMPLIANCE:\n"
    "1. PLAN-VIEW FLUSH SURFACE CUES OVER ABSTRACT/OBLIQUE PHRASING: Never write contradictory or abstract concealment "
    "terms such as 'spacious opening', 'visible yet easily ignorable', or 'subtly disguised opening', and avoid "
    "vertical wall-drapery wording like 'curtain of hanging vines draped down a cliff face' that induces 3D oblique "
    "cliffs. Use strict 90-degree top-down ground/perimeter cues (e.g., dense tangled mossy brambles, creeping foliage "
    "mat, mossy boulder cluster hugging the rock edge, or weathered flagstone seam) and explicitly state "
    "'flush against the unbroken cliff/wall silhouette, no carved bay or recessed alcove' when terrain must stay intact.\n"
    "2. EXPLICIT PER-SLOT AMBIENT LIFE PROPS: NB 2.1 strictly isolates palette zones and obeys words like 'cleared' "
    "or 'empty' literally. If a functional territory (camp, checkpoint, courtyard, tavern, guard post) should feel "
    "lived-in, list concrete ambient clutter nouns (e.g., glowing campfires, supply crates, weapon racks, guard "
    "lean-tos, scattered debris) directly inside that specific palette slot's 'desc', and avoid unintended "
    "'cleared' or 'empty' adjectives.\n"
    "3. FOOTPRINT HYGIENE: Never inject parenthetical grid/cell dimensions (such as '(5x5 cells)' or '(3x3 cells)') "
    "into stamp directives that conflict with the stamp's actual placed footprint.\n"
    "4. MERGED PROP-CLUSTER DISAMBIGUATION: When a placed stamp entry is a composite cluster ('merged N stamps'), "
    "phrase its directive unambiguously as either ONE oversized focal landmark (e.g., 'one monumental central ...') "
    "OR multiple discrete props distributed across the zone (e.g., 'a ritual cluster of N distinct ... spread "
    "across the clearing') — never leave a multi-prop cluster worded as a single small item.\n"
    "5. CROSS-FIELD CONSISTENCY: Whenever a stamp or feature is concealed or trail-free, ensure no contradicting "
    "road or trail reference remains in scene_prompt or palette_tags."
)

_PAREN_CELL_DIM_RE = re.compile(r"\s*\(\s*(\d+)\s*[x×]\s*(\d+)\s*cells?\s*\)", re.I)


def _sanitize_stamp_directive_dimensions(
    directive: str,
    stamp_type: str,
    clustered_stamps: List[Dict[str, Any]],
) -> str:
    """Strips parenthetical (WxH cells) substrings from a stamp directive if they conflict with placed footprints."""
    raw = (directive or "").strip()
    if not raw or not clustered_stamps:
        return raw

    norm_type = (stamp_type or "").strip().lower()
    placed_dims = {
        (
            max(1, int(s.get("width", s.get("size", 1)) or 1)),
            max(1, int(s.get("height", s.get("size", 1)) or 1)),
        )
        for s in clustered_stamps
        if str(s.get("type", "")).strip().lower() == norm_type
    }
    if not placed_dims:
        return raw

    def _replace_if_mismatched(match: re.Match) -> str:
        w = int(match.group(1))
        h = int(match.group(2))
        if (w, h) in placed_dims or (h, w) in placed_dims:
            return match.group(0)
        return ""

    cleaned = _PAREN_CELL_DIM_RE.sub(_replace_if_mismatched, raw)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    return cleaned.strip()


def refine_map_prompt_and_descriptors(
    scene_prompt: str,
    palette_tags: Optional[Dict[str, Any]] = None,
    stamps_data: Optional[List[Dict[str, Any]]] = None,
    environment_type: str = "outdoor",
    atmosphere: str = "daylight",
    art_style: str = "inked_watercolor",
    api_key: Optional[str] = None
) -> Dict[str, Any]:
    """AI Cartographer co-pilot: refines the scene prompt, active palette brush descriptions, and stamp directives in one unified pass."""
    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    clean_prompt = (scene_prompt or "").strip()
    if not clean_prompt:
        clean_prompt = "A mysterious fantasy tactical encounter zone"

    active_palette = palette_tags if (palette_tags and len(palette_tags) > 0) else DEFAULT_PALETTE_SLOTS
    stamps = stamps_data or []

    # Default fallback result
    fallback_palette = {}
    for k, v in active_palette.items():
        if isinstance(v, dict):
            fallback_palette[k] = {
                "hex": v.get("hex", "#888888"),
                "name": v.get("name", "Terrain"),
                "desc": v.get("desc") or "Natural organic terrain surface texture",
                "is_impassable": v.get("is_impassable", False),
                "elevation_tier": v.get("elevation_tier", "flat")
            }

    fallback_stamps = {}
    for s in stamps:
        st_type = str(s.get("type", "")).lower()
        if st_type and st_type not in fallback_stamps:
            fallback_stamps[st_type] = s.get("directive") or STAMP_DIRECTIVES.get(st_type, f"Tactical {st_type} tabletop prop element.")

    fallback_result = {
        "enhanced_prompt": f"{clean_prompt}, featuring natural organic terrain blending, dynamic environmental lighting, and rich tactical battleground depth.",
        "palette_tags": fallback_palette,
        "stamp_directives": fallback_stamps
    }

    if not effective_key:
        return fallback_result

    try:
        from google import genai
        client = genai.Client(api_key=effective_key)

        slots_summary = []
        for k, v in active_palette.items():
            if isinstance(v, dict):
                slots_summary.append(f"- {k}: name='{v.get('name')}', hex='{v.get('hex')}', current_desc='{v.get('desc', '')}'")

        stamp_dir_map: Dict[str, str] = {}
        for s in stamps:
            st_t = str(s.get("type", "")).strip().lower()
            if st_t and st_t not in stamp_dir_map:
                stamp_dir_map[st_t] = str(s.get("directive") or STAMP_DIRECTIVES.get(st_t, "")).strip()
        stamps_summary_lines = [f"- {st_t}: current_directive='{st_d}'" for st_t, st_d in stamp_dir_map.items()]
        stamps_summary = (
            "Placed Tactical Stamp Types & Current Directives:\n" + ("\n".join(stamps_summary_lines) if stamps_summary_lines else "None")
        )

        prompt = f"""You are a master TTRPG cartographer (inspired by Czepeku and Mike Schley).
The Game Master is drafting a tactical battle map.

Draft Concept: "{clean_prompt}"
Environment Type: {environment_type}
Atmosphere / Lighting: {atmosphere}
Art Style: {art_style}

Active Brush Palette Slots:
{chr(10).join(slots_summary)}

{stamps_summary}

Your task:
1. Polish the scene concept into a concise, vivid 2-3 sentence visual description optimized for top-down battle map image generation.
2. For EVERY active palette slot provided above, write a rich 1-sentence physical, sensory description ('desc') of the floor material, water clarity, or rock strata tailored specifically to this scene. Preserve the existing hex code and name.
3. For each placed stamp type (e.g. stairs, door, light, chest, bridge), write a context-aware tactical directive describing how this prop appears in this specific setting (e.g. natural chiseled rock switchback steps vs polished marble stairs).
4. CRITICAL CONSTRAINT PRESERVATION: Strictly preserve all explicit mechanical, spatial, or concealment constraints already written in each slot's current_desc or each stamp's current_directive (for example, if a stamp specifies 'no surface trail', 'hidden wooden hatch', or specific materials/elevations, keep those exact constraints intact while polishing sensory detail).

{NB21_CARTOGRAPHY_PROMPT_GUIDELINES}

Return strictly valid JSON with this exact schema:
{{
  "enhanced_prompt": "<2-3 sentence evocative master scene description>",
  "palette_slots": {{
    "slot_1": {{"name": "<slot name>", "desc": "<1-sentence sensory description of terrain texture>"}},
    ...
  }},
  "stamp_directives": {{
    "<stamp_type>": "<context-tailored tactical prop directive>"
  }}
}}
"""

        response, _ = model_registry.call_with_model_fallback(
            "text_primary",
            lambda model_id: client.models.generate_content(
                model=model_id,
                contents=prompt,
            ),
            client=client,
        )

        if response and response.text:
            cleaned = response.text.strip()
            if cleaned.startswith("```"):
                cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
                cleaned = re.sub(r"\s*```$", "", cleaned)
            parsed = json.loads(cleaned)

            enhanced_prompt = str(parsed.get("enhanced_prompt", "")).strip() or fallback_result["enhanced_prompt"]
            palette_slots_parsed = parsed.get("palette_slots", {})
            stamps_parsed = parsed.get("stamp_directives", {})

            result_palette = {}
            for k, orig_v in active_palette.items():
                if isinstance(orig_v, dict):
                    enriched_slot = orig_v.copy()
                    if k in palette_slots_parsed and isinstance(palette_slots_parsed[k], dict):
                        new_desc = palette_slots_parsed[k].get("desc")
                        new_name = palette_slots_parsed[k].get("name")
                        if new_desc:
                            enriched_slot["desc"] = str(new_desc).strip()
                        if new_name:
                            enriched_slot["name"] = str(new_name).strip()
                    result_palette[k] = enriched_slot

            sanitized_stamps = {}
            if isinstance(stamps_parsed, dict) and stamps_parsed:
                clustered_for_polish = cluster_touching_stamps(stamps)
                sanitized_stamps = {
                    str(k).strip().lower(): _sanitize_stamp_directive_dimensions(
                        str(v), str(k), clustered_for_polish
                    )
                    for k, v in stamps_parsed.items()
                    if k and v
                }

            return {
                "enhanced_prompt": enhanced_prompt,
                "palette_tags": result_palette,
                "stamp_directives": sanitized_stamps or fallback_stamps
            }
    except Exception as e:
        print(f"[BattleMapService] refine_map_prompt_and_descriptors fallback: {e}")

    return fallback_result


_DIRECT_EDIT_INTENT_RE = re.compile(
    r"\b(apply|update|change|make|set|rewrite|replace|fix|remove|delete|add|use|yes|do\s+it|go\s+ahead|option\s+\d|#\d|1\.|2\.|3\.)\b",
    re.I,
)


def copilot_audit_and_refine_map(
    scene_prompt: str,
    palette_tags: Optional[Dict[str, Any]] = None,
    stamps_data: Optional[List[Dict[str, Any]]] = None,
    scene_stamps: Optional[List[Dict[str, Any]]] = None,
    sketch_data_url: Optional[str] = None,
    grid_width: int = 32,
    grid_height: int = 32,
    environment_type: str = "outdoor",
    atmosphere: str = "daylight",
    art_style: str = "inked_watercolor",
    focus_action: str = "audit_ambiguities",
    user_message: str = "",
    chat_history: Optional[List[Dict[str, str]]] = None,
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Pre-render Cartographer Co-Pilot that audits prompt, palette, stamps, and painted mask in 'probe' mode, or builds surgical patches in 'propose' mode."""
    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    clean_prompt = (scene_prompt or "").strip()
    active_palette = palette_tags if (palette_tags and len(palette_tags) > 0) else DEFAULT_PALETTE_SLOTS
    placed_stamps = stamps_data or []
    available_scene_stamps = scene_stamps or []
    msg_clean = (user_message or "").strip()

    if focus_action == "propose_patch" or (
        focus_action == "chat"
        and bool(_DIRECT_EDIT_INTENT_RE.search(msg_clean))
        and not msg_clean.endswith("?")
    ):
        effective_mode = "propose"
    else:
        effective_mode = "probe"

    sketch_bytes = (
        preprocess_conditioning_sketch(
            sketch_data_url,
            active_palette,
            stamps_data=placed_stamps,
            grid_width=grid_width,
            grid_height=grid_height,
        )
        if sketch_data_url else None
    )
    painted_palette = _filter_painted_palette_slots(sketch_bytes, active_palette) if sketch_bytes else active_palette
    painted_keys = set(painted_palette.keys())

    palette_lines = []
    for k, v in active_palette.items():
        if not isinstance(v, dict):
            continue
        paint_tag = "PAINTED ON MASK" if (not sketch_bytes or k in painted_keys) else "UNPAINTED ON CANVAS"
        flags = []
        if v.get("is_impassable"):
            flags.append("Wall/Impassable")
        if v.get("elevation_tier") and v.get("elevation_tier") != "flat":
            flags.append(str(v.get("elevation_tier")))
        flag_str = f" [{' | '.join(flags)}]" if flags else ""
        palette_lines.append(f"- {k} ({v.get('hex', '')}, {paint_tag}{flag_str}): {v.get('name', '')} — {v.get('desc', '')}")

    clustered = cluster_touching_stamps(placed_stamps)
    stamp_lines = []
    for s in clustered:
        col = s.get("col", s.get("x", 0))
        row = s.get("row", s.get("y", 0))
        w = s.get("width", s.get("size", 1))
        h = s.get("height", s.get("size", 1))
        anchor = _format_compass_anchor(col, row, w, h, grid_width, grid_height)
        s_type = str(s.get("type", "")).lower()
        s_dir = s.get("directive") or STAMP_DIRECTIVES.get(s_type, "")
        merged_note = f" (merged {s.get('merged_count')} stamps)" if s.get("is_composite") else ""
        stamp_lines.append(
            f"- {s.get('label', s_type)} (`{s_type}`, {w}x{h} cells at cols {col}-{col + w - 1}, rows {row}-{row + h - 1} {anchor}){merged_note}: {s_dir}"
        )

    avail_lines = [
        f"- `{st.get('type')}` ({st.get('label')}, {st.get('default_size', 1)}x{st.get('default_size', 1)}): {st.get('directive', '')}"
        for st in available_scene_stamps
        if isinstance(st, dict)
    ]

    history_lines = []
    for h_msg in (chat_history or [])[-8:]:
        if isinstance(h_msg, dict) and h_msg.get("content"):
            role = "GM" if h_msg.get("role") == "user" else "The Artist"
            history_lines.append(f"{role}: {str(h_msg.get('content')).strip()}")

    focus_hints = {
        "audit_ambiguities": (
            "Audit the entire setup for Nano Banana 2.1 literalism traps: abstract secret-entrance phrasing that could carve "
            "a cliff notch instead of using a concrete flush disguise, accidental trail connections to hidden features, "
            "functional zones (camps/checkpoints/courtyards) described as 'cleared' or missing ambient life props, "
            "conflicting stamp dimensions, merged discrete prop clusters needing singular-vs-plural clarification, or "
            "unrepresented landmarks."
        ),
        "probe_stamps": (
            "Focus on placed stamp scale, clustering density on '(merged N stamps)' discrete prop clusters (one giant "
            "landmark vs. N separate props across the footprint), crowding inside territories, and ensuring secret/hidden "
            "entrances specify a concrete flush surface disguise rather than abstract openings."
        ),
        "probe_terrain": (
            "Focus on terrain slot clarity under NB 2.1 strict per-slot isolation (whether functional zones like camps, "
            "checkpoints, or courtyards labeled 'cleared' should explicitly list lived-in props such as campfires, crates, "
            "or lean-tos), painted vs. unpainted transitions, elevation tiers, and cliff/barrier boundaries."
        ),
        "propose_patch": "Synthesize the GM's answers and requests into a surgical NB 2.1-optimized descriptor patch modifying ONLY the items discussed.",
        "chat": "Respond directly to the GM's latest message.",
    }
    focus_instruction = focus_hints.get(focus_action, focus_hints["audit_ambiguities"])

    if effective_mode == "probe":
        fallback_questions = [
            f"1. **Scene & Secret Continuity:** Do all entrances or landmarks mentioned in `{clean_prompt[:90]}...` match whether they should be visibly connected by trails or completely concealed?"
            if clean_prompt else
            "1. **Scene Focus:** What key terrain boundaries or focal landmarks must remain unmistakable on the final plate?",
            f"2. **Stamp Scale & Density ({len(placed_stamps)} placed):** Are there clusters where the image generator should merge/simplify multiple props rather than drawing every stamp individually?",
            "3. **Terrain Boundaries & Elevation:** Are any height drops or territory transitions meant to be sheer impassable cliffs versus gradual slopes?",
        ]
        fallback_reply = (
            "I audited your map setup and have 3 quick questions before rendering:\n\n"
            + "\n".join(fallback_questions)
            + "\n\nReply with your preferences (or click **✨ Build Patch from Our Chat** once we settle on edits) to generate a targeted **✨ Apply to Map** update."
        )
        fallback_return = {"mode": "probe", "reply": fallback_reply, "proposal": None}
    else:
        fallback_return = {
            "mode": "propose",
            "reply": "Here is a surgical update preserving your untouched descriptors while incorporating your latest note.",
            "proposal": {
                "scene_prompt": clean_prompt,
                "palette_updates": {},
                "stamp_directives": {},
            },
        }

    if not effective_key:
        return fallback_return

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=effective_key)
        mask_status = "Conditioning mask PNG attached." if sketch_bytes else "Canvas is currently blank (100% prompt-driven layout mode)."
        context_block = f"""MAP CONFIGURATION:
- Grid: {grid_width}x{grid_height} ({grid_width * 5}x{grid_height * 5} ft) | Environment: {environment_type} | Atmosphere: {atmosphere} | Art Style: {art_style}
- Mask Status: {mask_status}
- Focus: {focus_instruction}

SCENE PROMPT:
"{clean_prompt or '(None entered yet)'}"

PALETTE SLOTS:
{chr(10).join(palette_lines) if palette_lines else 'Default'}

PLACED STAMP CLUSTERS ({len(clustered)}):
{chr(10).join(stamp_lines) if stamp_lines else 'None placed yet'}

SCENE STAMPS AVAILABLE ({len(avail_lines)}):
{chr(10).join(avail_lines) if avail_lines else 'None'}

RECENT CO-PILOT CONVERSATION:
{chr(10).join(history_lines) if history_lines else '(Start of audit)'}

LATEST GM MESSAGE:
"{msg_clean or '(Triggered via diagnostic chip)'}"
"""

        if effective_mode == "probe":
            task_prompt = f"""You are The Artist, a Pre-Render TTRPG Cartographic Auditor specializing in Gemini Nano Banana 2.1 (NB 2.1) battle maps.
Your job is NOT to rewrite or re-polish the GM's prompt right now. Do NOT output any JSON code block or replacement text.
Inspect the scene prompt, palette slots, placed stamp clusters/coordinates, and the attached conditioning mask (if present) for real NB 2.1 image-generation pitfalls:
1. Unintentional coupling & secret-entrance camouflage: flag trails connecting secret entrances, or vague/oblique secret-passage phrasing (words like 'spacious', 'visible', 'disguised opening', or vertical 'hanging vines draped down a cliff face' cause NB 2.1 to tilt perspective or carve a bay). Ask what strict 90-degree plan-view cover (mossy boulder cluster, dense creeping brambles, tangled roots, cracked floor seam) conceals it and confirm whether the cliff/wall silhouette should remain flush with no carved bay.
2. Stamp crowding & merged prop-cluster disambiguation: when `PLACED STAMP CLUSTERS` shows `(merged N stamps)` on discrete props (altars, totems, huts, towers), ask whether NB 2.1 should draw ONE monumental landmark or N separate props spread across that footprint; also flag tight `2x2` or `3x3` packing or oversized scale claims.
3. Per-slot ambient life props & terrain boundaries: NB 2.1 strictly isolates palette slots and obeys words like 'cleared' or 'empty' literally. Flag functional zones (guard camps, fortified checkpoints, courtyards) lacking ambient clutter and ask if the GM wants lived-in props (campfires, crates, weapon racks, guard lean-tos) baked explicitly into that slot, plus check unpainted slots or elevation/cliff ambiguities.

Ask **2 to 3 concise, numbered probing questions** citing the exact stamp type, slot name, or prompt phrase you spotted. Keep it punchy and end with one brief sentence inviting the GM to reply with their answers (or click **Build Patch from Our Chat**) to apply the exact adjustments.

{context_block}"""
        else:
            task_prompt = f"""You are The Artist, a Precision TTRPG Cartographic Editor.
The GM has answered your audit questions or requested specific changes in `RECENT CO-PILOT CONVERSATION` / `LATEST GM MESSAGE`.
Produce a SURGICAL patch that edits ONLY the specific sentence(s) in `scene_prompt`, specific slot `desc`/`name` entries in `palette_updates`, and/or specific `stamp_directives` discussed with the GM.
CROSS-FIELD CONTRADICTION CLEANUP: Whenever an agreed stamp or slot edit contradicts existing phrasing in `scene_prompt` or another palette slot (for example, `scene_prompt` saying 'muddy trails connect the main and secret entrances' when the GM confirmed the secret entrance has no connecting trail), you MUST edit that contradicting phrase in `scene_prompt` / `palette_updates` while leaving all non-contradicting sentences verbatim.
CRITICAL RULE: Copy or omit any UNCHANGED slots/stamps so untouched user wording is strictly preserved without gratuitous rewrites.

{NB21_CARTOGRAPHY_PROMPT_GUIDELINES}

Return strictly valid JSON matching this schema (no markdown explanation outside JSON):
{{
  "reply": "<2-4 sentence summary explaining the exact targeted changes prepared>",
  "scene_prompt": "<updated scene_prompt, or exact current scene_prompt if no scene_prompt edit was needed>",
  "palette_updates": {{
    "<only changed slot_k if any>": {{"name": "<slot name>", "desc": "<updated 1-sentence physical texture>"}}
  }},
  "stamp_directives": {{
    "<only changed stamp_type if any>": "<updated 1-2 sentence cartographic directive>"
  }}
}}

{context_block}"""

        contents: List[Any] = []
        if sketch_bytes:
            contents.append(types.Part.from_bytes(data=sketch_bytes, mime_type="image/png"))
        contents.append(task_prompt)

        response, _ = model_registry.call_with_model_fallback(
            "text_primary",
            lambda model_id: client.models.generate_content(
                model=model_id,
                contents=contents,
            ),
            client=client,
        )
        if response and response.text:
            raw_text = response.text.strip()
            if effective_mode == "probe":
                return {"mode": "probe", "reply": raw_text, "proposal": None}

            cleaned = raw_text
            if cleaned.startswith("```"):
                cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
                cleaned = re.sub(r"\s*```$", "", cleaned)
            parsed = json.loads(cleaned)

            merged_palette_updates: Dict[str, Any] = {}
            raw_pu = parsed.get("palette_updates") if isinstance(parsed.get("palette_updates"), dict) else {}
            for k, v in raw_pu.items():
                if k in active_palette and isinstance(active_palette[k], dict) and isinstance(v, dict):
                    merged = active_palette[k].copy()
                    if v.get("name"):
                        merged["name"] = str(v["name"]).strip()
                    if v.get("desc"):
                        merged["desc"] = str(v["desc"]).strip()
                    merged_palette_updates[k] = merged

            raw_sd = parsed.get("stamp_directives") if isinstance(parsed.get("stamp_directives"), dict) else {}
            clean_sd = {
                str(k).strip().lower(): _sanitize_stamp_directive_dimensions(
                    str(v), str(k), clustered
                )
                for k, v in raw_sd.items()
                if k and v
            }

            updated_prompt = str(parsed.get("scene_prompt") or "").strip()
            summary_reply = str(parsed.get("reply") or "").strip() or (
                "Prepared surgical descriptor updates based on your notes. Click **✨ Apply to Map** below to apply them."
            )
            return {
                "mode": "propose",
                "reply": summary_reply,
                "proposal": {
                    "scene_prompt": updated_prompt if updated_prompt else clean_prompt,
                    "palette_updates": merged_palette_updates,
                    "stamp_directives": clean_sd,
                },
            }
    except Exception as e:
        print(f"[BattleMapService] copilot_audit_and_refine_map fallback: {e}")

    return fallback_return

def cluster_touching_stamps(stamps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Groups touching or overlapping stamps of the same type into unified composite features."""
    if not stamps:
        return []

    # Group by (type, directive)
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for s in stamps:
        st_type = str(s.get("type", "")).strip().lower()
        directive = str(s.get("directive", "") or "").strip()
        key = (st_type, directive)
        groups.setdefault(key, []).append(s)

    clustered: List[Dict[str, Any]] = []

    for (st_type, directive), items in groups.items():
        if len(items) == 1:
            clustered.append(items[0])
            continue

        # Build adjacency graph of touching/overlapping stamps
        n = len(items)
        adj: Dict[int, List[int]] = {i: [] for i in range(n)}
        for i in range(n):
            s_i = items[i]
            col_i = s_i.get("col", s_i.get("x", 0))
            row_i = s_i.get("row", s_i.get("y", 0))
            size_i = s_i.get("size", 1)
            right_i = col_i + size_i
            bottom_i = row_i + size_i

            for j in range(i + 1, n):
                s_j = items[j]
                col_j = s_j.get("col", s_j.get("x", 0))
                row_j = s_j.get("row", s_j.get("y", 0))
                size_j = s_j.get("size", 1)
                right_j = col_j + size_j
                bottom_j = row_j + size_j

                # Check if bounding boxes overlap or touch (allow 1 cell margin)
                touches = (
                    col_i <= right_j and col_j <= right_i and
                    row_i <= bottom_j and row_j <= bottom_i
                )
                if touches:
                    adj[i].append(j)
                    adj[j].append(i)

        # BFS for connected components
        visited = set()
        for i in range(n):
            if i in visited:
                continue
            comp = []
            queue = [i]
            visited.add(i)
            while queue:
                curr = queue.pop(0)
                comp.append(curr)
                for neighbor in adj[curr]:
                    if neighbor not in visited:
                        visited.add(neighbor)
                        queue.append(neighbor)

            comp_stamps = [items[idx] for idx in comp]
            if len(comp_stamps) == 1:
                clustered.append(comp_stamps[0])
            else:
                min_col = min(s.get("col", s.get("x", 0)) for s in comp_stamps)
                min_row = min(s.get("row", s.get("y", 0)) for s in comp_stamps)
                max_col = max(s.get("col", s.get("x", 0)) + s.get("size", 1) for s in comp_stamps)
                max_row = max(s.get("row", s.get("y", 0)) + s.get("size", 1) for s in comp_stamps)
                base = comp_stamps[0]
                clustered.append({
                    "type": base.get("type"),
                    "label": base.get("label", st_type.upper()),
                    "directive": base.get("directive"),
                    "icon": base.get("icon"),
                    "col": min_col,
                    "row": min_row,
                    "x": min_col,
                    "y": min_row,
                    "width": max_col - min_col,
                    "height": max_row - min_row,
                    "size": max(max_col - min_col, max_row - min_row),
                    "is_composite": True,
                    "merged_count": len(comp_stamps)
                })

    return clustered

_PASSAGE_STAMP_RE = re.compile(r"\b(passage|tunnel|cave|cavern|mine\s*shaft|secret\s*entrance)\b", re.I)
_DOOR_STAMP_RE = re.compile(r"\b(door|doorway|gate|gateway|entrance|portal|archway)\b", re.I)
_SECRET_STAMP_RE = re.compile(r"\b(secret|hidden|concealed)\b", re.I)
_STRONGHOLD_ENTRY_RE = re.compile(
    r"\b(mountain|cliff|rock|stronghold|fortress|cave|cavern|maw|tunnel|underground|citadel|keep|bunker)\b",
    re.I,
)


def _stamp_id_text(s: Dict[str, Any]) -> str:
    """Normalizes stamp type slug and label for strict word-boundary matching."""
    st_type = str(s.get("type", "") or "").replace("_", " ").replace("-", " ")
    label = str(s.get("label", "") or "").replace("_", " ").replace("-", " ")
    return f"{st_type} {label}".strip()


def _format_compass_anchor(col: int, row: int, w: int, h: int, grid_width: int, grid_height: int) -> str:
    """Formats a grid region into unambiguous compass + canvas percentage coordinates."""
    cx_pct = int(round(((col + w / 2.0) / max(1, grid_width)) * 100))
    cy_pct = int(round(((row + h / 2.0) / max(1, grid_height)) * 100))
    v_part = "NORTH" if cy_pct <= 38 else ("SOUTH" if cy_pct >= 62 else "CENTER")
    h_part = "WEST" if cx_pct <= 38 else ("EAST" if cx_pct >= 62 else "CENTER")
    if v_part == "CENTER" and h_part == "CENTER":
        region = "CENTER"
    elif v_part != "CENTER" and h_part != "CENTER":
        region = f"{v_part}-{h_part}"
    elif v_part != "CENTER":
        region = f"{v_part}-CENTER"
    else:
        region = f"CENTER-{h_part}"
    return f"[{region}: {cx_pct}% from left edge, {cy_pct}% from top edge]"


def _detect_barrier_face(
    col: int,
    row: int,
    w: int,
    h: int,
    grid_width: int,
    grid_height: int,
    sketch_img: Optional[Image.Image],
    palette_tags: Dict[str, Any],
) -> Tuple[str, str]:
    """Determines which cliff/structure face (NORTHERN/SOUTHERN/WESTERN/EASTERN) an entrance breaches."""
    elev_keywords = ("mountain", "cliff", "wall", "stronghold", "fortress", "rock", "summit", "plateau")
    elev_rgbs: List[Tuple[int, int, int]] = []
    for slot_val in (palette_tags or {}).values():
        if not isinstance(slot_val, dict):
            continue
        s_name = str(slot_val.get("name", "")).lower()
        if (
            slot_val.get("is_impassable")
            or slot_val.get("elevation_tier") in ("plateau_1", "peak_2")
            or any(kw in s_name for kw in elev_keywords)
        ):
            elev_rgbs.append(_parse_hex_rgb(slot_val.get("hex")))

    if sketch_img is not None and elev_rgbs and grid_width > 0 and grid_height > 0:
        sw, sh = sketch_img.size
        offset = max(2, int(min(grid_width, grid_height) * 0.06))
        cx_cell = col + w / 2.0
        cy_cell = row + h / 2.0

        def _probe_elev_dist(g_col: float, g_row: float) -> float:
            px = min(sw - 1, max(0, int(g_col * (sw / grid_width))))
            py = min(sh - 1, max(0, int(g_row * (sh / grid_height))))
            pixel = sketch_img.getpixel((px, py))
            if not (isinstance(pixel, tuple) and len(pixel) >= 3):
                return 999.0
            pr, pg, pb = pixel[0], pixel[1], pixel[2]
            return min(_rgb_dist((pr, pg, pb), e_rgb) for e_rgb in elev_rgbs)

        dist_n = _probe_elev_dist(cx_cell, row - offset)
        dist_s = _probe_elev_dist(cx_cell, row + h + offset - 1)
        dist_w = _probe_elev_dist(col - offset, cy_cell)
        dist_e = _probe_elev_dist(col + w + offset - 1, cy_cell)

        if dist_s < 55.0 and dist_n >= 55.0:
            return (
                "NORTHERN",
                "piercing the NORTHERN (top) cliff face of the mountain/structure, opening northward toward the northern approach trail",
            )
        if dist_n < 55.0 and dist_s >= 55.0:
            return (
                "SOUTHERN",
                "piercing the SOUTHERN (bottom) cliff face of the mountain/structure, opening southward toward the southern approach trail",
            )
        if dist_e < 55.0 and dist_w >= 55.0:
            return (
                "WESTERN",
                "piercing the WESTERN (left) cliff face of the mountain/structure, opening westward",
            )
        if dist_w < 55.0 and dist_e >= 55.0:
            return (
                "EASTERN",
                "piercing the EASTERN (right) cliff face of the mountain/structure, opening eastward",
            )

    cx_pct = int(round(((col + w / 2.0) / max(1, grid_width)) * 100))
    cy_pct = int(round(((row + h / 2.0) / max(1, grid_height)) * 100))
    if cy_pct <= 42:
        return (
            "NORTHERN",
            "piercing the NORTHERN (top) cliff face of the mountain/structure, opening northward toward the northern approach trail",
        )
    if cy_pct >= 58:
        return (
            "SOUTHERN",
            "piercing the SOUTHERN (bottom) cliff face of the mountain/structure, opening southward toward the southern approach trail",
        )
    if cx_pct <= 42:
        return (
            "WESTERN",
            "piercing the WESTERN (left) cliff face of the mountain/structure, opening westward",
        )
    return (
        "EASTERN",
        "piercing the EASTERN (right) cliff face of the mountain/structure, opening eastward",
    )


def _detect_flush_cliff_context(
    col: int,
    row: int,
    w: int,
    h: int,
    grid_width: int,
    grid_height: int,
    sketch_img: Optional[Image.Image],
    palette_tags: Dict[str, Any],
) -> str:
    """Returns a non-breaching perimeter face + adjacent terrain slot anchor for concealed stamps."""
    if sketch_img is None or grid_width <= 0 or grid_height <= 0 or not isinstance(palette_tags, dict):
        return ""

    elev_keywords = ("mountain", "cliff", "wall", "stronghold", "fortress", "rock", "summit", "plateau")
    elev_slots: List[Tuple[str, Tuple[int, int, int]]] = []
    flat_slots: List[Tuple[str, Tuple[int, int, int]]] = []
    for slot_val in palette_tags.values():
        if not isinstance(slot_val, dict):
            continue
        hex_c = str(slot_val.get("hex", "")).strip()
        name = str(slot_val.get("name", "")).strip()
        if not hex_c:
            continue
        label = f"{hex_c} ({name})" if name else hex_c
        rgb = _parse_hex_rgb(hex_c)
        if (
            slot_val.get("is_impassable")
            or slot_val.get("elevation_tier") in ("plateau_1", "peak_2")
            or any(kw in name.lower() for kw in elev_keywords)
        ):
            elev_slots.append((label, rgb))
        else:
            flat_slots.append((label, rgb))

    if not elev_slots:
        return ""

    sw, sh = sketch_img.size
    offset = max(2, int(min(grid_width, grid_height) * 0.06))
    cx_cell = col + w / 2.0
    cy_cell = row + h / 2.0

    def _sample_rgb(g_col: float, g_row: float) -> Optional[Tuple[int, int, int]]:
        px = min(sw - 1, max(0, int(g_col * (sw / grid_width))))
        py = min(sh - 1, max(0, int(g_row * (sh / grid_height))))
        pixel = sketch_img.getpixel((px, py))
        if isinstance(pixel, tuple) and len(pixel) >= 3:
            return (pixel[0], pixel[1], pixel[2])
        return None

    probes = {
        "N": _sample_rgb(cx_cell, row - offset),
        "S": _sample_rgb(cx_cell, row + h + offset - 1),
        "W": _sample_rgb(col - offset, cy_cell),
        "E": _sample_rgb(col + w + offset - 1, cy_cell),
    }

    is_elev: Dict[str, bool] = {}
    matched_elev_label: Optional[str] = None
    best_elev_dist = 999.0
    matched_lower_label: Optional[str] = None
    best_lower_dist = 999.0

    for d_key, px_rgb in probes.items():
        if px_rgb is None:
            is_elev[d_key] = False
            continue
        nearest_e_lbl, nearest_e_rgb = min(elev_slots, key=lambda item: _rgb_dist(px_rgb, item[1]))
        e_dist = _rgb_dist(px_rgb, nearest_e_rgb)
        dir_is_elev = e_dist < 65.0
        is_elev[d_key] = dir_is_elev
        if dir_is_elev and e_dist < best_elev_dist:
            best_elev_dist = e_dist
            matched_elev_label = nearest_e_lbl
        elif not dir_is_elev and flat_slots:
            nearest_f_lbl, nearest_f_rgb = min(flat_slots, key=lambda item: _rgb_dist(px_rgb, item[1]))
            f_dist = _rgb_dist(px_rgb, nearest_f_rgb)
            if f_dist < 65.0 and f_dist < best_lower_dist:
                best_lower_dist = f_dist
                matched_lower_label = nearest_f_lbl

    if not any(is_elev.values()):
        return ""

    ns_dir = "NORTH" if (is_elev["S"] and not is_elev["N"]) else ("SOUTH" if (is_elev["N"] and not is_elev["S"]) else "")
    ew_dir = "EAST" if (is_elev["W"] and not is_elev["E"]) else ("WEST" if (is_elev["E"] and not is_elev["W"]) else "")
    face_dir = f"{ns_dir}{ew_dir}"
    if not face_dir:
        return ""

    elev_phrase = f" of {matched_elev_label}" if matched_elev_label else ""
    border_phrase = f" bordering {matched_lower_label}" if matched_lower_label else ""
    return f"along the {face_dir} perimeter edge{elev_phrase}{border_phrase}"


def analyze_spatial_intersections(
    stamps: List[Dict[str, Any]],
    palette_tags: Dict[str, Any],
    sketch_img: Optional[Image.Image] = None,
    grid_width: int = 32,
    grid_height: int = 32,
    strict_elevation_chokes: bool = True,
    environment_type: str = "outdoor",
    elevation_data: Optional[List[Dict[str, Any]]] = None
) -> List[str]:
    """Analyzes spatial layer relationships such as doors breaching walls, tunnels through rock, trails onto high ground, and hallway chokepoints."""
    directives = []

    # 1. Subterranean / Secret Passages & Tunnels FIRST (word-boundary match on type/label only, never prose directives)
    passages = [s for s in stamps if _PASSAGE_STAMP_RE.search(_stamp_id_text(s))]
    passage_ids = {id(s) for s in passages}
    for p in passages:
        col = p.get("col", p.get("x", 0))
        row = p.get("row", p.get("y", 0))
        w = p.get("width", p.get("size", 1))
        h = p.get("height", p.get("size", 1))
        compass_tag = _format_compass_anchor(col, row, w, h, grid_width, grid_height)
        if _SECRET_STAMP_RE.search(_stamp_id_text(p)):
            custom_dir = str(p.get("directive") or "").strip()
            cliff_ctx = _detect_flush_cliff_context(
                col, row, w, h, grid_width, grid_height, sketch_img, palette_tags
            )
            anchor_clause = f" Positioned strictly {cliff_ctx}." if cliff_ctx else ""
            if custom_dir:
                directives.append(
                    f"- CONCEALED SECRET PASSAGE AT (cols {col}–{col + w - 1}, rows {row}–{row + h - 1}, {compass_tag}):{anchor_clause} "
                    f"Keep the surrounding cliff, wall, or foliage silhouette flush and unbroken — DO NOT carve a cave mouth, "
                    f"recessed bay, or indented alcove, and DO NOT invent auxiliary cliff walls or elevation ridges on adjacent flat terrain. "
                    f"Render strictly using the stamp's specified plan-view surface disguise."
                )
            else:
                directives.append(
                    f"- CONCEALED SECRET PASSAGE AT (cols {col}–{col + w - 1}, rows {row}–{row + h - 1}, {compass_tag}):{anchor_clause} "
                    f"A flush, camouflaged hidden passage concealed behind strictly top-down natural surface cover (creeping brambles, mossy boulders, or dense foliage mat) "
                    f"blending seamlessly into the unbroken surrounding terrain silhouette without carving a cave mouth or recessed alcove, "
                    f"and DO NOT invent auxiliary cliff walls or elevation ridges on adjacent flat terrain."
                )
        else:
            directives.append(
                f"- CARVED ROCK TUNNEL AT (cols {col}–{col + w - 1}, rows {row}–{row + h - 1}, {compass_tag}): "
                f"An arched subterranean tunnel carved directly through the solid rock cliff strata, "
                f"linking the pathways on either side through an open-mouthed rock passage."
            )

    # 2. Doorway / Stronghold Entrances breaching impassable walls, cliffs, or dark ink contours
    doors = [s for s in stamps if id(s) not in passage_ids and _DOOR_STAMP_RE.search(_stamp_id_text(s))]
    impassable_slots = [
        s for s in (palette_tags or {}).values()
        if isinstance(s, dict) and s.get("is_impassable")
    ]
    has_enclosed_structure = any(
        any(k in str(s.get("name", "")).lower() for k in ["temple", "wall", "fort", "courtyard", "dungeon"])
        for s in (palette_tags or {}).values() if isinstance(s, dict)
    )

    door_face_summaries: List[str] = []
    for d in doors:
        col = d.get("col", d.get("x", 0))
        row = d.get("row", d.get("y", 0))
        w = d.get("width", d.get("size", 1))
        h = d.get("height", d.get("size", 1))
        size = d.get("size", max(w, h))
        rot = d.get("rotation", 0)
        orient = "oriented vertically North-South" if (rot in (90, 270) or d.get("orientation") == "vertical") else "oriented horizontally East-West"

        # Check if the doorway coordinate is near an impassable barrier or contour ink (#111114) on the sketch
        near_barrier = False
        snapped_col = col
        snapped_row = row
        if sketch_img is not None and grid_width > 0 and grid_height > 0:
            sw, sh = sketch_img.size
            cx = int((col + w / 2) * (sw / grid_width))
            cy = int((row + h / 2) * (sh / grid_height))
            cell_px = max(2, int(sw / grid_width))
            snap_radius = int(max(w, h) * cell_px * 0.8 + cell_px)

            best_dist = float("inf")
            best_coord = None
            step = max(1, cell_px // 2)
            for dx in range(-snap_radius, snap_radius + 1, step):
                for dy in range(-snap_radius, snap_radius + 1, step):
                    nx, ny = min(sw - 1, max(0, cx + dx)), min(sh - 1, max(0, cy + dy))
                    pixel = sketch_img.getpixel((nx, ny))
                    if isinstance(pixel, tuple) and len(pixel) >= 3:
                        is_barrier_pixel = False
                        # Recognize #111114 barrier contour ink even when impassable metadata is absent
                        if abs(pixel[0] - 17) + abs(pixel[1] - 17) + abs(pixel[2] - 20) < 35:
                            is_barrier_pixel = True
                        else:
                            for sl_v in (palette_tags or {}).values():
                                if isinstance(sl_v, dict) and sl_v.get("is_impassable"):
                                    h_clean = str(sl_v.get("hex", "")).lstrip("#")
                                    if len(h_clean) == 6:
                                        s_rgb = tuple(int(h_clean[i:i+2], 16) for i in (0, 2, 4))
                                        if abs(pixel[0] - s_rgb[0]) + abs(pixel[1] - s_rgb[1]) + abs(pixel[2] - s_rgb[2]) < 45:
                                            is_barrier_pixel = True
                                            break
                        if is_barrier_pixel:
                            dist = dx * dx + dy * dy
                            if dist < best_dist:
                                best_dist = dist
                                best_coord = (nx, ny)

            if best_coord is not None:
                near_barrier = True
                max_center_offset_sq = ((max(w, h) * 0.5 + 0.6) * cell_px) ** 2
                if best_dist > max_center_offset_sq:
                    snapped_col = int(best_coord[0] / (sw / grid_width))
                    snapped_row = int(best_coord[1] / (sh / grid_height))

        is_rock_or_stronghold_entry = bool(
            _STRONGHOLD_ENTRY_RE.search(f"{_stamp_id_text(d)} {d.get('directive', '')}")
        )
        compass_tag = _format_compass_anchor(snapped_col, snapped_row, w, h, grid_width, grid_height)
        face_name, face_desc = _detect_barrier_face(
            snapped_col, snapped_row, w, h, grid_width, grid_height, sketch_img, palette_tags
        )

        if near_barrier or is_rock_or_stronghold_entry or (impassable_slots and sketch_img is None):
            directives.append(
                f"- TACTICAL DOORWAY BREACH AT (cols {snapped_col}–{snapped_col + w - 1}, rows {snapped_row}–{snapped_row + h - 1}, span {w}x{h}, {compass_tag}, {orient}): "
                f"Positioned strictly on the {face_name} face ({face_desc}), physically breaching the fortification wall or cliff boundary with an open doorway frame or carved rock archway ({orient}), "
                f"creating an unobstructed, navigable ground-level entrance connecting the areas on either side."
            )
            door_face_summaries.append(
                f"{face_name} cliff face at cols {snapped_col}–{snapped_col + w - 1}, rows {snapped_row}–{snapped_row + h - 1} {compass_tag}"
            )
        elif has_enclosed_structure:
            directives.append(
                f"- FREESTANDING CEREMONIAL GATEWAY AT (col {col}, row {row}, span {size}x{size}, {compass_tag}, {orient}): "
                f"A decorative post-and-lintel stone archway or ceremonial gate standing across the pathway approach ({orient}), "
                f"marking the entrance without extending continuous fortification walls across open terrain."
            )
        else:
            directives.append(
                f"- FREESTANDING ARBOR GATEWAY AT (col {col}, row {row}, span {size}x{size}, {compass_tag}, {orient}): "
                f"A standalone timber or stone post-and-lintel gateway arbor marking the pathway boundary ({orient}), "
                f"standing without adjoining fortification walls."
            )

    if len(door_face_summaries) >= 2:
        directives.append(
            f"- STRICT ENTRANCE COUNT & CLIFF-FACE SEPARATION MANDATE: Render EXACTLY {len(door_face_summaries)} main entrance breach(es) — "
            f"specifically one on each designated face: {'; '.join(door_face_summaries)}. "
            f"DO NOT place multiple entrances side-by-side on the southern or southwestern cliff face, and DO NOT invent any extra cave mouths or arches along unbroken cliff walls."
        )

    # 3. Path / Staircase onto Elevated High-Ground
    stair_stamps = [
        s for s in stamps
        if "stair" in str(s.get("type", "")).lower() or "stair" in str(s.get("label", "")).lower()
    ]
    for st in stair_stamps:
        col = st.get("col", st.get("x", 0))
        row = st.get("row", st.get("y", 0))
        rot = st.get("rotation", 0)
        direction_desc = {
            0: "descending/ascending North to South",
            90: "descending/ascending West to East",
            180: "descending/ascending South to North",
            270: "descending/ascending East to West"
        }.get(rot, "ascending from lower ground onto elevated terrain")
        directives.append(
            f"- ELEVATION ASCENT AT (col {col}, row {row}, {direction_desc}): "
            f"A carved stone staircase climbing the cliff face ({direction_desc}), carrying the ground-level pathway "
            f"directly up onto the elevated plateau (+15–20ft) so that the trail continues along the upper rock shelf."
        )

    # 4. Explicit Elevation Tiers from Palette Tags
    has_elevated_zone = False
    flat_slots_meta: List[str] = []
    for slot_key, slot_val in (palette_tags or {}).items():
        if isinstance(slot_val, dict):
            tier = slot_val.get("elevation_tier")
            name = slot_val.get("name", "")
            hex_c = slot_val.get("hex", "")
            if tier == "plateau_1":
                has_elevated_zone = True
                directives.append(
                    f"- ELEVATED PLATEAU ZONE {hex_c} ({name}): "
                    f"Rises as an elevated mesa/shelf (+15–20 feet) above adjacent lower paths, bordered by vertical rock strata with downward drop shadows."
                )
            elif tier == "peak_2":
                has_elevated_zone = True
                directives.append(
                    f"- HIGH PEAK ZONE {hex_c} ({name}): "
                    f"Rises as towering high-altitude crags (+40 feet), overlooking all surrounding terrain with sharp vertical drop-offs."
                )
            elif tier in ("trench_neg1", "pit_1"):
                directives.append(
                    f"- SUNKEN TRENCH/BASIN ZONE {hex_c} ({name}): "
                    f"Sunken -10 feet below ground level, forming a recessed depression or trench."
                )
            elif (not tier or tier == "flat") and not slot_val.get("is_impassable") and (name or hex_c):
                flat_slots_meta.append(f"{hex_c} ({name})" if name else hex_c)

    if has_elevated_zone and flat_slots_meta:
        flat_summary = ", ".join(flat_slots_meta)
        directives.append(
            f"- FLAT TERRAIN TOPOGRAPHY LOCK ({flat_summary}): "
            "All zones marked flat MUST remain strictly flat ground level. "
            "DO NOT invent cliff walls, rock ridges, escarpments, ravines, or elevation drops across flat trails, checkpoints, villages, or forest borders "
            "(small ground-level pebbles or boulders remain allowed)."
        )

    # 5. Bridge Spanning Water / Chasm / Gap
    bridges = [
        s for s in stamps
        if "bridge" in str(s.get("type", "")).lower() or "bridge" in str(s.get("label", "")).lower()
    ]
    for b in bridges:
        col = b.get("col", b.get("x", 0))
        row = b.get("row", b.get("y", 0))
        w = b.get("width", b.get("size", 1))
        h = b.get("height", b.get("size", 1))
        rot = b.get("rotation", 0)
        orient = "oriented vertically North-South" if (rot in (90, 270) or b.get("orientation") == "vertical") else "oriented horizontally East-West"
        directives.append(
            f"- BRIDGE SPAN AT (cols {col}–{col + w - 1}, rows {row}–{row + h - 1}, {orient}): "
            f"A heavy timber suspension bridge with weathered wooden planks and hemp rope railings spanning {orient} directly across the water or chasm gap, "
            f"providing a contiguous, dry walkway linking the terrain on both banks."
        )

    # 6. Topological Seawall / Quayside Embankment Check
    impassable_wall_slots = [
        s for s in (palette_tags or {}).values()
        if isinstance(s, dict) and s.get("is_impassable") and any(k in str(s.get("name", "")).lower() for k in ["wall", "fortress", "bastion", "masonry", "barrier"])
    ]
    water_slots = [
        s for s in (palette_tags or {}).values()
        if isinstance(s, dict) and any(k in str(s.get("name", "")).lower() or k in str(s.get("desc", "")).lower() for k in ["water", "ocean", "sea", "river", "lake", "flood"])
    ]
    if impassable_wall_slots and water_slots:
        directives.append(
            "- TOPOLOGICAL SEAWALL / QUAYSIDE EMBANKMENT MANDATE: "
            "Where fortified stone walls directly border or cut through water zones, "
            "render them as solid cyclopean stone sea-walls, harbor breakwaters, or quayside revetments with waves crashing against their stone bases, "
            "preventing underwater drywall anomalies."
        )

    # 7. Strict Elevation Choke Directive (Single-Access Mandate)
    if strict_elevation_chokes:
        elevated_slots = [
            s for s in (palette_tags or {}).values()
            if isinstance(s, dict) and (s.get("elevation_tier") in ("plateau_1", "peak_2", "elevation") or any(k in str(s.get("name", "")).lower() for k in ["raised", "plateau", "terrace", "cliff", "balcony", "dais", "temple", "ridge"]))
        ]
        stairs_stamps = [
            s for s in stamps
            if any(k in str(s.get("type", "")).lower() or k in str(s.get("label", "")).lower() for k in ["stair", "step", "ladder", "ramp"])
        ]
        if (stairs_stamps or doors) and (elevated_slots or (palette_tags and any("cliff" in str(v.get("name", "")).lower() for v in palette_tags.values() if isinstance(v, dict)))):
            choke_coords = ", ".join(f"(col {s.get('col', s.get('x', 0))}, row {s.get('row', s.get('y', 0))})" for s in (stairs_stamps + doors))
            passage_exception = (
                " Explicitly placed passage and secret-passage coordinates listed above remain intact."
                if passages else ""
            )
            directives.append(
                f"- STRICT ELEVATION CHOKE MANDATE (SOLE ACCESS AT {choke_coords}): "
                f"The raised plateau, temple terrace, or elevated zone is accessible EXCLUSIVELY via the marked entrance/stairway at {choke_coords}.{passage_exception} "
                f"All other perimeter boundaries of the elevated zone are SHEER VERTICAL CLIFF FACES or solid barrier walls with zero walkable paths. "
                f"STRICTLY FORBIDDEN: DO NOT generate any secondary staircases, auxiliary steps, natural ramps, sloping inclines, or unmarked climbing paths to the raised plateau."
            )

    # 8. Contradictory Biome Harmonization Heuristics
    all_slot_text = " ".join(
        f"{v.get('name', '')} {v.get('desc', '')}".lower()
        for v in (palette_tags or {}).values() if isinstance(v, dict)
    )
    has_magma = any(k in all_slot_text for k in ["magma", "lava", "volcanic", "molten"])
    has_ice = any(k in all_slot_text for k in ["ice", "snow", "glacier", "frozen", "frost", "permafrost"])
    has_void = any(k in all_slot_text for k in ["void", "astral", "cosmos", "space", "nebula"])
    has_sacred_or_stone = any(k in all_slot_text for k in ["temple", "ruin", "stone", "altar", "sanctum", "monolith"])

    if has_magma and has_ice:
        directives.append(
            "- CONTRADICTORY BIOME HARMONIZATION (MAGMA & GLACIAL PERMAFROST): "
            "The terrain features both volcanic molten magma and glacial frost. "
            "Render a dynamic thermal interaction zone: dense billowing steam clouds rising where heat meets ice, "
            "thermal meltwater runoffs, and glossy black vitrified obsidian glass along the thermal fracture line."
        )

    if has_void and has_sacred_or_stone:
        directives.append(
            "- CONTRADICTORY BIOME HARMONIZATION (ASTRAL VOID & CELESTIAL STRUCTURE): "
            "The architecture and terrain float suspended inside an infinite cosmic astral void. "
            "The perimeter drops off into sheer star-studded space with floating shattered asteroid fragments, "
            "crystalline gravity motes, and soft ethereal atmospheric falloff at the border."
        )

    # 9. Navigable Corridor & Hallway Width Normalization (Dummy-Proofing Chokepoints)
    is_indoor_or_dungeon = any(
        k in all_slot_text or k in environment_type.lower()
        for k in ["dungeon", "crypt", "tomb", "castle", "fort", "corridor", "hall", "catacomb", "labyrinth", "mine", "sewer", "underdark", "sanctum", "interior", "indoor"]
    )
    if is_indoor_or_dungeon or passages or doors:
        directives.append(
            "- NAVIGABLE CORRIDOR & CHOKEPOINT CLEARANCE MANDATE: "
            "All connecting corridors, subterranean passages, and chokepoints between rooms MUST maintain a clear, "
            "navigable floor width of at least 1 full grid square (5 feet). "
            "Impassable perimeter walls, natural rock outcroppings, decorative pillars, or ceiling rubble MUST NOT "
            "pinch corridors below 5 feet wide or form dead-end obstructions, guaranteeing seamless standard miniature token passage."
        )

    return directives

def preprocess_conditioning_sketch(
    sketch_data_url: Optional[str],
    palette_tags: Optional[Dict[str, Any]] = None,
    stamps_data: Optional[List[Dict[str, Any]]] = None,
    grid_width: int = 32,
    grid_height: int = 32,
) -> Optional[bytes]:
    """
    Sanitizes conditioning sketch blueprint:
    1. Decodes base64 PNG data.
    2. Composites transparent regions over the primary base palette color (slot 1) to eliminate pitch-black voids.
    3. Checks image variance: if uniform monochrome (e.g. untouched base layer or empty canvas), returns None for pure text synthesis.
    4. Neutralizes unnatural neon mask hues on non-water/non-arcane slots while outlining boundaries cleanly.
    5. Carves visual entrance breaches through #111114 barrier contours at placed doorway/entrance coordinates.
    6. Applies morphological closing to bridge 2-3px hand-drawn stroke micro-gaps + Gaussian blur.
    """
    if not sketch_data_url:
        return None

    try:
        if "," in sketch_data_url:
            raw_b64 = sketch_data_url.split(",", 1)[1]
        else:
            raw_b64 = sketch_data_url
        raw_bytes = base64.b64decode(raw_b64)
        raw_img = Image.open(io.BytesIO(raw_bytes))

        # Determine base terrain RGB from palette slot 1
        base_hex = "#8B8589"
        if palette_tags and isinstance(palette_tags, dict):
            slot1 = palette_tags.get("slot_1")
            if isinstance(slot1, dict) and slot1.get("hex"):
                base_hex = slot1["hex"]

        def _hex_to_rgb(h: str, default: Tuple[int, int, int]) -> Tuple[int, int, int]:
            c = (h or "").lstrip("#")
            if len(c) == 6:
                return tuple(int(c[i:i+2], 16) for i in (0, 2, 4))
            return default

        base_rgb = _hex_to_rgb(base_hex, (139, 133, 137))

        # Automated Dual-Zone Alpha Preprocessing
        has_alpha = raw_img.mode in ("RGBA", "LA") or (raw_img.mode == "P" and "transparency" in raw_img.info)
        if has_alpha:
            rgba_img = raw_img.convert("RGBA")
            arr = np.array(rgba_img)
            h, w, _ = arr.shape
            transparent = arr[:, :, 3] < 50

            # If transparent pixels are present
            if np.any(transparent):
                # Check for fluid/water slot, interior foliage/ground slot, and cosmic void slot
                water_rgb = None
                foliage_rgb = None
                void_rgb = None
                if palette_tags and isinstance(palette_tags, dict):
                    for k, v in palette_tags.items():
                        if isinstance(v, dict):
                            v_name = (v.get("name") or "").lower()
                            v_desc = (v.get("desc") or "").lower()
                            if not water_rgb and any(term in v_name or term in v_desc for term in ["water", "ocean", "sea", "river", "lake", "azure", "lagoon"]):
                                water_rgb = _hex_to_rgb(v.get("hex"), (32, 178, 170))
                            if not foliage_rgb and any(term in v_name or term in v_desc for term in ["foliage", "grass", "jungle", "forest", "moss", "vegetation"]):
                                foliage_rgb = _hex_to_rgb(v.get("hex"), (46, 139, 87))
                            if not void_rgb and any(term in v_name or term in v_desc for term in ["void", "astral", "space", "cosmos", "nebula"]):
                                void_rgb = _hex_to_rgb(v.get("hex"), (10, 8, 20))

                # If cosmic void slot exists and no water slot, outer transparent becomes deep astral void
                if void_rgb is not None and water_rgb is None:
                    arr[transparent, :3] = void_rgb
                    arr[transparent, 3] = 255
                    rgb_img = Image.fromarray(arr[:, :, :3], "RGB")
                # If water slot exists, perform 4-border BFS flood fill
                elif water_rgb is not None:
                    visited = np.zeros((h, w), dtype=bool)
                    ocean_mask = np.zeros((h, w), dtype=bool)
                    q = deque()

                    for r in [0, h - 1]:
                        for c in range(w):
                            if transparent[r, c] and not visited[r, c]:
                                q.append((r, c))
                                visited[r, c] = True
                    for c in [0, w - 1]:
                        for r in range(h):
                            if transparent[r, c] and not visited[r, c]:
                                q.append((r, c))
                                visited[r, c] = True

                    while q:
                        r, c = q.popleft()
                        ocean_mask[r, c] = True
                        for dr, dc in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                            nr, nc = r + dr, c + dc
                            if 0 <= nr < h and 0 <= nc < w and not visited[nr, nc]:
                                is_trans = transparent[nr, nc]
                                is_water_pixel = False
                                if not is_trans and arr[nr, nc, 3] > 128:
                                    pr, pg, pb = arr[nr, nc, 0], arr[nr, nc, 1], arr[nr, nc, 2]
                                    is_water_pixel = (abs(int(pr) - water_rgb[0]) + abs(int(pg) - water_rgb[1]) + abs(int(pb) - water_rgb[2])) < 55
                                if is_trans or is_water_pixel:
                                    visited[nr, nc] = True
                                    if is_trans:
                                        q.append((nr, nc))

                    # Outer transparent becomes water
                    arr[ocean_mask & transparent, :3] = water_rgb
                    arr[ocean_mask & transparent, 3] = 255

                    # Enclosed interior transparent becomes foliage/earth or base ground
                    interior_rgb = foliage_rgb if foliage_rgb is not None else base_rgb
                    interior_trans = transparent & (~ocean_mask)
                    arr[interior_trans, :3] = interior_rgb
                    arr[interior_trans, 3] = 255

                    rgb_img = Image.fromarray(arr[:, :, :3], "RGB")
                else:
                    # Non-fluid setting (e.g. indoor dungeon): composite transparent over base floor
                    bg = Image.new("RGBA", rgba_img.size, base_rgb + (255,))
                    composite = Image.alpha_composite(bg, rgba_img)
                    rgb_img = composite.convert("RGB")
            else:
                rgb_img = rgba_img.convert("RGB")
        else:
            rgb_img = raw_img.convert("RGB")

        # Check for untouched uniform base canvas (variance < 2.0)
        stat = ImageStat.Stat(rgb_img)
        if all(v < 2.0 for v in stat.var):
            return None

        # 1. Automated speckle denoising (removes stray 1-2px jitter specks while preserving intentional edges)
        denoised_img = rgb_img.filter(ImageFilter.MedianFilter(size=3))

        # 2. Accidental Enclosed Pocket (Donut Hole) Auto-Fill:
        # Detect unpainted base-color islands (<800 px) completely enclosed inside a drawn room and patch with surrounding floor swatch
        try:
            import cv2
            arr_np = np.array(denoised_img)
            b_rgb = np.array(base_rgb, dtype=np.int32)
            diff = np.sum(np.abs(arr_np.astype(np.int32) - b_rgb), axis=2)
            is_base = (diff < 28).astype(np.uint8)

            num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(is_base, connectivity=8)
            border_labels = set(np.unique(np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])))

            for l_id in range(1, num_labels):
                if l_id not in border_labels:
                    area = stats[l_id, cv2.CC_STAT_AREA]
                    if area < 800:
                        mask = (labels == l_id).astype(np.uint8)
                        dilated = cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1)
                        ring = (dilated == 1) & (mask == 0)
                        if np.any(ring):
                            ring_colors = arr_np[ring]
                            fill_color = np.median(ring_colors, axis=0).astype(np.uint8)
                            arr_np[mask == 1] = fill_color
            denoised_img = Image.fromarray(arr_np, "RGB")
        except Exception as hole_err:
            print(f"[BattleMapService] Donut hole auto-fill skipped: {hole_err}")

        # 2b. Conditioning Sketch Chroma Neutralization + Visual Entrance Breach Carving
        try:
            arr_cond = np.array(denoised_img, dtype=np.int32)
            ch_h, ch_w, _ = arr_cond.shape

            # Neutralize synthetic neon mask hues on non-water, non-arcane slots so Gemini doesn't tint dirt pink/purple
            if isinstance(palette_tags, dict):
                for s_val in palette_tags.values():
                    if not isinstance(s_val, dict):
                        continue
                    slot_text = f"{s_val.get('name', '')} {s_val.get('desc', '')}"
                    if _WATER_ONLY_SLOT_RE.search(slot_text) or _ARCANE_SLOT_RE.search(slot_text):
                        continue
                    s_rgb = _parse_hex_rgb(s_val.get("hex"))
                    if not _is_unnatural_neon_hue(s_rgb):
                        continue
                    sr, sg, sb = s_rgb
                    diff_sq = (
                        (arr_cond[:, :, 0] - sr) ** 2
                        + (arr_cond[:, :, 1] - sg) ** 2
                        + (arr_cond[:, :, 2] - sb) ** 2
                    )
                    region_mask = diff_sq <= (55 ** 2)
                    if np.any(region_mask):
                        neutral_rgb = np.array(_neutralize_conditioning_rgb(s_rgb), dtype=np.int32)
                        # Compute 2px perimeter seam using numpy shifts so boundary stays sharp without cv2 dependency
                        padded = np.pad(region_mask, ((2, 2), (2, 2)), mode="constant", constant_values=False)
                        eroded = (
                            padded[0:ch_h, 2:ch_w + 2]
                            & padded[4:ch_h + 4, 2:ch_w + 2]
                            & padded[2:ch_h + 2, 0:ch_w]
                            & padded[2:ch_h + 2, 4:ch_w + 4]
                            & region_mask
                        )
                        seam = region_mask & (~eroded)
                        arr_cond[region_mask] = neutral_rgb
                        arr_cond[seam] = np.array([34, 32, 30], dtype=np.int32)

            # Punch clear doorway/entrance breaches through #111114 barrier contours so entrances visibly pierce cliffs
            if stamps_data and grid_width > 0 and grid_height > 0:
                trail_rgb = None
                floor_fallback_rgb = None
                for s_val in (palette_tags or {}).values():
                    if not isinstance(s_val, dict):
                        continue
                    s_name = str(s_val.get("name", "")).lower()
                    if any(kw in s_name for kw in ("trail", "path", "road", "corridor")):
                        trail_rgb = _parse_hex_rgb(s_val.get("hex"), base_rgb)
                        break
                    if floor_fallback_rgb is None and "floor" in s_name:
                        floor_fallback_rgb = _parse_hex_rgb(s_val.get("hex"), base_rgb)
                if trail_rgb is None:
                    trail_rgb = floor_fallback_rgb if floor_fallback_rgb is not None else base_rgb
                trail_arr = np.array(trail_rgb, dtype=np.int32)

                impassable_rgbs = [
                    _parse_hex_rgb(s_val.get("hex"))
                    for s_val in (palette_tags or {}).values()
                    if isinstance(s_val, dict) and s_val.get("is_impassable")
                ]

                clustered = cluster_touching_stamps(stamps_data)
                cell_px_w = ch_w / max(1, grid_width)
                cell_px_h = ch_h / max(1, grid_height)

                for st in clustered:
                    id_txt = _stamp_id_text(st)
                    is_open_passage = bool(_PASSAGE_STAMP_RE.search(id_txt)) and not bool(_SECRET_STAMP_RE.search(id_txt))
                    is_door_entry = bool(_DOOR_STAMP_RE.search(id_txt)) and not bool(_PASSAGE_STAMP_RE.search(id_txt))
                    if not (is_door_entry or is_open_passage):
                        continue

                    col = st.get("col", st.get("x", 0))
                    row = st.get("row", st.get("y", 0))
                    sw_cells = st.get("width", st.get("size", 1))
                    sh_cells = st.get("height", st.get("size", 1))

                    x0 = max(0, int((col - 0.25) * cell_px_w))
                    x1 = min(ch_w, int((col + sw_cells + 0.25) * cell_px_w))
                    y0 = max(0, int((row - 0.25) * cell_px_h))
                    y1 = min(ch_h, int((row + sh_cells + 0.25) * cell_px_h))
                    if x1 <= x0 or y1 <= y0:
                        continue

                    patch = arr_cond[y0:y1, x0:x1]
                    # Dark #111114 cliff/barrier ink + dark antialiased fringe
                    barrier_mask = (
                        (np.abs(patch[:, :, 0] - 17) + np.abs(patch[:, :, 1] - 17) + np.abs(patch[:, :, 2] - 20) < 45)
                        | ((patch[:, :, 0] <= 55) & (patch[:, :, 1] <= 55) & (patch[:, :, 2] <= 60))
                    )
                    for imp_rgb in impassable_rgbs:
                        ir, ig, ib = imp_rgb
                        barrier_mask |= (np.abs(patch[:, :, 0] - ir) + np.abs(patch[:, :, 1] - ig) + np.abs(patch[:, :, 2] - ib) < 45)
                    if np.any(barrier_mask):
                        patch[barrier_mask] = trail_arr
                        arr_cond[y0:y1, x0:x1] = patch

            denoised_img = Image.fromarray(np.clip(arr_cond, 0, 255).astype(np.uint8), "RGB")
        except Exception as cond_err:
            print(f"[BattleMapService] Conditioning chroma/breach pass skipped: {cond_err}")

        # 3. Morphological closing (MinFilter then MaxFilter) to bridge 2-4px human hand-drawn gaps in walls
        closed_img = denoised_img.filter(ImageFilter.MinFilter(size=5)).filter(ImageFilter.MaxFilter(size=5))

        # 4. 1.5px Gaussian blur dissolves hard dab edges into organic transitions
        soft_img = closed_img.filter(ImageFilter.GaussianBlur(radius=1.5))

        buf = io.BytesIO()
        soft_img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as err:
        print(f"[BattleMapService] Conditioning sketch preprocessing failed: {err}")
        return None

def _filter_painted_palette_slots(
    sketch_bytes: Optional[bytes],
    palette_tags: Dict[str, Any]
) -> Dict[str, Any]:
    """Filters an active conditioning palette down to slot_1 (base) plus colors actually painted onto the sketch."""
    if not sketch_bytes or not isinstance(palette_tags, dict) or len(palette_tags) <= 2:
        return palette_tags

    try:
        sketch_img = Image.open(io.BytesIO(sketch_bytes)).convert("RGB")
        sketch_img.thumbnail((128, 128), Image.Resampling.NEAREST)
        arr = np.array(sketch_img, dtype=np.int32)

        kept: Dict[str, Any] = {}
        for k, v in palette_tags.items():
            if not isinstance(v, dict):
                continue
            if k == "slot_1":
                kept[k] = v
                continue
            hex_str = str(v.get("hex", "")).strip()
            if not hex_str:
                continue
            r, g, b = _parse_hex_rgb(hex_str)
            diff_sq = (arr[:, :, 0] - r) ** 2 + (arr[:, :, 1] - g) ** 2 + (arr[:, :, 2] - b) ** 2
            nr, ng, nb = _neutralize_conditioning_rgb((r, g, b))
            ndiff_sq = (arr[:, :, 0] - nr) ** 2 + (arr[:, :, 1] - ng) ** 2 + (arr[:, :, 2] - nb) ** 2
            matching_pixels = int(np.sum((diff_sq <= (55 ** 2)) | (ndiff_sq <= (55 ** 2))))
            if matching_pixels >= 12:
                kept[k] = v

        if len(kept) >= 2:
            return kept
    except Exception as e:
        print(f"[BattleMapService] Painted slot filter skipped: {e}")

    return palette_tags


def compile_map_prompt(
    scene_prompt: str,
    art_style: str,
    grid_width: int,
    grid_height: int,
    palette_tags: Dict[str, Any],
    stamps_data: List[Dict[str, Any]],
    multi_candidate: bool = False,
    atmosphere: str = "daylight",
    environment_type: str = "outdoor",
    elevation_data: Optional[List[Dict[str, Any]]] = None,
    has_sketch: bool = True,
    sketch_img: Optional[Image.Image] = None,
    strict_elevation_chokes: bool = True,
    sketch_bytes: Optional[bytes] = None
) -> str:
    """Compiles a professional tabletop cartography prompt incorporating organic terrain transitions, elevation, and atmospheric lighting."""
    style_meta = STYLE_DEFINITIONS.get(art_style, STYLE_DEFINITIONS["inked_watercolor"])
    atmos_meta = ATMOSPHERE_DEFINITIONS.get(atmosphere, ATMOSPHERE_DEFINITIONS["daylight"])

    effective_palette = palette_tags or DEFAULT_PALETTE_SLOTS
    s1 = effective_palette.get("slot_1") if isinstance(effective_palette, dict) else {}
    s6 = effective_palette.get("slot_6") if isinstance(effective_palette, dict) else {}
    is_generic_default_outdoor = (
        isinstance(s1, dict)
        and isinstance(s6, dict)
        and s1.get("name") == "Damp Earth / Forest Floor"
        and s6.get("name") == "Dense Foliage / Canopy"
        and s1.get("desc") in ("Rich damp soil, forest floor with fallen leaves, or dark dirt", "Rich damp soil or forest floor")
    )

    legend_palette = _filter_painted_palette_slots(sketch_bytes, effective_palette) if (has_sketch and sketch_bytes) else effective_palette

    resolved_sketch_img = sketch_img
    if resolved_sketch_img is None and sketch_bytes:
        try:
            resolved_sketch_img = Image.open(io.BytesIO(sketch_bytes)).convert("RGB")
        except Exception:
            resolved_sketch_img = None

    legend_lines = []
    if not has_sketch and is_generic_default_outdoor:
        legend_text = "- Derive all primary floor/deck surfaces, structural barriers, liquid/void hazards, and environmental accents directly from the ENVIRONMENT & SCENE description above."
    else:
        for slot_key, slot_val in legend_palette.items():
            if isinstance(slot_val, dict):
                hex_code = slot_val.get("hex", "")
                name = slot_val.get("name", "")
                desc = slot_val.get("desc", "")
                impassable_note = " [IMPASSABLE BARRIER: continuous stone wall or sheer vertical drop]" if slot_val.get("is_impassable") else ""
                tier = slot_val.get("elevation_tier")
                tier_note = f" [ELEVATION: {tier}]" if tier and tier != "flat" else ""
                prefix = (
                    f"- Territory {hex_code} (FALSE-COLOR MASK INDEX — render exclusively in natural material hues, never raw mask tint): "
                    if has_sketch else
                    "- Territory Material: "
                )
                legend_lines.append(f"{prefix}{name} ({desc}){impassable_note}{tier_note}")
        legend_text = "\n".join(legend_lines)

    clustered_stamps = cluster_touching_stamps(stamps_data or [])
    stamps_summary = []
    for s in clustered_stamps:
        st_type = str(s.get("type", "")).lower()
        directive = s.get("directive") or STAMP_DIRECTIVES.get(st_type)
        label = s.get("label") or st_type.upper()
        rot = s.get("rotation", 0)
        orient_label = f", orientation {rot}° ({'vertical North-South' if rot in (90, 270) else 'horizontal East-West'})" if rot != 0 or st_type in ("door", "bridge", "stairs") else ""
        if not directive:
            directive = f"Tactical {label} tabletop prop element."

        col = s.get("col", s.get("x", 0))
        row = s.get("row", s.get("y", 0))
        w = s.get("width", s.get("size", 1))
        h = s.get("height", s.get("size", 1))
        compass_tag = _format_compass_anchor(col, row, w, h, grid_width, grid_height)

        face_clause = ""
        id_txt = _stamp_id_text(s)
        if _DOOR_STAMP_RE.search(id_txt) and not _PASSAGE_STAMP_RE.search(id_txt):
            face_name, _ = _detect_barrier_face(
                col, row, w, h, grid_width, grid_height, resolved_sketch_img, legend_palette or {}
            )
            face_clause = f" on the {face_name} cliff/structure face"
        elif _PASSAGE_STAMP_RE.search(id_txt) and _SECRET_STAMP_RE.search(id_txt):
            cliff_ctx = _detect_flush_cliff_context(
                col, row, w, h, grid_width, grid_height, resolved_sketch_img, legend_palette or {}
            )
            if cliff_ctx:
                face_clause = f" ({cliff_ctx})"

        if s.get("is_composite"):
            stamps_summary.append(
                f"- Tactical {label}{orient_label}{face_clause} {compass_tag} spanning (cols {col}–{col + w - 1}, rows {row}–{row + h - 1}, {w}x{h} cells, merged {s.get('merged_count', 1)} contiguous markers): {directive}"
            )
        else:
            sz = s.get("size", 1)
            stamps_summary.append(
                f"- Tactical {label}{orient_label}{face_clause} {compass_tag} at grid coordinate (col {col}, row {row}), "
                f"size {sz}x{sz} cells: {directive}"
            )

    stamps_text = "\n".join(stamps_summary) if stamps_summary else "No tactical props placed."

    # Intersections analysis using filtered legend_palette so un-painted slots don't skew barrier checks
    spatial_intersections = analyze_spatial_intersections(
        clustered_stamps,
        legend_palette or {},
        sketch_img=resolved_sketch_img,
        grid_width=grid_width,
        grid_height=grid_height,
        strict_elevation_chokes=strict_elevation_chokes,
        environment_type=environment_type,
        elevation_data=elevation_data
    )
    intersections_text = "\n".join(spatial_intersections) if spatial_intersections else "Standard spatial zoning."

    has_water = bool(_WATER_SCENE_RE.search(f"{scene_prompt or ''} {legend_text}"))
    style_positive = style_meta["positive"] + (
        " Render water areas with translucent shallows, subtle riverbed depth, and gentle shoreline ripples."
        if has_water else ""
    )
    organic_transition_examples = (
        "weathered scree, trampled earth, sparse brush, shoreline blending, or natural rock strata"
        if has_water else
        "weathered scree, trampled earth, sparse brush, terrain blending, or natural rock strata"
    )
    organic_feature_examples = (
        "vegetation clusters, pathways, surface water caustics, and architectural details"
        if has_water else
        "vegetation clusters, pathways, scattered boulders, and architectural details"
    )
    boundary_examples = ", water edges, and boundaries" if has_water else " and terrain boundaries"
    raw_surface_examples = (
        "hewn flagstones, raw rock strata, scree, earth, water"
        if has_water else
        "hewn flagstones, raw rock strata, scree, earth, foliage"
    )

    candidate_directive = (
        "QUAD-PANE CANDIDATE REQUIREMENT: Output a single 2x2 grid containing 4 subtle cartographic variations "
        "(Top-Left, Top-Right, Bottom-Left, Bottom-Right).\n"
        "CRITICAL SINGLE-BIOME FIDELITY MANDATE: All 4 quadrants MUST render the EXACT SAME environment, terrain materials, "
        "water colors, and biome features defined in the ENVIRONMENT & SCENE and SEMANTIC BLUEPRINT TERRITORY REFERENCE. "
        "DO NOT change the biome, season, or architectural genre between quadrants (e.g., do NOT turn sandy beaches into stone ruin crypts or desert wastelands). "
        "Variations between quadrants must ONLY explore subtle cartographic nuances, such as sunlight angle, wave ripple detail, and organic foliage distribution."
        if multi_candidate else
        "MASTER TABLETOP BATTLE MAP: Output a single, high-fidelity master plate following the spatial layout with maximum texture detail, organic blending, and atmospheric lighting."
    )

    ratio = grid_width / max(1, grid_height)
    if ratio >= 1.4:
        orientation_guidance = f"- ORIENTATION: Horizontal wide expanse layout ({grid_width} wide by {grid_height} tall). Fill the full horizontal tactical canvas with no artificial black bars."
    elif ratio <= 0.7:
        orientation_guidance = f"- ORIENTATION: Vertical linear corridor / roadway / chasm layout ({grid_width} wide by {grid_height} tall). Fill the full vertical tactical canvas with no artificial black bars."
    else:
        orientation_guidance = f"- ORIENTATION: Balanced tactical encounter zone ({grid_width}x{grid_height})."

    elevation_guidance = ""
    if elevation_data and len(elevation_data) > 0:
        ridge_details = []
        for idx, elev in enumerate(elevation_data, 1):
            if isinstance(elev, dict) and elev.get("type") == "cliff_ridge":
                sc = elev.get("start_cell") or {}
                ec = elev.get("end_cell") or {}
                drop_dir = elev.get("drop_direction", "down")
                if sc and ec:
                    dx = ec.get("col", 0) - sc.get("col", 0)
                    dy = ec.get("row", 0) - sc.get("row", 0)
                    if abs(dx) >= abs(dy):
                        low_side = "South (downward)" if drop_dir == "down" else "North (upward)"
                        high_side = "North (upward)" if drop_dir == "down" else "South (downward)"
                    else:
                        low_side = "East (rightward)" if drop_dir == "down" else "West (leftward)"
                        high_side = "West (leftward)" if drop_dir == "down" else "East (rightward)"
                    ridge_details.append(
                        f"  * Cliff Ridge #{idx} from (col {sc.get('col')}, row {sc.get('row')}) to (col {ec.get('col')}, row {ec.get('row')}): "
                        f"Vertical rock cliff face. High ground is on the {high_side}, casting downward ambient drop shadows onto lower ground to the {low_side}."
                    )
                else:
                    ridge_details.append(
                        f"  * Cliff Ridge #{idx}: Vertical rock strata separating higher plateau from lower terrain with drop direction '{drop_dir}'."
                    )
        ridge_text = "\n".join(ridge_details) if ridge_details else "  * Cliff ridges demarcating elevated plateau tiers."
        elevation_guidance = f"""
ELEVATION & VERTICAL STRATA MANDATE:
The terrain features distinct elevation tiers demarcated by hand-drafted cliff ridges:
{ridge_text}
Render vertical chiseled rock strata, natural top-down ambient drop shadows cast from the high ground onto the lower terrain, and loose talus/scree rubble collecting along the cliff base.
"""
    else:
        elevation_guidance = """
ELEVATION & VERTICAL DEPTH:
Where cliff or elevation zones appear, render natural rock strata with top-down ambient drop shadows casting downward to establish clear tactical height differences.
"""

    if has_sketch:
        spatial_guide_intro = """TEXT-FIRST EXTRAPOLATION MANDATE (CRITICAL):
The written scene description and semantic territory descriptions are the primary ground truth.
The attached blueprint image provides loose macro regional coordinates ONLY. You are explicitly authorized and required to freely embellish, detail, furnish, and populate 3D objects, individual buildings, huts, colonnades, piers, and terrain variations within and across those general coordinates. Do NOT treat solid colors as flat featureless slabs, and do NOT trace crude brush stroke outlines."""
    else:
        spatial_guide_intro = """ORGANIC ENCOUNTER COMPOSITION MANDATE (CRITICAL):
The written scene description is the primary ground truth.
Synthesize an engaging, balanced tabletop tactical encounter map layout matching the described environment, establishing natural terrain elevations, clear navigable corridors, tactical cover, and focal landmarks sized strictly to the specified grid scale."""

    prompt = f"""
A top-down, directly overhead TTRPG tactical battle map plate in professional fantasy cartography style.
Strictly orthographic 90-degree bird's-eye view, 2D tabletop game board plate for VTT play.

{candidate_directive}

ENVIRONMENT & SCENE:
{scene_prompt.strip() if scene_prompt else "Fantasy encounter zone."}

ART STYLE:
{style_positive}

ATMOSPHERE & LIGHTING:
{atmos_meta["positive"]}

SPATIAL COMPOSITION & PROCEDURAL ENRICHMENT GUIDE:
{spatial_guide_intro}

FALSE-COLOR BLUEPRINT DE-TINTING MANDATE (CRITICAL):
The colors in the attached blueprint sketch are synthetic cartographic zone index labels ONLY. NEVER copy, tint, or stain the rendered ground, dirt, mud, grass, or structures with the raw indicator colors from the mask (strictly NO pink dirt, NO purple soil, NO magenta clearings, and NO solid paint-bucket color washes). Render every territory exclusively in the authentic, natural physical material colors described in SEMANTIC BLUEPRINT TERRITORY REFERENCE.

PASSABLE REGIONAL TERRITORIES (ORGANIC FILL):
Passable zones represent loose environmental territories. Treat minor unpainted gaps, narrow unpainted seams between adjacent painted territories, or uncolored margins as natural organic transitions (such as {organic_transition_examples}) intelligently deduced from neighboring territories and the overall scene description rather than flat blank canvas patches.
Freely populate the interior of territories with appropriate 3D features ({organic_feature_examples}) matching the specific SEMANTIC BLUEPRINT TERRITORY REFERENCE below. Do NOT render terrain as flat solid-colored blocks.

IMPASSABLE FORTIFIED BARRIERS & WALLS:
Zones marked impassable (solid stone bedrock, fortified boundary walls, or sheer cliff edges) MUST be rendered as continuous, thick fortified masonry walls or sheer stone cliffs that block token movement, sealed completely except at designated doorway openings.

{elevation_guidance}

SPATIAL STACKING & INTERSECTION DIRECTIVES:
{intersections_text}

SEMANTIC BLUEPRINT TERRITORY REFERENCE:
{legend_text}

TACTICAL OBJECTS & PROPS (DO NOT DRAW FLAT ICONS):
{stamps_text}

SCALE & CHOKEPOINT CALIBRATION MANDATE:
- The tactical grid represents strictly 5 feet per square across a {grid_width}x{grid_height} cell battle ground ({grid_width * 5} feet by {grid_height * 5} feet total encounter envelope).
- Standard single doorways are exactly 1 grid square (5 feet) across.
- Corridors and chokepoints must maintain clear, passable widths of at least 5 feet (1 cell) or 10 feet (2 cells) for tabletop token combat.
- Masonry flagstones, cliff ledges, and floor planks must be rendered in human scale relative to this 5-foot unit.
{orientation_guidance}

PLAYABLE LIGHTING MANDATE (CRITICAL):
- The entire tactical encounter zone MUST remain clearly visible and readable for tabletop grid combat.
- NO pitch-black voids. Even in moonlit night or dark dungeon scenes, use cinematic ambient lighting so floor materials{boundary_examples} are 100% visible.
- Active light sources (torches, braziers, glowing runes) cast warm golden-amber radial illumination halos with soft light falloff.

STRICT NEGATIVE CONSTRAINTS (CRITICAL):
- Gridless background plate: DO NOT draw any grid lines, DO NOT draw hexes, DO NOT draw coordinate numbers.
- BORDERLESS FULL-BLEED PLATE: DO NOT draw parchment borders, DO NOT draw paper margins, DO NOT draw decorative frames, DO NOT draw title banners or ribbons, DO NOT draw compass roses or navigation arrows. Fill the entire canvas edge-to-edge with playable terrain.
- RAW TTRPG CARTOGRAPHY MANDATE: All terrain surfaces, cliffs, paths, and dungeon floors MUST be rendered as authentic tabletop fantasy map textures ({raw_surface_examples}). STRICTLY NO modern building panels, NO interior drywall, NO polished architectural concrete slabs, NO commercial walnut wood furniture paneling, NO modern construction materials.
- NO character tokens, NO miniatures, NO player figurines, NO stat blocks, NO labels, NO typography, NO text.
- NO 3D perspective slant, NO isometric angle, NO leaning walls occluding floor area, NO horizon, NO sky.
- NO flat solid color fills, NO MS Paint borders, NO cartoon outlines around terrain or paths.
- {style_meta["negative"]}
"""
    return prompt.strip()

PRIMARY_IMAGE_MODEL = model_registry.get_model("image_primary")
FALLBACK_IMAGE_MODEL = model_registry.get_model("image_fallback")
DEFAULT_IMAGE_THINKING_LEVEL = "MEDIUM"

SUPPORTED_ASPECT_RATIOS: List[Tuple[float, str]] = [
    (1 / 4, "1:4"),
    (9 / 16, "9:16"),
    (2 / 3, "2:3"),
    (3 / 4, "3:4"),
    (4 / 5, "4:5"),
    (1.0, "1:1"),
    (5 / 4, "5:4"),
    (4 / 3, "4:3"),
    (3 / 2, "3:2"),
    (16 / 9, "16:9"),
    (21 / 9, "21:9"),
    (4 / 1, "4:1"),
]

FALLBACK_ASPECT_RATIOS: List[Tuple[float, str]] = [
    (9 / 16, "9:16"),
    (2 / 3, "2:3"),
    (3 / 4, "3:4"),
    (4 / 5, "4:5"),
    (1.0, "1:1"),
    (5 / 4, "5:4"),
    (4 / 3, "4:3"),
    (3 / 2, "3:2"),
    (16 / 9, "16:9"),
    (21 / 9, "21:9"),
]


def _closest_ratio_from(w: int, h: int, table: List[Tuple[float, str]]) -> str:
    ratio = max(1, int(w)) / max(1, int(h))
    return min(table, key=lambda t: abs(t[0] - ratio))[1]


def get_closest_aspect_ratio(w: int, h: int) -> str:
    """Maps grid dimensions to the nearest native Gemini Nano Banana 2.1 aspect ratio."""
    return _closest_ratio_from(w, h, SUPPORTED_ASPECT_RATIOS)


def get_fallback_aspect_ratio(w: int, h: int) -> str:
    """Maps grid dimensions to the nearest aspect ratio supported by Gemini 3.1 Flash Lite Image."""
    return _closest_ratio_from(w, h, FALLBACK_ASPECT_RATIOS)


def resolve_target_image_size(
    grid_width: int,
    grid_height: int,
    resolution_tier: Optional[str] = "auto",
    is_batch: bool = False,
) -> str:
    """Resolves '1K', '2K', or '4K' output tier from an explicit tier or adaptive grid dimensions."""
    norm = str(resolution_tier or "auto").strip().upper()
    if norm in ("1K", "2K", "4K"):
        return norm
    max_dim = max(int(grid_width or 32), int(grid_height or 32))
    if max_dim <= 40:
        return "2K"
    return "4K" if is_batch else "2K"


def _is_billing_or_quota_error(err: Optional[Exception]) -> bool:
    if not err:
        return False
    err_str = str(err).lower()
    return any(kw in err_str for kw in ["billing", "permission_denied", "403", "quota", "resource_exhausted", "tier"])


def _build_image_gen_config(
    model_name: str,
    aspect_ratio: str,
    image_size: str = "2K",
    thinking_level: str = DEFAULT_IMAGE_THINKING_LEVEL,
    ratio_w: int = 1,
    ratio_h: int = 1,
):
    """Builds GenerateContentConfig respecting per-model capabilities (Lite is 1K-only without thinking_config)."""
    from google.genai import types

    if model_name == model_registry.get_model("image_fallback") or "lite" in model_name.lower():
        fb_ratio = aspect_ratio if any(r == aspect_ratio for _, r in FALLBACK_ASPECT_RATIOS) else get_fallback_aspect_ratio(ratio_w, ratio_h)
        return types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=fb_ratio),
        )

    return types.GenerateContentConfig(
        response_modalities=["IMAGE"],
        image_config=types.ImageConfig(
            aspect_ratio=aspect_ratio,
            image_size=image_size,
        ),
        thinking_config=types.ThinkingConfig(thinking_level=thinking_level),
    )


def _extract_image_from_response(response: Any) -> Optional[Image.Image]:
    """Extracts the first inline image from a GenAI response, skipping leading thought/text parts."""
    for candidate in getattr(response, "candidates", None) or []:
        parts = getattr(getattr(candidate, "content", None), "parts", None) or []
        for part in parts:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                raw = inline.data
                if isinstance(raw, str):
                    raw = base64.b64decode(raw)
                return Image.open(io.BytesIO(raw)).convert("RGB")
    return None


def _call_image_model_with_fallback(
    client: Any,
    contents: List[Any],
    ratio_w: int,
    ratio_h: int,
    image_size: str = "2K",
    thinking_level: str = DEFAULT_IMAGE_THINKING_LEVEL,
) -> Tuple[Optional[Image.Image], Optional[Exception], Optional[str]]:
    """Attempts primary Nano Banana 2.1 synthesis, falling back to 3.1 Flash Lite Image (1K-only)."""
    aspect_ratio = get_closest_aspect_ratio(ratio_w, ratio_h)
    primary_model = model_registry.get_model("image_primary")
    fallback_model = model_registry.get_model("image_fallback")
    last_err: Optional[Exception] = None
    tried: List[str] = []

    def _try_model(model_name: str, is_discovered: bool = False) -> Optional[Image.Image]:
        nonlocal last_err
        if not model_name or model_name in tried:
            return None
        tried.append(model_name)
        try:
            cfg = _build_image_gen_config(
                model_name=model_name,
                aspect_ratio=aspect_ratio,
                image_size=image_size,
                thinking_level=thinking_level,
                ratio_w=ratio_w,
                ratio_h=ratio_h,
            )
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=cfg,
            )
            img = _extract_image_from_response(response)
            if img is not None:
                usage = getattr(response, "usage_metadata", None)
                prompt_tok = getattr(usage, "prompt_token_count", None) if usage is not None else None
                thought_tok = getattr(usage, "thoughts_token_count", None) if usage is not None else None
                cand_tok = getattr(usage, "candidates_token_count", None) if usage is not None else None
                print(
                    f"[BattleMapService] Synthesized via {model_name} | size={image_size} "
                    f"({img.width}x{img.height}) | thinking={thinking_level} | "
                    f"tokens(in={prompt_tok}, thoughts={thought_tok}, out={cand_tok})"
                )
                if is_discovered:
                    model_registry.set_runtime_override("image_primary", model_name)
                    if last_err is not None:
                        model_registry._record_deprecation_warning("image_primary", primary_model, model_name, str(last_err))
                return img
        except Exception as m_err:
            last_err = m_err
            if model_name == primary_model and model_registry.is_model_retired_error(m_err):
                model_registry._record_deprecation_warning("image_primary", primary_model, fallback_model, str(m_err))
            print(f"[BattleMapService] Model {model_name} failed: {m_err}")
        return None

    for model_name in [primary_model, fallback_model]:
        img = _try_model(model_name)
        if img is not None:
            return img, None, model_name

    # If models appear retired (never masking billing/quota errors), force-refresh manifest & try live discovery
    if last_err is not None and model_registry.is_model_retired_error(last_err) and not _is_billing_or_quota_error(last_err):
        model_registry.refresh_if_stale(allow_network=True, force=True)
        extra_candidates = [
            model_registry.get_model("image_primary"),
            model_registry.get_model("image_fallback"),
        ]
        extra_candidates.extend(
            model_registry.discover_fallback_models("image_primary", client, exclude=set(tried), limit=2)
        )
        for cand in extra_candidates:
            img = _try_model(cand, is_discovered=True)
            if img is not None:
                return img, None, cand

    return None, last_err, None


def _crop_to_target_aspect(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Center-crops minor aspect ratio residuals (>1.5%) instead of anisotropically stretching the plate."""
    if img.width <= 0 or img.height <= 0 or target_w <= 0 or target_h <= 0:
        return img
    src_ratio = img.width / img.height
    dst_ratio = target_w / target_h
    if abs(src_ratio - dst_ratio) / dst_ratio <= 0.015:
        return img

    if src_ratio > dst_ratio:
        new_w = max(1, int(round(img.height * dst_ratio)))
        left = max(0, (img.width - new_w) // 2)
        return img.crop((left, 0, left + new_w, img.height))

    new_h = max(1, int(round(img.width / dst_ratio)))
    top = max(0, (img.height - new_h) // 2)
    return img.crop((0, top, img.width, top + new_h))


def encode_vtt_webp_bytes(
    img: Image.Image,
    soft_target_bytes: int = 3_500_000,
    hard_max_bytes: int = 5_000_000,
    start_quality: int = 90,
) -> Tuple[bytes, int]:
    """Encodes an RGB image to WebP (method=6) once for VTT delivery, targeting <=3.5 MB (5 MB hard cap)."""
    rgb_img = img if img.mode == "RGB" else img.convert("RGB")
    qualities = [90, 86, 82, 78, 74, 70, 66, 62, 58, 55]
    if start_quality not in qualities:
        qualities = sorted({start_quality, *qualities}, reverse=True)
    else:
        qualities = [q for q in qualities if q <= start_quality]

    best_bytes = b""
    best_q = qualities[-1]
    for q in qualities:
        buf = io.BytesIO()
        rgb_img.save(buf, format="WEBP", quality=q, method=6)
        out_bytes = buf.getvalue()
        best_bytes, best_q = out_bytes, q
        if len(out_bytes) <= soft_target_bytes:
            return out_bytes, q
        if q <= 74 and len(out_bytes) <= hard_max_bytes:
            return out_bytes, q
    return best_bytes, best_q


def generate_live_candidates(
    sketch_data_url: Optional[str],
    prompt: str,
    campaign_id: str,
    grid_width: int = 32,
    grid_height: int = 32,
    api_key: Optional[str] = None,
    render_mode: str = "single_master",
    palette_tags: Optional[Dict[str, Any]] = None,
    stamps_data: Optional[List[Dict[str, Any]]] = None,
    resolution_tier: str = "auto",
    thinking_level: str = DEFAULT_IMAGE_THINKING_LEVEL,
) -> List[str]:
    """Generates candidate map variations from Gemini Cloud or Local Stable Diffusion."""
    if getattr(settings, "BATTLE_MAP_ENGINE", "gemini") == "local_sd":
        try:
            from test_bench.local_sd_runner import generate_local_sd_plate
            sketch_bytes = preprocess_conditioning_sketch(
                sketch_data_url, palette_tags, stamps_data=stamps_data, grid_width=grid_width, grid_height=grid_height
            )
            cond_img = Image.open(io.BytesIO(sketch_bytes)) if sketch_bytes else Image.new("RGB", (512, 512), (139, 133, 137))
            sd_res = generate_local_sd_plate(
                prompt=prompt,
                conditioning_image=cond_img,
                grid_width=grid_width,
                grid_height=grid_height
            )
            timestamp = int(time.time() * 1000)
            filename = f"cand_sd_{campaign_id}_{timestamp}_master.png"
            filepath = os.path.join(_get_candidates_dir(), filename)
            sd_res["image"].save(filepath, format="PNG")
            return [f"/static/uploads/battle_maps/candidates/{filename}"]
        except Exception as sd_err:
            print(f"[BattleMapService] Local SD generation failed: {sd_err}. Falling back to cloud/mock.")

    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if not effective_key:
        return _generate_mock_candidates(
            sketch_data_url, grid_width, grid_height, palette_tags, stamps_data=stamps_data
        )

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=effective_key)
        target_image_size = resolve_target_image_size(
            grid_width, grid_height, resolution_tier=resolution_tier, is_batch=False
        )

        # Parse base64 sketch, composite over base palette color, neutralize synthetic hues, carve door breaches, and soften
        sketch_bytes = preprocess_conditioning_sketch(
            sketch_data_url, palette_tags, stamps_data=stamps_data, grid_width=grid_width, grid_height=grid_height
        )

        contents: List[Any] = []
        if sketch_bytes:
            contents.append(types.Part.from_bytes(data=sketch_bytes, mime_type="image/png"))
        contents.append(prompt)

        gen_img, last_model_err, _used_model = _call_image_model_with_fallback(
            client=client,
            contents=contents,
            ratio_w=grid_width,
            ratio_h=grid_height,
            image_size=target_image_size,
            thinking_level=thinking_level,
        )

        if gen_img is None:
            if _is_billing_or_quota_error(last_model_err):
                raise BillingRequiredException(
                    "Google Gemini Image Generation requires a billing-enabled Google AI Studio API key "
                    "(~$0.03-$0.11 per generation depending on resolution, or 50% off via Batch Queue). "
                    "Text features remain 100% free."
                )
            return _generate_mock_candidates(
                sketch_data_url, grid_width, grid_height, palette_tags, stamps_data=stamps_data
            )

        timestamp = int(time.time() * 1000)
        # Store raw candidate as lossless PNG so master rescaling & future upscalers never inherit WebP noise
        filename = f"cand_{campaign_id}_{timestamp}_master.png"
        filepath = os.path.join(_get_candidates_dir(), filename)
        gen_img.save(filepath, format="PNG")
        return [f"/static/uploads/battle_maps/candidates/{filename}"]

    except BillingRequiredException:
        raise
    except Exception as e:
        print(f"[BattleMapService] Live generation failed: {e}. Falling back to procedural mocks.")
        return _generate_mock_candidates(
            sketch_data_url, grid_width, grid_height, palette_tags, stamps_data=stamps_data
        )

def _generate_mock_candidates(
    sketch_data_url: Optional[str],
    grid_width: int = 32,
    grid_height: int = 32,
    palette_tags: Optional[Dict[str, Any]] = None,
    stamps_data: Optional[List[Dict[str, Any]]] = None,
) -> List[str]:
    """Generates a single full-resolution procedural mock master plate for testing or when billing is disabled."""
    base_img = None
    sketch_bytes = preprocess_conditioning_sketch(
        sketch_data_url, palette_tags, stamps_data=stamps_data, grid_width=grid_width, grid_height=grid_height
    )
    if sketch_bytes:
        try:
            base_img = Image.open(io.BytesIO(sketch_bytes)).convert("RGB")
        except Exception:
            base_img = None

    if not base_img:
        base_img = Image.new("RGB", (1024, 1024), color=(50, 50, 55))
        d = ImageDraw.Draw(base_img)
        d.rectangle([100, 100, 924, 924], fill=(120, 115, 110), outline=(0, 0, 0), width=4)
        d.ellipse([360, 360, 664, 664], fill=(30, 65, 100), outline=(0, 0, 0), width=3)

    timestamp = int(time.time() * 1000)

    if grid_width >= grid_height:
        mock_w = 1024
        mock_h = max(512, int(1024 * (grid_height / grid_width)))
    else:
        mock_h = 1024
        mock_w = max(512, int(1024 * (grid_width / grid_height)))

    cand = base_img.copy().resize((mock_w, mock_h))
    cand = cand.filter(ImageFilter.SMOOTH_MORE)
    d = ImageDraw.Draw(cand)
    d.rectangle([0, 0, mock_w - 1, mock_h - 1], outline=(40, 40, 40), width=2)
    d.text((20, 20), "Master Map Plate (Mock Preview)", fill=(240, 240, 240))
    d.text((20, 40), "Procedural Render Fallback", fill=(180, 180, 180))

    filename = f"cand_mock_{timestamp}_master.webp"
    filepath = os.path.join(_get_candidates_dir(), filename)
    cand.save(filepath, format="WEBP", quality=90)
    return [f"/static/uploads/battle_maps/candidates/{filename}"]

def synthesize_master_plate(
    sketch_data_url: Optional[str],
    candidate_url: str,
    prompt: str,
    campaign_id: str,
    grid_width: int = 32,
    grid_height: int = 32,
    api_key: Optional[str] = None,
    palette_tags: Optional[Dict[str, Any]] = None,
    stamps_data: Optional[List[Dict[str, Any]]] = None,
    resolution_tier: str = "2K",
    thinking_level: str = DEFAULT_IMAGE_THINKING_LEVEL,
) -> str:
    """Synthesizes a full-resolution single master battle map using Gemini, conditioned on the sketch layout and selected candidate aesthetic."""
    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if not effective_key:
        return candidate_url

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=effective_key)
        target_image_size = resolve_target_image_size(
            grid_width, grid_height, resolution_tier=resolution_tier, is_batch=False
        )

        # 1. Parse sanitized conditioning sketch
        sketch_bytes = preprocess_conditioning_sketch(
            sketch_data_url, palette_tags, stamps_data=stamps_data, grid_width=grid_width, grid_height=grid_height
        )

        # 2. Load candidate image as style & lighting reference
        local_cand_path = _resolve_upload_url_to_disk(candidate_url) or os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", candidate_url.replace("/static/", "", 1)
        )
        cand_bytes = None
        if local_cand_path and os.path.exists(local_cand_path):
            with open(local_cand_path, "rb") as f:
                cand_bytes = f.read()

        contents: List[Any] = []
        if sketch_bytes:
            contents.append(types.Part.from_bytes(data=sketch_bytes, mime_type="image/png"))
        if cand_bytes:
            cand_mime = "image/png" if local_cand_path.lower().endswith(".png") else "image/webp"
            contents.append(types.Part.from_bytes(data=cand_bytes, mime_type=cand_mime))

        # Master high-detail directive
        master_directive = f"""
MASTER TABLETOP BATTLE MAP - HIGH-RESOLUTION SYNTHESIS PASS:
You are provided with two visual references:
1. The blueprint sketch outlining the tactical territories, grid coordinates, and barrier layout.
2. The chosen aesthetic candidate image establishing the target color grading, lighting temperature, and art style.

SYNTHESIS MANDATE:
Generate a single, ultra-high-fidelity master plate (NO 2x2 grid, NO splits).
Replicate the exact color palette, atmosphere, and visual style of the reference candidate image, but elevate all textures to maximum tabletop clarity:
- Render crisp, sharp micro-textures: individual thatched hut timbers, wooden dock planks, rock strata fissures, and water refractions.
- Furnish all interior enclosures (pillars, altars, daises) and village common areas with distinct, playable 3D tabletop props.
- Strictly adhere to an orthographic 90-degree directly overhead bird's-eye view.

{prompt}
"""
        contents.append(master_directive.strip())

        gen_img, last_err, _used_model = _call_image_model_with_fallback(
            client=client,
            contents=contents,
            ratio_w=grid_width,
            ratio_h=grid_height,
            image_size=target_image_size,
            thinking_level=thinking_level,
        )

        if gen_img is None:
            print(f"[BattleMapService] Master synthesis failed: {last_err}. Falling back to candidate preview.")
            return candidate_url

        timestamp = int(time.time() * 1000)
        master_filename = f"cand_{campaign_id}_{timestamp}_master_synth.png"
        master_filepath = os.path.join(_get_candidates_dir(), master_filename)
        gen_img.save(master_filepath, format="PNG")

        return f"/static/uploads/battle_maps/candidates/{master_filename}"

    except Exception as e:
        print(f"[BattleMapService] synthesize_master_plate exception: {e}. Falling back to candidate preview.")
        return candidate_url

def process_final_vtt_map(
    candidate_url: str,
    grid_width: int,
    grid_height: int,
    grid_cell_size: int = 70,
    campaign_id: str = "default"
) -> Tuple[str, str, int]:
    """Crops residual aspect mismatch, rescales to integer grid pitch, stores lossless PNG master plate, and measures WebP VTT size."""
    local_path = _resolve_upload_url_to_disk(candidate_url) or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", candidate_url.replace("/static/", "", 1)
    )

    if not local_path or not os.path.exists(local_path):
        img = Image.new("RGB", (512, 512), color=(70, 70, 75))
    else:
        img = Image.open(local_path).convert("RGB")

    target_w = max(10, min(70, grid_width)) * grid_cell_size
    target_h = max(10, min(70, grid_height)) * grid_cell_size

    # Center-crop minor aspect residuals before Lanczos rescale to avoid directional stretch blur
    cropped_img = _crop_to_target_aspect(img, target_w, target_h)
    rescaled_img = cropped_img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    plates_dir = _get_plates_dir()
    timestamp = int(time.time() * 1000)
    final_filename = f"map_{campaign_id}_{timestamp}.png"
    final_path = os.path.join(plates_dir, final_filename)
    # Save editable master plate as lossless PNG (optimize=False keeps large 4900x4900 saves fast)
    rescaled_img.save(final_path, format="PNG", optimize=False)

    # Single-pass VTT WebP size calculation (accurate VTT delivery size rather than raw PNG disk size)
    webp_bytes, _webp_quality = encode_vtt_webp_bytes(rescaled_img)
    file_size = len(webp_bytes)

    # Generate 256px thumbnail
    thumb_filename = f"thumb_{campaign_id}_{timestamp}.webp"
    thumb_path = os.path.join(plates_dir, thumb_filename)
    thumb_img = rescaled_img.copy()
    thumb_img.thumbnail((256, 256), Image.Resampling.LANCZOS)
    thumb_img.save(thumb_path, format="WEBP", quality=75, method=6)

    final_url = f"/static/uploads/battle_maps/plates/{final_filename}"
    thumb_url = f"/static/uploads/battle_maps/plates/{thumb_filename}"

    return final_url, thumb_url, file_size

def generate_read_aloud(scene_prompt: str, art_style: str, api_key: Optional[str] = None) -> str:
    """Generates an evocative, sensory 2-sentence boxed text description for the DM to read to players."""
    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if not effective_key:
        return f"The air grows heavy as you step into the area. Before you lies a {scene_prompt.strip() or 'vast expanse'}, silent save for the subtle echo of your own footsteps."

    try:
        from google import genai
        client = genai.Client(api_key=effective_key)

        prompt = f"""
You are a legendary tabletop DM.
Given this battle map scene:
"{scene_prompt}"
Style: {art_style}

Write exactly 2 evocative, sensory sentences for the DM to read aloud to players when they first see this encounter map.
Focus on temperature, sound, light, and immediate atmosphere. Do not mention game mechanics or grids.
Return ONLY the 2 sentences.
"""
        response, _ = model_registry.call_with_model_fallback(
            "text_primary",
            lambda model_id: client.models.generate_content(
                model=model_id,
                contents=prompt,
            ),
            client=client,
        )
        if response and response.text:
            return response.text.strip().replace('"', '')
    except Exception as e:
        print(f"[BattleMapService] Read-aloud fallback: {e}")

    return f"The atmosphere shifts as you survey the area. {scene_prompt.strip().capitalize() if scene_prompt else 'The surrounding terrain'} stretches out before you with palpable tension."

def _resolve_plate_disk_path(bm: Any) -> str:
    """Resolves the local filesystem path for a battle map's rendered master plate."""
    if not bm or not getattr(bm, "image_url", None):
        raise ValueError("Battle map does not have a rendered master plate yet.")
    resolved = _resolve_upload_url_to_disk(bm.image_url)
    if resolved and os.path.exists(resolved):
        return resolved
    plate_rel = bm.image_url.lstrip("/")
    plates_candidate = os.path.join(_get_plates_dir(), os.path.basename(plate_rel))
    if os.path.exists(plates_candidate):
        return plates_candidate
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    legacy_path = os.path.join(base_dir, plate_rel)
    if os.path.exists(legacy_path):
        return legacy_path
    raise FileNotFoundError(f"Master plate image file not found on disk: {resolved or plates_candidate}")


def render_battle_map_export_bytes(bm: Any, include_grid: bool = True) -> Tuple[bytes, str]:
    """Returns optimized (<5 MB, soft target <=3.5 MB) WebP bytes and export filename, optionally compositing 5ft tactical grid lines."""
    disk_path = _resolve_plate_disk_path(bm)
    safe_name = re.sub(r"[^a-zA-Z0-9_\-]+", "_", (bm.name or "battlemap").strip()).strip("_") or "battlemap"
    grid_w = max(10, min(70, int(bm.grid_width or 32)))
    grid_h = max(10, min(70, int(bm.grid_height or 32)))
    suffix = "70px_grid" if include_grid else "70px"
    filename = f"{safe_name}_{grid_w}x{grid_h}_{suffix}.webp"

    if not include_grid and disk_path.lower().endswith(".webp") and os.path.getsize(disk_path) <= 5 * 1024 * 1024:
        with open(disk_path, "rb") as f:
            return f.read(), filename

    if not include_grid:
        base_rgb = Image.open(disk_path).convert("RGB")
        out_bytes, _q = encode_vtt_webp_bytes(base_rgb)
        return out_bytes, filename

    base_img = Image.open(disk_path).convert("RGBA")
    overlay = Image.new("RGBA", base_img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    w, h = base_img.size
    cell_w = w / grid_w
    cell_h = h / grid_h

    # Dual-tone grid lines so 5ft squares remain crisp over both dark decks and bright water
    for col in range(1, grid_w):
        x = int(round(col * cell_w))
        if x + 1 < w:
            draw.line([(x + 1, 0), (x + 1, h)], fill=(0, 0, 0, 95), width=1)
        draw.line([(x, 0), (x, h)], fill=(255, 255, 255, 82), width=1)

    for row in range(1, grid_h):
        y = int(round(row * cell_h))
        if y + 1 < h:
            draw.line([(0, y + 1), (w, y + 1)], fill=(0, 0, 0, 95), width=1)
        draw.line([(0, y), (w, y)], fill=(255, 255, 255, 82), width=1)

    draw.rectangle([0, 0, w - 1, h - 1], outline=(212, 175, 55, 120), width=2)
    composited = Image.alpha_composite(base_img, overlay).convert("RGB")

    out_bytes, _q = encode_vtt_webp_bytes(composited)
    return out_bytes, filename


def upload_battle_map_plate_to_cloud(
    bm: Any,
    db_session: Any,
    include_grid: bool = True
) -> Dict[str, Any]:
    """Uploads a battle map plate (optionally with 5ft grid baked in) to the campaign's configured cloud 'maps' folder."""
    from services.storage import get_campaign_storage_provider, LocalStorageProvider

    storage = get_campaign_storage_provider(str(bm.campaign_id), db_session)
    if not storage.is_configured() or isinstance(storage, LocalStorageProvider):
        raise ValueError("Cloud storage is not configured for this campaign. Please configure your S3/R2 bucket in Campaign Settings.")

    webp_bytes, remote_filename = render_battle_map_export_bytes(bm, include_grid=include_grid)
    temp_path = os.path.join(_get_plates_dir(), f"_cloud_stage_{uuid.uuid4().hex[:8]}_{remote_filename}")
    try:
        with open(temp_path, "wb") as f:
            f.write(webp_bytes)
        cloud_url = storage.upload_file(
            temp_path,
            category="maps",
            remote_filename=remote_filename,
            content_type="image/webp",
        )
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass

    layers = dict(bm.layers_json or {})
    layers["cloud_image_url"] = cloud_url
    layers["cloud_grid_baked"] = bool(include_grid)
    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    db_session.commit()

    grid_desc = "with 5ft grid lines" if include_grid else "gridless"
    return {
        "success": True,
        "map_id": str(bm.id),
        "cloud_image_url": cloud_url,
        "message": f"Uploaded '{bm.name}' ({grid_desc}) to cloud folder.",
    }


def revert_battle_map_plate_from_cloud(bm: Any, db_session: Any) -> Dict[str, Any]:
    """Deletes a battle map's uploaded plate from cloud storage and clears its cloud URL metadata."""
    from services.storage import get_campaign_storage_provider, LocalStorageProvider

    layers = dict(bm.layers_json or {})
    cloud_url = layers.pop("cloud_image_url", None)
    layers.pop("cloud_grid_baked", None)

    if cloud_url:
        storage = get_campaign_storage_provider(str(bm.campaign_id), db_session)
        if storage and not isinstance(storage, LocalStorageProvider):
            try:
                storage.delete_file_by_url(cloud_url)
            except Exception as e:
                print(f"[BattleMapService] Error deleting cloud battle map '{bm.name}': {e}")

    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    db_session.commit()

    return {
        "success": True,
        "map_id": str(bm.id),
        "cloud_image_url": None,
        "message": f"Removed cloud file for '{bm.name}' and reverted to local storage.",
    }


def _extract_inpaint_patch(
    bm: Any,
    col: int,
    row: int,
    width: int,
    height: int
) -> Dict[str, Any]:
    """Loads a battle map master plate and crops the target grid region with a 20% contextual margin."""
    disk_path = _resolve_plate_disk_path(bm)

    master_img = Image.open(disk_path).convert("RGB")
    grid_w = max(10, bm.grid_width or 32)
    grid_h = max(10, bm.grid_height or 32)
    cell_w = master_img.width / grid_w
    cell_h = master_img.height / grid_h

    x1 = int(col * cell_w)
    y1 = int(row * cell_h)
    x2 = int((col + width) * cell_w)
    y2 = int((row + height) * cell_h)

    pad_x = max(16, int((x2 - x1) * 0.2))
    pad_y = max(16, int((y2 - y1) * 0.2))
    crop_x1 = max(0, x1 - pad_x)
    crop_y1 = max(0, y1 - pad_y)
    crop_x2 = min(master_img.width, x2 + pad_x)
    crop_y2 = min(master_img.height, y2 + pad_y)

    cropped_patch = master_img.crop((crop_x1, crop_y1, crop_x2, crop_y2))
    patch_w = crop_x2 - crop_x1
    patch_h = crop_y2 - crop_y1

    patch_buf = io.BytesIO()
    cropped_patch.save(patch_buf, format="PNG")
    return {
        "master_img": master_img,
        "patch_bytes": patch_buf.getvalue(),
        "patch_w": patch_w,
        "patch_h": patch_h,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "crop_x1": crop_x1,
        "crop_y1": crop_y1,
    }


def enhance_inpaint_region_prompt(
    map_id: str,
    campaign_id: str,
    col: int,
    row: int,
    width: int,
    height: int,
    region_prompt: str,
    api_key: Optional[str] = None,
    art_style: str = "inked_watercolor",
    atmosphere: str = "daylight",
    db_session: Any = None
) -> Dict[str, Any]:
    """Visually inspects the cropped regional patch and polishes rough GM notes into a precise top-down inpainting prompt."""
    from db.models import BattleMap
    if not db_session:
        from db.database import SessionLocal
        db_session = SessionLocal()

    bm = db_session.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm or not bm.image_url:
        raise ValueError("Battle map or rendered master plate not found.")

    patch = _extract_inpaint_patch(bm, col, row, width, height)
    resolved_style = art_style or bm.art_style or "inked_watercolor"
    style_meta = STYLE_DEFINITIONS.get(resolved_style, STYLE_DEFINITIONS["inked_watercolor"])
    atmos_meta = ATMOSPHERE_DEFINITIONS.get(atmosphere or "daylight", ATMOSPHERE_DEFINITIONS["daylight"])
    raw_intent = (region_prompt or "").strip()
    ft_w = max(5, int(width) * 5)
    ft_h = max(5, int(height) * 5)

    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if effective_key:
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=effective_key)

            intent_clause = (
                f'GM rough edit request: "{raw_intent}"'
                if raw_intent
                else "GM rough edit request: (none provided — inspect the cropped region and propose a vivid tactical enhancement that elevates encounter playability and environmental storytelling here)."
            )

            system_instruction = (
                "You are an expert TTRPG top-down cartographer writing a localized regional inpainting prompt for an AI image model. "
                "You are shown the exact cropped patch (the outer ~20% border is surrounding map context to preserve). "
                "Output ONLY 2-3 vivid, specific sentences describing the desired visual result from a strictly 90-degree orthographic bird's-eye view. "
                "No markdown headers, no bullet points, no preamble, no quotes."
            )

            user_prompt = (
                f"Parent battle map description: {(bm.scene_prompt or 'Tabletop fantasy encounter').strip()}\n"
                f"Selected center footprint: {width}x{height} 5ft squares ({ft_w}ft x {ft_h}ft).\n"
                f"Art style: {style_meta['title']}\n"
                f"Atmosphere & lighting: {atmos_meta['title']}\n"
                f"{intent_clause}\n\n"
                "Inspect the attached cropped map patch carefully and rewrite the GM's intent into a crisp inpainting directive that:\n"
                "1. Names the exact visual materials, damage/wear, shadows, and surface textures visible in the patch and requested by the GM.\n"
                "2. Specifies explicit 5ft tabletop combat playability cues (for example, intact structural crossbeams, narrow splintered plank bridges, or stepped ledges if the area should look semi-walkable; distinct walls/debris if cover).\n"
                "3. Explicitly ties into and preserves the surrounding textures and lighting visible along the outer border of the patch so edges blend invisibly."
            )

            response, _ = model_registry.call_with_model_fallback(
                "text_primary",
                lambda model_id: client.models.generate_content(
                    model=model_id,
                    contents=[
                        types.Part.from_bytes(data=patch["patch_bytes"], mime_type="image/png"),
                        types.Part.from_text(text=user_prompt),
                    ],
                    config={"system_instruction": system_instruction},
                ),
                client=client,
            )
            if response and getattr(response, "text", None):
                cleaned = response.text.strip().strip('"').strip()
                if cleaned:
                    return {"success": True, "enhanced_prompt": cleaned}
        except Exception as e:
            print(f"[BattleMapService] Enhance inpaint prompt fallback: {e}")

    base_note = raw_intent or "Enhance the tactical terrain details and cover elements in this zone"
    fallback = (
        f"In a strict 90-degree top-down orthographic {style_meta['title']} style under {atmos_meta['title']} lighting, "
        f"re-render the {ft_w}ft x {ft_h}ft center region so that {base_note}, featuring clear 5ft-scale navigable features, "
        f"weathered material depth, and seamless edge transitions matching the surrounding textures at the patch border."
    )
    return {"success": True, "enhanced_prompt": fallback}


def inpaint_battle_map_region(
    map_id: str,
    campaign_id: str,
    col: int,
    row: int,
    width: int,
    height: int,
    region_prompt: str,
    api_key: Optional[str] = None,
    art_style: str = "inked_watercolor",
    atmosphere: str = "daylight",
    strict_elevation_chokes: bool = True,
    db_session: Any = None
) -> Dict[str, Any]:
    """
    Executes localized regional inpainting on an existing battle map master plate:
    1. Loads the master plate image from disk.
    2. Crops the bounding box region with a 20% contextual boundary margin.
    3. Calls gemini-nano-banana-2.1 (1K or 2K scaled to crop size) with multimodal crop + focused region prompt.
    4. Feathers the generated replacement patch and blits it back into the master canvas.
    5. Pushes previous image_url onto BattleMap.layers_json['inpaint_history'] and saves lossless PNG plate to disk.
    """
    from db.models import BattleMap
    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if not effective_key:
        raise ValueError("GEMINI_API_KEY is required for localized inpainting.")

    if not db_session:
        from db.database import SessionLocal
        db_session = SessionLocal()

    bm = db_session.query(BattleMap).filter_by(id=map_id, campaign_id=campaign_id).first()
    if not bm or not bm.image_url:
        raise ValueError("Battle map or rendered master plate not found.")

    patch = _extract_inpaint_patch(bm, col, row, width, height)
    master_img = patch["master_img"]
    patch_bytes = patch["patch_bytes"]
    patch_w = patch["patch_w"]
    patch_h = patch["patch_h"]
    x1, y1, x2, y2 = patch["x1"], patch["y1"], patch["x2"], patch["y2"]
    crop_x1, crop_y1 = patch["crop_x1"], patch["crop_y1"]

    style_meta = STYLE_DEFINITIONS.get(art_style, STYLE_DEFINITIONS["inked_watercolor"])
    atmos_meta = ATMOSPHERE_DEFINITIONS.get(atmosphere, ATMOSPHERE_DEFINITIONS["daylight"])

    inpaint_prompt = f"""
A top-down 2D tabletop fantasy battle map patch for an encounter zone.
Strictly 90-degree orthographic bird's-eye view, 2D VTT battle map plate.

CONTEXTUAL REGIONAL INPAINTING MANDATE (CRITICAL):
This image is a cropped tactical sub-region of a larger battle map plate.
Re-render and furnish the central area of this patch according to this specific GM instruction:
"{region_prompt}"

ART STYLE:
{style_meta["positive"]}

ATMOSPHERE & LIGHTING:
{atmos_meta["positive"]}

SEAMLESS EDGE CONTINUITY:
The outer borders of this patch MUST seamlessly match the existing ground materials, stone textures, and ambient lighting of the surrounding plate.

STRICT NEGATIVE CONSTRAINTS (CRITICAL):
- BORDERLESS FULL-BLEED PLATE: DO NOT draw parchment borders, frames, title ribbons, or compass roses.
- RAW TTRPG CARTOGRAPHY MANDATE: Tabletop fantasy textures only. NO modern drywall, NO polished architectural concrete, NO commercial walnut wood panels.
- NO grid lines, NO hexes, NO tokens, NO miniatures, NO text labels.
- Top-down 2D orthographic only, NO 3D slant, NO horizon.
{style_meta["negative"]}
"""

    from google import genai
    from google.genai import types
    client = genai.Client(api_key=effective_key)

    crop_max = max(patch_w, patch_h)
    inpaint_image_size = "2K" if crop_max > 1024 else "1K"

    generated_img, last_model_err, _used_model = _call_image_model_with_fallback(
        client=client,
        contents=[
            types.Part.from_bytes(data=patch_bytes, mime_type="image/png"),
            types.Part.from_text(text=inpaint_prompt.strip())
        ],
        ratio_w=patch_w,
        ratio_h=patch_h,
        image_size=inpaint_image_size,
        thinking_level="MINIMAL",
    )

    if generated_img is None:
        if _is_billing_or_quota_error(last_model_err):
            raise BillingRequiredException(
                "Google Gemini Image Generation requires a billing-enabled Google AI Studio API key."
            )
        raise RuntimeError(f"Gemini failed to return an inpainted image candidate: {last_model_err}")

    cropped_patch = _crop_to_target_aspect(generated_img, patch_w, patch_h)
    resized_patch = cropped_patch.resize((patch_w, patch_h), Image.Resampling.LANCZOS)

    # Feathered blending mask
    blend_mask = Image.new("L", (patch_w, patch_h), 0)
    draw_mask = ImageDraw.Draw(blend_mask)
    inner_x1 = max(0, x1 - crop_x1)
    inner_y1 = max(0, y1 - crop_y1)
    inner_x2 = min(patch_w, x2 - crop_x1)
    inner_y2 = min(patch_h, y2 - crop_y1)
    draw_mask.rectangle([inner_x1, inner_y1, inner_x2, inner_y2], fill=255)
    feathered_mask = blend_mask.filter(ImageFilter.GaussianBlur(radius=8))

    updated_master = master_img.copy()
    updated_master.paste(resized_patch, (crop_x1, crop_y1), feathered_mask)

    filename = f"map_{campaign_id}_{int(time.time() * 1000)}.png"
    disk_out = os.path.join(_get_plates_dir(), filename)
    updated_master.save(disk_out, format="PNG", optimize=False)

    webp_bytes, _q = encode_vtt_webp_bytes(updated_master)
    export_webp_bytes = len(webp_bytes)

    rel_url = f"/static/uploads/battle_maps/plates/{filename}"
    layers = dict(bm.layers_json or {})
    history = list(layers.get("inpaint_history") or [])
    if bm.image_url and (not history or history[-1] != bm.image_url):
        history.append(bm.image_url)
    if len(history) > 20:
        history = history[-20:]
    plate_sizes = dict(layers.get("plate_webp_sizes") or {})
    plate_sizes[rel_url] = export_webp_bytes
    layers["plate_webp_sizes"] = plate_sizes
    layers["export_webp_bytes"] = export_webp_bytes
    layers["inpaint_history"] = history
    layers["inpaint_redo"] = []
    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    bm.image_url = rel_url
    db_session.commit()

    return {
        "success": True,
        "image_url": rel_url,
        "inpaint_history_count": len(history),
        "inpaint_redo_count": 0,
        "export_webp_bytes": export_webp_bytes,
        "message": f"Successfully inpainted region ({width}x{height} cells at col {col}, row {row})."
    }


def step_inpaint_history(bm: Any, direction: str, db_session: Any) -> Dict[str, Any]:
    """Steps backward ('undo') or forward ('redo') through a BattleMap's persisted inpaint plate history."""
    layers = dict(bm.layers_json or {})
    history = list(layers.get("inpaint_history") or [])
    redo = list(layers.get("inpaint_redo") or [])

    if direction == "undo":
        if not history:
            raise ValueError("No inpaint steps left to undo.")
        target_url = history.pop()
        if bm.image_url and (not redo or redo[-1] != bm.image_url):
            redo.append(bm.image_url)
        action_verb = "Undid"
    elif direction == "redo":
        if not redo:
            raise ValueError("No inpaint steps to redo.")
        target_url = redo.pop()
        if bm.image_url and (not history or history[-1] != bm.image_url):
            history.append(bm.image_url)
        action_verb = "Redid"
    else:
        raise ValueError(f"Unsupported history direction: {direction}")

    layers["inpaint_history"] = history[-20:]
    layers["inpaint_redo"] = redo[-20:]
    plate_sizes = dict(layers.get("plate_webp_sizes") or {})
    restored_size = plate_sizes.get(target_url)
    if restored_size is not None:
        layers["export_webp_bytes"] = restored_size
    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    bm.image_url = target_url
    db_session.commit()

    return {
        "success": True,
        "image_url": target_url,
        "inpaint_history_count": len(layers["inpaint_history"]),
        "inpaint_redo_count": len(layers["inpaint_redo"]),
        "export_webp_bytes": restored_size,
        "message": f"{action_verb} inpaint revision; restored {os.path.basename(target_url)}."
    }


MAX_PLATE_HISTORY = 6
_STATIC_UPLOAD_URL_RE = re.compile(r"/static/uploads/[^\s\"'<>\\\)]+")


def _normalize_static_url(url: Optional[str]) -> Optional[str]:
    if not url or not isinstance(url, str):
        return None
    clean = url.strip().split("?", 1)[0]
    return clean if clean.startswith("/static/uploads/") else None


def _resolve_upload_url_to_disk(url: Optional[str]) -> Optional[str]:
    """Resolves a /static/uploads/... URL strictly within active uploads_dir (with legacy backend/static/uploads fallback)."""
    clean = _normalize_static_url(url)
    if not clean:
        return None
    uploads_root = _get_uploads_root()
    rel_from_uploads = clean[len("/static/uploads/"):]
    abs_target = os.path.abspath(os.path.join(uploads_root, rel_from_uploads))
    if not abs_target.startswith(uploads_root + os.sep):
        return None
    if os.path.exists(abs_target):
        return abs_target
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    legacy_root = os.path.abspath(os.path.join(backend_dir, "static", "uploads"))
    if legacy_root != uploads_root:
        legacy_target = os.path.abspath(os.path.join(legacy_root, rel_from_uploads))
        if legacy_target.startswith(legacy_root + os.sep) and os.path.exists(legacy_target):
            return legacy_target
    return abs_target


def collect_protected_upload_urls(db_session: Any, exclude_map_id: Optional[str] = None) -> Set[str]:
    """Collects all /static/uploads/... URLs actively referenced across every campaign table."""
    protected: Set[str] = set()
    if db_session is None:
        return protected

    from db.models import BattleMap, Entity, VttAsset, RulebookAsset, Campaign, ChatMessage

    for row in db_session.query(BattleMap).all():
        if exclude_map_id and str(row.id) == str(exclude_map_id):
            continue
        layers = row.layers_json if isinstance(row.layers_json, dict) else {}
        candidates = (
            [row.image_url, row.thumbnail_url]
            + list(row.candidate_images or [])
            + list(layers.get("inpaint_history") or [])
            + list(layers.get("inpaint_redo") or [])
            + list(layers.get("stale_plate_files") or [])
        )
        for p_entry in (layers.get("plate_history") or []):
            if isinstance(p_entry, dict):
                candidates.extend([
                    p_entry.get("image_url"),
                    p_entry.get("thumbnail_url"),
                    p_entry.get("candidate_url"),
                ])
        for u in candidates:
            norm = _normalize_static_url(u)
            if norm:
                protected.add(norm)

    for ent in db_session.query(Entity).all():
        sb = ent.stat_block if isinstance(ent.stat_block, dict) else {}
        for k in ("portrait_url", "token_url", "local_portrait_url", "local_token_url"):
            norm = _normalize_static_url(sb.get(k))
            if norm:
                protected.add(norm)
        for text_val in (sb.get("vtt_markdown"), ent.description, ent.hidden_secrets):
            if isinstance(text_val, str) and "/static/uploads/" in text_val:
                for m in _STATIC_UPLOAD_URL_RE.findall(text_val):
                    norm = _normalize_static_url(m)
                    if norm:
                        protected.add(norm)

    for va in db_session.query(VttAsset).all():
        for u in (va.image_url, va.token_url, va.local_image_url, va.local_token_url):
            norm = _normalize_static_url(u)
            if norm:
                protected.add(norm)

    for ra in db_session.query(RulebookAsset).all():
        for raw_p in (ra.source_url, ra.local_path):
            if not raw_p or not isinstance(raw_p, str):
                continue
            norm = _normalize_static_url(raw_p)
            if norm:
                protected.add(norm)
            elif "static" in raw_p.replace("\\", "/") and "uploads" in raw_p.replace("\\", "/"):
                norm_sl = raw_p.replace("\\", "/")
                idx = norm_sl.find("/static/uploads/")
                if idx != -1:
                    norm2 = _normalize_static_url(norm_sl[idx:])
                    if norm2:
                        protected.add(norm2)

    for camp in db_session.query(Campaign).all():
        for val in (camp.world_map_url, camp.extracted_map_data, camp.brainstorm_state, camp.forge_state):
            if isinstance(val, str) and "/static/uploads/" in val:
                for m in _STATIC_UPLOAD_URL_RE.findall(val):
                    norm = _normalize_static_url(m)
                    if norm:
                        protected.add(norm)

    for msg in db_session.query(ChatMessage).all():
        if isinstance(msg.content, str) and "/static/uploads/" in msg.content:
            for m in _STATIC_UPLOAD_URL_RE.findall(msg.content):
                norm = _normalize_static_url(m)
                if norm:
                    protected.add(norm)

    return protected


def unlink_upload_urls_safely(
    candidate_urls: List[Optional[str]],
    protected_urls: Set[str],
    battle_maps_only: bool = True,
) -> Tuple[int, int]:
    """Deletes unreferenced local upload files safely within static/uploads/ and returns (deleted_count, freed_bytes)."""
    deleted_count = 0
    freed_bytes = 0
    seen_paths: Set[str] = set()
    bm_root = os.path.abspath(_get_battle_map_dir()) + os.sep

    for raw_url in candidate_urls:
        norm = _normalize_static_url(raw_url)
        if not norm or norm in protected_urls:
            continue
        disk_path = _resolve_upload_url_to_disk(norm)
        if not disk_path or disk_path in seen_paths:
            continue
        if battle_maps_only and not disk_path.startswith(bm_root):
            continue
        seen_paths.add(disk_path)
        if os.path.isfile(disk_path):
            try:
                sz = os.path.getsize(disk_path)
                os.remove(disk_path)
                deleted_count += 1
                freed_bytes += sz
            except Exception as ex:
                print(f"[BattleMapService] Safe unlink failed for {disk_path}: {ex}")

    return deleted_count, freed_bytes


def filter_existing_plate_history(
    layers: Optional[Dict[str, Any]],
    active_image_url: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Returns persisted plate_history entries whose image file still exists on disk and differs from active plate."""
    if not isinstance(layers, dict):
        return []
    active_norm = _normalize_static_url(active_image_url)
    valid: List[Dict[str, Any]] = []
    seen_urls: Set[str] = set()
    for entry in (layers.get("plate_history") or []):
        if not isinstance(entry, dict):
            continue
        img_url = _normalize_static_url(entry.get("image_url"))
        if not img_url or img_url == active_norm or img_url in seen_urls:
            continue
        disk_path = _resolve_upload_url_to_disk(img_url)
        if not disk_path or not os.path.isfile(disk_path):
            continue
        seen_urls.add(img_url)
        total_bytes = 0
        for u in {img_url, _normalize_static_url(entry.get("thumbnail_url")), _normalize_static_url(entry.get("candidate_url"))}:
            if not u:
                continue
            dp = _resolve_upload_url_to_disk(u)
            if dp and os.path.isfile(dp):
                try:
                    total_bytes += os.path.getsize(dp)
                except OSError:
                    pass
        item = dict(entry)
        item["image_url"] = img_url
        item["disk_bytes"] = total_bytes
        valid.append(item)
    return valid


def archive_active_plate_to_history(
    bm: Any,
    layers: Dict[str, Any],
    db_session: Any = None,
    max_entries: int = MAX_PLATE_HISTORY,
) -> Dict[str, Any]:
    """Archives bm.image_url (plus any superseded inpaint intermediates) into layers['plate_history'] before plate replacement."""
    active_url = _normalize_static_url(getattr(bm, "image_url", None))
    stale = [_normalize_static_url(u) for u in (layers.get("stale_plate_files") or []) if _normalize_static_url(u)]
    for u in list(layers.get("inpaint_history") or []) + list(layers.get("inpaint_redo") or []):
        nu = _normalize_static_url(u)
        if nu and nu != active_url and nu not in stale:
            stale.append(nu)

    history = [e for e in (layers.get("plate_history") or []) if isinstance(e, dict)]
    if active_url:
        disk_path = _resolve_upload_url_to_disk(active_url)
        if disk_path and os.path.isfile(disk_path):
            cand_url = _normalize_static_url(layers.get("active_candidate_url")) or (
                _normalize_static_url(bm.candidate_images[0]) if getattr(bm, "candidate_images", None) else None
            )
            thumb_url = _normalize_static_url(getattr(bm, "thumbnail_url", None))
            plate_sizes = layers.get("plate_webp_sizes") if isinstance(layers.get("plate_webp_sizes"), dict) else {}
            webp_bytes = layers.get("export_webp_bytes") or plate_sizes.get(active_url)
            resolved_lbl = (
                (layers.get("last_render_meta") or {}).get("resolved_image_size")
                if isinstance(layers.get("last_render_meta"), dict)
                else None
            )
            snapshot = {
                "image_url": active_url,
                "thumbnail_url": thumb_url,
                "candidate_url": cand_url,
                "export_webp_bytes": webp_bytes,
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                "label": f"{resolved_lbl} Render" if resolved_lbl else "Rendered Plate",
            }
            history = [e for e in history if _normalize_static_url(e.get("image_url")) != active_url]
            history.insert(0, snapshot)

    kept = history[:max_entries]
    evicted = history[max_entries:]
    if evicted and db_session is not None:
        evicted_urls: List[Optional[str]] = []
        for ev in evicted:
            evicted_urls.extend([ev.get("image_url"), ev.get("thumbnail_url"), ev.get("candidate_url")])
        protected = collect_protected_upload_urls(db_session, exclude_map_id=str(bm.id))
        for k_entry in kept:
            for field in ("image_url", "thumbnail_url", "candidate_url"):
                nu = _normalize_static_url(k_entry.get(field))
                if nu:
                    protected.add(nu)
        for st_u in stale:
            protected.add(st_u)
        unlink_upload_urls_safely(evicted_urls, protected, battle_maps_only=True)

    layers["plate_history"] = kept
    layers["stale_plate_files"] = stale
    return layers


def restore_plate_from_history(
    bm: Any,
    target_image_url: Optional[str] = None,
    plate_index: Optional[int] = None,
    db_session: Any = None,
) -> Dict[str, Any]:
    """Switches a BattleMap back to a saved plate_history iteration while keeping the previous active plate in history."""
    layers = dict(bm.layers_json or {})
    existing = filter_existing_plate_history(layers, active_image_url=bm.image_url)
    if not existing:
        raise ValueError("No saved past renders available to restore.")

    target_entry: Optional[Dict[str, Any]] = None
    target_norm = _normalize_static_url(target_image_url)
    if target_norm:
        for e in existing:
            if _normalize_static_url(e.get("image_url")) == target_norm:
                target_entry = e
                break
    elif plate_index is not None and 0 <= plate_index < len(existing):
        target_entry = existing[plate_index]

    if not target_entry:
        raise ValueError("Requested past render was not found in plate history.")

    target_url = target_entry["image_url"]
    disk_path = _resolve_upload_url_to_disk(target_url)
    if not disk_path or not os.path.isfile(disk_path):
        raise FileNotFoundError(f"Saved plate file no longer exists on disk: {target_url}")

    # Archive current active plate before swapping
    archive_active_plate_to_history(bm, layers, db_session=db_session)

    # Remove restored target from history
    layers["plate_history"] = [
        e for e in (layers.get("plate_history") or [])
        if isinstance(e, dict) and _normalize_static_url(e.get("image_url")) != target_url
    ]
    if isinstance(layers.get("stale_plate_files"), list):
        layers["stale_plate_files"] = [
            u for u in layers["stale_plate_files"]
            if _normalize_static_url(u) != target_url
        ]

    bm.image_url = target_url
    t_thumb = _normalize_static_url(target_entry.get("thumbnail_url"))
    if t_thumb:
        tp = _resolve_upload_url_to_disk(t_thumb)
        if tp and os.path.isfile(tp):
            bm.thumbnail_url = t_thumb
    t_cand = _normalize_static_url(target_entry.get("candidate_url"))
    if t_cand:
        cp = _resolve_upload_url_to_disk(t_cand)
        if cp and os.path.isfile(cp):
            bm.candidate_images = [t_cand]
            layers["active_candidate_url"] = t_cand
    else:
        layers.pop("active_candidate_url", None)

    plate_sizes = dict(layers.get("plate_webp_sizes") or {})
    restored_bytes = target_entry.get("export_webp_bytes") or plate_sizes.get(target_url)
    layers["export_webp_bytes"] = restored_bytes
    layers["inpaint_history"] = []
    layers["inpaint_redo"] = []
    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    if db_session is not None:
        db_session.commit()

    updated_history = filter_existing_plate_history(layers, active_image_url=bm.image_url)
    return {
        "success": True,
        "image_url": target_url,
        "thumbnail_url": bm.thumbnail_url,
        "export_webp_bytes": restored_bytes,
        "plate_history": updated_history,
        "inpaint_history_count": 0,
        "inpaint_redo_count": 0,
        "message": f"Restored past render ({target_entry.get('label', 'Plate')}).",
    }


def prune_battle_map_iterations_files(bm: Any, db_session: Any) -> Dict[str, Any]:
    """Deletes non-active plate_history, inpaint_history/redo, and stale iteration files for a BattleMap safely."""
    layers = dict(bm.layers_json or {})
    removable_urls: List[Optional[str]] = []
    for entry in (layers.get("plate_history") or []):
        if isinstance(entry, dict):
            removable_urls.extend([
                entry.get("image_url"),
                entry.get("thumbnail_url"),
                entry.get("candidate_url"),
            ])
    removable_urls.extend(layers.get("inpaint_history") or [])
    removable_urls.extend(layers.get("inpaint_redo") or [])
    removable_urls.extend(layers.get("stale_plate_files") or [])

    protected = collect_protected_upload_urls(db_session, exclude_map_id=str(bm.id))
    for active_u in [bm.image_url, bm.thumbnail_url] + list(bm.candidate_images or []):
        nu = _normalize_static_url(active_u)
        if nu:
            protected.add(nu)

    deleted_files, freed_bytes = unlink_upload_urls_safely(
        removable_urls, protected, battle_maps_only=True
    )

    layers["plate_history"] = []
    layers["inpaint_history"] = []
    layers["inpaint_redo"] = []
    layers["stale_plate_files"] = []
    if isinstance(layers.get("plate_webp_sizes"), dict) and bm.image_url:
        cur_sz = layers["plate_webp_sizes"].get(bm.image_url)
        layers["plate_webp_sizes"] = {bm.image_url: cur_sz} if cur_sz is not None else {}

    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    if db_session is not None:
        db_session.commit()

    freed_mb = freed_bytes / (1024 * 1024)
    return {
        "success": True,
        "deleted_files": deleted_files,
        "freed_bytes": freed_bytes,
        "plate_history": [],
        "inpaint_history_count": 0,
        "inpaint_redo_count": 0,
        "message": (
            f"Pruned {deleted_files} old iteration file(s), freeing {freed_mb:.2f} MB."
            if deleted_files else
            "Saved cleanly; no old iteration files needed deletion."
        ),
    }


def _cancel_existing_batch_best_effort(bm: Any, api_key: Optional[str] = None) -> None:
    """Best-effort cancellation of any active queued/running Gemini Batch job on a BattleMap."""
    if not bm:
        return
    job_id = getattr(bm, "batch_job_id", None)
    status_val = (getattr(bm, "batch_status", None) or "").lower()
    if job_id and status_val in ("queued", "running"):
        effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
        if effective_key:
            try:
                from google import genai
                client = genai.Client(api_key=effective_key)
                client.batches.cancel(name=job_id)
            except Exception as cancel_err:
                print(f"[BattleMapService] Best-effort batch cancel ignored for {job_id}: {cancel_err}")
    layers = dict(bm.layers_json or {})
    if "pending_batch_meta" in layers:
        layers.pop("pending_batch_meta", None)
        bm.layers_json = layers
        flag_modified(bm, "layers_json")
    if status_val in ("queued", "running"):
        bm.batch_status = "cancelled"


def submit_battle_map_batch(
    bm: Any,
    campaign_id: str,
    compiled_prompt: str,
    sketch_data_url: Optional[str] = None,
    palette_tags: Optional[Dict[str, Any]] = None,
    stamps_data: Optional[List[Dict[str, Any]]] = None,
    atmosphere: str = "daylight",
    environment_type: str = "outdoor",
    resolution_tier: str = "auto",
    api_key: Optional[str] = None,
    db_session: Any = None,
) -> Dict[str, Any]:
    """Submits an asynchronous Gemini Batch API image synthesis job (50% discount) for a BattleMap."""
    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if not effective_key:
        raise BillingRequiredException(
            "Google Gemini Batch Image Generation requires a billing-enabled Google AI Studio API key."
        )

    from google import genai
    from google.genai import types

    _cancel_existing_batch_best_effort(bm, effective_key)

    client = genai.Client(api_key=effective_key)
    target_image_size = resolve_target_image_size(
        bm.grid_width or 32,
        bm.grid_height or 32,
        resolution_tier=resolution_tier,
        is_batch=True,
    )
    aspect_ratio = get_closest_aspect_ratio(bm.grid_width or 32, bm.grid_height or 32)

    sketch_bytes = preprocess_conditioning_sketch(
        sketch_data_url,
        palette_tags,
        stamps_data=stamps_data,
        grid_width=bm.grid_width or 32,
        grid_height=bm.grid_height or 32,
    )

    parts: List[Any] = []
    if sketch_bytes:
        parts.append(types.Part.from_bytes(data=sketch_bytes, mime_type="image/png"))
    parts.append(types.Part.from_text(text=compiled_prompt))

    primary_image_model = model_registry.get_model("image_primary")
    cfg = _build_image_gen_config(
        model_name=primary_image_model,
        aspect_ratio=aspect_ratio,
        image_size=target_image_size,
        thinking_level=DEFAULT_IMAGE_THINKING_LEVEL,
        ratio_w=bm.grid_width or 32,
        ratio_h=bm.grid_height or 32,
    )
    inlined_req = types.InlinedRequest(
        contents=[types.Content(role="user", parts=parts)],
        config=cfg,
    )

    try:
        batch_job = client.batches.create(
            model=primary_image_model,
            src=[inlined_req],
            config=types.CreateBatchJobConfig(
                display_name=f"bmb-{str(bm.id)[:8]}"
            ),
        )
    except Exception as err:
        if _is_billing_or_quota_error(err):
            raise BillingRequiredException(
                "Google Gemini Batch Image Generation requires a billing-enabled Google AI Studio API key."
            )
        raise

    render_nonce = uuid.uuid4().hex
    pending_meta = {
        "render_nonce": render_nonce,
        "resolution_tier": resolution_tier or "auto",
        "resolved_image_size": target_image_size,
        "atmosphere": atmosphere or "daylight",
        "environment_type": environment_type or "outdoor",
        "grid_width": int(bm.grid_width or 32),
        "grid_height": int(bm.grid_height or 32),
        "submitted_at": time.time(),
        "model": primary_image_model,
    }
    layers = dict(bm.layers_json or {})
    layers["pending_batch_meta"] = pending_meta
    layers.pop("batch_error", None)
    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    bm.batch_job_id = getattr(batch_job, "name", None)
    bm.batch_status = "queued"
    if db_session is not None:
        db_session.commit()

    return {
        "success": True,
        "batch_job_id": bm.batch_job_id,
        "batch_status": "queued",
        "resolved_image_size": target_image_size,
        "model": primary_image_model,
        "message": f"Batch job queued at {target_image_size} resolution (50% off). You can keep editing or close the app while Google processes it.",
    }


def _mark_batch_failed(bm: Any, layers: Dict[str, Any], error_msg: str, db_session: Any) -> Dict[str, Any]:
    layers["batch_error"] = error_msg
    layers.pop("pending_batch_meta", None)
    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    bm.batch_status = "failed"
    if db_session is not None:
        db_session.commit()
    return {
        "batch_status": "failed",
        "batch_job_id": bm.batch_job_id,
        "image_url": bm.image_url,
        "thumbnail_url": bm.thumbnail_url,
        "file_size_bytes": layers.get("export_webp_bytes"),
        "read_aloud_text": bm.read_aloud_text or "",
        "batch_error": error_msg,
        "pending_batch_meta": None,
        "message": f"Batch job failed: {error_msg}",
    }


def poll_battle_map_batch(
    bm: Any,
    campaign_id: str,
    api_key: Optional[str] = None,
    db_session: Any = None,
) -> Dict[str, Any]:
    """Polls Gemini Batch API status for a BattleMap and finalizes the lossless master plate upon completion."""
    layers = dict(bm.layers_json or {})
    cur_status = (bm.batch_status or "none").lower()

    if not bm.batch_job_id or cur_status not in ("queued", "running"):
        return {
            "batch_status": cur_status,
            "batch_job_id": bm.batch_job_id,
            "image_url": bm.image_url,
            "thumbnail_url": bm.thumbnail_url,
            "file_size_bytes": layers.get("export_webp_bytes"),
            "read_aloud_text": bm.read_aloud_text or "",
            "batch_error": layers.get("batch_error"),
            "pending_batch_meta": layers.get("pending_batch_meta"),
            "message": f"Batch status is '{cur_status}'.",
        }

    effective_key = api_key if api_key is not None else settings.GEMINI_API_KEY
    if not effective_key:
        raise BillingRequiredException("GEMINI_API_KEY is required to check batch job status.")

    from google import genai
    client = genai.Client(api_key=effective_key)
    job = client.batches.get(name=bm.batch_job_id)

    raw_state = getattr(job, "state", None)
    state_name = (raw_state.name if hasattr(raw_state, "name") else str(raw_state or "")).upper()

    if state_name in ("JOB_STATE_PENDING", "JOB_STATE_QUEUED", "JOB_STATE_UNSPECIFIED"):
        bm.batch_status = "queued"
        if db_session is not None:
            db_session.commit()
        return {
            "batch_status": "queued",
            "batch_job_id": bm.batch_job_id,
            "image_url": bm.image_url,
            "thumbnail_url": bm.thumbnail_url,
            "file_size_bytes": layers.get("export_webp_bytes"),
            "read_aloud_text": bm.read_aloud_text or "",
            "batch_error": None,
            "pending_batch_meta": layers.get("pending_batch_meta"),
            "message": "Batch job is queued on Gemini servers.",
        }

    if state_name == "JOB_STATE_RUNNING":
        bm.batch_status = "running"
        if db_session is not None:
            db_session.commit()
        return {
            "batch_status": "running",
            "batch_job_id": bm.batch_job_id,
            "image_url": bm.image_url,
            "thumbnail_url": bm.thumbnail_url,
            "file_size_bytes": layers.get("export_webp_bytes"),
            "read_aloud_text": bm.read_aloud_text or "",
            "batch_error": None,
            "pending_batch_meta": layers.get("pending_batch_meta"),
            "message": "Batch job is actively rendering on Gemini servers.",
        }

    if state_name in ("JOB_STATE_CANCELLED", "JOB_STATE_CANCELLING"):
        layers.pop("pending_batch_meta", None)
        bm.layers_json = layers
        flag_modified(bm, "layers_json")
        bm.batch_status = "cancelled"
        if db_session is not None:
            db_session.commit()
        return {
            "batch_status": "cancelled",
            "batch_job_id": bm.batch_job_id,
            "image_url": bm.image_url,
            "thumbnail_url": bm.thumbnail_url,
            "file_size_bytes": layers.get("export_webp_bytes"),
            "read_aloud_text": bm.read_aloud_text or "",
            "batch_error": None,
            "pending_batch_meta": None,
            "message": "Batch job was cancelled.",
        }

    if state_name in ("JOB_STATE_FAILED", "JOB_STATE_EXPIRED"):
        err_obj = getattr(job, "error", None)
        err_msg = str(err_obj) if err_obj else f"Job ended with state {state_name}."
        return _mark_batch_failed(bm, layers, err_msg, db_session)

    if state_name == "JOB_STATE_SUCCEEDED":
        pending_meta = layers.get("pending_batch_meta")
        if not isinstance(pending_meta, dict) or not pending_meta.get("render_nonce"):
            bm.batch_status = "cancelled"
            if db_session is not None:
                db_session.commit()
            return {
                "batch_status": "cancelled",
                "batch_job_id": bm.batch_job_id,
                "image_url": bm.image_url,
                "thumbnail_url": bm.thumbnail_url,
                "file_size_bytes": layers.get("export_webp_bytes"),
                "read_aloud_text": bm.read_aloud_text or "",
                "batch_error": None,
                "pending_batch_meta": None,
                "message": "Superseded batch result ignored to protect newer plate.",
            }

        dest = getattr(job, "dest", None)
        inlined = getattr(dest, "inlined_responses", None) or []
        if not inlined:
            return _mark_batch_failed(bm, layers, "Batch succeeded without inlined image responses.", db_session)

        first_resp = inlined[0]
        if getattr(first_resp, "error", None):
            return _mark_batch_failed(bm, layers, str(first_resp.error), db_session)

        gen_img = _extract_image_from_response(getattr(first_resp, "response", None))
        if gen_img is None:
            return _mark_batch_failed(bm, layers, "Batch response did not contain image bytes.", db_session)

        timestamp = int(time.time() * 1000)
        cand_filename = f"cand_{campaign_id}_{timestamp}_master.png"
        cand_filepath = os.path.join(_get_candidates_dir(), cand_filename)
        gen_img.save(cand_filepath, format="PNG")
        cand_url = f"/static/uploads/battle_maps/candidates/{cand_filename}"

        final_url, thumb_url, file_size = process_final_vtt_map(
            candidate_url=cand_url,
            grid_width=bm.grid_width or 32,
            grid_height=bm.grid_height or 32,
            grid_cell_size=bm.grid_cell_size or 70,
            campaign_id=str(campaign_id),
        )
        read_aloud = generate_read_aloud(
            bm.scene_prompt or "",
            bm.art_style or "inked_watercolor",
            api_key=effective_key,
        )

        archive_active_plate_to_history(bm, layers, db_session=db_session)

        bm.candidate_images = [cand_url]
        bm.image_url = final_url
        bm.thumbnail_url = thumb_url
        bm.read_aloud_text = read_aloud
        bm.batch_status = "completed"

        plate_sizes = dict(layers.get("plate_webp_sizes") or {})
        plate_sizes[final_url] = file_size
        layers["plate_webp_sizes"] = plate_sizes
        layers["export_webp_bytes"] = file_size
        layers["inpaint_history"] = []
        layers["inpaint_redo"] = []
        layers["active_candidate_url"] = cand_url
        layers["last_render_meta"] = pending_meta
        layers.pop("pending_batch_meta", None)
        layers.pop("batch_error", None)
        bm.layers_json = layers
        flag_modified(bm, "layers_json")
        if db_session is not None:
            db_session.commit()

        resolved_sz = pending_meta.get("resolved_image_size", "2K")
        return {
            "batch_status": "completed",
            "batch_job_id": bm.batch_job_id,
            "image_url": final_url,
            "thumbnail_url": thumb_url,
            "file_size_bytes": file_size,
            "read_aloud_text": read_aloud,
            "plate_history": filter_existing_plate_history(layers, active_image_url=final_url),
            "batch_error": None,
            "pending_batch_meta": None,
            "message": f"Batch map ({resolved_sz}) completed and finalized cleanly!",
        }

    return {
        "batch_status": cur_status,
        "batch_job_id": bm.batch_job_id,
        "image_url": bm.image_url,
        "thumbnail_url": bm.thumbnail_url,
        "file_size_bytes": layers.get("export_webp_bytes"),
        "read_aloud_text": bm.read_aloud_text or "",
        "batch_error": layers.get("batch_error"),
        "pending_batch_meta": layers.get("pending_batch_meta"),
        "message": f"Unhandled batch job state: {state_name}",
    }


def cancel_battle_map_batch(
    bm: Any,
    api_key: Optional[str] = None,
    db_session: Any = None,
) -> Dict[str, Any]:
    """Cancels any queued/running Gemini Batch job on a BattleMap and clears pending metadata."""
    _cancel_existing_batch_best_effort(bm, api_key)
    layers = dict(bm.layers_json or {})
    layers.pop("pending_batch_meta", None)
    layers.pop("batch_error", None)
    bm.layers_json = layers
    flag_modified(bm, "layers_json")
    bm.batch_status = "cancelled"
    if db_session is not None:
        db_session.commit()
    return {
        "batch_status": "cancelled",
        "batch_job_id": bm.batch_job_id,
        "image_url": bm.image_url,
        "thumbnail_url": bm.thumbnail_url,
        "file_size_bytes": layers.get("export_webp_bytes"),
        "read_aloud_text": bm.read_aloud_text or "",
        "batch_error": None,
        "pending_batch_meta": None,
        "message": "Batch job cancelled.",
    }
