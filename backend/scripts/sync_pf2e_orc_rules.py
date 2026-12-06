"""Syncs verbatim Paizo ORC-licensed Pathfinder 2e Remaster rules and Player Core spells
from the upstream `foundryvtt/pf2e` repository (default branch `v14-dev`).

Usage (from repo root or `backend/`):
    python backend/scripts/sync_pf2e_orc_rules.py
"""

from __future__ import annotations

import glob
import html as html_lib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Set, Tuple

from bs4 import BeautifulSoup, NavigableString, Tag

REPO_URL = "https://github.com/foundryvtt/pf2e.git"
BRANCH = "v14-dev"

ALLOWED_CORE_TITLES = {
    "Pathfinder Player Core",
    "Pathfinder GM Core",
}

ALLOWED_ACTION_TITLES = {
    "Pathfinder Player Core",
    "Pathfinder GM Core",
}

GM_TOOLS_PAGES = {
    "Encounter Budget",
    "Simple DCs",
    "DCs by Level",
    "DC Adjustments",
    "Specific Skill DCs",
    "XP Awards",
    "Monster Adjustments",
    "Earn Income Tasks",
    "Downtime Events",
    "Cost of Living",
    "Treasure",
    "Structures and Force Open DCs",
    "Environmental Damage",
    "Creature Identification",
}

SKIP_INDEX_PAGES = {
    "GM Screen",
    "Player Screen",
    "Playing the Game",
    "Running the Game",
    "Subsystems and Variant Rules",
}


def _rmtree_onerror(func, path, exc_info):
    """Clears read-only bits on Windows `.git` pack files before retrying removal."""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def _parse_pipe_params(body: str) -> Dict[str, str]:
    params: Dict[str, str] = {}
    for part in body.split("|"):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            k, v = part.split(":", 1)
            params[k.strip().lower()] = v.strip()
        elif "type" not in params:
            params["type"] = part
    return params


def _strip_inner_brackets(expr: str) -> str:
    """Flattens Foundry damage expressions like `3d6[fire],1d6[bleed]` -> `3d6 fire, 1d6 bleed`."""
    cleaned = re.sub(r"\[([^\[\]]+)\]", lambda m: " " + m.group(1).replace(",", " "), expr)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _format_uuid_target(target: str) -> str:
    last = target.rsplit(".", 1)[-1].strip()
    return last.replace("-", " ") if "-" in last and " " not in last else last


def _format_check(body: str) -> str:
    p = _parse_pipe_params(body)
    ctype = p.get("type", "check").replace("-", " ")
    parts = [f"{ctype} check"]
    if p.get("dc"):
        parts.append(f"DC {p['dc']}")
    if p.get("defense"):
        parts.append(f"vs {p['defense'].replace('-', ' ')}")
    if p.get("basic") == "true":
        parts.insert(0, "basic")
    return " ".join(parts)


def _format_template(body: str) -> str:
    p = _parse_pipe_params(body)
    ttype = p.get("type", "area")
    dist = p.get("distance", "")
    width = p.get("width", "")
    if dist and width:
        return f"{dist}-foot-long, {width}-foot-wide {ttype}"
    if dist:
        return f"{dist}-foot {ttype}"
    return ttype


def _format_inline_cmd(cmd: str) -> str:
    inner = cmd.strip()
    if inner.startswith("/act "):
        rest = inner[5:].strip()
        tokens = [t for t in rest.split() if "=" not in t]
        return " ".join(tokens).replace("-", " ") or "action"
    if inner.startswith("/r ") or inner.startswith("/roll "):
        expr = inner.split(None, 1)[1].strip()
        return _strip_inner_brackets(expr)
    if inner.startswith("/"):
        rest = inner.split(None, 1)
        return rest[1].strip() if len(rest) > 1 else ""
    return inner


