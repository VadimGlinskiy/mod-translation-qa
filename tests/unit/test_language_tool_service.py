from __future__ import annotations

import sys
from types import SimpleNamespace

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.services import LanguageToolService


def test_language_tool_is_disabled_by_default() -> None:
    assert QaConfig().language_tool is False


def test_language_tool_starts_lazily_and_caches_results(monkeypatch) -> None:
    created: list[str] = []

    class FakeTool:
        def __init__(self, language: str) -> None:
            created.append(language)
            self.check_calls = 0

        def check(self, text: str):
            self.check_calls += 1
            return [
                SimpleNamespace(
                    rule_id="TEST_RULE",
                    category="GRAMMAR",
                    message="Test match",
                    offset=0,
                    error_length=4,
                    replacements=["good"],
                )
            ]

        def close(self) -> None:
            pass

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=FakeTool))
    service = LanguageToolService(language="ru-RU")

    first = service.check("This text is checked.")
    second = service.check("This text is checked.")

    assert created == ["ru-RU"]
    assert len(first) == len(second) == 1
    assert first[0].rule_id == "TEST_RULE"
    assert first[0].replacements == ("good",)
    assert service.status == "ok"


def test_missing_local_server_is_unavailable_without_retrying(monkeypatch) -> None:
    attempts: list[str] = []

    class UnavailableTool:
        def __init__(self, language: str) -> None:
            self._start_server_on_free_port()

        def _start_local_server(self) -> None:
            attempts.append("start")
            raise OSError("local server not found")

        def _terminate_server(self) -> None:
            pass

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=UnavailableTool))
    service = LanguageToolService()

    assert service.check("Text.") == []
    assert service.check("Another text.") == []
    assert service.status == "unavailable"
    assert "local server not found" in service.error
    assert attempts == ["start"]


def test_server_failure_during_check_becomes_unavailable(monkeypatch) -> None:
    tool = []

    class BrokenTool:
        def __init__(self, language: str) -> None:
            self.check_calls = 0
            self.close_calls = 0
            tool.append(self)

        def check(self, text: str):
            self.check_calls += 1
            raise OSError("local connection lost")

        def close(self) -> None:
            self.close_calls += 1

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=BrokenTool))
    service = LanguageToolService()

    assert service.check("Text.") == []
    assert service.check("Text again.") == []
    assert service.status == "unavailable"
    assert "local connection lost" in service.error
    assert tool[0].check_calls == 1
    assert tool[0].close_calls == 1


def test_disabled_language_tool_does_not_create_client(monkeypatch) -> None:
    def should_not_start(language: str) -> None:
        raise AssertionError("disabled LanguageTool must not be constructed")

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=should_not_start))
    service = LanguageToolService(enabled=False)

    assert service.available is False
    assert service.check("Text.") == []
    assert service.status == "disabled"
