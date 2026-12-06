import os
import io
import sys
import time
import argparse
from typing import Dict, Any, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import settings
from services.battle_map_service import (
    PRIMARY_IMAGE_MODEL,
    compile_map_prompt,
    preprocess_conditioning_sketch,
    get_closest_aspect_ratio,
    _build_image_gen_config,
    _extract_image_from_response,
    _crop_to_target_aspect,
    encode_vtt_webp_bytes,
)

DEFAULT_WEIGHTS = {
    "x4plus": (
        "RealESRGAN_x4plus.pth",
        "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth",
    ),
    "x2plus": (
        "RealESRGAN_x2plus.pth",
        "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth",
    ),
}

# Gemini Nano Banana 2.1 pricing per 1M tokens (ai.google.dev/gemini-api/docs/pricing)
INPUT_RATE_PER_1M = 1.50
TEXT_THINKING_OUT_RATE_PER_1M = 7.50
IMAGE_OUT_RATE_PER_1M = 30.00


def _build_70x70_encounter_blueprint(size: int = 1024) -> Tuple[Image.Image, str, dict, list]:
    """Builds a rich 70x70 cliff-fortress & river crossing blueprint to test micro-detail density."""
    img = Image.new("RGBA", (size, size), (139, 133, 137, 255))
    draw = ImageDraw.Draw(img)

    # Winding rocky canyon stream on west third
    river_pts = [(int(size * 0.24), 0), (int(size * 0.28), int(size * 0.35)), (int(size * 0.22), int(size * 0.7)), (int(size * 0.26), size)]
    for i in range(len(river_pts) - 1):
        draw.line([river_pts[i], river_pts[i + 1]], fill=(30, 63, 102, 255), width=int(size * 0.08))

    # Elevated cliff plateau on eastern half
    draw.polygon(
        [
            (int(size * 0.52), 0),
            (int(size * 0.48), int(size * 0.35)),
            (int(size * 0.54), int(size * 0.68)),
            (int(size * 0.50), size),
            (size, size),
            (size, 0),
        ],
        fill=(90, 61, 40, 255),
    )

    # Fortified stone garrison walls on the plateau
    draw.rectangle(
        [int(size * 0.60), int(size * 0.24), int(size * 0.90), int(size * 0.76)],
        outline=(31, 31, 31, 255),
        width=max(12, int(size * 0.02)),
    )

    # Dense forest canopy patch in SW corner
    draw.ellipse([int(size * 0.03), int(size * 0.66), int(size * 0.18), int(size * 0.92)], fill=(59, 83, 35, 255))

    # Dirt trail leading from west edge across stream to stairs & garrison gate
    trail_pts = [(0, int(size * 0.50)), (int(size * 0.26), int(size * 0.50)), (int(size * 0.52), int(size * 0.50)), (int(size * 0.60), int(size * 0.50))]
    for i in range(len(trail_pts) - 1):
        draw.line([trail_pts[i], trail_pts[i + 1]], fill=(194, 178, 128, 255), width=max(16, int(size * 0.035)))

    palette = {
        "slot_1": {"hex": "#8B8589", "name": "Canyon Floor & Scree", "desc": "Hard-packed canyon stone dust, gravel, and angular talus scree"},
        "slot_2": {"hex": "#C2B280", "name": "Worn Dirt Approach Trail", "desc": "Rutted pack-mule wagon trail of tan earth and scattered pebbles"},
        "slot_3": {"hex": "#1F1F1F", "name": "Fortified Masonry Wall", "desc": "Thick chiseled granite fortress walls with crenellations", "is_impassable": True},
        "slot_4": {"hex": "#1E3F66", "name": "Mountain Gorge River", "desc": "Clear rushing alpine river foaming around mossy river boulders"},
        "slot_5": {"hex": "#5A3D28", "name": "Elevated Granite Plateau", "desc": "Raised +20ft rocky bluff with vertical strata and crisp drop shadows", "elevation_tier": "plateau_1"},
        "slot_6": {"hex": "#3B5323", "name": "Alpine Pine Canopy", "desc": "Layered mountain evergreens, fern undergrowth, and mossy boulders"},
    }
    stamps = [
        {"col": 16, "row": 34, "size": 3, "type": "bridge", "directive": "Heavy weathered timber and iron-bolted bridge with plank decking spanning the mountain river."},
        {"col": 35, "row": 34, "size": 2, "type": "stairs", "directive": "Carved granite switchback stairs cut directly into the +20ft cliff face."},
        {"col": 42, "row": 34, "size": 2, "type": "door", "directive": "Reinforced iron-banded double oak gatehouse breaching the western fortress wall."},
        {"col": 52, "row": 34, "size": 3, "type": "chest", "directive": "Central carved stone well and open courtyard braziers beside timber supply crates."},
    ]
    prompt = (
        "A vast 70x70 (350ft x 350ft) top-down 2D fantasy battle map of a fortified mountain gorge redoubt in crisp inked watercolor cartography style. "
        "West side features alpine pine forest and a rushing clear river crossed by a detailed timber plank bridge; "
        "a dirt wagon trail climbs carved stone cliff stairs onto an elevated +20ft granite plateau crowned by a hewn-stone garrison courtyard "
        "filled with crates, flagstones, battlements, and mossy masonry."
    )
    return img, prompt, palette, stamps


