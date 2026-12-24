from __future__ import annotations

import sqlite3
import threading
import time

import pytest
from pydantic import ValidationError

from mod_translation_qa.analyzers.base import BaseAnalyzer, make_issue
from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.core import pipeline as pipeline_module
from mod_translation_qa.core.models import IssueCategory, Severity
from mod_translation_qa.core.pipeline import Pipeline
from mod_translation_qa.profiles.base import AnalyzerConfig


def _write_xml(path) -> None:
    path.write_text(
        "<DocumentElement><ESP><GRUP>INFO</GRUP><ID>0001</ID><EDID>parallel</EDID>"
        "<CHAMP>NAME</CHAMP><ORIGINAL>Hello.</ORIGINAL><TRADUIT>Привет.</TRADUIT>"
        "<INDEX>-1</INDEX><STATUS>50</STATUS></ESP></DocumentElement>",
        encoding="utf-8",
    )


def test_analyzer_worker_limit_is_bounded_and_configurable(monkeypatch) -> None:
    with pytest.raises(ValidationError):
        QaConfig(analyzer_workers=5)

    monkeypatch.setenv("QA_ANALYZER_WORKERS", "3")
    assert QaConfig.from_env().analyzer_workers == 3

    monkeypatch.setenv("QA_ANALYZER_WORKERS", "many")
    with pytest.raises(ValueError, match="QA_ANALYZER_WORKERS"):
        QaConfig.from_env()


def test_independent_analyzers_run_in_parallel_and_keep_report_order(tmp_path, monkeypatch, profile) -> None:
    source = tmp_path / "parallel.xml"
    _write_xml(source)
    lock = threading.Lock()
    active = 0
    maximum_active = 0

    class _ParallelAnalyzer(BaseAnalyzer):
        thread_safe = True

        def __init__(self, name: str) -> None:
            super().__init__(AnalyzerConfig(enabled=True))
            self.name = name

        def analyze(self, record, context):
            nonlocal active, maximum_active
            with lock:
                active += 1
                maximum_active = max(maximum_active, active)
            try:
                time.sleep(0.03)
                yield make_issue(
                    record,
                    analyzer=self.name,
                    rule_id=self.name,
                    severity=Severity.INFO,
                    category=IssueCategory.TECHNICAL,
                    message=self.name,
                )
            finally:
                with lock:
                    active -= 1

    analyzers = {name: _ParallelAnalyzer(name) for name in ("first", "second")}
    monkeypatch.setattr(pipeline_module, "build_analyzers", lambda profile, selected: analyzers)

    result = Pipeline(
        profile,
        QaConfig(language_tool=False, analyzer_workers=2, progress_every=0),
        analyzers={"first", "second"},
        progress=False,
        project_context=ProjectContext(),
    ).run(source)

    assert maximum_active == 2
    assert [issue.rule_id for issue in result.issues] == ["first", "second"]
    assert result.options["analyzer_workers"] == 2


@pytest.mark.parametrize("interrupt_in", ["analyze", "finalize"])
def test_pipeline_closes_services_and_database_on_keyboard_interrupt(
    tmp_path, monkeypatch, profile, interrupt_in: str
) -> None:
    source = tmp_path / "interrupt.xml"
    _write_xml(source)
    database = tmp_path / "qa.sqlite"
    services = type(
        "_ServicesSpy",
        (),
        {
            "closed": False,
            "status": lambda self: {"language_tool": "disabled", "hunspell": "disabled"},
            "close": lambda self: setattr(self, "closed", True),
        },
    )()

    class _TrackedConnection(sqlite3.Connection):
        closed = False

        def close(self) -> None:
            self.closed = True
            super().close()

    connection = sqlite3.connect(database, factory=_TrackedConnection)
    pipeline_module.init_db(database)
    monkeypatch.setattr(pipeline_module, "open_db", lambda path: connection)
    monkeypatch.setattr(pipeline_module, "Services", lambda config: services)

    class _InterruptingAnalyzer(BaseAnalyzer):
        name = "interrupting"

        def analyze(self, record, context):
            if interrupt_in == "analyze":
                raise KeyboardInterrupt
            return ()

        def finalize(self, context):
            if interrupt_in == "finalize":
                raise KeyboardInterrupt
            return ()

    monkeypatch.setattr(
        pipeline_module,
        "build_analyzers",
        lambda profile, selected: {"interrupting": _InterruptingAnalyzer()},
    )

    result = Pipeline(
        profile,
        QaConfig(language_tool=False, db_path=database, progress_every=0),
        analyzers={"interrupting"},
        progress=False,
        project_context=ProjectContext(),
    ).run(source)

    assert result.options["interrupted"] is True
    assert services.closed is True
    assert connection.closed is True
