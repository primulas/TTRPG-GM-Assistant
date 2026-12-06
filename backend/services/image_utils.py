"""Shared image processing helpers used by core rulebook illustration and optional plugins."""

import io
import os
from typing import Any, Dict, Optional

from PIL import Image, ImageFilter


def process_and_save_image(
    raw_bytes: bytes,
    role: str,
    dest_dir: str,
    asset_hash: str,
) -> Optional[Dict[str, Any]]:
    """
    Decode raw image bytes, downscale, composite transparent cutouts with a soft drop shadow,
    and save as a progressive JPEG so Chromium embeds compact DCT streams in PDFs.
    """
    if not raw_bytes:
        return None

    os.makedirs(dest_dir, exist_ok=True)
    local_filepath = os.path.join(dest_dir, f"art_{asset_hash}.jpg")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as pil_im:
            rgba = pil_im.convert("RGBA")
            max_w = 1100 if role == "splash" else 650
            max_h = 1400 if role == "splash" else 1100

            if rgba.width > max_w or rgba.height > max_h:
                scale = min(max_w / max(rgba.width, 1), max_h / max(rgba.height, 1))
                new_w = max(1, int(rgba.width * scale))
                new_h = max(1, int(rgba.height * scale))
                rgba = rgba.resize((new_w, new_h), Image.Resampling.LANCZOS)

            min_alpha = rgba.getchannel("A").getextrema()[0]
            if min_alpha < 250:
                pad = 10
                canvas_w = rgba.width + pad * 2
                canvas_h = rgba.height + pad * 2
                bg = Image.new("RGBA", (canvas_w, canvas_h), (255, 255, 255, 255))
                alpha = rgba.getchannel("A")
                shadow = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                shadow_layer = Image.new("RGBA", rgba.size, (30, 20, 10, 45))
                shadow.paste(shadow_layer, (pad, pad + 3), mask=alpha)
                shadow = shadow.filter(ImageFilter.GaussianBlur(radius=4))
                bg = Image.alpha_composite(bg, shadow)
                bg.paste(rgba, (pad, pad), mask=alpha)
                rgb = bg.convert("RGB")
            else:
                rgb = rgba.convert("RGB")

            rgb.save(local_filepath, "JPEG", quality=78, optimize=True, progressive=True)
            if not os.path.exists(local_filepath) or os.path.getsize(local_filepath) == 0:
                return None

            return {
                "local_path": local_filepath,
                "width": rgb.width,
                "height": rgb.height,
                "file_size_bytes": os.path.getsize(local_filepath),
            }
    except Exception as e:
        print(f"[ImageUtils] Image processing failed for {asset_hash}: {e}")
        if os.path.exists(local_filepath):
            try:
                os.remove(local_filepath)
            except Exception:
                pass
        return None
