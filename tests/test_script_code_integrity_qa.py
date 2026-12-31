"""Tests for script_code_modified check in TechnicalAnalyzer."""
from __future__ import annotations

from mod_translation_qa.analyzers.base import AnalyzerContext
from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.core.models import EetRecord, RecordIdentity, RecordKind, Severity
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.morphology.engine import MorphEngine
from mod_translation_qa.profiles.loader import load_profile


def _script_rec(original: str, translation: str) -> EetRecord:
    return EetRecord(
        ordinal=0,
        identity=RecordIdentity(grup="SCPT", form_id="0001", edid="TestScript", champ="SCTX", index="0"),
        original=original,
        translation=translation,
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
        trad_content_start=None,
        trad_content_end=None,
        trad_self_closing=True,
        kind=RecordKind.SCRIPT,
    )


def _ctx() -> AnalyzerContext:
    profile = load_profile("skyrim")
    dictionaries = DictionaryManager(profile=profile)
    return AnalyzerContext(
        profile=profile,
        dictionaries=dictionaries,
        morph=MorphEngine(dictionaries),
        services=None,
        config={},
        stats={},
    )


def test_script_code_allows_translated_literals_and_case_diff() -> None:
    orig = 'ScriptName Foo\nEvent OnInit()\n  Debug.MessageBox("Hello") ; greeting\n  Player.AddItem Gold001 10\nEndEvent'
    trad = 'scriptname foo\nevent OnInit()\n  debug.messagebox("Привет") ; приветствие\n  player.additem gold001 10\nendevent'
    issues = list(TechnicalAnalyzer().analyze(_script_rec(orig, trad), _ctx()))
    assert not [i for i in issues if i.rule_id == "script_code_modified"]


def test_script_code_flags_modified_identifier_or_dropped_line() -> None:
    orig = 'ScriptName Foo\nEvent OnInit()\n  Player.AddItem Gold001 10\nEndEvent'
    trad = 'ScriptName Foo\nEvent OnInit()\n  Игрок.AddItem Gold001 10\nEndEvent'
    issues = list(TechnicalAnalyzer().analyze(_script_rec(orig, trad), _ctx()))
    hits = [i for i in issues if i.rule_id == "script_code_modified"]
    assert len(hits) == 1
    assert hits[0].severity == Severity.ERROR
    assert hits[0].context["first_diff_line"] == 3


def test_oblivion_scpt_scda_is_translatable_not_script_code() -> None:
    profile = load_profile("oblivion")
    assert "SCPT.SCDA" not in profile.rules.script_fields
    assert "SCPT.SCDA" not in profile.rules.skip_fields
    assert "SCPT.SCTX" in profile.rules.script_fields
    assert "SCPT.SCTX" in profile.rules.skip_fields

    dictionaries = DictionaryManager(profile=profile)
    ctx = AnalyzerContext(
        profile=profile,
        dictionaries=dictionaries,
        morph=MorphEngine(dictionaries),
        services=None,
        config={},
        stats={},
    )
    rec = EetRecord(
        ordinal=0,
        identity=RecordIdentity(grup="SCPT", form_id="01001BDB", edid="1BBFarmhandScript", champ="SCDA", index="1"),
        original="One of your farmhands has been killed.",
        translation="Один из работников вашей фермы убит.",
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
        trad_content_start=None,
        trad_content_end=None,
        trad_self_closing=True,
    )
    issues = list(TechnicalAnalyzer().analyze(rec, ctx))
    assert not [i for i in issues if i.rule_id == "script_code_modified"]


def test_script_unbalanced_quotes_and_placeholder_mismatch() -> None:
    orig = 'ScriptName Foo\nEvent OnInit()\n  Debug.MessageBox("Gold: %.0f for %s")\nEndEvent'
    bad_quote = 'ScriptName Foo\nEvent OnInit()\n  Debug.MessageBox("Золото: %.0f для %s)\nEndEvent'
    issues_q = list(TechnicalAnalyzer().analyze(_script_rec(orig, bad_quote), _ctx()))
    assert any(i.rule_id == "script_unbalanced_quotes" and i.severity == Severity.ERROR for i in issues_q)

    bad_ph = 'ScriptName Foo\nEvent OnInit()\n  Debug.MessageBox("Золото: %d")\nEndEvent'
    issues_p = list(TechnicalAnalyzer().analyze(_script_rec(orig, bad_ph), _ctx()))
    assert any(i.rule_id == "script_placeholder_mismatch" and i.severity == Severity.ERROR for i in issues_p)

    good = 'ScriptName Foo\nEvent OnInit()\n  Debug.MessageBox("Золото: %.0f для %s")\nEndEvent'
    issues_ok = list(TechnicalAnalyzer().analyze(_script_rec(orig, good), _ctx()))
    assert not [i for i in issues_ok if i.rule_id in ("script_unbalanced_quotes", "script_placeholder_mismatch", "script_code_modified")]
