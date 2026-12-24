from __future__ import annotations

import json

from mod_translation_qa.ai.base import AiProvider
from mod_translation_qa.ai.prompts import build_review_prompt
from mod_translation_qa.ai.schemas import AiReview
from mod_translation_qa.core.models import EetRecord, Issue
from mod_translation_qa.profiles.base import Profile


class AiReviewer:
    """Optional reviewer. It proposes issues; it never rewrites source files."""

    def __init__(self, provider: AiProvider) -> None:
        self.provider = provider

    def review(self, record: EetRecord, issues: list[Issue], profile: Profile) -> AiReview:
        prompt = build_review_prompt(record, issues, profile)
        raw = self.provider.complete(prompt).strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            if raw.startswith("json"):
                raw = raw[4:]
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"AI reviewer returned invalid JSON: {exc}") from exc
        data.setdefault("record_id", record.record_id)
        return AiReview.model_validate(data)
