from __future__ import annotations

import json
from types import SimpleNamespace

from mod_translation_qa.autofix.engine import AutoFixEngine
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.models import AutofixLevel, Issue, IssueCategory, Severity
from mod_translation_qa.integrations.eet import load_work_translations
from mod_translation_qa.parsers.eet_parser import EetParser


def _xml() -> bytes:
    return b'''<?xml version="1.0" encoding="utf-8"?>
<DocumentElement><ESP><GRUP>INFO</GRUP><ID>0001</ID><EDID>hello</EDID>
<CHAMP>NAME</CHAMP><ORIGINAL>Wait! Really?</ORIGINAL><TRADUIT>Wait ! Really ?</TRADUIT>
<INDEX>-1</INDEX><STATUS>50</STATUS></ESP></DocumentElement>
'''


def test_export_patch_merges_local_edits_in_translator_out_format(tmp_path, profile) -> None:
    work = tmp_path / "work" / "Mod"
    out = work / "out"
    out.mkdir(parents=True)
    (out / "chunk_000.json").write_text(
        json.dumps({"0": "Wait ! Really ?", "1": "Существующий перевод"}, ensure_ascii=False),
        encoding="utf-8",
    )
    patch_path = out / "qa_fixes.json"
    source = tmp_path / "source.xml"
    source_bytes = _xml()
    source.write_bytes(source_bytes)
    record = next(EetParser().open(source).iter_records())
    issues = [
        Issue(
            record_id=record.record_id,
            record_uid=record.record_uid,
            record_ordinal=record.ordinal,
            analyzer="technical",
            rule_id="space_before_punctuation",
            severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL,
            message="Лишний пробел перед знаком",
            original_fragment=record.translation[start : start + 2],
            suggestion=record.translation[start + 1],
            fragment_start=start,
            fragment_end=start + 2,
            autofix_level=AutofixLevel.SAFE,
        )
        for start in (4, 13)
    ]
    qa_result = SimpleNamespace(
        run_id="patch-run",
        file_sha256=EetParser().open(source).raw_sha256,
        issues=issues,
    )
    fake_qa = SimpleNamespace(
        check_file=lambda *args, **kwargs: qa_result,
        config=QaConfig(),
        profile=profile,
    )

    result = AutoFixEngine(qa_engine=fake_qa).run(
        source,
        mode="safe",
        progress=False,
        export_patch_path=patch_path,
    )  # type: ignore[arg-type]

    assert result.status == "patch_exported"
    assert result.applied == 1
    assert source.read_bytes() == source_bytes
    assert json.loads(patch_path.read_text(encoding="utf-8")) == {"0": "Wait! Really?"}
    assert load_work_translations(work) == {0: "Wait! Really?", 1: "Существующий перевод"}
