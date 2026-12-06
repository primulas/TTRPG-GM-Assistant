# Local Plugins (`backend/plugins/`)

Drop-in plugins extend **TTRPG GM Assistant** locally without modifying tracked core source files.
All subfolders inside `backend/plugins/` are gitignored by default.

See the full **[Plugin SDK Guide](../../docs/PLUGIN_SDK.md)** and the working example in [`examples/sample_compendium_plugin/`](../../examples/sample_compendium_plugin/README.md).

## Disabling Plugins (Core-Only Mode)

Set `GM_ASSISTANT_DISABLE_PLUGINS=1` in your environment before launching the backend to run strictly with core functionality and zero plugins loaded.

## Plugin Contract

Each plugin lives in its own folder, e.g. `backend/plugins/<plugin_id>/plugin.py`, and exposes a top-level `register(context)` function:

```python
def register(context):
    # 1. Include FastAPI routers on context.app
    context.app.include_router(my_router, prefix="/api/...", tags=["..."])

    # 2. Declare metadata (and optional static/frontend.js UI script)
    context.register_metadata(
        name="My Plugin",
        version="1.0.0",
        description="Optional short description shown in /api/plugins.",
        frontend_entry="frontend.js",
        static_dir="static",
    )

    # 3. Optional: attach tools and prompt addenda to in-app agents
    context.register_agent_tools(["the_loremaster", "the_smith"], build_tools)
    context.register_agent_prompt_addendum(["the_loremaster", "the_smith"], "Plugin tool guidance...")
```

## Frontend Injection

If `frontend_entry` exists inside the plugin's `static_dir`, it is served at `/plugins/<plugin_id>/static/<frontend_entry>` and automatically loaded by the UI on boot. Plugins can mount controls inside core `[data-plugin-slot="..."]` containers and append modals using the `.modal` / `.classList.add("active")` pattern.
