from __future__ import annotations

from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.context.markdown import parse_manifest
from mod_translation_qa.context.models import (
    PRIORITY_ORDER,
    GlossaryEntry,
    ProjectContext,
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
                origin=f"{item.origin} ({item.priority})",
                groups=item.groups,
                note=item.notes,
            )
        )
    return result


def merge_context(profile_terms: list[TerminologyEntry], ctx: ProjectContext) -> list[TerminologyEntry]:
    """Higher-priority context entries replace profile entries with the same source."""
    by_source = {t.source.casefold(): t for t in profile_terms}
    added = 0
    replaced = 0
    for entry in dictionary_entries_from_context(ctx):
        key = entry.source.casefold()
        if key in by_source:
            old_origin = by_source[key].origin
            if old_origin != entry.origin:
                by_source[key] = entry
                replaced += 1
        else:
            by_source[key] = entry
            added += 1
    ctx.warnings.append(f"context glossary: {added} added, {replaced} override profile entries")
    return sorted(by_source.values(), key=lambda t: (len(t.source), t.source), reverse=True)


def discover(xml_path, context_dirs=None) -> ProjectContext:
    return ContextDiscovery().discover(xml_path, context_dirs)


__all__ = [
    "PRIORITY_ORDER",
    "ContextDiscovery",
    "GlossaryEntry",
    "ProjectContext",
    "dictionary_entries_from_context",
    "discover",
    "merge_context",
    "parse_manifest",
]
