from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.integrations.base import IntegrationError
from mod_translation_qa.integrations.eet import (
    OblivionTranslatorIntegration,
    _outputs_sha256,
    translator_integration_for_profile,
)

_ALL_GAMES = ("oblivion", "morrowind", "skyrim", "fallout3", "vegas", "fallout4")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_oblivion_work(tmp_path: Path) -> tuple[Path, Path, Path, dict]:
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    backup = work / "orig_backup.xml"
    backup.write_text(
        '<?xml version="1.0" standalone="yes"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>BOOK</GRUP><CHAMP>DESC</CHAMP><EDID>TestBook</EDID><INDEX>1</INDEX>'
        '<ORIGINAL>&lt;IMG src="Book/fancy_font/w_69x62.dds" width=69 height=62&gt;What a tale.</ORIGINAL>'
        '<TRADUIT></TRADUIT><STATUS>0</STATUS></ESP>'
        '<ESP><ID>01000002</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>TestLine</EDID><INDEX>1</INDEX>'
        '<ORIGINAL>Hello friend.</ORIGINAL><TRADUIT></TRADUIT><STATUS>0</STATUS></ESP>'
        '</DocumentElement>',
        encoding="utf-8-sig",
    )
    out_xml = tmp_path / "mod_ru.xml"
    out_xml.write_text(
        '<?xml version="1.0" standalone="yes"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>BOOK</GRUP><CHAMP>DESC</CHAMP><EDID>TestBook</EDID><INDEX>1</INDEX>'
        '<ORIGINAL>&lt;IMG src="Book/fancy_font/w_69x62.dds" width=69 height=62&gt;What a tale.</ORIGINAL>'
        '<TRADUIT>&lt;IMG src="Book_rus/fancy_font/r_10.dds" width=65 height=70&gt;Какая история.</TRADUIT><STATUS>50</STATUS></ESP>'
        '<ESP><ID>01000002</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>TestLine</EDID><INDEX>1</INDEX>'
        '<ORIGINAL>Hello friend.</ORIGINAL><TRADUIT>Привет, друг.</TRADUIT><STATUS>50</STATUS></ESP>'
        '</DocumentElement>',
        encoding="utf-8-sig",
    )
    (work / "out" / "books_01.json").write_text(
        json.dumps({"0": '<IMG src="Book_rus/fancy_font/r_10.dds" width=65 height=70>Какая история.'}, ensure_ascii=False),
        encoding="utf-8",
    )
    (work / "out" / "dial_01.json").write_text(
        json.dumps({"1": "Привет, друг."}, ensure_ascii=False),
        encoding="utf-8",
    )
    reg = {
        "source_xml_sha256": _sha(backup),
        "total_esps": 2,
        "outputs": {
            "out/books_01.json": {"expected_indices": [0]},
            "out/dial_01.json": {"expected_indices": [1]},
        },
    }
    reg_path = work / "output_registry.json"
    reg_path.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")

    manifest = {
        "source_xml_sha256": _sha(backup),
        "output_xml": str(out_xml),
        "output_xml_sha256": _sha(out_xml),
        "output_inputs_sha256": _outputs_sha256(work),
        "output_registry": "output_registry.json",
        "output_registry_sha256": _sha(reg_path),
    }
    (work / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return work, backup, out_xml, manifest


@pytest.mark.parametrize("profile_id", _ALL_GAMES)
def test_q05_adapter_works_isolated_for_all_six_games(tmp_path: Path, profile_id: str) -> None:
    work = tmp_path / profile_id / "work"
    (work / "out").mkdir(parents=True)
    backup = work / "orig_backup.xml"
    champ = "NAME" if profile_id == "morrowind" else "NAM1"
    backup.write_text(
        f'<?xml version="1.0" encoding="utf-8"?><DocumentElement>'
        f'<ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>{champ}</CHAMP><EDID>E1</EDID><INDEX>0</INDEX>'
        f'<ORIGINAL>Hello.</ORIGINAL><TRADUIT></TRADUIT><STATUS>0</STATUS></ESP></DocumentElement>',
        encoding="utf-8",
    )
    out_xml = tmp_path / profile_id / "mod_ru.xml"
    out_xml.write_text(
        backup.read_text(encoding="utf-8").replace("<TRADUIT></TRADUIT>", "<TRADUIT>Привет.</TRADUIT>"),
        encoding="utf-8",
    )
    (work / "out" / "dial_01.json").write_text('{"0":"Привет."}', encoding="utf-8")
    manifest = {
        "source_xml_sha256": _sha(backup),
        "output_xml": str(out_xml),
        "output_xml_sha256": _sha(out_xml),
        "output_inputs_sha256": _outputs_sha256(work),
    }
    (work / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    # Does NOT require any translator repo installed on disk
    adapter = translator_integration_for_profile(profile_id)
    assert adapter.available() is True
    eff, kind, _ = adapter.materialize_work_xml(work, tmp_path / profile_id / "eff.xml")
    assert kind == "verified_output_xml"
    assert eff == out_xml


def test_q05_oblivion_standalone_matches_manifest_and_detects_each_mutation(tmp_path: Path) -> None:
    work, backup, out_xml, manifest = _make_oblivion_work(tmp_path)
    adapter = OblivionTranslatorIntegration()

    # 1. Compare standalone ready copy (localized dropcap + STATUS=50) vs verified manifest selection
    eff, kind, _ = adapter.materialize_work_xml(work, tmp_path / "eff_ok.xml")
    assert kind == "verified_output_xml"
    assert eff == out_xml

    engine = QAEngine(profile="oblivion")
    standalone_res = engine.check_project(out_xml, analyzers={"technical"}, progress=False)
    manifest_res = engine.check_project(eff, analyzers={"technical"}, progress=False)
    assert [(i.record_id, i.rule_id, i.severity) for i in standalone_res.issues] == [
        (i.record_id, i.rule_id, i.severity) for i in manifest_res.issues
    ]

    # 2. Mutate one out/*.json map -> must fall back to pending_out_json
    orig_dial = (work / "out" / "dial_01.json").read_text(encoding="utf-8")
    (work / "out" / "dial_01.json").write_text(json.dumps({"1": "Здравствуй, друг."}, ensure_ascii=False), encoding="utf-8")
    eff_map, kind_map, _ = adapter.materialize_work_xml(work, tmp_path / "eff_map.xml")
    assert kind_map == "pending_out_json"
    assert "Здравствуй, друг." in eff_map.read_text(encoding="utf-8-sig")
    (work / "out" / "dial_01.json").write_text(orig_dial, encoding="utf-8")

    # 3. Mutate only dups.json -> outputs_sha256 changes -> falls back to pending_out_json
    (work / "dups.json").write_text("{}", encoding="utf-8")
    _, kind_dup, _ = adapter.materialize_work_xml(work, tmp_path / "eff_dup.xml")
    assert kind_dup == "pending_out_json"
    (work / "dups.json").unlink()

    # 4. Mutate final output_xml copy manually -> hash mismatch -> does NOT report verified_output_xml
    orig_out_text = out_xml.read_text(encoding="utf-8-sig")
    out_xml.write_text(orig_out_text.replace("Привет, друг.", "Ручная правка."), encoding="utf-8-sig")
    _, kind_tampered, _ = adapter.materialize_work_xml(work, tmp_path / "eff_tampered.xml")
    assert kind_tampered == "pending_out_json"

    # 5. Mutate output_registry.json -> must reject unverified registry
    reg_path = work / "output_registry.json"
    orig_reg_text = reg_path.read_text(encoding="utf-8")
    reg_path.write_text(orig_reg_text + " ", encoding="utf-8")
    with pytest.raises(IntegrationError, match="registry"):
        adapter.materialize_work_xml(work, tmp_path / "eff_badreg.xml")
    reg_path.write_text(orig_reg_text, encoding="utf-8")

    # 6. Mutate orig_backup.xml -> must reject corrupted backup
    backup.write_text(backup.read_text(encoding="utf-8-sig") + "\n", encoding="utf-8-sig")
    with pytest.raises(IntegrationError, match="orig_backup"):
        adapter.materialize_work_xml(work, tmp_path / "eff_badbak.xml")
