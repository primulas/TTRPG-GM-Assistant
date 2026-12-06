import os
import io
import time
import base64
from typing import Optional, Tuple, Dict, Any
from PIL import Image, ImageFilter
import numpy as np

# Global pipeline cache (lazy-loaded on first call)
_sd_pipeline = None
_sd_img2img_pipeline = None
_sd_controlnet = None
_active_model_id = None

def get_control_image(conditioning_image: Image.Image, low_threshold: int = 100, high_threshold: int = 200) -> Image.Image:
    """
    Extracts structural edge maps from the sanitized blueprint sketch for ControlNet.
    Uses Canny edge detection to capture walls, room boundaries, and elevation contours.
    """
    import cv2
    image_np = np.array(conditioning_image.convert("RGB"))
    edges = cv2.Canny(image_np, low_threshold, high_threshold)
    edges = edges[:, :, None]
    edges = np.concatenate([edges, edges, edges], axis=2)
    return Image.fromarray(edges)

def load_local_sd_pipeline(
    model_id: str = "stabilityai/stable-diffusion-xl-base-1.0",
    controlnet_id: str = "diffusers/controlnet-canny-sdxl-1.0",
    device: str = "cuda"
):
    """
    Initializes Stable Diffusion XL with ControlNet, calibrated for 8GB VRAM cards (RTX 3070).
    Uses FP16, model CPU offload, and VAE tiling to guarantee zero CUDA Out-Of-Memory errors.
    """
    global _sd_pipeline, _sd_img2img_pipeline, _sd_controlnet, _active_model_id

    if _sd_pipeline is not None and _active_model_id == model_id:
        return _sd_pipeline, _sd_img2img_pipeline

    import torch
    from diffusers import (
        StableDiffusionXLControlNetPipeline,
        StableDiffusionXLControlNetImg2ImgPipeline,
        ControlNetModel,
        AutoencoderKL,
        DPMSolverMultistepScheduler
    )

    print(f"[LocalSDRunner] Loading ControlNet weights from '{controlnet_id}'...")
    controlnet = ControlNetModel.from_pretrained(
        controlnet_id,
        torch_dtype=torch.float16
    )

    print(f"[LocalSDRunner] Loading SDXL base weights from '{model_id}'...")
    pipeline = StableDiffusionXLControlNetPipeline.from_pretrained(
        model_id,
        controlnet=controlnet,
        torch_dtype=torch.float16,
        variant="fp16",
        use_safetensors=True
    )

    # Use fast DPM-Solver++ scheduler (20-25 steps is sufficient)
    pipeline.scheduler = DPMSolverMultistepScheduler.from_config(pipeline.scheduler.config, use_karras_sigmas=True)

    # 8GB VRAM Optimizations
    print("[LocalSDRunner] Applying 8GB VRAM optimizations (enable_sequential_cpu_offload, TF32, vae_tiling, vae_slicing)...")
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    pipeline.enable_sequential_cpu_offload()
    pipeline.enable_vae_tiling()
    pipeline.enable_vae_slicing()

    # Shared component img2img pipeline for color-guided conditioning
    img2img_pipeline = StableDiffusionXLControlNetImg2ImgPipeline(**pipeline.components)
    img2img_pipeline.scheduler = pipeline.scheduler
    img2img_pipeline.enable_sequential_cpu_offload()
    img2img_pipeline.enable_vae_tiling()
    img2img_pipeline.enable_vae_slicing()

    _sd_pipeline = pipeline
    _sd_img2img_pipeline = img2img_pipeline
    _sd_controlnet = controlnet
    _active_model_id = model_id

    print("[LocalSDRunner] Pipeline successfully initialized and ready!")
    return _sd_pipeline, _sd_img2img_pipeline

