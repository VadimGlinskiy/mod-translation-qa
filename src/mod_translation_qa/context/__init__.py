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
                gender=item.gender,
                animacy=item.animacy,
                indeclinable=item.indeclinable,
                forms=item.forms,
                variants=list(item.allowed_variants),
                origin=item.origin,
                priority=item.priority,
                groups=item.groups,
                champs=item.champs,
                note=item.notes,
            )
        )
    return result


def merge_context(profile_terms: list[TerminologyEntry], ctx: ProjectContext) -> list[TerminologyEntry]:
    """Merge terms by source and scope using the explicit priority order."""
    by_key: dict[tuple[str, tuple[str, ...], tuple[str, ...], bool], TerminologyEntry] = {}
    added = 0
    replaced = 0
    ignored = 0

    def insert(entry: TerminologyEntry, *, from_context: bool) -> None:
        nonlocal added, replaced, ignored
        key = _term_merge_key(entry)
        current = by_key.get(key)
        if current is None:
            by_key[key] = entry
            if from_context:
                added += 1
            return
        current_rank = _priority_rank(current.priority)
        entry_rank = _priority_rank(entry.priority)
        if entry_rank < current_rank:
            by_key[key] = entry
            if from_context:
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
            if from_context:
                ignored += 1
        elif entry_rank == current_rank:
            variants = list(dict.fromkeys([*current.variants, *entry.variants]))
            forbidden = list(dict.fromkeys([*current.forbidden, *entry.forbidden]))
            forms = {**entry.forms, **current.forms}
            by_key[key] = current.model_copy(
                update={"variants": variants, "forbidden": forbidden, "forms": forms}
            )
            if from_context:
                ignored += 1
        elif from_context:
            ignored += 1

    for term in profile_terms:
        insert(term, from_context=False)
    entries = sorted(
        dictionary_entries_from_context(ctx),
        key=lambda term: (_priority_rank(term.priority), term.origin, term.target.casefold()),
    )
    for entry in entries:
        insert(entry, from_context=True)
    ctx.warnings.append(
        f"context glossary: {added} added, {replaced} higher-priority overrides, {ignored} ignored"
    )
    return sorted(
        by_key.values(),
        key=lambda t: (len(t.source), t.source, t.groups, t.champs),
        reverse=True,
    )


def _source_key(value: str) -> str:
    return " ".join(value.casefold().split())


def _term_merge_key(
    term: TerminologyEntry,
) -> tuple[str, tuple[str, ...], tuple[str, ...], bool]:
    return (
        _source_key(term.source),
        tuple(sorted(group.casefold() for group in term.groups)),
        tuple(sorted(champ.casefold() for champ in term.champs)),
        term.case_sensitive,
    )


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
