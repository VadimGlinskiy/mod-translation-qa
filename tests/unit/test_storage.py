from __future__ import annotations

import sqlite3

import pytest

from mod_translation_qa.core.models import (
    DocumentInfoModel,
    Issue,
    IssueCategory,
    QaRunResult,
    QaStatus,
    Severity,
)
from mod_translation_qa.storage import database
from mod_translation_qa.storage.database import backup_db, foreign_key_check, init_db, integrity_check, open_db
from mod_translation_qa.storage.repositories import QaRepository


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

    assert versions == [1, 2, 3, 4]
    assert {"qa_runs", "qa_issues", "fix_suggestions", "fix_history", "user_decisions", "record_cache"} <= tables
    assert {"profile_version", "duration_seconds", "analyzer_status_json", "skipped_analyzers_json"} <= run_columns
    assert {"record_uid", "original_text", "translated_text", "chunk", "evidence_json"} <= issue_columns
    assert {"content_hash", "engine_version", "profile_version", "glossary_hash", "analyzer_set_hash", "issues_json"} <= cache_columns


def _result(run_id: str, file_sha256: str, rule_id: str) -> QaRunResult:
    return QaRunResult(
        run_id=run_id,
        engine_version="0.1.0",
        profile_id="morrowind",
        profile_version="1.0.0",
        file_path="test.xml",
        file_sha256=file_sha256,
        started_at="2026-01-01T00:00:00+00:00",
        finished_at="2026-01-01T00:00:01+00:00",
        duration_seconds=1.0,
        document=DocumentInfoModel(
            path="test.xml",
            size_bytes=1,
            encoding="utf-8",
            bom=False,
            newline="\n",
            record_count=1,
            root_tag="DocumentElement",
        ),
        status=QaStatus.PASSED_WITH_WARNINGS,
        score=97.0,
        summary={"total": 1},
        issues=[
            Issue(
                issue_id=f"issue-{rule_id}",
                record_id="INFO:0001:item:NAME:-1",
                record_uid="INFO|0001|item|NAME|-1",
                analyzer="technical",
                rule_id=rule_id,
                severity=Severity.WARNING,
                category=IssueCategory.TECHNICAL,
                message=rule_id,
                original_text="Original",
                translated_text="Translation",
                evidence=["profile:morrowind"],
                chunk="test",
            )
        ],
    )


def test_failed_run_save_rolls_back_replacement_and_keeps_old_issues(tmp_path) -> None:
    path = tmp_path / "qa.sqlite"
    init_db(path)
    connection = open_db(path)
    repository = QaRepository(connection)
    repository.save_run(_result("run-1", "a" * 64, "old_rule"), project_name="test")
    connection.execute(
        """
        CREATE TRIGGER reject_bad_issue BEFORE INSERT ON qa_issues
        WHEN NEW.rule_id = 'bad_rule'
        BEGIN SELECT RAISE(ABORT, 'simulated partial write'); END
        """
    )
    connection.commit()

    with pytest.raises(sqlite3.IntegrityError, match="simulated partial write"):
        repository.save_run(_result("run-1", "b" * 64, "bad_rule"), project_name="changed")

    run = connection.execute("SELECT file_sha256 FROM qa_runs WHERE id = 'run-1'").fetchone()
    issues = connection.execute("SELECT rule_id FROM qa_issues WHERE run_id = 'run-1'").fetchall()
    projects = connection.execute("SELECT name FROM projects ORDER BY name").fetchall()
    connection.close()

    assert run[0] == "a" * 64
    assert [row[0] for row in issues] == ["old_rule"]
    assert [row[0] for row in projects] == ["test"]


def test_saved_run_is_read_back_as_versioned_history_contract(tmp_path) -> None:
    path = tmp_path / "qa.sqlite"
    init_db(path)
    connection = open_db(path)
    repository = QaRepository(connection)
    repository.save_run(_result("run-history", "e" * 64, "stored_rule"), project_name="test")

    history = repository.recent_runs()
    connection.close()

    assert len(history) == 1
    assert history[0].schema_version == "1.0"
    assert history[0].run_id == "run-history"
    assert history[0].file_paths == ["test.xml"]
    assert history[0].issue_count == 1
    assert history[0].profile_version == "1.0.0"


def test_failed_migration_rolls_back_schema_and_version(tmp_path, monkeypatch) -> None:
    path = tmp_path / "qa.sqlite"
    init_db(path)
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "005_broken.sql").write_text(
        "CREATE TABLE partial_table(id INTEGER);\nINVALID SQL;\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(database, "MIGRATIONS_DIR", migrations)

    with pytest.raises(sqlite3.OperationalError):
        init_db(path)

    with sqlite3.connect(path) as connection:
        versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
        partial_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE name = 'partial_table'"
        ).fetchone()

    assert versions == [1, 2, 3, 4]
    assert partial_table is None


def test_database_backup_is_portable_and_passes_integrity_checks(tmp_path) -> None:
    source = tmp_path / "workspace" / "qa.sqlite"
    portable = tmp_path / "portable" / "qa.sqlite"
    init_db(source)

    backup_db(source, portable)

    assert integrity_check(portable) == "ok"
    assert foreign_key_check(portable) == []
    with sqlite3.connect(portable) as connection:
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 4
