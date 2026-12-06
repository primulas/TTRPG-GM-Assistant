import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

import json
import socket
import sys
import os
import threading
import time
import urllib.parse
from typing import Dict, Any, List, Optional
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from services.app_paths import (
    get_app_paths,
    backup_sqlite_before_migration,
    get_latest_backup_info,
)

_startup_paths = get_app_paths()
_startup_paths.ensure_dirs()
if _startup_paths.opt_packages_dir not in sys.path:
    sys.path.insert(0, _startup_paths.opt_packages_dir)


def _read_changelog_version_early() -> str:
    changelog_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "changelog.json")
    if os.path.exists(changelog_path):
        try:
            with open(changelog_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and data.get("current_version"):
                    return str(data["current_version"])
        except Exception:
            pass
    return "1.3.2"


def _resolve_active_sqlite_path() -> Optional[str]:
    db_url = os.getenv("DATABASE_URL", "")
    if db_url.startswith("sqlite:///"):
        raw = db_url[len("sqlite:///"):]
        if raw.startswith("./"):
            return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), raw[2:]))
        return raw
    if not db_url:
        return _startup_paths.db_path
    return None


_active_sqlite_path = _resolve_active_sqlite_path()
if _active_sqlite_path and os.path.abspath(_active_sqlite_path) == os.path.abspath(_startup_paths.db_path):
    try:
        _bk = backup_sqlite_before_migration(
            _startup_paths.db_path,
            _startup_paths.backups_dir,
            _read_changelog_version_early(),
        )
        if _bk:
            print(f"Pre-migration DB backup created: {_bk}")
    except Exception as _bk_err:
        print(f"Warning: Pre-migration DB backup failed: {_bk_err}")

from db.database import engine, Base, migrate_db_columns
import db.models  # Register all models on Base metadata
Base.metadata.create_all(bind=engine)
migrate_db_columns()

