from __future__ import annotations

import json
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
        return SimpleNamespace(run_id="run-post", status=QaStatus.PASSED, issues=[])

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
    journal = [json.loads(line) for line in open(result.journal_path, encoding="utf-8")]
    assert journal[0]["mode"] == "safe"
    assert journal[1]["rule_id"] == "space_before_punctuation"
    assert journal[1]["before_fragment"] == " !"
    assert journal[1]["after_fragment"] == "!"
    assert [entry["result"] for entry in journal if entry["type"] == "result"] == [
        "applied",
        "post_check_passed",
    ]
    fixed_bytes = path.read_bytes()

    repeated = AutoFixEngine(qa_engine=fake_qa).run(path, mode="safe", progress=False)  # type: ignore[arg-type]

    assert repeated.status == "no_changes"
    assert path.read_bytes() == fixed_bytes


def test_fix_rolls_back_a_new_blocking_error_even_when_error_count_is_unchanged(tmp_path, profile) -> None:
    path = tmp_path / "translation.xml"
    original_bytes = _xml()
    path.write_bytes(original_bytes)
    record = next(EetParser().open(path).iter_records())
    fix_issue = Issue(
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
    old_error = Issue(
        record_id=record.record_id,
        record_uid=record.record_uid,
        record_ordinal=record.ordinal,
        analyzer="technical",
        rule_id="existing_blocking_problem",
        severity=Severity.ERROR,
        category=IssueCategory.TECHNICAL,
        message="Старая блокирующая ошибка",
    )
    new_error = Issue(
        record_id=record.record_id,
        record_uid=record.record_uid,
        record_ordinal=record.ordinal,
        analyzer="technical",
        rule_id="new_blocking_problem",
        severity=Severity.ERROR,
        category=IssueCategory.TECHNICAL,
        message="Новая блокирующая ошибка",
    )
    calls = []

    def check_file(target, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return SimpleNamespace(
                run_id="run-rollback",
                file_sha256=EetParser().open(target).raw_sha256,
                issues=[fix_issue, old_error],
            )
        return SimpleNamespace(status=QaStatus.ISSUES_FOUND, issues=[new_error])

    fake_qa = SimpleNamespace(
        check_file=check_file,
        config=QaConfig(backup_dir=tmp_path / "backups", journal_dir=tmp_path / "journal"),
        profile=profile,
    )
    result = AutoFixEngine(qa_engine=fake_qa).run(path, mode="safe", progress=False)  # type: ignore[arg-type]

    assert result.status == "rolled_back"
    assert result.messages == ["post-check found new blocking errors; changes rolled back"]
    assert path.read_bytes() == original_bytes
