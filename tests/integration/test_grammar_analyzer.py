from __future__ import annotations

import sys
from types import SimpleNamespace

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.pipeline import Pipeline


def _record(form_id: str, translation: str) -> str:
    return f"""  <ESP>
    <GRUP>INFO</GRUP>
    <ID>{form_id}</ID>
    <EDID>grammar_{form_id}</EDID>
    <CHAMP>NAME</CHAMP>
    <ORIGINAL>Test sentence.</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>"""


def test_grammar_analyzer_reports_errors_and_accepts_russian_variants(monkeypatch, profile, tmp_path) -> None:
    class FakeTool:
        def __init__(self, language: str) -> None:
            pass

        def check(self, text: str):
            matches = []
            normalized = text.strip(" .?!")
            if normalized == "Девочка пришёл домой":
                matches.append(
                    SimpleNamespace(
                        rule_id="SoglasovanieNN_Verb",
                        category="GRAMMAR",
                        message="Нарушено согласование подлежащего и сказуемого",
                        offset=0,
                        error_length=len(text),
                        replacements=["Девочка пришла домой."],
                    )
                )
            elif normalized == "Привет как дела":
                matches.append(
                    SimpleNamespace(
                        rule_id="POZHALUJSTA",
                        category="PUNCTUATION",
                        message="Отделите приветствие запятой",
                        offset=text.index("как"),
                        error_length=3,
                        replacements=[", как"],
                    )
                )
            elif normalized == "Привет, как дела":
                matches.append(
                    SimpleNamespace(
                        rule_id="Comma_before_kak",
                        category="PUNCTUATION",
                        message="Проверьте запятую перед как",
                        offset=text.index("как"),
                        error_length=3,
                        replacements=["как"],
                    )
                )
            return matches

        def close(self) -> None:
            pass

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=FakeTool))
    source = tmp_path / "grammar.xml"
    source.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n'
        + "\n".join(
            (
                _record("0001", "Девочка пришёл домой."),
                _record("0002", "Девочка пришла домой."),
                _record("0003", "Привет как дела?"),
                _record("0004", "Привет, как дела?"),
            )
        )
        + "\n</DocumentElement>\n",
        encoding="utf-8",
    )
    result = Pipeline(
        profile.model_copy(deep=True),
        QaConfig(language_tool=True, progress_every=0),
        analyzers={"grammar"},
        progress=False,
    ).run(source)

    assert {(issue.record_id, issue.rule_id) for issue in result.issues} == {
        ("INFO:0001:grammar_0001:NAME:-1", "lt_soglasovanienn_verb"),
        ("INFO:0003:grammar_0003:NAME:-1", "lt_pozhalujsta"),
    }