def _image_to_data_url(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    import base64
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _compute_cost_breakdown(usage: Any, image_size: str) -> Dict[str, Any]:
    """Computes token breakdown and exact dollar estimate from Gemini usage_metadata."""
    prompt_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
    thoughts_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)
    cand_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
    expected_img_tok = {"1K": 1120, "2K": 1680, "4K": 3780}.get(image_size, 1680)

    # candidates_token_count typically holds image tokens (+ any non-thought text tokens)
    image_tok = min(cand_tok, expected_img_tok) if cand_tok else expected_img_tok
    extra_text_tok = max(0, cand_tok - image_tok)
    text_think_tok = thoughts_tok + extra_text_tok

    in_cost = (prompt_tok / 1_000_000) * INPUT_RATE_PER_1M
    think_cost = (text_think_tok / 1_000_000) * TEXT_THINKING_OUT_RATE_PER_1M
    img_cost = (image_tok / 1_000_000) * IMAGE_OUT_RATE_PER_1M
    total_live = in_cost + think_cost + img_cost
    return {
        "prompt_tokens": prompt_tok,
        "thoughts_tokens": thoughts_tok,
        "candidates_tokens": cand_tok,
        "image_tokens_est": image_tok,
        "standard_usd": round(total_live, 5),
        "batch_usd": round(total_live * 0.5, 5),
    }


def _measure_webp_sizes(img_4900: Image.Image) -> Dict[str, Any]:
    """Measures WebP method=6 byte sizes at q=90, q=85, q=82, plus adaptive budget encoder."""
    sizes: Dict[str, Any] = {}
    for q in (90, 85, 82):
        buf = io.BytesIO()
        img_4900.save(buf, format="WEBP", quality=q, method=6)
        sizes[f"q{q}_bytes"] = len(buf.getvalue())
    auto_bytes, auto_q = encode_vtt_webp_bytes(img_4900)
    sizes["auto_bytes"] = len(auto_bytes)
    sizes["auto_quality"] = auto_q
    return sizes


