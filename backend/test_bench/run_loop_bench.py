import os
import sys
import time
import json
import argparse
from typing import Tuple, Dict, Any, List
from PIL import Image, ImageDraw, ImageFont

# Add backend directory to sys.path
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.battle_map_service import preprocess_conditioning_sketch, compile_map_prompt, DEFAULT_PALETTE_SLOTS

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
os.makedirs(RESULTS_DIR, exist_ok=True)

def prune_old_results_quota(max_bytes: int = 500 * 1024 * 1024):
    """
    Enforces a strict 500 MB disk quota on benchmark image artifacts.
    FIFO purges oldest image files (.png, .webp, .jpg) when total results directory exceeds quota.
    Preserves all JSON metrics reports.
    """
    if not os.path.exists(RESULTS_DIR):
        return

    img_files = []
    total_size = 0
    for fname in os.listdir(RESULTS_DIR):
        fpath = os.path.join(RESULTS_DIR, fname)
        if os.path.isfile(fpath) and not fname.endswith(".json") and not fname.endswith(".gitkeep"):
            sz = os.path.getsize(fpath)
            mtime = os.path.getmtime(fpath)
            total_size += sz
            img_files.append((mtime, sz, fpath))

    if total_size <= max_bytes:
        return

    img_files.sort(key=lambda x: x[0])  # Oldest first
    pruned_count = 0
    freed_bytes = 0

    for mtime, sz, fpath in img_files:
        if total_size <= max_bytes:
            break
        try:
            os.remove(fpath)
            total_size -= sz
            freed_bytes += sz
            pruned_count += 1
        except OSError:
            pass

    if pruned_count > 0:
        print(f"[AutoPrune] Purged {pruned_count} older test image(s) to maintain {max_bytes // (1024*1024)} MB SSD quota (freed {freed_bytes // (1024*1024)} MB).")

