from __future__ import annotations

import pytest
from types import SimpleNamespace

from mod_translation_qa.autofix.engine import AutoFixEngine
from mod_translation_qa.core.exceptions import ConfigurationError


@pytest.mark.parametrize("mode", ["review", "ai", "all"])
def test_non_safe_write_requires_explicit_confirmation(mode: str) -> None:
    engine = AutoFixEngine(qa_engine=SimpleNamespace())  # type: ignore[arg-type]

    with pytest.raises(ConfigurationError, match="explicit confirmation"):
        engine.run("does-not-need-to-exist.xml", mode=mode)


def test_non_safe_preview_does_not_require_confirmation() -> None:
    called = []

    def no_issues(*args, **kwargs):
        called.append(True)
        raise RuntimeError("reached QA check")

    engine = AutoFixEngine(qa_engine=SimpleNamespace(check_file=no_issues))  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="reached QA check"):
        engine.run("does-not-need-to-exist.xml", mode="review", dry_run=True)

    assert called == [True]
