"""Engine metadata, catalog, and XML preflight handlers (AUD-17)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mod_translation_qa import __version__
from mod_translation_qa.profiles.loader import list_profiles
from mod_translation_qa.services import ServiceError
from mod_translation_qa.worker.protocol import MAX_LINE_BYTES, PROTOCOL_VERSION


def engine_info(params: dict[str, Any], methods: list[str]) -> dict[str, Any]:
    requested = params.get("protocol_version")
    if requested is not None and str(requested) != PROTOCOL_VERSION:
        raise ServiceError(
            "bad_request",
            f"protocol mismatch: client={requested}, worker={PROTOCOL_VERSION}",
        )
    return {
        "protocol_version": PROTOCOL_VERSION,
        "engine_version": __version__,
        "methods": sorted(methods),
        "max_line_bytes": MAX_LINE_BYTES,
        "capabilities": {
            "streaming_issues": True,
            "pause_resume": True,
            "cancel": True,
            "per_record_undo": True,
            "safe_bulk_replace": True,
        },
    }


def engine_health(*, project_open: bool, has_result: bool, run_id: str) -> dict[str, Any]:
    return {
        "status": "ok",
        "project_open": project_open,
        "has_result": has_result,
        "run_id": run_id,
    }


def profiles_list() -> dict[str, Any]:
    return {"profiles": [str(p) for p in list_profiles()]}


def analyzers_list() -> dict[str, Any]:
    from mod_translation_qa.services.catalog import get_analyzers_catalog

    return get_analyzers_catalog()


def rules_catalog() -> dict[str, Any]:
    catalog_path = Path(__file__).resolve().parent.parent.parent / "resources" / "rules" / "common.ru.json"
    if not catalog_path.is_file():
        return {"rules": {}}
    try:
        data = json.loads(catalog_path.read_text(encoding="utf-8"))
        return {"rules": data if isinstance(data, dict) else {}}
    except (OSError, json.JSONDecodeError):
        return {"rules": {}}


def project_inspect(params: dict[str, Any]) -> dict[str, Any]:
    raw_xml = str(params.get("xml_path") or "")
    if not raw_xml:
        raise ServiceError("bad_request", "xml_path is required")
    from mod_translation_qa.services.preflight import inspect_xml

    return inspect_xml(raw_xml)