def _run_spandrel_tiled_sr(
    img: Image.Image,
    weights_path: str,
    tile_size: int = 512,
    tile_pad: int = 32,
) -> Dict[str, Any]:
    """Runs FP16 tiled local super-resolution via spandrel on CUDA (safe for 8 GB VRAM GPUs)."""
    import numpy as np
    import torch
    import spandrel

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU not available for local SR arm")

    device = torch.device("cuda")
    torch.cuda.reset_peak_memory_stats()
    t0 = time.time()

    model = spandrel.ModelLoader().load_from_file(weights_path)
    model = model.to(device).eval().half()
    scale = int(getattr(model, "scale", 4))

    arr = np.array(img.convert("RGB"), dtype=np.float32) / 255.0
    tensor = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(device).half()
    _, _, h, w = tensor.shape

    output = torch.zeros((1, 3, h * scale, w * scale), dtype=torch.float16, device=device)

    with torch.no_grad():
        tiles_x = (w + tile_size - 1) // tile_size
        tiles_y = (h + tile_size - 1) // tile_size
        for y in range(tiles_y):
            for x in range(tiles_x):
                ofs_x = x * tile_size
                ofs_y = y * tile_size
                in_x0 = max(ofs_x - tile_pad, 0)
                in_x1 = min(ofs_x + tile_size + tile_pad, w)
                in_y0 = max(ofs_y - tile_pad, 0)
                in_y1 = min(ofs_y + tile_size + tile_pad, h)

                in_tile = tensor[:, :, in_y0:in_y1, in_x0:in_x1]
                out_tile = model(in_tile)

                out_x0 = ofs_x * scale
                out_x1 = min(ofs_x + tile_size, w) * scale
                out_y0 = ofs_y * scale
                out_y1 = min(ofs_y + tile_size, h) * scale

                crop_x0 = (ofs_x - in_x0) * scale
                crop_x1 = crop_x0 + (out_x1 - out_x0)
                crop_y0 = (ofs_y - in_y0) * scale
                crop_y1 = crop_y0 + (out_y1 - out_y0)

                output[:, :, out_y0:out_y1, out_x0:out_x1] = out_tile[:, :, crop_y0:crop_y1, crop_x0:crop_x1]

    out_np = (output.squeeze(0).permute(1, 2, 0).float().clamp(0, 1).cpu().numpy() * 255.0).round().astype(np.uint8)
    elapsed = time.time() - t0
    peak_vram_mb = torch.cuda.max_memory_allocated() / (1024 ** 2)

    del model, tensor, output
    torch.cuda.empty_cache()

    return {
        "image": Image.fromarray(out_np, "RGB"),
        "scale": scale,
        "elapsed_sec": round(elapsed, 2),
        "peak_vram_mb": round(peak_vram_mb, 1),
    }


def _download_weight_if_needed(variant: str, weights_dir: str) -> str:
    import requests
    fname, url = DEFAULT_WEIGHTS[variant]
    os.makedirs(weights_dir, exist_ok=True)
    dest = os.path.join(weights_dir, fname)
    if os.path.exists(dest) and os.path.getsize(dest) > 10_000_000:
        return dest
    print(f"[Benchmark] Downloading {fname} to {dest}...")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
    return dest


def _build_zoom_montage(
    arms: List[Dict[str, Any]],
    out_path: str,
    crop_px: int = 420,
) -> None:
    """Builds a 1:1 pixel-scale 420x420px (6x6 cell at 70px) comparison montage across benchmark arms."""
    if not arms:
        return
    # Two diagnostic crop zones on the 4900x4900 plate:
    # Zone 1: River bridge & cliff stairs approach (center-west)
    # Zone 2: Garrison interior courtyard / battlements (center-east)
    zones = [
        ("Zone 1: Bridge, River & Trail (6x6 cells @ 1:1 px)", (1350, 2240)),
        ("Zone 2: Garrison Wall, Gate & Courtyard (6x6 cells @ 1:1 px)", (2800, 2240)),
    ]

    pad = 16
    label_h = 46
    zone_header_h = 30
    cols = len(arms)
    total_w = pad + cols * (crop_px + pad)
    total_h = pad + len(zones) * (zone_header_h + label_h + crop_px + pad)

    canvas = Image.new("RGB", (total_w, total_h), (18, 20, 28))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    cur_y = pad
    for z_title, (cx, cy) in zones:
        draw.text((pad, cur_y + 4), z_title, fill=(212, 175, 55), font=font)
        cur_y += zone_header_h

        for idx, arm in enumerate(arms):
            x = pad + idx * (crop_px + pad)
            plate: Image.Image = arm["plate_4900"]
            x0 = max(0, min(plate.width - crop_px, cx))
            y0 = max(0, min(plate.height - crop_px, cy))
            patch = plate.crop((x0, y0, x0 + crop_px, y0 + crop_px))
            canvas.paste(patch, (x, cur_y + label_h))
            draw.rectangle([x, cur_y + label_h, x + crop_px - 1, cur_y + label_h + crop_px - 1], outline=(70, 76, 95), width=1)

            auto_mb = arm["webp_sizes"]["auto_bytes"] / (1024 * 1024)
            auto_q = arm["webp_sizes"]["auto_quality"]
            line1 = arm["label"]
            line2 = f"WebP q={auto_q}: {auto_mb:.2f} MB | {arm['cost_label']}"
            draw.text((x + 2, cur_y + 4), line1, fill=(240, 244, 248), font=font)
            draw.text((x + 2, cur_y + 22), line2, fill=(148, 163, 184), font=font)

        cur_y += label_h + crop_px + pad

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    canvas.save(out_path, format="PNG")
    print(f"[Benchmark] Saved 1:1 zoom comparison montage: {out_path}")


