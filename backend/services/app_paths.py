"""Resolves runtime data, backup, cache, and upload paths for repo vs. portable builds."""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

APP_FOLDER_NAME = "TTRPG-GM-Assistant"
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(BACKEND_DIR)


@dataclass(frozen=True)
class AppPaths:
    """Resolved filesystem paths for the active execution mode."""

    mode: str
    data_dir: str
    db_path: str
    backups_dir: str
    uploads_dir: str
    chroma_dir: str
    saves_dir: str
    cache_dir: str
    plugins_dir: str
    opt_packages_dir: str

    def ensure_dirs(self) -> None:
        """Creates all writable runtime directories if they do not exist."""
        for path in (
            self.data_dir,
            self.backups_dir,
            self.uploads_dir,
            os.path.join(self.uploads_dir, "maps"),
            os.path.join(self.uploads_dir, "recordings"),
            self.chroma_dir,
            self.saves_dir,
            self.cache_dir,
            self.plugins_dir,
            self.opt_packages_dir,
        ):
            os.makedirs(path, exist_ok=True)


def _default_os_data_dir() -> str:
    if sys.platform == "win32":
        base = os.getenv("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, APP_FOLDER_NAME)
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~/Library/Application Support"), APP_FOLDER_NAME)
    xdg = os.getenv("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(xdg, APP_FOLDER_NAME)


def _resolve_db_path(base_dir: str) -> str:
    """Use gm_assistant.db by default, falling back to existing legacy dnd_assistant.db if present."""
    primary = os.path.join(base_dir, "gm_assistant.db")
    legacy = os.path.join(base_dir, "dnd_assistant.db")
    if not os.path.exists(primary) and os.path.exists(legacy):
        return legacy
    return primary


def get_app_paths() -> AppPaths:
    """Computes runtime storage paths from environment flags and install layout."""
    explicit_dir = (os.getenv("APP_DATA_DIR") or "").strip()
    portable_flag = (os.getenv("GM_ASSISTANT_PORTABLE") or "").strip().lower() in ("1", "true", "yes")
    has_git = os.path.exists(os.path.join(REPO_ROOT, ".git"))
    has_repo_db = (
        os.path.exists(os.path.join(BACKEND_DIR, "gm_assistant.db"))
        or os.path.exists(os.path.join(BACKEND_DIR, "dnd_assistant.db"))
    )

    use_portable = bool(explicit_dir) or portable_flag or (not has_git and not has_repo_db)
    if use_portable:
        data_dir = os.path.abspath(explicit_dir) if explicit_dir else os.path.abspath(_default_os_data_dir())
        return AppPaths(
            mode="portable",
            data_dir=data_dir,
            db_path=_resolve_db_path(data_dir),
            backups_dir=os.path.join(data_dir, "backups"),
            uploads_dir=os.path.join(data_dir, "uploads"),
            chroma_dir=os.path.join(data_dir, "chroma_db"),
            saves_dir=os.path.join(data_dir, "campaigns"),
            cache_dir=os.path.join(data_dir, "cache"),
            plugins_dir=os.path.join(data_dir, "plugins"),
            opt_packages_dir=os.path.join(data_dir, "opt_packages"),
        )

    return AppPaths(
        mode="repo",
        data_dir=BACKEND_DIR,
        db_path=_resolve_db_path(BACKEND_DIR),
        backups_dir=os.path.join(BACKEND_DIR, "data", "backups"),
        uploads_dir=os.path.join(BACKEND_DIR, "static", "uploads"),
        chroma_dir=os.path.join(BACKEND_DIR, "chroma_db"),
        saves_dir=REPO_ROOT,
        cache_dir=os.path.join(BACKEND_DIR, "data", "cache"),
        plugins_dir=os.path.join(BACKEND_DIR, "plugins"),
        opt_packages_dir=os.path.join(BACKEND_DIR, "data", "opt_packages"),
    )


def backup_sqlite_before_migration(
    db_path: str,
    backups_dir: str,
    current_version: str,
    max_backups: int = 5,
) -> Optional[str]:
    """Creates a rotating SQLite backup via the online backup API when app version changes."""
    if not db_path or not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        return None

    os.makedirs(backups_dir, exist_ok=True)
    marker_path = os.path.join(backups_dir, ".last_migrated_version")
    prev_version = ""
    if os.path.exists(marker_path):
        try:
            with open(marker_path, "r", encoding="utf-8") as f:
                prev_version = f.read().strip()
        except OSError:
            prev_version = ""

    clean_cur = (current_version or "unknown").strip()
    if prev_version == clean_cur:
        return None

    safe_prev = "".join(ch if ch.isalnum() or ch in ".-_" else "_" for ch in (prev_version or "init"))
    safe_cur = "".join(ch if ch.isalnum() or ch in ".-_" else "_" for ch in clean_cur)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_name = f"gm_assistant_v{safe_prev}_to_v{safe_cur}_{stamp}.db"
    backup_path = os.path.join(backups_dir, backup_name)

    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(db_path)
        dst_conn = sqlite3.connect(backup_path)
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    with open(marker_path, "w", encoding="utf-8") as f:
        f.write(clean_cur)

    # Prune oldest backups beyond max_backups
    existing = [
        os.path.join(backups_dir, fn)
        for fn in os.listdir(backups_dir)
        if (fn.startswith("gm_assistant_") or fn.startswith("dnd_assistant_")) and fn.endswith(".db")
    ]
    existing.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for stale in existing[max_backups:]:
        try:
            os.remove(stale)
        except OSError:
            pass

    return backup_path


def get_latest_backup_info(backups_dir: str) -> Dict[str, Any]:
    """Returns summary metadata for stored SQLite pre-migration backups."""
    if not backups_dir or not os.path.exists(backups_dir):
        return {"count": 0, "latest_file": None, "latest_mtime": None, "backups_dir": backups_dir}

    backups = [
        os.path.join(backups_dir, fn)
        for fn in os.listdir(backups_dir)
        if (fn.startswith("gm_assistant_") or fn.startswith("dnd_assistant_")) and fn.endswith(".db")
    ]
    if not backups:
        return {"count": 0, "latest_file": None, "latest_mtime": None, "backups_dir": backups_dir}

    backups.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    newest = backups[0]
    mtime_iso = datetime.fromtimestamp(os.path.getmtime(newest), tz=timezone.utc).isoformat()
    return {
        "count": len(backups),
        "latest_file": os.path.basename(newest),
        "latest_mtime": mtime_iso,
        "backups_dir": backups_dir,
    }


def sanitize_upload_filename(raw_name: Optional[str], fallback: str = "upload") -> str:
    """Strip directory traversal segments and unsafe characters from user-supplied upload filenames."""
    base = (raw_name or "").replace("\\", "/").split("/")[-1].strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).lstrip("._")
    if not cleaned or cleaned in (".", ".."):
        return fallback
    stem, ext = os.path.splitext(cleaned)
    safe_stem = stem.strip("._") or os.path.splitext(fallback)[0] or "upload"
    safe_ext = re.sub(r"[^A-Za-z0-9.]", "", ext) if ext else ""
    if safe_ext and len(safe_ext) > 10:
        safe_ext = safe_ext[:10]
    return f"{safe_stem[:120]}{safe_ext}"


def is_path_within_root(target_path: str, root_dir: str) -> bool:
    """Verify target_path resolves strictly inside root_dir without sibling-prefix bypass."""
    try:
        abs_target = os.path.abspath(target_path)
        abs_root = os.path.abspath(root_dir)
        return os.path.commonpath([abs_target, abs_root]) == abs_root
    except ValueError:
        return False
