"""Builds a self-contained Windows portable release ZIP with bundled embeddable Python.

Usage:
    python scripts/build_portable_release.py [--python-version 3.11.9] [--out-dir dist]
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from typing import List

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PYTHON_VERSION = "3.11.9"

EXCLUDE_BACKEND_DIRS = {"__pycache__", "chroma_db", "test_bench", "data"}
EXCLUDE_BACKEND_FILES = {
    "gm_assistant.db",
    "gm_assistant.db-shm",
    "gm_assistant.db-wal",
    "dnd_assistant.db",
    "dnd_assistant.db-shm",
    "dnd_assistant.db-wal",
    ".env",
    "ffmpeg.exe",
    "ffprobe.exe",
}


def _read_app_version() -> str:
    changelog_path = os.path.join(REPO_ROOT, "backend", "data", "changelog.json")
    if os.path.exists(changelog_path):
        with open(changelog_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict) and data.get("current_version"):
                return str(data["current_version"]).strip()
    return "1.0.0"


def _download_bytes(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as resp:
        return resp.read()


def _enable_embeddable_site(python_dir: str, py_ver: str) -> None:
    major_minor = "".join(py_ver.split(".")[:2])
    pth_path = os.path.join(python_dir, f"python{major_minor}._pth")
    if not os.path.exists(pth_path):
        raise FileNotFoundError(f"Expected embeddable ._pth file missing: {pth_path}")
    with open(pth_path, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
    updated: List[str] = []
    for line in lines:
        if line.strip() == "#import site":
            updated.append("import site")
        else:
            updated.append(line)
    if "Lib\\site-packages" not in updated and "Lib/site-packages" not in updated:
        updated.insert(0, "Lib\\site-packages")
    with open(pth_path, "w", encoding="utf-8") as f:
        f.write("\n".join(updated) + "\n")


def _copy_clean_backend(src_backend: str, dst_backend: str) -> None:
    os.makedirs(dst_backend, exist_ok=True)
    for root, dirs, files in os.walk(src_backend):
        rel_root = os.path.relpath(root, src_backend)
        if rel_root == ".":
            dirs[:] = [d for d in dirs if d not in EXCLUDE_BACKEND_DIRS]
        else:
            dirs[:] = [d for d in dirs if d != "__pycache__"]

        if rel_root.replace("\\", "/") in ("static/uploads", "plugins"):
            target_dir = os.path.join(dst_backend, rel_root)
            os.makedirs(target_dir, exist_ok=True)
            allowed_files = (".gitkeep",) if rel_root.replace("\\", "/") == "static/uploads" else (".gitkeep", "README.md")
            for allowed in allowed_files:
                src_allowed = os.path.join(root, allowed)
                if os.path.exists(src_allowed):
                    shutil.copy2(src_allowed, os.path.join(target_dir, allowed))
            dirs[:] = []
            continue

        target_dir = dst_backend if rel_root == "." else os.path.join(dst_backend, rel_root)
        os.makedirs(target_dir, exist_ok=True)
        for fn in files:
            if rel_root == "." and fn in EXCLUDE_BACKEND_FILES:
                continue
            if fn.endswith((".pyc", ".pyo", ".log")):
                continue
            shutil.copy2(os.path.join(root, fn), os.path.join(target_dir, fn))

    # Copy tracked data files cleanly (skip local backups/cache/rulebooks)
    dst_data = os.path.join(dst_backend, "data")
    os.makedirs(dst_data, exist_ok=True)
    for fname in ("changelog.json", "models.json"):
        src_f = os.path.join(src_backend, "data", fname)
        if os.path.exists(src_f):
            shutil.copy2(src_f, os.path.join(dst_data, fname))
    src_rules = os.path.join(src_backend, "data", "rules")
    if os.path.exists(src_rules):
        shutil.copytree(src_rules, os.path.join(dst_data, "rules"), dirs_exist_ok=True)


def _write_launchers(bundle_dir: str) -> None:
    bat_content = """@echo off
title "TTRPG GM Assistant"
cd /d "%~dp0"
set "GM_ASSISTANT_PORTABLE=1"
set "GM_ASSISTANT_OPEN_BROWSER=1"

echo ===================================================
echo               TTRPG GM Assistant
echo ===================================================
echo.
echo Starting local server with bundled Python...
echo Your browser will open automatically once ready.
echo Keep this window open while using the app. Use the Quit button in the app or press Ctrl+C to stop.
echo.

cd /d "%~dp0backend"
"%~dp0python\\python.exe" app.py
if errorlevel 1 pause
"""
    with open(os.path.join(bundle_dir, "GM_Assistant.bat"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(bat_content)

    stop_content = """@echo off
title "Stop TTRPG GM Assistant"
echo Stopping any running TTRPG GM Assistant server on ports 8000-8020...
powershell -NoProfile -Command "$conns = Get-NetTCPConnection -LocalPort (8000..8020) -State Listen -ErrorAction SilentlyContinue; if ($conns) { $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique; foreach ($p in $pids) { try { Stop-Process -Id $p -Force -ErrorAction Stop; Write-Host \\"Stopped PID $p\\" } catch {} } } else { Write-Host 'No running server found.' }"
timeout /t 2 >nul
"""
    with open(os.path.join(bundle_dir, "Stop_GM_Assistant.bat"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(stop_content)

    readme_first = """TTRPG GM Assistant — Windows Edition
=====================================

1. Double-click GM_Assistant.bat (or use the Start Menu shortcut).
   (No Python installation or terminal setup required.)
2. Windows SmartScreen note:
   Because this independent indie build is unsigned, Windows Defender SmartScreen
   may show "Windows protected your PC" on first launch. Click "More info" ->
   "Run anyway" (or verify the SHA-256 hash against SHA256SUMS.txt).