def main():
    parser = argparse.ArgumentParser(description="70x70 Battle Map Resolution & Local SR Benchmark")
    parser.add_argument("--output-dir", required=True, help="Scratch directory for raw/4900px PNGs and weights cache")
    parser.add_argument("--montage-out", required=True, help="Output PNG path for 1:1 zoom montage")
    parser.add_argument("--report-out", required=True, help="Output Markdown report path")
    parser.add_argument("--skip-sr", action="store_true", help="Skip local GPU SR arm")
    parser.add_argument("--sr-variant", default="x4plus", choices=["x4plus", "x2plus", "both"], help="Local SR weights to evaluate")
    args = parser.parse_args()

    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required to run the live 70x70 resolution benchmark.")

    os.makedirs(args.output_dir, exist_ok=True)

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    bp_img, scene_prompt, palette, stamps = _build_70x70_encounter_blueprint(1024)
    bp_data_url = _image_to_data_url(bp_img)
    sketch_bytes = preprocess_conditioning_sketch(bp_data_url, palette, stamps_data=stamps, grid_width=70, grid_height=70)
    compiled_prompt = compile_map_prompt(
        scene_prompt=scene_prompt,
        art_style="inked_watercolor",
        grid_width=70,
        grid_height=70,
        palette_tags=palette,
        stamps_data=stamps,
        multi_candidate=False,
        atmosphere="daylight",
        environment_type="outdoor",
        has_sketch=bool(sketch_bytes),
        sketch_bytes=sketch_bytes,
    )

    contents: List[Any] = []
    if sketch_bytes:
        contents.append(types.Part.from_bytes(data=sketch_bytes, mime_type="image/png"))
    contents.append(compiled_prompt)

    target_w, target_h = 4900, 4900
    arms: List[Dict[str, Any]] = []
    sr_notes: List[str] = []

    # Arm A (2K) and Arm B (4K)
    for arm_key, img_sz in [("Arm A: Native 2K + Lanczos", "2K"), ("Arm B: Native 4K + Lanczos", "4K")]:
        print(f"[Benchmark] Calling {PRIMARY_IMAGE_MODEL} at {img_sz} (thinking=MINIMAL)...")
        t0 = time.time()
        cfg = _build_image_gen_config(
            model_name=PRIMARY_IMAGE_MODEL,
            aspect_ratio=get_closest_aspect_ratio(70, 70),
            image_size=img_sz,
            thinking_level="MINIMAL",
            ratio_w=70,
            ratio_h=70,
        )
        resp = client.models.generate_content(model=PRIMARY_IMAGE_MODEL, contents=contents, config=cfg)
        gen_sec = round(time.time() - t0, 2)
        raw_img = _extract_image_from_response(resp)
        if raw_img is None:
            raise RuntimeError(f"Gemini returned no image for {img_sz}")

        raw_path = os.path.join(args.output_dir, f"raw_{img_sz}.png")
        raw_img.save(raw_path, format="PNG")
        cost = _compute_cost_breakdown(getattr(resp, "usage_metadata", None), img_sz)

        t_scale = time.time()
        cropped = _crop_to_target_aspect(raw_img, target_w, target_h)
        plate_4900 = cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)
        scale_sec = round(time.time() - t_scale, 2)
        plate_4900.save(os.path.join(args.output_dir, f"plate4900_{img_sz}.png"), format="PNG", optimize=False)

        webp_sizes = _measure_webp_sizes(plate_4900)
        arms.append({
            "label": arm_key,
            "native_size": raw_img.size,
            "raw_img": raw_img,
            "plate_4900": plate_4900,
            "gen_sec": gen_sec,
            "sr_sec": 0.0,
            "scale_sec": scale_sec,
            "peak_vram_mb": 0.0,
            "cost": cost,
            "cost_label": f"Live ${cost['standard_usd']:.3f} / Batch ${cost['batch_usd']:.3f}",
            "webp_sizes": webp_sizes,
        })
        print(f"[Benchmark] {arm_key}: native={raw_img.size}, gen={gen_sec}s, autoWebP={webp_sizes['auto_bytes']/1024/1024:.2f}MB (q={webp_sizes['auto_quality']}), live=${cost['standard_usd']:.4f}")

    # Arm C: Optional local GPU SR on Arm A's lossless 2K PNG
    if not args.skip_sr:
        variants = ["x4plus", "x2plus"] if args.sr_variant == "both" else [args.sr_variant]
        weights_dir = os.path.join(args.output_dir, "weights")
        arm_2k = arms[0]
        for v in variants:
            try:
                w_path = _download_weight_if_needed(v, weights_dir)
                sr_res = _run_spandrel_tiled_sr(arm_2k["raw_img"], w_path, tile_size=512, tile_pad=32)
                sr_img = sr_res["image"]
                t_down = time.time()
                sr_cropped = _crop_to_target_aspect(sr_img, target_w, target_h)
                sr_4900 = sr_cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)
                down_sec = round(time.time() - t_down, 2)
                sr_4900.save(os.path.join(args.output_dir, f"plate4900_2K_{v}.png"), format="PNG", optimize=False)
                webp_sizes = _measure_webp_sizes(sr_4900)
                arms.append({
                    "label": f"Arm C ({v}): 2K + {sr_res['scale']}x GPU SR",
                    "native_size": sr_img.size,
                    "plate_4900": sr_4900,
                    "gen_sec": arm_2k["gen_sec"],
                    "sr_sec": sr_res["elapsed_sec"],
                    "scale_sec": down_sec,
                    "peak_vram_mb": sr_res["peak_vram_mb"],
                    "cost": arm_2k["cost"],
                    "cost_label": arm_2k["cost_label"],
                    "webp_sizes": webp_sizes,
                })
                print(f"[Benchmark] Arm C ({v}): SR={sr_img.size} in {sr_res['elapsed_sec']}s (VRAM={sr_res['peak_vram_mb']}MB), autoWebP={webp_sizes['auto_bytes']/1024/1024:.2f}MB")
            except Exception as sr_err:
                note = f"Local GPU SR ({v}) skipped: {sr_err}"
                sr_notes.append(note)
                print(f"[Benchmark] {note}")

    _build_zoom_montage(arms, args.montage_out, crop_px=420)

    # Write concise markdown report
    lines = [
        "# 70×70 Battle Map Resolution Benchmark (4900×4900 px @ 70px/cell)",
        "",
        f"**Model:** `{PRIMARY_IMAGE_MODEL}` (`thinking_level=MINIMAL`, `aspect_ratio=1:1`, lossless PNG intermediate)",
        "",
        "## Metrics Comparison",
        "",
        "| Arm | Native / SR Size | API Time | SR Time | Peak VRAM | Live Cost (USD) | Batch Cost (USD) | WebP q=90 | WebP q=85 | WebP q=82 | Auto Budget (<=3.5 MB) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    for arm in arms:
        ws = arm["webp_sizes"]
        mb = lambda b: f"{b / (1024 * 1024):.2f} MB"
        vram_str = f"{arm['peak_vram_mb']:.0f} MB" if arm["peak_vram_mb"] > 0 else "—"
        sr_str = f"{arm['sr_sec']:.2f}s" if arm["sr_sec"] > 0 else "—"
        c = arm["cost"]
        lines.append(
            f"| {arm['label']} | `{arm['native_size'][0]}×{arm['native_size'][1]}` | {arm['gen_sec']:.2f}s | {sr_str} | {vram_str} | "
            f"${c['standard_usd']:.4f} | ${c['batch_usd']:.4f} | {mb(ws['q90_bytes'])} | {mb(ws['q85_bytes'])} | {mb(ws['q82_bytes'])} | "
            f"**{mb(ws['auto_bytes'])}** (q={ws['auto_quality']}) |"
        )

    lines.extend([
        "",
        "## Token Usage (Measured from `usage_metadata`)",
        "",
    ])
    for arm in arms[:2]:
        c = arm["cost"]
        lines.append(
            f"- **{arm['label']}:** prompt={c['prompt_tokens']} tok, candidates={c['candidates_tokens']} tok, thoughts={c['thoughts_tokens']} tok"
        )
    if sr_notes:
        lines.extend(["", "## Notes", ""] + [f"- {n}" for n in sr_notes])

    os.makedirs(os.path.dirname(os.path.abspath(args.report_out)), exist_ok=True)
    with open(args.report_out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"[Benchmark] Saved report to: {args.report_out}")


if __name__ == "__main__":
    main()
