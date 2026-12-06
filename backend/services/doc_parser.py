import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from services.llm_service import LLMService


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ParsedPlayerSchema(BaseModel):
    character_name: str
    race: Optional[str] = ""
    class_level: str = "Level 1"
    subclasses: Optional[str] = ""
    discord_handle: Optional[str] = ""
    gold: float = 0.0
    inventory: List[str] = []
    appearance: Optional[str] = ""
    personality: Optional[str] = ""
    backstory: Optional[str] = ""
    motivation: Optional[str] = ""
    secret: Optional[str] = ""
    relationships: Optional[str] = ""
    roleplaying_notes: Optional[str] = ""


class ParsedRosterResultSchema(BaseModel):
    party_overview: Optional[str] = ""
    players: List[ParsedPlayerSchema] = []


def _extract_docx_paragraphs(raw_bytes: bytes) -> str:
    """Extracts readable paragraphs and table rows in document order from a .docx archive."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            if "word/document.xml" not in zf.namelist():
                raise ValueError("Invalid .docx file: missing word/document.xml.")
            xml_bytes = zf.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid or corrupted .docx file.") from exc

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{_W_NS}body")
    if body is None:
        return ""

    blocks: List[str] = []

    def _para_text(p_elem: ET.Element) -> str:
        parts: List[str] = []
        for elem in p_elem.iter():
            if elem.tag == f"{_W_NS}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{_W_NS}tab":
                parts.append(" ")
            elif elem.tag == f"{_W_NS}br":
                parts.append("\n")
        return "".join(parts).strip()

    for child in body:
        if child.tag == f"{_W_NS}p":
            txt = _para_text(child)
            if txt:
                blocks.append(txt)
        elif child.tag == f"{_W_NS}tbl":
            for row in child.findall(f".//{_W_NS}tr"):
                cells: List[str] = []
                for cell in row.findall(f"./{_W_NS}tc"):
                    cell_paras = [_para_text(p) for p in cell.findall(f".//{_W_NS}p")]
                    cell_txt = " ".join(cp for cp in cell_paras if cp).strip()
                    if cell_txt:
                        cells.append(cell_txt)
                if cells:
                    blocks.append(" | ".join(cells))

    return "\n\n".join(blocks).strip()


def _extract_pdf_text(raw_bytes: bytes) -> str:
    """Extracts text from PDF bytes via pypdf with PyMuPDF fallback."""
    pages_text: List[str] = []
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw_bytes))
        for page in reader.pages:
            txt = (page.extract_text() or "").strip()
            if txt:
                pages_text.append(txt)
    except Exception:
        pages_text = []

    if not pages_text:
        try:
            import fitz  # PyMuPDF

            doc = fitz.open(stream=raw_bytes, filetype="pdf")
            for page in doc:
                txt = (page.get_text("text") or "").strip()
                if txt:
                    pages_text.append(txt)
        except Exception as exc:
            raise ValueError(f"Could not extract text from PDF: {exc}") from exc

    return "\n\n".join(pages_text).strip()


def extract_text_from_bytes(filename: str, raw_bytes: bytes) -> Dict[str, Any]:
    """
    Extracts clean UTF-8 text from uploaded .docx, .pdf, .txt, .md, .csv, or .json files.
    Rejects disguised binary archives to prevent raw PK/null-byte corruption.
    """
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    fname = (filename or "document.txt").strip()
    ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else "txt"
    clean_title = re.sub(r"\.[^/.]+$", "", fname).strip() or "Campaign Document"

    if ext == "docx" or raw_bytes[:4] == b"PK\x03\x04":
        if ext != "docx" and ext not in ("zip",):
            raise ValueError(
                f"File '{fname}' appears to be a compressed/DOCX archive, not plain '.{ext}' text. Please upload it as .docx."
            )
        text = _extract_docx_paragraphs(raw_bytes)
        fmt = "docx"
    elif ext == "pdf" or raw_bytes[:5] == b"%PDF-":
        text = _extract_pdf_text(raw_bytes)
        fmt = "pdf"
    elif ext in ("txt", "md", "markdown", "csv", "json"):
        if b"\x00" in raw_bytes[:4096]:
            raise ValueError(f"File '{fname}' contains binary null bytes and cannot be read as text.")
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("cp1252", errors="replace")
        if ext == "json":
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and parsed.get("title"):
                    clean_title = str(parsed["title"]).strip() or clean_title
            except Exception:
                pass
        fmt = ext
    else:
        raise ValueError(
            f"Unsupported file format '.{ext}'. Supported formats: .docx, .pdf, .txt, .md, .json, .csv."
        )

    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError(f"No readable text could be extracted from '{fname}'.")

    return {
        "filename": fname,
        "title": clean_title,
        "format": fmt,
        "text": cleaned,
        "word_count": len(cleaned.split()),
        "char_count": len(cleaned),
    }


def looks_like_prose_roster(raw_text: str) -> bool:
    """
    Distinguishes simple 1-line-per-PC CSV entries ('Name, Fighter 5, Human, @handle')
    from prose/Markdown/DOCX character dossiers or multi-section party sheets.
    """
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    if not lines:
        return False

    prose_markers = re.compile(
        r"^(?:party\s+overview|group\s+name|current\s+level|known\s+associates|shared\s+connection|"
        r"appearance|personality|backstory|background|motivation|secret|secrets|relationships|"
        r"roleplaying\s+notes|inventory|equipment|notes)\s*:",
        re.IGNORECASE,
    )

    for ln in lines:
        if prose_markers.match(ln):
            return True
        if "—" in ln or " - " in ln or len(ln) > 130 or ln.startswith("#"):
            return True
        if ln.count(",") > 4:
            return True
        parts = [p.strip() for p in ln.split(",")]
        if len(parts) == 1 and len(ln.split()) > 4:
            return True
    return False


def _deterministic_prose_roster_fallback(raw_text: str, default_level: str = "Level 1") -> Dict[str, Any]:
    """
    Regex fallback for prose character sheets (e.g. 'Name — Race Class Level (Subclass)')
    when no LLM API key is configured.
    """
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    players: List[Dict[str, Any]] = []
    overview_lines: List[str] = []
    current_pc: Optional[Dict[str, Any]] = None
    in_overview = False

    # Pattern: "Mara Vell — Human Paladin 5 (Oath of the Watchers)"
    header_re = re.compile(
        r"^(?:#+\s*)?(?P<name>[A-Z][^\n]{1,60}?)(?:\s*[—–]\s*|\s+\-{1,2}\s+)(?P<desc>.+?)$"
    )
    field_re = re.compile(
        r"^(Appearance|Personality|Backstory|Background|Motivation|Secret|Secrets|Relationships|Roleplaying Notes)\s*:\s*(.+)$",
        re.IGNORECASE,
    )
    overview_re = re.compile(
        r"^(?:Party Overview|Group Name|Current Level|Known Associates|Shared Connection)\b",
        re.IGNORECASE,
    )

    for ln in lines:
        if overview_re.match(ln) and current_pc is None:
            in_overview = True
            if ln.lower() != "party overview":
                overview_lines.append(ln)
            continue

        m_head = header_re.match(ln)
        if m_head and not field_re.match(ln):
            desc = m_head.group("desc").strip()
            # Ensure descriptor looks like race/class/level rather than a generic heading
            if re.search(r"\b\d+\b|\b(?:level|lvl|fighter|wizard|cleric|rogue|paladin|druid|bard|ranger|barbarian|monk|sorcerer|warlock|artificer)\b", desc, re.IGNORECASE):
                in_overview = False
                if current_pc:
                    players.append(current_pc)
                subclass = ""
                sub_m = re.search(r"\(([^)]+)\)", desc)
                if sub_m:
                    subclass = sub_m.group(1).strip()
                    desc_no_sub = (desc[:sub_m.start()] + desc[sub_m.end():]).strip()
                else:
                    desc_no_sub = desc

                # Split race vs class_level heuristically at common class keyword
                class_kw = re.search(
                    r"\b(Paladin|Wizard|Rogue|Cleric|Druid|Fighter|Barbarian|Bard|Monk|Ranger|Sorcerer|Warlock|Artificer|Blood Hunter)\b.*",
                    desc_no_sub,
                    re.IGNORECASE,
                )
                if class_kw:
                    race = desc_no_sub[:class_kw.start()].strip(" ,-/")
                    class_level = class_kw.group(0).strip()
                else:
                    race = ""
                    class_level = desc_no_sub or default_level

                current_pc = {
                    "character_name": m_head.group("name").strip(),
                    "race": race,
                    "class_level": class_level,
                    "subclasses": subclass,
                    "discord_handle": "",
                    "gold": 0.0,
                    "inventory": [],
                    "dossier_fields": [],
                }
                continue

        if current_pc is not None:
            m_field = field_re.match(ln)
            if m_field:
                current_pc["dossier_fields"].append(f"{m_field.group(1).title()}: {m_field.group(2).strip()}")
            else:
                current_pc["dossier_fields"].append(ln)
        elif in_overview:
            overview_lines.append(ln)

    if current_pc:
        players.append(current_pc)

    dossiers: List[Dict[str, str]] = []
    cleaned_players: List[Dict[str, Any]] = []
    for p in players:
        fields = p.pop("dossier_fields", [])
        if fields:
            dossiers.append({
                "title": f"{p['character_name']} — Character Dossier",
                "content": "\n".join(fields),
            })
        cleaned_players.append(p)

    return {
        "mode": "prose_fallback",
        "party_overview": "\n".join(overview_lines).strip(),
        "players": cleaned_players,
        "character_dossiers": dossiers,
    }


def parse_roster_text(
    raw_text: str,
    api_key: Optional[str] = None,
    default_level: str = "Level 1",
) -> Dict[str, Any]:
    """
    Parses either comma-separated roster lines OR rich prose/DOCX character dossiers
    into clean Player records, Party Overview, and Character Dossiers without creating
    bogus Player rows from descriptive paragraphs or NPCs.
    """
    clean_text = (raw_text or "").strip()
    if not clean_text:
        return {"mode": "empty", "party_overview": "", "players": [], "character_dossiers": []}

    # Fast deterministic path for clean CSV lines
    if not looks_like_prose_roster(clean_text):
        players: List[Dict[str, Any]] = []
        for line in clean_text.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.split(",")]
            if parts and parts[0]:
                players.append({
                    "character_name": parts[0],
                    "class_level": parts[1] if len(parts) > 1 and parts[1] else default_level,
                    "race": parts[2] if len(parts) > 2 else "",
                    "discord_handle": parts[3] if len(parts) > 3 else "",
                    "subclasses": "",
                    "gold": 0.0,
                    "inventory": [],
                })
        return {"mode": "csv", "party_overview": "", "players": players, "character_dossiers": []}

    # Prose / Document roster parsing via LLM (with deterministic fallback)
    prompt = f"""Extract ONLY the Player Characters (PCs) from this party roster / character dossier text.

