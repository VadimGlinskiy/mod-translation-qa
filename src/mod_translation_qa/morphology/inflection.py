from __future__ import annotations

from mod_translation_qa.morphology.engine import MorphInfo

CASE_GRAMMEMES = {
    "nomn": "nomn",
    "gent": "gent",
    "datv": "datv",
    "accs": "accs",
    "ablt": "ablt",
    "loct": "loct",
}


def adjective_grammemes(noun: MorphInfo) -> set[str]:
    result: set[str] = set()
    if noun.case:
        result.add(noun.case)
    if noun.number:
        result.add(noun.number)
    if noun.gender and noun.number != "plur":
        result.add(noun.gender)
    if noun.animacy and noun.case == "accs":
        result.add(noun.animacy)
    return result


def numeral_noun_grammemes(value: int) -> tuple[str, set[str]]:
    """Return (explanation, required noun grammemes) for a cardinal numeral."""
    last_two = abs(value) % 100
    last = abs(value) % 10
    if 11 <= last_two <= 14:
        return "many", {"gent", "plur"}
    if last == 1:
        return "one", {"nomn", "sing"}
    if 2 <= last <= 4:
        return "few", {"gent", "sing"}
    return "many", {"gent", "plur"}
