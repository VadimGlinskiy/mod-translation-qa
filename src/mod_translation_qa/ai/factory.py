from __future__ import annotations

import os
import re

from mod_translation_qa.ai.base import OpenAICompatibleProvider, is_loopback_url
from mod_translation_qa.config import QaConfig


def configured_provider(config: QaConfig) -> tuple[OpenAICompatibleProvider, bool]:
    if not config.ai_enabled:
        raise ValueError("AI Reviewer is disabled; set QA_AI_ENABLED=1 explicitly")
    if config.ai_provider.casefold() != "openai-compatible":
        raise ValueError("QA_AI_PROVIDER must be openai-compatible")
    if not config.ai_model:
        raise ValueError("QA_AI_MODEL is required")
    if not config.ai_base_url:
        raise ValueError("QA_AI_BASE_URL is required")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", config.ai_api_key_env):
        raise ValueError("QA_AI_API_KEY_ENV must be a valid environment variable name")

    local = is_loopback_url(config.ai_base_url)
    if not local and not config.ai_allow_external:
        raise ValueError("external AI endpoint is disabled; set QA_AI_ALLOW_EXTERNAL=1 explicitly")
    if not local and not config.ai_base_url.casefold().startswith("https://"):
        raise ValueError("external AI endpoints require HTTPS")
    if not local and not os.environ.get(config.ai_api_key_env):
        raise ValueError(f"AI provider key is not set in {config.ai_api_key_env}")
    return (
        OpenAICompatibleProvider(
            base_url=config.ai_base_url,
            model=config.ai_model,
            api_key_env=config.ai_api_key_env,
            require_api_key=not local,
        ),
        local,
    )
