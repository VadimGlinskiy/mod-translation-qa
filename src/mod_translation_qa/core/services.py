from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from mod_translation_qa.config import QaConfig
from mod_translation_qa.parsers.text_normalizer import split_sentence_spans


@dataclass(frozen=True, slots=True)
class LtMatch:
    rule_id: str
    category: str
    message: str
    offset: int
    error_length: int
    replacements: tuple[str, ...] = ()


class _BoundedCache:
    def __init__(self, limit: int = 20_000) -> None:
        self.limit = limit
        self._data: dict[str, object] = {}

    def get(self, key: str):
        return self._data.get(key)

    def set(self, key: str, value) -> None:
        if len(self._data) >= self.limit:
            self._data.clear()
        self._data[key] = value


class LanguageToolService:
    """Lazy LanguageTool server. Failure disables the service, never the run."""

    def __init__(self, language: str = "ru-RU", enabled: bool = True, chunk_size: int = 800) -> None:
        self.language = language
        self.enabled = enabled
        self.chunk_size = chunk_size
        self.status = "not_started"
        self.error = ""
        self._tool = None
        self._cache = _BoundedCache()

    def _ensure(self):
        if not self.enabled:
            self.status = "disabled"
            return None
        if self._tool is not None:
            return self._tool
        if self.status == "unavailable":
            return None
        try:
            import language_tool_python

            language_tool_type = language_tool_python.LanguageTool

            class SingleAttemptLanguageTool(language_tool_type):
                # language_tool_python 4.0.0 otherwise cycles through every port after
                # a local server startup failure, keeping QA blocked for a long time.
                def _start_server_on_free_port(self) -> None:
                    try:
                        self._start_local_server()
                    except Exception:
                        self._terminate_server()
                        raise

            self._tool = SingleAttemptLanguageTool(self.language)
            self.status = "ok"
        except Exception as exc:  # noqa: BLE001 - optional external service
            self.status = "unavailable"
            self.error = f"{type(exc).__name__}: {exc}"
            self._tool = None
        return self._tool

    @property
    def available(self) -> bool:
        return self._ensure() is not None

    @staticmethod
    def _to_match(raw, offset: int) -> LtMatch:
        return LtMatch(
            rule_id=str(getattr(raw, "rule_id", "")),
            category=str(getattr(raw, "category", "")),
            message=str(getattr(raw, "message", "")),
            offset=offset + int(getattr(raw, "offset", 0)),
            error_length=int(getattr(raw, "error_length", 0)),
            replacements=tuple(getattr(raw, "replacements", []) or []),
        )

    def _chunks(self, text: str) -> list[tuple[int, int]]:
        spans = split_sentence_spans(text)
        if not spans:
            return [(0, len(text))]
        chunks: list[tuple[int, int]] = []
        start: int | None = None
        end = 0
        for span_start, span_end in spans:
            if start is None:
                start, end = span_start, span_end
            elif span_end - start <= self.chunk_size:
                end = span_end
            else:
                chunks.append((start, end))
                start, end = span_start, span_end
            while end - start > self.chunk_size:
                cut = text.rfind(" ", start + self.chunk_size // 2, start + self.chunk_size)
                if cut <= start:
                    cut = start + self.chunk_size
                chunks.append((start, cut))
                start = cut
        if start is not None:
            chunks.append((start, end))
        return chunks

    def check(self, text: str) -> list[LtMatch]:
        tool = self._ensure()
        if tool is None or not text:
            return []
        key = hashlib.sha1(text.encode("utf-8")).hexdigest()
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        result: list[LtMatch] = []
        try:
            for start, end in self._chunks(text):
                chunk = text[start:end]
                if not chunk.strip():
                    continue
                result.extend(self._to_match(raw, start) for raw in tool.check(chunk))
        except Exception as exc:  # noqa: BLE001
            self.status = "unavailable"
            self.error = f"{type(exc).__name__}: {exc}"
            tool = self._tool
            self._tool = None
            if tool is not None:
                try:
                    tool.close()
                except Exception:  # noqa: BLE001
                    pass
            return []
        self._cache.set(key, result)
        return result

    def close(self) -> None:
        if self._tool is not None:
            try:
                self._tool.close()
            except Exception:  # noqa: BLE001
                pass
            self._tool = None


class HunspellService:
    """Optional Hunspell dictionary via spylls."""

    def __init__(self, dictionary_path: Path | None) -> None:
        self.path = dictionary_path
        self.status = "not_started"
        self.error = ""
        self._dict = None
        self._lookup_cache: dict[str, bool] = {}

    def _ensure(self):
        if self.path is None:
            self.status = "disabled"
            return None
        if self._dict is not None:
            return self._dict
        if self.status == "unavailable":
            return None
        try:
            from spylls.hunspell import Dictionary

            base = str(self.path)
            if base.endswith(".aff") or base.endswith(".dic"):
                base = base[:-4]
            self._dict = Dictionary.from_files(base)
            self.status = "ok"
        except Exception as exc:  # noqa: BLE001
            self.status = "unavailable"
            self.error = f"{type(exc).__name__}: {exc}"
            self._dict = None
        return self._dict

    @property
    def available(self) -> bool:
        return self._ensure() is not None

    def lookup(self, word: str) -> bool:
        dictionary = self._ensure()
        if dictionary is None:
            return True
        key = word.casefold()
        if key in self._lookup_cache:
            return self._lookup_cache[key]
        ok = bool(dictionary.lookup(word)) or bool(dictionary.lookup(word.capitalize())) or bool(dictionary.lookup(key))
        self._lookup_cache[key] = ok
        return ok

    def suggest(self, word: str, limit: int = 5) -> list[str]:
        dictionary = self._ensure()
        if dictionary is None:
            return []
        try:
            return list(dictionary.suggest(word))[:limit]
        except Exception:  # noqa: BLE001
            return []


class Services:
    def __init__(self, config: QaConfig) -> None:
        self.language_tool = LanguageToolService(
            language=config.language_tool_language,
            enabled=config.language_tool,
        )
        self.hunspell = HunspellService(config.hunspell_dict)

    def status(self) -> dict[str, str]:
        result = {
            "language_tool": self.language_tool.status,
            "hunspell": self.hunspell.status,
        }
        # Do not start heavy services just to report status.
        if self.language_tool.status == "not_started":
            result["language_tool"] = "not_started"
        if self.hunspell.status == "not_started":
            result["hunspell"] = "not_started"
        return result

    def close(self) -> None:
        self.language_tool.close()
