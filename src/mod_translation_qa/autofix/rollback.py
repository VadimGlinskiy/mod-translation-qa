from __future__ import annotations

import os
import shutil
from pathlib import Path

from mod_translation_qa.autofix.journal import FixJournal, read_journal
from mod_translation_qa.core.exceptions import EetWriteError
from mod_translation_qa.core.models import sha256_bytes


def rollback_run(run_id: str, journal_dir: str | Path, *, force: bool = False) -> dict:
    jdir = Path(journal_dir)
    journal_path = jdir / f"{run_id}.jsonl"
    if not journal_path.exists():
        raise EetWriteError(f"Journal not found: {journal_path}")
    header, entries, footer = read_journal(journal_path)
    if not header:
        raise EetWriteError(f"Journal has no run header: {journal_path}")
    target = Path(header["file_path"])
    backup_raw = header.get("backup_path")
    if not backup_raw:
        raise EetWriteError("Run has no backup; cannot roll back safely")
    backup = Path(backup_raw)
    if not backup.exists():
        raise EetWriteError(f"Backup not found: {backup}")
    before_sha = header["before_sha256"]
    if sha256_bytes(backup.read_bytes()) != before_sha:
        raise EetWriteError("Backup hash does not match the journal; refusing to restore")
    current_sha = sha256_bytes(target.read_bytes()) if target.exists() else None
    after_sha = footer.get("after_sha256") if footer else None
    if current_sha == before_sha:
        return {"run_id": run_id, "restored": False, "reason": "file already has the pre-fix hash"}
    if not force and after_sha and current_sha != after_sha:
        raise EetWriteError(
            "File changed after the fix run; use force=True only after checking the changes"
        )
    if not force and not after_sha and current_sha is not None:
        raise EetWriteError(
            "Journal has no end marker (interrupted run); use force=True after checking the file"
        )
    tmp = target.with_name(target.name + f".rollback.{run_id[:8]}.tmp")
    try:
        shutil.copy2(backup, tmp)
        if sha256_bytes(tmp.read_bytes()) != before_sha:
            raise EetWriteError("Restored temporary file hash mismatch")
        os.replace(tmp, target)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise
    with FixJournal(journal_path) as journal:
        journal.write(
            {
                "type": "rollback",
                "run_id": run_id,
                "result": "rolled_back",
                "restored_sha256": before_sha,
                "previous_sha256": current_sha,
                "entries": len(entries),
            }
        )
    return {"run_id": run_id, "restored": True, "path": str(target), "backup": str(backup)}
