from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from mod_translation_qa.core.exceptions import QaError

_TRANSLATOR_PROTECTED_SUBDIRS = {"out", "state", "chunks", "source", "exports", "reports"}
_TRANSLATOR_PROTECTED_FILES = {
    "manifest.json",
    "orig_backup.xml",
    "output_registry.json",
    "dups.json",
    "glossary.json",
    "audit_report.json",
    "status_issues.json",
}


def norm_path_key(path: str | Path) -> str:
    """Canonical path key handling relative segments, symlinks, and Windows case-insensitivity."""
    return os.path.normcase(os.path.realpath(str(path)))


def is_same_path(a: Path, b: Path) -> bool:
    if norm_path_key(a) == norm_path_key(b):
        return True
    try:
        if a.exists() and b.exists() and os.path.samefile(a, b):
            return True
    except OSError:
        pass
    return False


def _is_translator_work_root(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    has_marker = (
        (directory / "orig_backup.xml").is_file()
        or (directory / "manifest.json").is_file()
        or (directory / "output_registry.json").is_file()
        or (directory / "source").is_dir()
        or (directory / "exports" / "qa").is_dir()
    )
    return has_marker and (
        (directory / "out").is_dir()
        or (directory / "state").is_dir()
        or (directory / "exports").is_dir()
    )


def find_translator_work_collision(target: Path, protected_roots: Iterable[Path] = ()) -> str | None:
    """Return a reason string if target would write into a translator work directory."""
    resolved = Path(os.path.realpath(str(target)))
    candidate_roots: list[Path] = []
    seen: set[str] = set()
    for root in protected_roots:
        r = Path(os.path.realpath(str(root)))
        if r.is_file():
            r = r.parent
        k = os.path.normcase(str(r))
        if k not in seen and _is_translator_work_root(r):
            seen.add(k)
            candidate_roots.append(r)
    for anc in resolved.parents:
        k = os.path.normcase(str(anc))
        if k not in seen and _is_translator_work_root(anc):
            seen.add(k)
            candidate_roots.append(anc)

    for work_root in candidate_roots:
        try:
            rel = resolved.relative_to(work_root)
        except ValueError:
            continue
        parts = [p.casefold() for p in rel.parts]
        if not parts:
            return f"target collides with translator work directory {work_root}"
        if parts[0] in _TRANSLATOR_PROTECTED_SUBDIRS:
            return f"refusing to write inside translator work/{parts[0]} ({work_root})"
        if len(parts) == 1 and parts[0] in _TRANSLATOR_PROTECTED_FILES:
            return f"refusing to overwrite translator artifact {rel.parts[0]} in {work_root}"
    return None


def guard_output_path(
    output_path: str | Path | None,
    input_paths: Iterable[str | Path],
    *,
    label: str = "output",
) -> None:
    """Reject output/DB/export paths that collide with input XMLs or translator work files (X04)."""
    if output_path is None:
        return
    target = Path(output_path)
    expanded_inputs: list[Path] = []
    for raw in input_paths:
        p = Path(raw)
        expanded_inputs.append(p)
        if p.is_dir():
            for xml in p.glob("*.xml"):
                expanded_inputs.append(xml)

    for inp in expanded_inputs:
        if is_same_path(target, inp):
            raise QaError(
                f"Path collision: {label} path ({target}) points to the same file as input ({inp}); "
                "refusing to overwrite input."
            )
    work_reason = find_translator_work_collision(target, expanded_inputs)
    if work_reason:
        raise QaError(f"Protected translator path ({label}): {work_reason}")
