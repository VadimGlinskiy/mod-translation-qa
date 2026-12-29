from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_MAX_FILE_BYTES = 512 * 1024 * 1024
DEFAULT_MAX_FIELD_CHARS = 5_000_000


class QaConfig(BaseModel):
    hunspell_dict: Path | None = None
    language_tool: bool = False
    language_tool_language: str = "ru-RU"
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_field_chars: int = DEFAULT_MAX_FIELD_CHARS
    analyzer_workers: int = Field(default=1, ge=1, le=4)
    db_path: Path | None = None
    chunk_patterns: list[str] = Field(default_factory=list)
    backup_dir: Path | None = None
    journal_dir: Path | None = None
    min_confidence: float = 0.5
    ai_enabled: bool = False
    ai_provider: str = ""
    ai_model: str = ""
    ai_base_url: str = ""
    ai_api_key_env: str = "QA_AI_API_KEY"
    ai_allow_external: bool = False
    ai_max_record_chars: int = Field(default=4_000, ge=128, le=100_000)
    ai_max_prompt_chars: int = Field(default=14_000, ge=2_048, le=64_000)
    ai_cache_limit: int = Field(default=5_000, ge=1, le=100_000)
    progress_every: int = 5000
    extra: dict[str, str] = Field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "QaConfig":
        data: dict[str, object] = {}
        if value := os.environ.get("QA_HUNSPELL_DICT"):
            data["hunspell_dict"] = Path(value)
        if value := os.environ.get("QA_DB_PATH"):
            data["db_path"] = Path(value)
        if value := os.environ.get("QA_BACKUP_DIR"):
            data["backup_dir"] = Path(value)
        if os.environ.get("QA_DISABLE_LANGUAGE_TOOL") == "1":
            data["language_tool"] = False
        if value := os.environ.get("QA_ANALYZER_WORKERS"):
            try:
                data["analyzer_workers"] = int(value)
            except ValueError as exc:
                raise ValueError("QA_ANALYZER_WORKERS must be an integer from 1 to 4") from exc
        data["ai_enabled"] = os.environ.get("QA_AI_ENABLED", "").strip().casefold() in {"1", "true", "yes"}
        data["ai_allow_external"] = (
            os.environ.get("QA_AI_ALLOW_EXTERNAL", "").strip().casefold() in {"1", "true", "yes"}
        )
        if value := os.environ.get("QA_AI_PROVIDER"):
            data["ai_provider"] = value.strip()
        if value := os.environ.get("QA_AI_MODEL"):
            data["ai_model"] = value.strip()
        if value := os.environ.get("QA_AI_BASE_URL"):
            data["ai_base_url"] = value.strip()
        if value := os.environ.get("QA_AI_API_KEY_ENV"):
            data["ai_api_key_env"] = value.strip()
        for env_name, field_name in (
            ("QA_AI_MAX_RECORD_CHARS", "ai_max_record_chars"),
            ("QA_AI_MAX_PROMPT_CHARS", "ai_max_prompt_chars"),
            ("QA_AI_CACHE_LIMIT", "ai_cache_limit"),
        ):
            if value := os.environ.get(env_name):
                try:
                    data[field_name] = int(value)
                except ValueError as exc:
                    raise ValueError(f"{env_name} must be an integer") from exc
        return cls(**data)
