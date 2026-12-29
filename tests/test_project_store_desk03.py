from __future__ import annotations

from pathlib import Path

import pytest

from mod_translation_qa.storage.database import foreign_key_check, integrity_check
from mod_translation_qa.storage.project_store import (
    FileWriteLock,
    ProjectStore,
    default_projects_dir,
    is_service_copy,
)


def test_project_store_crud_ui_state_and_integrity(tmp_path: Path) -> None:
    db_path = tmp_path / "modqa.sqlite"
    store = ProjectStore(db_path)
    store.upsert_project(
        project_id="prj_abc123",
        xml_path=str(tmp_path / "mod.xml"),
        profile_id="skyrim",
        last_sha256="a" * 64,
        analyzers=["technical", "terminology"],
        settings={"theme": "dark"},
    )
    proj = store.get_project("prj_abc123")
    assert proj is not None
    assert proj["profile_id"] == "skyrim"
    assert proj["analyzers"] == ["technical", "terminology"]

    store.save_ui_state(
        "prj_abc123",
        drafts={"INFO:1": "Черновик текста"},
        deferred=["INFO:2"],
        filters={"severity": "error"},
        view_mode="review",
        last_record_id="INFO:1",
    )
    ui = store.load_ui_state("prj_abc123")
    assert ui["drafts"]["INFO:1"] == "Черновик текста"
    assert ui["deferred"] == ["INFO:2"]
    assert ui["view_mode"] == "review"

    assert integrity_check(db_path) == "ok"
    assert foreign_key_check(db_path) == []


def test_reconcile_interrupted_operations(tmp_path: Path) -> None:
    db_path = tmp_path / "reconcile.sqlite"
    store = ProjectStore(db_path)
    store.upsert_project(project_id="prj_1", xml_path=str(tmp_path / "m.xml"), profile_id="fallout4")

    before = "1" * 64
    after = "2" * 64
    store.record_operation(
        op_id="op_applied",
        project_id="prj_1",
        kind="single",
        edits=[{"record_id": "R1", "before_text": "old", "after_text": "new"}],
        before_file_sha256=before,
        after_file_sha256=after,
        status="prepared",
    )
    reconciled = store.reconcile_interrupted_operations("prj_1", after)
    assert reconciled == [{"op_id": "op_applied", "status": "applied"}]

    store.record_operation(
        op_id="op_rollback",
        project_id="prj_1",
        kind="single",
        edits=[{"record_id": "R2", "before_text": "old", "after_text": "new"}],
        before_file_sha256=before,
        after_file_sha256=after,
        status="prepared",
    )
    reconciled2 = store.reconcile_interrupted_operations("prj_1", before)
    assert reconciled2 == [{"op_id": "op_rollback", "status": "rolled_back"}]

    store.record_operation(
        op_id="op_conflict",
        project_id="prj_1",
        kind="bulk",
        edits=[{"record_id": "R3", "before_text": "old", "after_text": "new"}],
        before_file_sha256=before,
        after_file_sha256=after,
        status="prepared",
    )
    reconciled3 = store.reconcile_interrupted_operations("prj_1", "9" * 64)
    assert reconciled3 == [{"op_id": "op_conflict", "status": "conflict"}]


def test_file_write_lock_and_service_copy_filter(tmp_path: Path) -> None:
    xml_path = tmp_path / "mod.xml"
    with FileWriteLock(xml_path, timeout_sec=1.0):
        assert (tmp_path / ".modqa_write.lock").is_file()
        with pytest.raises(TimeoutError):
            with FileWriteLock(xml_path, timeout_sec=0.15):
                pass
    assert not (tmp_path / ".modqa_write.lock").exists()

    assert is_service_copy(tmp_path / ".qa_backups" / "mod.xml.bak") is True
    assert is_service_copy(tmp_path / ".qa_journal" / "run.jsonl") is True
    assert is_service_copy(tmp_path / "mod.xml.tmp") is True
    assert is_service_copy(tmp_path / ".qa_decisions.json") is True
    assert is_service_copy(xml_path) is False
    assert isinstance(default_projects_dir(), Path)
