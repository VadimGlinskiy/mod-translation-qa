from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from mod_translation_qa.analyzers.base import AnalyzerContext, BaseAnalyzer, make_issue
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordKind, Severity
from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders, split_sentence_spans

_EN_NEGATION = re.compile(
    r"\b(?:not|no|never|none|nobody|nothing|neither|nor|cannot|forbidden|trespassing|unable|impossible|unstoppable|helpless|hopeless|unless|without|lack|lacks|lacking|fail|fails|failed)\b|n't\b|\b[a-z]{3,}less\b",
    re.IGNORECASE,
)
_RU_CONCESSIVE_NI = re.compile(
    r"\b(?:кто|что|где|куда|откуда|когда|как|сколько|какой|какая|какое|какие)\s+бы\b[^.!?;]{0,40}\bни\b",
    re.IGNORECASE,
)
_RU_BENIGN_NEGATION = re.compile(
    r"\bне\s+(?:помеша(?:ет|ют)|только|разобрать|иссяк(?:ла|нет)|зря|меша(?:ет|ют)|сомнева(?:юсь|йся)|удивительно|лишн(?:е|им|яя|ий))\b"
    r"|\bума\s+не\s+приложу\b"
    r"|\bбез\s+(?:оружия|труда|конца|сомнения|проблем|остановки|ведома)\b"
    r"|^\s*ничего[.!]*\s*$",
    re.IGNORECASE,
)
_RU_NEGATION = re.compile(
    r"\b(?:не|ни|нет|никогда|ничего|никто|нигде|без|нельзя|невозможно|запрещено|отсутствует|отказаться|отказался|отказалась|лишен|лишена|недостаточно|некогда|некуда|неоткуда|незачем|некому|нечего|нечем|некем)\b",
    re.IGNORECASE,
)
_DIGITS = re.compile(r"\d+")
_RU_NUMBER_WORDS: dict[str, str] = {
    "ноль": "0", "нуль": "0",
    "один": "1", "одна": "1", "одно": "1", "одного": "1", "одну": "1", "одним": "1",
    "два": "2", "две": "2", "двух": "2", "двумя": "2",
    "три": "3", "трех": "3", "трёх": "3",
    "четыре": "4", "четырех": "4", "четырёх": "4",
    "пять": "5", "пяти": "5",
    "шесть": "6", "шести": "6",
    "семь": "7", "семи": "7",
    "восемь": "8", "восьми": "8",
    "девять": "9", "девяти": "9",
    "десять": "10", "десяти": "10",
    "одиннадцать": "11", "одиннадцати": "11",
    "двенадцать": "12", "двенадцати": "12",
    "тринадцать": "13", "тринадцати": "13",
    "четырнадцать": "14", "четырнадцати": "14",
    "пятнадцать": "15", "пятнадцати": "15",
    "шестнадцать": "16", "шестнадцати": "16",
    "семнадцать": "17", "семнадцати": "17",
    "восемнадцать": "18", "восемнадцати": "18",
    "девятнадцать": "19", "девятнадцати": "19",
    "двадцать": "20", "тридцать": "30", "сорок": "40", "пятьдесят": "50",
    "шестьдесят": "60", "шестидесяти": "60",
    "семьдесят": "70", "семидесяти": "70",
    "восемьдесят": "80", "восьмидесяти": "80",
    "девяносто": "90", "девяноста": "90",
    "сто": "100",
    "двести": "200", "двухсот": "200",
    "триста": "300", "трехсот": "300", "трёхсот": "300",
    "четыреста": "400", "четырехсот": "400", "четырёхсот": "400",
    "пятьсот": "500", "пятисот": "500",
    "шестьсот": "600", "шестисот": "600",
    "семьсот": "700", "семисот": "700",
    "восемьсот": "800", "восьмисот": "800",
    "девятьсот": "900", "девятисот": "900",
    "тысяча": "1000", "тысячи": "1000", "тысяч": "1000",
}
_EN_AT_LEAST = re.compile(r"\b(?:at\s+least|no\s+less\s+than|not\s+less\s+than|minimum\s+of?)\b", re.IGNORECASE)
_EN_AT_MOST = re.compile(r"\b(?:at\s+most|no\s+more\s+than|not\s+more\s+than|maximum\s+of?)\b", re.IGNORECASE)
_RU_AT_LEAST = re.compile(r"\b(?:не\s+менее|не\s+меньше|минимум|по\s+крайней\s+мере|как\s+минимум)\b", re.IGNORECASE)
_RU_AT_MOST = re.compile(r"\b(?:не\s+более|не\s+больше|максимум|как\s+максимум)\b", re.IGNORECASE)
_EN_GIVE = re.compile(r"\b(?:give|hand\s+over|pay|deliver)\b", re.IGNORECASE)
_EN_RECEIVE = re.compile(r"\b(?:receive|obtain|get|gain|collect)\b", re.IGNORECASE)
_RU_GIVE = re.compile(r"\b(?:отдай|отдать|отдайте|передай|передать|заплати|заплатить)\b", re.IGNORECASE)
_RU_RECEIVE = re.compile(r"\b(?:получи|получить|получите|забери|забрать)\b", re.IGNORECASE)


