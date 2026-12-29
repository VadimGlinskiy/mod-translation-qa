from __future__ import annotations

from mod_translation_qa.analyzers.technical import TechnicalAnalyzer
from mod_translation_qa.core.models import Severity
from mod_translation_qa.parsers.format_tokens import placeholder_tokens


def _placeholder_issues(record, context):
    return [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id.startswith("placeholder")
    ]


def test_tokenizer_recognizes_format_and_game_placeholders(profile) -> None:
    text = "%s %d %.0f %PCName {0} <Alias=Greeting>"

    assert placeholder_tokens(text, profile.rules.placeholder_patterns) == [
        "%s",
        "%d",
        "%.0f",
        "%PCName",
        "{0}",
        "<Alias=Greeting>",
    ]


def test_placeholder_order_can_change_without_mismatch(context, make_record) -> None:
    # Named placeholders may reorder safely; positional printf (%s vs %d) swap is a P0 error (X05).
    named = make_record("Hello %PCName of %PCRank.", "Привет, %PCRank %PCName.")
    assert _placeholder_issues(named, context) == []

    swapped = make_record("Use %s with %d.", "Use %d with %s.")
    issues = _placeholder_issues(swapped, context)
    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_order_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_placeholder_case_is_an_exact_value_mismatch(context, make_record) -> None:
    record = make_record("Hello %PCName.", "Hello %pcname.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_placeholder_occurrence_counts_must_match(context, make_record) -> None:
    record = make_record("Use %s, then %s.", "Use %s.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_numbered_brace_placeholders_are_checked(context, make_record) -> None:
    record = make_record("Hello {0}, you have {1} items.", "Hello {0}.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_builtin_placeholders_work_without_profile_patterns() -> None:
    text = "%s %d %.0f %PCName {0} <Alias=Greeting>"

    assert placeholder_tokens(text, []) == [
        "%s", "%d", "%.0f", "%PCName", "{0}", "<Alias=Greeting>"
    ]


def test_service_variables_and_game_ids_are_checked_as_preserved_tokens(context, make_record) -> None:
    original = "Hello {{player}} @NPCName@ %PCName% ${target} NPC_001 0xDEADBEEF"
    translated = "Привет {{player}} @NPCName@ %PCName% ${target} NPC_001"
    issues = _placeholder_issues(make_record(original, translated), context)

    assert len(issues) == 1
    assert issues[0].context["missing"] == {"0xDEADBEEF": 1}


def test_game_identifier_fields_ignore_heuristic_ids_but_keep_explicit_placeholders(context, make_record) -> None:
    context.profile.rules.ignore_identifier_tokens_fields = ["ACTI.FNAM"]
    record = make_record(
        "Sound_Spirit_Whisper00 and %PCName%",
        "Шёпот духа",
        grup="ACTI",
        champ="FNAM",
    )

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].context["missing"] == {"%PCName%": 1}


def test_placeholder_types_must_match(context, make_record) -> None:
    record = make_record("Use %s.", "Use %d.")

    issues = _placeholder_issues(record, context)

    assert len(issues) == 1
    assert issues[0].rule_id == "placeholder_mismatch"
    assert issues[0].severity == Severity.ERROR


def test_book_tags_added_outside_profile_are_identified(context, make_record) -> None:
    record = make_record(
        "<DIV>Hello</DIV>",
        "<DIV>Hello<FOO>text</FOO></DIV>",
        grup="BOOK",
        champ="TEXT",
    )

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "tag_mismatch"]

    assert len(issues) == 1
    assert issues[0].context["unsupported_added_tags"] == {"FOO": 2}


def test_profile_control_markers_must_be_preserved(context, make_record) -> None:
    record = make_record("First [PAGEBREAK] Second", "First Second")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "control_marker_mismatch"]

    assert len(issues) == 1
    assert issues[0].context["missing"] == {"[PAGEBREAK]": 1}


def test_book_line_break_count_must_match(context, make_record) -> None:
    record = make_record("First line.\nSecond line.", "First line translated. Second line translated.", grup="BOOK", champ="TEXT")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "line_break_mismatch"]

    assert len(issues) == 1
    assert issues[0].context == {"original": 1, "translation": 0}


