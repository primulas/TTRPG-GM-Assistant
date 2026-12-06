"""Export a clean, history-free public core snapshot and run leak assertions.

Usage:
    python scripts/export_public_snapshot.py --out-dir dist/public_snapshot
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Set

REPO_ROOT = Path(__file__).resolve().parent.parent

ALLOWED_PLUGIN_FILES = {".gitkeep", "README.md"}

# Required CC BY 4.0 SRD 5.2 upstream link mandated by WotC's license notice
ALLOWED_CC_URL = "https://www.dndbeyond.com/srd"

FORBIDDEN_SUBSTRINGS = (
    "ddb_importer",
    "rulebook_pdf_studio",
    "import-ddb-automated",
    "check_ddb_owned_books",
    "check_ddb_account_status",
    "CobaltSession",
    "AntiGravityDNDApp",
    "Forge of Foes",
    "AppData\\Local\\uv",
)

TEXT_EXTENSIONS: Set[str] = {
    ".py",
    ".js",
    ".html",
    ".css",
    ".md",
    ".txt",
    ".json",
    ".yml",
    ".yaml",
    ".iss",
    ".bat",
    ".sh",
    ".example",
}


def _git_tracked_files() -> List[str]:
    out = subprocess.check_output(
        ["git", "ls-files"],
        cwd=str(REPO_ROOT),
        text=True,
        encoding="utf-8",
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def _should_exclude(rel_posix: str) -> bool:
    if rel_posix.startswith("backend/plugins/"):
        name = rel_posix.rsplit("/", 1)[-1]
        if rel_posix.count("/") > 2 or name not in ALLOWED_PLUGIN_FILES:
            return True
    base = rel_posix.rsplit("/", 1)[-1].lower()
    if base == ".env" or base.startswith(".env.") or base.endswith((".db", ".db-wal", ".db-shm")):
        return True
    if rel_posix in ("backend/services/pdf_service.py", ".github/workflows/release_portable.yml"):
        return True
    return False


def assert_clean_snapshot(snapshot_dir: Path) -> None:
    """Abort if any exported file contains private plugin artifacts, DBs, secrets, or forbidden strings."""
    plugins_dir = snapshot_dir / "backend" / "plugins"
    if plugins_dir.exists():
        for entry in plugins_dir.rglob("*"):
            if entry.is_dir():
                raise RuntimeError(f"Public snapshot aborted: unexpected directory in backend/plugins: {entry}")
            if entry.name not in ALLOWED_PLUGIN_FILES:
                raise RuntimeError(f"Public snapshot aborted: unexpected file in backend/plugins: {entry}")

    for path in snapshot_dir.rglob("*"):
        if path.is_dir():
            continue
        rel_posix = path.relative_to(snapshot_dir).as_posix()
        low_rel = rel_posix.lower()
        base = path.name.lower()
        if base == ".env" or base.startswith(".env.") or base.endswith((".db", ".db-wal", ".db-shm")):
            raise RuntimeError(f"Public snapshot aborted: secret or database file leaked: {rel_posix}")
        if "pdf_service.py" in low_rel or "ddb_importer" in low_rel or "rulebook_pdf_studio" in low_rel:
            raise RuntimeError(f"Public snapshot aborted: excluded module path leaked: {rel_posix}")
        if rel_posix == ".github/workflows/release_portable.yml":
            raise RuntimeError("Public snapshot aborted: private installer workflow must not be exported.")

        if rel_posix == "scripts/export_public_snapshot.py":
            continue
        if path.suffix.lower() in TEXT_EXTENSIONS or path.name in (".gitignore", ".env.example"):
            content = path.read_text(encoding="utf-8", errors="ignore")
            sanitized = content.replace(ALLOWED_CC_URL, "")
            for tok in FORBIDDEN_SUBSTRINGS:
                if tok.lower() in sanitized.lower():
                    raise RuntimeError(
                        f"Public snapshot aborted: forbidden token '{tok}' found in {rel_posix}"
                    )


def export_snapshot(out_dir: Path) -> int:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    copied = 0
    for rel_posix in _git_tracked_files():
        if _should_exclude(rel_posix):
            continue
        src = REPO_ROOT / rel_posix
        if not src.is_file():
            continue
        dst = out_dir / rel_posix
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1

    assert_clean_snapshot(out_dir)
    print(f"Exported clean public snapshot ({copied} files) to {out_dir}")
    return copied


def main() -> int:
    parser = argparse.ArgumentParser(description="Export clean public snapshot of tracked core files.")
    parser.add_argument("--out-dir", required=True, help="Destination directory for exported public snapshot.")
    args = parser.parse_args()
    out_path = Path(args.out_dir)
    if not out_path.is_absolute():
        out_path = (REPO_ROOT / out_path).resolve()
    export_snapshot(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