def _extract_numbers(text: str, *, include_ru_words: bool = False) -> Counter[str]:
    counts = Counter(_DIGITS.findall(text))
    if include_ru_words:
        for word in re.findall(r"[А-Яа-яЁё]+", text.casefold()):
            mapped = _RU_NUMBER_WORDS.get(word)
            if mapped is not None:
                counts[mapped] += 1
    return counts


def _kind(record: EetRecord, context: AnalyzerContext) -> RecordKind:
    return record.kind if record.kind != RecordKind.UNKNOWN else context.profile.classify(record)


class SemanticAnalyzer(BaseAnalyzer):
    name = "semantic"
    thread_safe = True

    def analyze(self, record: EetRecord, context: AnalyzerContext) -> Iterable[Issue]:
        if _kind(record, context) in {RecordKind.HEADER, RecordKind.SCRIPT}:
            return
        original, translation = record.original, record.translation
        if not original.strip() or not translation.strip():
            return
        placeholder_patterns = context.profile.rules.placeholder_patterns
        orig_plain = mask_tags_and_placeholders(original, placeholder_patterns)
        trans_plain = mask_tags_and_placeholders(translation, placeholder_patterns)

        missing_digits = _extract_numbers(orig_plain) - _extract_numbers(trans_plain, include_ru_words=True)
        if missing_digits:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="number_mismatch",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message=f"В переводе нет чисел из оригинала: {dict(missing_digits)}",
                original_fragment=" ".join(missing_digits.elements()),
                confidence=0.6,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )

        # X07: Inequality / bound direction reversal ("at least 5" vs "не более 5")
        if _EN_AT_LEAST.search(orig_plain) and _RU_AT_MOST.search(trans_plain) and not _RU_AT_LEAST.search(trans_plain):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="condition_direction_mismatch",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message="Сменилось направление условия: в оригинале нижняя граница (не менее), в переводе верхняя (не более)",
                original_fragment=original[:160],
                confidence=0.75,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )
        elif _EN_AT_MOST.search(orig_plain) and _RU_AT_LEAST.search(trans_plain) and not _RU_AT_MOST.search(trans_plain):
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="condition_direction_mismatch",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message="Сменилось направление условия: в оригинале верхняя граница (не более), в переводе нижняя (не менее)",
                original_fragment=original[:160],
                confidence=0.75,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )

        # X07: Action transfer direction reversal ("give" vs "получить", "receive" vs "отдать")
        en_give = bool(_EN_GIVE.search(orig_plain))
        en_recv = bool(_EN_RECEIVE.search(orig_plain))
        ru_give = bool(_RU_GIVE.search(trans_plain))
        ru_recv = bool(_RU_RECEIVE.search(trans_plain))
        if en_give and not en_recv and ru_recv and not ru_give:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="action_direction_mismatch",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message="Возможное изменение направления действия: в оригинале 'отдать/передать', в переводе 'получить'",
                original_fragment=original[:160],
                confidence=0.65,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )
        elif en_recv and not en_give and ru_give and not ru_recv:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="action_direction_mismatch",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message="Возможное изменение направления действия: в оригинале 'получить', в переводе 'отдать/передать'",
                original_fragment=original[:160],
                confidence=0.65,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )

        if " ".join(original.split()).casefold() != " ".join(translation.split()).casefold():
            orig_neg = bool(_EN_NEGATION.search(orig_plain))
            trans_for_neg = _RU_CONCESSIVE_NI.sub("", trans_plain)
            trans_neg = bool(_RU_NEGATION.search(trans_for_neg))
            trans_neg_strict = bool(_RU_NEGATION.search(_RU_BENIGN_NEGATION.sub("", trans_for_neg)))
            if orig_neg and not trans_neg:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="negation_lost",
                    severity=Severity.INFO,
                    category=IssueCategory.SEMANTIC,
                    message="Подсказка: в оригинале есть отрицание, в переводе оно не найдено (проверьте вручную)",
                    original_fragment=original[:160],
                    confidence=0.55,
                    source="heuristic",
                    evidence=["ORIGINAL", "TRADUIT"],
                )
            elif trans_neg_strict and not orig_neg:
                # Avoid noisy negation_added hints on long books/notes triggered only by preposition "без".
                ru_matches = {m.casefold() for m in _RU_NEGATION.findall(_RU_BENIGN_NEGATION.sub("", trans_for_neg))}
                if len(orig_plain) > 200 and ru_matches == {"без"}:
                    pass
                else:
                    yield make_issue(
                        record,
                        analyzer=self.name,
                        rule_id="negation_added",
                        severity=Severity.INFO,
                        category=IssueCategory.SEMANTIC,
                        message="Подсказка: в переводе есть отрицание, которого нет в оригинале (проверьте вручную)",
                        original_fragment=translation[:160],
                        confidence=0.35 if len(orig_plain) > 200 else 0.45,
                        source="heuristic",
                        evidence=["ORIGINAL", "TRADUIT"],
                    )

        orig_sentences = len(split_sentence_spans(orig_plain))
        trans_sentences = len(split_sentence_spans(trans_plain))
        if orig_sentences >= 2 and trans_sentences < orig_sentences:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="possible_omission",
                severity=Severity.WARNING if trans_sentences == 0 else Severity.INFO,
                category=IssueCategory.SEMANTIC,
                message=(
                    f"Подсказка: в оригинале {orig_sentences} предложений, в переводе {trans_sentences}"
                    if trans_sentences > 0
                    else f"В оригинале {orig_sentences} предложений, в переводе 0"
                ),
                original_fragment=original[:160],
                confidence=0.5,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )

        if len(original) > 40:
            ratio = len(translation) / max(1, len(original))
            if ratio < 0.25:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="suspiciously_short",
                    severity=Severity.WARNING,
                    category=IssueCategory.SEMANTIC,
                    message=f"Перевод подозрительно короче оригинала (ratio={ratio:.2f})",
                    original_fragment=original[:160],
                    confidence=0.5,
                    source="heuristic",
                    evidence=["ORIGINAL", "TRADUIT"],
                )
            elif ratio > 3.0:
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id="suspiciously_long",
                    severity=Severity.INFO,
                    category=IssueCategory.SEMANTIC,
                    message=f"Перевод подозрительно длиннее оригинала (ratio={ratio:.2f})",
                    original_fragment=original[:160],
                    confidence=0.4,
                    source="heuristic",
                    evidence=["ORIGINAL", "TRADUIT"],
                )

        if "?" in orig_plain and "?" not in trans_plain:
            yield make_issue(
                record,
                analyzer=self.name,
                rule_id="question_lost",
                severity=Severity.WARNING,
                category=IssueCategory.SEMANTIC,
                message="В оригинале вопрос, в переводе нет вопросительного знака",
                original_fragment=original[:160],
                confidence=0.5,
                source="heuristic",
                evidence=["ORIGINAL", "TRADUIT"],
            )