def test_book_formatting_is_accepted_when_tags_and_markers_are_preserved(context, make_record) -> None:
    record = make_record(
        "<DIV>First [PAGEBREAK]\nSecond</DIV>",
        "<DIV>Первое [PAGEBREAK]\nВторое</DIV>",
        grup="BOOK",
        champ="TEXT",
    )

    issues = [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id in {"tag_mismatch", "control_marker_mismatch", "line_break_mismatch"}
    ]

    assert issues == []


def test_profile_can_disable_control_marker_and_line_break_checks(context, make_record) -> None:
    context.profile = context.profile.model_copy(deep=True)
    context.profile.rules.control_markers = []
    context.profile.rules.preserve_line_breaks = False
    record = make_record("First [PAGEBREAK]\nSecond", "First Second")

    issues = [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id in {"control_marker_mismatch", "line_break_mismatch"}
    ]

    assert issues == []


def test_profile_forbidden_glyph_has_replacement_and_is_warning(context, make_record) -> None:
    record = make_record("A short line.", "Точка…")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "forbidden_glyph"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.WARNING
    assert issues[0].suggestion == "..."
    assert issues[0].source == "profile"


def test_profile_allowed_cp1251_text_has_no_glyph_or_charset_issue(context, make_record) -> None:
    record = make_record("A short line.", "Ёж уже здесь.")

    issues = [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id in {"forbidden_glyph", "charset_error"}
    ]

    assert issues == []


def test_unencodable_character_reports_charset_error(context, make_record) -> None:
    record = make_record("A short line.", "Улыбка 😀")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "charset_error"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.ERROR
    assert issues[0].original_fragment == "😀"


def test_charset_check_uses_profile_charset(context, make_record) -> None:
    context.profile = context.profile.model_copy(deep=True)
    context.profile.rules.charset = "utf-8"
    record = make_record("A short line.", "Улыбка 😀")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "charset_error"]

    assert issues == []


def test_profile_can_disable_charset_check(context, make_record) -> None:
    context.profile = context.profile.model_copy(deep=True)
    context.profile.rules.check_cp1251 = False
    record = make_record("A short line.", "Улыбка 😀")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "charset_error"]

    assert issues == []


def test_profile_field_length_limit_is_applied_to_eet_field(context, make_record) -> None:
    context.profile = context.profile.model_copy(deep=True)
    context.profile.rules.max_chars_by_field = {"GMST.STRV": 8}
    record = make_record("A short label.", "Слишком длинная строка", grup="GMST", champ="STRV")

    issues = [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id == "field_length_limit"
    ]

    assert len(issues) == 1
    assert issues[0].context == {"field": "GMST.STRV", "length": 22, "limit": 8}


def test_empty_translation_is_reported_for_translated_status(context, make_record) -> None:
    record = make_record("A line to translate.", "", status="50")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "empty_translation"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.WARNING


def test_empty_translation_is_ignored_for_untranslated_status(context, make_record) -> None:
    record = make_record("A line to translate.", "", status="-1")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "empty_translation"]

    assert issues == []


def test_exact_copy_of_english_original_is_reported(context, make_record) -> None:
    text = "You have found a hidden door."
    record = make_record(text, text)

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "copied_original"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.WARNING
    assert issues[0].original_fragment == text


def test_untranslated_source_phrase_inside_russian_text_is_reported(context, make_record) -> None:
    record = make_record(
        "The guard found a hidden door.",
        "Страж нашёл дверь: found a hidden door.",
    )

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "untranslated_fragment"]

    assert len(issues) == 1
    assert issues[0].original_fragment == "found a hidden door"
    assert issues[0].severity == Severity.WARNING


def test_fully_translated_text_has_no_untranslated_fragment(context, make_record) -> None:
    record = make_record("The guard found a hidden door.", "Страж нашёл скрытую дверь.")

    issues = [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id in {"copied_original", "untranslated_fragment"}
    ]

    assert issues == []


def test_profile_name_left_as_single_word_is_not_flagged(context, make_record) -> None:
    record = make_record("Vivec", "Vivec")

    issues = [
        issue
        for issue in TechnicalAnalyzer().analyze(record, context)
        if issue.rule_id in {"copied_original", "untranslated_fragment"}
    ]

    assert issues == []


def test_record_with_missing_required_field_is_reported(context, make_record) -> None:
    record = make_record("A line to translate.", "Переведённая строка.")
    record.identity.missing = ("EDID",)
    record.fields.pop("EDID")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "missing_record_fields"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.ERROR
    assert issues[0].context["fields"] == ["EDID"]


