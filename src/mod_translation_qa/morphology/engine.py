from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import pymorphy3

from mod_translation_qa.dictionaries.manager import DictionaryManager
from mod_translation_qa.parsers.text_normalizer import restore_case, tokenize_cyrillic

_CASE_MAP = {
    "nomn": "nomn",
    "gent": "gent",
    "gen1": "gent",
    "gen2": "gent",
    "datv": "datv",
    "accs": "accs",
    "acc2": "accs",
    "ablt": "ablt",
    "loct": "loct",
    "loc1": "loct",
    "loc2": "loct",
    "voct": "nomn",
}
_GENDER_MAP = {"masc": "masc", "femn": "femn", "neut": "neut", "ms-f": "masc"}


@dataclass(frozen=True, slots=True)
class MorphInfo:
    word: str
    normal_form: str
    pos: str
    case: str | None
    gender: str | None
    number: str | None
    animacy: str | None
    score: float
    source: str = "pymorphy3"

    @property
    def is_known(self) -> bool:
        return self.pos != "UNKN"


class MorphEngine:
    def __init__(self, dictionaries: DictionaryManager) -> None:
        self.dictionaries = dictionaries
        self._morph = None
        self._cache: dict[str, tuple[MorphInfo, ...]] = {}

    def _ensure_morph(self):
        if self._morph is None:
            self._morph = pymorphy3.MorphAnalyzer()
        return self._morph

    def parse(self, token: str) -> tuple[MorphInfo, ...]:
        key = token.casefold()
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        names = self.dictionaries.name_infos(token)
        if names:
            result = tuple(
                MorphInfo(
                    word=token,
                    normal_form=entry.canonical.casefold(),
                    pos="NOUN",
                    case=case,
                    gender=entry.gender or None,
                    number="sing",
                    animacy=entry.animacy or None,
                    score=1.0,
                    source="profile:name",
                )
                for entry, case in names
            )
        else:
            parsed = []
            for p in self._ensure_morph().parse(token):
                tag = p.tag
                case = _CASE_MAP.get(str(tag.case)) if tag.case else None
                pos = str(tag.POS) if tag.POS else "UNKN"
                parsed.append(
                    MorphInfo(
                        word=token,
                        normal_form=p.normal_form,
                        pos=pos,
                        case=case,
                        gender=_GENDER_MAP.get(str(tag.gender)) if tag.gender else None,
                        number=str(tag.number) if tag.number else None,
                        animacy=str(tag.animacy) if tag.animacy else None,
                        score=float(p.score),
                    )
                )
            result = tuple(sorted(parsed, key=lambda x: x.score, reverse=True))
        self._cache[key] = result
        return result

    def best(self, token: str) -> MorphInfo | None:
        infos = self.parse(token)
        named = [info for info in infos if info.source == "profile:name"]
        if named and len({info.normal_form for info in named}) > 1:
            return None
        return infos[0] if infos else None

    def best_of_pos(self, token: str, pos: set[str]) -> MorphInfo | None:
        for info in self.parse(token):
            if info.pos in pos:
                return info
        return None

    def inflect(self, token: str, grammemes: set[str]) -> str | None:
        names = self.dictionaries.name_infos(token)
        if names:
            wanted_case = next((g for g in ("nomn", "gent", "datv", "accs", "ablt", "loct") if g in grammemes), None)
            outputs = []
            for entry, _case in names:
                if entry.indeclinable:
                    outputs.append(token)
                elif wanted_case and wanted_case in entry.forms:
                    outputs.append(restore_case(token, entry.forms[wanted_case]))
                else:
                    return None
            return outputs[0] if outputs and len(set(outputs)) == 1 else None
        parsed = self._morph.parse(token)
        for p in parsed:
            try:
                word = p.inflect(grammemes)
            except ValueError:
                continue
            if word is not None:
                return restore_case(token, word.word)
        return None

    def lemmas(self, text: str) -> list[str]:
        result = []
        for token in tokenize_cyrillic(text):
            best = self.best(token.text)
            if best is not None and best.is_known:
                result.append(best.normal_form.casefold())
            else:
                result.append(token.text.casefold())
        return result


@lru_cache(maxsize=4096)
def _cached_parse(morph: MorphEngine, token: str) -> tuple[MorphInfo, ...]:
    return morph.parse(token)
