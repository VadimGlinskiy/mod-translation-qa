"""Tests for LanguageTool batching and worker record cache / parallel config."""
from __future__ import annotations

import sys
from types import SimpleNamespace

from mod_translation_qa.core.services import LanguageToolService


def test_language_tool_check_batch_uses_single_request_and_maps_offsets(monkeypatch) -> None:
    calls: list[str] = []

    class FakeTool:
        def __init__(self, language: str) -> None:
            pass

        def check(self, text: str):
            calls.append(text)
            # Flag every occurrence of "bad"
            out = []
            idx = 0
            while True:
                pos = text.find("bad", idx)
                if pos == -1:
                    break
                out.append(
                    SimpleNamespace(
                        rule_id="BAD_WORD",
                        category="GRAMMAR",
                        message="Found bad",
                        offset=pos,
                        error_length=3,
                        replacements=["good"],
                    )
                )
                idx = pos + 3
            return out

        def close(self) -> None:
            pass

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=FakeTool))
    svc = LanguageToolService(language="ru-RU")

    texts = ["First bad line.", "Clean line.", "Another bad one."]
    res = svc.check_batch(texts, batch_size=50)
    assert len(calls) == 1  # ONE HTTP call instead of 3!
    assert len(res[0]) == 1 and res[0][0].offset == 6
    assert res[1] == []
    assert len(res[2]) == 1 and res[2][0].offset == 8

    # Second call must hit cache (still 1 call total!)
    res2 = svc.check_batch(texts, batch_size=50)
    assert len(calls) == 1
    assert len(res2[0]) == 1 and len(res2[2]) == 1


def test_pipeline_prewarms_language_tool_in_batches(tmp_path, monkeypatch) -> None:
    from mod_translation_qa.config import QaConfig
    from mod_translation_qa.core.engine import QAEngine

    xml = tmp_path / "lt_batch.xml"
    rows = []
    for i in range(1, 25):
        body = f"Строка {i} bad текст." if i % 10 == 0 else f"Чистая строка номер {i}."
        rows.append(
            f'  <ESP><GRUP>INFO</GRUP><ID>{i:08X}</ID><EDID>R{i}</EDID><CHAMP>NAM1</CHAMP>'
            f'<INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Line {i}</ORIGINAL><TRADUIT>{body}</TRADUIT></ESP>'
        )
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n' + "\n".join(rows) + "\n</DocumentElement>\n",
        encoding="utf-8",
    )

    calls: list[str] = []

    class FakeTool:
        def __init__(self, language: str) -> None:
            pass

        def check(self, text: str):
            calls.append(text)
            out = []
            idx = 0
            while True:
                pos = text.find("bad", idx)
                if pos == -1:
                    break
                out.append(
                    SimpleNamespace(
                        rule_id="BAD_WORD",
                        category="GRAMMAR",
                        message="Found bad",
                        offset=pos,
                        error_length=3,
                        replacements=["good"],
                    )
                )
                idx = pos + 3
            return out

        def close(self) -> None:
            pass

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=FakeTool))
    eng = QAEngine("skyrim", QaConfig(language_tool=True))
    res = eng.check_file(xml, analyzers={"grammar"}, only_translated=False, progress=False)
    assert len(calls) == 1  # ALL 3 records checked in ONE single batched request!
    assert len(res.issues) == 2

