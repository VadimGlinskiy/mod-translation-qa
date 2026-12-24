from __future__ import annotations

import sys
from types import SimpleNamespace

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.models import RecordFilter
from mod_translation_qa.core.pipeline import Pipeline


def test_missing_language_tool_does_not_stop_other_analyzers(monkeypatch, profile, mini_eet) -> None:
    attempts: list[str] = []

    class UnavailableTool:
        def __init__(self, language: str) -> None:
            attempts.append(language)
            raise OSError("Java local server cannot start")

    monkeypatch.setitem(sys.modules, "language_tool_python", SimpleNamespace(LanguageTool=UnavailableTool))
    pipeline = Pipeline(
        profile.model_copy(deep=True),
        QaConfig(language_tool=True, progress_every=0),
        analyzers={"technical", "grammar", "spelling"},
        record_filter=RecordFilter(only_translated=False),
        progress=False,
    )

    result = pipeline.run(mini_eet)

    assert result.analyzer_status["grammar"] == "unavailable"
    assert result.analyzer_status["spelling"] == "unavailable"
    assert result.analyzer_status["technical"] == "ok"
    assert result.analyzer_errors == []
    assert result.issues
    assert attempts == ["ru-RU"]
