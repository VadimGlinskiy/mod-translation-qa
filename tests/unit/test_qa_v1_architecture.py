from __future__ import annotations

import json
from pathlib import Path

import pytest

from mod_translation_qa import __version__ as package_version
from mod_translation_qa.analyzers.context_consistency import (
    check_dialogue_address_consistency,
    check_known_speaker_gender,
    check_named_entity_variants,
    check_quest_objective_numbers,
)
from mod_translation_qa.autofix.patch_export import export_versioned_patch
from mod_translation_qa.autofix.validator import validate
from mod_translation_qa.core.doctor import run_doctor
from mod_translation_qa.core.incremental_plan import plan_incremental_recheck
from mod_translation_qa.core.models import (
    Actionability,
    AutofixLevel,
    ConfidenceLevel,
    EetRecord,
    FixProposal,
    Issue,
    IssueCategory,
    RecordIdentity,
    ReviewStatus,
    Severity,
    classify_issue_disposition,
)
from mod_translation_qa.core.path_guard import find_translator_work_collision
from mod_translation_qa.core.protocol import PROTOCOL_VERSION, QaErrorCode, build_agent_envelope
from mod_translation_qa.core.review_batch import apply_review_batch_decisions, build_review_batch, group_issues_by_root_cause
from mod_translation_qa.dictionaries.project_dict import collect_project_dictionary_candidates
from mod_translation_qa.integrations.qa_export import QaExportError, load_qa_export
from mod_translation_qa.profiles.loader import load_profile
from mod_translation_qa.storage.decisions import DecisionStore


def _rec(
    ordinal: int,
    grup: str,
    champ: str,
    original: str,
    translation: str,
    *,
    perso: str = "",
    status: str = "1",
    fields: dict[str, str] | None = None,
) -> EetRecord:
    return EetRecord(
        ordinal=ordinal,
        identity=RecordIdentity(grup=grup, form_id=f"0000{ordinal:04X}", edid=f"ED_{ordinal}", champ=champ),
        original=original,
        translation=translation,
        status=status,
        comment="",
        idstexte="",
        icon="",
        perso=perso,
        fields=fields or {},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=len(translation),
        trad_self_closing=False,
    )


def test_qa_a05_utf8_profiles_and_validator() -> None:
    fo4 = load_profile("fallout4")
    sky = load_profile("skyrim")
    assert fo4.rules.effective_target_charset == "utf-8"
    assert sky.rules.effective_target_charset == "utf-8"
    assert fo4.rules.xml_encoding == "detect"
    assert fo4.rules.dictionary_encoding == "utf-8"

    rec = _rec(1, "MISC", "FULL", "Note", "Заметка !")
    prop = FixProposal(
        issue_id="i1",
        record_ordinal=1,
        record_id=rec.record_id,
        analyzer="technical",
        rule_id="space_before_punctuation",
        level=AutofixLevel.SAFE,
        confidence=1.0,
        fragment_start=7,
        fragment_end=9,
        before_fragment=" !",
        after_fragment="!",
        before_text="Заметка !",
        after_text="Заметка!",
    )
    ok, reason = validate(prop, rec, fo4)
    assert ok, reason


def test_qa_a02_issue_disposition_separates_severity_and_confidence() -> None:
    hard = Issue(
        record_id="r1",
        analyzer="technical",
        rule_id="placeholder_missing",
        severity=Severity.CRITICAL,
        category=IssueCategory.TECHNICAL,
        message="missing %s",
        confidence=1.0,
    )
    d_hard = classify_issue_disposition(hard)
    assert d_hard["confidence_level"] == ConfidenceLevel.HIGH
    assert d_hard["review_status"] == ReviewStatus.CONFIRMED
    assert d_hard["actionability"] == Actionability.REPAIR_REQUIRED
    assert d_hard["blocking"] is True

    weak = Issue(
        record_id="r2",
        analyzer="semantic",
        rule_id="negation_lost",
        severity=Severity.WARNING,
        category=IssueCategory.SEMANTIC,
        message="possible negation lost",
        confidence=0.4,
    )
    d_weak = classify_issue_disposition(weak)
    assert d_weak["confidence_level"] == ConfidenceLevel.LOW
    assert d_weak["review_status"] == ReviewStatus.NEEDS_REVIEW
    assert d_weak["actionability"] == Actionability.REVIEW_ONLY
    assert d_weak["blocking"] is False