def create_synthetic_test_blueprint(scenario_type: str, w: int = 512, h: int = 512) -> Tuple[Image.Image, str, dict]:
    """Generates deterministic tactical blueprint scenarios for automated benchmarking."""
    img = Image.new("RGBA", (w, h), (139, 133, 137, 255)) # Base damp earth / stone
    draw = ImageDraw.Draw(img)

    if scenario_type == "crypt":
        prompt = (
            "A top-down 2D tabletop battle map of an ancient sunken dungeon crypt, "
            "hewn flagstone tiles, damp dark masonry walls, murky green canal cutting through the center, "
            "weathered stone sarcophagi and iron sconces, grim dark fantasy cartography, high detail."
        )
        # Outer boundary walls
        draw.rectangle([40, 40, w - 40, h - 40], outline=(61, 61, 69, 255), width=16)
        # Central chamber divide with doorway
        draw.line([(w // 2, 40), (w // 2, h // 2 - 40)], fill=(61, 61, 69, 255), width=14)
        draw.line([(w // 2, h // 2 + 40), (w // 2, h - 40)], fill=(61, 61, 69, 255), width=14)
        # Murky water canal
        draw.rectangle([w // 4, h // 3, 3 * w // 4, 2 * h // 3], fill=(30, 63, 102, 255))
        palette = {
            "slot_1": {"hex": "#8B8589", "name": "Flagstone Floor"},
            "slot_3": {"hex": "#3D3D45", "name": "Solid Masonry Wall", "is_impassable": True},
            "slot_4": {"hex": "#1E3F66", "name": "Murky Canal"}
        }

    elif scenario_type == "river":
        prompt = (
            "A top-down 2D tabletop battle map of a forest river crossing, "
            "vibrant mossy forest floor, winding turquoise river flowing diagonally, "
            "steep rocky dirt banks, clusters of ancient oak trees, sun-dappled lighting, Mike Schley style."
        )
        # Forest base
        img = Image.new("RGBA", (w, h), (59, 83, 35, 255)) # Dense foliage
        draw = ImageDraw.Draw(img)
        # Winding river diagonal
        points = [(0, h // 4), (w // 3, h // 3), (2 * w // 3, 2 * h // 3), (w, 3 * h // 4)]
        for i in range(len(points) - 1):
            draw.line([points[i], points[i+1]], fill=(30, 63, 102, 255), width=52)
        # Sandy dirt path crossing
        draw.line([(w // 4, 0), (w // 2, h // 2), (3 * w // 4, h)], fill=(194, 178, 128, 255), width=28)
        # Natural tree canopy clusters (simulating user stamp tool placement)
        for (cx, cy, r) in [(70, 60, 36), (120, 90, 42), (w - 80, 70, 44), (w - 120, 130, 38), (80, h - 80, 40), (140, h - 60, 45)]:
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(28, 42, 16, 255), outline=(18, 28, 10, 255), width=3)
        palette = {
            "slot_1": {"hex": "#3B5323", "name": "Forest Floor"},
            "slot_2": {"hex": "#C2B280", "name": "Dirt Trail"},
            "slot_3": {"hex": "#1C2A10", "name": "Oak Tree Canopy"},
            "slot_4": {"hex": "#1E3F66", "name": "River Water"}
        }

    else: # Coastal ruins
        prompt = (
            "A top-down 2D tabletop battle map of ruined coastal watchtower on a rocky headland, "
            "pristine white sand beach meeting translucent turquoise ocean waves, "
            "crumbling mossy stone foundation walls, sheer granite cliff ledge, bright daylight."
        )
        # Beach sand base
        img = Image.new("RGBA", (w, h), (194, 178, 128, 255))
        draw = ImageDraw.Draw(img)
        # Ocean water half
        draw.polygon([(0, 0), (w // 2, 0), (w // 3, h), (0, h)], fill=(30, 63, 102, 255))
        # Rocky headland / cliff boulders along shoreline
        for (rx, ry, rad) in [(w // 3 + 20, h // 4, 28), (w // 3 - 10, h // 2, 34), (w // 3 - 30, 3 * h // 4, 30)]:
            draw.ellipse([rx - rad, ry - rad, rx + rad, ry + rad], fill=(90, 61, 40, 255), outline=(50, 35, 20, 255), width=4)
        # Ruined stone watchtower foundation (filled flagstone interior with thick masonry walls)
        wt_box = [w // 2 + 30, h // 3, w - 50, 2 * h // 3]
        draw.rectangle(wt_box, fill=(139, 133, 137, 255), outline=(61, 61, 69, 255), width=16)
        # 5ft doorway opening on west wall facing shoreline
        mid_y = (wt_box[1] + wt_box[3]) // 2
        draw.line([(wt_box[0], mid_y - 20), (wt_box[0], mid_y + 20)], fill=(139, 133, 137, 255), width=18)
        palette = {
            "slot_1": {"hex": "#C2B280", "name": "White Sand"},
            "slot_2": {"hex": "#5A3D28", "name": "Granite Cliff Rocks"},
            "slot_3": {"hex": "#3D3D45", "name": "Ruined Stone Wall", "is_impassable": True},
            "slot_4": {"hex": "#1E3F66", "name": "Coastal Ocean"}
        }

    return img, prompt, palette

def create_triptych_diagnostic(blueprint_img: Image.Image, control_img: Image.Image, output_img: Image.Image, title: str) -> Image.Image:
    """Builds a side-by-side [ Blueprint | Edge Conditioning | SD Output ] composite."""
    target_size = (512, 512)
    b_resized = blueprint_img.convert("RGB").resize(target_size, Image.LANCZOS)
    c_resized = control_img.convert("RGB").resize(target_size, Image.LANCZOS)
    o_resized = output_img.convert("RGB").resize(target_size, Image.LANCZOS)

    header_h = 40
    gutter = 10
    total_w = (512 * 3) + (gutter * 4)
    total_h = 512 + header_h + (gutter * 2)

    composite = Image.new("RGB", (total_w, total_h), (25, 27, 34))
    draw = ImageDraw.Draw(composite)

    draw.text((gutter + 10, 12), title, fill=(240, 240, 240))

    # Paste panels
    x1 = gutter
    composite.paste(b_resized, (x1, header_h + gutter))
    draw.text((x1 + 10, header_h + gutter + 10), "1. Blueprint Sketch", fill=(255, 255, 255))

    x2 = x1 + 512 + gutter
    composite.paste(c_resized, (x2, header_h + gutter))
    draw.text((x2 + 10, header_h + gutter + 10), "2. ControlNet Edges", fill=(0, 255, 255))

    x3 = x2 + 512 + gutter
    composite.paste(o_resized, (x3, header_h + gutter))
    draw.text((x3 + 10, header_h + gutter + 10), "3. Local SDXL Synthesized Plate", fill=(255, 215, 0))

    return composite

def run_benchmarks(scenarios=None, steps=25, seed=42, color_guidance=False, strength=0.82, controlnet_scale=0.8):
    """Executes the automated test bench suite."""
    from test_bench.local_sd_runner import generate_local_sd_plate

    import gc
    import torch

    prune_old_results_quota()
    scenarios = scenarios or ["crypt", "river", "coastal"]
    timestamp = int(time.time() * 1000)
    reports = []

    mode_label = f"DUAL GUIDANCE (Color: {strength}, Canny: {controlnet_scale})" if color_guidance else f"CANNY ONLY ({controlnet_scale})"
    print("=" * 80)
    print("   STABLE DIFFUSION LOCAL TEST BENCH: AUTOMATED EVALUATION LOOP")
    print(f"   Scenarios: {scenarios} | Inference Steps: {steps} | Mode: {mode_label} | Seed: {seed}")
    print("=" * 80)

    for sc_name in scenarios:
        print(f"\n--- Running Benchmark Scenario: '{sc_name.upper()}' ---")
        blueprint_img, prompt, palette = create_synthetic_test_blueprint(sc_name)

        # Execute test runner
        res = generate_local_sd_plate(
            prompt=prompt,
            conditioning_image=blueprint_img,
            grid_width=32,
            grid_height=32,
            seed=seed,
            steps=steps,
            controlnet_scale=controlnet_scale,
            use_color_init=color_guidance,
            init_strength=strength
        )

        # Build diagnostic comparison triptych
        triptych = create_triptych_diagnostic(
            blueprint_img=blueprint_img,
            control_img=res["control_image"],
            output_img=res["image"],
            title=f"Scenario: {sc_name.upper()} | {steps} Steps | {res['elapsed_sec']}s | VRAM: {res['peak_vram_mb']}MB | {mode_label}"
        )

        # Save as WebP for 75% disk savings
        out_path = os.path.join(RESULTS_DIR, f"bench_{sc_name}_{timestamp}.webp")
        triptych.save(out_path, format="WEBP", quality=88)
        print(f"Saved diagnostic triptych to: {out_path}")

        reports.append({
            "scenario": sc_name,
            "elapsed_sec": res["elapsed_sec"],
            "peak_vram_mb": res["peak_vram_mb"],
            "seed": res["seed"],
            "steps": steps,
            "color_guidance": color_guidance,
            "init_strength": strength if color_guidance else None,
            "artifact_path": out_path
        })

        # Memory hygiene between iterations
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    # Save summary JSON
    report_json_path = os.path.join(RESULTS_DIR, f"summary_{timestamp}.json")
    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(reports, f, indent=2)

    # Post-run quota prune check
    prune_old_results_quota()

    print("\n" + "=" * 80)
    print("   BENCHMARK RUN SUMMARY")
    print("=" * 80)
    print(f"{'Scenario':<15} | {'Elapsed (s)':<12} | {'Peak VRAM (MB)':<16} | {'Artifact'}")
    print("-" * 80)
    for r in reports:
        print(f"{r['scenario']:<15} | {r['elapsed_sec']:<12.2f} | {r['peak_vram_mb']:<16.1f} | {os.path.basename(r['artifact_path'])}")
    print("=" * 80)
    print(f"Full report saved: {report_json_path}\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run SD Local Test Bench")
    parser.add_argument("--scenarios", nargs="+", default=["crypt", "river", "coastal"], help="Scenarios to run")
    parser.add_argument("--steps", type=int, default=25, help="Number of diffusion inference steps")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--color-guidance", action="store_true", help="Enable dual guidance (Color Init + Canny)")
    parser.add_argument("--strength", type=float, default=0.82, help="Denoising strength for color init (default: 0.82)")
    parser.add_argument("--controlnet-scale", type=float, default=0.8, help="ControlNet conditioning scale (default: 0.8)")
    args = parser.parse_args()

    run_benchmarks(
        scenarios=args.scenarios,
        steps=args.steps,
        seed=args.seed,
        color_guidance=args.color_guidance,
        strength=args.strength,
        controlnet_scale=args.controlnet_scale
    )