def check_sqlite_schema():
    import sqlite3
    try:
        db_path = _resolve_active_sqlite_path() or _startup_paths.db_path
        if not os.path.exists(db_path):
            return
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        def table_exists(tbl_name: str) -> bool:
            cursor.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl_name,))
            return cursor.fetchone() is not None

        if table_exists("chat_messages"):
            cursor.execute("PRAGMA table_info(chat_messages)")
            cols = [c[1] for c in cursor.fetchall()]
            if "error_details" not in cols:
                cursor.execute("ALTER TABLE chat_messages ADD COLUMN error_details TEXT")
                conn.commit()
                print("Schema sync: Added error_details column to chat_messages.")
            
        if table_exists("campaigns"):
            cursor.execute("PRAGMA table_info(campaigns)")
            campaign_cols = [c[1] for c in cursor.fetchall()]
            if "forge_state" not in campaign_cols:
                cursor.execute("ALTER TABLE campaigns ADD COLUMN forge_state TEXT")
                conn.commit()
                print("Schema sync: Added forge_state column to campaigns.")
            if "world_map_url" not in campaign_cols:
                cursor.execute("ALTER TABLE campaigns ADD COLUMN world_map_url TEXT")
                conn.commit()
                print("Schema sync: Added world_map_url column to campaigns.")
            if "extracted_map_data" not in campaign_cols:
                cursor.execute("ALTER TABLE campaigns ADD COLUMN extracted_map_data TEXT")
                conn.commit()
                print("Schema sync: Added extracted_map_data column to campaigns.")
            if "cloud_storage_config" not in campaign_cols:
                cursor.execute("ALTER TABLE campaigns ADD COLUMN cloud_storage_config JSON")
                conn.commit()
                print("Schema sync: Added cloud_storage_config column to campaigns.")

        if table_exists("preset_directives"):
            cursor.execute("PRAGMA table_info(preset_directives)")
            preset_cols = [c[1] for c in cursor.fetchall()]
            if "system_tag" not in preset_cols:
                cursor.execute("ALTER TABLE preset_directives ADD COLUMN system_tag TEXT DEFAULT 'Any'")
                conn.commit()
                print("Schema sync: Added system_tag column to preset_directives.")

        if table_exists("entities"):
            cursor.execute("PRAGMA table_info(entities)")
            entity_cols = [c[1] for c in cursor.fetchall()]
            if "description" not in entity_cols:
                cursor.execute("ALTER TABLE entities ADD COLUMN description TEXT")
                conn.commit()
                print("Schema sync: Added description column to entities.")

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='prep_boards'")
        if not cursor.fetchone():
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS prep_boards (
                    id CHAR(36) PRIMARY KEY,
                    campaign_id CHAR(36) NOT NULL,
                    title VARCHAR(255) NOT NULL,
                    notes TEXT,
                    cards JSON,
                    compiled_one_pager TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP,
                    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS ix_prep_boards_campaign_id ON prep_boards (campaign_id)")
            conn.commit()
            print("Schema sync: Created prep_boards table.")

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='vtt_assets'")
        if not cursor.fetchone():
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS vtt_assets (
                    id CHAR(36) PRIMARY KEY,
                    campaign_id CHAR(36) NOT NULL,
                    name VARCHAR(255) NOT NULL,
                    asset_type VARCHAR(50) NOT NULL DEFAULT 'map_object',
                    description TEXT,
                    image_url TEXT,
                    token_url TEXT,
                    local_image_url TEXT,
                    local_token_url TEXT,
                    cloud_image_url TEXT,
                    cloud_token_url TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS ix_vtt_assets_campaign_id ON vtt_assets (campaign_id)")
            conn.commit()
            print("Schema sync: Created vtt_assets table.")

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='battle_maps'")
        if not cursor.fetchone():
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS battle_maps (
                    id CHAR(36) PRIMARY KEY,
                    campaign_id CHAR(36) NOT NULL,
                    prep_card_id VARCHAR(100),
                    name VARCHAR(255) NOT NULL,
                    grid_width INTEGER NOT NULL DEFAULT 32,
                    grid_height INTEGER NOT NULL DEFAULT 32,
                    grid_cell_size INTEGER NOT NULL DEFAULT 70,
                    art_style VARCHAR(50) NOT NULL DEFAULT 'inked_watercolor',
                    scene_prompt TEXT,
                    read_aloud_text TEXT,
                    palette_tags JSON,
                    stamps_data JSON,
                    layers_json JSON,
                    sketch_data_url TEXT,
                    image_url TEXT,
                    thumbnail_url TEXT,
                    batch_job_id VARCHAR(255),
                    batch_status VARCHAR(50) DEFAULT 'none',
                    candidate_images JSON,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP,
                    FOREIGN KEY(campaign_id) REFERENCES campaigns(id) ON DELETE CASCADE
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS ix_battle_maps_campaign_id ON battle_maps (campaign_id)")
            conn.commit()
            print("Schema sync: Created battle_maps table.")
            
        cursor.close()
        conn.close()

    except Exception as e:
        print(f"Error during SQLite schema sync: {e}")

check_sqlite_schema()

from services.keychain import keychain_service
try:
    migration_res = keychain_service.migrate_env_to_keychain()
    if migration_res.get("migrated"):
        print(f"OS Keyring migration: Successfully moved {migration_res['migrated']} to OS Credential Manager.")
except Exception as e:
    print(f"Error during OS Keyring migration: {e}")

static_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
os.makedirs(static_path, exist_ok=True)
os.makedirs(_startup_paths.uploads_dir, exist_ok=True)

import subprocess

def load_system_version_info() -> Dict[str, Any]:
    """Loads version metadata, structured changelog releases, launcher update state, and live Git telemetry."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(base_dir)
    changelog_path = os.path.join(base_dir, "data", "changelog.json")
    update_state_path = os.path.join(base_dir, "data", ".last_update_state.json")

    current_version = "1.4.0"
    releases: List[Dict[str, Any]] = []
    release_title = "TTRPG GM Assistant Release"
    release_date = "2026-10-27"

    if os.path.exists(changelog_path):
        try:
            with open(changelog_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    current_version = str(data.get("current_version") or current_version)
                    raw_releases = data.get("releases")
                    if isinstance(raw_releases, list):
                        releases = raw_releases
                        if len(releases) > 0 and isinstance(releases[0], dict):
                            release_title = str(releases[0].get("title") or release_title)
                            release_date = str(releases[0].get("date") or release_date)
        except Exception as e:
            print(f"Warning: Failed to read changelog.json: {e}")

    last_pull_state: Optional[Dict[str, Any]] = None
    if os.path.exists(update_state_path):
        try:
            with open(update_state_path, "r", encoding="utf-8-sig") as f:
                parsed_state = json.load(f)
                if isinstance(parsed_state, dict):
                    last_pull_state = parsed_state
        except Exception:
            last_pull_state = None

    git_commit: Optional[str] = None
    git_branch: Optional[str] = None
    recent_commits: List[Dict[str, str]] = []

    git_dir = os.path.join(repo_root, ".git")
    if os.path.exists(git_dir):
        try:
            commit_proc = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=2,
                check=False
            )
            if commit_proc.returncode == 0 and commit_proc.stdout.strip():
                git_commit = commit_proc.stdout.strip()

            branch_proc = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=2,
                check=False
            )
            if branch_proc.returncode == 0 and branch_proc.stdout.strip():
                git_branch = branch_proc.stdout.strip()

            log_proc = subprocess.run(
                ["git", "log", "-n", "20", "--pretty=format:%h|%ad|%s", "--date=short"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                 encoding="utf-8",
                errors="replace",
                timeout=2,
                check=False
            )
            if log_proc.returncode == 0 and log_proc.stdout.strip():
                for line in log_proc.stdout.strip().splitlines():
                    parts = line.split("|", 2)
                    if len(parts) == 3:
                        recent_commits.append({
                            "hash": parts[0].strip(),
                            "date": parts[1].strip(),
                            "subject": parts[2].strip()
                        })
        except Exception:
            pass

    return {
        "version": current_version,
        "release_title": release_title,
        "release_date": release_date,
        "git_commit": git_commit,
        "git_branch": git_branch,
        "last_pull_state": last_pull_state,
        "releases": releases,
        "recent_commits": recent_commits
    }

_initial_version_meta = load_system_version_info()

from routes import ingest, campaigns, assets, story, mechanics, chat, battle_maps
from services.plugin_manager import plugin_manager

app = FastAPI(
    title="TTRPG GM Assistant API",
    description="Backend services for tracking campaign encounters, narrative logs, players, and custom agent prompts.",
    version=_initial_version_meta.get("version", "1.4.0")
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
app.include_router(ingest.router)
app.include_router(ingest.discord_router)
app.include_router(campaigns.router)
app.include_router(assets.router)
app.include_router(story.router)
app.include_router(mechanics.router)
app.include_router(chat.router)
app.include_router(battle_maps.router)

# Mount user uploads first (so portable data-dir mounts work seamlessly under /static/uploads), then bundled static assets
app.mount("/static/uploads", StaticFiles(directory=_startup_paths.uploads_dir), name="static_uploads")
app.mount("/static", StaticFiles(directory=static_path), name="static")

# Discover and mount optional local plugins from backend/plugins/*
plugin_manager.load_plugins(app)

from fastapi.responses import FileResponse

import collections
import logging
import platform

class RollingLogBufferHandler(logging.Handler):
    """In-memory rolling buffer capturing recent application and server log lines for diagnostics."""
    def __init__(self, capacity: int = 60):
        super().__init__()
        self.buffer = collections.deque(maxlen=capacity)

    def emit(self, record):
        try:
            msg = self.format(record)
            self.buffer.append(msg)
        except Exception:
            pass

    def get_logs(self):
        return list(self.buffer)

log_buffer_handler = RollingLogBufferHandler(capacity=60)
log_buffer_handler.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S"))
logging.getLogger().addHandler(log_buffer_handler)
logging.getLogger("uvicorn").addHandler(log_buffer_handler)
logging.getLogger("uvicorn.error").addHandler(log_buffer_handler)
logging.getLogger("fastapi").addHandler(log_buffer_handler)

@app.get("/api/system/version")
async def get_system_version():
    """Returns the current application semantic version, structured changelog releases, and live Git metadata."""
    return load_system_version_info()

@app.get("/api/system/security-status")
async def get_system_security_status():
    """Returns the active status of native OS Keyring / Credential Manager storage."""
    return keychain_service.get_status()

@app.get("/api/system/diagnostic-snapshot")
async def get_diagnostic_snapshot():
    """Returns a sanitized system diagnostic snapshot with recent logs for issue reporting."""
    cuda_avail = False
    try:
        import ctranslate2
        cuda_avail = bool(ctranslate2.get_cuda_device_count() > 0)
    except Exception:
        pass

    keychain_backend = "Unknown"
    try:
        keychain_backend = keychain_service.get_status().get("backend_name", "Unknown")
    except Exception:
        pass

    ver_info = load_system_version_info()

    return {
        "app_version": ver_info.get("version", "1.4.0"),
        "git_commit": ver_info.get("git_commit") or "Unknown",
        "git_branch": ver_info.get("git_branch") or "Unknown",
        "platform": sys.platform,
        "os_release": platform.platform(),
        "python_version": sys.version.split()[0],
        "cpu_count": os.cpu_count() or 4,
        "hardware_mode": "NVIDIA CUDA (GPU)" if cuda_avail else "CPU (Throttled Safe Mode)",
        "keychain_backend": keychain_backend,
        "recent_logs": log_buffer_handler.get_logs()
    }

@app.get("/api/system/bug-report-config")
async def get_bug_report_config():
    """Returns the configured bug reporting proxy URL."""
    from config import settings
    return {
        "endpoint": settings.BUG_REPORT_PROXY_URL or "",
        "is_configured": bool(settings.BUG_REPORT_PROXY_URL)
    }

def _verify_local_origin(request: Request) -> None:
    """Reject cross-origin requests from non-local hosts before modifying local plugin files."""
    origin = request.headers.get("origin") or request.headers.get("referer")
    if origin:
        parsed = urllib.parse.urlparse(origin)
        host = (parsed.hostname or "").lower()
        if host not in ("localhost", "127.0.0.1", ""):
            raise HTTPException(status_code=403, detail="Cross-origin access is prohibited for plugin endpoints.")


@app.post("/api/system/shutdown")
async def shutdown_local_server(request: Request, dry_run: bool = False):
    """Cleanly shuts down the local GM Assistant server when invoked from localhost."""
    _verify_local_origin(request)
    client_host = (request.client.host if request.client else "").strip().lower()
    if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status_code=403, detail="Server shutdown is restricted to localhost clients.")

    if dry_run or os.getenv("GM_ASSISTANT_TEST_NO_EXIT", "").strip().lower() in ("1", "true", "yes"):
        return {"success": True, "dry_run": True, "message": "Shutdown dry-run verified."}

    def _delayed_exit():
        time.sleep(0.35)
        try:
            engine.dispose()
        except Exception:
            pass
        os._exit(0)

    threading.Thread(target=_delayed_exit, daemon=True).start()
    return {"success": True, "dry_run": False, "message": "TTRPG GM Assistant server is shutting down cleanly."}


@app.get("/api/plugins")
async def get_installed_plugins():
    """Returns metadata, writable install path, and frontend mount paths for active local plugins."""
    return {
        "disabled": plugin_manager.is_disabled(),
        "plugins": plugin_manager.list_plugins(),
        "errors": plugin_manager.get_plugin_errors(),
        "plugins_dir": str(plugin_manager.get_writable_plugins_dir()),
    }


@app.post("/api/plugins/install")
async def install_plugin_archive(
    request: Request,
    file: UploadFile = File(...),
    acknowledged_warning: bool = Form(False),
):
    """Safely validate and install a user-provided plugin .zip into the writable plugins directory."""
    _verify_local_origin(request)
    if not acknowledged_warning:
        raise HTTPException(
            status_code=400,
            detail="Please confirm the third-party plugin security warning before installing.",
        )

    raw_bytes = await file.read()
    try:
        result = plugin_manager.install_plugin_zip(raw_bytes, filename=file.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    result["plugins_disabled"] = plugin_manager.is_disabled()
    return result


@app.delete("/api/plugins/{plugin_id}")
async def remove_installed_plugin(plugin_id: str, request: Request):
    """Uninstall a plugin from the writable plugins directory."""
    _verify_local_origin(request)
    try:
        return plugin_manager.uninstall_plugin(plugin_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

@app.get("/api/system/runtime-status")
async def get_system_runtime_status(refresh: bool = False):
    """Returns active Gemini model registry status, release update availability, backup info, and opt-in modules."""
    from services.model_registry import model_registry
    from services.updater_service import check_for_updates, get_opt_in_modules_status

    paths = get_app_paths()
    ver_info = load_system_version_info()
    current_version = str(ver_info.get("version") or "1.0.0")

    if refresh:
        model_registry.refresh_if_stale(allow_network=True, force=True)

    return {
        "app_version": current_version,
        "install_mode": paths.mode,
        "data_dir": paths.data_dir,
        "python_version": sys.version.split()[0],
        "models": model_registry.get_status(),
        "updates": check_for_updates(current_version, allow_network=refresh, force=refresh),
        "backups": get_latest_backup_info(paths.backups_dir),
        "opt_in_modules": get_opt_in_modules_status(),
        "plugins_disabled": plugin_manager.is_disabled(),
        "plugins": plugin_manager.list_plugins(),
    }

@app.get("/")
async def root():
    return FileResponse(os.path.join(static_path, "index.html"))


def _pick_available_port(host: str, preferred_port: int = 8000, max_port: int = 8020) -> int:
    for port in range(preferred_port, max_port + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return preferred_port


def _open_browser_when_ready(host: str, port: int) -> None:
    """Poll the local health endpoint until listening, then open the user's browser."""
    import time
    import urllib.request
    import webbrowser

    connect_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    url = f"http://{connect_host}:{port}"
    probe_url = f"{url}/api/system/version"
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(probe_url, timeout=1.5) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.4)


if __name__ == "__main__":
    from services.model_registry import model_registry
    from services.updater_service import check_for_updates
    import threading

    # Background non-blocking refresh of remote models manifest & release cache
    threading.Thread(
        target=lambda: (
            model_registry.refresh_if_stale(allow_network=True),
            check_for_updates(_initial_version_meta.get("version", "1.0.0"), allow_network=True),
        ),
        daemon=True,
    ).start()

    lan_flag = "--lan" in sys.argv
    bind_host = "0.0.0.0" if lan_flag else (os.getenv("GM_ASSISTANT_HOST", "127.0.0.1").strip() or "127.0.0.1")
    pinned_port = (os.getenv("GM_ASSISTANT_PORT") or "").strip()
    if pinned_port.isdigit():
        bind_port = int(pinned_port)
    else:
        bind_port = _pick_available_port(bind_host, 8000, 8020)

    open_browser_flag = os.getenv("GM_ASSISTANT_OPEN_BROWSER", "").strip().lower() in ("1", "true", "yes")
    no_browser_flag = os.getenv("GM_ASSISTANT_NO_BROWSER", "").strip().lower() in ("1", "true", "yes")
    if open_browser_flag and not no_browser_flag:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(bind_host, bind_port),
            daemon=True,
        ).start()

    print(f"GM Assistant listening on http://{bind_host}:{bind_port} (mode={_startup_paths.mode})")
    uvicorn.run(
        "app:app",
        host=bind_host,
        port=bind_port,
        reload=False,
    )