def strip_foundry_enrichers(raw: str) -> str:
    """Replaces Foundry VTT enrichers (`@UUID[...]`, `@Check[...]`, `[[/...]]`, etc.) with readable text."""
    if not raw:
        return ""
    text = raw

    # Labeled enrichers: @Tag[...]{Label}
    text = re.sub(r"@(?:UUID|Compendium|Check|Damage|Template|Embed|Localize)\[[^\]]*\]\{([^}]*)\}", r"\1", text)
    # Labeled inline roll/action: [[...]]{Label}
    text = re.sub(r"\[\[[^\]]*\]\]\{([^}]*)\}", r"\1", text)

    # Bare @UUID[...] and @Compendium[...]
    text = re.sub(r"@(?:UUID|Compendium)\[([^\]]+)\]", lambda m: _format_uuid_target(m.group(1)), text)
    # Bare @Check[...]
    text = re.sub(r"@Check\[([^\]]+)\]", lambda m: _format_check(m.group(1)), text)
    # Bare @Damage[...] (supports nested type brackets like `6d6[fire]`)
    text = re.sub(
        r"@Damage\[((?:[^\[\]]|\[[^\]]*\])+)\]",
        lambda m: f"{_strip_inner_brackets(m.group(1))} damage",
        text,
    )
    # Bare @Template[...]
    text = re.sub(r"@Template\[([^\]]+)\]", lambda m: _format_template(m.group(1)), text)
    # Bare @Embed[...] / @Localize[...]
    text = re.sub(r"@(?:Embed|Localize)\[([^\]]+)\]", lambda m: _format_uuid_target(m.group(1)), text)

    # Bare [[/...]] inline commands/rolls (supports single brackets inside damage like [[/r 2d6[fire]]])
    text = re.sub(
        r"\[\[((?:[^\[\]]|\[[^\]]*\])+)\]\]",
        lambda m: _format_inline_cmd(m.group(1)),
        text,
    )
    return text


