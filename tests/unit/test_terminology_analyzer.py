from __future__ import annotations

from dataclasses import replace

from mod_translation_qa.analyzers.terminology import TerminologyAnalyzer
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
