from __future__ import annotations

from mod_translation_qa.analyzers.morphology import MorphologyAnalyzer
from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.dictionaries.proper_names import ProperNameEntry
from mod_translation_qa.core.models import Severity
from mod_translation_qa.morphology.agreement import check_morphology
from mod_translation_qa.morphology.engine import MorphEngine, MorphInfo


def _rule_issues(record, context, rule_id: str):
    return [issue for issue in MorphologyAnalyzer().analyze(record, context) if issue.rule_id == rule_id]


def test_adjective_and_noun_gender_mismatch_is_reported(context, make_record) -> None:
    record = make_record("A short line.", "Красная меч лежит на столе.")

    issues = _rule_issues(record, context, "adjective_noun_agreement")

    assert len(issues) == 1
    assert issues[0].original_fragment == "Красная меч"
    assert issues[0].suggestion == "Красный меч"


def test_correct_adjective_and_noun_agreement_is_accepted(context, make_record) -> None:
    record = make_record("A short line.", "Красный меч лежит на столе.")

    assert _rule_issues(record, context, "adjective_noun_agreement") == []


def test_preposition_case_mismatch_is_reported(context, make_record) -> None:
    record = make_record("A short line.", "К дом подошёл страж.")

    issues = _rule_issues(record, context, "preposition_case")

    assert len(issues) == 1
    assert issues[0].original_fragment == "К дом"
    assert issues[0].suggestion == "К дому"


def test_preposition_with_correct_case_is_accepted(context, make_record) -> None:
    record = make_record("A short line.", "К дому подошёл страж.")

    assert _rule_issues(record, context, "preposition_case") == []


def test_numeral_noun_mismatch_is_reported(context, make_record) -> None:
    record = make_record("A short line.", "Два меч лежат на столе.")

    issues = _rule_issues(record, context, "numeral_noun_agreement")

    assert len(issues) == 1
    assert issues[0].original_fragment == "Два меч"
    assert issues[0].suggestion == "Два меча"


def test_numeral_noun_agreement_is_accepted(context, make_record) -> None:
    record = make_record("A short line.", "Два меча лежат на столе.")

    assert _rule_issues(record, context, "numeral_noun_agreement") == []


def test_approved_profile_paradigm_supplies_name_inflection(context) -> None:
    assert context.morph.inflect("Неревар", {"gent"}) == "Неревара"


def test_name_without_approved_paradigm_is_not_auto_inflected(profile) -> None:
    profile = profile.model_copy(deep=True)
    profile.proper_names.names.append(
        ProperNameEntry(canonical="Дуб", source="Oak", gender="masc")
    )
    morph = MorphEngine(DictionaryManager(profile))

    assert morph.best("Дуб").source == "profile:name"
    assert morph.inflect("Дуб", {"gent"}) is None


def test_indeclinable_name_keeps_its_form(profile) -> None:
    profile = profile.model_copy(deep=True)
    profile.proper_names.names.append(
        ProperNameEntry(canonical="Ксиратор", indeclinable=True)
    )
    morph = MorphEngine(DictionaryManager(profile))

    assert morph.inflect("Ксиратор", {"gent"}) == "Ксиратор"


def test_homonymous_names_keep_all_analyses_and_avoid_ambiguous_inflection(profile) -> None:
    profile = profile.model_copy(deep=True)
    profile.proper_names.names.extend(
        [
            ProperNameEntry(canonical="Лист", gender="masc", forms={"gent": "Листа"}),
            ProperNameEntry(canonical="Лист", gender="femn", forms={"gent": "Листы"}),
        ]
    )
    morph = MorphEngine(DictionaryManager(profile))

    assert {info.gender for info in morph.parse("Лист")} == {"masc", "femn"}
    assert morph.inflect("Лист", {"gent"}) is None


def test_context_glossary_morphology_is_preserved(profile) -> None:
    from mod_translation_qa.context.models import GlossaryEntry, ProjectContext

    project_context = ProjectContext(
        glossary=[
            GlossaryEntry(
                source="Zab",
                canonical="Ксират",
                gender="femn",
                animacy="inan",
                forms={"gent": "Ксираты"},
                origin="glossary.json",
            )
        ]
    )
    dictionaries = DictionaryManager(profile, project_context)
    morph = MorphEngine(dictionaries)

    assert morph.best("Ксират").gender == "femn"
    assert morph.best("Ксираты").case == "gent"
    assert morph.inflect("Ксират", {"gent"}) == "Ксираты"


def test_low_confidence_preposition_analysis_is_not_reported() -> None:
    class LowConfidenceMorph:
        def parse(self, token: str):
            return (
                MorphInfo(
                    word=token,
                    normal_form=token,
                    pos="NOUN",
                    case="nomn",
                    gender="masc",
                    number="sing",
                    animacy="inan",
                    score=0.2,
                ),
            )

        def inflect(self, token: str, grammemes: set[str]) -> str | None:
            return "дому" if token == "дом" and "datv" in grammemes else None

    findings = check_morphology(
        "к дом",
        LowConfidenceMorph(),
        min_confidence=0.6,
        check_agreement_enabled=False,
        check_numerals_enabled=False,
    )

    assert findings == []


def test_low_confidence_numeral_analysis_is_not_reported() -> None:
    class LowConfidenceMorph:
        def parse(self, token: str):
            return (
                MorphInfo(
                    word=token,
                    normal_form=token,
                    pos="NOUN",
                    case="nomn",
                    gender="masc",
                    number="sing",
                    animacy="inan",
                    score=0.2,
                ),
            )

        def inflect(self, token: str, grammemes: set[str]) -> str | None:
            return "меча" if token == "меч" and {"gent", "sing"} <= grammemes else None

    findings = check_morphology(
        "два меч",
        LowConfidenceMorph(),
        min_confidence=0.6,
        check_agreement_enabled=False,
        check_prepositions_enabled=False,
    )

    assert findings == []


def test_morphological_findings_are_warnings_with_capped_confidence(context, make_record) -> None:
    record = make_record("A short line.", "Красная меч лежит.")

    issues = [issue for issue in MorphologyAnalyzer().analyze(record, context)]

    assert issues
    assert all(issue.severity == Severity.WARNING for issue in issues)
    assert all(0.0 < issue.confidence <= 0.85 for issue in issues)
