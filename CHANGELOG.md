# Changelog

All notable user-facing changes to **TTRPG GM Assistant** are documented in this file.
This project adheres to [Semantic Versioning](https://semver.org/) and the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) convention.

---

## [1.0.0] - 2026-12-01 — Public Release: Tri-Agent TTRPG Workspace, Open Rules & Battle Map Studio

### Added
- **Tri-Agent Orchestration & 3-Tier Memory:** Dedicated workspaces for **The Loremaster** (story continuity, inline session recaps & editor, prep boards), **The Smith** (RAW/RAI rules lawyer, encounter math, Bestiary & VTT Stat Block Forge), and **The Artist** (3x3 portraits/tokens, spot art, Battle Map Builder `BETA`), backed by 3-tier telescoping memory with GM-approved proposals.
- **Bundled Open Rules & Local Compendiums:** Bundled SRD 5.1 and SRD 5.2 (CC BY 4.0), Pathfinder 2e Remaster core rules and *Player Core* spells (ORC License), and Sly Flourish Lazy GM CR/prep benchmarks (CC BY 4.0), alongside local Markdown, PDF, DOCX, and TXT rulebook uploads indexed in ChromaDB.
- **Character Sheet Importer & VTT Stat Blocks:** Import or update Party Characters from exported PDF, JSON (Pathbuilder 2e, Foundry VTT, generic), Markdown, DOCX, or TXT sheets with create/update preview, plus 3 VTT stat block presets (`Standard Markdown`, `AboveVTT` with dual-clipboard HTML+plain copy, and `Plain-Text FGU/Roll20`).
- **Battle Map Builder (`BETA`):** 7-step interactive canvas workspace featuring 5ft tactical grid guides, biome presets, custom stamps, Nano Banana 2.1 synthesis (`1K`/`2K`/`4K` + Lite fallback), Gemini Batch queue, Co-Pilot diff card, regional inpainting, plate rollback, and VTT WebP export.
- **Audio Recaps, Plugin SDK & Windows Packaging:** Opt-in Faster-Whisper + FFmpeg Craig `.zip` multi-track audio transcription with two-stage recap distillation, drop-in local Plugin SDK (`docs/PLUGIN_SDK.md` + Settings `.zip` installer), remote-refreshable Gemini model registry with automatic fallback, rotating pre-migration SQLite backups, and Inno Setup 6 Windows 64-bit packaging.

### Security
- **Native OS Keyring & Safe Isolation:** Encrypted API keys and cloud credentials via Windows DPAPI / macOS Keychain, masked secrets in campaign JSON saves, upload/zip-slip path-sanitization guards, and `GM_ASSISTANT_DISABLE_PLUGINS=1` core-only mode.
