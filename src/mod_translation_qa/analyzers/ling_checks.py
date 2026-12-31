"""Conservative, read-only linguistic mismatch checks complementing semantic.py (QA-LING).

Never auto-replaces text; emits structured hints only for unambiguous inversions.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

# --- QA-LING-01: Spatial / cardinal direction inversions ---
_SPATIAL_PAIRS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], str], ...] = (
    ("north_south", re.compile(r"\bnorth\b", re.I), re.compile(r"\bюжн|\bна юг|\bюг\b", re.I), "North -> юг"),
    ("south_north", re.compile(r"\bsouth\b", re.I), re.compile(r"\bсевер", re.I), "South -> север"),
    ("east_west", re.compile(r"\beast\b", re.I), re.compile(r"\bзапад", re.I), "East -> запад"),
    ("west_east", re.compile(r"\bwest\b", re.I), re.compile(r"\bвосточ|\bна восток|\bвосток\b", re.I), "West -> восток"),
    ("behind_front", re.compile(r"\bbehind\b", re.I), re.compile(r"\bперед\b", re.I), "behind -> перед"),
)


def check_spatial_mismatch(orig: str, trad: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    # Require the expected side NOT to appear in trad either, preventing false hits on two-direction phrases
    expected = {
        "north_south": re.compile(r"\bсевер", re.I),
        "south_north": re.compile(r"\bюжн|\bюг\b", re.I),
        "east_west": re.compile(r"\bвосточ|\bвосток\b", re.I),
        "west_east": re.compile(r"\bзапад", re.I),
        "behind_front": re.compile(r"\bза\b|\bпозади\b", re.I),
    }
    for code, en_re, ru_bad_re, msg in _SPATIAL_PAIRS:
        if en_re.search(orig) and ru_bad_re.search(trad) and not expected[code].search(trad):
            hits.append({"rule_id": f"spatial_{code}", "message": msg})
    return hits


# --- QA-LING-02: Temporal inversions ---
_TIME_PAIRS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str], str], ...] = (
    ("before_after", re.compile(r"\bbefore\b", re.I), re.compile(r"\bпосле\b", re.I), re.compile(r"\bдо\b|\bперед\b|\bпрежде\b", re.I), "before -> после"),
    ("yesterday_tomorrow", re.compile(r"\byesterday\b", re.I), re.compile(r"\bзавтра\b", re.I), re.compile(r"\bвчера\b", re.I), "yesterday -> завтра"),
    ("tomorrow_yesterday", re.compile(r"\btomorrow\b", re.I), re.compile(r"\bвчера\b", re.I), re.compile(r"\bзавтра\b", re.I), "tomorrow -> вчера"),
)


def check_time_mismatch(orig: str, trad: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    for code, en_re, ru_bad_re, ru_ok_re, msg in _TIME_PAIRS:
        if en_re.search(orig) and ru_bad_re.search(trad) and not ru_ok_re.search(trad):
            hits.append({"rule_id": f"time_{code}", "message": msg})
    return hits


# --- QA-LING-03: Kinship inversions (skips Brotherhood/Sisterhood) ---
_KIN_PAIRS: tuple[tuple[str, re.Pattern[str], re.Pattern[str], re.Pattern[str], str], ...] = (
    ("brother_sister", re.compile(r"\bbrother\b", re.I), re.compile(r"\bсестр", re.I), re.compile(r"\bбрат", re.I), "brother -> сестра"),
    ("sister_brother", re.compile(r"\bsister\b", re.I), re.compile(r"\bбрат", re.I), re.compile(r"\bсестр", re.I), "sister -> брат"),
    ("daughter_son", re.compile(r"\bdaughter\b", re.I), re.compile(r"\bсын", re.I), re.compile(r"\bдоч", re.I), "daughter -> сын"),
    ("son_daughter", re.compile(r"\bson\b", re.I), re.compile(r"\bдоч", re.I), re.compile(r"\bсын", re.I), "son -> дочь"),
)


def check_kinship_mismatch(orig: str, trad: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    for code, en_re, ru_bad_re, ru_ok_re, msg in _KIN_PAIRS:
        if en_re.search(orig) and ru_bad_re.search(trad) and not ru_ok_re.search(trad):
            hits.append({"rule_id": f"kinship_{code}", "message": msg})
    return hits


# --- QA-LING-04: Game stat inversion (damage vs damage resistance) ---
def check_stat_mismatch(orig: str, trad: str) -> list[dict[str, str]]:
    if re.search(r"\bincreases?\s+damage\b", orig, re.I) and not re.search(r"\bresist", orig, re.I):
        if re.search(r"сопротивлен\w*\s+урон", trad, re.I):
            return [{"rule_id": "stat_damage_vs_resist", "message": "damage -> сопротивление урону"}]
    return []


# --- QA-LING-05: Active actor/object swap hint (allows passive voice) ---
def check_actor_swap_hint(orig: str, trad: str) -> list[dict[str, str]]:
    if re.search(r"\bhe\s+killed\s+her\b", orig, re.I):
        if re.search(r"\bона\s+убила\s+его\b", trad, re.I) and not re.search(r"\bбыла\s+убита\b", trad, re.I):
            return [{"rule_id": "actor_swap", "message": "he killed her -> она убила его"}]
    return []


# --- QA-LING-06: NPC ty/vy register switch ---
_TY_RE = re.compile(r"\b(ты|тебя|тебе|тобой|твой|твоя|твоё|твое|твои)\b", re.I)
_VY_RE = re.compile(r"\b(вы|вас|вам|вами|ваш|ваша|ваше|ваши)\b", re.I)


def check_npc_register_switch(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_pair: dict[tuple[str, str], set[str]] = defaultdict(set)
    for ln in lines:
        sp = str(ln.get("speaker") or "").strip()
        ad = str(ln.get("addressee") or "").strip()
        if not sp:
            continue
        txt = str(ln.get("trad") or "")
        ty, vy = bool(_TY_RE.search(txt)), bool(_VY_RE.search(txt))
        if ty and not vy:
            by_pair[(sp, ad)].add("ty")
        elif vy and not ty:
            by_pair[(sp, ad)].add("vy")
    return [
        {"speaker": sp, "addressee": ad, "rule_id": "register_switch", "registers": sorted(regs)}
        for (sp, ad), regs in sorted(by_pair.items())
        if len(regs) > 1
    ]


# --- QA-LING-09: Project dictionary exceptions scoped to exact term ---
def apply_project_dict_exclusions(issues: list[dict[str, Any]], approved_words: set[str]) -> list[dict[str, Any]]:
    norm_approved = {w.strip().casefold() for w in approved_words if w.strip()}
    kept: list[dict[str, Any]] = []
    for iss in issues:
        if iss.get("analyzer") == "spelling":
            frag = str(iss.get("original_fragment") or "").strip().casefold()
            if frag in norm_approved:
                continue
        kept.append(iss)
    return kept
