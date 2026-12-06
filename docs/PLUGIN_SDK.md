# TTRPG GM Assistant — Public Plugin SDK

TTRPG GM Assistant supports drop-in local plugins that add FastAPI endpoints, in-app agent tools and prompt addenda, and vanilla JS UI controls without modifying tracked core source files.

---

## 1. Directory Layout & Discovery

Plugins are discovered automatically on startup from:
- **Portable / Installed builds:** `%LOCALAPPDATA%\TTRPG-GM-Assistant\plugins\<plugin_id>\` (Windows), `~/Library/Application Support/TTRPG-GM-Assistant/plugins/<plugin_id>/` (macOS), or `~/.local/share/TTRPG-GM-Assistant/plugins/<plugin_id>/` (Linux).
- **Source checkouts:** `backend/plugins/<plugin_id>/` (gitignored by default).

Minimum layout:
```text
my_plugin/
├── plugin.py            # Required: exposes register(context)
├── my_data.json         # Optional local data files
└── static/
    └── frontend.js      # Optional browser script auto-loaded on UI boot
```

Set `GM_ASSISTANT_DISABLE_PLUGINS=1` in your environment to launch strictly in core-only mode with all plugins disabled.

---

## 2. Backend Contract (`register(context)`)

Every plugin exposes a top-level `register(context)` function in `plugin.py`:

```python
from fastapi import APIRouter

router = APIRouter(prefix="/api/my-plugin", tags=["My Plugin"])

@router.get("/ping")
def ping():
    return {"ok": True}

def _build_tools(toolkit):
    # toolkit.campaign_id (UUID/str) and toolkit.db (SQLAlchemy Session) are available
    def my_lookup(query: str) -> str:
        """Search custom local homebrew entries."""
        return f"Result for {query}"
    return [my_lookup]

def register(context):
    context.app.include_router(router)
    context.register_metadata(
        name="My Plugin",
        version="1.0.0",
        description="Adds custom local tools and UI buttons.",
        frontend_entry="frontend.js",
        static_dir="static",
    )
    context.register_agent_tools(["the_smith", "the_loremaster"], _build_tools)
    context.register_agent_prompt_addendum(
        ["the_smith"],
        "My Plugin Active: You may call `my_lookup` to search custom local homebrew entries.",
    )
```

### Valid Agent Keys
- `"the_loremaster"` (or `"loremaster"`)
- `"the_smith"` (or `"smith"`)
- `"the_artist"` (or `"artist"`)

---

## 3. Frontend UI Slots & Lifecycle Events

If `frontend_entry` and `static_dir` are registered, the backend serves the file at `/plugins/<plugin_id>/static/<frontend_entry>` and the SPA loads it automatically on boot via `loadInstalledPlugins()`.

### Available `data-plugin-slot` Containers
- `party-actions` — Party Characters header bar (beside `📄 Import Sheet` and `+ Add Player`).
- `bestiary-actions` — Generated Monsters & NPC Bestiary header bar.
- `rulebook-actions` — Rules Compendiums & Grounding header bar.
- `rulebook-card-actions` — Per-book action bar inside each multi-chapter rulebook card (`data-campaign-id` and `data-book-title` attributes set on the slot).
- `rulebook-banner` — Banner container inside Rules Compendiums & Grounding.
- `wizard-step2-sync` — Campaign Catch-Up Wizard Step 2 party import section.
- `settings-integrations` — Settings → Local Plugins header bar.

### Lifecycle Events & Host Helpers
- `window.AppPluginHost` exposes `getCurrentCampaignId()`, `escapeHtml(str)`, `loadCampaignRulebooks(id)`, and `loadCampaignMemory(id)`.
- `app:rulebooks-loaded` and `gm:rulebooks-rendered` (`CustomEvent` on `window` with `{ detail: { campaignId, structuredBooks } }`) fire whenever rulebook cards re-render so per-book slot buttons can mount cleanly.
- Modals should follow the core `.modal` class convention (`modal.classList.add("active")` / `modal.classList.remove("active")`).

---

## 4. Useful Core Endpoints for Plugins

- `GET /api/plugins` — Active plugins, errors, and writable `plugins_dir`.
- `POST /api/campaigns/{campaign_id}/players/import-json` — Structured batch upsert for player characters (`{"players": [{"character_name", "class_level", "race", "subclasses", "gold", "inventory", "dossier_notes"}], "update_existing": true}`).
- `POST /api/campaigns/{campaign_id}/rulebooks/import` — Import structured chapters/sections into campaign rulebooks + ChromaDB.

---

## 5. Packaging & Installing `.zip` Archives

Zip either a single top-level `<plugin_id>/` folder containing `plugin.py`, or zip `plugin.py` at the archive root (the installer uses the ZIP filename stem as `<plugin_id>`).

Install via **Campaign Memory & Settings → 🧩 Local Plugins → `+ Install Plugin (.zip)`** (or `POST /api/plugins/install`), then restart the app to activate. The installer enforces a 25 MB archive limit, rejects symlinks and zip-slip path traversal, and validates `plugin.py` syntax via Python AST before extracting.

See [`examples/sample_compendium_plugin/`](../examples/sample_compendium_plugin/README.md) for a complete working reference plugin.

---

## 6. Security & Third-Party Responsibility

- **Arbitrary Local Code:** Plugins run as full local Python and browser JavaScript with access to your workspace and environment. Only install plugins from authors you trust.
- **Independent Responsibility:** Third-party plugins are independent user-installed extensions, unverified and unendorsed by TTRPG GM Assistant. Plugin authors and users are solely responsible for ensuring their plugins and imported data comply with all applicable copyright laws and third-party Terms of Service.
