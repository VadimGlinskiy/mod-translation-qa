from __future__ import annotations

import json
import shutil
from pathlib import Path

from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.integrations.base import BaseIntegration, IntegrationError
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.eet_writer import EetWriter, TextEdit


def load_work_translations(work_dir: str | Path) -> dict[int, str]:
    """Read the translator's pending out/*.json files without touching its database."""
    work = Path(work_dir)
    out_dir = work / "out"
    if not out_dir.is_dir():
        raise IntegrationError(f"Not a translator work dir (missing out/): {work}")
    merged: dict[int, str] = {}
    for path in sorted(out_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            try:
                merged[int(key)] = value
            except (TypeError, ValueError):
                continue
    dups = work / "dups.json"
    if dups.exists():
        for duplicate, primary in json.loads(dups.read_text(encoding="utf-8")).items():
            if int(primary) in merged:
                merged[int(duplicate)] = merged[int(primary)]
    return merged


class EetTranslatorIntegration(BaseIntegration):
    """Minimal, non-invasive bridge to morrowind-mod-translator."""

    name = "morrowind-mod-translator"

    def __init__(self, translator_repo: str | Path) -> None:
        self.repo = Path(translator_repo)

    def available(self) -> bool:
        return (self.repo / "eet_tool.py").is_file()

    def overlay_pending(self, source_xml: str | Path, work_dir: str | Path, destination: str | Path) -> Path:
        """Copy the XML and overlay pending translations, so QA can check them before apply."""
        if not self.available():
            raise IntegrationError(f"eet_tool.py not found in {self.repo}")
        source = Path(source_xml)
        dest = Path(destination)
        merged = load_work_translations(work_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        document = EetParser().open(dest)
        edits: list[TextEdit] = []
        for record in document.iter_records():
            new_text = merged.get(record.ordinal)
            if new_text is None or new_text == record.translation:
                continue
            if record.translation:
                edits.append(
                    TextEdit(
                        record_ordinal=record.ordinal,
                        record_id=record.record_id,
                        fragment_start=0,
                        fragment_end=len(record.translation),
                        before_fragment=record.translation,
                        after_fragment=new_text,
                        before_text=record.translation,
                        after_text=new_text,
                        rule_id="translator_pending",
                        level="review",
                    )
                )
            else:
                edits.append(
                    TextEdit(
                        record_ordinal=record.ordinal,
                        record_id=record.record_id,
                        fragment_start=0,
                        fragment_end=0,
                        before_fragment="",
                        after_fragment=new_text,
                        before_text="",
                        after_text=new_text,
                        rule_id="translator_pending",
                        level="review",
                    )
                )
        if edits:
            EetWriter().apply(
                dest,
                edits,
                expected_file_sha256=sha256_bytes(dest.read_bytes()),
                backup_dir=None,
                journal_dir=None,
                run_id="overlay",
            )
        return dest
