# Sample Compendium Plugin

Minimal, original-content reference plugin demonstrating how to extend **TTRPG GM Assistant**:

1. Exposes a FastAPI endpoint (`GET /api/plugins/sample-compendium/entries`) backed by a local `sample_data.json` file.
2. Registers an agent function-calling tool (`lookup_sample_homebrew`) and prompt addendum on `the_smith` and `the_loremaster`.
3. Mounts a frontend button inside `[data-plugin-slot="bestiary-actions"]`.

## Try It Locally

Zip the `sample_compendium_plugin/` folder and upload it in **Campaign Memory & Settings → 🧩 Local Plugins → `+ Install Plugin (.zip)`**, then restart the app.

See [`docs/PLUGIN_SDK.md`](../../docs/PLUGIN_SDK.md) for the full plugin contract.
