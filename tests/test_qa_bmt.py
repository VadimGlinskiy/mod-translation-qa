"""Tests for QA-BMT-01, 02, 03, 04, and 07 exchange contracts."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mod_translation_qa.autofix.patch_export import export_versioned_patch
from mod_translation_qa.core.models import FixProposal
from mod_translation_qa.integrations.qa_export import (
    QaExportError,
    extract_approved_terms,
    extract_npc_context_map,
    load_qa_export,
    validate_qa_export_bundle,
)


def _write_bundle(base: Path, *, schema: str = "1.0", game: str = "oblivion", project_id: str = "pid_1", rev: str = "sha_1", scope: str = "full") -> Path:
    exp = base / "exports" / "qa"
    exp.mkdir(parents=True, exist_ok=True)
    (exp / "manifest.json").write_text(
        json.dumps({"schema_version": schema, "game": game, "project_id": project_id, "translation_revision": rev, "scope": scope}),
        encoding="utf-8",
    )
    (exp / "records.jsonl").write_text(json.dumps({"record_id": "INFO:1:Dial:NAM1:0", "source": "bdd"}) + "\n", encoding="utf-8")
    (exp / "terminology.jsonl").write_text("", encoding="utf-8")
    (exp / "decisions.jsonl").write_text(
        json.dumps({"orig": "Iron Key", "trad": "Железный ключ", "status": "approved"}) + "\n"
        + json.dumps({"orig": "Guard", "trad": "Стражник", "status": "deferred"}) + "\n",
        encoding="utf-8",
    )
    (exp / "context.jsonl").write_text(
        json.dumps({"record_id": "INFO:1:Dial:NAM1:0", "speaker": "NPC_Guard", "quest": "MQ01"}) + "\n",
        encoding="utf-8",
    )
    return base


def test_qa_bmt_01_02_validate_bundle_and_partial_scope(tmp_path: Path) -> None:
    root = _write_bundle(tmp_path / "full")
    bundle = load_qa_export(root)
    ok = validate_qa_export_bundle(bundle, expected_game="oblivion", expected_project_id="pid_1", expected_xml_sha256="sha_1")
    assert ok["ok"] is True
    assert ok["full_release_eligible"] is True

    bad = validate_qa_export_bundle(bundle, expected_game="skyrim", expected_project_id="pid_2", expected_xml_sha256="sha_other")
    assert bad["ok"] is False
    assert set(bad["issues"]) == {"profile_mismatch:oblivion!=skyrim", "project_id_mismatch:pid_1!=pid_2", "stale_translation_revision"}

    partial_root = _write_bundle(tmp_path / "partial", scope="entity")
    p_res = validate_qa_export_bundle(load_qa_export(partial_root), expected_game="oblivion")
    assert p_res["ok"] is True
    assert p_res["is_partial"] is True
    assert p_res["full_release_eligible"] is False

    future_root = _write_bundle(tmp_path / "future", schema="2.0")
    with pytest.raises(QaExportError):
        load_qa_export(future_root)

    non_numeric_root = _write_bundle(tmp_path / "bad_schema", schema="abc")
    with pytest.raises(QaExportError):
        load_qa_export(non_numeric_root)


def test_qa_bmt_03_07_approved_terms_and_context_map(tmp_path: Path) -> None:
    bundle = load_qa_export(_write_bundle(tmp_path))
    approved = extract_approved_terms(bundle)
    assert len(approved) == 1
    assert approved[0]["orig"] == "Iron Key"

    ctx = extract_npc_context_map(bundle)
    assert ctx["INFO:1:Dial:NAM1:0"]["speaker"] == "NPC_Guard"
    assert ctx["INFO:1:Dial:NAM1:0"]["confirmed"] is True


def test_qa_bmt_04_versioned_patch_export(tmp_path: Path) -> None:
    prop = FixProposal(
        issue_id="iss_1",
        record_id="INFO:1:Dial:NAM1:0",
        record_ordinal=0,
        analyzer="technical",
        rule_id="space_before_punct",
        level="safe",
        confidence=1.0,
        fragment_start=6,
        fragment_end=8,
        before_fragment=" !",
        after_fragment="!",
        before_text="Привет !",
        after_text="Привет!",
    )
    out_path, payload = export_versioned_patch(
        proposals=[prop],
        output_path=tmp_path / "patch_v2.json",
        project_id="pid_1",
        qa_run_id="run_1",
    )
    assert out_path.is_file()
    assert payload["schema_version"] == "2"
    assert len(payload["corrections"]) == 1
