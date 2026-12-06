# TTRPG GM Assistant

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE) [![itch.io](https://img.shields.io/badge/Windows%20Installer-itch.io-fa5c5c)](https://primulas.itch.io/ttrpg-gm-assistant)

An agentic, multi-persona AI tabletop campaign manager built with FastAPI, SQLite, and Google Gemini. Designed to assist Game Masters with narrative continuity, rules arbiter mechanics, stat block generation, prep boards, battle map synthesis, and character/creature visual art.

---

## The Three Specialized In-App Agents

* 📜 **The Loremaster**: Tracks campaign narrative continuity, player decisions, historical session logs, NPC relationship lore, and persistent world secrets.
* ⚔️ **The Smith**: Authoritative rules arbiter (grounded in 5e SRD 5.1/5.2, Pathfinder 2e Remaster ORC, and user-uploaded compendiums). Balances encounters, enforces Challenge Rating (CR) baselines, and generates clean VTT-formatted creature stat blocks in the Forge.
* 🎨 **The Artist**: Generates painterly character portraits, creature tokens, map objects, traps, and tactical AoE visual markers with automatic circular framing, Battle Map Builder (`BETA`), and cloud sync.

---

## System Prerequisites

1. **Operating System:** Windows 10/11, macOS, or Linux.
2. **Python:** Python 3.10, 3.11, or 3.12 ([Download from python.org](https://www.python.org/downloads/)).

> [!IMPORTANT]
> **Crucial Step for Windows Users:**
> On the very first screen of the Python installer, you **must check the box**:
> `☑ Add python.exe to PATH`
> If Python is installed without this checkbox, Windows will not recognize `python` commands.

3. **Gemini API Key:** A free API key from [Google AI Studio](https://aistudio.google.com/) (works for all text agents and campaign tools; visual image generation requires a billing-enabled key — see [Free vs. Paid Gemini API Keys](#1-setting-your-gemini-api-key) below).

---

## Quickstart (Zero-Terminal Setup)

You can launch and run the app through three straightforward methods:

### Method A: Windows 64-bit Installer on itch.io (Easiest — No Python Required)
1. Download the pre-packaged Windows 10/11 (64-bit) `.exe` installer (or update via the itch.io Desktop App) from [itch.io](https://primulas.itch.io/ttrpg-gm-assistant) *(or run free from source on Windows, macOS, or Linux via Method B/C below)*.
2. Run the user-scope installer (installs under `%LOCALAPPDATA%` with Start Menu / Desktop shortcuts).
3. Launch via the Start Menu shortcut or `GM_Assistant.bat` (use `Stop_GM_Assistant.bat` to stop the local server). Your database, uploads, installed plugins, and optional modules live safely in `%LOCALAPPDATA%\TTRPG-GM-Assistant`.

### Method B: Download Source ZIP (No Git Required — Manual Updates Only)
1. At the top of this GitHub repository page, click the green **`<> Code`** button and select **Download ZIP**.
2. Extract the downloaded `.zip` folder anywhere on your computer (e.g. your Desktop or Documents).
3. Open the extracted folder and double-click:
   * **Windows:** `start_app.bat`
   * **macOS / Linux:** Double-click `start_app.sh` (or run `./start_app.sh` from Terminal).
4. **That's it!** The launcher will automatically:
   * Create an isolated virtual environment (`.venv`).
   * Install all required lightweight dependencies (<15 seconds).
   * Initialize your local database and load the **Starter Campaign: The Whispering Ruins**.
   * Open your default browser automatically to `http://localhost:8000`.

> [!NOTE]
> Downloaded source ZIP folders do not include Git metadata (`.git`) and **will not auto-update** on launch. Use **Method C (`git clone`)** if you want automatic updates from `main`.

### Method C: Git Clone (Recommended for Auto-Updates & Developers)
```bash
git clone https://github.com/primulas/TTRPG-GM-Assistant.git
cd TTRPG-GM-Assistant
```
* **Windows:** Double-click `start_app.bat`
* **macOS / Linux:** Run `chmod +x start_app.sh && ./start_app.sh`
* Every launch via `start_app.bat` or `start_app.sh` automatically pulls the latest updates from `main` (`git pull --ff-only`) and syncs dependencies while keeping your local database, campaign saves, uploads, and OS Keyring keys intact.

---

## How to Stop the App

* **Method 1:** Simply close the black terminal / command window where the server is running.
* **Method 2 (Windows):** Double-click `stop_app.bat` in the project folder. It immediately finds and safely stops any running server instance on port 8000.

---

## First-Time Configuration

### 1. Setting Your Gemini API Key
1. Get a free API key from [Google AI Studio](https://aistudio.google.com/) (no credit card required).
2. Open the app in your browser at `http://localhost:8000`.
3. Click the **Campaign Memory & Settings** tab (or the prompt banner).
4. Paste your API key into the **Gemini API Key** field and click **Save**.
   * *On Windows, keys are encrypted directly in the Windows Credential Manager (DPAPI); on macOS/Linux, they are stored in the OS Keychain.*

#### Free Gemini API Key: What Works & What Doesn't

| Feature Area | Free Tier Key (No Card) | Billing-Enabled Key (Pay-As-You-Go) |
| :--- | :--- | :--- |
| **The Loremaster & The Smith** (chat, memory proposals, `lookup_rule`, encounter math, Forge stat blocks, prep boards, session recaps) | **Works 100% Free** (`gemini-3.5-flash`) | Works with higher rate limits |
| **Campaign Wizard & World Map** (AI roster/note extraction, reading uploaded world maps) | **Works 100% Free** (multimodal image input) | Works with higher rate limits |
| **The Artist — Text & Manual Tools** (`Draft Art Concepts`, manual image upload, circular VTT token cropping) | **Works 100% Free** | Works |
| **Local / Offline Features** (SQLite campaign data, manual Forge/Prep, ChromaDB rulebook search, PDF/JSON/Markdown character sheet import, local Whisper transcription, Ollama mode, drop-in local plugins) | **Works 100% Free** (no Gemini quota used) | Works |
| **Art Studio Visual Generation** (`3x3` Multipane image grids, `generate_creature_visual_options`, `illustrate_rulebook_section`, and **Battle Map Builder (BETA)**) | **Does NOT work** (Google restricts image output to billing-enabled projects) | **Works** (approx. `~$0.03–$0.05` per `3x3` grid, `~$0.03–$0.11` per map plate) |

* **How Cheap Is Pay-As-You-Go? (Typical Table Examples):** For a normal weekly campaign using `gemini-3.5-flash`, text chat, rules lookup, prep, and recaps cost only pennies per session. Adding occasional `3x3` character/monster token grids (`~$0.03–$0.05`) and a Battle Map plate (`~$0.03–$0.11`, or half off via Batch queue) typically totals **under `~$1–$2/month`**.
* **Rate Limits & Quotas:** Google dynamically manages Free Tier requests-per-minute (RPM), tokens-per-minute (TPM), and daily request caps per model and project — check your live limits anytime on the [Google AI Studio Rate Limit Dashboard](https://aistudio.google.com/rate-limit). Heavy multi-turn agent tool chains or bulk recap imports can hit temporary per-minute or daily (`429`) limits on a free key.
* **Privacy & Safe Budgeting:** On the Free Tier, prompts may be reviewed by Google to improve its models; Pay-As-You-Go billing removes training use, raises rate limits, and unlocks Art Studio & Battle Map image generation. To unlock visuals safely without risk of runaway bills, enable billing in [Google AI Studio](https://aistudio.google.com/) and set a **\$2–\$5 monthly budget alert** in the [Google Cloud Console](https://console.cloud.google.com/billing).

### 2. Exploring the Starter Campaign
Fresh installs automatically load **`Starter Campaign: The Whispering Ruins`**.
* Explore pre-configured Level 4 player characters (Kaelen, Lyra, Morgran).
* Review active Prep Board cards in the **Prep** view.
* Forge creature stat blocks in **The Forge** or draft combat encounters.
* Chat with **The Loremaster**, **The Smith**, or **The Artist** to test out directives and agent mechanics.

---

## In-App Issue & Bug Reporting

Encounter a bug or unexpected behavior while testing?
1. Click the **🐞 Report Bug / Feedback** button in the dashboard header.
2. The app automatically attaches a sanitized system diagnostic snapshot (OS platform, Python runtime, CPU cores, hardware acceleration mode, and recent server logs).
3. Enter a brief description and click **🚀 Submit Issue** — this files directly to [GitHub Issues](https://github.com/primulas/TTRPG-GM-Assistant/issues) via the privacy-sanitized bug-report proxy (or falls back to copying a formatted Markdown report to your clipboard if offline or if `BUG_REPORT_PROXY_URL=` is left blank in `backend/.env`).

---

<details>
<summary>🛠️ <strong>Advanced / Manual Installation (For Tech Collaborators)</strong></summary>

If you prefer to configure virtual environments manually in a terminal without using the automated `.bat` or `.sh` scripts:

1. **Clone the repo:**
   ```bash
   git clone https://github.com/primulas/TTRPG-GM-Assistant.git
   cd TTRPG-GM-Assistant
   ```

2. **Create and activate a virtual environment:**
   ```bash
   # Windows
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1

   # macOS / Linux
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. **Install dependencies:**
   ```bash
   pip install --upgrade pip
   pip install -r backend/requirements.txt
   ```

4. **Launch the FastAPI server:**
   *(Note: Server must always be started from the `backend/` working directory)*:
   ```bash
   cd backend
   python app.py
   ```

5. **Open:** `http://localhost:8000`

</details>

---

## Optional Features

### Audio Session Recaps (Whisper + FFmpeg)
The base installation is kept under 15 seconds by excluding heavy neural network weights. If you want on-device speech-to-text audio transcription (or CraigBot Discord `.zip` multi-track audio):
1. In the **Story / Recaps** section, open the audio upload modal.
2. Click **Install Audio Module**.
3. The app will configure `faster-whisper` and `imageio-ffmpeg` in the background (persisted into `%LOCALAPPDATA%\TTRPG-GM-Assistant\opt_packages` in portable/`.exe` builds so upgrades keep your install intact).
4. **Hardware Performance & Model Selection**:
   * *NVIDIA GPU (CUDA)*: Uses `large-v3` (~10–15 minutes for a 3-hour session).
   * *CPU Safe Mode*: Defaults to `small` (~500 MB download, overrideable via `WHISPER_MODEL`) and runs throttled to spare cores so your PC remains responsive.

### Cloud Asset Storage (Optional)
By default, all creature tokens and assets save locally to `backend/static/uploads/`. If you want to sync assets to Cloudflare R2, AWS S3, or MinIO for external VTT access (Foundry VTT, Roll20), configure your bucket credentials in **Campaign Memory & Settings -> Cloud Storage**.

---

## Updates, Backups & Opt-In Modules

* **Portable Windows Releases:** Pre-packaged ZIP releases bundle a pinned embeddable Python runtime and locked dependencies (`backend/requirements.lock`) with SHA-256 checksums (`SHA256SUMS.txt`). Because free community releases are unsigned, Windows Defender SmartScreen may show a prompt on first launch (*More info -> Run anyway*).
* **Separated User Data & Rotating Backups:** Portable builds store your SQLite DB, uploads, ChromaDB index, and campaign JSONs outside the app directory (`%LOCALAPPDATA%\TTRPG-GM-Assistant` on Windows) so updates never overwrite saves. Before running SQLite schema migrations on a version upgrade, the app saves a rotating backup (last 5 kept).
* **Remote Model Registry & Automatic Fallbacks:** Gemini text/image model IDs are managed centrally in `backend/data/models.json` (with 24-hour cached refresh and automatic fallback to secondary models if Google retires a model ID).
* **Opt-In / Manual Components (Excluded from Auto-Updates):**
  * **Whisper + FFmpeg Audio Recaps:** Opt-in on-demand download from *Story / Recaps*; cached outside core app binaries.
  * **Local LLM Mode (Ollama):** User-managed opt-in local runtime.
  * **Python Minor Version Upgrades:** Shipped only inside tested full portable releases, never live in-place swaps.

---

## Project Structure

```
TTRPG-GM-Assistant/
├── backend/
│   ├── app.py                   # FastAPI server entry point
│   ├── config.py                # Environment configuration & credential routing
│   ├── requirements.txt         # Core lightweight dependencies
│   ├── agents/                  # The Loremaster, The Smith, The Artist agent logic
│   ├── routes/                  # API endpoints (Chat, Ingest, Mechanics, Assets, Story)
│   ├── services/                # Prompt compiler, lore reconciliation, Keychain, Whisper
│   └── static/                  # Vanilla JS Single Page Application (HTML/CSS/JS)
├── Starter Campaign.json        # Bundled out-of-the-box sandbox campaign
├── start_app.bat                # Windows 1-click installer, updater, and launcher
├── stop_app.bat                 # Windows port 8000 shutdown utility
├── start_app.sh                 # macOS/Linux 1-click launcher
├── NOTICES.md                   # Third-party license notices & attributions
└── README.md                    # Project documentation & quickstart guide
```

---

## Open Rulesets & Attributions

Full license text and required notices live in [`NOTICES.md`](NOTICES.md).

* **Michael E. Shea / Sly Flourish** (with Teos Abadía and Scott Fitzgerald Gray): *Lazy GM's 5e Monster Builder Resource Document* and *Lazy GM's Resource Document* — [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
* **Wizards of the Coast**: System Reference Document 5.1 and 5.2 — [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
* **Paizo**: Pathfinder Second Edition (Remaster) core rules, conditions, actions, and *Player Core* spells in `backend/data/rules/pf2e_remaster_core.json` (185 entries) and `backend/data/rules/pf2e_remaster_spells.json` (324 spells) — [ORC License](https://paizo.com/orclicense).

This project may describe itself as "compatible with fifth edition" or "5e compatible". It is not affiliated with, endorsed, sponsored, or specifically approved by Wizards of the Coast LLC, Paizo Inc., or any other third-party tabletop publisher. Core ships strictly with open-licensed SRD 5.1/5.2 and PF2e Remaster (ORC) datasets plus local file uploads (`.pdf`, `.md`, `.docx`, `.json`), and does not connect to or scrape third-party accounts such as D&D Beyond.

---

## Drop-In Local Plugins

TTRPG GM Assistant supports optional local plugins installed either via **Settings & Directives → 🧩 Local Plugins (`+ Install Plugin (.zip)`)** or dropped manually into the persistent `plugins/` directory (`%LOCALAPPDATA%\TTRPG-GM-Assistant\plugins` in portable/installed builds, or `backend/plugins/` in source checkouts).

* All subdirectories under `backend/plugins/` are gitignored by default.
* See [`docs/PLUGIN_SDK.md`](docs/PLUGIN_SDK.md) and [`examples/sample_compendium_plugin/`](examples/sample_compendium_plugin/README.md) for the `register(context)` contract, FastAPI router mounting, agent tool/prompt injection, and UI `data-plugin-slot` mounting.
* Set `GM_ASSISTANT_DISABLE_PLUGINS=1` to boot strictly in core-only mode with all plugins disabled.
* Third-party plugins execute local code and remain the sole responsibility of their authors and users (including copyright and third-party Terms of Service compliance).

---

## Privacy & Support Boundaries

* **Local-First Privacy:** Campaigns, SQLite databases, uploaded documents/maps, audio recordings, and API keys remain local on your machine (using OS Keyring / Credential Manager for secrets). AI requests go directly from your PC to Google Gemini or your configured local Ollama server.
* **Paid Installer vs. Free Source:** Running from source via Python (`start_app.bat` / `start_app.sh`) is 100% free under MIT. Pre-packaged Windows 10/11 (64-bit) installers support ongoing development.
* **Support Scope:** Support covers core app and installer issues. It does not cover Google Cloud billing/quota configuration, local GPU driver setup, or untrusted third-party plugins.

---

## License & Supporting the Project

* **Application Source Code:** Licensed under the [MIT License](LICENSE).
* **Bundled Open Rules Datasets:** Licensed separately under CC BY 4.0 and the ORC License (see [`NOTICES.md`](NOTICES.md)).
* **Support Development:** If TTRPG GM Assistant saves you prep time at the table, you can grab the Windows 64-bit installer or leave a tip on [itch.io](https://primulas.itch.io/ttrpg-gm-assistant).
