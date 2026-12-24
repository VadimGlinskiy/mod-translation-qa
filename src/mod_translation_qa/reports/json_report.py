from __future__ import annotations

from pathlib import Path

from mod_translation_qa.core.models import QaRunResult


def render_json(result: QaRunResult) -> str:
    return result.model_dump_json(indent=2)


def write_json_report(result: QaRunResult, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_json(result), encoding="utf-8")
    return target
