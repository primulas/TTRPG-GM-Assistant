"""Neutral example plugin demonstrating a local JSON homebrew lookup tool and Bestiary UI slot."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, List

from fastapi import APIRouter

DATA_PATH = Path(__file__).resolve().parent / "sample_data.json"
router = APIRouter(prefix="/api/plugins/sample-compendium", tags=["Sample Compendium Plugin"])


def _load_entries() -> List[dict]:
    if not DATA_PATH.is_file():
        return []
    with open(DATA_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


@router.get("/entries")
def list_sample_entries():
    """Return all entries bundled in the sample homebrew JSON file."""
    entries = _load_entries()
    return {"count": len(entries), "entries": entries}


def _build_tools(toolkit: Any) -> List[Callable[..., Any]]:
    def lookup_sample_homebrew(query: str) -> str:
        """Search the sample local homebrew compendium JSON for custom creatures, items, or spells.

        Args:
            query: Keyword or entry name to look up.
        """
        q = (query or "").strip().lower()
        entries = _load_entries()
        matches = [
            e
            for e in entries
            if not q
            or q in str(e.get("name", "")).lower()
            or q in str(e.get("category", "")).lower()
            or q in str(e.get("summary", "")).lower()
            or q in str(e.get("details", "")).lower()
        ]
        if not matches:
            return f"No sample homebrew entries matched '{query}'."
        lines = [f"=== SAMPLE HOMEBREW COMPENDIUM ({len(matches)} match(es)) ==="]
        for m in matches:
            lines.append(f"- {m.get('name')} [{m.get('category')}]: {m.get('summary')}\n  {m.get('details')}")
        return "\n".join(lines)

    return [lookup_sample_homebrew]


def register(context: Any) -> None:
    """Plugin entry point invoked by PluginManager."""
    context.app.include_router(router)
    context.register_metadata(
        name="Sample Compendium Plugin",
        version="1.0.0",
        description="Minimal reference plugin loading local JSON homebrew entries for The Smith.",
        frontend_entry="frontend.js",
        static_dir="static",
    )
    context.register_agent_tools(["the_smith", "the_loremaster"], _build_tools)
    context.register_agent_prompt_addendum(
        ["the_smith", "the_loremaster"],
        "Sample Compendium Plugin Active: Use `lookup_sample_homebrew` when asked about sample clockwork or homebrew entries.",
    )
