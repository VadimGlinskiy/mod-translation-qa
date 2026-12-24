from __future__ import annotations

import json
import re
from pathlib import Path

from mod_translation_qa.context.models import GlossaryEntry, PlotFact, ProjectContext

_ARROW_RE = re.compile(r"^\s*[-*]\s+(?:\[([A-Z0-9_]{2,5})\]\s+)?(.+?)\s*(?:->|=>|—|–|:)\s*(.+?)\s*$")
_TABLE_RE = re.compile(r"^\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|")
_SECTION_RE = re.compile(r"^#{1,4}\s+(.+?)\s*$")
_PLOT_ATTRIBUTE_RE = re.compile(
    r"(?i)^\s*(?P<key>gender|sex|пол|faction|фракция|role|роль|relationship|отношение)\s*[:=]\s*(?P<value>.+?)\s*$"
)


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
    """Keep every summary paragraph traceable and extract its terms and style notes."""
    glossary: list[GlossaryEntry] = []
    facts: list[PlotFact] = []
    style: list[str] = []
    section = ""
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if not paragraph:
            return
        text = " ".join(line.strip() for line in paragraph if line.strip())
        paragraph.clear()
        if not text:
            return
        clean_text = re.sub(r"\s+", " ", text).strip()
        if not clean_text:
            return
        structured = _structured_plot_fact(clean_text, section, origin)
        if structured is not None:
            facts.append(structured)
            return
        facts.append(
            PlotFact(
                subject=section or path.stem,
                fact=clean_text,
                origin=origin,
                confidence=0.6,
            )
        )
        if any(marker in section.casefold() for marker in ("стиль", "тон", "обращение")):
            style.append(clean_text.lstrip("-* ").strip())

    for line in _read_text(path).splitlines():
        sec = _SECTION_RE.match(line)
        if sec:
            flush_paragraph()
            section = sec.group(1).strip()
            continue
        text = line.strip()
        if not text:
            flush_paragraph()
            continue
        if "термин" in section.casefold() or "глоссар" in section.casefold():
            match = _ARROW_RE.match(text)
            if match:
                group, source, canonical = match.group(1) or "", match.group(2).strip(), match.group(3).strip()
                glossary.append(
                    GlossaryEntry(
                        source=source,
                        canonical=canonical,
                        origin=origin,
                        priority="plot",
                        groups=[group] if group else [],
                        notes=section,
                    )
                )
        paragraph.append(text)
    flush_paragraph()
    return glossary, facts, style


def _structured_plot_fact(text: str, section: str, origin: str) -> PlotFact | None:
    if not any(marker in section.casefold() for marker in ("character", "персонаж", "геро")):
        return None
    clean = re.sub(r"^\s*[-*]\s*", "", text).strip()
    parts = [part.strip() for part in re.split(r"\s*[|;]\s*", clean) if part.strip()]
    if not parts:
        return None
    name = parts[0]
    first_attribute = _PLOT_ATTRIBUTE_RE.match(name)
    if first_attribute is None and ":" in name:
        possible_name, possible_attribute = name.split(":", 1)
        if _PLOT_ATTRIBUTE_RE.match(possible_attribute.strip()):
            name = possible_name.strip()
            parts[0] = possible_attribute.strip()
    if not name or _PLOT_ATTRIBUTE_RE.match(name):
        return None

    attributes: dict[str, str] = {}
    for part in parts[1:] if parts[0] == name else parts:
        match = _PLOT_ATTRIBUTE_RE.match(part)
        if match is None:
            continue
        key = match.group("key").casefold()
        value = match.group("value").strip().strip("`\"' ")
        if key in {"gender", "sex", "пол"}:
            normalized = _normalize_gender(value)
            if normalized:
                attributes["gender"] = normalized
        elif key in {"faction", "фракция"}:
            attributes["faction"] = value
        elif key in {"role", "роль"}:
            attributes["role"] = value
        elif key in {"relationship", "отношение"}:
            attributes["relationship"] = value
    if not attributes:
        return None
    return PlotFact(subject=name, fact=text, origin=origin, confidence=1.0, attributes=attributes)


def _normalize_gender(value: str) -> str:
    normalized = value.strip().casefold()
    if normalized in {"f", "female", "feminine", "woman", "жен", "женщина", "женский", "ж"}:
        return "femn"
    if normalized in {"m", "male", "masculine", "man", "муж", "мужчина", "мужской", "м"}:
        return "masc"
    if normalized in {"n", "neuter", "средний", "ср"}:
        return "neut"
    return ""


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
