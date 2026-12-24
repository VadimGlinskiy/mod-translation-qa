from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class FixJournal:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = None

    def open(self) -> "FixJournal":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", encoding="utf-8", newline="\n")
        return self

    def write(self, data: dict) -> None:
        if self._fh is None:
            raise RuntimeError("journal is not open")
        payload = {"ts": datetime.now(timezone.utc).isoformat(), **data}
        self._fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._fh.flush()

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def __enter__(self) -> "FixJournal":
        return self.open()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def read_journal(path: Path) -> tuple[dict | None, list[dict], dict | None]:
    header = None
    entries: list[dict] = []
    footer = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        kind = item.get("type")
        if kind == "run":
            header = item
        elif kind == "end":
            footer = item
        elif kind == "fix":
            entries.append(item)
    return header, entries, footer


def append_result(path: str | Path, result: str, **details) -> None:
    with FixJournal(Path(path)) as journal:
        journal.write({"type": "result", "result": result, **details})
