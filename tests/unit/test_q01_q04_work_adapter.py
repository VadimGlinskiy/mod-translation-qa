from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from mod_translation_qa.integrations.base import IntegrationError
from mod_translation_qa.integrations.eet import (
    EetTranslatorIntegration,
    _outputs_sha256,
    load_work_translations,
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_backup(path: Path) -> Path:
    path.write_text(
        '<?xml version="1.0" standalone="yes"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>E1</EDID><INDEX>0</INDEX>'
        '<ORIGINAL>Hello.</ORIGINAL><TRADUIT></TRADUIT><STATUS>0</STATUS></ESP>'
        '<ESP><ID>01000002</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>E2</EDID><INDEX>0</INDEX>'
        '<ORIGINAL>Hello.</ORIGINAL><TRADUIT></TRADUIT><STATUS>0</STATUS></ESP>'
        '</DocumentElement>',
        encoding="utf-8-sig",
    )
    return path


def test_q01_prefers_verified_output_xml_and_falls_back_when_maps_newer(tmp_path: Path) -> None:
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    backup = _write_backup(work / "orig_backup.xml")
    (work / "out" / "dial_01.json").write_text('{"0":"Привет."}', encoding="utf-8")
    out_xml = tmp_path / "mod_ru.xml"
    out_xml.write_text(backup.read_text(encoding="utf-8-sig").replace("<TRADUIT></TRADUIT>", "<TRADUIT>Привет.</TRADUIT>"), encoding="utf-8-sig")

    manifest = {
        "source_xml_sha256": _sha(backup),
        "output_xml": str(out_xml),
        "output_xml_sha256": _sha(out_xml),
        "output_inputs_sha256": _outputs_sha256(work),
    }
    (work / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    adapter = EetTranslatorIntegration()
    eff, kind, _ = adapter.materialize_work_xml(work, tmp_path / "eff1.xml")
    assert kind == "verified_output_xml"
    assert eff == out_xml

    # Now update out/dial_01.json so maps are newer than output_xml -> must overlay pending!
    (work / "out" / "dial_01.json").write_text('{"0":"Здравствуй."}', encoding="utf-8")
    eff2, kind2, _ = adapter.materialize_work_xml(work, tmp_path / "eff2.xml")
    assert kind2 == "pending_out_json"
    assert "Здравствуй." in eff2.read_text(encoding="utf-8-sig")


def test_q02_q03_rejects_unregistered_files_duplicate_keys_noncanonical_indices_and_dup_cycles(tmp_path: Path) -> None:
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    backup = _write_backup(work / "orig_backup.xml")

    # Duplicate JSON key rejected
    (work / "out" / "dial_01.json").write_text('{"0":"А","0":"Б"}', encoding="utf-8")
    with pytest.raises(IntegrationError, match="Duplicate JSON key"):
        load_work_translations(work)

    # Non-canonical numeric key ("01") rejected
    (work / "out" / "dial_01.json").write_text('{"01":"А"}', encoding="utf-8")
    with pytest.raises(IntegrationError, match="canonical"):
        load_work_translations(work)

    # Cycle in dups.json rejected
    (work / "out" / "dial_01.json").write_text('{"0":"Привет."}', encoding="utf-8")
    (work / "dups.json").write_text('{"1":"2","2":"1"}', encoding="utf-8")
    with pytest.raises(IntegrationError, match="Cycle"):
        load_work_translations(work)

    # Chain in dups.json resolves regardless of order (2->1->0)
    (work / "dups.json").write_text('{"2":"1","1":"0"}', encoding="utf-8")
    merged = load_work_translations(work)
    assert merged == {0: "Привет.", 1: "Привет.", 2: "Привет."}

    # Registry blocks unregistered extra file in out/
    (work / "dups.json").unlink()
    (work / "out" / "rogue.json").write_text('{"1":"Чужой"}', encoding="utf-8")
    reg = {"source_xml_sha256": _sha(backup), "outputs": {"out/dial_01.json": {"expected_indices": [0]}}}
    with pytest.raises(IntegrationError, match="Unregistered"):
        load_work_translations(work, registry=reg)


def test_q04_outputs_sha256_includes_dups_json(tmp_path: Path) -> None:
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    (work / "out" / "dial_01.json").write_text('{"0":"Привет."}', encoding="utf-8")
    h1 = _outputs_sha256(work)
    (work / "dups.json").write_text('{"1":"0"}', encoding="utf-8")
    h2 = _outputs_sha256(work)
    assert h1 != h2