def test_empty_eet_identity_values_are_not_reported_as_missing_fields(context, make_record) -> None:
    record = make_record("A line to translate.", "Переведённая строка.")
    record.identity.missing = ("ID", "EDID")
    record.identity.form_id = ""
    record.identity.edid = ""
    record.fields["ID"] = ""
    record.fields["EDID"] = ""

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "missing_record_fields"]

    assert issues == []


def test_record_without_original_field_is_reported(context, make_record) -> None:
    record = make_record("A line to translate.", "Переведённая строка.")
    record.fields.pop("ORIGINAL")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "missing_record_fields"]

    assert len(issues) == 1
    assert issues[0].context["fields"] == ["ORIGINAL"]


def test_script_placeholder_preservation_is_checked(context, make_record) -> None:
    record = make_record('MessageBox "%s"', "MessageBox", grup="SCPT", champ="SCTX")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "placeholder_mismatch"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.ERROR


def test_script_line_breaks_are_checked(context, make_record) -> None:
    record = make_record("MessageBox \"Hello\"\nEnd", 'MessageBox "Привет" End', grup="SCPT", champ="SCTX")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "line_break_mismatch"]

    assert len(issues) == 1
    assert issues[0].context == {"original": 1, "translation": 0}


def test_control_character_is_reported(context, make_record) -> None:
    record = make_record("A line.", "Текст\x07")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "control_character"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.ERROR


def test_regular_text_has_no_control_character_issue(context, make_record) -> None:
    record = make_record("A line.", "Обычный текст.")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "control_character"]

    assert issues == []


def test_space_before_punctuation_is_reported(context, make_record) -> None:
    record = make_record("Stop!", "Стой !")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "space_before_punctuation"]

    assert len(issues) == 1
    assert issues[0].suggestion == "!"


def test_regular_punctuation_spacing_is_accepted(context, make_record) -> None:
    record = make_record("Stop!", "Стой!")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "space_before_punctuation"]

    assert issues == []


def test_non_numeric_status_is_reported(context, make_record) -> None:
    record = make_record("A line.", "Перевод.", status="done")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "invalid_status"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.WARNING


def test_numeric_status_is_accepted(context, make_record) -> None:
    record = make_record("A line.", "Перевод.", status="50")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "invalid_status"]

    assert issues == []


def test_missing_translation_field_is_reported(context, make_record) -> None:
    record = make_record("A line.", "Перевод.")
    record.trad_tag_start = -1

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "missing_traduit_field"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.ERROR


def test_present_translation_field_is_accepted(context, make_record) -> None:
    record = make_record("A line.", "Перевод.")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "missing_traduit_field"]

    assert issues == []


def test_translation_without_original_is_reported(context, make_record) -> None:
    record = make_record("", "Текст без оригинала.")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "translation_without_original"]

    assert len(issues) == 1
    assert issues[0].severity == Severity.WARNING


def test_translation_with_original_has_no_missing_original_issue(context, make_record) -> None:
    record = make_record("Original line.", "Переведённая строка.")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "translation_without_original"]

    assert issues == []


def test_complete_record_has_no_missing_field_issue(context, make_record) -> None:
    record = make_record("Original line.", "Переведённая строка.")

    issues = [issue for issue in TechnicalAnalyzer().analyze(record, context) if issue.rule_id == "missing_record_fields"]

    assert issues == []


def test_tag_mismatch_ignores_whitespace_around_equals(context, make_record) -> None:
    from mod_translation_qa.parsers.format_tokens import normalized_tag

    assert normalized_tag('<p align= "left">') == normalized_tag('<p align="left">')
    assert normalized_tag('<p align="left">') != normalized_tag('<p align="right">')

    ok_record = make_record('<p align= "left">Hello</p>', '<p align="left">Привет</p>', grup="BOOK", champ="TEXT")
    assert [i for i in TechnicalAnalyzer().analyze(ok_record, context) if i.rule_id == "tag_mismatch"] == []

    bad_record = make_record('<p align="left">Hello</p>', '<p align="right">Привет</p>', grup="BOOK", champ="TEXT")
    assert len([i for i in TechnicalAnalyzer().analyze(bad_record, context) if i.rule_id == "tag_mismatch"]) == 1


def test_qa_config_defaults_language_tool_false() -> None:
    from mod_translation_qa.config import QaConfig

    assert QaConfig().language_tool is False

