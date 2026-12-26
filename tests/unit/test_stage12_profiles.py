from __future__ import annotations

from pathlib import Path

import pytest

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import EetRecord, RecordIdentity
from mod_translation_qa.profiles.loader import load_profile
from mod_translation_qa.storage.cache import record_cache_hash

_ALL_GAMES = ("oblivion", "morrowind", "skyrim", "fallout3", "vegas", "fallout4")


def _write_fixture_xml(path: Path, profile_id: str) -> Path:
    champ = "NAME" if profile_id == "morrowind" else "NAM1"
    path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>{champ}</CHAMP><EDID>PosLost</EDID><INDEX>0</INDEX>
    <ORIGINAL>Welcome, %PCName!</ORIGINAL><TRADUIT>Добро пожаловать!</TRADUIT><STATUS>50</STATUS></ESP>
  <ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>{champ}</CHAMP><EDID>NegClean</EDID><INDEX>1</INDEX>
    <ORIGINAL>Welcome, %PCName!</ORIGINAL><TRADUIT>Добро пожаловать, %PCName!</TRADUIT><STATUS>50</STATUS></ESP>
  <ESP><ID>01000002</ID><GRUP>INFO</GRUP><CHAMP>{champ}</CHAMP><EDID>EmptyField</EDID><INDEX>0</INDEX>
    <ORIGINAL>Hello friend.</ORIGINAL><TRADUIT></TRADUIT><STATUS>0</STATUS></ESP>
  <ESP><ID>01000003</ID><GRUP>INFO</GRUP><CHAMP>SCTX</CHAMP><EDID>TestScript</EDID><INDEX>0</INDEX>
    <ORIGINAL>Set x to 1</ORIGINAL><TRADUIT>Set x to 1</TRADUIT><STATUS>50</STATUS></ESP>
  <ESP><ID>01000004</ID><GRUP>INFO</GRUP><CHAMP>{champ}</CHAMP><EDID>UserVariant</EDID><INDEX>0</INDEX>
    <ORIGINAL>Good day.</ORIGINAL><TRADUIT>Хорошего дня!</TRADUIT><STATUS>50</STATUS></ESP>
</DocumentElement>
""",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("profile_id", _ALL_GAMES)
def test_stage12_profile_positive_negative_and_duplicate_id_fixtures(
    tmp_path: Path, profile_id: str
) -> None:
    profile = load_profile(profile_id)
    assert profile.meta.id == profile_id

    xml_path = _write_fixture_xml(tmp_path / f"{profile_id}.xml", profile_id)
    res = QAEngine(profile=profile_id).check_project(
        xml_path,
        analyzers={"technical"},
        only_translated=False,
        progress=False,
    )
    by_edid: dict[str, set[str]] = {}
    for issue in res.issues:
        edid = issue.record_id.split(":")[2]
        by_edid.setdefault(edid, set()).add(issue.rule_id)

    # Positive placeholder loss detected; duplicate ID with INDEX=1 stays clean
    assert "placeholder_mismatch" in by_edid.get("PosLost", set())
    assert "placeholder_mismatch" not in by_edid.get("NegClean", set())

    # Empty field detected without silently dropping it (STATUS=0 -> untranslated_status_zero)
    assert "untranslated_status_zero" in by_edid.get("EmptyField", set())

    # Script field not flagged as copied_original
    assert "copied_original" not in by_edid.get("TestScript", set())

    # Clean user phrasing not flagged
    assert not by_edid.get("UserVariant", set())


def test_stage12_record_cache_hash_invalidates_on_profile_or_rule_change() -> None:
    rec = EetRecord(
        ordinal=0,
        identity=RecordIdentity(grup="INFO", form_id="01000001", edid="D1", champ="NAM1", index="0"),
        original="Hello",
        translation="Привет",
        status="50",
        comment="",
        idstexte="",
        icon="",
        perso="",
        fields={},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=0,
        trad_self_closing=False,
    )
    base = record_cache_hash(
        rec,
        engine_version="0.1.0",
        profile_id="oblivion",
        profile_version="1.0.0",
        glossary_digest="g1",
        analyzer_digest="a1",
    )
    changed_profile = record_cache_hash(
        rec,
        engine_version="0.1.0",
        profile_id="oblivion",
        profile_version="1.0.1",
        glossary_digest="g1",
        analyzer_digest="a1",
    )
    changed_analyzer = record_cache_hash(
        rec,
        engine_version="0.1.0",
        profile_id="oblivion",
        profile_version="1.0.0",
        glossary_digest="g1",
        analyzer_digest="a2",
    )
    assert base != changed_profile
    assert base != changed_analyzer