def generate_local_sd_plate(
    prompt: str,
    conditioning_image: Image.Image,
    grid_width: int = 32,
    grid_height: int = 32,
    negative_prompt: Optional[str] = None,
    seed: Optional[int] = None,
    steps: int = 25,
    guidance_scale: float = 7.0,
    controlnet_scale: float = 0.8,
    use_color_init: bool = False,
    init_strength: float = 0.82,
    blur_radius: float = 4.0,
    model_id: str = "stabilityai/stable-diffusion-xl-base-1.0",
    controlnet_id: str = "diffusers/controlnet-canny-sdxl-1.0"
) -> Dict[str, Any]:
    """
    Synthesizes a high-resolution tactical battle map plate conditioned on the blueprint mask.
    Supports:
      - txt2img + ControlNet: Pure structural edge synthesis from scratch.
      - img2img + ControlNet: Dual guidance locking in macro color zones (water/forest/sand) with structural edges.
    Returns:
        {
            'image': PIL.Image,
            'control_image': PIL.Image,
            'elapsed_sec': float,
            'peak_vram_mb': float,
            'seed': int
        }
    """
    import torch

    # Snap dimensions to multiples of 64 for diffusion UNet compatibility
    max_dim = 1024
    if grid_width >= grid_height:
        target_w = max_dim
        target_h = max(256, (int(max_dim * (grid_height / grid_width)) // 64) * 64)
    else:
        target_h = max_dim
        target_w = max(256, (int(max_dim * (grid_width / grid_height)) // 64) * 64)

    # Prepare Canny edge control image
    cond_resized = conditioning_image.convert("RGB").resize((target_w, target_h), Image.LANCZOS)
    control_img = get_control_image(cond_resized)

    # Load or retrieve cached pipelines
    txt_pipeline, img_pipeline = load_local_sd_pipeline(model_id=model_id, controlnet_id=controlnet_id)

    # Setup generator seed
    actual_seed = seed if seed is not None else int(time.time() * 1000) % (2**31)
    generator = torch.Generator(device="cpu").manual_seed(actual_seed)

    default_neg = (
        "grid lines, hex grid, text, labels, numbers, watermark, characters, miniatures, tokens, "
        "low quality, blurry, 3D perspective slant, isometric, tilted angle, cartoon, oversaturated"
    )
    neg_prompt = negative_prompt or default_neg

    # Reset CUDA memory stats
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    start_time = time.time()

    if use_color_init:
        # Soften color regions so sketch acts as an underpainting without harsh digital edges
        blurred_init = cond_resized.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        print(f"[LocalSDRunner] Synthesizing {target_w}x{target_h} plate with DUAL GUIDANCE (Canny + Color Init Strength: {init_strength}, Seed: {actual_seed}, Steps: {steps})...")
        result = img_pipeline(
            prompt=prompt,
            negative_prompt=neg_prompt,
            image=blurred_init,
            control_image=control_img,
            strength=init_strength,
            num_inference_steps=steps,
            guidance_scale=guidance_scale,
            controlnet_conditioning_scale=controlnet_scale,
            generator=generator
        )
    else:
        print(f"[LocalSDRunner] Synthesizing {target_w}x{target_h} plate with CANNY GUIDANCE ONLY (Seed: {actual_seed}, Steps: {steps})...")
        result = txt_pipeline(
            prompt=prompt,
            negative_prompt=neg_prompt,
            image=control_img,
            width=target_w,
            height=target_h,
            num_inference_steps=steps,
            guidance_scale=guidance_scale,
            controlnet_conditioning_scale=controlnet_scale,
            generator=generator
        )

    elapsed = time.time() - start_time
    peak_vram = (torch.cuda.max_memory_allocated() / (1024**2)) if torch.cuda.is_available() else 0.0

    output_img = result.images[0]
    print(f"[LocalSDRunner] Generation complete in {elapsed:.2f}s (Peak VRAM: {peak_vram:.1f} MB)!")

    return {
        "image": output_img,
        "control_image": control_img,
        "elapsed_sec": round(elapsed, 2),
        "peak_vram_mb": round(peak_vram, 1),
        "seed": actual_seed
    }
