"""Worker JSON Lines protocol constants and serialization helpers (AUD-17)."""
from __future__ import annotations

import json
from typing import Any

PROTOCOL_VERSION = "1.0"
MAX_LINE_BYTES = 8 * 1024 * 1024  # 8 MiB
ISSUE_BATCH_SIZE = 100


def format_jsonl(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"


def error_response(request_id: str | None, code: str, message: str) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "ok": False,
        "error": {"code": code, "message": message},
    }


def ok_response(request_id: str | None, result: dict[str, Any]) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "ok": True,
        "result": result,
    }
