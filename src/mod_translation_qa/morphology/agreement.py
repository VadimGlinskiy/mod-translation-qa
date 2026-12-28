from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from mod_translation_qa.core.models import Severity
from mod_translation_qa.morphology.engine import MorphEngine, MorphInfo
from mod_translation_qa.morphology.inflection import adjective_grammemes, numeral_noun_grammemes
from mod_translation_qa.parsers.text_normalizer import mask_tags_and_placeholders, split_sentence_spans, tokenize_cyrillic


@dataclass(frozen=True, slots=True)
class MorphFinding:
    rule_id: str
    message: str
    fragment: str
    suggestion: str | None = None
    confidence: float = 0.8
    severity: Severity = Severity.WARNING
    start: int | None = None
    end: int | None = None


_PREP_CASES: dict[str, set[str]] = {
    "без": {"gent"},
    "для": {"gent"},
    "до": {"gent"},
    "из": {"gent"},
    "от": {"gent"},
    "у": {"gent"},
    "около": {"gent"},
    "кроме": {"gent"},
    "после": {"gent"},
    "вокруг": {"gent"},
    "к": {"datv"},
    "над": {"ablt"},
    "перед": {"ablt"},
    "между": {"ablt"},
    "через": {"accs"},
    "про": {"accs"},
    "о": {"loct"},
    "об": {"loct"},
    "при": {"loct"},
    "с": {"gent", "ablt"},
    "со": {"gent", "ablt"},
}

_CASE_NAMES = {
    "nomn": "именительный",
    "gent": "родительный",
    "datv": "дательный",
    "accs": "винительный",
    "ablt": "творительный",
    "loct": "предложный",
}

_NUMERALS = {
    "один": 1, "одна": 1, "одно": 1, "два": 2, "две": 2, "три": 3, "четыре": 4,
    "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
    "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13, "четырнадцать": 14,
    "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17, "восемнадцать": 18,
    "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "сорок": 40,
    "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80,
    "девяносто": 90, "сто": 100, "двести": 200, "триста": 300, "четыреста": 400,
    "пятьсот": 500, "шестьсот": 600, "семьсот": 700, "восемьсот": 800,
    "девятьсот": 900, "тысяча": 1000,
}


def _compatible(adj: MorphInfo, noun: MorphInfo) -> bool:
    if adj.number and noun.number and adj.number != noun.number:
        return False
    if adj.gender and noun.gender and adj.number != "plur" and noun.number != "plur" and adj.gender != noun.gender:
        return False
    if adj.case and noun.case and adj.case != noun.case:
        return False
    return True


def _sentences(text: str, placeholder_patterns: list[str] | None = None):
    masked = mask_tags_and_placeholders(text, placeholder_patterns)
    for start, end in split_sentence_spans(masked):
        segment = masked[start:end]
        tokens = tokenize_cyrillic(segment)
        yield tokens, start, end


_ADVERBIAL_VOKRUG_NEXT = {
    "одни", "одна", "один", "одно", "все", "всё", "никого", "ничего",
    "сплошные", "сплошной", "сплошная", "сплошное", "только", "лишь",
    "пусто", "тихо", "темно",
}

_RELATIVE_KOTORYI_NOMN = {"который", "которая", "которое", "которые"}
_PUNCT_BARRIER = set(",.;:!?—–-()[]{}«»\"'“”|\n\r\t^")


def _has_barrier(segment: str, left_end: int, right_start: int) -> bool:
    between = segment[left_end:right_start]
    return any(ch in _PUNCT_BARRIER for ch in between)


def _is_lore_word(word: str, morph: MorphEngine, is_allowed_word: Callable[[str], bool] | None) -> bool:
    if is_allowed_word is None:
        return False
    if is_allowed_word(word):
        return True
    return any(is_allowed_word(info.normal_form) for info in morph.parse(word) if info.normal_form)


def check_agreement(
    text: str,
    morph: MorphEngine,
    min_confidence: float = 0.6,
    placeholder_patterns: list[str] | None = None,
    is_allowed_word: Callable[[str], bool] | None = None,
) -> list[MorphFinding]:
    findings: list[MorphFinding] = []
    for tokens, sent_start, sent_end in _sentences(text, placeholder_patterns):
        segment = text[sent_start:sent_end]
        for left, right in zip(tokens, tokens[1:]):
            if _has_barrier(segment, left.end, right.start):
                continue
            if _is_lore_word(right.text, morph, is_allowed_word):
                continue
            if left.text.casefold() in _RELATIVE_KOTORYI_NOMN:
                continue
            adj_infos = [i for i in morph.parse(left.text) if i.pos in {"ADJF", "PRTF"} and i.is_known]
            noun_infos = [i for i in morph.parse(right.text) if i.pos == "NOUN" and i.is_known]
            if not adj_infos or not noun_infos:
                continue
            if any(_compatible(a, n) for a in adj_infos for n in noun_infos):
                continue
            adj, noun = adj_infos[0], noun_infos[0]
            if adj.score < min_confidence or noun.score < min_confidence:
                continue
            suggestion = morph.inflect(left.text, adjective_grammemes(noun))
            if suggestion == left.text:
                suggestion = None
            reasons = []
            if adj.gender and noun.gender and adj.gender != noun.gender:
                reasons.append("по роду")
            if adj.number and noun.number and adj.number != noun.number:
                reasons.append("по числу")
            if adj.case and noun.case and adj.case != noun.case:
                reasons.append("по падежу")
            reason = " и ".join(reasons) or "по форме"
            abs_start = sent_start + left.start
            abs_end = sent_start + right.end
            findings.append(
                MorphFinding(
                    rule_id="adjective_noun_agreement",
                    message=f"Прилагательное не согласуется с существительным {reason}: «{left.text} {right.text}»",
                    fragment=text[abs_start:abs_end],
                    suggestion=f"{suggestion} {right.text}" if suggestion else None,
                    confidence=min(adj.score, noun.score, 0.85),
                    start=abs_start,
                    end=abs_end,
                )
            )
    return findings


