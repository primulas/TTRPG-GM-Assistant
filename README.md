# TTRPG GM Assistant

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE) [![itch.io](https://img.shields.io/badge/Windows%20Installer-itch.io-fa5c5c)](https://primulas.itch.io/ttrpg-gm-assistant)

**Prep your next tabletop session in 15 minutes — with zero monthly subscriptions and zero cloud lock-in.**

TTRPG GM Assistant is a local-first campaign prep studio that runs on your own PC and turns messy session notes, 3-hour Discord audio recordings, and rough encounter ideas into clean session recaps, CR-accurate 5e/PF2e monsters, circular VTT tokens, and battle maps.

Preloaded with **5e (`2014` SRD 5.1 & `2024` SRD 5.2)** and **Pathfinder 2e Remaster (`ORC`)**, or bring your own custom tabletop system via local PDF and Markdown rulebook uploads. Campaigns start **100% offline**—attach your own Google Gemini key only if you want AI prep or art (start free to test, or pay Google `~$1–$2/month` directly with higher limits and zero prompt training).

---

## What It Saves You Time On

* **3-Hour Discord Audio → Clean Session Recaps (100% Local):** Drop in a recording or multi-track CraigBot Discord `.zip` to transcribe on your own GPU or CPU via optional on-device Whisper. Review AI-drafted lore proposals and approve changes before anything touches your campaign canon.
* **CR-Accurate Monsters + Matching VTT Tokens in Seconds:** Forge combat-balanced custom monsters grounded in Sly Flourish's Lazy GM monster math, 5e SRD 5.1/5.2, or Pathfinder 2e Remaster threat baselines — paired with 3×3 circular VTT tokens/portraits (`~$0.03–$0.05` per 9-image sheet) and one-click VTT / AboveVTT export.
* **Prep Boards, Grounded Rules Lookup & Campaign Binder:** Track NPCs, locations, party character sheets (local JSON/Markdown import), Prep Board cards linked straight to your Bestiary, an interactive World Map, and searchable compendiums in one offline-ready workspace.
* **Sketch-to-Map Battle Map Builder (`BETA`) & Optional VTT Cloud Sync:** Turn rough tactical sketches into usable map plates (`~$0.03–$0.11` per map) and optionally sync tokens and maps straight to Cloudflare R2, AWS S3, or MinIO for Foundry VTT or Roll20.

---

## Quickstart — Choose Your Setup

### Option 1: 1-Click Windows 64-bit Installer on itch.io (Easiest — No Python Required)
1. Download the Windows 10/11 (64-bit) `.exe` installer from [itch.io](https://primulas.itch.io/ttrpg-gm-assistant) *(or update via the itch.io Desktop App)*. Every release includes `SHA256SUMS.txt` and a VirusTotal scan link on the itch.io page.
2. Run the user-scope installer (installs cleanly under `%LOCALAPPDATA%` with Start Menu and Desktop shortcuts).
   * *Note on Windows Defender SmartScreen:* Because indie releases are currently unsigned, Windows may show *"Windows protected your PC"* on first launch — click **More info → Run anyway** (or inspect/run the free MIT source below).
3. Launch from your Start Menu or Desktop shortcut (or `GM_Assistant.bat`). Your campaign database, uploads, installed plugins, and optional audio module live safely in `%LOCALAPPDATA%\TTRPG-GM-Assistant` so updates never overwrite your saves.
4. Use the **⏻ Quit** button in the top-right header (or `Stop_GM_Assistant.bat`) to shut down the local server cleanly.

> *Running from source via Python (Option 2) is 100% free under MIT. Purchasing the pre-packaged Windows installer on itch.io supports ongoing development.*

### Option 2: Run 100% Free From Source (Windows, macOS, Linux — Requires Python)

**Prerequisites for Source Installs:**
* **Operating System:** Windows 10/11, macOS, or Linux.
* **Python:** Python 3.10, 3.11, or 3.12 ([Download from python.org](https://www.python.org/downloads/)).

> [!IMPORTANT]
> **Crucial Step for Windows Source Users:**
> On the very first screen of the Python installer, you **must check the box**:
> `☑ Add python.exe to PATH`
> If Python is installed without this checkbox, Windows will not recognize `python` commands.

#### Method A: Git Clone (Recommended — Automatic Updates)
```bash
git clone https://github.com/primulas/TTRPG-GM-Assistant.git
cd TTRPG-GM-Assistant
```
* **Windows:** Double-click `start_app.bat`
* **macOS / Linux:** Run `chmod +x start_app.sh && ./start_app.sh`
* Every launch via `start_app.bat` or `start_app.sh` automatically creates/syncs an isolated `.venv` (<15 seconds on first run), pulls the latest updates from `main` (`git pull --ff-only`), loads **Starter Campaign: The Whispering Ruins**, and opens `http://localhost:8000` while keeping your local database, campaign saves, uploads, and OS Keyring keys intact.

#### Method B: Download Source ZIP (No Git Required — Manual Updates Only)
1. Click the green **`<> Code`** button at the top of this GitHub repository and select **Download ZIP**.
2. Extract the folder anywhere on your computer (e.g., Desktop or Documents).
3. Double-click **`start_app.bat`** (Windows) or **`start_app.sh`** (macOS / Linux; or run `./start_app.sh` in Terminal).

> [!NOTE]
> Downloaded source ZIP folders do not include Git metadata (`.git`) and **will not auto-update** on launch. Use **Git Clone** if you want automatic updates from `main`.

### How to Stop the App
* **Recommended:** Click **⏻ Quit** in the top-right header inside the app to cleanly flush active writes and shut down the server.
* **Terminal Window:** Close the command/terminal window where the server is running.
* **Windows Shutdown Script:** Double-click `stop_app.bat` (or `Stop_GM_Assistant.bat` in installed/portable builds) to stop any running server instance on ports `8000–8020`.

<details>
<summary>🛠️ <strong>Advanced / Manual Terminal Installation (For Tech Collaborators)</strong></summary>

If you prefer to configure virtual environments manually in a terminal without using `start_app.bat` or `start_app.sh`:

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

4. **Launch the server:**
   *(Note: Server must always be started from the `backend/` working directory)*:
   ```bash
   cd backend
   python app.py
   ```

5. **Open:** `http://localhost:8000`

</details>

---

## Zero Subscriptions: Offline Mode vs. Optional Gemini API Key

Your campaigns live on your own hard drive and start cleanly **Offline**—local rules lookup, saved campaign lore search, manual Forge/Prep, PDF/JSON/Markdown character sheet imports, and local Whisper audio transcription work with no API key at all.

When you want AI prep, recaps, or art, attach your own Google Gemini key in 30 seconds:
1. Create a free API key at [Google AI Studio](https://aistudio.google.com/apikey) *(no credit card required)*.
2. In the app, open **Campaign Memory & Settings → Settings & Directives → Gemini API Status**.
3. Give your key a profile label (e.g., `Free Tier` or `Paid Art Key`), paste the key, and click **Save & Attach**.
   * *Keys are encrypted locally in Windows Credential Manager (DPAPI) or macOS/Linux OS Keychain. New campaigns never auto-attach keys — you choose which saved profile each campaign uses.*

#### Free Gemini API Key: Offline vs. Free Tier vs. Pay-As-You-Go

| Feature Area | Offline / Local (Free Forever) | Free Tier Gemini Key (No Card) | Pay-As-You-Go Key (`~$1–$2/mo`) |
| :--- | :--- | :--- | :--- |
| **Campaign Binder, Manual Forge & Prep** (SQLite campaign data, Prep Boards, manual stat blocks, circular VTT token cropping from uploaded art, PDF/JSON/Markdown PC import) | **Works 100% Free** | Works | Works |
| **Local Rules Search & Whisper Audio** (SRD 5.1/5.2, PF2e Remaster ORC, uploaded rulebooks, local Whisper transcription) | **Works 100% Free** | Works | Works |
| **The Loremaster & The Smith AI** (chat, memory proposals, `lookup_rule`, encounter math, AI Forge stat blocks, AI session recaps) | Offline | **Works Free** (`gemini-3.5-flash`) | Works with higher rate limits |
| **Campaign Wizard & World Map AI** (AI roster/note extraction, reading uploaded world maps) | Manual entry | **Works Free** (multimodal input) | Works with higher rate limits |
| **Art Studio Visual Generation** (`3x3` Multipane image grids, `generate_creature_visual_options`, `illustrate_rulebook_section`, **Battle Map Builder (BETA)**) | Manual upload only (`Draft Art Concepts` works free with a key) | **Does NOT work** *(Google restricts image output to billing-enabled projects)* | **Works** (`~$0.03–$0.05` per `3x3` grid, `~$0.03–$0.11` per map plate) |

* **How Cheap Is Pay-As-You-Go?** For a typical weekly campaign using `gemini-3.5-flash`, text chat, rules lookup, prep, and recaps cost only pennies per session. Adding occasional `3x3` monster/NPC token grids (`~$0.03–$0.05`) and a Battle Map plate (`~$0.03–$0.11`, or half off via Batch queue) typically totals **under `~$1–$2/month`**.
* **Rate Limits & Privacy:** Google dynamically caps Free Tier requests-per-minute (RPM), tokens-per-minute (TPM), and daily requests — check live limits on the [Google AI Studio Rate Limit Dashboard](https://aistudio.google.com/rate-limit). Heavy multi-turn agent chains or bulk recap imports can hit temporary `429` limits on a free key, and Google may review Free Tier prompts to improve its models. Enabling Pay-As-You-Go in [Google AI Studio](https://aistudio.google.com/) removes prompt training, raises rate limits, and unlocks Art Studio & Battle Map image generation. Set a **\$2–\$5 monthly budget alert** in the [Google Cloud Console](https://console.cloud.google.com/billing) to cap costs safely.

---

## Try It Right Away: Starter Campaign

Fresh installs automatically load **`Starter Campaign: The Whispering Ruins`**, a ready-to-explore Level 4 sandbox:
* **Pre-Built Party & NPCs:** Level 4 player characters (`Kaelen Dawnstrider`, `Lyra Nightbreeze`, `Morgran Ironbreaker`) alongside starred and unstarred NPCs/arcs (`Fennick Copperwhistle`, `Warden Bramwell`, `Observatory Moss Gargoyle`, `Mistwood Alpha Wolf`).
* **Linked Prep & Bestiary:** Inspect active **Prep** board cards linked straight to Bestiary stat blocks.
* **Forge & Art Studio:** Generate custom CR-accurate creature stat blocks in **The Forge** and pair matching circular VTT tokens with **The Artist**.
* **World & Battle Maps:** Open the interactive **World Map** and pre-loaded **Battle Map Builder (`BETA`)** scene, or chat with any co-GM desk to test ruleset isolation and campaign recall.

---

## Meet Your Three Co-GM Desks

* 📜 **The Loremaster**: Tracks campaign narrative continuity, historical session logs, NPC dossiers, Prep Boards, and automated session recaps — staging lore updates for your approval before changing canon.
* ⚔️ **The Smith**: Strict single-system rules arbiter (`5e 2024 SRD 5.2`, `5e 2014 SRD 5.1`, `Pathfinder 2e Remaster`, or custom uploaded compendiums), encounter threat calculator, and rapid Forge generator producing CR-accurate custom monsters with clean VTT / AboveVTT export.
* 🎨 **The Artist**: Generates 3×3 creature tokens, character portraits, map props, traps, and tactical AoE markers with automatic circular VTT framing, plus **Battle Map Builder (`BETA`)** sketch-to-map synthesis and optional S3/R2 cloud sync.

---

## Optional Modules & Power-User Features

### On-Device Audio Session Recaps (Whisper + FFmpeg)
The core install stays under 15 seconds by excluding heavy neural network weights until you want them. To transcribe local recordings or CraigBot Discord `.zip` multi-track audio:
1. In **Story / Recaps**, open the audio upload modal and click **Install Audio Module**.
2. The app installs `faster-whisper` and `imageio-ffmpeg` into `%LOCALAPPDATA%\TTRPG-GM-Assistant\opt_packages` (in portable/`.exe` builds) so future app updates keep your install intact.
3. **Hardware Performance & Model Selection:**
   * *NVIDIA GPU (CUDA):* Uses `large-v3` (~10–15 minutes for a 3-hour session).
   * *CPU Safe Mode:* Defaults to `small` (~500 MB download, overrideable via `WHISPER_MODEL`) and throttles worker threads so your PC stays responsive.

### Cloud Asset Storage (Foundry VTT / Roll20 Sync)
By default, creature tokens and assets save locally to `backend/static/uploads/`. To sync assets to Cloudflare R2, AWS S3, or MinIO for external VTT use, configure your bucket credentials in **Campaign Memory & Settings → Settings & Directives → ☁️ Cloud Storage & AboveVTT Integration**.

### In-App Issue & Bug Reporting
1. Click **🐞 Report Bug / Feedback** in the dashboard header.
2. The app attaches a sanitized diagnostic snapshot (OS platform, Python runtime, CPU cores, hardware acceleration mode, and recent server logs).
3. Enter a brief description and click **🚀 Submit Issue** to file directly to [GitHub Issues](https://github.com/primulas/TTRPG-GM-Assistant/issues) via the privacy-sanitized proxy (or copy a formatted Markdown report to your clipboard if offline or if `BUG_REPORT_PROXY_URL=` is blank in `backend/.env`).

### Drop-In Local Plugins
Install optional local plugins via **Settings & Directives → 🧩 Local Plugins (`+ Install Plugin (.zip)`)** or drop them into `%LOCALAPPDATA%\TTRPG-GM-Assistant\plugins` (portable/installed builds) or `backend/plugins/` (source checkouts; gitignored by default).
* See [`docs/PLUGIN_SDK.md`](docs/PLUGIN_SDK.md) and [`examples/sample_compendium_plugin/`](examples/sample_compendium_plugin/README.md) for the `register(context)` contract, FastAPI router mounting, agent tool/prompt injection, and UI `data-plugin-slot` mounting.
* Set `GM_ASSISTANT_DISABLE_PLUGINS=1` to boot strictly in core-only mode with all plugins disabled.
* Third-party plugins execute local code and remain the sole responsibility of their authors and users (including copyright and third-party Terms of Service compliance).

---

## Technical Architecture, Updates & Backups

* **Stack:** Python FastAPI backend, SQLite local database, ChromaDB semantic rule/lore indexing, Vanilla JS/HTML/CSS single-page app, OS Keyring/DPAPI secret storage, and `google-genai` SDK.
* **Windows Installer & Portable Releases:** Pre-packaged Windows builds bundle a pinned embeddable Python runtime and locked dependencies (`backend/requirements.lock`) with SHA-256 checksums (`SHA256SUMS.txt`).
* **Separated User Data & Rotating Backups:** Installed/portable builds store your SQLite DB, uploads, ChromaDB index, and campaign JSONs outside the app folder (`%LOCALAPPDATA%\TTRPG-GM-Assistant` on Windows) so updates never overwrite saves. Before running SQLite schema migrations on a version upgrade, the app writes a rotating backup (last 5 kept).
* **Remote Model Registry & Fallbacks:** Gemini text/image model IDs are managed in `backend/data/models.json` (with 24-hour cached refresh and automatic fallback if Google retires a model ID).
* **Opt-In / Manual Components (Excluded from Auto-Updates):** Whisper + FFmpeg audio packages are cached outside core app binaries; Python minor version upgrades ship only inside tested portable/installer releases.

### Project Structure

```
TTRPG-GM-Assistant/
├── backend/
│   ├── app.py                   # FastAPI server entry point
│   ├── config.py                # Environment configuration & credential routing
│   ├── requirements.txt         # Core lightweight dependencies
│   ├── agents/                  # The Loremaster, The Smith, The Artist agent logic
│   ├── db/                      # SQLAlchemy models & SQLite session/backup setup
│   ├── routes/                  # API endpoints (Chat, Campaigns, Ingest, Mechanics, Assets)
│   ├── schemas/                 # Pydantic request/response & VTT import schemas
│   ├── services/                # Prompt compiler, ChromaDB RAG, Keychain, Whisper, S3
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

## Privacy & Support Boundaries

* **Local-First Privacy:** Campaigns, SQLite databases, uploaded documents/maps, audio recordings, and API keys remain local on your machine (using OS Keyring / Credential Manager for secrets). AI requests go directly from your PC to Google Gemini.
* **Paid Installer vs. Free Source:** Running from source via Python (`start_app.bat` / `start_app.sh`) is 100% free under MIT. Pre-packaged Windows 10/11 (64-bit) installers support ongoing development.
* **Support Scope:** Support covers core app and installer issues. It does not cover Google Cloud billing/quota configuration, local GPU driver setup, or untrusted third-party plugins.

---

## License & Supporting the Project

* **Application Source Code:** Licensed under the [MIT License](LICENSE).
* **Bundled Open Rules Datasets:** Licensed separately under CC BY 4.0 and the ORC License (see [`NOTICES.md`](NOTICES.md)).
* **Support Development:** If TTRPG GM Assistant saves you prep time at the table, you can grab the Windows 64-bit installer or leave a tip on [itch.io](https://primulas.itch.io/ttrpg-gm-assistant).
