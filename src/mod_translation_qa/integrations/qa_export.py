"""Read-only versioned QA export contract (QA-A01) for Bethesda Translation Core v2.0.0.

Reads `exports/qa/` bundles without ever writing to the translator's `project.sqlite`:
  - manifest.json
  - records.jsonl
  - terminology.jsonl
  - decisions.jsonl
  - context.jsonl
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUPPORTED_EXPORT_SCHEMA_MAJOR = 1


class QaExportError(ValueError):
    """Raised when an exports/qa bundle is missing required fields or malformed."""


@dataclass(slots=True)
class QaExportManifest:
    schema_version: str
    game: str
    project_id: str
    source_revision: str = ""
    translation_revision: str = ""
    glossary_revision: str = ""
    scope: str = "full"
    encoding: str = "utf-8"
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QaExportManifest:
        if not isinstance(data, dict):
            raise QaExportError("manifest.json must be a JSON object")
        schema = str(data.get("schema_version") or "").strip()
        if not schema:
            raise QaExportError("manifest.json missing required 'schema_version'")
        major_str = schema.split(".", 1)[0]
        if major_str.isdigit() and int(major_str) > SUPPORTED_EXPORT_SCHEMA_MAJOR:
            raise QaExportError(
                f"Unsupported exports/qa schema_version {schema!r} (max major {SUPPORTED_EXPORT_SCHEMA_MAJOR})"
            )
        game = str(data.get("game") or "").strip()
        project_id = str(data.get("project_id") or "").strip()
        if not game or not project_id:
            raise QaExportError("manifest.json requires 'game' and 'project_id'")
        known = {
            "schema_version",
            "game",
            "project_id",
            "source_revision",
            "translation_revision",
            "glossary_revision",
            "scope",
            "encoding",
        }
        return cls(
            schema_version=schema,
            game=game,
            project_id=project_id,
            source_revision=str(data.get("source_revision") or ""),
            translation_revision=str(data.get("translation_revision") or ""),
            glossary_revision=str(data.get("glossary_revision") or ""),
            scope=str(data.get("scope") or "full"),
            encoding=str(data.get("encoding") or "utf-8"),
            extra={k: v for k, v in data.items() if k not in known},
        )


@dataclass(slots=True)
class QaExportBundle:
    root: Path
    manifest: QaExportManifest
    records: list[dict[str, Any]]
    terminology: list[dict[str, Any]]
    decisions: list[dict[str, Any]]
    context: list[dict[str, Any]]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise QaExportError(f"Invalid JSONL in {path.name}:{lineno}: {exc}") from exc
        if not isinstance(obj, dict):
            raise QaExportError(f"Expected JSON object in {path.name}:{lineno}")
        rows.append(obj)
    return rows


def find_qa_export_dir(work_or_export_dir: str | Path) -> Path | None:
    """Return the exports/qa directory if present under a translator work root or directly."""
    p = Path(work_or_export_dir)
    if (p / "manifest.json").is_file() and (p / "records.jsonl").is_file():
        return p.resolve()
    nested = p / "exports" / "qa"
    if (nested / "manifest.json").is_file() and (nested / "records.jsonl").is_file():
        return nested.resolve()
    return None


def load_qa_export(work_or_export_dir: str | Path) -> QaExportBundle:
    """Load and validate a read-only exports/qa bundle."""
    export_dir = find_qa_export_dir(work_or_export_dir)
    if export_dir is None:
        raise QaExportError(f"No exports/qa bundle found at {work_or_export_dir}")
    manifest_raw = json.loads((export_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest = QaExportManifest.from_dict(manifest_raw)
    records = _read_jsonl(export_dir / "records.jsonl")
    terminology = _read_jsonl(export_dir / "terminology.jsonl")
    decisions = _read_jsonl(export_dir / "decisions.jsonl")
    context = _read_jsonl(export_dir / "context.jsonl")
    return QaExportBundle(
        root=export_dir,
        manifest=manifest,
        records=records,
        terminology=terminology,
        decisions=decisions,
        context=context,
    )
