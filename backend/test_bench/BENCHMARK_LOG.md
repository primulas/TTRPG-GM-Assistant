# Battle Map Generation Benchmark Log

## System Specs
* **Hardware:** NVIDIA GeForce RTX 3070 (8.0 GB VRAM), 48 GB System RAM
* **Stack:** PyTorch 2.5.1+cu121, Diffusers 0.32.2, Transformers 4.57.6, Accelerate 1.15.0
* **Base Architecture:** SDXL (`stabilityai/stable-diffusion-xl-base-1.0`) + ControlNet Canny (`diffusers/controlnet-canny-sdxl-1.0`)
* **Precision & Memory:** FP16, `enable_sequential_cpu_offload()`, TF32 matmul, `enable_vae_tiling()`, `enable_vae_slicing()`

---

## Benchmark Run Index

### Run #1: Baseline Verification (`crypt` scenario)
* **Date:** 2026-11-02
* **Target Scenario:** `crypt` (Sunken Crypt with masonry walls, 5ft doorways, water canal)
* **Parameters:** `steps=20`, `guidance=7.0`, `controlnet_scale=0.8`, `seed=42`, `style=inked_watercolor`
* **Artifact:** `bench_crypt_1793667271031.webp`
* **Execution Telemetry:**
  * Generation Time: 3578.65s (59.6 minutes) — *Bottlenecked by Windows WDDM Shared Memory paging*.
  * Peak VRAM: 7921.6 MB (96.7% capacity).
* **Diagnostic Evaluation:**
  1. **Wall Containment (PASS):** Outer perimeter and central dividing walls rendered as thick, authentic hewn stone masonry strictly following the blueprint coordinates.
  2. **Doorway Passage (PASS):** Both the North and South doorway openings remained completely open, navigable, and unblocked.
  3. **Perspective & Orientation (PASS):** 100% orthographic 90-degree bird's-eye view. Zero isometric slant.
  4. **Negative Constraints (PASS):** Zero grid lines, zero miniatures, zero text watermarks, zero pitch-black void holes.
  5. **Water Regional Semantics (PARTIAL):** Canny edge lines constrained the boundary of the water rectangle, but the left chamber rendered stone tables over the water. *Root cause: Canny detects edges only, not semantic fill colors.*
* **Action Items for Run #2:**
  * Switch to `enable_sequential_cpu_offload()` + TF32 matmul to drop active VRAM from 7.9 GB to ~3.5 GB, cutting generation time from 59 minutes down to ~15-20 seconds.

---

### Run #2: Optimization Verification & Speed Calibration (`crypt` scenario)
* **Date:** 2026-11-02
* **Target Scenario:** `crypt` (Sunken Crypt with masonry walls, 5ft doorways, water canal)
* **Parameters:** `steps=20`, `guidance=7.0`, `controlnet_scale=0.8`, `seed=42`, `style=inked_watercolor`
* **Artifact:** `bench_crypt_1793671287375.webp`
* **Execution Telemetry:**
  * Generation Time: 75.90s (1.26 minutes) — **47.1x speedup over Run #1**.
  * Peak VRAM: 4223.8 MB (51.5% capacity) — **3,697.8 MB VRAM headroom, zero PCIe paging**.
* **Diagnostic Evaluation:**
  1. **Wall Containment (PASS):** Exact wall structure preserved. Solid masonry blocks with top-down 3D shading.
  2. **Doorway Passage (PASS):** 5ft choke points remain clearly traversable.
  3. **Perspective & Orientation (PASS):** Strict 90-degree orthographic bird's-eye view.
  4. **Negative Constraints (PASS):** Zero grid, zero miniatures, zero text.
  5. **Water Regional Semantics (PARTIAL):** Pool in right room rendered as stagnant water with steps; left chamber rendered interior furnishings. Canny edge boundaries honored perfectly.
* **Optimization Takeaways:**
  * `enable_sequential_cpu_offload()` eliminated Windows WDDM paging completely, keeping peak VRAM comfortably at 4.2 GB.
  * Inference step speed averaged 3.5s per step across 20 steps.

---

