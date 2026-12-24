from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field

DEFAULT_MAX_FILE_BYTES = 512 * 1024 * 1024
DEFAULT_MAX_FIELD_CHARS = 5_000_000


class QaConfig(BaseModel):
    hunspell_dict: Path | None = None
    language_tool: bool = True
    language_tool_language: str = "ru-RU"
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_field_chars: int = DEFAULT_MAX_FIELD_CHARS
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
        return cls(**data)
