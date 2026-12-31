from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import (
    AutofixLevel,
    EetRecord,
    Issue,
    IssueCategory,
    RecordKind,
    Severity,
)
from mod_translation_qa.parsers.format_tokens import (
    check_tag_nesting,
    find_residual_markers,
    html_tag_names,
    placeholder_tokens,
    positional_printf_tokens,
    tag_counter,
)
from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_SPACE_PUNCT_RE = re.compile(r"[ \t]+([!?])")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]+(?:['’\-][A-Za-z]+)*")
# A localized fancy_font image is still the same logical drop-cap tag even when
# its asset path, filename, and dimensions differ from the source image.
_DROPCAP_TAG_RE = re.compile(
    r'(?i:<IMG\b[^>]*?\bsrc=["\'][^"\']*fancy_font/[^"\']+["\'][^>]*>)'
)
_DROPCAP_RE = re.compile(
    r'<IMG\b[^>]*\bsrc=["\'](?P<asset>[^"\']*fancy_font/[^"\']+)["\'][^>]*>\s*(?P<initial>[А-ЯЁ])',
    re.IGNORECASE,
)

_SCRIPT_PAIR_GRUPS = frozenset({"SCPT", "INFO", "QUST"})
_SCRIPT_PAIR_FIELDS = frozenset({"SCDA", "SCTX"})


def _split_field(field: str) -> tuple[str, str]:
    if "." in field:
        grup, champ = field.split(".", 1)
        return grup.upper(), champ.upper()
    return "", field.upper()


_SCRIPT_LITERAL_RE = re.compile(r'"(?:\\.|[^"\\])*"')
_SCRIPT_COMMENT_RE = re.compile(r";[^\n]*")
_SCRIPT_PLACEHOLDER_RE = re.compile(r"%(?:\[\d+\])?[-+0 #]*\d*(?:\.\d+)?[bcdeEfFgGiosuxX]|%[A-Za-z0-9_]+")


def _count_unescaped_quotes(line: str) -> int:
    count = 0
    escaped = False
    for ch in line:
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == '"':
            count += 1
    return count


def _script_literal_placeholders(text: str) -> Counter[str]:
    found: Counter[str] = Counter()
    for lit in _SCRIPT_LITERAL_RE.findall(text):
        for ph in _SCRIPT_PLACEHOLDER_RE.findall(lit):
            found[ph] += 1
    return found


def _script_code_skeleton(text: str) -> str:
    """Mask string literals and comments, normalize whitespace/case for Bethesda script comparison."""
    lines: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = _SCRIPT_LITERAL_RE.sub('""', raw_line)
        line = _SCRIPT_COMMENT_RE.sub("", line)
        line = " ".join(line.split()).casefold()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _script_code_issues(record: EetRecord, text: str, analyzer_name: str) -> Iterable[Issue]:
    if not record.original.strip() or not text.strip():
        return
    # Check unbalanced unescaped quotes on non-comment lines when original lines are balanced
    orig_raw_lines = record.original.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    trad_raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    orig_balanced = all(_count_unescaped_quotes(_SCRIPT_COMMENT_RE.sub("", ln)) % 2 == 0 for ln in orig_raw_lines)
    if orig_balanced:
        for line_no, raw_line in enumerate(trad_raw_lines, start=1):
            code_part = _SCRIPT_COMMENT_RE.sub("", raw_line)
            if _count_unescaped_quotes(code_part) % 2 != 0:
                yield make_issue(
                    record,
                    analyzer=analyzer_name,
                    rule_id="script_unbalanced_quotes",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message=f"Непарная кавычка в строке скрипта {line_no}",
                    original_fragment=raw_line.strip()[:140],
                    context={"line": line_no},
                )
                break
    # Check placeholders inside script string literals
    orig_ph = _script_literal_placeholders(record.original)
    trad_ph = _script_literal_placeholders(text)
    if orig_ph != trad_ph:
        missing = dict(orig_ph - trad_ph)
        extra = dict(trad_ph - orig_ph)
        yield make_issue(
            record,
            analyzer=analyzer_name,
            rule_id="script_placeholder_mismatch",
            severity=Severity.ERROR,
            category=IssueCategory.TECHNICAL,
            message=f"Не совпадают подстановки в строках скрипта: потеряны {missing}, лишние {extra}",
            context={"missing": missing, "extra": extra},
        )
    orig_skel = _script_code_skeleton(record.original)
    trad_skel = _script_code_skeleton(text)
    if orig_skel == trad_skel:
        return
    orig_lines = orig_skel.split("\n")
    trad_lines = trad_skel.split("\n")
    first_diff_line = 0
    orig_sample = ""
    trad_sample = ""
    for i in range(max(len(orig_lines), len(trad_lines))):
        ol = orig_lines[i] if i < len(orig_lines) else "<удалена>"
        tl = trad_lines[i] if i < len(trad_lines) else "<отсутствует>"
        if ol != tl:
            first_diff_line = i + 1
            orig_sample = ol[:140]
            trad_sample = tl[:140]
            break
    yield make_issue(
        record,
        analyzer=analyzer_name,
        rule_id="script_code_modified",
        severity=Severity.ERROR,
        category=IssueCategory.TECHNICAL,
        message=(
            f"Код скрипта изменён относительно оригинала (строка {first_diff_line}: "
            f"было «{orig_sample}», стало «{trad_sample}»)"
        ),
        original_fragment=orig_sample,
        context={
            "first_diff_line": first_diff_line,
            "orig_code_lines": len(orig_lines),
            "trad_code_lines": len(trad_lines),
            "orig_sample": orig_sample,
            "trad_sample": trad_sample,
        },
    )


def _is_unreliable_script_pair(record: EetRecord, field: str, missing: Counter[str], extra: Counter[str]) -> bool:
    """Detect likely shifted/unpaired ORIGINAL/TRADUIT rows in SCDA/SCTX script fields."""
    grup, champ = _split_field(field)
    if champ not in _SCRIPT_PAIR_FIELDS or grup not in _SCRIPT_PAIR_GRUPS:
        return False
    orig = record.original.strip()
    trad = record.translation.strip()
    if not orig or not trad:
        return True
    orig_words = orig.split()
    trad_words = trad.split()
    # Very short source token paired with a much longer unrelated translated sentence (e.g., "Abort" vs "%.0f gold...")
    if len(orig_words) <= 2 and len(trad_words) >= 5 and extra and not missing:
        return True
    if len(trad_words) <= 2 and len(orig_words) >= 5 and missing and not extra:
        return True
    return False


def _is_case_only_script_id_diff(field: str, missing: Counter[str], extra: Counter[str]) -> bool:
    """In Oblivion/BET script fields, bare identifiers like Gold001 and gold001 are case-insensitive."""
    _grup, champ = _split_field(field)
    if champ not in _SCRIPT_PAIR_FIELDS or not missing or not extra:
        return False
    # Never exempt printf/percent/brace format placeholders
    for tok in list(missing) + list(extra):
        if "%" in tok or "{" in tok or "}" in tok:
            return False
    low_missing = Counter({k.casefold(): v for k, v in missing.items()})
    low_extra = Counter({k.casefold(): v for k, v in extra.items()})
    return low_missing == low_extra


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


def _mask_profile_source_terms(text: str, context: AnalyzerContext) -> str:
    masked = mask_tags_and_placeholders(text, context.profile.rules.placeholder_patterns)
    sources = {term.source.strip() for term in context.profile.terminology.terms if term.source.strip()}
    sources.update(name.source.strip() for name in context.profile.proper_names.names if name.source.strip())
    for source in sorted(sources, key=len, reverse=True):
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(source)}(?![A-Za-z0-9])", re.IGNORECASE)
        masked = pattern.sub(lambda match: re.sub(r"[^\r\n]", " ", match.group(0)), masked)
    return masked


def _untranslated_issues(record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
    original = _mask_profile_source_terms(record.original, context)
    translation = _mask_profile_source_terms(record.translation, context)
    original_words = list(_LATIN_WORD_RE.finditer(original))
    translated_words = list(_LATIN_WORD_RE.finditer(translation))
    if not original_words or not translated_words:
        return

    if " ".join(original.split()).casefold() == " ".join(translation.split()).casefold():
        edid_cf = record.identity.edid.casefold()
        exc_edids = {e.casefold() for e in context.profile.rules.empty_translation_exception_edids}
        stripped = record.original.strip()
        is_short_abbrev = len(original_words) == 1 and stripped.isupper() and len(stripped) <= 4
        is_tech_dummy = (
            (
                stripped.isupper()
                and re.search(r"\b(?:DUMMY|TEST|TEMP|UNUSED|PLACEHOLDER|DEBUG|OBSOLETE)\b", stripped) is not None
            )
            or (
                record.identity.grup == "CELL"
                and re.fullmatch(r"(?:dummy|test|temp|unused)(?:\s+cell)?", stripped, re.IGNORECASE) is not None
            )
        )
        if edid_cf in exc_edids or stripped.casefold() == edid_cf or is_short_abbrev or is_tech_dummy:
            return
        yield make_issue(
            record,
            analyzer="technical",
            rule_id="copied_original",
            severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL,
            message="Перевод совпадает с исходным текстом",
            original_fragment=record.original[:240],
            confidence=0.9,
            source="heuristic",
            evidence=["ORIGINAL", "TRADUIT"],
        )
        return

    minimum_words = max(2, context.profile.rules.untranslated_min_words)
    matcher = SequenceMatcher(
        a=[match.group(0).casefold() for match in original_words],
        b=[match.group(0).casefold() for match in translated_words],
        autojunk=False,
    )
    for block in matcher.get_matching_blocks():
        if block.size < minimum_words:
            continue
        first = translated_words[block.b]
        last = translated_words[block.b + block.size - 1]
        start, end = first.start(), last.end()
        yield make_issue(
            record,
            analyzer="technical",
            rule_id="untranslated_fragment",
            severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL,
            message="В переводе найден фрагмент, дословно оставленный на английском",
            original_fragment=record.translation[start:end],
            fragment_start=start,
            fragment_end=end,
            confidence=0.75,
            source="heuristic",
            evidence=["ORIGINAL", "TRADUIT"],
        )


def _mask_dropcap_assets(text: str, context: AnalyzerContext) -> str:
    if not context.profile.rules.book_dropcap_assets:
        return text
    return _DROPCAP_TAG_RE.sub('<IMG src="dropcap">', text)


def _dropcap_issues(record: EetRecord, text: str, context: AnalyzerContext) -> Iterable[Issue]:
    assets = context.profile.rules.book_dropcap_assets
    if not assets:
        return
    for match in _DROPCAP_RE.finditer(text):
        initial = match.group("initial")
        actual = match.group("asset").replace("\\", "/")
        is_english_asset = "book/fancy_font/" in actual.casefold()
        if not initial.isupper() and not is_english_asset:
            continue
        expected = assets.get(initial.upper())
        if not is_english_asset and expected and actual.casefold() == expected.replace("\\", "/").casefold():
            continue
        expected_text = expected or "буквица без изображения"
        if is_english_asset and not initial.isupper():
            msg = (
                f"Оставлена английская буквица «{actual}» перед русским текстом "
                f"(для русской буквы ожидался ресурс «Book_rus/fancy_font/r_*.dds»)"
            )
        else:
            msg = (
                f"Для буквицы «{initial}» ожидался ресурс «{expected_text}», "
                f"найден «{actual}»"
            )
        yield make_issue(
            record,
            analyzer="technical",
            rule_id="book_dropcap_mismatch",
            severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL,
            message=msg,
            original_fragment=match.group(0),
            fragment_start=match.start(),
            fragment_end=match.end(),
            confidence=0.95,
            source="profile",
            evidence=["game_rules.yaml"],
            context={"initial": initial, "expected_asset": expected, "actual_asset": actual},
        )
_VISIBLE_TAG_RE = re.compile(r"<[^>]+>|\[pagebreak\]", re.IGNORECASE)
_MOJIBAKE_LATIN_RE = re.compile(r"(?:[ÐÑ][\x80-\xbf]){2,}")
_MOJIBAKE_CYR_RE = re.compile(r"(?:Р[А-Яа-яЁё\u0402-\u040f\u2018-\u203a]|С[\u0400-\u045f\u2018-\u203a]){3,}")
_MIXED_SCRIPT_WORD_RE = re.compile(r"\b(?=[A-Za-zА-Яа-яЁё]*[A-Za-z])(?=[A-Za-zА-Яа-яЁё]*[А-Яа-яЁё])[A-Za-zА-Яа-яЁё]{3,}\b")


def _text_corruption_issues(record: EetRecord, text: str, analyzer_name: str) -> Iterable[Issue]:
    """Detect encoding/console text corruption without auto-fixing (X06)."""
    vis_trad = _VISIBLE_TAG_RE.sub(" ", text)
    vis_orig = _VISIBLE_TAG_RE.sub(" ", record.original or "")

    # 1) Unicode replacement character U+FFFD
    if "\ufffd" in vis_trad and "\ufffd" not in vis_orig:
        idx = text.find("\ufffd")
        frag = text[max(0, idx - 8) : idx + 9]
        yield make_issue(
            record,
            analyzer=analyzer_name,
            rule_id="text_corruption_replacement_char",
            severity=Severity.ERROR,
            category=IssueCategory.TECHNICAL,
            message="В переводе обнаружен символ замены Unicode (U+FFFD) — вероятна порча кодировки",
            original_fragment=frag,
            autofix_level=AutofixLevel.NONE,
            context={"evidence_fragment": frag},
        )

    # 2) Question-mark corruption (e.g. PowerShell us-ascii turning Cyrillic into '?????')
    stripped_trad = vis_trad.strip()
    if stripped_trad:
        has_q_run = "???" in stripped_trad and "???" not in vis_orig
        non_ws = [c for c in stripped_trad if not c.isspace()]
        orig_non_ws = [c for c in vis_orig.strip() if not c.isspace()]
        q_ratio = (non_ws.count("?") / len(non_ws)) if len(non_ws) >= 4 else 0.0
        orig_q_ratio = (orig_non_ws.count("?") / len(orig_non_ws)) if orig_non_ws else 0.0
        if has_q_run or (q_ratio >= 0.5 and orig_q_ratio < 0.25):
            yield make_issue(
                record,
                analyzer=analyzer_name,
                rule_id="text_corruption_question_marks",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message="Подозрительная замена текста на знаки вопроса (возможна потеря кириллицы при передаче)",
                original_fragment=stripped_trad[:120],
                autofix_level=AutofixLevel.NONE,
                context={"q_ratio": round(q_ratio, 3)},
            )

    # 3) Classic UTF-8/cp1251 mojibake
    m_moji = _MOJIBAKE_LATIN_RE.search(vis_trad) or _MOJIBAKE_CYR_RE.search(vis_trad)
    if m_moji and m_moji.group(0) not in vis_orig:
        yield make_issue(
            record,
            analyzer=analyzer_name,
            rule_id="text_corruption_mojibake",
            severity=Severity.ERROR,
            category=IssueCategory.TECHNICAL,
            message=f"Обнаружены признаки двойной перекодировки (кракозябры): {m_moji.group(0)!r}",
            original_fragment=m_moji.group(0),
            autofix_level=AutofixLevel.NONE,
            context={"mojibake": m_moji.group(0)},
        )

    # 4) Mixed Cyrillic + Latin inside the same word (excludes pure Latin names/IDs/ciphers)
    for m_mix in _MIXED_SCRIPT_WORD_RE.finditer(vis_trad):
        word = m_mix.group(0)
        if word in vis_orig:
            continue
        yield make_issue(
            record,
            analyzer=analyzer_name,
            rule_id="text_corruption_mixed_script",
            severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL,
            message=f"Смешение латиницы и кириллицы внутри одного слова: {word!r}",
            original_fragment=word,
            autofix_level=AutofixLevel.NONE,
            context={"word": word},
        )


def classify_translation_presence(record: EetRecord) -> str:
    """Distinguish missing TRADUIT tag, empty tag, whitespace-only, tags-only, and visible text."""
    if record.trad_tag_start < 0:
        return "missing_tag"
    text = record.translation
    if text == "":
        return "empty_tag"
    if not text.strip():
        return "whitespace_only"
    stripped_tags = _VISIBLE_TAG_RE.sub("", text)
    if not stripped_tags.strip():
        return "tags_only"
    return "present"


def _has_visible_text(text: str) -> bool:
    return bool(_VISIBLE_TAG_RE.sub("", text).strip())


class TechnicalAnalyzer(BaseAnalyzer):
    name = "technical"
    thread_safe = True

    def check_completeness(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        """Pre-filter structural and visible-translation completeness check (X01)."""
        rules = context.profile.rules
        kind = _kind(record, context)
        if kind == RecordKind.HEADER:
            return
        # EET permits empty ID and EDID values for legitimate subrecords. Flag
        # a missing XML element, not an empty value used by the game format.
        required_fields = ("GRUP", "ID", "EDID", "CHAMP", "INDEX", "ORIGINAL")
        missing_fields = [field for field in required_fields if field not in record.fields]
        if missing_fields:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="missing_record_fields",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message=f"В записи отсутствуют обязательные поля: {', '.join(missing_fields)}",
                context={"fields": list(dict.fromkeys(missing_fields))},
            )
        presence = classify_translation_presence(record)
        if presence == "missing_tag":
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="missing_traduit_field",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message="В записи отсутствует поле TRADUIT",
                context={"presence": presence},
            )
            return

        if presence in ("empty_tag", "whitespace_only", "tags_only"):
            status = record.status.strip()
            is_exception = record.identity.edid.casefold() in {
                edid.casefold() for edid in rules.empty_translation_exception_edids
            }
            orig_visible = _has_visible_text(record.original)
            if kind == RecordKind.SCRIPT or not orig_visible or is_exception:
                return
            status_int = int(status) if status.lstrip("-").isdigit() else None
            if status_int is not None and status_int in rules.empty_translation_statuses:
                msg = (
                    f"Перевод содержит только теги без видимого текста при STATUS={status}"
                    if presence == "tags_only"
                    else f"Пустой перевод при STATUS={status}"
                )
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="empty_translation",
                    severity=Severity.WARNING,
                    category=IssueCategory.TECHNICAL,
                    message=msg,
                    source="eet",
                    context={"presence": presence, "status": status},
                )
            elif status_int == 0:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="untranslated_status_zero",
                    severity=Severity.INFO,
                    category=IssueCategory.TECHNICAL,
                    confidence=0.8,
                    message="Переводимое поле без видимого перевода при STATUS=0 (возможный пропуск)",
                    source="eet",
                    context={"presence": presence, "status": status},
                )

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        rules = context.profile.rules
        kind = _kind(record, context)
        if kind == RecordKind.HEADER:
            return
        yield from self.check_completeness(record, context)
        presence = classify_translation_presence(record)
        if presence in ("missing_tag", "empty_tag", "whitespace_only"):
            return

        text = record.translation
        field = f"{record.identity.grup}.{record.identity.champ}"
        max_chars = rules.max_chars_by_field.get(field)
        if max_chars is not None and len(text) > max_chars:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="field_length_limit",
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message=f"Текст поля {field} длиннее лимита профиля: {len(text)} > {max_chars}",
                original_fragment=text[:160],
                context={"field": field, "length": len(text), "limit": max_chars},
                source="profile",
                evidence=["game_rules.yaml"],
            )
        if presence == "tags_only":
            return

        if not record.original.strip():
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="translation_without_original",
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message="Есть перевод, но пуст ORIGINAL",
            )

        include_game_identifiers = field not in rules.ignore_identifier_tokens_fields
        expected = placeholder_tokens(
            _mask_dropcap_assets(record.original, context),
            rules.placeholder_patterns,
            include_game_identifiers=include_game_identifiers,
        )
        actual = placeholder_tokens(
            _mask_dropcap_assets(text, context),
            rules.placeholder_patterns,
            include_game_identifiers=include_game_identifiers,
        )
        expected_counts = Counter(expected)
        actual_counts = Counter(actual)
        missing = expected_counts - actual_counts
        extra = actual_counts - expected_counts
        if (missing or extra) and not _is_case_only_script_id_diff(field, missing, extra):
            unreliable_pair = _is_unreliable_script_pair(record, field, missing, extra)
            severity = Severity.WARNING if unreliable_pair else Severity.ERROR
            message = (
                "Не совпадают форматные метки: "
                f"потеряны {dict(missing) or '{}'}, лишние {dict(extra) or '{}'}"
            )
            if unreliable_pair:
                message += " (ненадёжная пара ORIGINAL/TRADUIT — проверьте привязку строки)"
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="placeholder_mismatch",
                severity=severity,
                category=IssueCategory.TECHNICAL,
                message=message,
                original_fragment=" ".join(expected),
                context={
                    "missing": dict(missing),
                    "extra": dict(extra),
                    "pairing_reliable": not unreliable_pair,
                },
            )
        else:
            orig_pos = positional_printf_tokens(record.original)
            trad_pos = positional_printf_tokens(text)
            if len(orig_pos) > 1 and Counter(orig_pos) == Counter(trad_pos) and orig_pos != trad_pos:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="placeholder_order_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message=f"Нарушен порядок позиционных форматных меток: ожидалось {orig_pos}, получено {trad_pos}",
                    original_fragment=" ".join(orig_pos),
                    context={"expected_order": orig_pos, "actual_order": trad_pos},
                )
        residual = find_residual_markers(record.original, text)
        if residual:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="residual_marker",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message=f"В переводе остались невосстановленные маркеры: {', '.join(residual)}",
                original_fragment=residual[0],
                context={"markers": residual},
            )
        if kind == RecordKind.SCRIPT:
            yield from _script_code_issues(record, text, self.name)
        else:
            yield from _text_corruption_issues(record, text, self.name)
            yield from _untranslated_issues(record, context)

        if kind == RecordKind.BOOK_TEXT or rules.check_tags_all:
            expected_tags = tag_counter(_mask_dropcap_assets(record.original, context))
            actual_tags = tag_counter(_mask_dropcap_assets(text, context))
            if expected_tags != actual_tags:
                tag_context = {
                    "missing": dict(expected_tags - actual_tags),
                    "extra": dict(actual_tags - expected_tags),
                }
                if rules.html_tags:
                    allowed_tags = {tag.upper() for tag in rules.html_tags}
                    original_unsupported = Counter(
                        name for name in html_tag_names(record.original) if name not in allowed_tags
                    )
                    translated_unsupported = Counter(
                        name for name in html_tag_names(text) if name not in allowed_tags
                    )
                    unsupported_added = translated_unsupported - original_unsupported
                    if unsupported_added:
                        tag_context["unsupported_added_tags"] = dict(unsupported_added)
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="tag_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message="Не совпадают HTML-теги или форматирование текста",
                    context=tag_context,
                )
            else:
                orig_nesting = check_tag_nesting(record.original)
                trad_nesting = check_tag_nesting(text)
                if trad_nesting and not orig_nesting:
                    yield make_issue(
                        record,
                        analyzer=self.name,
                        rule_id="tag_nesting_error",
                        severity=Severity.ERROR,
                        category=IssueCategory.TECHNICAL,
                        message=f"Нарушена вложенность HTML-тегов: {', '.join(trad_nesting)}",
                        context={"nesting_errors": trad_nesting},
                    )
        if kind == RecordKind.BOOK_TEXT:
            yield from _dropcap_issues(record, text, context)

        if rules.control_markers:
            marker_values = tuple(dict.fromkeys(rules.control_markers))
            expected_markers = Counter(
                {marker: record.original.count(marker) for marker in marker_values if marker in record.original}
            )
            actual_markers = Counter(
                {marker: text.count(marker) for marker in marker_values if marker in text}
            )
            missing_markers = expected_markers - actual_markers
            extra_markers = actual_markers - expected_markers
            if missing_markers or extra_markers:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="control_marker_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message="Не совпадает количество управляющих меток",
                    original_fragment=" ".join(expected_markers),
                    context={"missing": dict(missing_markers), "extra": dict(extra_markers)},
                )

        if rules.preserve_line_breaks:
            if kind == RecordKind.SCRIPT:
                original_breaks = record.original.count("\n")
                translation_breaks = text.count("\n")
            else:
                original_breaks = record.original.rstrip("\r\n").count("\n")
                translation_breaks = text.rstrip("\r\n").count("\n")
            if original_breaks != translation_breaks:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="line_break_mismatch",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message="Не совпадает количество переносов строк",
                    context={"original": original_breaks, "translation": translation_breaks},
                )
        if kind == RecordKind.SCRIPT:
            return
        for offset, char in enumerate(text):
            if char in rules.forbidden_glyphs:
                replacement = rules.glyph_replacements.get(char)
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="forbidden_glyph",
                    severity=Severity.WARNING,
                    category=IssueCategory.TECHNICAL,
                    message=f"Запрещённый для шрифта игры символ {char!r}",
                    original_fragment=char,
                    suggestion=replacement,
                    fragment_start=offset,
                    fragment_end=offset + 1,
                    confidence=0.9,
                    autofix_level=AutofixLevel.REVIEW if replacement else AutofixLevel.NONE,
                    source="profile",
                    evidence=["game_rules.yaml"],
                )

        if rules.check_cp1251:
            try:
                text.encode(rules.charset)
            except UnicodeEncodeError as exc:
                bad = text[exc.start : exc.end] or text[exc.start]
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="charset_error",
                    severity=Severity.ERROR,
                    category=IssueCategory.TECHNICAL,
                    message=f"Символ {bad!r} нельзя закодировать в {rules.charset}",
                    original_fragment=bad,
                    fragment_start=exc.start,
                    fragment_end=exc.end,
                )

        for match in _CONTROL_RE.finditer(text):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="control_character",
                severity=Severity.ERROR,
                category=IssueCategory.TECHNICAL,
                message=f"Управляющий символ U+{ord(match.group(0)):04X}",
                original_fragment=match.group(0),
                fragment_start=match.start(),
                fragment_end=match.end(),
            )

        for match in _SPACE_PUNCT_RE.finditer(text):
            punct = match.group(1)
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="space_before_punctuation",
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message=f"Лишний пробел перед «{punct}»",
                original_fragment=match.group(0),
                suggestion=punct,
                fragment_start=match.start(),
                fragment_end=match.end(),
                confidence=0.99,
                autofix_level=AutofixLevel.SAFE,
            )

        if record.status and not re.fullmatch(r"-?\d+", record.status):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="invalid_status",
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message=f"Некорректный STATUS: {record.status!r}",
            )
