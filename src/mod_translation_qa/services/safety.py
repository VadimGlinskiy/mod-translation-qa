"""Shared safety guards for single, bulk, autofix, and agent XML edits (DESK-01.04)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from mod_translation_qa.core.models import RecordKind
from mod_translation_qa.parsers.eet_writer import TextEdit
from mod_translation_qa.services.models import ServiceError

PROTECTED_SCRIPT_GRUPS = frozenset({"SCPT"})
PROTECTED_SCRIPT_CHAMPS = frozenset({"SCTX", "SCDA"})


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_protected_script_record(rec: Any) -> bool:
    if getattr(rec, "kind", None) == RecordKind.SCRIPT:
        return True
    ident = getattr(rec, "identity", None)
    if ident is None:
        return False
    return (
        str(ident.grup or "").upper() in PROTECTED_SCRIPT_GRUPS
        or str(ident.champ or "").upper() in PROTECTED_SCRIPT_CHAMPS
    )


def verify_expected_sha(xml_path: Path, expected_sha256: str) -> str:
    current_sha = sha256_file(xml_path)
    if expected_sha256 and expected_sha256.casefold() != current_sha.casefold():
        raise ServiceError("conflict", "file changed since preview; run preview again")
    return current_sha


def verify_expected_translation(rec: Any, expected_text: str | None) -> None:
    if isinstance(expected_text, str) and rec.translation != expected_text:
        raise ServiceError("conflict", "translation changed on disk since card was loaded")


def build_full_replace_edit(
    rec: Any,
    after_text: str,
    *,
    rule_id: str,
    level: str = "review",
) -> TextEdit:
    before_text = rec.translation
    return TextEdit(
        record_ordinal=rec.ordinal,
        record_id=rec.record_id,
        fragment_start=0,
        fragment_end=len(before_text),
        before_fragment=before_text,
        after_fragment=after_text,
        before_text=before_text,
        after_text=after_text,
        rule_id=rule_id,
        level=level,
    )
