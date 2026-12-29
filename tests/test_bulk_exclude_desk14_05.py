from __future__ import annotations

from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.services import EditingService

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello one</ORIGINAL><TRADUIT>Привет первый</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>R2</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello two</ORIGINAL><TRADUIT>Привет второй</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_bulk_replace_excludes_unchecked_rows(tmp_path: Path) -> None:
    xml = tmp_path / "excl.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    recs = list(EetParser().iter_records(xml))
    r1_id, r2_id = recs[0].record_id, recs[1].record_id

    editor = EditingService(xml, profile_id="skyrim")
    prev = editor.preview_or_apply_bulk_replace("Привет", "Здравствуй", dry_run=True, exclude_record_ids=[r2_id])
    assert prev["matched_records"] == 1
    assert prev["excluded_count"] == 1

    res = editor.preview_or_apply_bulk_replace(
        "Привет",
        "Здравствуй",
        dry_run=False,
        exclude_record_ids=[r2_id],
        preview_sha256=prev["preview_sha256"],
        preview_id=prev["preview_id"],
    )
    assert res["applied_records"] == 1
    assert res["excluded_count"] == 1

    after = {r.record_id: r.translation for r in EetParser().iter_records(xml)}
    assert after[r1_id] == "Здравствуй первый"
    assert after[r2_id] == "Привет второй"
