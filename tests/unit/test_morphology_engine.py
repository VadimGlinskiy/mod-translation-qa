from __future__ import annotations

from mod_translation_qa.morphology.engine import MorphEngine


def test_pymorphy_dictionary_loads_only_on_first_uncached_parse(monkeypatch, dictionaries) -> None:
    calls = []

    class _MorphAnalyzer:
        def __init__(self) -> None:
            calls.append("created")

        def parse(self, token: str):
            calls.append(token)
            return []

    monkeypatch.setattr("mod_translation_qa.morphology.engine.pymorphy3.MorphAnalyzer", _MorphAnalyzer)
    engine = MorphEngine(dictionaries)

    assert calls == []
    assert engine.parse("словечко") == ()
    assert engine.parse("словечко") == ()
    assert calls == ["created", "словечко"]
