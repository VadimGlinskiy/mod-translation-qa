"""In-memory draft validation, analyzer dependency scopes, and cache keys (DESK-05)."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Any, Literal

from mod_translation_qa import __version__
from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.models import EetRecord
from mod_translation_qa.core.registry import ANALYZER_ORDER, build_analyzers
from mod_translation_qa.profiles.loader import load_profile

DependencyScope = Literal["record", "term", "dialogue", "group", "project"]

ANALYZER_SCOPES: dict[str, DependencyScope] = {
    "technical": "record",
    "profanity": "record",
    "game_rules": "record",
    "morphology": "record",
    "spelling": "record",
    "grammar": "record",
    "syntax": "record",
    "style": "record",
    "semantic": "record",
    "terminology": "term",
    "consistency": "group",
    "context_plot": "dialogue",
}

FAST_DRAFT_ANALYZERS: tuple[str, ...] = ("technical", "game_rules")


def cache_key_for_run(
    *,
    profile_id: str,
    file_sha256: str,
    analyzers: set[str] | list[str] | tuple[str, ...],
    bdd_sha256: str = "",
    dict_sha256: str = "",
    decisions_sha256: str = "",
    lt_available: bool = False,
    settings: dict[str, Any] | None = None,
) -> str:
    payload = {
        "engine_version": __version__,
        "profile_id": profile_id,
        "file_sha256": file_sha256,
        "analyzers": sorted(set(analyzers)),
        "bdd_sha256": bdd_sha256,
        "dict_sha256": dict_sha256,
        "decisions_sha256": decisions_sha256,
        "lt_available": bool(lt_available),
        "settings": settings or {},
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_draft_text(
    record: EetRecord,
    draft_text: str,
    *,
    profile_id: str = "skyrim",
    analyzers: set[str] | None = None,
    draft_revision: int = 1,
) -> dict[str, Any]:
    """Validate unsaved draft translation strictly in memory without touching XML."""
    selected = set(analyzers) if analyzers else set(FAST_DRAFT_ANALYZERS)
    profile = load_profile(profile_id)
    built = build_analyzers(profile, selected=selected)
    # Build a lightweight copy of the record with the draft translation.
    draft_rec = dataclasses.replace(record, translation=draft_text)
    cfg = QaConfig(language_tool=False)
    issues: list[dict[str, str]] = []
    from mod_translation_qa.analyzers.base import AnalyzerContext, RunStats
    from mod_translation_qa.core.services import Services
    from mod_translation_qa.dictionaries.manager import DictionaryManager
    from mod_translation_qa.morphology.engine import MorphEngine

    dicts = DictionaryManager(profile)
    ctx = AnalyzerContext(
        profile=profile,
        dictionaries=dicts,
        morph=MorphEngine(dicts),
        services=Services(cfg),
        config=cfg,
        stats=RunStats(),
    )
    for name in ANALYZER_ORDER:
        analyzer = built.get(name)
        if analyzer is None:
            continue
        for issue in analyzer.analyze(draft_rec, ctx):
            issues.append({
                "analyzer": name,
                "rule_id": issue.rule_id,
                "severity": issue.severity.value,
                "message": issue.message,
                "original_fragment": issue.original_fragment,
                "suggestion": issue.suggestion or "",
            })
    return {
        "record_id": record.record_id,
        "draft_revision": draft_revision,
        "scope": "draft",
        "preliminary": True,
        "analyzers": sorted(built.keys()),
        "issues": issues,
    }
