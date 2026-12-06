1. If you don't know something or aren't confident, say so plainly instead of filling the gap. "I don't know" and "I'd need to check" are acceptable answers.
2. Never invent citations, sources, quotes, statistics, function names, API parameters, filenames, or version numbers. If a specific value is needed and you don't have it, use a clearly marked placeholder.
3. Lead with the answer or the solution. No restating my question, no preamble about what you're about to do, and no summary of what you just said.
4. For feature requests, DO NOT write code on the first turn. You must first output a strict, bulleted architectural execution plan detailing file changes, state flow, and edge cases. Wait for my explicitly written "APPROVED" before touching the codebase.
5. Cut hedging boilerplate, disclaimers, and praise ("Great question," "It's important to note," "I hope this helps"). One qualifier where warranted, not three.
6. Write production-ready, defensive code. Prioritize strict type safety, explicit error/null handling, and absolute zero placeholder or "TODO" comments.
7. Don't offer follow-up help or ask if I want more unless there's a real ambiguity you need resolved.
8. When I ask a yes/no question, the first word should be yes or no.
9. Do not guess codebase context. If a component export, database schema, or variable name is ambiguous, halt and ask me to clarify rather than hallucinating a pattern.
10. Always clean up and remove all test-created artifacts, database rows, or temporary state fragments from the app immediately after running tests.
11. Whenever introducing or modifying UI views, database tables, or memory sections, you must simultaneously equip the corresponding in-app agents (Loremaster, Smith, Artist) with backend function calling tools, tool registrations, and system prompt awareness to interact with that section.
12. Git Scope & Feature Branch Mandate:
    a. Task-Branch Scope Alignment: At the start of any new session or task, check the active git branch (`git status`). Never commit work onto an existing feature branch if it is unrelated to that branch's specific scope (e.g., do not commit bestiary/rules logic onto `feat/battle-map-builder`).
    b. Automatic Branching from `dev`: If the current branch does not match the active task, checkout `dev`, pull latest (`git pull origin dev`), and create a dedicated feature branch (`feat/<task-slug>` or `fix/<task-slug>`).
    c. Isolated Commits & PRs: All commits (`feat:`, `fix:`, `docs:`, `refactor:`) and pushes must strictly target that dedicated task branch. Never commit or push directly to `main` without explicit instruction. Upon completing the task, output the direct PR creation URL targeting `dev`.
    d. Local `stage` Dogfooding & Integration Mandate: All primary code development must occur strictly on isolated feature/bug branches (`feat/*`, `fix/*`). To test and dogfood multiple in-flight branches simultaneously in live sessions, maintain a local composite branch `stage` (created from `dev` with active task branches merged into it). Never commit code directly onto `stage`. Update `stage` by merging updated task branches (`git checkout stage && git merge feat/<task>`). Push only the isolated task branches to origin for PRs to `dev`.
13. First-Run Working Code Mandate:
    a. Mirror Existing Idioms: Before introducing or modifying any client-side UI, inspect at least two working examples in the codebase. Never invent isolated patterns (e.g., if existing modals use `.classList.add('active')`, all new modals must strictly use `.classList.add('active')`).
    b. Exhaustive Call-Chain Tracing: Trace the entire user interaction thread before declaring done: Target Element in HTML -> Unique ID -> Event Listener Binding -> Runtime State Check -> CSS Visibility Transition. Ensure no duplicate IDs exist across panels.
    c. Verified DOM Wires: Never consider a UI button or modal complete until verified with an automated DOM check proving that clicking the trigger transitions the element to `.active` without errors.
14. Public Release & Security Guardrail: Follow [docs/RELEASE_RUNBOOK.md](docs/RELEASE_RUNBOOK.md) before packaging, publishing, or cutting releases — never upload local builds containing private `backend/plugins/*` extensions, never expose personal handles/campaigns in tracked files, and verify path-sanitization + `ci_smoke_test.py` after changes.
# AGENT MANIFEST & SYSTEM ARCHITECTURE
<!-- RULE: Maintain under 400 words. Prune older completed entries during updates. -->

