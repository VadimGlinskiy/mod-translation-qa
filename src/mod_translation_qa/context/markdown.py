from __future__ import annotations

import json
import re
from pathlib import Path

from mod_translation_qa.context.models import GlossaryEntry, PlotFact, ProjectContext

_ARROW_RE = re.compile(r"^\s*[-*]\s+(?:\[([A-Z0-9_]{2,5})\]\s+)?(.+?)\s*(?:->|=>|—|–|:)\s*(.+?)\s*$")
_TABLE_RE = re.compile(r"^\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|")
_TERMS_RE = re.compile(r"\b([A-Z][A-Za-z'’\- ]{1,40}?)\s*[-–—]\s*([А-ЯЁа-яё][А-ЯЁа-яё'’\- ]{1,45})")
_ID_RE = re.compile(r"`([A-Za-z0-9_\-]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]{2,60})\*\*")
_SECTION_RE = re.compile(r"^#{1,4}\s+(.+?)\s*$")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _category_of(section: str, name: str) -> str:
    s = section.casefold()
    n = name.casefold()
    if any(x in s for x in ("faction", "организац", "фракц")):
        return "faction"
    if any(x in s for x in ("location", "settlement", "region", "локац", "места", "город")):
        return "location"
    if any(x in s for x in ("character", "name", "персонаж", "имена", "модовые имена")):
        return "character"
    if any(x in s for x in ("item", "предмет", "артефакт", "artifact")):
        return "item"
    if any(x in s or x in n for x in ("spell", "заклин")):
        return "spell"
    return ""


def parse_glossary_markdown(path: Path, *, origin: str, priority: str = "project") -> list[GlossaryEntry]:
    """Read CANON_GLOSSARY.md / GLOSSARY.md / micro-glossaries without changing their format."""
    entries: list[GlossaryEntry] = []
    section = ""
    for line in _read_text(path).splitlines():
        sec = _SECTION_RE.match(line)
        if sec:
            section = sec.group(1).strip()
            continue
        match = _ARROW_RE.match(line) or _TABLE_RE.match(line)
        if match is None:
            continue
        if match.re is _TABLE_RE:
            source, canonical = match.group(1).strip(), match.group(2).strip()
            group = ""
        else:
            group, source, canonical = match.group(1) or "", match.group(2).strip(), match.group(3).strip()
        if not source or not canonical or source.lower() in {"original", "source", "english", "оригинал"}:
            continue
        entries.append(
            GlossaryEntry(
                source=source,
                canonical=canonical,
                category=_category_of(section, source),
                origin=origin,
                priority=priority,
                groups=[group] if group else [],
                notes=section,
            )
        )
    return entries


def parse_plot_summary(path: Path, *, origin: str) -> tuple[list[GlossaryEntry], list[PlotFact], list[str]]:
    """Extract terminology lines, character/story facts and style notes from Plot Summary.md."""
    glossary: list[GlossaryEntry] = []
    facts: list[PlotFact] = []
    style: list[str] = []
    section = ""
    for line in _read_text(path).splitlines():
        sec = _SECTION_RE.match(line)
        if sec:
            section = sec.group(1).strip()
            continue
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if "термин" in section.casefold() or "глоссар" in section.casefold():
            for m in re.finditer(r"([A-Za-z][A-Za-z'’\- ]{1,40}?)\s*[-–—]\s*([А-ЯЁа-яё][А-ЯЁа-яё'’\- ]{1,45})", text):
                glossary.append(
                    GlossaryEntry(
                        source=m.group(1).strip().strip(",.;:"),
                        canonical=m.group(2).strip().strip(",.;:"),
                        origin=origin,
                        priority="plot",
                        notes=section,
                    )
                )
        if "стиль" in section.casefold():
            style.append(text.lstrip("-* ").strip())
        for bold in _BOLD_RE.findall(text):
            if re.search(r"[А-ЯЁа-яё]", bold):
                facts.append(PlotFact(subject=bold.strip(), fact=text[:300], origin=origin, confidence=0.5))
        for quest_id in _ID_RE.findall(text):
            facts.append(PlotFact(subject=quest_id, fact=text[:300], origin=origin, confidence=0.55))
    return glossary, facts, style


def glossary_from_json(path: Path, *, origin: str, priority: str = "project") -> list[GlossaryEntry]:
    try:
        data = json.loads(_read_text(path))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, (dict, list)):
        return []
    result: list[GlossaryEntry] = []
    items = data.items() if isinstance(data, dict) else enumerate(data)
    for key, value in items:
        if isinstance(value, str):
            source = str(key).strip()
            canonical = value.strip()
            groups: list[str] = []
            champs: list[str] = []
            gender = ""
            animacy = ""
            indeclinable = False
            forms: dict[str, str] = {}
            variants: list[str] = []
            notes = ""
        elif isinstance(value, dict):
            source = str(value.get("orig") or value.get("source") or value.get("original") or key).strip()
            canonical = str(
                value.get("ru") or value.get("canonical") or value.get("target") or value.get("translation") or ""
            ).strip()
            group = value.get("grup", value.get("group", ""))
            groups = _string_list(value.get("groups", group))
            champs = _string_list(value.get("champs", value.get("champ", "")))
            gender = _normalize_gender(value.get("gender", value.get("sex", "")))
            animacy = str(value.get("animacy") or "").strip().casefold()
            if animacy not in {"anim", "inan"}:
                animacy = ""
            indeclinable = bool(value.get("indeclinable", False))
            raw_forms = value.get("forms", {})
            forms = {
                str(case): str(form).strip()
                for case, form in raw_forms.items()
                if isinstance(raw_forms, dict) and isinstance(form, str) and form.strip()
            } if isinstance(raw_forms, dict) else {}
            variants = _string_list(value.get("allowed_variants", value.get("variants", [])))
            notes = str(value.get("notes", value.get("note", "")) or "")
        else:
            continue
        if source and canonical:
            result.append(
                GlossaryEntry(
                    source=source,
                    canonical=canonical,
                    gender=gender,
                    animacy=animacy,
                    indeclinable=indeclinable,
                    forms=forms,
                    allowed_variants=variants,
                    groups=groups,
                    champs=champs,
                    notes=notes,
                    origin=origin,
                    priority=priority,
                )
            )
    return result


def _string_list(value) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _normalize_gender(value) -> str:
    normalized = str(value or "").strip().casefold()
    return {
        "м": "masc",
        "m": "masc",
        "male": "masc",
        "masc": "masc",
        "мужской": "masc",
        "ж": "femn",
        "f": "femn",
        "female": "femn",
        "femn": "femn",
        "женский": "femn",
        "с": "neut",
        "n": "neut",
        "neuter": "neut",
        "neut": "neut",
    }.get(normalized, "")


def parse_manifest(path: Path) -> dict:
    try:
        data = json.loads(_read_text(path))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}
