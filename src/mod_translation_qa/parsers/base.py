from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Protocol

from mod_translation_qa.core.models import EetRecord


@dataclass(slots=True)
class DocumentInfo:
    path: str
    size_bytes: int
    encoding: str
    bom: bool
    newline: str
    record_count: int
    root_tag: str = "DocumentElement"


class RecordParser(Protocol):
    def iter_records(self, path: Path) -> Iterator[EetRecord]: ...