def test_qa_a03_scoped_decisions_precedence_and_invalidation(tmp_path: Path) -> None:
    store = DecisionStore(tmp_path / "decisions.json")
    store.record(
        mod_scope="modA",
        record_uid="r1",
        rule_id="hunspell_unknown_word",
        rule_version="1.0",
        translation_text="Драду",
        original_text="Drad",
        profile_version="1.0.0",
        scope="project",
        verdict="false_positive",
        reason="project fallback",
    )
    store.record(
        mod_scope="modA",
        record_uid="r1",
        rule_id="hunspell_unknown_word",
        rule_version="1.0",
        translation_text="Драду",
        original_text="Drad",
        profile_version="1.0.0",
        scope="fragment",
        scope_key="Драду",
        verdict="confirmed",
        reason="narrow override",
    )
    hit = store.lookup_scoped(
        mod_scope="modA",
        record_uid="r1",
        rule_id="hunspell_unknown_word",
        rule_version="1.0",
        translation_text="Драду",
        original_text="Drad",
        profile_version="1.0.0",
        fragment="Драду",
    )
    assert hit is not None
    assert hit.scope == "fragment"
    assert hit.verdict == "confirmed"

    # Changing original_text invalidates decision
    stale = store.lookup_scoped(
        mod_scope="modA",
        record_uid="r1",
        rule_id="hunspell_unknown_word",
        rule_version="1.0",
        translation_text="Драду",
        original_text="Drad the Elder",
        profile_version="1.0.0",
        fragment="Драду",
    )
    assert stale is None


def test_qa_a01_export_contract_and_path_guard(tmp_path: Path) -> None:
    work = tmp_path / "mod_work"
    qa_dir = work / "exports" / "qa"
    qa_dir.mkdir(parents=True)
    (work / "source").mkdir()
    (qa_dir / "manifest.json").write_text(
        json.dumps({"schema_version": "1.0", "game": "fallout4", "project_id": "proj_1"}),
        encoding="utf-8",
    )
    (qa_dir / "records.jsonl").write_text(
        json.dumps({"record_id": "1", "original": "Hello", "translation": "Привет"}) + "\n",
        encoding="utf-8",
    )
    bundle = load_qa_export(work)
    assert bundle.manifest.game == "fallout4"
    assert len(bundle.records) == 1
    assert find_translator_work_collision(qa_dir / "bad.json") is not None

    # Unsupported major schema fails loudly
    (qa_dir / "manifest.json").write_text(
        json.dumps({"schema_version": "9.0", "game": "fallout4", "project_id": "proj_1"}),
        encoding="utf-8",
    )
    with pytest.raises(QaExportError):
        load_qa_export(work)


def test_qa_a04_project_dictionary_candidates() -> None:
    recs = [
        _rec(1, "NPC_", "FULL", "Drad", "Драду", status="1"),
        _rec(2, "MISC", "FULL", "Junk", "Мусор", status="1"),
    ]
    cands = collect_project_dictionary_candidates(recs, glossary_terms=["Уилли"])
    assert cands.is_candidate("драду")
    assert cands.is_confirmed("уилли")
    assert not cands.is_candidate("мусор")


def test_qa_b01_b02_b03_b04_b06_batch_patch_incremental_protocol(tmp_path: Path) -> None:
    issues = [
        Issue(
            issue_id="i1",
            record_id="r1",
            record_uid="u1",
            analyzer="spelling",
            rule_id="hunspell_unknown_word",
            severity=Severity.INFO,
            category=IssueCategory.SPELLING,
            message="unknown",
            original_fragment="Драда",
            translated_text="Вижу Драда",
        ),
        Issue(
            issue_id="i2",
            record_id="r2",
            record_uid="u2",
            analyzer="spelling",
            rule_id="hunspell_unknown_word",
            severity=Severity.INFO,
            category=IssueCategory.SPELLING,
            message="unknown",
            original_fragment="Драду",
            translated_text="Дал Драду",
        ),
    ]
    groups = group_issues_by_root_cause(issues)
    assert len(groups) == 1
    assert groups[0].count == 2

    batch = build_review_batch(issues, run_id="run1")
    store = DecisionStore(tmp_path / "d.json")
    res = apply_review_batch_decisions(
        batch=batch,
        issues_by_id={i.issue_id: i for i in issues},
        decisions_payload=[{"group_id": groups[0].group_id, "action": "false_positive", "reason": "name"}],
        store=store,
        mod_scope="m1",
    )
    assert res["ok"] is True
    assert res["applied"] == 2

    prop = FixProposal(
        issue_id="i1",
        record_ordinal=1,
        record_id="r1",
        analyzer="technical",
        rule_id="space_before_punctuation",
        level=AutofixLevel.SAFE,
        confidence=1.0,
        fragment_start=5,
        fragment_end=7,
        before_fragment=" !",
        after_fragment="!",
        before_text="Текст !",
        after_text="Текст!",
    )
    _, payload = export_versioned_patch(
        proposals=[prop],
        output_path=tmp_path / "patch_v2.json",
        project_id="p1",
        qa_run_id="run1",
    )
    assert payload["schema_version"] == "2"
    assert len(payload["corrections"]) == 1  # type: ignore[arg-type]

    assert plan_incremental_recheck("typo", changed_record_ids={"r1"}).mode == "subset"
    assert plan_incremental_recheck("name", changed_record_ids={"r1"}).mode == "full_project"

    env = build_agent_envelope(ok=True, command="doctor", error_code=QaErrorCode.NONE, issues=issues)
    assert env["protocol_version"] == PROTOCOL_VERSION
    assert len(env["needs_review"]) == 2


