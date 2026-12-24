from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from mod_translation_qa.context.markdown import (
    glossary_from_json,
    parse_glossary_markdown,
    parse_manifest,
    parse_plot_summary,
)
from mod_translation_qa.context.models import (
    PRIORITY_ORDER,
    ContextFile,
    ProjectContext,
    SourceConflict,
)

_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]{4,}")
_MAX_CONTEXT_BYTES = 20 * 1024 * 1024


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _stem_tokens(name: str) -> set[str]:
    return {t.casefold() for t in _TOKEN_RE.findall(name.replace("_", " "))}


def _matches_mod(text: str, target_stem: str) -> bool:
    """Reject markdown clearly belonging to another mod."""
    first = next((line.strip() for line in text.splitlines() if line.strip().startswith("#")), "")
    if not first or " - " not in first:
        return True
    prefix = first.lstrip("# ").split(" - ", 1)[0]
    mod_tokens = _stem_tokens(prefix)
    if not mod_tokens:
        return True
    target_tokens = _stem_tokens(target_stem)
    return bool(mod_tokens & target_tokens)


def _classify(path: Path) -> str:
    name = path.name.casefold()
    if name == "glossary.json":
        return "project_glossary_json"
    if "canon_glossary" in name:
        return "canon_glossary"
    if "plot_summary" in name or "plot summary" in name:
        return "plot_summary"
    if name == "glossary.md":
        return "master_glossary"
    if "glossary" in name and name.endswith(".md"):
        return "micro_glossary"
    if name == "manifest.json":
        return "translator_manifest"
    if name == "orig_backup.xml":
        return "original_backup"
    if name == "dups.json":
        return "translator_duplicates"
    if name == "status_issues.json":
        return "translator_status_issues"
    if name.endswith("_1c_refs.json"):
        return "one_c_references"
    if name == "audit_report.json":
        return "translator_audit_report"
    if path.parent.name.casefold() == "out" and path.suffix.casefold() == ".json":
        return "translator_output"
    if "rules" in name and name.endswith(".md"):
        return "style_rules"
    if path.suffix.casefold() == ".md":
        return "notes"
    return "other"


