"""Read-only EET/XML preflight inspection and conservative game profile hints (DESK-07)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from mod_translation_qa.core.exceptions import EetParseError
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.services.models import ServiceError

_PROFILE_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fallout4", ("fallout4", "fallout 4", "fo4", "commonwealth", "folon", "londonworldspace")),
    ("vegas", ("new vegas", "fnv", "vegas", "mojave", "courier")),
    ("fallout3", ("fallout3", "fallout 3", "fo3", "capital wasteland", "vault 101")),
    ("skyrim", ("skyrim", "dragonborn", "dawnguard", "whiterun", "windhelm", "solitude")),
    ("oblivion", ("oblivion", "cyrodiil", "bruma", "kvatch", "imperial city")),
    ("morrowind", ("morrowind", "vvardenfell", "balmora", "vivec", "seyda neen")),
)


def suggest_profile(xml_path: Path, sample_texts: list[str]) -> tuple[str | None, str]:
    """Suggest a game profile only when clear markers exist; otherwise return (None, reason)."""
    path_hay = str(xml_path).lower()
    for profile_id, markers in _PROFILE_HINTS:
        for m in markers:
            if m in path_hay:
                return profile_id, f"Совпадение по пути файла: «{m}»"
    sample_hay = " ".join(sample_texts).lower()
    for profile_id, markers in _PROFILE_HINTS:
        for m in markers:
            if m in sample_hay:
                return profile_id, f"Совпадение по содержимому первых записей: «{m}»"
    return None, "Недостаточно признаков для автоопределения — выберите игру вручную."


def inspect_xml(xml_path: str | Path) -> dict[str, Any]:
    """Inspect EET/XML strictly read-only without modifying disk."""
    p = Path(xml_path)
    if not p.is_file():
        raise ServiceError("not_found", f"Файл не найден: {p}")
    try:
        doc = EetParser().open(p)
        total = 0
        translated = 0
        has_original = False
        has_translation = False
        sample_texts: list[str] = []
        for rec in doc.iter_records():
            total += 1
            if rec.original:
                has_original = True
                if len(sample_texts) < 40:
                    sample_texts.append(rec.original[:160])
            if rec.translation:
                has_translation = True
                translated += 1
    except EetParseError as exc:
        raise ServiceError("bad_request", f"Неподдерживаемая или повреждённая структура XML: {exc}") from exc
    except PermissionError as exc:
        raise ServiceError("forbidden", f"Нет доступа к файлу: {p}") from exc
    except OSError as exc:
        raise ServiceError("bad_request", f"Не удалось прочитать файл: {exc}") from exc

    suggested, reason = suggest_profile(p, sample_texts)
    return {
        "xml_path": str(p.resolve()),
        "file_name": p.name,
        "size_bytes": doc.size_bytes,
        "encoding": doc.encoding,
        "bom": doc.bom,
        "newline_style": doc.newline_style,
        "record_count": total,
        "translated_count": translated,
        "has_original": has_original,
        "has_translation": has_translation,
        "sha256": doc.raw_sha256,
        "suggested_profile": suggested,
        "profile_reason": reason,
    }
