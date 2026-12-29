from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def open_db(path: str | Path) -> sqlite3.Connection:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(path: str | Path) -> Path:
    p = Path(path)
    conn = open_db(p)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        pending = []
        for migration in sorted(MIGRATIONS_DIR.glob("*.sql")):
            try:
                version = int(migration.stem.split("_", 1)[0])
            except ValueError:
                continue
            if version not in applied:
                pending.append((version, migration))
        if pending and applied and p.is_file():
            max_applied = max(applied)
            backup_path = p.with_name(f"{p.name}.pre-v{max_applied}.bak")
            if not backup_path.exists():
                backup_db(p, backup_path)
        for version, migration in pending:
            applied_at = datetime.now(timezone.utc).isoformat().replace("'", "''")
            script = (
                "BEGIN IMMEDIATE;\n"
                + migration.read_text(encoding="utf-8")
                + f"\nINSERT INTO schema_migrations(version, applied_at) VALUES ({version}, '{applied_at}');\n"
                + "COMMIT;"
            )
            try:
                conn.executescript(script)
            except Exception:
                conn.rollback()
                raise
        return p
    finally:
        conn.close()


def backup_db(path: str | Path, destination: str | Path) -> Path:
    src = sqlite3.connect(str(path))
    dst_path = Path(destination)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst = sqlite3.connect(str(dst_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dst_path


def integrity_check(path: str | Path) -> str:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        conn.close()


def foreign_key_check(path: str | Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return [tuple(row) for row in conn.execute("PRAGMA foreign_key_check")]
    finally:
        conn.close()
