"""Focused regression tests for Wave 1 P0 ModQA engine fixes (XSK-04..XSK-08)."""
from __future__ import annotations

import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.pipeline import Pipeline
from mod_translation_qa.core.services import LanguageToolService, _BoundedCache
from mod_translation_qa.profiles.loader import load_profile
from mod_translation_qa.services.editing import EditingService

_FIXTURE_MINI = Path(__file__).parent / "fixtures" / "mini_mod.xml"


def _copy_mini_xml(tmp_path: Path, name: str = "sample.xml") -> Path:
    dest = tmp_path / name
    shutil.copy2(_FIXTURE_MINI, dest)
    return dest


def test_xsk04_recheck_passes_context_kwarg(tmp_path: Path) -> None:
    xml = _copy_mini_xml(tmp_path, "sample.xml")
    svc = EditingService(xml, profile_id="skyrim")
    sentinel_ctx = object()
    svc.configure_recheck(analyzers={"technical"}, language_tool=False, context=sentinel_ctx)

    captured: dict = {}

    class FakeEngine:
        def check_file(self, path, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(issues=[], analyzer_status={"technical": "ok"}, analyzer_errors=[])

    svc._recheck_engine = FakeEngine()
    res = svc.recheck_record_detailed("0:INFO:NAM1:REC_000")
    assert res["verification_complete"] is True
    assert captured.get("context") is sentinel_ctx
    assert "project_context" not in captured


def test_xsk06_batch_char_cap_boundary_and_retry() -> None:
    class FakeTool:
        def __init__(self) -> None:
            self.calls: list[str] = []
            self.closed = False

        def check(self, text: str):
            self.calls.append(text)
            if "FAIL_BATCH" in text and "\u2063" in text:
                raise RuntimeError("transient batch payload error")
            # Emit a match on the first text extending past its boundary, plus a pure separator match.
            if text.startswith("AAAA"):
                return [
                    SimpleNamespace(
                        rule_id="BOUNDARY",
                        category="MISC",
                        message="crosses sep",
                        offset=2,
                        error_length=10,
                        replacements=[],
                    ),
                    SimpleNamespace(
                        rule_id="PURE_SEP",
                        category="MISC",
                        message="in separator",
                        offset=5,
                        error_length=2,
                        replacements=[],
                    ),
                ]
            return []

        def close(self) -> None:
            self.closed = True

    svc = LanguageToolService(enabled=True)
    fake = FakeTool()
    svc._tool = fake
    svc.status = "ok"

    # 1. Char cap splits into multiple requests
    texts = ["A" * 500 for _ in range(5)]
    svc.check_batch(texts, batch_size=80, max_chars=1200)
    assert len(fake.calls) >= 3

    # 2. Boundary match clipped to span, pure separator match skipped
    fake.calls.clear()
    res = svc.check_batch(["AAAA", "BBBB"], batch_size=10, max_chars=1000)
    assert len(res[0]) == 1
    assert res[0][0].rule_id == "BOUNDARY"
    assert res[0][0].offset == 2
    assert res[0][0].error_length == 2  # clipped to len("AAAA") - 2
    assert res[1] == []

    # 3. Single-batch error falls back to per-item checks without closing LT
    fake.calls.clear()
    res2 = svc.check_batch(["FAIL_BATCH_1", "OK_ITEM_2", "OK_ITEM_3"], batch_size=2, max_chars=1000)
    assert len(res2) == 3
    assert svc.status == "ok"
    assert not fake.closed
    assert svc._tool is fake


def test_xsk07_bounded_cache_lru_eviction() -> None:
    cache = _BoundedCache(limit=5)
    for i in range(6):
        cache.set(f"k{i}", i)
    assert cache.get("k0") is None
    for i in range(1, 6):
        assert cache.get(f"k{i}") == i

    # Accessing k1 makes it most-recently-used, so inserting k6 evicts k2 instead of k1.
    assert cache.get("k1") == 1
    cache.set("k6", 6)
    assert cache.get("k1") == 1
    assert cache.get("k2") is None
    assert cache.get("k6") == 6


def test_xsk08_cancel_sets_interrupted_and_skips_finalize(tmp_path: Path) -> None:
    xml = _copy_mini_xml(tmp_path, "cancel.xml")
    profile = load_profile("skyrim")
    cancel = threading.Event()
    finalize_called = False

    pipeline = Pipeline(
        profile,
        QaConfig(language_tool=False),
        analyzers={"technical"},
        progress=False,
        cancel_event=cancel,
    )
    tech = pipeline.analyzers["technical"]
    orig_analyze = tech.analyze
    orig_finalize = tech.finalize

    def cancel_on_first(record, ctx):
        cancel.set()
        return orig_analyze(record, ctx)

    def tracked_finalize(ctx):
        nonlocal finalize_called
        finalize_called = True
        return orig_finalize(ctx)

    tech.analyze = cancel_on_first
    tech.finalize = tracked_finalize

    result = pipeline.run(xml)
    assert pipeline.cancelled is True
    assert result.options["interrupted"] is True
    assert result.coverage["execution"] == "interrupted"
    assert finalize_called is False