STRICT RULES:
1. Extract ONLY actual Player Characters (members of the player party). Do NOT create player entries for:
   - Overview headings ("Party Overview", "Group Name", "Shared Connection")
   - Attribute labels ("Appearance", "Personality", "Backstory", "Motivation", "Secret", "Relationships", "Roleplaying Notes")
   - NPCs, mentors, villains, contacts, or factions mentioned inside backstories (e.g. parents, missing siblings, captains, magistrates, guilds).
2. Put group-level context (team/party name, shared patron/deputization, shared invitation) into `party_overview`.
3. For each Player Character, populate:
   - `character_name`: clean character name only
   - `race`: ancestry/species (e.g. "Human", "Half-Elf", "Lightfoot Halfling", "Dwarf", "Tiefling")
   - `class_level`: class and numeric level (e.g. "Paladin 5", "Wizard 5", "Rogue 5", "Cleric 5", "Druid 5"). If level is stated in Party Overview (e.g. "All five sample characters are level 5"), apply that level.
   - `subclasses`: subclass/archetype if stated (e.g. "Oath of the Watchers", "School of Divination")
   - `discord_handle`: if present, else ""
   - `inventory`: ONLY signature starting items explicitly carried/owned by that PC (e.g. ["Polished brass shield", "Rowan staff with embedded iron key"]). Keep concise.
   - `appearance`, `personality`, `backstory`, `motivation`, `secret`, `relationships`, `roleplaying_notes`: concise faithful summaries of each section if present.