def check_prepositions(
    text: str,
    morph: MorphEngine,
    min_confidence: float = 0.6,
    placeholder_patterns: list[str] | None = None,
) -> list[MorphFinding]:
    findings: list[MorphFinding] = []
    for tokens, sent_start, sent_end in _sentences(text, placeholder_patterns):
        segment = text[sent_start:sent_end]
        for prep, nxt in zip(tokens, tokens[1:]):
            if _has_barrier(segment, prep.end, nxt.start):
                continue
            prep_cf = prep.text.casefold()
            required = _PREP_CASES.get(prep_cf)
            if not required:
                continue
            if prep_cf == "вокруг" and nxt.text.casefold() in _ADVERBIAL_VOKRUG_NEXT:
                continue
            infos = [
                i
                for i in morph.parse(nxt.text)
                if i.is_known and i.pos in {"NOUN", "ADJF", "PRON", "NPRO", "NUMR", "PRTF"}
            ]
            if not infos or any(i.case in required for i in infos):
                continue
            best = infos[0]
            if best.score < min_confidence:
                continue
            if len(required) == 1:
                target_case = next(iter(required))
                case_hint = _CASE_NAMES[target_case]
            else:
                target_case = "ablt" if best.animacy == "anim" else "gent"
                case_hint = "родительный или творительный"
            suggestion = morph.inflect(nxt.text, {target_case})
            if suggestion == nxt.text:
                suggestion = None
            abs_start = sent_start + prep.start
            abs_end = sent_start + nxt.end
            findings.append(
                MorphFinding(
                    rule_id="preposition_case",
                    message=(
                        f"После предлога «{prep.text}» ожидается {case_hint} падеж, "
                        f"а «{nxt.text}» стоит в {_CASE_NAMES.get(best.case or '', 'неизвестном')} падеже"
                    ),
                    fragment=text[abs_start:abs_end],
                    suggestion=f"{prep.text} {suggestion}" if suggestion else None,
                    confidence=min(best.score, 0.8 if len(required) == 1 else 0.65),
                    start=abs_start,
                    end=abs_end,
                )
            )
    return findings


def check_numerals(
    text: str,
    morph: MorphEngine,
    min_confidence: float = 0.6,
    placeholder_patterns: list[str] | None = None,
    is_allowed_word: Callable[[str], bool] | None = None,
) -> list[MorphFinding]:
    findings: list[MorphFinding] = []
    for tokens, sent_start, sent_end in _sentences(text, placeholder_patterns):
        segment = text[sent_start:sent_end]
        for num, noun_token in zip(tokens, tokens[1:]):
            if _has_barrier(segment, num.end, noun_token.start):
                continue
            value = _NUMERALS.get(num.text.casefold())
            if value is None and num.text.isdigit():
                value = int(num.text)
            if value is None:
                continue
            if _is_lore_word(noun_token.text, morph, is_allowed_word):
                continue
            noun_infos = [i for i in morph.parse(noun_token.text) if i.pos == "NOUN" and i.is_known]
            if not noun_infos:
                continue
            explanation, required = numeral_noun_grammemes(value)
            if any(i.case in required and i.number in required for i in noun_infos):
                continue
            best = noun_infos[0]
            if best.score < min_confidence:
                continue
            suggestion = morph.inflect(noun_token.text, set(required))
            if suggestion == noun_token.text:
                continue
            case_name = "род. п." if "gent" in required else "им. п."
            number_name = "ед. ч." if "sing" in required else "мн. ч."
            abs_start = sent_start + num.start
            abs_end = sent_start + noun_token.end
            findings.append(
                MorphFinding(
                    rule_id="numeral_noun_agreement",
                    message=(
                        f"После числительного «{num.text}» ({explanation}) "
                        f"существительное обычно ставится в {case_name}, {number_name}: «{noun_token.text}»"
                    ),
                    fragment=text[abs_start:abs_end],
                    suggestion=f"{num.text} {suggestion}" if suggestion else None,
                    confidence=min(best.score, 0.85),
                    start=abs_start,
                    end=abs_end,
                )
            )
    return findings


def check_morphology(
    text: str,
    morph: MorphEngine,
    *,
    min_confidence: float = 0.6,
    check_agreement_enabled: bool = True,
    check_prepositions_enabled: bool = True,
    check_numerals_enabled: bool = True,
    placeholder_patterns: list[str] | None = None,
    is_allowed_word: Callable[[str], bool] | None = None,
) -> list[MorphFinding]:
    findings: list[MorphFinding] = []
    if check_agreement_enabled:
        findings.extend(check_agreement(text, morph, min_confidence, placeholder_patterns, is_allowed_word))
    if check_prepositions_enabled:
        findings.extend(check_prepositions(text, morph, min_confidence, placeholder_patterns))
    if check_numerals_enabled:
        findings.extend(check_numerals(text, morph, min_confidence, placeholder_patterns, is_allowed_word))
    return findings
