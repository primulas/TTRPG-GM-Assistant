"""Isolated end-to-end smoke test suite for CI and local verification (zero leftover state)."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BACKEND_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


def main() -> int:
    tmpdir = tempfile.mkdtemp(prefix="gm_ci_smoke_")
    results = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        results.append((name, bool(cond)))
        print(("PASS " if cond else "FAIL ") + name + (f" :: {detail}" if (detail and not cond) else ""))

    engine = None
    try:
        # 1. Verify zero legacy google.generativeai references remain in backend/
        legacy_hits = []
        for root, dirs, files in os.walk(BACKEND_DIR):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "chroma_db", "test_bench")]
            for fn in files:
                if fn.endswith(".py") and fn != os.path.basename(__file__):
                    fpath = os.path.join(root, fn)
                    txt = open(fpath, "r", encoding="utf-8", errors="ignore").read()
                    if "google.generativeai" in txt:
                        legacy_hits.append(os.path.relpath(fpath, BACKEND_DIR))
        check("zero google.generativeai imports in backend", not legacy_hits, str(legacy_hits))

        # 2. Configure isolated portable APP_DATA_DIR & temp DATABASE_URL
        portable_dir = os.path.join(tmpdir, "app_data")
        tmp_db = os.path.join(portable_dir, "gm_assistant.db")
        os.makedirs(portable_dir, exist_ok=True)
        os.environ["APP_DATA_DIR"] = portable_dir
        os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db.replace(os.sep, '/')}"
        os.environ["GM_ASSISTANT_KEYCHAIN_BACKEND"] = "memory"

        from services.app_paths import (
            _resolve_db_path,
            backup_sqlite_before_migration,
            get_app_paths,
            get_latest_backup_info,
            is_path_within_root,
            sanitize_upload_filename,
        )

        paths = get_app_paths()
        paths.ensure_dirs()
        check(
            "app_paths portable mode active",
            paths.mode == "portable"
            and paths.data_dir == os.path.abspath(portable_dir)
            and os.path.basename(paths.db_path) == "gm_assistant.db"
            and os.path.isdir(paths.plugins_dir)
            and is_path_within_root(paths.plugins_dir, portable_dir),
        )
        legacy_dir = os.path.join(tmpdir, "legacy_db_probe")
        os.makedirs(legacy_dir, exist_ok=True)
        with open(os.path.join(legacy_dir, "dnd_assistant.db"), "wb") as f:
            f.write(b"")
        check(
            "_resolve_db_path falls back to legacy dnd_assistant.db when present",
            os.path.basename(_resolve_db_path(legacy_dir)) == "dnd_assistant.db",
        )

        # 3. Pre-migration rotating SQLite backups (max_backups=5)
        seed_conn = sqlite3.connect(tmp_db)
        seed_conn.execute("CREATE TABLE IF NOT EXISTS probe (id INTEGER PRIMARY KEY)")
        seed_conn.commit()
        seed_conn.close()

        for idx in range(7):
            bk = backup_sqlite_before_migration(tmp_db, paths.backups_dir, f"1.0.{idx}", max_backups=5)
            check(f"backup created for v1.0.{idx}", bk is not None and os.path.exists(bk))
        # Re-running same version must skip backup
        skip_bk = backup_sqlite_before_migration(tmp_db, paths.backups_dir, "1.0.6", max_backups=5)
        check("backup skipped when version unchanged", skip_bk is None)
        bk_info = get_latest_backup_info(paths.backups_dir)
        check("rotating backups capped at 5", bk_info["count"] == 5, str(bk_info))

        # 4. ModelRegistry: bundled load, corrupt remote cache resilience, 404 retirement fallback
        from services.model_registry import model_registry

        corrupt_cache = os.path.join(paths.cache_dir, "models_cache.json")
        with open(corrupt_cache, "w", encoding="utf-8") as f:
            f.write("{broken json")
        model_registry.reload()
        check("corrupt models_cache falls back to bundled", model_registry.get_model("text_primary") == "gemini-3.5-flash")

        # Stale cache with an older updated_at must not downgrade newer bundled defaults
        with open(corrupt_cache, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "fetched_at": "2026-11-22T00:00:00Z",
                    "manifest": {
                        "schema_version": 1,
                        "updated_at": "2026-11-22",
                        "models": {
                            "text_primary": "gemini-legacy-test",
                            "text_fallback": "gemini-legacy-lite-test",
                            "image_primary": "gemini-nano-banana-2.1",
                            "image_fallback": "gemini-3.1-flash-lite-image",
                        },
                    },
                },
                f,
            )
        model_registry.reload()
        check("stale models_cache ignored in favor of newer bundled manifest", model_registry.get_model("text_primary") == "gemini-3.5-flash")
        os.remove(corrupt_cache)

        model_registry.clear_warnings()
        seen_attempts = []

        def _sim_call(mid: str) -> str:
            seen_attempts.append(mid)
            if mid == "gemini-3.5-flash":
                raise RuntimeError("404 NOT_FOUND: model gemini-3.5-flash is no longer available")
            return f"ok:{mid}"

        res_val, used_model = model_registry.call_with_model_fallback("text_primary", _sim_call)
        check("model_registry retries fallback on 404", res_val == "ok:gemini-3.5-flash-lite" and len(seen_attempts) == 2)
        check("model_registry records deprecation warning", len(model_registry.get_status()["deprecation_warnings"]) == 1)
        model_registry.clear_warnings()

        # 4b. 429 quota & 503 overload spillover without deprecation warning
        quota_attempts = []

        def _sim_quota(mid: str) -> str:
            quota_attempts.append(mid)
            if mid == "gemini-3.5-flash":
                raise RuntimeError("429 RESOURCE_EXHAUSTED: free tier quota limit exceeded")
            return f"ok:{mid}"

        q_val, q_used = model_registry.call_with_model_fallback("text_primary", _sim_quota)
        check(
            "model_registry spills over to fallback on 429 without deprecation warning",
            q_val == "ok:gemini-3.5-flash-lite"
            and q_used == "gemini-3.5-flash-lite"
            and len(quota_attempts) == 2
            and len(model_registry.get_status()["deprecation_warnings"]) == 0,
        )

        overload_attempts = []

        def _sim_overload(mid: str) -> str:
            overload_attempts.append(mid)
            if mid == "gemini-3.5-flash":
                raise RuntimeError("503 UNAVAILABLE: model currently experiencing high demand")
            return f"ok:{mid}"

        ov_val, ov_used = model_registry.call_with_model_fallback("text_primary", _sim_overload)
        check(
            "model_registry retries fallback on 503 without deprecation warning",
            ov_val == "ok:gemini-3.5-flash-lite"
            and ov_used == "gemini-3.5-flash-lite"
            and len(overload_attempts) == 2
            and len(model_registry.get_status()["deprecation_warnings"]) == 0,
        )

        # 4b2. Request timeouts spill over to fallback without deprecation warning + create_genai_client bounds
        timeout_attempts = []

        def _sim_timeout(mid: str) -> str:
            timeout_attempts.append(mid)
            if mid == "gemini-3.5-flash":
                raise TimeoutError("ReadTimeout: timed out waiting for Gemini")
            return f"ok:{mid}"

        t_val, t_used = model_registry.call_with_model_fallback("text_primary", _sim_timeout)
        check(
            "model_registry spills over to fallback on TimeoutError without deprecation warning",
            t_val == "ok:gemini-3.5-flash-lite"
            and t_used == "gemini-3.5-flash-lite"
            and len(timeout_attempts) == 2
            and len(model_registry.get_status()["deprecation_warnings"]) == 0,
        )

        from services.model_registry import create_genai_client

        bounded_client = create_genai_client("AIzaDummyKey0001", timeout_ms=45_000, max_attempts=2)
        http_opts = getattr(getattr(bounded_client, "_api_client", None), "_http_options", None)
        retry_opts = getattr(http_opts, "retry_options", None)
        check(
            "create_genai_client configures bounded HTTP timeout and capped retries",
            getattr(http_opts, "timeout", None) == 45_000
            and getattr(retry_opts, "attempts", None) == 2,
        )

        # 4c. Live models.list() auto-discovery when both configured models 404
        class _FakeModelObj:
            def __init__(self, name: str, actions=None):
                self.name = name
                self.supported_actions = actions or ["generateContent"]

        class _FakeModelsApi:
            def list(self):
                return [
                    _FakeModelObj("models/gemini-4.0-flash-image"),
                    _FakeModelObj("models/gemini-4.0-flash-tts"),
                    _FakeModelObj("models/gemini-4.0-flash-lite"),
                    _FakeModelObj("models/gemini-4.0-flash"),
                    _FakeModelObj("models/gemini-3.5-flash"),
                ]

        class _FakeClient:
            models = _FakeModelsApi()

        prev_manifest_url = os.environ.get("MODELS_MANIFEST_URL")
        os.environ["MODELS_MANIFEST_URL"] = ""
        try:
            disc_attempts = []

            def _sim_all_404(mid: str) -> str:
                disc_attempts.append(mid)
                if mid in ("gemini-3.5-flash", "gemini-3.5-flash-lite"):
                    raise RuntimeError(f"404 NOT_FOUND: model {mid} is no longer available")
                return f"ok:{mid}"

            d_val, d_used = model_registry.call_with_model_fallback("text_primary", _sim_all_404, client=_FakeClient())
            check(
                "model_registry discovers newest valid flash model on total 404 and caches override",
                d_val == "ok:gemini-4.0-flash"
                and d_used == "gemini-4.0-flash"
                and model_registry.get_model("text_primary") == "gemini-4.0-flash"
                and model_registry.get_status().get("source") == "runtime_discovered",
            )
            reused_val, _ = model_registry.call_with_model_fallback("text_primary", lambda m: f"reused:{m}")
            check("model_registry reuses discovered runtime override on next call", reused_val == "reused:gemini-4.0-flash")
        finally:
            model_registry.reload()
            model_registry.clear_warnings()
            if prev_manifest_url is None:
                os.environ.pop("MODELS_MANIFEST_URL", None)
            else:
                os.environ["MODELS_MANIFEST_URL"] = prev_manifest_url

        # 5. Updater service: semver, SHA-256, opt-in module inventory
        from services.updater_service import check_for_updates, get_opt_in_modules_status, parse_semver, verify_sha256

        check("parse_semver handles v-prefix & rc", parse_semver("v1.4.2-rc1") > parse_semver("1.4.0"))
        probe_file = os.path.join(tmpdir, "payload.bin")
        with open(probe_file, "wb") as f:
            f.write(b"gm-assistant-checksum-probe")
        import hashlib

        expected_hex = hashlib.sha256(b"gm-assistant-checksum-probe").hexdigest()
        check("verify_sha256 passes on match", verify_sha256(probe_file, expected_hex))
        check("verify_sha256 fails on mismatch", not verify_sha256(probe_file, "0" * 64))
        offline_upd = check_for_updates("1.0.0", allow_network=False)
        check("offline update check returns clean payload", offline_upd["current_version"] == "1.0.0" and not offline_upd["update_available"])
        opt_mods = get_opt_in_modules_status()
        check("opt_in_modules lists audio, ollama, python", {m["id"] for m in opt_mods} == {"audio_whisper", "local_ollama", "python_runtime"})

        # 6. FastAPI app import & TestClient runtime-status / version endpoints
        from fastapi.testclient import TestClient
        from app import app
        from db.database import SessionLocal, engine as db_engine
        from db.models import Campaign
        from routes.chat import CampaignDbManager

        engine = db_engine
        client = TestClient(app)
        ver_resp = client.get("/api/system/version")
        check("GET /api/system/version 200", ver_resp.status_code == 200 and "version" in ver_resp.json())
        rt_resp = client.get("/api/system/runtime-status")
        rt_json = rt_resp.json()
        check(
            "GET /api/system/runtime-status 200 with expected keys",
            rt_resp.status_code == 200
            and all(k in rt_json for k in ("app_version", "install_mode", "models", "updates", "backups", "opt_in_modules", "plugins", "plugins_disabled")),
            str(rt_json.keys()),
        )
        pl_resp = client.get("/api/plugins")
        pl_json = pl_resp.json()
        check(
            "GET /api/plugins 200 with expected keys",
            pl_resp.status_code == 200 and all(k in pl_json for k in ("disabled", "plugins", "errors")),
            str(pl_resp.text),
        )

        # 6b. image_utils + battle_map_service portable path & model_registry wiring
        import io
        from PIL import Image
        from services.image_utils import process_and_save_image
        from services import battle_map_service

        buf = io.BytesIO()
        Image.new("RGBA", (24, 24), (20, 120, 200, 180)).save(buf, format="PNG")
        img_out = process_and_save_image(buf.getvalue(), "spot", os.path.join(tmpdir, "art_out"), "smoke01")
        check(
            "image_utils.process_and_save_image saves JPEG cleanly",
            bool(img_out and os.path.exists(img_out["local_path"]) and img_out["file_size_bytes"] > 0),
        )
        check(
            "battle_map_service routes uploads through app_paths",
            battle_map_service._get_uploads_root() == os.path.abspath(paths.uploads_dir)
            and battle_map_service._get_plates_dir().startswith(os.path.abspath(paths.uploads_dir)),
        )
        check(
            "battle_map_service reads models from model_registry",
            battle_map_service.PRIMARY_IMAGE_MODEL == model_registry.get_model("image_primary")
            and battle_map_service.FALLBACK_IMAGE_MODEL == model_registry.get_model("image_fallback"),
        )

        # 6c. PluginManager: isolated mock plugin load + GM_ASSISTANT_DISABLE_PLUGINS=1 check
        from pathlib import Path
        from fastapi import FastAPI
        from services.plugin_manager import PluginManager

        mock_plugins_root = Path(tmpdir) / "mock_plugins"
        mock_plug = mock_plugins_root / "sample_probe"
        (mock_plug / "static").mkdir(parents=True, exist_ok=True)
        (mock_plug / "static" / "frontend.js").write_text("// ok\n", encoding="utf-8")
        (mock_plug / "plugin.py").write_text(
            "def register(ctx):\n"
            "    ctx.register_metadata(name='Sample Probe', version='0.1.0', frontend_entry='frontend.js', static_dir='static')\n"
            "    ctx.register_agent_tools(['the_smith'], lambda tk: [lambda: 'ok'])\n"
            "    ctx.register_agent_prompt_addendum(['the_smith'], 'Probe addendum active.')\n",
            encoding="utf-8",
        )
        pm = PluginManager(plugins_dir=mock_plugins_root)
        prev_disable = os.environ.pop("GM_ASSISTANT_DISABLE_PLUGINS", None)
        try:
            loaded_meta = pm.load_plugins(FastAPI())
            check(
                "PluginManager discovers and mounts sample plugin",
                len(loaded_meta) == 1
                and loaded_meta[0]["frontend_script_url"] == "/plugins/sample_probe/static/frontend.js"
                and len(pm.get_agent_tools("the_smith", None)) == 1
                and "Probe addendum active." in pm.get_agent_prompt_addenda("the_smith"),
            )
            os.environ["GM_ASSISTANT_DISABLE_PLUGINS"] = "1"
            disabled_meta = pm.load_plugins(FastAPI())
            check(
                "GM_ASSISTANT_DISABLE_PLUGINS=1 enforces core-only mode",
                pm.is_disabled() and disabled_meta == [] and pm.get_agent_tools("the_smith", None) == [],
            )
        finally:
            if prev_disable is not None:
                os.environ["GM_ASSISTANT_DISABLE_PLUGINS"] = prev_disable
            else:
                os.environ.pop("GM_ASSISTANT_DISABLE_PLUGINS", None)

        # 6d. Path traversal & filename sanitization + portable release plugin exclusion guard
        check(
            "sanitize_upload_filename strips traversal and unsafe chars",
            sanitize_upload_filename("../../evil file.png") == "evil_file.png"
            and sanitize_upload_filename("..\\..\\bad.pdf") == "bad.pdf"
            and sanitize_upload_filename(".hidden") == "hidden"
            and sanitize_upload_filename("", fallback="asset.png") == "asset.png",
        )
        root_probe = os.path.join(tmpdir, "rulebooks")
        sibling_probe = os.path.join(tmpdir, "rulebooks_other", "x.jpg")
        inside_probe = os.path.join(root_probe, "nested", "x.jpg")
        check(
            "is_path_within_root blocks sibling-prefix traversal",
            is_path_within_root(inside_probe, root_probe) and not is_path_within_root(sibling_probe, root_probe),
        )

        repo_scripts_dir = os.path.join(os.path.dirname(BACKEND_DIR), "scripts")
        if repo_scripts_dir not in sys.path:
            sys.path.insert(0, repo_scripts_dir)
        import zipfile
        from build_portable_release import _assert_clean_archive, _copy_clean_backend

        fake_src_backend = os.path.join(tmpdir, "fake_src_backend")
        fake_dst_backend = os.path.join(tmpdir, "fake_dst_backend")
        os.makedirs(os.path.join(fake_src_backend, "plugins", "private_sample_plugin"), exist_ok=True)
        with open(os.path.join(fake_src_backend, "plugins", "README.md"), "w", encoding="utf-8") as f:
            f.write("ok\n")
        with open(os.path.join(fake_src_backend, "plugins", ".gitkeep"), "w", encoding="utf-8") as f:
            f.write("")
        with open(os.path.join(fake_src_backend, "plugins", "private_sample_plugin", "helper.py"), "w", encoding="utf-8") as f:
            f.write("# private\n")
        _copy_clean_backend(fake_src_backend, fake_dst_backend)
        check(
            "_copy_clean_backend excludes private plugin subfolders",
            os.path.exists(os.path.join(fake_dst_backend, "plugins", "README.md"))
            and not os.path.exists(os.path.join(fake_dst_backend, "plugins", "private_sample_plugin")),
        )

        clean_zip = os.path.join(tmpdir, "clean.zip")
        with zipfile.ZipFile(clean_zip, "w") as zf:
            zf.writestr("pkg/backend/app.py", "ok")
            zf.writestr("pkg/backend/.env.example", "GEMINI_API_KEY=\n")
            zf.writestr("pkg/backend/plugins/README.md", "ok")
            zf.writestr("pkg/python/Lib/site-packages/demo-7ddb05b5.dll", "bin")
        _assert_clean_archive(clean_zip)

        tainted_zip = os.path.join(tmpdir, "tainted.zip")
        with zipfile.ZipFile(tainted_zip, "w") as zf:
            zf.writestr("pkg/backend/plugins/private_sample_plugin/helper.py", "leak")
        caught_leak = False
        try:
            _assert_clean_archive(tainted_zip)
        except RuntimeError:
            caught_leak = True
        check("_assert_clean_archive aborts on leaked plugin file", caught_leak)

        env_tainted_zip = os.path.join(tmpdir, "env_tainted.zip")
        with zipfile.ZipFile(env_tainted_zip, "w") as zf:
            zf.writestr("pkg/backend/.env.local", "SECRET=1\n")
        caught_env_leak = False
        try:
            _assert_clean_archive(env_tainted_zip)
        except RuntimeError:
            caught_env_leak = True
        check("_assert_clean_archive blocks .env.local while allowing .env.example", caught_env_leak)

        # 6e. Plugin .zip install / validation / uninstall API + Inno Setup script presence
        no_ack_buf = io.BytesIO()
        with zipfile.ZipFile(no_ack_buf, "w") as zf:
            zf.writestr("demo_plug/plugin.py", "def register(ctx):\n    pass\n")
        no_ack_res = client.post(
            "/api/plugins/install",
            files={"file": ("demo_plug.zip", no_ack_buf.getvalue(), "application/zip")},
            data={"acknowledged_warning": "false"},
        )
        check("POST /api/plugins/install rejects unacknowledged warning", no_ack_res.status_code == 400)

        slip_buf = io.BytesIO()
        with zipfile.ZipFile(slip_buf, "w") as zf:
            zf.writestr("../../evil.py", "print('x')\n")
        slip_res = client.post(
            "/api/plugins/install",
            files={"file": ("slip.zip", slip_buf.getvalue(), "application/zip")},
            data={"acknowledged_warning": "true"},
        )
        check("POST /api/plugins/install blocks zip-slip path traversal", slip_res.status_code == 400)

        bad_syntax_buf = io.BytesIO()
        with zipfile.ZipFile(bad_syntax_buf, "w") as zf:
            zf.writestr("bad_plug/plugin.py", "def register(:\n")
        bad_syntax_res = client.post(
            "/api/plugins/install",
            files={"file": ("bad_plug.zip", bad_syntax_buf.getvalue(), "application/zip")},
            data={"acknowledged_warning": "true"},
        )
        check("POST /api/plugins/install rejects broken syntax plugin.py", bad_syntax_res.status_code == 400)

        valid_zip_buf = io.BytesIO()
        with zipfile.ZipFile(valid_zip_buf, "w") as zf:
            zf.writestr("demo_plug/plugin.py", "def register(ctx):\n    ctx.register_metadata(name='Demo Plug')\n")
        ok_res = client.post(
            "/api/plugins/install",
            files={"file": ("demo_plug.zip", valid_zip_buf.getvalue(), "application/zip")},
            data={"acknowledged_warning": "true"},
        )
        installed_entry = os.path.join(paths.plugins_dir, "demo_plug", "plugin.py")
        check(
            "POST /api/plugins/install extracts valid single-folder plugin",
            ok_res.status_code == 200 and ok_res.json().get("plugin_id") == "demo_plug" and os.path.isfile(installed_entry),
        )

        root_zip_buf = io.BytesIO()
        with zipfile.ZipFile(root_zip_buf, "w") as zf:
            zf.writestr("plugin.py", "def register(ctx):\n    ctx.register_metadata(name='Root Plug')\n")
        ok_root_res = client.post(
            "/api/plugins/install",
            files={"file": ("root_plug.zip", root_zip_buf.getvalue(), "application/zip")},
            data={"acknowledged_warning": "true"},
        )
        installed_root_entry = os.path.join(paths.plugins_dir, "root_plug", "plugin.py")
        check(
            "POST /api/plugins/install extracts valid root-level plugin using ZIP stem",
            ok_root_res.status_code == 200 and ok_root_res.json().get("plugin_id") == "root_plug" and os.path.isfile(installed_root_entry),
        )

        del_demo = client.delete("/api/plugins/demo_plug")
        del_root = client.delete("/api/plugins/root_plug")
        del_bad = client.delete("/api/plugins/bad!id")
        check(
            "DELETE /api/plugins/{id} cleans installed plugins and rejects bad ids",
            del_demo.status_code == 200
            and del_root.status_code == 200
            and del_bad.status_code == 400
            and not os.path.exists(os.path.join(paths.plugins_dir, "demo_plug"))
            and not os.path.exists(os.path.join(paths.plugins_dir, "root_plug")),
        )

        iss_path = os.path.join(os.path.dirname(BACKEND_DIR), "installer", "gm_assistant.iss")
        iss_txt = open(iss_path, encoding="utf-8").read() if os.path.exists(iss_path) else ""
        check(
            "Inno Setup installer script exists with safe user-scope defaults",
            "PrivilegesRequired=lowest" in iss_txt
            and "AppId=" in iss_txt
            and "GM_Assistant.bat" in iss_txt
            and "[UninstallDelete]" in iss_txt
            and "CurUninstallStepChanged" in iss_txt
            and "MB_DEFBUTTON2" in iss_txt
            and "IDNO" in iss_txt,
        )

        # 6b. Audio portable support, Whisper model selection, Discord optional guard, & docs accuracy
        check(
            "opt_packages_dir exists and is registered on sys.path",
            os.path.isdir(paths.opt_packages_dir) and paths.opt_packages_dir in sys.path,
        )

        from services.whisper_service import get_recommended_whisper_model
        whisper_src_path = os.path.join(BACKEND_DIR, "services", "whisper_service.py")
        whisper_src = open(whisper_src_path, encoding="utf-8").read()
        check(
            "Whisper model helper selects large-v3 on CUDA, small on CPU, and has zero personal uv cache paths",
            get_recommended_whisper_model(True) == "large-v3"
            and get_recommended_whisper_model(False) == "small"
            and "uv\\cache" not in whisper_src
            and "archive-v0" not in whisper_src,
        )

        import importlib
        import services.discord_bot as discord_bot_mod
        orig_pydub = sys.modules.get("pydub", ...)
        sys.modules["pydub"] = None  # type: ignore[assignment]
        try:
            reloaded_dbot = importlib.reload(discord_bot_mod)
            join_res = reloaded_dbot.discord_bot_manager.join_voice_channel("camp_1", "123456789012345678")
            check(
                "discord_bot imports and fails gracefully without optional pydub/pycord packages",
                (not reloaded_dbot.HAS_PYDUB) and (join_res.get("success") is False),
            )
        finally:
            if orig_pydub is ...:
                sys.modules.pop("pydub", None)
            else:
                sys.modules["pydub"] = orig_pydub
            importlib.reload(discord_bot_mod)

        audio_status_res = client.get("/api/ingest/audio-module-status")
        audio_status_json = audio_status_res.json() if audio_status_res.status_code == 200 else {}
        check(
            "GET /api/ingest/audio-module-status exposes recommended_model and install_error",
            audio_status_res.status_code == 200
            and "recommended_model" in audio_status_json
            and "install_error" in audio_status_json,
        )

        bpr_path = os.path.join(os.path.dirname(BACKEND_DIR), "scripts", "build_portable_release.py")
        bpr_txt = open(bpr_path, encoding="utf-8").read() if os.path.exists(bpr_path) else ""
        check(
            "build_portable_release bundles pip wheel for embeddable portable runtime",
            '"pip"' in bpr_txt and "Installing pip wheel into" in bpr_txt and "if errorlevel 1 pause" in bpr_txt,
        )

        shut_ok = client.post("/api/system/shutdown?dry_run=true")
        shut_evil = client.post(
            "/api/system/shutdown?dry_run=true",
            headers={"Origin": "https://evil.example"},
        )
        check(
            "POST /api/system/shutdown allows localhost dry-run and blocks cross-origin",
            shut_ok.status_code == 200
            and shut_ok.json().get("success") is True
            and shut_ok.json().get("dry_run") is True
            and shut_evil.status_code == 403,
        )

        readme_path = os.path.join(os.path.dirname(BACKEND_DIR), "README.md")
        readme_txt = open(readme_path, encoding="utf-8").read() if os.path.exists(readme_path) else ""
        free_table_section = readme_txt.split("#### Free Gemini API Key", 1)[1].split("### 2.", 1)[0] if "#### Free Gemini API Key" in readme_txt else ""
        check(
            "README Free Tier table reflects core features and Battle Map Builder (BETA)",
            "D&D Beyond importer" not in free_table_section and "Battle Map Builder (BETA)" in free_table_section,
        )

        # 7. Agent diagnostic tools + Character Sheet Importer + Open Rules + Plugin SDK + Public Snapshot
        db = SessionLocal()
        try:
            c = Campaign(id=uuid.uuid4(), name="__ci_smoke_camp__", party_level="3", active_ruleset="5e (2024 — SRD 5.2)")
            db.add(c)
            db.commit()
            cid = str(c.id)
            mgr = CampaignDbManager(cid, db)
            app_info = mgr.get_app_info()
            diag = mgr.get_system_diagnostic_summary()
            check(
                "get_app_info includes Opt-In & Manual Modules without duplicate wizard line or stale branding",
                "Opt-In & Manual Modules" in app_info
                and "Active AI Models" in app_info
                and app_info.count("Campaign Catch-Up Wizard") == 1
                and "Antigravity Dark Fantasy Interface" not in app_info,
            )
            check("get_system_diagnostic_summary includes models, backups & plugins", "Active Models" in diag and "SQLite Backups" in diag and "Local Plugins" in diag)

            if pl_json.get("disabled"):
                app_route_paths = set(app.openapi().get("paths", {}).keys())
                smith_tool_names = [getattr(t, "__name__", "") for t in mgr.get_tools("the_smith")]
                check(
                    "core-only mode excludes pdf export routes and tools",
                    "/api/campaigns/{campaign_id}/rulebooks/export-pdf" not in app_route_paths
                    and "/api/campaigns/{campaign_id}/rulebooks/printable" not in app_route_paths
                    and "/api/campaigns/{campaign_id}/players/import-sheet" in app_route_paths
                    and "/api/campaigns/{campaign_id}/players/import-json" in app_route_paths
                    and "export_rulebook_pdf" not in smith_tool_names
                    and "import_player_character_json" in smith_tool_names,
                )

            # 7b. Character Sheet Importer (JSON & Markdown preview + batch upsert + in-place update)
            sample_pc_json = json.dumps({
                "build": {
                    "name": "Seraphina",
                    "ancestry": "Elf",
                    "class": "Wizard",
                    "level": 4,
                    "money": {"gp": 42},
                    "equipment": [["Spellbook"], ["Staff"]],
                }
            }).encode("utf-8")
            preview_json = client.post(
                f"/api/campaigns/{cid}/players/import-sheet",
                files={"file": ("seraphina.json", sample_pc_json, "application/json")},
                data={"dry_run": "true", "update_existing": "true"},
            )
            check(
                "POST /players/import-sheet previews JSON character sheet",
                preview_json.status_code == 200
                and len(preview_json.json().get("players", [])) == 1
                and preview_json.json()["players"][0]["character_name"] == "Seraphina"
                and preview_json.json()["players"][0]["match_action"] == "create",
                preview_json.text,
            )

            md_sheet = b"Seraphina, Wizard 4, Elf, @sera\n"
            preview_md = client.post(
                f"/api/campaigns/{cid}/players/import-sheet",
                files={"file": ("party.md", md_sheet, "text/markdown")},
                data={"dry_run": "true", "update_existing": "true"},
            )
            check(
                "POST /players/import-sheet previews Markdown roster",
                preview_md.status_code == 200 and len(preview_md.json().get("players", [])) == 1,
                preview_md.text,
            )

            commit_1 = client.post(
                f"/api/campaigns/{cid}/players/import-json",
                json={
                    "players": [{
                        "character_name": "Seraphina",
                        "race": "Elf",
                        "class_level": "Wizard 4",
                        "subclasses": "Evocation",
                        "gold": 42.0,
                        "inventory": ["Spellbook", "Staff"],
                        "dossier_notes": "Arcane scholar from the spire.",
                    }],
                    "update_existing": True,
                },
            )
            commit_2 = client.post(
                f"/api/campaigns/{cid}/players/import-json",
                json={
                    "players": [{
                        "character_name": "Seraphina",
                        "race": "Elf",
                        "class_level": "Wizard 5",
                        "gold": 95.0,
                        "dossier_notes": "Reached level 5 at the spire.",
                    }],
                    "update_existing": True,
                },
            )
            check(
                "POST /players/import-json creates then updates PC in-place",
                commit_1.status_code == 200
                and commit_1.json().get("created") == 1
                and commit_2.status_code == 200
                and commit_2.json().get("updated") == 1
                and commit_2.json()["players"][0]["class_level"] == "Wizard 5",
            )

            # 7c. Open rules lookup across SRD 5.1/5.2/PF2e & legacy alias
            rules_52 = os.path.join(BACKEND_DIR, "data", "rules", "srd_5_2_core.json")
            if os.path.exists(rules_52):
                out_52 = mgr.lookup_rule("grapple")
                out_legacy = mgr.lookup_rule("grapple", system="D&D 5.5e (2024 Revision)")
                out_51 = mgr.lookup_rule("grapple", system="5e (2014 — SRD 5.1)")
                out_pf = mgr.lookup_rule("grapple", system="Pathfinder 2e Remaster (ORC)")
                check(
                    "lookup_rule works across SRD 5.2, SRD 5.1, PF2e ORC & legacy alias",
                    "OFFICIAL RULE REFERENCE" in out_52
                    and "OFFICIAL RULE REFERENCE" in out_legacy
                    and "OFFICIAL RULE REFERENCE" in out_51
                    and "OFFICIAL RULE REFERENCE" in out_pf,
                )

            # 7d. Neutral example plugin loads cleanly via PluginManager
            from fastapi import FastAPI
            from services.plugin_manager import PluginManager

            examples_root = os.path.join(os.path.dirname(BACKEND_DIR), "examples")
            ex_mgr = PluginManager(plugins_dir=Path(examples_root))
            ex_app = FastAPI()
            prev_disable = os.environ.pop("GM_ASSISTANT_DISABLE_PLUGINS", None)
            try:
                loaded_ex = ex_mgr.load_plugins(ex_app)
            finally:
                if prev_disable is not None:
                    os.environ["GM_ASSISTANT_DISABLE_PLUGINS"] = prev_disable
            ex_tools = [getattr(t, "__name__", "") for t in ex_mgr.get_agent_tools("the_smith", mgr)]
            check(
                "examples/sample_compendium_plugin loads cleanly and injects Smith tool",
                any(p.get("id") == "sample_compendium_plugin" for p in loaded_ex)
                and not ex_mgr.get_plugin_errors()
                and "lookup_sample_homebrew" in ex_tools,
                str(ex_mgr.get_plugin_errors()),
            )

            # 7e. Public snapshot exporter passes leak audit
            from export_public_snapshot import export_snapshot
            snap_dir = Path(tmpdir) / "public_snapshot_probe"
            snap_count = export_snapshot(snap_dir)
            check(
                "export_public_snapshot succeeds cleanly and omits private installer workflow",
                snap_count > 10
                and (snap_dir / "backend" / "app.py").is_file()
                and not (snap_dir / ".github" / "workflows" / "release_portable.yml").exists(),
            )

            # 7f. Multi-key named vault & strict per-campaign opt-in
            from services.keychain import resolve_campaign_api_key
            prev_global_gem = os.environ.get("GEMINI_API_KEY")
            os.environ["GEMINI_API_KEY"] = "AIzaGlobalEnvShouldNotAutoApply9999"
            try:
                v_free = client.post(
                    "/api/campaigns/vault/api-keys",
                    json={"api_key": "AIzaFreeTierKey0001", "label": "Free Tier"},
                )
                v_paid = client.post(
                    "/api/campaigns/vault/api-keys",
                    json={"api_key": "AIzaPaidBillingKey0002", "label": "Paid Key"},
                )
                v_list = client.get("/api/campaigns/vault/api-keys")
                list_txt = json.dumps(v_list.json())
                check(
                    "vault saves named profiles and returns masked hints without raw secrets",
                    v_free.status_code == 200
                    and v_paid.status_code == 200
                    and v_list.status_code == 200
                    and len(v_list.json().get("profiles") or []) >= 2
                    and "AIzaFreeTierKey0001" not in list_txt
                    and "AIzaPaidBillingKey0002" not in list_txt
                    and "...0001" in list_txt
                    and "...0002" in list_txt,
                )

                free_id = v_free.json()["profile"]["id"]
                paid_id = v_paid.json()["profile"]["id"]

                status_unlinked = client.get(f"/api/campaigns/{c.id}/settings/status")
                wiz_status = client.get("/api/campaigns/wizard/provider-status")
                check(
                    "unlinked campaign stays Offline even with env & vault keys present",
                    status_unlinked.status_code == 200
                    and status_unlinked.json().get("api_key_configured") is False
                    and resolve_campaign_api_key(c) == ""
                    and wiz_status.status_code == 200
                    and wiz_status.json().get("gemini_configured") is False,
                )

                attach_free = client.post(
                    f"/api/campaigns/{c.id}/settings/api_key",
                    json={"profile_id": free_id},
                )
                db.expire_all()
                c_ref = db.query(Campaign).filter_by(id=c.id).first()
                resolved_free = resolve_campaign_api_key(c_ref)

                swap_paid = client.post(
                    f"/api/campaigns/{c.id}/settings/api_key",
                    json={"profile_id": paid_id},
                )
                db.expire_all()
                c_ref = db.query(Campaign).filter_by(id=c.id).first()
                resolved_paid = resolve_campaign_api_key(c_ref)

                disc_res = client.post(
                    f"/api/campaigns/{c.id}/settings/api_key",
                    json={"clear": True},
                )
                db.expire_all()
                c_ref = db.query(Campaign).filter_by(id=c.id).first()
                status_after_disc = client.get(f"/api/campaigns/{c.id}/settings/status")
                check(
                    "campaign attaches, swaps Free/Paid profiles, and disconnects back to Offline",
                    attach_free.status_code == 200
                    and resolved_free == "AIzaFreeTierKey0001"
                    and swap_paid.status_code == 200
                    and resolved_paid == "AIzaPaidBillingKey0002"
                    and disc_res.status_code == 200
                    and resolve_campaign_api_key(c_ref) == ""
                    and status_after_disc.json().get("api_key_configured") is False
                    and len(status_after_disc.json().get("vault_profiles") or []) >= 2,
                )

                client.post(f"/api/campaigns/{c.id}/settings/api_key", json={"profile_id": paid_id})
                del_paid = client.delete(f"/api/campaigns/vault/api-keys/{paid_id}")
                del_free = client.delete(f"/api/campaigns/vault/api-keys/{free_id}")
                db.expire_all()
                c_ref = db.query(Campaign).filter_by(id=c.id).first()
                check(
                    "deleting vault profile removes secret and unlinks referencing campaigns",
                    del_paid.status_code == 200
                    and del_paid.json().get("unlinked_campaigns") == 1
                    and del_free.status_code == 200
                    and resolve_campaign_api_key(c_ref) == "",
                )

                # 7g. Offline chat responses explain missing API key setup across all 3 agents + Smith local lookup
                chat_lm = client.post(f"/api/chat/{c.id}/loremaster", json={"content": "Tell me about the ruins"})
                chat_sm = client.post(f"/api/chat/{c.id}/the_smith", json={"content": "how does the grappled condition work?"})
                chat_ar = client.post(f"/api/chat/{c.id}/the_artist", json={"content": "Draw a goblin"})
                lm_txt = chat_lm.json().get("content", "") if chat_lm.status_code == 200 else ""
                sm_txt = chat_sm.json().get("content", "") if chat_sm.status_code == 200 else ""
                ar_txt = chat_ar.json().get("content", "") if chat_ar.status_code == 200 else ""
                check(
                    "offline agents show clear key-setup guide and Smith appends local SRD rule",
                    chat_lm.status_code == 200
                    and chat_sm.status_code == 200
                    and chat_ar.status_code == 200
                    and "The Loremaster is currently inactive" in lm_txt
                    and "Save & Attach" in lm_txt
                    and "The Smith is currently inactive" in sm_txt
                    and "Save & Attach" in sm_txt
                    and "OFFICIAL RULE REFERENCE" in sm_txt
                    and "The Artist is currently inactive" in ar_txt
                    and "Save & Attach" in ar_txt,
                )

                # 7h. Chat api_error banner classification without leaking raw secret/error strings
                from routes.chat import get_fallback_response

                auth_banner = get_fallback_response(
                    "the_smith",
                    "hello",
                    c.name,
                    db,
                    c.id,
                    offline_reason="api_error",
                    error_details="401 API_KEY_INVALID AIzaSecretLeakSentinel999",
                )
                outage_banner = get_fallback_response(
                    "loremaster",
                    "hello",
                    c.name,
                    db,
                    c.id,
                    offline_reason="api_error",
                    error_details="503 UNAVAILABLE internal-trace-token",
                )
                check(
                    "get_fallback_response classifies auth vs 503 errors without leaking raw error text",
                    "Key Rejected" in auth_banner
                    and "AIzaSecretLeakSentinel999" not in auth_banner
                    and "Temporary Gemini Service / Network Error" in outage_banner
                    and "internal-trace-token" not in outage_banner,
                )

                with open(os.path.join(os.path.dirname(BACKEND_DIR), "scripts", "build_portable_release.py"), "r", encoding="utf-8") as bf:
                    build_script_text = bf.read()
                check(
                    "portable ZIP bundle explicitly labeled win64-portable-no-installer",
                    "win64-portable-no-installer" in build_script_text,
                )

                # 7i. Offline Loremaster answers matching local SQLite campaign lore while keeping clean unmatched fallback
                from db.models import Entity as SmokeEntity, MajorCampaignInfo as SmokeMajorInfo

                smoke_npc = SmokeEntity(
                    campaign_id=c.id,
                    name="Fennick Copperwhistle",
                    status="Active",
                    description="An eccentric clockwork archivist of Oakhaven.",
                )
                smoke_lore = SmokeMajorInfo(
                    campaign_id=c.id,
                    title="The Sunless Pact",
                    category="Key Lore",
                    content="An ancient treaty sealed beneath the Sunken Observatory.",
                )
                db.add(smoke_npc)
                db.add(smoke_lore)
                db.commit()

                lm_match = client.post(f"/api/chat/{c.id}/loremaster", json={"content": "Who is Fennick and what is the Sunless Pact?"})
                lm_overview = client.post(f"/api/chat/{c.id}/loremaster", json={"content": "Tell me about this campaign so far?"})
                lm_describe = client.post(f"/api/chat/{c.id}/loremaster", json={"content": "Can you describe the current campaign to me?"})
                lm_unmatched = client.post(f"/api/chat/{c.id}/loremaster", json={"content": "Tell me about completely unrelated clouds"})
                lm_match_txt = lm_match.json().get("content", "") if lm_match.status_code == 200 else ""
                lm_overview_txt = lm_overview.json().get("content", "") if lm_overview.status_code == 200 else ""
                lm_describe_txt = lm_describe.json().get("content", "") if lm_describe.status_code == 200 else ""
                lm_unmatched_txt = lm_unmatched.json().get("content", "") if lm_unmatched.status_code == 200 else ""
                check(
                    "offline Loremaster appends matched & broad campaign overview lore and omits filler when unmatched",
                    lm_match.status_code == 200
                    and "The Loremaster is currently inactive" in lm_match_txt
                    and "Save & Attach" in lm_match_txt
                    and "Offline Campaign Lore (Found Locally)" in lm_match_txt
                    and "Fennick Copperwhistle" in lm_match_txt
                    and "The Sunless Pact" in lm_match_txt
                    and lm_overview.status_code == 200
                    and "Offline Campaign Lore (Found Locally)" in lm_overview_txt
                    and "The Sunless Pact" in lm_overview_txt
                    and "Fennick Copperwhistle" in lm_overview_txt
                    and lm_describe.status_code == 200
                    and "Offline Campaign Lore (Found Locally)" in lm_describe_txt
                    and "The Sunless Pact" in lm_describe_txt
                    and lm_unmatched.status_code == 200
                    and "The Loremaster is currently inactive" in lm_unmatched_txt
                    and "Offline Campaign Lore (Found Locally)" not in lm_unmatched_txt,
                )

                with open(os.path.join(BACKEND_DIR, "db", "database.py"), "r", encoding="utf-8") as dbf:
                    db_py = dbf.read()
                with open(os.path.join(BACKEND_DIR, "routes", "chat.py"), "r", encoding="utf-8") as cf:
                    chat_py = cf.read()
                user_msg_block = chat_py.split("db.add(user_msg)", 1)[1][:120]
                check(
                    "SQLite sets busy_timeout and send_chat_message commits user_msg before Gemini call",
                    "busy_timeout=30000" in db_py
                    and '"timeout": 30' in db_py
                    and "db.commit()" in user_msg_block
                    and "db.flush()" not in user_msg_block,
                )

                # 7j. Desktop icon, web favicons, HTML links, HTTP /static/favicon.png, and default desktopicon
                root_dir = os.path.dirname(BACKEND_DIR)
                with open(os.path.join(BACKEND_DIR, "static", "index.html"), "r", encoding="utf-8") as idx_f:
                    idx_html = idx_f.read()
                with open(os.path.join(root_dir, "installer", "gm_assistant.iss"), "r", encoding="utf-8") as iss_f:
                    iss_text = iss_f.read()
                fav_png_res = client.get("/static/favicon.png")
                fav_ico_res = client.get("/static/favicon.ico")
                desktop_task_line = next(
                    (ln for ln in iss_text.splitlines() if 'Name: "desktopicon"' in ln),
                    "",
                )
                check(
                    "desktop icon, web favicons, HTML favicon links, and default desktop shortcut wired",
                    os.path.exists(os.path.join(root_dir, "installer", "app_icon.ico"))
                    and os.path.exists(os.path.join(BACKEND_DIR, "static", "favicon.ico"))
                    and os.path.exists(os.path.join(BACKEND_DIR, "static", "favicon.png"))
                    and '<link rel="icon"' in idx_html
                    and fav_png_res.status_code == 200
                    and fav_ico_res.status_code == 200
                    and bool(desktop_task_line)
                    and "unchecked" not in desktop_task_line.lower(),
                )

                # 7k. Upgraded Starter Campaign showcase assets, starred vs unstarred mix, battle map, & size budget
                starter_path = os.path.join(root_dir, "Starter Campaign.json")
                with open(starter_path, "r", encoding="utf-8") as sf:
                    starter = json.load(sf)
                st_entities = starter.get("entities") or []
                st_nodes = starter.get("story_nodes") or []
                st_maps = starter.get("battle_maps") or []
                st_camp = starter.get("campaign") or {}
                starter_text = json.dumps(starter)
                import re as _re

                asset_urls = set(_re.findall(r"/static/starter_assets/[A-Za-z0-9_.\-]+", starter_text))
                assets_dir = os.path.join(BACKEND_DIR, "static", "starter_assets")
                assets_ok = bool(asset_urls) and all(
                    os.path.exists(os.path.join(BACKEND_DIR, u.lstrip("/").replace("/", os.sep)))
                    for u in asset_urls
                )
                assets_total_bytes = sum(
                    os.path.getsize(os.path.join(assets_dir, fn))
                    for fn in os.listdir(assets_dir)
                ) if os.path.isdir(assets_dir) else 0
                bs_data = json.loads(st_camp.get("brainstorm_state") or "{}")
                bs_cards = bs_data.get("cards") or []
                pb_cards = ((starter.get("prep_boards") or [{}])[0]).get("cards") or []
                with open(os.path.join(BACKEND_DIR, "static", "app.js"), "r", encoding="utf-8") as af:
                    app_js_text = af.read()
                with open(os.path.join(root_dir, "NOTICES.md"), "r", encoding="utf-8") as nf:
                    notices_text = nf.read()
                check(
                    "Starter Campaign showcase has starred/unstarred contrast, linked prep cards, battle map, world map, and <=1.5MB assets",
                    any(e.get("is_major") is True for e in st_entities)
                    and any(e.get("is_major") is False for e in st_entities)
                    and any(n.get("is_major") is True for n in st_nodes)
                    and any(n.get("is_major") is False for n in st_nodes)
                    and any(n.get("region") == "Party Assets" for n in st_nodes)
                    and len(starter.get("companions") or []) >= 1
                    and bool(st_camp.get("world_map_url"))
                    and bool((st_camp.get("extracted_map_data") or {}).get("cities_and_settlements"))
                    and len(st_maps) >= 1
                    and bool(st_maps[0].get("image_url"))
                    and bool(st_maps[0].get("sketch_data_url"))
                    and len(bs_cards) >= 2
                    and bool(bs_cards[0].get("monsters"))
                    and bool(bs_cards[1].get("monsters"))
                    and len(pb_cards) >= 2
                    and bool(pb_cards[0].get("monsters"))
                    and bool(pb_cards[1].get("monsters"))
                    and any(bool((e.get("stat_block") or {}).get("vtt_markdown")) for e in st_entities)
                    and ".btn-attach-bestiary-monster" in app_js_text
                    and "AboveVTT" in notices_text
                    and assets_ok
                    and 0 < assets_total_bytes <= 1_572_864,
                    f"bytes={assets_total_bytes}, urls={sorted(asset_urls)}",
                )
            finally:
                if prev_global_gem is not None:
                    os.environ["GEMINI_API_KEY"] = prev_global_gem
                else:
                    os.environ.pop("GEMINI_API_KEY", None)

            db.delete(c)
            db.commit()
        finally:
            db.close()
    finally:
        if engine is not None:
            engine.dispose()
        shutil.rmtree(tmpdir, ignore_errors=True)

    failed = [name for name, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} smoke checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
