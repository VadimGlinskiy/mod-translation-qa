from __future__ import annotations

import json

from mod_translation_qa.ai.base import AiProvider
from mod_translation_qa.ai.prompts import build_review_request
from mod_translation_qa.ai.schemas import AiReview
from mod_translation_qa.core.models import EetRecord, Issue
from mod_translation_qa.profiles.base import Profile


class AiReviewer:
    """Optional reviewer. It proposes issues; it never rewrites source files."""

    def __init__(self, provider: AiProvider) -> None:
        self.provider = provider

    def request(
        self,
        record: EetRecord,
        issues: list[Issue],
        profile: Profile,
        project_context=None,
        *,
        max_record_chars: int = 4_000,
        max_prompt_chars: int = 14_000,
    ) -> tuple[str, str]:
        return build_review_request(
            record,
            issues,
            profile,
            project_context,
            max_record_chars=max_record_chars,
            max_prompt_chars=max_prompt_chars,
        )

    def review(
        self,
        record: EetRecord,
        issues: list[Issue],
        profile: Profile,
        project_context=None,
        *,
        max_record_chars: int = 4_000,
        max_prompt_chars: int = 14_000,
    ) -> AiReview:
        system_prompt, user_prompt = self.request(
            record,
            issues,
            profile,
            project_context,
            max_record_chars=max_record_chars,
            max_prompt_chars=max_prompt_chars,
        )
        raw = self.provider.complete(system_prompt, user_prompt).strip()
        if raw.startswith("```"):
            lines = raw.splitlines()
            if lines and lines[0].strip().casefold() in {"```", "```json"}:
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            raw = "\n".join(lines).strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"AI reviewer returned invalid JSON: {exc}") from exc
        review = AiReview.model_validate(data)
        if review.record_id != record.record_id:
            raise ValueError("AI reviewer response record_id does not match the reviewed record")
        allowed_evidence = {"ORIGINAL", "TRADUIT", "COMMENTAIRE"}
        allowed_evidence.update(
            reference
            for issue in issues
            for reference in (issue.evidence + [f"{issue.analyzer}/{issue.rule_id}"])
        )
        if project_context:
            allowed_evidence.update(item.file_name for item in project_context.files)
            allowed_evidence.update(fact.origin for fact in project_context.plot_facts if fact.origin)
            allowed_evidence.update(term.origin for term in project_context.glossary if term.origin)
        for issue in review.issues:
            if issue.fragment and issue.fragment not in record.translation:
                raise ValueError("AI reviewer fragment is not an exact part of the reviewed translation")
            unknown = set(issue.evidence) - allowed_evidence
            if unknown:
                raise ValueError(f"AI reviewer cited unknown evidence labels: {sorted(unknown)}")
        return review
