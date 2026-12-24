from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AiIssue(BaseModel):
    rule_id: str
    severity: Literal["error", "warning", "info"]
    fragment: str = ""
    suggestion: str | None = None
    explanation: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class AiReview(BaseModel):
    record_id: str
    verdict: Literal["ok", "suspect", "error"]
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    summary: str = ""
    issues: list[AiIssue] = Field(default_factory=list)