def _table_to_markdown(table: Tag) -> str:
    rows: List[List[str]] = []
    header_idx: Optional[int] = None
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        if not cells:
            cells = tr.find_all(["th", "td"])
        if not cells:
            continue
        row_vals = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)).replace("|", "/") for c in cells]
        if any(row_vals):
            if header_idx is None and tr.find("th") is not None:
                header_idx = len(rows)
            rows.append(row_vals)
    if not rows:
        return ""
    max_cols = max(len(r) for r in rows)
    norm_rows = [r + [""] * (max_cols - len(r)) for r in rows]
    if header_idx is None:
        header_idx = 0
    lines: List[str] = []
    if header_idx > 0:
        for r in norm_rows[:header_idx]:
            lines.append("| " + " | ".join(r) + " |")
    hdr = norm_rows[header_idx]
    lines.append("| " + " | ".join(hdr) + " |")
    lines.append("| " + " | ".join(["---"] * max_cols) + " |")
    for r in norm_rows[header_idx + 1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n" + "\n".join(lines) + "\n"


def _render_node(node: Any) -> str:
    if isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return ""
    name = node.name.lower()
    if name in ("script", "style"):
        return ""
    if name == "table":
        return _table_to_markdown(node)
    if name == "hr":
        return "\n---\n"
    if name == "br":
        return "\n"
    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        inner = re.sub(r"\s+", " ", "".join(_render_node(c) for c in node.children)).strip()
        return f"\n### {inner}\n" if inner else ""
    if name == "ul" or name == "ol":
        items = []
        for idx, li in enumerate(node.find_all("li", recursive=False), start=1):
            li_txt = re.sub(r"\s+", " ", "".join(_render_node(c) for c in li.children)).strip()
            if li_txt:
                prefix = f"{idx}." if name == "ol" else "-"
                items.append(f"{prefix} {li_txt}")
        return ("\n" + "\n".join(items) + "\n") if items else ""
    if name == "li":
        li_txt = re.sub(r"\s+", " ", "".join(_render_node(c) for c in node.children)).strip()
        return f"- {li_txt}\n" if li_txt else ""
    if name in ("p", "div", "section", "blockquote"):
        inner = "".join(_render_node(c) for c in node.children).strip()
        inner = re.sub(r"[ \t]+\n", "\n", inner)
        inner = re.sub(r"[ \t]{2,}", " ", inner)
        return f"\n{inner}\n" if inner else ""
    if name in ("strong", "b"):
        inner = "".join(_render_node(c) for c in node.children)
        stripped = inner.strip()
        return f"**{stripped}**" if stripped else inner
    return "".join(_render_node(c) for c in node.children)


def clean_foundry_html(raw: str) -> str:
    """Converts Foundry HTML + enrichers into clean, human-readable Markdown/plain text."""
    if not raw:
        return ""
    step1 = strip_foundry_enrichers(raw)
    soup = BeautifulSoup(step1, "html.parser")
    rendered = _render_node(soup)
    rendered = html_lib.unescape(rendered)
    # Clean stray residual tags if any non-standard angle brackets remain
    rendered = re.sub(r"</?(?:p|div|span|table|thead|tbody|tr|th|td|ul|ol|li|strong|em|b|i|a|h[1-6]|hr|br)\b[^>]*>", "", rendered, flags=re.I)
    rendered = re.sub(r"[ \t]+\n", "\n", rendered)
    rendered = re.sub(r"\n{3,}", "\n\n", rendered)
    return rendered.strip()


def _extract_gm_screen_citation(raw_html: str) -> Tuple[Optional[str], str]:
    """Pulls the trailing book/page footer from a gm-screen page if present."""
    m = re.search(
        r'<p><em>Section:[^<]*</em>\s*<span[^>]*>\s*<em>([^<]+)</em>\s*</span>\s*</p>\s*$',
        raw_html.strip(),
        flags=re.I,
    )
    if not m:
        return None, raw_html
    book_str = m.group(1).strip()
    trimmed_html = raw_html[: m.start()].strip()
    return book_str, trimmed_html


def _canonical_book_title(raw_title: str) -> Optional[str]:
    low = (raw_title or "").lower()
    if "player core 2" in low:
        return None
    for title in ("Pathfinder Player Core", "Pathfinder GM Core"):
        if title.lower() in low:
            return title
    return None


def _load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _sparse_clone_pf2e(dest_dir: str) -> str:
    subprocess.run(
        ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", "--branch", BRANCH, REPO_URL, dest_dir],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            dest_dir,
            "sparse-checkout",
            "set",
            "packs/pf2e/journals",
            "packs/pf2e/conditions",
            "packs/pf2e/actions/basic",
            "packs/pf2e/actions/skill",
            "packs/pf2e/actions/exploration",
            "packs/pf2e/actions/downtime",
            "packs/pf2e/spells/spells",
            "static/licenses",
        ],
        check=True,
    )
    proc = subprocess.run(["git", "-C", dest_dir, "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    return proc.stdout.strip()


def _extract_orc_attributions(orc_license_path: str, titles: Set[str]) -> Dict[str, str]:
    with open(orc_license_path, "r", encoding="utf-8") as f:
        text = f.read()
    found: Dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        for title in sorted(titles):
            if title not in found and stripped.startswith(f"*  {title}") or stripped.startswith(f"* {title}"):
                found[title] = stripped.lstrip("* ").strip()
    return found


def sync_all() -> None:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    rules_dir = os.path.abspath(os.path.join(script_dir, "..", "data", "rules"))
    os.makedirs(rules_dir, exist_ok=True)

    tmpdir = tempfile.mkdtemp(prefix="pf2e_orc_sync_")
    try:
        commit_sha = _sparse_clone_pf2e(tmpdir)
        print(f"Cloned foundryvtt/pf2e@{BRANCH} commit {commit_sha}")

        core_rules: List[Dict[str, Any]] = []
        seen_topics: Dict[str, Dict[str, Any]] = {}
        used_titles: Set[str] = set()

        # 1. Conditions (ORC Remaster)
        cond_files = sorted(glob.glob(os.path.join(tmpdir, "packs", "pf2e", "conditions", "*.json")))
        cond_count = 0
        for fp in cond_files:
            item = _load_json(fp)
            sys_data = item.get("system") or {}
            pub = sys_data.get("publication") or {}
            if pub.get("license") != "ORC":
                continue
            pub_title = (pub.get("title") or "").strip()
            if pub_title not in ALLOWED_CORE_TITLES:
                continue
            name = (item.get("name") or "").strip()
            if not name or name.lower() in seen_topics:
                continue
            desc = clean_foundry_html(((sys_data.get("description") or {}).get("value")) or "")
            if not desc:
                continue
            used_titles.add(pub_title)
            kws = [name.lower(), f"{name.lower()} condition"]
            if name.lower() == "off-guard":
                kws.extend(["off guard", "flat-footed", "flat footed"])
            entry = {
                "topic": name,
                "category": "Condition",
                "citation": f"{pub_title} (ORC License)",
                "keywords": kws,
                "content": desc,
            }
            core_rules.append(entry)
            seen_topics[name.lower()] = entry
            cond_count += 1

        # 2. Core Actions (basic, skill, exploration, downtime)
        action_dirs = [
            ("basic", "Basic Action"),
            ("skill", "Skill Action"),
            ("exploration", "Exploration Activity"),
            ("downtime", "Downtime Activity"),
        ]
        act_count = 0
        for sub, cat_label in action_dirs:
            for fp in sorted(glob.glob(os.path.join(tmpdir, "packs", "pf2e", "actions", sub, "*.json"))):
                item = _load_json(fp)
                sys_data = item.get("system") or {}
                pub = sys_data.get("publication") or {}
                if pub.get("license") != "ORC":
                    continue
                pub_title = (pub.get("title") or "").strip()
                if pub_title not in ALLOWED_ACTION_TITLES:
                    continue
                name = (item.get("name") or "").strip()
                if not name or name.lower() in seen_topics:
                    continue
                desc = clean_foundry_html(((sys_data.get("description") or {}).get("value")) or "")
                if not desc:
                    continue

                atype = ((sys_data.get("actionType") or {}).get("value")) or ""
                acost = ((sys_data.get("actions") or {}).get("value"))
                if atype == "action" and acost:
                    cost_str = f"{acost} action" if acost == 1 else f"{acost} actions"
                elif atype in ("reaction", "free"):
                    cost_str = f"{atype} action" if atype == "free" else "reaction"
                else:
                    cost_str = atype or "varies"

                traits = (sys_data.get("traits") or {}).get("value") or []
                traits_str = ", ".join(traits) if traits else "none"
                header = f"**Type:** {cat_label} | **Cost:** {cost_str} | **Traits:** {traits_str}"
                used_titles.add(pub_title)
                kws = [name.lower(), f"{name.lower()} action"]
                if traits:
                    kws.extend(t.lower() for t in traits)

                entry = {
                    "topic": name,
                    "category": cat_label,
                    "citation": f"{pub_title} (ORC License)",
                    "keywords": kws,
                    "content": f"{header}\n\n{desc}",
                }
                core_rules.append(entry)
                seen_topics[name.lower()] = entry
                act_count += 1

        # 3. GM Screen journal pages (merge quick tables into matching action if topic already exists)
        gm_screen_path = os.path.join(tmpdir, "packs", "pf2e", "journals", "gm-screen.json")
        gm_screen = _load_json(gm_screen_path)
        gm_count = 0
        for page in gm_screen.get("pages", []):
            title = (page.get("name") or "").strip()
            if not title or title in SKIP_INDEX_PAGES:
                continue
            raw_html = (page.get("text") or {}).get("content") or ""
            book_footer, trimmed_html = _extract_gm_screen_citation(raw_html)
            canon_book = _canonical_book_title(book_footer or "")
            if book_footer and not canon_book:
                continue
            cleaned = clean_foundry_html(trimmed_html)
            if len(cleaned) < 60:
                continue
            book_label = canon_book or "Pathfinder Player Core / GM Core"
            if canon_book:
                used_titles.add(canon_book)
            else:
                used_titles.update({"Pathfinder Player Core", "Pathfinder GM Core"})
            if title.lower() in seen_topics:
                seen_topics[title.lower()]["content"] += f"\n\n### Quick Reference Table\n\n{cleaned}"
                continue
            cat = "GM Tools" if title in GM_TOOLS_PAGES else "Core Rules"
            kw = [title.lower()]
            if title.lower().endswith("s"):
                kw.append(title.lower()[:-1])
            entry = {
                "topic": title,
                "category": cat,
                "citation": f"{book_label} (ORC License)",
                "keywords": kw,
                "content": cleaned,
            }
            core_rules.append(entry)
            seen_topics[title.lower()] = entry
            gm_count += 1

        core_out = {
            "system": "Pathfinder 2e (Remaster)",
            "version": "Pathfinder Player Core & GM Core (ORC License)",
            "license": "ORC License (Library of Congress TX 9-307-067; paizo.com/orclicense)",
            "source_repo": REPO_URL,
            "source_branch": BRANCH,
            "source_commit": commit_sha,
            "rules": core_rules,
        }
        core_path = os.path.join(rules_dir, "pf2e_remaster_core.json")
        with open(core_path, "w", encoding="utf-8") as f:
            json.dump(core_out, f, indent=2, ensure_ascii=False)

        # 4. Player Core Spells (ORC)
        spell_files = sorted(glob.glob(os.path.join(tmpdir, "packs", "pf2e", "spells", "spells", "**", "*.json"), recursive=True))
        spells_out: List[Dict[str, Any]] = []
        for fp in spell_files:
            item = _load_json(fp)
            sys_data = item.get("system") or {}
            pub = sys_data.get("publication") or {}
            if pub.get("license") != "ORC" or (pub.get("title") or "").strip() != "Pathfinder Player Core":
                continue
            name = (item.get("name") or "").strip()
            desc = clean_foundry_html(((sys_data.get("description") or {}).get("value")) or "")
            if not name or not desc:
                continue

            traits_obj = sys_data.get("traits") or {}
            traits = list(traits_obj.get("value") or [])
            traditions = list(traits_obj.get("traditions") or [])
            is_cantrip = "cantrip" in [t.lower() for t in traits]
            rank = int(((sys_data.get("level") or {}).get("value")) or 1)

            area_obj = sys_data.get("area") or {}
            if isinstance(area_obj, dict) and area_obj.get("value") and area_obj.get("type"):
                area_str = f"{area_obj['value']}-foot {area_obj['type']}"
            else:
                area_str = ""

            def_obj = sys_data.get("defense") or {}
            save_obj = def_obj.get("save") if isinstance(def_obj, dict) else None
            if isinstance(save_obj, dict) and save_obj.get("statistic"):
                defense_str = f"{'basic ' if save_obj.get('basic') else ''}{save_obj['statistic']}"
            elif isinstance(def_obj, dict) and def_obj.get("passive"):
                defense_str = str((def_obj["passive"] or {}).get("statistic") or "")
            else:
                defense_str = ""

            dur_obj = sys_data.get("duration") or {}
            dur_val = str(dur_obj.get("value") or "").strip()
            if dur_obj.get("sustained"):
                dur_str = f"sustained up to {dur_val}" if dur_val else "sustained"
            else:
                dur_str = dur_val

            used_titles.add("Pathfinder Player Core")
            spells_out.append(
                {
                    "name": name,
                    "rank": rank,
                    "is_cantrip": is_cantrip,
                    "traditions": traditions,
                    "traits": traits,
                    "cast_time": str(((sys_data.get("time") or {}).get("value")) or "").strip(),
                    "range": str(((sys_data.get("range") or {}).get("value")) or "").strip(),
                    "area": area_str,
                    "targets": str(((sys_data.get("target") or {}).get("value")) or "").strip(),
                    "defense": defense_str,
                    "duration": dur_str,
                    "description": desc,
                    "citation": "Pathfinder Player Core (ORC License)",
                }
            )

        spells_out.sort(key=lambda s: (s["name"].lower(), s["rank"]))
        spells_path = os.path.join(rules_dir, "pf2e_remaster_spells.json")
        with open(spells_path, "w", encoding="utf-8") as f:
            json.dump(spells_out, f, indent=2, ensure_ascii=False)

        # 5. Audit: assert zero residual Foundry enrichers or HTML tags
        bad_patterns = ["@UUID[", "@Check[", "@Damage[", "@Template[", "@Embed[", "@Localize[", "[[/", "<p>", "</p>", "<td>", "<tr>", "<table>", "<strong>", "<em>"]
        leftover_hits: List[str] = []
        for entry in core_rules:
            for pat in bad_patterns:
                if pat in entry["content"]:
                    leftover_hits.append(f"core:{entry['topic']}->{pat}")
        for sp in spells_out:
            for pat in bad_patterns:
                if pat in sp["description"]:
                    leftover_hits.append(f"spell:{sp['name']}->{pat}")
        if leftover_hits:
            raise RuntimeError(f"Residual markup detected: {leftover_hits[:10]}")

        orc_lic_path = os.path.join(tmpdir, "static", "licenses", "ORCLicense.md")
        attributions = _extract_orc_attributions(orc_lic_path, used_titles)

        print(f"Core rules written: {len(core_rules)} (gm-screen={gm_count}, conditions={cond_count}, actions={act_count}) -> {core_path}")
        print(f"Spells written: {len(spells_out)} -> {spells_path}")
        print(f"Distinct publication titles: {sorted(used_titles)}")
        print("\nUpstream ORCLicense.md attributions:")
        for t in sorted(used_titles):
            print(f"  [{t}] {attributions.get(t, 'NOT FOUND')}")
    finally:
        shutil.rmtree(tmpdir, onerror=_rmtree_onerror)


if __name__ == "__main__":
    sync_all()