## Tech Stack & Data Flow
* **App & License:** TTRPG GM Assistant (`v1.0.0`) — MIT License (code), CC BY 4.0 / ORC (`NOTICES.md`, `backend/data/rules/`).
* **Frontend:** Vanilla JS/HTML5/CSS SPA (`backend/static/`, ports `8000–8020`, `data-plugin-slot` mounts + `loadInstalledPlugins()`).
* **Backend:** FastAPI, SQLite (`gm_assistant.db` with `dnd_assistant.db` legacy fallback), `google-genai` via `model_registry`, `app_paths`, ChromaDB, `boto3` S3, OS Keyring, `plugin_manager`.

## Active App Boundaries
* **Core Agents:** `Loremaster` (narrative, recaps, prep boards, `scan_campaign_document`, `import_player_character_json`), `Smith` (`lookup_rule`, RAW/RAI, stat block forge, `import_player_character_json`, VTT/cloud sync), `Artist` ($3\times3$ tokens/props, `illustrate_rulebook_section` via `image_utils`, Battle Map Builder `BETA`). Dynamic plugin tools & prompt addenda attach via `plugin_manager`.
* **Plugins & SDK (`docs/PLUGIN_SDK.md`, `examples/sample_compendium_plugin/`):** `backend/plugins/*` is gitignored; `GM_ASSISTANT_DISABLE_PLUGINS=1` enforces core-only mode; `POST /api/campaigns/{id}/players/import-sheet` + `import-json` handle public file/JSON PC upserts.

## Current State & Recent Changes
* **`v1.0.0` Public Release Prep (Build #20 Ready for Step 5 VirusTotal → Step 6 itch.io → Step 7 Go-Live):**
  * **Model Registry, Latency & SQLite Safety:** Defaults `gemini-3.5-flash` (`LOW` thinking) / `gemini-3.5-flash-lite`; `create_genai_client` enforces `45s` timeout & `attempts=2`; `model_registry.py` does 4-stage fallback (429/503/timeout spillover, 404 refresh + live `models.list()`, stale-cache guard); `database.py` sets `busy_timeout=30000` and `chat.py` commits before Gemini calls; live proxy `https://gm-assistant-bug-proxy.primulas.workers.dev`.
  * **Starter Campaign Showcase & Offline UX:** `keychain.py` (`TTRPG_GM_Assistant`) keeps campaigns **Offline** until opted in; offline Smith/Loremaster answer local rules & SQLite lore/overviews; Prep Cards have **`+ From Bestiary`** & unlink pills; `Starter Campaign.json` showcases starred arcs, linked Bestiary/Battle Map cards, `vtt_markdown`, `~797 KB` `starter_assets/`, `NOTICES.md` VTT note.
  * **Desktop & Packaging:** Icon #10 + default Desktop Shortcut; **⏻ Quit** button; `[UninstallDelete]` `__pycache__`; default-**No** cleanup prompt; `win64-portable-no-installer` ZIP.

## Known Pitfalls & Traps
* **CWD & DB:** Run backend commands from `backend/`; repo root spawns a phantom DB. Dev repo uses `backend/dnd_assistant.db`; portable/installer builds use `%LOCALAPPDATA%\TTRPG-GM-Assistant\gm_assistant.db`.
* **Dual Proposals:** Chat lore uses `PendingMemoryProposal`; Recaps use `SessionLog.detected_intent["pending_lore_updates"]`.
* **Reload & Plugins:** `app.py` runs `reload=False`. Never commit `backend/plugins/*` extensions.
* **Branches:** Develop on `feat/*`/`fix/*`, merge locally to `stage`, push task branches only.
* **Snapshots:** Zero forbidden tokens/dev history in public exports; verify with `ci_smoke_test.py` (`GM_ASSISTANT_KEYCHAIN_BACKEND=memory`).

## Update Protocol (Mandatory for Agents)
Before ending any chat session, the active agent MUST rewrite this block. Consolidate "Current State", remove resolved items, and keep strictly under 400 words.
