from __future__ import annotations

from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.context.markdown import parse_manifest
from mod_translation_qa.context.models import (
    PRIORITY_ORDER,
    GlossaryEntry,
    ProjectContext,
    SourceConflict,
    SourcePriority,
)
from mod_translation_qa.dictionaries.terminology import TerminologyEntry


def dictionary_entries_from_context(ctx: ProjectContext) -> list[TerminologyEntry]:
    """Turn discovered context glossary into unified terminology entries."""
    result: list[TerminologyEntry] = []
    for item in ctx.glossary:
        result.append(
            TerminologyEntry(
                source=item.source,
                target=item.canonical,
                variants=list(item.allowed_variants),
                origin=item.origin,
                priority=item.priority,
                groups=item.groups,
                note=item.notes,
            )
        )
    return result


def merge_context(profile_terms: list[TerminologyEntry], ctx: ProjectContext) -> list[TerminologyEntry]:
    """Merge duplicate terms using the explicit source-priority order."""
    by_source = {_source_key(term.source): term for term in profile_terms}
    added = 0
    replaced = 0
    ignored = 0
    entries = sorted(
        dictionary_entries_from_context(ctx),
        key=lambda term: (_priority_rank(term.priority), term.origin, term.target.casefold()),
    )
    for entry in entries:
        key = _source_key(entry.source)
        current = by_source.get(key)
        if current is None:
            by_source[key] = entry
            added += 1
            continue
        current_rank = _priority_rank(current.priority)
        entry_rank = _priority_rank(entry.priority)
        if entry_rank < current_rank:
            by_source[key] = entry
            replaced += 1
        elif entry_rank == current_rank and current.target.casefold() != entry.target.casefold():
            ctx.conflicts.append(
                SourceConflict(
                    source=entry.source,
                    value_a=current.target,
                    origin_a=current.origin,
                    value_b=entry.target,
                    origin_b=entry.origin,
                    message=f"Источники одного приоритета расходятся для «{entry.source}»",
                    priority_a=current.priority,
                    priority_b=entry.priority,
                )
            )
            ignored += 1
        else:
            ignored += 1
    ctx.warnings.append(
        f"context glossary: {added} added, {replaced} higher-priority overrides, {ignored} ignored"
    )
    return sorted(by_source.values(), key=lambda t: (len(t.source), t.source), reverse=True)


def _source_key(value: str) -> str:
    return " ".join(value.casefold().split())


def _priority_rank(priority: SourcePriority | str) -> int:
    return PRIORITY_ORDER.get(priority, len(PRIORITY_ORDER))


def discover(xml_path, context_dirs=None) -> ProjectContext:
    return ContextDiscovery().discover(xml_path, context_dirs)


__all__ = [
    "PRIORITY_ORDER",
    "ContextDiscovery",
    "GlossaryEntry",
    "ProjectContext",
    "SourceConflict",
    "SourcePriority",
    "dictionary_entries_from_context",
    "discover",
    "merge_context",
    "parse_manifest",
]
