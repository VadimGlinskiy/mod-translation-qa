from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone

from mod_translation_qa.ai.schemas import AiReview


def review_cache_key(
    system_prompt: str,
    user_prompt: str,
    *,
    provider: str,
    model: str,
    base_url: str,
    selected_issue_ids: list[str] | None = None,
    params: dict | None = None,
) -> str:
    """Versioned cache key (ai-review-v2, QA14) bound to exact prepared messages, model, selection, and params."""
    payload = json.dumps(
        [
            "ai-review-v2",
            provider,
            model,
            base_url.rstrip("/"),
            sorted(selected_issue_ids or []),
            params or {},
            system_prompt,
            user_prompt,
        ],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AiReviewCacheRepository:
    """Stores validated answers only; the outbound prompt and source text are not persisted."""

    def __init__(self, connection: sqlite3.Connection, *, limit: int = 5_000) -> None:
        self.connection = connection
        self.limit = max(1, limit)

    def get(self, cache_key: str) -> AiReview | None:
        row = self.connection.execute(
            "SELECT review_json FROM ai_review_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if row is None:
            return None
        try:
            return AiReview.model_validate_json(row["review_json"])
        except (ValueError, TypeError):
            self.connection.execute("DELETE FROM ai_review_cache WHERE cache_key = ?", (cache_key,))
            self.connection.commit()
            return None

    def save(self, cache_key: str, review: AiReview, *, provider: str, model: str) -> None:
        self.connection.execute(
            """
            INSERT INTO ai_review_cache(cache_key, provider, model, review_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                provider = excluded.provider,
                model = excluded.model,
                review_json = excluded.review_json,
                created_at = excluded.created_at
            """,
            (
                cache_key,
                provider,
                model,
                review.model_dump_json(),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self.connection.execute(
            """
            DELETE FROM ai_review_cache
            WHERE cache_key NOT IN (
                SELECT cache_key FROM ai_review_cache ORDER BY created_at DESC LIMIT ?
            )
            """,
            (self.limit,),
        )
        self.connection.commit()