class ContextDiscovery:
    def __init__(self, *, max_bytes: int = _MAX_CONTEXT_BYTES) -> None:
        self.max_bytes = max_bytes

    def discover(self, xml_path: str | Path, context_dirs: list[str | Path] | str | Path | None = None) -> ProjectContext:
        target = Path(xml_path).resolve()
        stem = target.stem
        ctx = ProjectContext()
        explicit_mode = bool(context_dirs)
        roots: list[Path] = []
        if context_dirs:
            items = context_dirs if isinstance(context_dirs, (list, tuple)) else [context_dirs]
            roots.extend(Path(x).resolve() for x in items)
        else:
            roots.extend([target.parent, target.parent.parent, target.parent.parent.parent])

        seen: set[Path] = set()
        for root in roots:
            if not root.is_dir():
                continue
            manifest = root / "manifest.json"
            if manifest.is_file():
                data = parse_manifest(manifest)
                bound = data.get("mod_xml", "")
                if bound and Path(bound).stem != stem:
                    ctx.warnings.append(
                        f"Skipped context dir {root.name}: manifest.json belongs to {Path(bound).name}"
                    )
                    continue
            self._scan_dir(root, target, stem, ctx, seen, explicit=explicit_mode)
            chunks = root / "chunks"
            if chunks.is_dir():
                self._scan_dir(chunks, target, stem, ctx, seen, explicit=explicit_mode)
            output = root / "out"
            if output.is_dir():
                self._scan_dir(output, target, stem, ctx, seen, explicit=explicit_mode)
            if not explicit_mode:
                for sibling in root.iterdir():
                    if sibling.is_dir() and _stem_tokens(sibling.name) & _stem_tokens(stem):
                        self._scan_dir(sibling, target, stem, ctx, seen, explicit=False)
        self._resolve(ctx, stem)
        return ctx

    def _scan_dir(
        self,
        directory: Path,
        target: Path,
        stem: str,
        ctx: ProjectContext,
        seen: set[Path],
        *,
        explicit: bool,
    ) -> None:
        try:
            children = sorted(directory.iterdir())
        except OSError:
            return
        for path in children:
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            if path.resolve() == target:
                continue
            kind = _classify(path)
            if kind == "other":
                continue
            if kind == "notes" and not explicit and "readme" in path.name.casefold():
                continue
            try:
                data = path.read_bytes()
                if len(data) > self.max_bytes:
                    ctx.warnings.append(f"Context file too large, skipped: {path}")
                    continue
                raw = data.decode("utf-8-sig", errors="replace")
            except OSError as exc:
                ctx.warnings.append(f"Cannot read context file {path}: {exc}")
                continue
            if kind.startswith("glossary") or kind in {"plot_summary", "notes", "style_rules"}:
                if not _matches_mod(raw, stem):
                    ctx.warnings.append(f"Skipped {path.name}: belongs to another mod")
                    continue
            mtime = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
            ctx.files.append(
                ContextFile(
                    path=str(path.resolve()),
                    kind=kind,
                    file_name=path.name,
                    size_bytes=len(data),
                    modified_at=mtime,
                    sha256=hashlib.sha256(data).hexdigest(),
                    mod_binding=stem,
                )
            )
            origin = path.name
            if kind == "canon_glossary":
                ctx.glossary.extend(parse_glossary_markdown(path, origin=origin, priority="canon"))
            elif kind == "master_glossary":
                ctx.glossary.extend(parse_glossary_markdown(path, origin=origin, priority="project"))
            elif kind == "project_glossary_json":
                ctx.glossary.extend(glossary_from_json(path, origin=origin, priority="project"))
            elif kind == "micro_glossary":
                ctx.glossary.extend(parse_glossary_markdown(path, origin=origin, priority="micro"))
            elif kind == "plot_summary":
                terms, facts, style = parse_plot_summary(path, origin=origin)
                ctx.glossary.extend(terms)
                ctx.plot_facts.extend(facts)
                ctx.style_notes.extend(style)
            elif kind == "style_rules":
                ctx.style_notes.extend(
                    line.strip("-* \t")
                    for line in raw.splitlines()
                    if line.strip().startswith(("-", "*")) and len(line.strip()) > 8
                )
            elif kind == "translator_manifest":
                bound = parse_manifest(path).get("mod_xml", "")
                if bound and Path(bound).stem != stem:
                    ctx.warnings.append(f"Manifest {path.name} points to another XML: {Path(bound).name}")

    def _resolve(self, ctx: ProjectContext, stem: str) -> None:
        """Deduplicate glossary by priority; record contradictions explicitly."""
        by_key: dict[tuple[str, tuple[str, ...], tuple[str, ...]], tuple[int, object]] = {}
        resolved: list = []
        for entry in sorted(ctx.glossary, key=lambda e: (PRIORITY_ORDER.get(e.priority, 9), e.origin)):
            key = (
                " ".join(entry.source.casefold().split()),
                tuple(sorted(group.casefold() for group in entry.groups)),
                tuple(sorted(champ.casefold() for champ in entry.champs)),
            )
            existing = by_key.get(key)
            if existing is None:
                by_key[key] = (PRIORITY_ORDER.get(entry.priority, 9), entry)
                resolved.append(entry)
                continue
            rank, winner = existing
            if rank == PRIORITY_ORDER.get(entry.priority, 9) and winner.canonical.casefold() != entry.canonical.casefold():
                ctx.conflicts.append(
                    SourceConflict(
                        source=entry.source,
                        value_a=winner.canonical,
                        origin_a=winner.origin,
                        value_b=entry.canonical,
                        origin_b=entry.origin,
                        message=f"Контекстные источники расходятся для «{entry.source}»",
                        priority_a=winner.priority,
                        priority_b=entry.priority,
                    )
                )
        ctx.glossary = resolved