TEXT TO PARSE:
{clean_text}
"""
    system_instruction = (
        "You are a precise TTRPG character sheet parser. Return clean structured Player Character sheets "
        "without ever turning descriptive paragraphs, NPCs, or overview headers into separate players."
    )

    try:
        from config import settings

        effective_key = api_key.strip() if api_key is not None else (settings.GEMINI_API_KEY or "")
        if effective_key or getattr(settings, "LLM_BACKEND", "gemini") != "gemini":
            res = LLMService.generate_structured(
                prompt=prompt,
                system_instruction=system_instruction,
                response_schema=ParsedRosterResultSchema,
                api_key=effective_key,
                temperature=0.1,
            )
            parsed_players: List[Dict[str, Any]] = []
            dossiers: List[Dict[str, str]] = []
            for p in res.get("players", []):
                c_name = (p.get("character_name") or "").strip()
                if not c_name:
                    continue
                parsed_players.append({
                    "character_name": c_name,
                    "race": (p.get("race") or "").strip(),
                    "class_level": (p.get("class_level") or default_level).strip(),
                    "subclasses": (p.get("subclasses") or "").strip(),
                    "discord_handle": (p.get("discord_handle") or "").strip(),
                    "gold": float(p.get("gold") or 0.0),
                    "inventory": [str(x).strip() for x in (p.get("inventory") or []) if str(x).strip()],
                })
                dossier_parts = []
                for lbl, key in [
                    ("Appearance", "appearance"),
                    ("Personality", "personality"),
                    ("Backstory", "backstory"),
                    ("Motivation", "motivation"),
                    ("Secret", "secret"),
                    ("Relationships", "relationships"),
                    ("Roleplaying Notes", "roleplaying_notes"),
                ]:
                    val = (p.get(key) or "").strip()
                    if val:
                        dossier_parts.append(f"{lbl}: {val}")
                if dossier_parts:
                    dossiers.append({
                        "title": f"{c_name} — Character Dossier",
                        "content": "\n".join(dossier_parts),
                    })
            if parsed_players:
                return {
                    "mode": "ai_prose",
                    "party_overview": (res.get("party_overview") or "").strip(),
                    "players": parsed_players,
                    "character_dossiers": dossiers,
                }
    except Exception as exc:
        print(f"[doc_parser.parse_roster_text] AI parse fallback triggered: {exc}")

    return _deterministic_prose_roster_fallback(clean_text, default_level=default_level)


def _normalize_inventory_items(raw_items: Any) -> List[str]:
    if not isinstance(raw_items, list):
        return []
    result: List[str] = []
    for item in raw_items:
        if isinstance(item, str) and item.strip():
            result.append(item.strip())
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("item") or "").strip()
            if name:
                result.append(name)
        elif isinstance(item, list) and item:
            name = str(item[0] or "").strip()
            if name:
                result.append(name)
    return result


def _parse_single_character_dict(obj: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize a generic, Pathbuilder 2e, or Foundry VTT character JSON object."""
    if not isinstance(obj, dict):
        return None

    # 1. Pathbuilder 2e export format: {"success": true, "build": {...}} or {"build": {...}}
    if isinstance(obj.get("build"), dict):
        build = obj["build"]
        c_name = str(build.get("name") or "").strip()
        if not c_name:
            return None
        cls = str(build.get("class") or "Adventurer").strip()
        lvl = build.get("level")
        class_level = f"{cls} {lvl}".strip() if lvl is not None else cls
        race = " ".join(x for x in (str(build.get("ancestry") or "").strip(), str(build.get("heritage") or "").strip()) if x)
        money = build.get("money") if isinstance(build.get("money"), dict) else {}
        try:
            gold = float(money.get("gp") or 0.0)
        except (TypeError, ValueError):
            gold = 0.0
        inv = _normalize_inventory_items(build.get("equipment") or [])
        feats = [str(f[0]).strip() for f in (build.get("feats") or []) if isinstance(f, list) and f and str(f[0]).strip()]
        notes_parts = []
        if build.get("background"):
            notes_parts.append(f"Background: {build['background']}")
        if build.get("keyability"):
            notes_parts.append(f"Key Ability: {build['keyability']}")
        if feats:
            notes_parts.append("Feats: " + ", ".join(feats[:15]))
        return {
            "character_name": c_name,
            "race": race,
            "class_level": class_level,
            "subclasses": str(build.get("dualClass") or "").strip(),
            "discord_handle": "",
            "gold": gold,
            "inventory": inv,
            "dossier_notes": "\n".join(notes_parts),
        }

    # 2. Foundry VTT Actor export format: {"name": ..., "type": "character", "system": {...}}
    if isinstance(obj.get("system"), dict) and str(obj.get("type") or "").lower() in ("character", "pc", ""):
        sys_data = obj["system"]
        c_name = str(obj.get("name") or "").strip()
        if c_name and ("details" in sys_data or "attributes" in sys_data or "abilities" in sys_data):
            details = sys_data.get("details") if isinstance(sys_data.get("details"), dict) else {}
            race_val = details.get("race") or details.get("ancestry") or ""
            if isinstance(race_val, dict):
                race_val = race_val.get("value") or ""
            lvl_obj = details.get("level")
            lvl_val = lvl_obj.get("value") if isinstance(lvl_obj, dict) else lvl_obj
            cls_obj = details.get("class")
            cls_val = cls_obj.get("value") if isinstance(cls_obj, dict) else cls_obj
            items_raw = obj.get("items") if isinstance(obj.get("items"), list) else []
            class_items = [str(it.get("name") or "").strip() for it in items_raw if isinstance(it, dict) and it.get("type") == "class"]
            subclass_items = [str(it.get("name") or "").strip() for it in items_raw if isinstance(it, dict) and it.get("type") == "subclass"]
            if not cls_val and class_items:
                cls_val = " / ".join(class_items)
            class_level = f"{cls_val or 'Adventurer'} {lvl_val}".strip() if lvl_val is not None else str(cls_val or "Level 1")
            inv = [
                str(it.get("name") or "").strip()
                for it in items_raw
                if isinstance(it, dict) and it.get("type") in ("weapon", "equipment", "consumable", "loot", "backpack", "treasure") and str(it.get("name") or "").strip()
            ][:40]
            currency = sys_data.get("currency") if isinstance(sys_data.get("currency"), dict) else {}
            try:
                gold = float(currency.get("gp") or 0.0)
            except (TypeError, ValueError):
                gold = 0.0
            bio = details.get("biography")
            bio_val = bio.get("value") if isinstance(bio, dict) else (bio or "")
            bio_clean = re.sub(r"<[^>]+>", " ", str(bio_val or "")).strip()
            return {
                "character_name": c_name,
                "race": str(race_val or "").strip(),
                "class_level": class_level,
                "subclasses": " / ".join(s for s in subclass_items if s),
                "discord_handle": "",
                "gold": gold,
                "inventory": inv,
                "dossier_notes": bio_clean[:2000],
            }

    # 3. Generic normalized character dict
    c_name = str(obj.get("character_name") or obj.get("name") or "").strip()
    if not c_name:
        return None
    try:
        gold = float(obj.get("gold") or 0.0)
    except (TypeError, ValueError):
        gold = 0.0
    notes = str(obj.get("dossier_notes") or obj.get("dossier_markdown") or obj.get("notes") or "").strip()
    return {
        "character_name": c_name,
        "race": str(obj.get("race") or obj.get("ancestry") or "").strip(),
        "class_level": str(obj.get("class_level") or obj.get("class") or "Level 1").strip(),
        "subclasses": str(obj.get("subclasses") or obj.get("subclass") or "").strip(),
        "discord_handle": str(obj.get("discord_handle") or "").strip(),
        "gold": gold,
        "inventory": _normalize_inventory_items(obj.get("inventory") or []),
        "dossier_notes": notes,
    }


def parse_character_json_bytes(raw_bytes: bytes) -> List[Dict[str, Any]]:
    """Parse generic, Pathbuilder 2e, or Foundry VTT character JSON bytes into normalized player entries."""
    if not raw_bytes:
        raise ValueError("Uploaded JSON file is empty.")
    if b"\x00" in raw_bytes[:4096]:
        raise ValueError("Uploaded JSON file contains invalid binary bytes.")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252", errors="replace")

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON syntax: {exc.msg}") from exc

    candidates: List[Dict[str, Any]] = []
    if isinstance(data, list):
        candidates = [x for x in data if isinstance(x, dict)]
    elif isinstance(data, dict):
        if isinstance(data.get("players"), list):
            candidates = [x for x in data["players"] if isinstance(x, dict)]
        elif isinstance(data.get("characters"), list):
            candidates = [x for x in data["characters"] if isinstance(x, dict)]
        else:
            candidates = [data]
    else:
        raise ValueError("JSON root must be a character object, list, or {players: [...]}.")

    parsed: List[Dict[str, Any]] = []
    for cand in candidates:
        item = _parse_single_character_dict(cand)
        if item and item.get("character_name"):
            parsed.append(item)
    return parsed
