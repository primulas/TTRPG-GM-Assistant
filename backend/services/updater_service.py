"""Release update checks, SHA-256 verification, and opt-in module inventory."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from config import settings
from services.app_paths import BACKEND_DIR, get_app_paths

GITHUB_LATEST_RELEASE_URL = (
    "https://api.github.com/repos/primulas/TTRPG-GM-Assistant/releases/latest"
)
DEFAULT_ITCH_DOWNLOAD_URL = "https://primulas.itch.io/ttrpg-gm-assistant"
RELEASE_CACHE_TTL_SECONDS = 6 * 60 * 60


def parse_semver(version_str: str) -> Tuple[int, int, int]:
    """Parses a semantic version string (e.g. 'v1.4.0-rc1') into a 3-int tuple."""
    cleaned = (version_str or "").strip().lstrip("vV")
    m = re.match(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?", cleaned)
    if not m:
        return (0, 0, 0)
    major = int(m.group(1) or 0)
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    return (major, minor, patch)


def verify_sha256(file_path: str, expected_hex: str) -> bool:
    """Streams a file and checks whether its SHA-256 digest matches expected_hex."""
    if not file_path or not os.path.exists(file_path) or not expected_hex:
        return False
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == expected_hex.strip().lower()


def check_for_updates(current_version: str, allow_network: bool = True, force: bool = False) -> Dict[str, Any]:
    """Checks GitHub Releases (6h cache, offline-safe) for a newer application release."""
    cache_path = os.path.join(get_app_paths().cache_dir, "release_cache.json")
    base_result: Dict[str, Any] = {
        "current_version": current_version,
        "latest_version": current_version,
        "update_available": False,
        "release_url": "",
        "download_url": "",
        "checksum_url": "",
        "checked_at": None,
        "error": None,
    }

    if not force and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, dict) and cached.get("latest_version"):
                age = time.time() - os.path.getmtime(cache_path)
                cached["current_version"] = current_version
                cached["update_available"] = parse_semver(cached["latest_version"]) > parse_semver(current_version)
                if not allow_network or age < RELEASE_CACHE_TTL_SECONDS:
                    return cached
        except Exception:
            pass

    if not allow_network:
        return base_result

    url = (os.getenv("RELEASES_API_URL") or GITHUB_LATEST_RELEASE_URL).strip()
    try:
        resp = requests.get(
            url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "TTRPG-GM-Assistant"},
            timeout=3,
        )
        if resp.status_code == 404:
            # Repo has no published GitHub Releases yet; treat cleanly without surfacing an error
            return base_result
        resp.raise_for_status()
        payload = resp.json()
        tag = str(payload.get("tag_name") or current_version).strip()
        release_url = str(payload.get("html_url") or "")
        itch_download_url = (os.getenv("ITCH_DOWNLOAD_URL") or DEFAULT_ITCH_DOWNLOAD_URL).strip()
        assets = payload.get("assets") if isinstance(payload.get("assets"), list) else []
        download_url = ""
        checksum_url = ""
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            aname = str(asset.get("name") or "").lower()
            if aname.endswith((".zip", ".exe")) and not download_url:
                download_url = str(asset.get("browser_download_url") or "")
            elif "sha256" in aname and not checksum_url:
                checksum_url = str(asset.get("browser_download_url") or "")

        if not download_url:
            download_url = itch_download_url or release_url

        result = {
            "current_version": current_version,
            "latest_version": tag.lstrip("vV"),
            "update_available": parse_semver(tag) > parse_semver(current_version),
            "release_url": release_url,
            "download_url": download_url,
            "checksum_url": checksum_url,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "error": None,
        }
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        return result
    except Exception as exc:
        base_result["error"] = str(exc)
        return base_result


def get_opt_in_modules_status() -> List[Dict[str, Any]]:
    """Reports installation status and manual/opt-in boundaries for optional heavy runtimes."""
    paths = get_app_paths()
    if paths.opt_packages_dir not in sys.path:
        sys.path.insert(0, paths.opt_packages_dir)
    has_whisper = importlib.util.find_spec("faster_whisper") is not None
    has_imageio_ffmpeg = importlib.util.find_spec("imageio_ffmpeg") is not None
    has_bundled_ffmpeg = os.path.exists(os.path.join(BACKEND_DIR, "ffmpeg.exe"))
    has_path_ffmpeg = bool(shutil.which("ffmpeg"))
    audio_ready = has_whisper and (has_imageio_ffmpeg or has_bundled_ffmpeg or has_path_ffmpeg)

    ollama_active = (settings.LLM_BACKEND or "").lower() == "ollama"
    py_ver = sys.version.split()[0]

    return [
        {
            "id": "audio_whisper",
            "name": "Audio Transcription (Whisper + FFmpeg)",
            "policy": "Opt-in on-demand download",
            "status": "installed" if audio_ready else "not_installed",
            "details": (
                "Installed and cached outside core app updates."
                if audio_ready
                else "Excluded from base install to stay lightweight. Install anytime from Story / Recaps -> Audio Upload."
            ),
        },
        {
            "id": "local_ollama",
            "name": "Local LLM Mode (Ollama)",
            "policy": "User-managed opt-in runtime",
            "status": "active" if ollama_active else "available",
            "details": f"Configured endpoint: {settings.OLLAMA_URL} (managed independently by the user).",
        },
        {
            "id": "python_runtime",
            "name": f"Python Runtime (v{py_ver})",
            "policy": "Full tested release only",
            "status": "bundled_or_venv",
            "details": "Python minor-version upgrades ship only in tested portable installer releases—never live in-place swaps.",
        },
    ]
