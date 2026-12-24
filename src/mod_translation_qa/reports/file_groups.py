from __future__ import annotations

import fnmatch
import re
from pathlib import Path

_GLOB_META_RE = re.compile(r"[*?\[]")


def chunk_label(file_path: str | Path, patterns: list[str] | None = None) -> str:
    """Return a stable group for a matching versioned XML filename."""
    name = Path(file_path).name
    for pattern in patterns or []:
        filename_pattern = Path(pattern.replace("\\", "/")).name
        if not fnmatch.fnmatchcase(name.casefold(), filename_pattern.casefold()):
            continue
        prefix = _GLOB_META_RE.split(filename_pattern, maxsplit=1)[0].rstrip(" ._-")
        if prefix:
            return prefix
    return Path(file_path).stem
