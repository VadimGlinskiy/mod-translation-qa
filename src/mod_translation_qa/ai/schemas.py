from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AiIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    severity: Literal["error", "warning", "info"]
    fragment: str = Field(default="", max_length=1_200)
    suggestion: str | None = Field(default=None, max_length=1_200)
    explanation: str = Field(default="", max_length=1_200)
    evidence: list[str] = Field(min_length=1, max_length=8)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class AiReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_id: str = Field(min_length=1, max_length=256)
    verdict: Literal["ok", "suspect", "error"]
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    summary: str = Field(default="", max_length=2_000)
    issues: list[AiIssue] = Field(default_factory=list, max_length=10)
