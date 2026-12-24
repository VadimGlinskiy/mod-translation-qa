from __future__ import annotations

from dataclasses import replace

from mod_translation_qa.analyzers.terminology import TerminologyAnalyzer
from mod_translation_qa.context.models import GlossaryEntry, ProjectContext, SourceConflict
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.dictionaries.terminology import TerminologyEntry
from mod_translation_qa.morphology.engine import MorphEngine


def _context_for_terms(context, profile, terms):
    profile = profile.model_copy(deep=True)
    profile.terminology.terms.extend(terms)
    dictionaries = DictionaryManager(profile)
    return replace(
        context,
        profile=profile,
        dictionaries=dictionaries,
        morph=MorphEngine(dictionaries),
    )


def test_approved_variant_accepts_inflected_translation(context, profile, make_record) -> None:
    analyzer_context = _context_for_terms(
        context,
        profile,
        [TerminologyEntry(source="Golden Helm", target="Имперский культ", variants=["Культ Империи"])],
    )
    record = make_record("Golden Helm", "Культа Империи")

    assert list(TerminologyAnalyzer().analyze(record, analyzer_context)) == []


def test_match_forms_false_requires_approved_surface_form(context, profile, make_record) -> None:
    analyzer_context = _context_for_terms(
        context,
        profile,
        [TerminologyEntry(source="Golden Helm", target="Шлем", match_forms=False)],
    )
    record = make_record("Golden Helm", "Шлема")

    issues = list(TerminologyAnalyzer().analyze(record, analyzer_context))

    assert [issue.rule_id for issue in issues] == ["missing_approved_term"]


def test_match_forms_true_accepts_inflected_approved_term(context, profile, make_record) -> None:
    analyzer_context = _context_for_terms(
        context,
        profile,
        [TerminologyEntry(source="Golden Helm", target="Шлем", match_forms=True)],
    )
    record = make_record("Golden Helm", "Шлема")

    assert list(TerminologyAnalyzer().analyze(record, analyzer_context)) == []


def test_contextual_explicit_form_and_allowed_variant_are_accepted(context, profile, make_record) -> None:
    analyzer_context = _context_for_terms(
        context,
        profile,
        [
            TerminologyEntry(
                source="Golden Helm",
                target="Ксирлор",
                forms={"gent": "Ксирлора"},
                variants=["Старый Ксирлор"],
                groups=["INFO"],
            )
        ],
    )

    for translation in ("Нет Ксирлора", "Старый Ксирлор"):
        record = make_record("Golden Helm", translation, grup="INFO")
        assert list(TerminologyAnalyzer().analyze(record, analyzer_context)) == []


def test_same_source_terms_are_selected_by_record_scope(profile) -> None:
    profile = profile.model_copy(deep=True)
    profile.terminology.terms.extend(
        [
            TerminologyEntry(source="Dreugh", target="Дреуг", groups=["INFO"]),
            TerminologyEntry(source="Dreugh", target="Дреуг-страж", groups=["NPC_"]),
        ]
    )
    dictionaries = DictionaryManager(profile)

    info = dictionaries.terminology_matches("Dreugh", grup="INFO", champ="NAME")
    npc = dictionaries.terminology_matches("Dreugh", grup="NPC_", champ="FULL")

    assert [match.entry.target for match in info] == ["Дреуг"]
    assert [match.entry.target for match in npc] == ["Дреуг-страж"]


def test_context_conflict_is_a_separate_issue_with_both_sources(
    context, make_record
) -> None:
    conflict = SourceConflict(
        source="Ashlander",
        value_a="Эшлендер",
        origin_a="GLOSSARY.md",
        value_b="Данмер",
        origin_b="glossary.json",
        message="Контекстные источники расходятся для «Ashlander»",
        priority_a="project",
        priority_b="project",
    )
    context.project_context = ProjectContext(conflicts=[conflict])
    record = make_record("Ashlander", "Эшлендер")

    issues = [
        issue
        for issue in TerminologyAnalyzer().analyze(record, context)
        if issue.rule_id == "context_source_conflict"
    ]

    assert len(issues) == 1
    assert "GLOSSARY.md" in issues[0].message
    assert "glossary.json" in issues[0].message
    assert issues[0].evidence == ["GLOSSARY.md", "glossary.json"]
    assert issues[0].context["priority_a"] == issues[0].context["priority_b"] == "project"


def test_real_equal_priority_glossary_conflict_reaches_terminology_report(
    context, make_record
) -> None:
    profile = context.profile.model_copy(deep=True)
    profile.terminology.terms.append(
        TerminologyEntry(
            source="Xirrath Sentinel",
            target="Страж Ксиррата",
            origin="profile glossary",
            priority="project",
        )
    )
    project = ProjectContext(
        glossary=[
            GlossaryEntry(
                source="Xirrath Sentinel",
                canonical="Ксирратский страж",
                origin="GLOSSARY.md",
                priority="project",
            )
        ]
    )
    dictionaries = DictionaryManager(profile, project)
    analyzer_context = replace(
        context,
        profile=profile,
        dictionaries=dictionaries,
        morph=MorphEngine(dictionaries),
        project_context=project,
    )
    record = make_record("Xirrath Sentinel", "Страж Ксиррата")

    issues = list(TerminologyAnalyzer().analyze(record, analyzer_context))
    conflicts = [issue for issue in issues if issue.rule_id == "context_source_conflict"]

    assert len(conflicts) == 1
    assert set(conflicts[0].evidence) == {"GLOSSARY.md", "profile glossary"}
    assert conflicts[0].context["value_a"] == "Страж Ксиррата"
    assert conflicts[0].context["value_b"] == "Ксирратский страж"
    assert not [issue for issue in issues if issue.rule_id == "missing_approved_term"]
