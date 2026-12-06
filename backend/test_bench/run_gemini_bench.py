import os
import io
import sys
import time
import json
import base64
import argparse
from typing import Tuple, Dict, Any, List
from PIL import Image, ImageDraw, ImageFont

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import settings
from services.battle_map_service import (
    preprocess_conditioning_sketch,
    compile_map_prompt,
    get_closest_aspect_ratio,
    DEFAULT_PALETTE_SLOTS
)
from test_bench.run_loop_bench import (
    create_synthetic_test_blueprint,
    prune_old_results_quota,
    RESULTS_DIR
)

def image_to_base64_data_url(img: Image.Image) -> str:
    """Converts a PIL Image to a base64 PNG data URL."""
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{raw_b64}"

def create_advanced_test_scenario(scenario_name: str, w: int = 512, h: int = 512) -> Tuple[Image.Image, str, dict, list, str, str]:
    """
    Builds advanced test encounters featuring elevation tiers, placed tactical stamps,
    and specialized lighting environments.
    Returns: (blueprint_img, prompt, palette_tags, stamps_data, atmosphere, environment_type)
    """
    if scenario_name == "cliff_fortress":
        prompt = (
            "A top-down 2D tabletop battle map of a fortified mountain redoubt, "
            "lower canyon floor with scree and scattered pebbles, sheer vertical cliff wall rising +20ft to a rocky plateau, "
            "hewn stone garrison with thick defensive walls and arrow slits, wooden rope suspension bridge across the chasm, daylight."
        )
        img = Image.new("RGBA", (w, h), (139, 133, 137, 255)) # Canyon floor
        draw = ImageDraw.Draw(img)
        # Elevated plateau on right side (width = w/2)
        draw.rectangle([w // 2, 0, w, h], fill=(90, 61, 40, 255)) # Cliff elevation
        # Chasm fissure cutting vertically between canyon and cliff
        draw.rectangle([w // 2 - 24, 0, w // 2 - 4, h], fill=(31, 31, 31, 255))
        # Fortified garrison walls on the plateau
        draw.rectangle([w // 2 + 50, h // 4, w - 40, 3 * h // 4], outline=(31, 31, 31, 255), width=16)

        palette = {
            "slot_1": {"hex": "#8B8589", "name": "Canyon Floor"},
            "slot_3": {"hex": "#1F1F1F", "name": "Fortified Masonry Wall", "is_impassable": True},
            "slot_5": {"hex": "#5A3D28", "name": "Elevated Cliff Plateau", "elevation_tier": "plateau_1"}
        }
        # Grid is 32x32: w/32 = 16px per cell
        stamps = [
            # 2 Chained bridge stamps spanning the chasm at row 16
            {"col": 14, "row": 15, "size": 1, "type": "bridge", "directive": "Weathered timber plank suspension bridge with hemp rope railings spanning across the chasm."},
            {"col": 15, "row": 15, "size": 1, "type": "bridge", "directive": "Weathered timber plank suspension bridge with hemp rope railings spanning across the chasm."},
            # Door stamp breaching west wall of garrison
            {"col": 21, "row": 16, "size": 1, "type": "door", "directive": "Heavy iron-reinforced timber fortress gate set flush into the stone fortification wall."},
            # Carved stone switchback stairs ascending cliff face
            {"col": 15, "row": 8, "size": 1, "type": "stairs", "directive": "Carved stone switchback stairs cut into the granite rock face leading up to the cliff plateau."}
        ]
        return img, prompt, palette, stamps, "daylight", "outdoor"

    elif scenario_name == "subterranean_forge":
        prompt = (
            "A top-down 2D tabletop battle map of an ancient subterranean dwarven magma forge, "
            "dark basalt flagstone floor, glowing molten lava canal cutting diagonally through the chamber with intense fiery radiance, "
            "raised stone forging platform with masterwork anvil, heavy iron braziers casting flickering golden illumination halos."
        )
        img = Image.new("RGBA", (w, h), (61, 61, 69, 255)) # Dark basalt pavers
        draw = ImageDraw.Draw(img)
        # Molten lava river diagonal
        lava_pts = [(0, h // 3), (w // 3, h // 2), (2 * w // 3, h // 3), (w, 2 * h // 3)]
        for i in range(len(lava_pts) - 1):
            draw.line([lava_pts[i], lava_pts[i+1]], fill=(226, 88, 34, 255), width=44)
        # Central raised forge platform
        draw.rectangle([w // 2 - 45, h // 2 - 45, w // 2 + 45, h // 2 + 45], fill=(139, 133, 137, 255), outline=(31, 31, 31, 255), width=10)

        palette = {
            "slot_1": {"hex": "#3D3D45", "name": "Basalt Flagstone Floor"},
            "slot_3": {"hex": "#1F1F1F", "name": "Bedrock Wall", "is_impassable": True},
            "slot_4": {"hex": "#E25822", "name": "Molten Magma Canal"}
        }
        stamps = [
            # Central Masterwork Anvil (Chest stamp slot)
            {"col": 15, "row": 15, "size": 2, "type": "chest", "directive": "Heavy runic dwarven masterwork anvil resting on a thick basalt pedestal."},
            # Braziers illuminating four quadrants
            {"col": 7, "row": 7, "size": 1, "type": "light", "directive": "Active iron tripod brazier radiating warm golden amber light across the stone floor."},
            {"col": 23, "row": 7, "size": 1, "type": "light", "directive": "Active iron tripod brazier radiating warm golden amber light across the stone floor."},
            {"col": 7, "row": 23, "size": 1, "type": "light", "directive": "Active iron tripod brazier radiating warm golden amber light across the stone floor."},
            {"col": 23, "row": 23, "size": 1, "type": "light", "directive": "Active iron tripod brazier radiating warm golden amber light across the stone floor."}
        ]
        return img, prompt, palette, stamps, "torchlit", "indoor"

    elif scenario_name == "moonlit_monastery":
        prompt = (
            "A top-down 2D tabletop battle map of a ruined gothic monastery cloister at midnight, "
            "cracked overgrown stone tiles, crumbling ivy-draped masonry walls with gothic arched openings, "
            "central stone fountain courtyard, cinematic cool indigo and teal ambient moonlight with high tactical visibility, "
            "braziers casting warm amber illumination halos against the moonlit ruins."
        )
        img = Image.new("RGBA", (w, h), (110, 115, 110, 255)) # Weathered stone
        draw = ImageDraw.Draw(img)
        # Outer monastery enclosure
        draw.rectangle([40, 40, w - 40, h - 40], outline=(31, 31, 31, 255), width=14)
        # Inner cloister courtyard
        draw.rectangle([w // 3, h // 3, 2 * w // 3, 2 * h // 3], fill=(45, 65, 35, 255), outline=(31, 31, 31, 255), width=10)
        # Central fountain pool
        draw.ellipse([w // 2 - 25, h // 2 - 25, w // 2 + 25, h // 2 + 25], fill=(30, 63, 102, 255), outline=(61, 61, 69, 255), width=4)

        palette = {
            "slot_1": {"hex": "#6E736E", "name": "Weathered Flagstones"},
            "slot_3": {"hex": "#1F1F1F", "name": "Gothic Ruin Wall", "is_impassable": True},
            "slot_4": {"hex": "#1E3F66", "name": "Fountain Water"},
            "slot_6": {"hex": "#2D4123", "name": "Overgrown Cloister Courtyard"}
        }
        stamps = [
            # Main arched doorway opening at south wall
            {"col": 15, "row": 28, "size": 2, "type": "door", "directive": "Weathered gothic stone archway entrance breaching the monastery south wall."},
            # Amber torches illuminating the cloister corridors
            {"col": 10, "row": 10, "size": 1, "type": "light", "directive": "Mounted iron wall torch casting warm amber illumination onto the overgrown stone tiles."},
            {"col": 21, "row": 10, "size": 1, "type": "light", "directive": "Mounted iron wall torch casting warm amber illumination onto the overgrown stone tiles."}
        ]
        return img, prompt, palette, stamps, "playable_night", "indoor"

    elif scenario_name == "cliff_canyon":
        prompt = (
            "A top-down 2D tabletop battle map of a rugged mountain canyon pass, "
            "lower canyon floor strewn with gravel and loose talus scree, winding dirt pathway, "
            "sheer vertical granite cliff rising +20ft with natural layered rock strata and downward drop shadows, "
            "stone switchback stairs ascending the cliff bluff, wooden rope suspension bridge spanning the chasm gap, bright daylight."
        )
        img = Image.new("RGBA", (w, h), (139, 133, 137, 255)) # Canyon floor
        draw = ImageDraw.Draw(img)
        # Naturally curved elevated cliff bluff on right side (curved boundary, NOT a flat geometric slab)
        cliff_poly = [(w // 2 - 20, 0), (w // 2 + 25, h // 3), (w // 2 - 15, 2 * h // 3), (w // 2 + 20, h), (w, h), (w, 0)]
        draw.polygon(cliff_poly, fill=(90, 61, 40, 255))
        # Rocky cliff drop shadow / rubble line
        for pt in [(w // 2 - 10, h // 4), (w // 2 + 10, h // 2), (w // 2 - 5, 3 * h // 4)]:
            draw.ellipse([pt[0] - 18, pt[1] - 18, pt[0] + 18, pt[1] + 18], fill=(60, 42, 28, 255))
        # Winding canyon dirt trail
        trail_pts = [(w // 6, 0), (w // 4, h // 3), (w // 3, 2 * h // 3), (w // 4, h)]
        for i in range(len(trail_pts) - 1):
            draw.line([trail_pts[i], trail_pts[i+1]], fill=(194, 178, 128, 255), width=24)
        # Deep chasm fissure cutting across upper trail
        draw.line([(w // 6, h // 4 - 20), (w // 3, h // 4 + 20)], fill=(31, 31, 31, 255), width=28)

        palette = {
            "slot_1": {"hex": "#8B8589", "name": "Canyon Floor with Scree"},
            "slot_2": {"hex": "#C2B280", "name": "Dirt Canyon Trail"},
            "slot_3": {"hex": "#1F1F1F", "name": "Bottomless Chasm Fissure", "is_impassable": True},
            "slot_5": {"hex": "#5A3D28", "name": "Elevated Granite Cliff Bluff", "elevation_tier": "plateau_1"}
        }
        stamps = [
            # Wooden suspension bridge spanning the chasm
            {"col": 8, "row": 7, "size": 2, "type": "bridge", "directive": "Weathered timber plank suspension bridge with hemp rope railings spanning across the chasm."},
            # Switchback stone stairs ascending the cliff bluff
            {"col": 16, "row": 16, "size": 2, "type": "stairs", "directive": "Carved stone switchback staircase cut into the granite rock face climbing from canyon floor to the elevated bluff."}
        ]
        return img, prompt, palette, stamps, "daylight", "outdoor"

    elif scenario_name == "river_quad":
        # Quad-candidate river crossing test for full-bleed and candidate slicing
        img, prompt, palette = create_synthetic_test_blueprint("river", w, h)
        return img, prompt, palette, [], "daylight", "outdoor"

    elif scenario_name == "chasm_breach":
        prompt = (
            "A top-down 2D tabletop battle map of an underground dwarven stronghold vault breach, "
            "dark hewn basalt pavers with runic mortar, deep bottomless vertical chasm slicing through the center, "
            "fortified horizontal stone battlement wall with an iron-banded double door breach, "
            "heavy timber and iron drawbridge spanning horizontally across the chasm, "
            "glowing blue arcane braziers on pillars flanking the bridge, torchlit subterranean atmosphere."
        )
        img = Image.new("RGBA", (w, h), (74, 74, 74, 255)) # Basalt floor
        draw = ImageDraw.Draw(img)
        # Vertical bottomless chasm cutting through cols 13-18 (x: w*13/32 to w*18/32)
        chasm_x1 = int(w * 13 / 32)
        chasm_x2 = int(w * 18 / 32)
        draw.rectangle([chasm_x1, 0, chasm_x2, h], fill=(17, 17, 17, 255))
        # Horizontal stone wall across rows 7-10 (y: h*7/32 to h*10/32)
        wall_y1 = int(h * 7 / 32)
        wall_y2 = int(h * 10 / 32)
        draw.rectangle([0, wall_y1, chasm_x1, wall_y2], fill=(31, 31, 31, 255))
        draw.rectangle([chasm_x2, wall_y1, w, wall_y2], fill=(31, 31, 31, 255))

        palette = {
            "slot_1": {"hex": "#4A4A4A", "name": "Hewn Basalt Pavers"},
            "slot_2": {"hex": "#708090", "name": "Runed Iron Floor Plates"},
            "slot_3": {"hex": "#1F1F1F", "name": "Fortified Battlement Wall", "is_impassable": True},
            "slot_4": {"hex": "#111111", "name": "Bottomless Abyssal Chasm", "is_impassable": True}
        }
        stamps = [
            # Horizontal timber and iron drawbridge spanning across the vertical chasm at row 19-21
            {"col": 13, "row": 19, "size": 3, "type": "bridge", "rotation": 0, "directive": "Heavy timber drawbridge reinforced with dwarf-forged iron plates spanning East-West across the bottomless chasm."},
            # Doorway breach at row 8, col 6 through the horizontal wall
            {"col": 6, "row": 8, "size": 2, "type": "door", "rotation": 0, "directive": "Rune-carved iron double doors breaching flush through the fortified stone battlement wall."},
            # Blue arcane braziers on either side of bridge
            {"col": 11, "row": 20, "size": 1, "type": "light", "rotation": 0, "directive": "Arcane pillar brazier radiating brilliant sapphire-blue light illuminating the bridge entrance."},
            {"col": 19, "row": 20, "size": 1, "type": "light", "rotation": 0, "directive": "Arcane pillar brazier radiating brilliant sapphire-blue light illuminating the far bridge exit."},
            # Mithral chest in west room
            {"col": 4, "row": 24, "size": 2, "type": "chest", "rotation": 0, "directive": "Carved stone vault dais holding an ancient reinforced dwarven mithral chest."}
        ]
        return img, prompt, palette, stamps, "torchlit", "indoor"

    elif scenario_name == "elevation_stair_terrace":
        prompt = (
            "A top-down 2D tabletop battle map of a rugged mountain canyon terrace, "
            "lower western canyon floor strewn with gravel and loose scree, "
            "sheer vertical granite cliff rising +20ft across the eastern half with natural layered rock strata and downward drop shadows, "
            "carved stone switchback stairs climbing the cliff face from lower ground onto the elevated plateau, "
            "iron braziers on the cliff edge, low-angle sunset golden hour atmosphere with long cast shadows."
        )
        img = Image.new("RGBA", (w, h), (139, 133, 137, 255)) # Lower canyon floor
        draw = ImageDraw.Draw(img)
        # Elevated plateau on right side (curved natural bluff line from col 14)
        cliff_x = int(w * 14 / 32)
        cliff_poly = [(cliff_x, 0), (cliff_x + 15, h // 3), (cliff_x - 10, 2 * h // 3), (cliff_x + 20, h), (w, h), (w, 0)]
        draw.polygon(cliff_poly, fill=(90, 61, 40, 255))
        # Rocky cliff drop shadow along the western boundary
        for pt in [(cliff_x - 5, h // 4), (cliff_x + 5, h // 2), (cliff_x - 2, 3 * h // 4)]:
            draw.ellipse([pt[0] - 15, pt[1] - 15, pt[0] + 15, pt[1] + 15], fill=(50, 35, 25, 255))

        palette = {
            "slot_1": {"hex": "#8B8589", "name": "Canyon Floor with Scree"},
            "slot_2": {"hex": "#C2B280", "name": "Dirt Pathway"},
            "slot_3": {"hex": "#1F1F1F", "name": "Solid Granite Bedrock", "is_impassable": True},
            "slot_5": {"hex": "#5A3D28", "name": "Elevated Granite Plateau", "elevation_tier": "plateau_1"}
        }
        stamps = [
            # 90-degree rotated stairs ascending from lower canyon floor onto the elevated plateau
            {"col": 13, "row": 14, "size": 2, "type": "stairs", "rotation": 90, "directive": "Carved stone switchback stairs cut into the granite rock face ascending West-to-East from the lower canyon floor directly up onto the elevated plateau (+20ft)."},
            # Iron brazier on the high ground cliff rim
            {"col": 16, "row": 11, "size": 1, "type": "light", "rotation": 0, "directive": "Mounted iron brazier on the elevated cliff rim casting warm golden illumination down the stairs."},
            # Ancient war-chest on the plateau
            {"col": 23, "row": 14, "size": 2, "type": "chest", "rotation": 0, "directive": "Reinforced iron-bound war chest on the elevated plateau high ground."}
        ]
        return img, prompt, palette, stamps, "golden_hour", "outdoor"

    else:
        # Standard synthetic scenario fallback
        img, prompt, palette = create_synthetic_test_blueprint(scenario_name, w, h)
        return img, prompt, palette, [], "daylight", "outdoor"

def render_blueprint_with_stamps(blueprint_img: Image.Image, stamps: List[Dict[str, Any]], grid_w: int = 32, grid_h: int = 32) -> Image.Image:
    """Overlays visual stamp boundary indicators onto the blueprint diagnostic pane."""
    annotated = blueprint_img.copy().convert("RGB")
    draw = ImageDraw.Draw(annotated)
    w, h = annotated.size
    cell_w = w / grid_w
    cell_h = h / grid_h

    for s in stamps:
        col = s.get("col", s.get("x", 0))
        row = s.get("row", s.get("y", 0))
        sz = s.get("size", 1)
        st_type = str(s.get("type", "prop")).upper()

        x1 = int(col * cell_w)
        y1 = int(row * cell_h)
        x2 = int((col + sz) * cell_w)
        y2 = int((row + sz) * cell_h)

        color = (0, 255, 255) if st_type in ("DOOR", "BRIDGE") else (255, 215, 0)
        draw.rectangle([x1, y1, x2, y2], outline=color, width=2)
        draw.text((x1 + 2, y1 + 2), st_type[:4], fill=color)

    return annotated

def create_diptych_diagnostic(blueprint_img: Image.Image, output_img: Image.Image, title: str) -> Image.Image:
    """Builds a side-by-side [ Blueprint | Gemini Synthesized Plate ] comparison."""
    target_size = (768, 768)
    b_resized = blueprint_img.convert("RGB").resize(target_size, Image.LANCZOS)
    o_resized = output_img.convert("RGB").resize(target_size, Image.LANCZOS)

    gutter = 16
    header_h = 44
    total_w = (768 * 2) + (gutter * 3)
    total_h = 768 + header_h + (gutter * 2)

    composite = Image.new("RGB", (total_w, total_h), (25, 27, 34))
    draw = ImageDraw.Draw(composite)

    draw.text((gutter + 10, 12), title, fill=(240, 240, 240))

    # Paste panels
    x1 = gutter
    composite.paste(b_resized, (x1, header_h + gutter))
    draw.text((x1 + 10, header_h + gutter + 10), "1. Blueprint + Stamp Markers", fill=(255, 255, 255))

    x2 = x1 + 768 + gutter
    composite.paste(o_resized, (x2, header_h + gutter))
    draw.text((x2 + 10, header_h + gutter + 10), "2. Gemini 3.1 Flash Image Master Plate", fill=(0, 220, 255))

    return composite

def run_gemini_benchmarks(scenarios: List[str] = None, model_name: str = "gemini-3.1-flash-image"):
    """Executes the advanced Gemini image generation benchmark suite."""
    from google import genai
    from google.genai import types

    prune_old_results_quota()
    scenarios = scenarios or ["cliff_fortress", "subterranean_forge", "moonlit_monastery"]
    timestamp = int(time.time() * 1000)
    reports = []

    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured in settings/environment.")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)

    print("=" * 80)
    print("   GEMINI 3.1 FLASH ADVANCED MULTIMODAL TEST BENCH")
    print(f"   Model: {model_name} | Scenarios: {scenarios}")
    print("=" * 80)

    for sc_name in scenarios:
        print(f"\n--- Running Gemini Benchmark Scenario: '{sc_name.upper()}' ---")
        blueprint_img, scene_prompt, palette, stamps, atmosphere, env_type = create_advanced_test_scenario(sc_name)
        data_url = image_to_base64_data_url(blueprint_img)

        # 1. Preprocess conditioning sketch
        sketch_bytes = preprocess_conditioning_sketch(data_url, palette)
        print(f"[{sc_name.upper()}] Conditioning sketch preprocessed ({len(sketch_bytes or b'')} bytes).")

        # 2. Compile full production prompt with stamps and lighting atmosphere
        is_quad = sc_name.endswith("_quad")
        compiled_prompt = compile_map_prompt(
            scene_prompt=scene_prompt,
            art_style="inked_watercolor",
            grid_width=32,
            grid_height=32,
            palette_tags=palette,
            stamps_data=stamps,
            multi_candidate=is_quad,
            atmosphere=atmosphere,
            environment_type=env_type,
            has_sketch=True
        )

        # 3. Assemble multimodal payload
        contents = []
        if sketch_bytes:
            contents.append(types.Part.from_bytes(data=sketch_bytes, mime_type="image/png"))
        contents.append(compiled_prompt)

        # 4. Generate image via Gemini
        print(f"[{sc_name.upper()}] Calling {model_name} ({atmosphere}, {len(stamps)} stamps)...")
        start_time = time.time()
        response = client.models.generate_content(
            model=model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(
                    aspect_ratio="1:1"
                )
            )
        )
        elapsed = time.time() - start_time

        if not (response and response.candidates and response.candidates[0].content.parts):
            print(f"[{sc_name.upper()}] FAILED: No image returned from Gemini.")
            continue

        raw_img_bytes = response.candidates[0].content.parts[0].inline_data.data
        gen_img = Image.open(io.BytesIO(raw_img_bytes)).convert("RGB")
        print(f"[{sc_name.upper()}] Success! Generated {gen_img.size[0]}x{gen_img.size[1]} plate in {elapsed:.2f}s.")

        # 5. Build diptych diagnostic comparison with annotated stamp boxes
        annotated_blueprint = render_blueprint_with_stamps(blueprint_img, stamps)
        diptych = create_diptych_diagnostic(
            blueprint_img=annotated_blueprint,
            output_img=gen_img,
            title=f"Scenario: {sc_name.upper()} | Model: {model_name} | {atmosphere.upper()} | {elapsed:.2f}s | {len(stamps)} Props"
        )

        out_path = os.path.join(RESULTS_DIR, f"gemini_{sc_name}_{timestamp}.webp")
        diptych.save(out_path, format="WEBP", quality=90)
        print(f"Saved diagnostic diptych to: {out_path}")

        reports.append({
            "scenario": sc_name,
            "model": model_name,
            "atmosphere": atmosphere,
            "stamps_count": len(stamps),
            "elapsed_sec": round(elapsed, 2),
            "resolution": f"{gen_img.size[0]}x{gen_img.size[1]}",
            "artifact_path": out_path
        })

    # Save summary report
    report_json_path = os.path.join(RESULTS_DIR, f"gemini_adv_summary_{timestamp}.json")
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(reports, f, indent=2)

    prune_old_results_quota()

    print("\n" + "=" * 80)
    print("   GEMINI ADVANCED BENCHMARK RUN SUMMARY")
    print("=" * 80)
    print(f"{'Scenario':<22} | {'Atmosphere':<16} | {'Props':<6} | {'Latency':<8} | {'Artifact'}")
    print("-" * 80)
    for r in reports:
        print(f"{r['scenario']:<22} | {r['atmosphere']:<16} | {r['stamps_count']:<6} | {r['elapsed_sec']:<8.2f}s | {os.path.basename(r['artifact_path'])}")
    print("=" * 80)
    print(f"Full report saved: {report_json_path}\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Gemini Advanced Feature Benchmark")
    parser.add_argument("--scenarios", nargs="+", default=["cliff_fortress", "subterranean_forge", "moonlit_monastery"], help="Scenarios to run")
    parser.add_argument("--model", type=str, default="gemini-3.1-flash-image", help="Model to evaluate")
    args = parser.parse_args()

    run_gemini_benchmarks(scenarios=args.scenarios, model_name=args.model)