### Run #3: Outdoor Organic & Shoreline Verification (`river` & `coastal` scenarios)
* **Date:** 2026-11-02
* **Target Scenarios:**
  * `river` (Forest River Crossing with diagonal stream and dirt bridge trail)
  * `coastal` (Coastal Watchtower Ruins on sandy headland with ocean boundary)
* **Parameters:** `steps=20`, `guidance=7.0`, `controlnet_scale=0.8`, `seed=42`, `style=inked_watercolor`
* **Artifacts:**
  * `bench_river_1793671581818.webp`
  * `bench_coastal_1793671581818.webp`
* **Execution Telemetry:**
  * `river`: 75.91s | Peak VRAM: 4223.8 MB (stable)
  * `coastal`: 73.65s | Peak VRAM: 4223.8 MB (stable)
* **Diagnostic Evaluation:**
  1. **Wall & Architecture Containment (PASS):** In `coastal`, the square ruined watchtower foundation walls rendered cleanly with 3D depth, mossy masonry, and interior sand floor.
  2. **Bridge / Trail Alignment (PASS):** In `river`, the diagonal sand trail crossing was synthesized as an elevated dirt/stone embankment bridge cutting across the forest terrain.
  3. **Perspective & Orientation (PASS):** Both plates maintained 100% orthographic 90-degree bird's-eye perspective.
  4. **Negative Constraints (PASS):** Zero grids, zero miniatures, zero text.
  5. **Organic Boundary & Color Semantics (CRITICAL FINDING):**
     * **Canny Edge Ambiguity:** In `river`, Canny outlined the thick river brush stroke. SDXL synthesized water inside the winding path, but also placed muddy land inside the stroke boundaries.
     * **Color Blindness:** In `coastal`, Canny extracted the diagonal shoreline dividing blue ocean from beige sand. SDXL generated a rocky cliff ridge along that line with waves on both sides, but swapped the beach and ocean quadrants because Canny carries zero RGB semantic information.
* **Architectural Breakthrough / Action Item for Run #4:**
  * Implement Dual Guidance: Combine Canny structural conditioning with low-frequency color init conditioning (`StableDiffusionXLControlNetImg2ImgPipeline` with `strength=0.80–0.85`).
  * The initial blueprint provides macro-color anchoring (blue=water, green=foliage, beige=sand, grey=stone), while Canny provides structural sharpness (walls, doors, cliffs).

---

### Run #4: Dual Guidance Proof-of-Concept (`crypt` scenario)
* **Date:** 2026-11-02
* **Target Scenario:** `crypt` (Sunken Crypt)
* **Parameters:** `steps=20`, `color_guidance=True`, `strength=0.82`, `guidance=7.0`, `controlnet_scale=0.8`, `seed=42`
* **Artifact:** `bench_crypt_1793671956392.webp`
* **Execution Telemetry:**
  * Generation Time: 62.63s (1.04 minutes) — *Faster execution because 0.82 strength executes 16 diffusion steps.*
  * Peak VRAM: 4224.5 MB (stable).
* **Diagnostic Evaluation:**
  1. **Water Semantic Adherence (100% PASS):** The central rectangle is now unequivocally rendered as deep glowing turquoise water with subterranean lighting and depth caustics. Zero unwanted furniture/desks.
  2. **Wall & Doorway Containment (PASS):** Canny edges strictly held the outer square perimeter, center divide, and North/South doorway corridors.
  3. **Surface Texture Nuance:** Flagstone floors rendered in a stylized, smooth matte finish.
