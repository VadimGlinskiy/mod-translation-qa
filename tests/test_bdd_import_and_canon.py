"""Tests for BDD import converter and canonical BDD issue serialization."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from mod_translation_qa.context.discovery import _load_reference_pairs
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.services.bdd_import import import_to_bdd
from mod_translation_qa.worker.handlers.issues import serialize_issue


def test_import_to_bdd_from_xml_and_tsv(tmp_path: Path) -> None:
    xml = tmp_path / "canon.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<DocumentElement>\n"
        "  <ESP><GRUP>CELL</GRUP><ID>00000001</ID><EDID>Whiterun</EDID><CHAMP>FULL</CHAMP>"
        "<INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Whiterun</ORIGINAL><TRADUIT>Вайтран</TRADUIT></ESP>\n"
        "</DocumentElement>\n",
        encoding="utf-8",
    )
    tsv = tmp_path / "extra.tsv"
    tsv.write_text("grup\tchamp\torig\ttrad\nQUST\tFULL\tBleak Falls Barrow\tВетреный пик\n", encoding="utf-8")

    db = tmp_path / "bdd.sqlite"
    assert import_to_bdd(xml, db) == 1
    assert import_to_bdd(tsv, db) == 1

    ctx = ProjectContext(root=str(tmp_path))
    pairs = _load_reference_pairs(db, "bdd_database", ctx)
    assert ctx.warnings == []
    assert len(pairs) == 2
    by_src = {p.original: p.translation for p in pairs}
    assert by_src["Whiterun"] == "Вайтран"
    assert by_src["Bleak Falls Barrow"] == "Ветреный пик"


def test_serialize_issue_exposes_bdd_canon() -> None:
    fake = SimpleNamespace(
        record_id="CELL:00000001:Whiterun:FULL:0",
        rule_id="term_mismatch",
        severity=SimpleNamespace(value="warning"),
        category=SimpleNamespace(value="terminology"),
        message="Расхождение с каноном",
        original_fragment="Whiterun",
        suggestion="Вайтран",
        source="bdd",
        context={"bdd_translation": "Вайтран"},
    )
    out = serialize_issue(fake, 0)
    assert out["bdd_canon"] == "Вайтран"
