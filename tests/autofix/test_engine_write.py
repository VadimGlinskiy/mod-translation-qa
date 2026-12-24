from __future__ import annotations

from types import SimpleNamespace

from mod_translation_qa.autofix.engine import AutoFixEngine
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.models import AutofixLevel, Issue, IssueCategory, QaStatus, Severity
from mod_translation_qa.parsers.eet_parser import EetParser


def _xml() -> bytes:
    return b'''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement><ESP><GRUP>INFO</GRUP><ID>0001</ID><EDID>hello</EDID>
<CHAMP>NAME</CHAMP><ORIGINAL>Hello!</ORIGINAL><TRADUIT>Hello !</TRADUIT>
<INDEX>-1</INDEX><STATUS>50</STATUS></ESP></DocumentElement>
'''


def test_fix_rechecks_only_changed_records_with_required_analyzers(tmp_path, profile) -> None:
    path = tmp_path / "translation.xml"
    path.write_bytes(_xml())
    record = next(EetParser().open(path).iter_records())
    issue = Issue(
        record_id=record.record_id,
        record_uid=record.record_uid,
        record_ordinal=record.ordinal,
        analyzer="technical",
        rule_id="space_before_punctuation",
        severity=Severity.WARNING,
        category=IssueCategory.TECHNICAL,
        message="Лишний пробел перед знаком",
        original_fragment=" !",
        suggestion="!",
        fragment_start=5,
        fragment_end=7,
        autofix_level=AutofixLevel.SAFE,
    )
    calls = []

    def check_file(target, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return SimpleNamespace(
                run_id="run-1",
                file_sha256=EetParser().open(target).raw_sha256,
                issues=[issue],
            )
        return SimpleNamespace(status=QaStatus.PASSED, issues=[])

    fake_qa = SimpleNamespace(
        check_file=check_file,
        config=QaConfig(backup_dir=tmp_path / "backups", journal_dir=tmp_path / "journal"),
        profile=profile,
    )
    result = AutoFixEngine(qa_engine=fake_qa).run(path, mode="safe", progress=False)  # type: ignore[arg-type]

    assert result.status == "applied"
    assert calls[1]["analyzers"] == {"technical", "morphology", "terminology"}
    assert calls[1]["record_ids"] == {record.record_id}
    assert next(EetParser().open(path).iter_records()).translation == "Hello!"