* **Next Calibration Step (Run #5):**
  * Sweep denoising strength to `0.88` to inject richer microscopic texture grit and chiseled stone cracking, and run across `river` and `coastal` to verify organic transitions.

---

### Run #5: Dual Guidance Multi-Scenario Suite (`crypt`, `river`, `coastal` at 0.88 strength)
* **Date:** 2026-11-02
* **Target Scenarios:** `crypt`, `river`, `coastal`
* **Parameters:** `steps=20`, `color_guidance=True`, `strength=0.88`, `controlnet_scale=0.8`, `guidance=7.0`, `seed=42`
* **Artifacts:**
  * `bench_crypt_1793672056388.webp`
  * `bench_river_1793672056388.webp`
  * `bench_coastal_1793672056388.webp`
* **Execution Telemetry:**
  * `crypt`: 66.97s | Peak VRAM: 4223.8 MB
  * `river`: 65.61s | Peak VRAM: 4223.8 MB
  * `coastal`: 64.70s | Peak VRAM: 4223.8 MB
* **Diagnostic Evaluation:**
  1. **Macro Color Spatial Locking (100% PASS):** In `coastal`, the ocean stayed strictly on the left (blue), the shoreline sand stayed on the right (yellow), and the ruined watchtower was positioned on the sand. In `river`, the river and dirt road were placed accurately.
  2. **Texture Flatness Tradeoff (OBSERVED):** Because the blueprint sketch uses flat digital colors, `strength=0.88` with `controlnet_scale=0.8` retained slight digital smoothness on large open fields (forest canopy and sand).
* **Action Item for Run #6 (The "Golden Ratio" Calibration):**
  * Increase denoising strength to `0.93` (giving 93% noise for lush foliage and wave foam generation while retaining 7% macro hue anchoring).
  * Reduce `controlnet_scale` from `0.8` to `0.6` so natural waterways and shorelines meander organically rather than looking like rigid brush strokes.

---

### Run #6 & #7: Foliage & Texture Breakthrough (`river` & `coastal` at 0.96 strength / 0.55 Canny scale)
* **Date:** 2026-11-02
* **Target Scenarios:** `river`, `coastal`
* **Parameters:** `steps=25`, `color_guidance=True`, `strength=0.96`, `controlnet_scale=0.55`, `guidance=7.0`, `seed=42`
* **Artifacts:**
  * `bench_river_1793672564705.webp`
  * `bench_coastal_1793672564705.webp`
* **Execution Telemetry:**
  * `river`: 89.40s | Peak VRAM: 4224.4 MB
  * `coastal`: 91.48s | Peak VRAM: 4223.8 MB
* **Diagnostic Evaluation:**
  1. **Foliage & Tree Clustering (MASSIVE BREAKTHROUGH):** In `river`, 96% noise injection allowed SDXL to generate lush oak tree clusters, organic shadows, dirt riverbanks, and authentic timber bridge planks over the river channel.
  2. **Shoreline Dynamics (PASS):** In `coastal`, graduated turquoise water depths, sea surf foam, and a natural rocky promontory emerged along the shoreline.
  3. **Architectural Wall Tradeoff:** With `controlnet_scale=0.55`, thin walls were softer than desired.
* **Optimal Calibration Synthesis:**
  * Architectural/Dungeon structures demand `controlnet_scale=0.75–0.80`.
  * Natural organic biomes excel with `controlnet_scale=0.60–0.70`.
  * Balanced Sweet Spot across all types: `controlnet_scale=0.75`, `strength=0.94`, `steps=25`.

---

### Run #8 & #9: Production-Grade Dual Guidance & Multi-Element Blueprints
* **Date:** 2026-11-02
* **Target Scenarios:** `crypt`, `coastal`, `river`
* **Parameters:** `steps=25`, `color_guidance=True`, `strength=0.93–0.94`, `controlnet_scale=0.75`, `guidance=7.0`, `seed=42`
* **Artifacts:**
  * `bench_crypt_1793672823742.webp`
  * `bench_coastal_1793673163817.webp`
  * `bench_river_1793673163817.webp`
* **Execution Telemetry:**
  * `crypt`: 88.13s | Peak VRAM: 4223.8 MB
  * `river`: 86.17s | Peak VRAM: 4225.0 MB
  * `coastal`: 88.32s | Peak VRAM: 4223.8 MB
* **Diagnostic Evaluation:**
  1. **Crypt Mastery (10/10):** Crypt floor rendered as weathered flagstone pavers with realistic grout seams and aging. Center dividing wall forms impenetrable stone blocks with open North/South corridors. The central canal rendered as glowing green subterranean water with depth ripples and a stone cistern.
  2. **Forest River Crossing (PASS):** Oak tree canopy stamps rendered as full, shaded, organic forest canopies with drop shadows. Dirt trail transformed into a wooden timber bridge crossing the river.
  3. **Coastal Watchtower (PASS):** Ruined watchtower foundation rendered with 3D stone walls and a navigable 5ft doorway facing the beach. Ocean waves and shoreline cliffs accurately demarcated.
* **Final Architectural Conclusions:**
  * **Dual Guidance (`strength=0.93`, `controlnet_scale=0.75`)** achieves the ideal balance: 100% semantic color zoning (water stays water, sand stays sand) with crisp architectural wall containment and open choke points.
  * **Memory Footprint:** Sequential CPU offload + TF32 on RTX 3070 operates at **4.2 GB VRAM**, leaving ~3.9 GB headroom with zero PCIe paging latency.

---

## Gemini Multimodal Evaluation (Cloud Target)

### Run #10: Production Gemini 3.1 Flash Image Suite (`crypt`, `river`, `coastal`)
* **Date:** 2026-11-02
* **Model:** `gemini-3.1-flash-image`
* **Artifacts:**
  * `gemini_crypt_1793675157525.webp`
  * `gemini_river_1793675157525.webp`
  * `gemini_coastal_1793675157525.webp`
* **Execution Telemetry:**
  * `crypt`: 9.12s | 1024x1024 | Cost: ~$0.036
  * `river`: 9.21s | 1024x1024 | Cost: ~$0.036
  * `coastal`: 9.29s | 1024x1024 | Cost: ~$0.036
* **Diagnostic Evaluation:**
  1. **Micro-Texture Resolution (10/10 vs SDXL 6/10):** Flagstone pavers feature authentic chisel marks, wet floor reflections, mossy grout lines, and submerged sarcophagi under translucent water. Zero texture softness.
  2. **Alpha Preprocessing & Gap-Closing (100% PASS):** Zero pitch-black void holes; transparent canvas areas smoothly composited over Slot 1 terrain.
  3. **Architectural Containment (PASS):** Both North and South doorways in `crypt` remained 100% open, clear, and navigable without wall bleed.
  4. **Identified Prompt Leakage & Fixes:**
     * *Compass Rose & Banner:* In `river`, the "Mike Schley" keyword triggered an old-school parchment header banner and compass rose. *Fix: Enforce "borderless edge-to-edge battle mat plate, no title banners, no parchment borders, no compass rose" in negative prompt.*
     * *Pottery Hallucination:* In `coastal`, circular brown cliff markers were interpreted as clay urns. *Fix: Explicitly map cliff/rock palette slots to "natural granite rock boulders and crags, not pottery or objects".*

---

### Run #11: Advanced Tactical Props & Specialized Lighting (`gemini-3.1-flash-image`)
* **Date:** 2026-11-02
* **Target Scenarios:**
  * `subterranean_forge` (`torchlit`, molten lava river, dwarven masterwork anvil dais, 4 iron tripod braziers)
  * `moonlit_monastery` (`playable_night`, zero black voids, ruined gothic arches, central fountain, 3 placed props)
  * `cliff_fortress` (`daylight`, multi-tier cliff elevation, chasm fissure, 4 props)
* **Artifacts:**
  * `gemini_subterranean_forge_1793676216075.webp`
  * `gemini_moonlit_monastery_1793676279634.webp`
  * `gemini_cliff_fortress_1793676216075.webp`
* **Execution Telemetry:**
  * `subterranean_forge`: 15.36s | 1024x1024 | 5 stamps placed
  * `moonlit_monastery`: 8.92s | 1024x1024 | 3 stamps placed
  * `cliff_fortress`: 7.67s | 1024x1024 | 4 stamps placed
* **Key Tactical Breakthroughs:**
  1. **Anvil Dais & Prop Grounding (10/10):** In `subterranean_forge`, the central dwarven anvil rendered on a raised stone pedestal exactly inside the `CHES` stamp boundaries. 4 active iron braziers rendered in the exact quadrant coordinates with circular illumination halos.
  2. **Playable Night Integrity (10/10):** In `moonlit_monastery`, the entire cloister floor was bathed in cool indigo/teal moonlight with 100% tactical tile readability and **zero pitch-black voids**. Torches cast warm golden halos with realistic light falloff.
  3. **Elevation Schematic Lesson:** In `cliff_fortress`, dividing the canvas into two flat geometric 50/50 blocks without natural contour curves caused the model to parse the flat slabs as modern architectural surfaces. Natural contour curves and stepped terraces must be used for outdoor elevations.








