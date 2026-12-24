from __future__ import annotations

import json
import ipaddress
import os
from urllib.parse import urlsplit
import urllib.error
import urllib.request
from abc import ABC, abstractmethod


class AiProvider(ABC):
    @abstractmethod
    def complete(self, system_prompt: str, user_prompt: str) -> str:
        raise NotImplementedError


class NullProvider(AiProvider):
    def complete(self, system_prompt: str, user_prompt: str) -> str:
        raise RuntimeError("AI Reviewer is not configured; provide a provider explicitly")


def is_loopback_url(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").casefold()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OpenAICompatibleProvider(AiProvider):
    """OpenAI-compatible JSON chat endpoint with bounded, non-redirecting requests."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key_env: str = "QA_AI_API_KEY",
        timeout: int = 30,
        require_api_key: bool = True,
        max_response_bytes: int = 64 * 1024,
    ) -> None:
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("AI base URL must use http or https and include a host")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("AI base URL must not contain credentials, a query, or a fragment")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key_env = api_key_env
        self.timeout = timeout
        self.require_api_key = require_api_key
        self.max_response_bytes = max_response_bytes
        self._opener = urllib.request.build_opener(_NoRedirectHandler())

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        api_key = os.environ.get(self.api_key_env, "") if self.require_api_key else ""
        if self.require_api_key and not api_key:
            raise RuntimeError(f"AI provider key is not set in {self.api_key_env}")
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0,
                "max_tokens": 800,
                "response_format": {"type": "json_object"},
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                raw = response.read(self.max_response_bytes + 1)
            if len(raw) > self.max_response_bytes:
                raise RuntimeError("AI provider response exceeds the configured size limit")
            payload = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"AI provider request failed with HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"AI provider request failed: {type(exc.reason).__name__}") from None
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"AI provider returned invalid JSON: {type(exc).__name__}") from None
        try:
            content = payload["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content is not a string")
            return content
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("AI provider returned an unexpected payload") from None
