# Release & Packaging Runbook ("Training Wheels" Guide)

Keep this checklist in front of you every time you build an installer, cut a release, or sync changes to the public repository.

---

## 1. Golden Rules (Never Break These)

1. **Never publish a ZIP/installer built on your personal dev PC** if `backend/plugins/` holds private plugins, unless `scripts/build_portable_release.py` passes its archive leak check (`_assert_clean_archive`) — and even then, **prefer GitHub Actions** for every public release.
2. **Keep the private workshop repo separate from the public repo.** Your private repo (`primulas/TTRPG-GM-Assistant-Private`) contains legacy dev history, private plugins, and the `.exe` release workflow (`.github/workflows/release_portable.yml` is excluded by `scripts/export_public_snapshot.py`). Publish `v1.0.0` (and clean milestone releases) to the public repo (`primulas/TTRPG-GM-Assistant`) via `scripts/export_public_snapshot.py` as a clean squashed snapshot with zero dev history.
   - **Wired Public Endpoints:**
     - Public Repo: `primulas/TTRPG-GM-Assistant`
     - itch.io Page & Support Link: `https://primulas.itch.io/ttrpg-gm-assistant`
     - Bug Report Proxy: `https://gm-assistant-bug-proxy.primulas.workers.dev`
3. **Never delete legal attributions.** Keep `NOTICES.md`, `LICENSE`, CC BY 4.0 notices (WotC SRD 5.1/5.2 & Sly Flourish), and Paizo ORC notices verbatim in tracked files, `#about-modal`, and release packages.
4. **Never leak personal data or keys.** Do not commit `.env`, `*.db`, `<Campaign>.json` saves, personal Discord handles, personal Cloudflare worker URLs, or personal campaign entity/place names.

---

## 2. How to Build a Clean Release via GitHub Actions (Zero Command Line Needed)

GitHub Actions builds inside a fresh empty Windows cloud VM that only checks out **tracked GitHub files** — your local `dnd_assistant.db`, `.env`, and gitignored `backend/plugins/*` folders cannot exist there.

1. Make sure all changes are merged cleanly into `main` (or the target branch on GitHub).
2. Open your repository on `github.com` → click **Actions** in the top navigation bar.
3. In the left sidebar, click **Build Windows Installer & Portable Artifacts**.
4. Click the **Run workflow** button (or push a version tag `vX.Y.Z` when ready for a tagged build).
5. Wait ~4 minutes for the Windows job to turn green:
   - It installs dependencies, runs `backend/scripts/ci_smoke_test.py`, builds the verified portable bundle with embeddable Python, compiles `installer/gm_assistant.iss` into `TTRPG-GM-Assistant-v<version>-Setup.exe`, and computes `SHA256SUMS.txt`.
6. Open the completed workflow run → scroll to the bottom → download `gm-assistant-win64-installer` from **Artifacts** (the paid `.exe` is kept in private workflow artifacts and is not attached free to public GitHub Releases).
7. *(Optional Automated itch.io Push)* If you add repository secret `BUTLER_API_KEY` and repository variable `ITCH_TARGET` (for example `yourname/ttrpg-gm-assistant:windows`), tagged `v*` builds push directly to itch.io via `butler`.

---

## 3. Clean-Room First-Run Test (Before Publishing Any Build)

Before uploading a release to itch.io or GitHub:

1. Extract/install the downloaded build into a brand-new temporary folder (e.g., `C:\Temp\GM_CleanTest`) or Windows Sandbox with **no `GEMINI_API_KEY` set** (test using an isolated `APP_DATA_DIR` so your real `%LOCALAPPDATA%\TTRPG-GM-Assistant` data isn't mixed in).
2. Launch `GM_Assistant.bat` (or the installed `.exe` shortcut) and open `http://127.0.0.1:8000` in a private/incognito browser window.
3. Verify within 60 seconds:
   - Starter Campaign (`Starter Campaign: The Whispering Ruins`) loads cleanly with `0` browser console errors and `0` broken images.
   - `#about-modal` opens showing the MIT license, CC BY 4.0 / ORC credits, `Support Development` link, and **Core-only** plugin status.
   - Campaign Wizard, Rules Lookup (`lookup_rule`), and Rulebook Markdown/PDF modals open and respond cleanly without requiring a paid key.

---

## 4. Publishing on itch.io (Paid Installer Checklist)

1. Upload the built Windows archive / installer (`win-64` explicitly labeled **Windows 10/11 64-bit**).
2. Generate or verify `SHA256SUMS.txt` and upload the release binary to [VirusTotal](https://www.virustotal.com/) — copy the public VirusTotal permalink onto the itch.io release description.
3. Keep this notice visible **above the Buy button** on itch.io:
   - *"Requires your own free Google AI Studio Gemini API key for text agents, rules lookup, recaps, and prep (~$0 on free tier, or pennies per weekly session on Pay-As-You-Go with no prompt training). Optional AI image generation / Battle Map synthesis requires Gemini API billing (~$0.03–$0.05 per 3x3 portrait/token grid, ~$0.03–$0.11 per map plate — typically under ~$1–$2/month for a weekly table, capped with a Google Cloud $2–$5 budget alert)."*
   - *"Windows 10/11 (64-bit). Unsigned indie release: Windows SmartScreen may show 'Windows protected your PC' on first launch — click 'More info' → 'Run anyway', or verify the SHA-256 checksum & VirusTotal scan provided."*
   - *"All campaign saves, audio, and API keys stay local on your PC. Source code is free under MIT on GitHub (run via Python); itch.io builds provide convenience packaging and updates."*

---

## 5. System & Two-Repo Architecture Map

Why two GitHub repositories exist and how everything fits together:

```
  [Your PC Workspace]
     ├─ feat/* / fix/* ──► dev ──► main  (origin: primulas/TTRPG-GM-Assistant-Private)
     │                      │                        │
     │                      ▼                        ▼
     │                 stage (local)      GitHub Actions: release_portable.yml
     │               (live dogfooding)    Builds Setup.exe + ZIP in private artifacts
     │                                               │
     │                                    Download + VirusTotal + Manual Upload
     │                                               ▼
     │                                   itch.io Paid Page ($5 + tips)
     │                                   https://primulas.itch.io/ttrpg-gm-assistant
     │
     └─ scripts/export_public_snapshot.py (squashed clean snapshot from main)
                          │
                          ▼
               primulas/TTRPG-GM-Assistant (Public MIT Source + Releases + Issues)
                 ▲                 ▲
                 │                 └─ Cloudflare Worker Bug Proxy
                 │                    https://gm-assistant-bug-proxy.primulas.workers.dev
                 │
                 └─ Silent `models.json` refresh + 6h Release Update Check (for all installs)
```

| Component | Location | Purpose & Boundaries |
| :--- | :--- | :--- |
| **Private Workshop Repo (`origin`)** | `primulas/TTRPG-GM-Assistant-Private` | Keeps full dev history, local experiments, private plugin workflow hooks, and `.github/workflows/release_portable.yml` (so paid `.exe` artifacts stay private and are never publicly downloadable from Actions). |
| **Public Repo** | `primulas/TTRPG-GM-Assistant` | Clean squashed MIT source snapshots exported by `scripts/export_public_snapshot.py`, public GitHub Releases (`v1.0.0`, release notes only), public issue tracker, and raw `backend/data/models.json`. |
| **itch.io Storefront** | `https://primulas.itch.io/ttrpg-gm-assistant` | Paid Windows 10/11 64-bit installer (`TTRPG-GM-Assistant-vX.Y.Z-Setup.exe`) + `SHA256SUMS.txt` + VirusTotal report link. |
| **Cloudflare Bug Proxy** | `https://gm-assistant-bug-proxy.primulas.workers.dev` | Lets users click **🐞 Report Bug / Feedback** and submit sanitized reports straight to `primulas/TTRPG-GM-Assistant/issues` without needing a GitHub account or embedding a token in the client. |
| **Local `stage` Branch** | Your PC only (never push to `origin`) | Composite integration branch created from `dev` for dogfooding in-flight branches together on your personal table. |

---

## 6. GitHub Actions Workflows Matrix

| Workflow File | Runs In | Trigger(s) | Required Secrets / Vars | Output & Sanity Notes |
| :--- | :--- | :--- | :--- | :--- |
| `.github/workflows/ci_smoke.yml` (**CI Smoke Tests**) | Both Private & Public | `push` (`dev`, `main`), `pull_request`, `workflow_dispatch` | None | Runs `compileall` and isolated `backend/scripts/ci_smoke_test.py`. Confirms public repo stays green cleanly. |
| `.github/workflows/release_portable.yml` (**Build Windows Installer & Portable Artifacts**) | **Private Only** (excluded by `export_public_snapshot.py`) | `workflow_dispatch`, tags `v*` | Optional `BUTLER_API_KEY` + `ITCH_TARGET` | Builds embeddable Python 3.11.9 portable ZIP, compiles Inno Setup `.exe`, generates `SHA256SUMS.txt`, uploads `gm-assistant-win64-installer`. |
| `.github/workflows/issue_triage.yml` (**Autonomous Gemini Issue Triage**) | Public (and Private if enabled) | Issue `opened` (owner/collaborator) or labeled `triage` | Optional `GEMINI_API_KEY` | Labels/analyzes incoming GitHub bug reports. |
| `.github/workflows/health_alerts.yml` (**Weekly Maintenance Alerts**) | Public & Private | Weekly cron (Mon 13:00 UTC), `workflow_dispatch` | Optional `GEMINI_API_KEY` | Dry-runs `requirements.txt` on Python 3.12 & checks Gemini model deprecation notices. |
| `.github/workflows/sync_pf2e_rules.yml` (**Monthly PF2e ORC Rules Sync**) | Designed for Private `dev` | Monthly cron (1st, 14:00 UTC), `workflow_dispatch` | `GITHUB_TOKEN` | Checks `foundryvtt/pf2e` ORC packs and opens PR targeting `dev`. **Note:** In the Public repo (which has only `main`), disable this workflow under **Actions → Monthly PF2e ORC Rules Sync → Disable workflow** so scheduled runs never error looking for `dev`. |

---

## 7. How Updates Work Across All Install Methods

| Install Type | App Code Updates | `models.json` Auto-Refresh | Buyer / User Action Required |
| :--- | :--- | :--- | :--- |
| **Paid Windows `.exe` (itch.io)** | Checks `https://api.github.com/repos/primulas/TTRPG-GM-Assistant/releases/latest` every 6h via `backend/services/updater_service.py` (never overwrites `.exe`/Python files in-place). | Yes — fetches latest model IDs from public `main` so retired Gemini models never break the app. | When **ℹ️ About** shows the red dot, download the new `.exe` from itch.io and install over the existing folder. All saves in `%LOCALAPPDATA%\TTRPG-GM-Assistant` remain untouched. |
| **Git Clone / Source (`start_app.bat` / `start_app.sh`)** | Detects `.git` folder and automatically runs `git pull --ff-only` on launch, plus re-syncs `.venv` if `requirements.txt` changed. | Yes — included on pull and live refresh. | Just double-click `start_app.bat` / `./start_app.sh`. |
| **Portable ZIP (`win64.zip`)** | Same 6h GitHub Releases check as `.exe`. | Yes. | Unzip newer release into fresh folder; saves in `%LOCALAPPDATA%\TTRPG-GM-Assistant` carry over automatically. |
| **Optional Future Upgrade (itch.io App / Butler)** | If you add `BUTLER_API_KEY` + `ITCH_TARGET` later, tagged `v*` builds push via Butler. | Yes. | Users installing via the itch.io desktop client receive automatic delta updates. |

---

## 8. Where Data Lives (Dev PC vs. Buyer PC)

Testing the installed `.exe` on your dev PC **cannot touch your personal campaigns or plugins**:

| Storage Item | Your Dev PC (`repo` mode) | Buyer / Installed `.exe` (`portable` mode) | Uninstaller (`Uninstall` from Windows) |
| :--- | :--- | :--- | :--- |
| **App Binaries** | Your local git clone folder | `%LOCALAPPDATA%\Programs\TTRPG GM Assistant\` | Deleted completely (including `[UninstallDelete]` cleanup for Python `__pycache__`). |
| **SQLite Database** | `<repo>\backend\dnd_assistant.db` | `%LOCALAPPDATA%\TTRPG-GM-Assistant\gm_assistant.db` | Kept by default; post-uninstall dialog defaults to **No** (user can click **Yes** to delete all saves/backups/plugins). |
| **Campaign JSON Saves, Backups, Uploads, ChromaDB, Plugins** | `<repo>\*.json`, `<repo>\backend\data\backups\`, `<repo>\backend\plugins\` | `%LOCALAPPDATA%\TTRPG-GM-Assistant\{campaigns,backups,uploads,chroma_db,plugins,opt_packages}\` | Same default-**No** post-uninstall cleanup prompt. |
| **API Key Vault (OS Keyring)** | Legacy dev key in Windows Credential Manager (`AntiGravityDND` — ignored by `v1.0.0+` runtime) | Windows Credential Manager (`TTRPG_GM_Assistant`) + non-secret labels in `%LOCALAPPDATA%\TTRPG-GM-Assistant\api_key_profiles.json` | Keys in Windows Credential Manager remain untouched unless deleted in Settings (`🗑️`) or Credential Manager. |
| **Per-Campaign Key Policy** | Explicit opt-in (`resolve_campaign_api_key`) | Explicit opt-in: every Starter or new campaign starts **Offline** until the user picks a saved vault profile or pastes a key (`Save & Attach`). | N/A |

---

## 9. Repeatable Future Release Checklist (`v1.0.x` / `v1.1.0`) & Sanity Reminders

### A. Cutting a New Version
1. Develop and verify each change on dedicated `feat/*` or `fix/*` branches from `dev`, running `python backend/scripts/ci_smoke_test.py` from `backend/` (or repo root with isolated test mode).
2. **Bump the version consistently** in all of these tracked files:
   - `backend/data/changelog.json` (`current_version` + new release entry at the top of `releases`)
   - `CHANGELOG.md`
   - `backend/static/index.html` (`#about-app-version-label` pill + `?v=...` cache-busters on modified static `.js`/`.css` files)
   - `installer/gm_assistant.iss` (fallback `#define AppVersion` line)
3. Merge `--no-ff` into `dev`, verify local `stage`, and merge `--no-ff dev` → `main` on `primulas/TTRPG-GM-Assistant-Private`.
4. **Export & push public source snapshot (NO dev history, NO private workflow):**
   ```powershell
   python scripts/export_public_snapshot.py --out-dir C:\Temp\gm_pub
   cd C:\Temp\gm_pub
   git init -b main
   git config user.name "primulas"
   git config user.email "primulas@users.noreply.github.com"
   git add -A
   git commit -m "Release vX.Y.Z: <short summary>"
   git remote add origin https://github.com/primulas/TTRPG-GM-Assistant.git
   git push --force -u origin main
   ```
   Delete `C:\Temp\gm_pub` right after pushing and confirm `CI Smoke Tests` turns green on the public repo.
5. **Build private Windows `.exe`:** On `primulas/TTRPG-GM-Assistant-Private` → **Actions → Build Windows Installer & Portable Artifacts → Run workflow** (`main`). Download `gm-assistant-win64-installer`.
6. **Clean-room test + VirusTotal:** Test the extracted `.exe` (remember to **Quit** with **⏻ Quit** before uninstalling so the DB isn't locked), scan the `.exe` on VirusTotal, and upload `Setup.exe` + `SHA256SUMS.txt` + VirusTotal permalink to `https://primulas.itch.io/ttrpg-gm-assistant`.
7. **Publish Public GitHub Release (`vX.Y.Z`):** Create the tagged Release on `primulas/TTRPG-GM-Assistant` (notes linking to itch.io — no `.exe` attached). That triggers the red update dot in existing buyers' installs within 6 hours (or on manual **Check for Updates**).

### B. Maintainer Sanity Reminders
- **Cloudflare Bug Proxy Token Renewal (~Dec 2027):** The GitHub fine-grained PAT (`gm-assistant-bug-proxy`, `Issues: Read and write` scoped to `primulas/TTRPG-GM-Assistant`) stored as Worker secret `GITHUB_TOKEN` has a **1-year expiry**. Put a calendar reminder to rotate that secret in Cloudflare Workers before expiration.
- **Always run local backend commands from `backend/`:** Running `app.py` from the repo root creates a stray DB outside `backend/`.
- **Never push `stage` or untracked folders:** `stage` stays local-only; `backend/plugins/*` (except `README.md` & `.gitkeep`) stays untracked/private forever.
- **Keep `AGENTS.md` Manifest concise:** Update the manifest block strictly under **400 words** when closing major milestones.
