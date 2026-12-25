from __future__ import annotations

import hashlib
import json

from mod_translation_qa.analyzers.base import BaseAnalyzer
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.core.models import EetRecord
from mod_translation_qa.profiles.base import Profile


def _stable_hash(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def glossary_hash(profile: Profile, project_context: ProjectContext | None) -> str:
    return _stable_hash(
        {
            "rules": profile.rules.model_dump(mode="json"),
            "terminology": profile.terminology.model_dump(mode="json"),
            "proper_names": profile.proper_names.model_dump(mode="json"),
            "exceptions": profile.exceptions.model_dump(mode="json"),
            "project_glossary": [
                entry.model_dump(mode="json") for entry in (project_context.glossary if project_context else [])
            ],
            "reference_pairs": [
                pair.model_dump(mode="json") for pair in (project_context.reference_pairs if project_context else [])
            ],
            "plot_facts": [
                fact.model_dump(mode="json") for fact in (project_context.plot_facts if project_context else [])
            ],
            "style_notes": project_context.style_notes if project_context else [],
            "conflicts": [
                conflict.model_dump(mode="json") for conflict in (project_context.conflicts if project_context else [])
            ],
        }
    )


def analyzer_set_hash(analyzers: dict[str, BaseAnalyzer]) -> str:
    return _stable_hash(
        {
            name: analyzer.config.model_dump(mode="json")
            for name, analyzer in sorted(analyzers.items())
        }
    )


def record_cache_hash(
    record: EetRecord,
    *,
    engine_version: str,
    profile_id: str,
    profile_version: str,
    glossary_digest: str,
    analyzer_digest: str,
) -> str:
    return _stable_hash(
        {
            "record_uid": record.record_uid,
            "original": record.original,
            "translation": record.translation,
            "status": record.status,
            "comment": record.comment,
            "engine_version": engine_version,
            "profile_id": profile_id,
            "profile_version": profile_version,
            "glossary_hash": glossary_digest,
            "analyzer_set_hash": analyzer_digest,
        }
    )