3. Your campaign database, uploads, installed plugins, and backups are stored
   safely outside the app folder in: %LOCALAPPDATA%\\TTRPG-GM-Assistant
4. See NOTICES.md for Creative Commons (CC BY 4.0) and Paizo ORC License notices.
"""
    with open(os.path.join(bundle_dir, "README_FIRST.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(readme_first)


def _assert_clean_archive(zip_path: str) -> None:
    """Verify the built portable ZIP contains zero private plugins, secrets, or local DBs."""
    forbidden_tokens = ("ddb", "dndbeyond")
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.namelist():
            norm = member.replace("\\", "/")
            lower = norm.lower()
            base = os.path.basename(norm).lower()
            if "/python/" not in lower and any(tok in lower for tok in forbidden_tokens):
                raise RuntimeError(f"Release archive aborted: forbidden private plugin path '{norm}'")
            if (
                base == ".env"
                or (base.startswith(".env.") and base != ".env.example")
                or base.endswith((".db", ".db-wal", ".db-shm"))
            ):
                raise RuntimeError(f"Release archive aborted: local state/secret file '{norm}'")
            if "/backend/plugins/" in lower and not lower.endswith(("/backend/plugins/.gitkeep", "/backend/plugins/readme.md")):
                raise RuntimeError(f"Release archive aborted: unexpected plugin entry '{norm}'")


def build_portable(python_version: str, out_dir: str, keep_stage_dir: str = "") -> str:
    version = _read_app_version()
    abs_out = os.path.abspath(os.path.join(REPO_ROOT, out_dir) if not os.path.isabs(out_dir) else out_dir)
    os.makedirs(abs_out, exist_ok=True)

    bundle_name = f"TTRPG-GM-Assistant-v{version}-win64-portable-no-installer"
    zip_path = os.path.join(abs_out, f"{bundle_name}.zip")

    with tempfile.TemporaryDirectory(prefix="gm_portable_build_") as tmp:
        bundle_dir = os.path.join(tmp, bundle_name)
        py_dir = os.path.join(bundle_dir, "python")
        os.makedirs(py_dir, exist_ok=True)

        embed_url = f"https://www.python.org/ftp/python/{python_version}/python-{python_version}-embed-amd64.zip"
        print(f"Downloading embeddable Python {python_version} from {embed_url}...")
        embed_bytes = _download_bytes(embed_url)
        with zipfile.ZipFile(io.BytesIO(embed_bytes)) as zf:
            zf.extractall(py_dir)

        _enable_embeddable_site(py_dir, python_version)

        site_packages = os.path.join(py_dir, "Lib", "site-packages")
        os.makedirs(site_packages, exist_ok=True)
        lock_file = os.path.join(REPO_ROOT, "backend", "requirements.lock")
        req_file = lock_file if os.path.exists(lock_file) else os.path.join(REPO_ROOT, "backend", "requirements.txt")
        print(f"Installing dependencies from {req_file} into {site_packages}...")
        subprocess.run(
            [
                "python",
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "--platform",
                "win_amd64",
                "--python-version",
                ".".join(python_version.split(".")[:2]),
                "--only-binary=:all:",
                "--target",
                site_packages,
                "-r",
                req_file,
            ],
            check=True,
        )
        print(f"Installing pip wheel into {site_packages} for optional runtime add-ons...")
        subprocess.run(
            [
                "python",
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "--platform",
                "win_amd64",
                "--python-version",
                ".".join(python_version.split(".")[:2]),
                "--only-binary=:all:",
                "--target",
                site_packages,
                "pip",
            ],
            check=True,
        )

        _copy_clean_backend(os.path.join(REPO_ROOT, "backend"), os.path.join(bundle_dir, "backend"))
        for doc_file in ("LICENSE", "README.md", "NOTICES.md", "Starter Campaign.json"):
            src_doc = os.path.join(REPO_ROOT, doc_file)
            if os.path.exists(src_doc):
                shutil.copy2(src_doc, os.path.join(bundle_dir, doc_file))
        src_icon = os.path.join(REPO_ROOT, "installer", "app_icon.ico")
        if os.path.exists(src_icon):
            shutil.copy2(src_icon, os.path.join(bundle_dir, "app_icon.ico"))
        _write_launchers(bundle_dir)

        print(f"Creating archive {zip_path}...")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for root, _, files in os.walk(bundle_dir):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, tmp)
                    zout.write(full, rel)

        _assert_clean_archive(zip_path)

        if keep_stage_dir:
            abs_stage = os.path.abspath(
                os.path.join(REPO_ROOT, keep_stage_dir) if not os.path.isabs(keep_stage_dir) else keep_stage_dir
            )
            if os.path.exists(abs_stage):
                shutil.rmtree(abs_stage)
            shutil.copytree(bundle_dir, abs_stage)
            print(f"Staged verified bundle at {abs_stage}")

    digest = hashlib.sha256()
    with open(zip_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    sha_line = f"{digest.hexdigest()}  {os.path.basename(zip_path)}\n"
    with open(os.path.join(abs_out, "SHA256SUMS.txt"), "w", encoding="utf-8") as f:
        f.write(sha_line)
    print(f"Built {zip_path}\nSHA256: {sha_line.strip()}")
    return zip_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build portable Windows ZIP release.")
    parser.add_argument("--python-version", default=DEFAULT_PYTHON_VERSION)
    parser.add_argument("--out-dir", default="dist")
    parser.add_argument("--keep-stage-dir", default="")
    args = parser.parse_args()
    build_portable(args.python_version, args.out_dir, args.keep_stage_dir)