def test_qa_c01_c04_contextual_consistency() -> None:
    recs = [
        _rec(1, "INFO", "NAM1", "Hi", "Я пошёл туда.", perso="NPC_Mary", fields={"scene": "s1"}),
        _rec(2, "INFO", "NAM1", "Bye", "Ты готов? Вы уверены?", perso="NPC_Bob", fields={"scene": "s2"}),
        _rec(3, "INFO", "NAM1", "A", "Ты куда?", perso="NPC_Sam", fields={"scene": "s3"}),
        _rec(4, "INFO", "NAM1", "B", "Вы кто?", perso="NPC_Sam", fields={"scene": "s3"}),
        _rec(5, "NPC_", "FULL", "William", "Уильям"),
        _rec(6, "NPC_", "FULL", "William", "Вильям"),
        _rec(7, "QUST", "NNAM", "Bring 5 apples", "Принеси яблоки"),
    ]
    assert len(check_known_speaker_gender(recs, speaker_genders={"NPC_Mary": "female"})) == 1
    # Unknown speaker gender must never be guessed
    assert len(check_known_speaker_gender(recs, speaker_genders={})) == 0
    assert len(check_dialogue_address_consistency(recs)) == 1
    assert len(check_named_entity_variants(recs)) == 1
    assert len(check_quest_objective_numbers(recs)) == 1


def test_qa_d02_doctor_runs() -> None:
    report = run_doctor(profile_id="fallout4")
    assert report["offline"] is True
    assert report["engine_version"] == package_version
    assert "fallout4" in report["profiles"]["available"]
    assert report["profiles"]["selected"]["target_charset"] == "utf-8"


def test_qa_a08_terminology_stem_and_dedup() -> None:
    from mod_translation_qa.analyzers.terminology import _matches_single_word_stem

    assert _matches_single_word_stem(["мифология", "кимер"], "кимер")
    assert _matches_single_word_stem(["двемерский", "строитель"], "двемер")
    assert not _matches_single_word_stem(["камера", "строитель"], "кимер")


def test_qa_c05_item_effect_consistency() -> None:
    from mod_translation_qa.analyzers.context_consistency import check_item_effect_consistency

    recs = [
        _rec(1, "WEAP", "FULL", "Iron Sword", "Железный меч"),
        _rec(2, "WEAP", "FULL", "Iron Sword", "Стальной меч"),
        _rec(3, "ENCH", "DESC", "Deals 15 fire damage", "Наносит урон огнем"),
    ]
    findings = check_item_effect_consistency(recs)
    rules = {f.rule_id for f in findings}
    assert "item_name_variant" in rules
    assert "item_effect_number_mismatch" in rules
    assert "insufficient_item_context" in rules


def test_qa_c07_contextual_style_register_hints() -> None:
    from mod_translation_qa.analyzers.base import AnalyzerContext, RunStats
    from mod_translation_qa.analyzers.style import StyleAnalyzer
    from mod_translation_qa.config import QaConfig
    from mod_translation_qa.core.models import RecordKind
    from mod_translation_qa.core.services import Services
    from mod_translation_qa.dictionaries.manager import DictionaryManager
    from mod_translation_qa.morphology.engine import MorphEngine

    profile = load_profile("fallout4")
    dicts = DictionaryManager(profile)
    ctx = AnalyzerContext(
        profile=profile,
        dictionaries=dicts,
        morph=MorphEngine(dicts),
        services=Services(QaConfig(language_tool=False)),
        config=QaConfig(language_tool=False),
        stats=RunStats(),
    )
    analyzer = StyleAnalyzer()

    dlg = _rec(1, "INFO", "NAM1", "Hi", "В целях выживания мы уходим.")
    dlg.kind = RecordKind.DIALOGUE
    assert any(i.rule_id == "contextual_register_hint" for i in analyzer.analyze(dlg, ctx))

    book = _rec(2, "BOOK", "DESC", "Note", "Это было прикольно.")
    book.kind = RecordKind.BOOK_TEXT
    assert any(i.rule_id == "contextual_register_hint" for i in analyzer.analyze(book, ctx))


def test_qa_b05_project_dict_wired_into_dictionary_manager() -> None:
    from mod_translation_qa.dictionaries.manager import DictionaryManager

    dm = DictionaryManager(load_profile("oblivion"))
    recs = [
        _rec(1, "NPC_", "FULL", "Ra", "Ра", status="1"),
        _rec(2, "NPC_", "FULL", "Drad", "Драд", status="1"),
        _rec(3, "LCTN", "FULL", "Shaksa", "Шакса", status="1"),
    ]
    dm.add_document_proper_names(recs)
    assert dm.is_allowed_word("Ра")
    assert dm.is_allowed_word("Драд")
    assert dm.is_allowed_word("Шакса")


def test_percent_followed_by_space_is_not_printf() -> None:
    from mod_translation_qa.parsers.format_tokens import placeholder_tokens, positional_printf_tokens

    assert placeholder_tokens("+2% XP gain and 10% of caps", []) == placeholder_tokens("+2% к опыту и 10% крышек", [])
    assert positional_printf_tokens("+2% XP gain and 75% of earnings") == []
    # Real printf specifiers are still preserved
    assert positional_printf_tokens("Found %d of %s (%.1f)") == ["%d", "%s", "%.1f"]
