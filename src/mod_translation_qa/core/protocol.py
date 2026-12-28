"""Unified agent JSON protocol helpers aligned with Translation Core v2.0.0 (QA-B06)."""
from __future__ import annotations

from enum import StrEnum
from typing import Any

from mod_translation_qa.core.models import Issue, classify_issue_disposition

PROTOCOL_VERSION = 2


class QaErrorCode(StrEnum):
    NONE = "OK"
    INPUT_NOT_FOUND = "INPUT_NOT_FOUND"
    PROTECTED_PATH = "PROTECTED_PATH"
    INVALID_EXPORT = "INVALID_EXPORT"
    STALE_PATCH = "STALE_PATCH"
    STALE_BATCH = "STALE_BATCH"
    PROFILE_ERROR = "PROFILE_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


def build_agent_envelope(
    *,
    ok: bool,
    command: str,
    next_action: str = "done",
    error_code: QaErrorCode = QaErrorCode.NONE,
    message: str = "",
    issues: list[Issue] | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a protocol_version=2 response separating confirmed errors from review items."""
    confirmed: list[dict[str, Any]] = []
    needs_review: list[dict[str, Any]] = []
    for issue in issues or ():
        disp = classify_issue_disposition(issue)
        entry = {
            "issue_id": issue.issue_id,
            "record_id": issue.record_id,
            "analyzer": issue.analyzer,
            "rule_id": issue.rule_id,
            "message": issue.message,
            **disp,
        }
        if disp["review_status"] == "confirmed":
            confirmed.append(entry)
        else:
            needs_review.append(entry)
    return {
        "protocol_version": PROTOCOL_VERSION,
        "ok": ok,
        "command": command,
        "error_code": str(error_code),
        "message": message,
        "next_action": next_action,
        "confirmed_errors": confirmed,
        "needs_review": needs_review,
        "data": data or {},
    }
