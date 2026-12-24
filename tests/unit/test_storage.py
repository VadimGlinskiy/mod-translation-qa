from __future__ import annotations

import sqlite3

from mod_translation_qa.storage.database import init_db


def test_database_migrations_create_history_report_and_cache_schema(tmp_path) -> None:
    path = tmp_path / "qa.sqlite"

    init_db(path)
    init_db(path)

    with sqlite3.connect(path) as connection:
        versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        run_columns = {row[1] for row in connection.execute("PRAGMA table_info(qa_runs)")}
        issue_columns = {row[1] for row in connection.execute("PRAGMA table_info(qa_issues)")}
        cache_columns = {row[1] for row in connection.execute("PRAGMA table_info(record_cache)")}

    assert versions == [1, 2]
    assert {"qa_runs", "qa_issues", "fix_suggestions", "fix_history", "user_decisions", "record_cache"} <= tables
    assert {"profile_version", "duration_seconds", "analyzer_status_json", "skipped_analyzers_json"} <= run_columns
    assert {"record_uid", "original_text", "translated_text", "chunk", "evidence_json"} <= issue_columns
    assert {"content_hash", "engine_version", "profile_version", "glossary_hash", "analyzer_set_hash", "issues_json"} <= cache_columns
