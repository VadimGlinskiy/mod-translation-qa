"""Regression tests for QA-FIX-01, QA-FIX-02, QA-FIX-04, QA-FIX-05, and QA-FIX-06."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mod_translation_qa.services.validation import cache_key_for_run
from mod_translation_qa.worker.server import ServiceError, WorkerServer

MINI_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>DialA</EDID><CHAMP>NAM1</CHAMP>"
    "<INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Hello %PCName!</ORIGINAL><TRADUIT>Привет!</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _open_worker(tmp_path: Path) -> tuple[WorkerServer, Path]:
    xml = tmp_path / "mini_mod.xml"
    xml.write_text(MINI_XML, encoding="utf-8")
    ws = WorkerServer()
    ws._project_open({"xml_path": str(xml), "profile_id": "oblivion", "project_dir": str(tmp_path / "proj")})
    return ws, xml


def test_qa_fix_01_import_json_invalidates_cache_key(tmp_path: Path) -> None:
    ws, xml = _open_worker(tmp_path)
    # 1. Run technical (finds missing %PCName marker)
    tech1 = ws._check_start({"analyzers": ["technical"]})
    assert tech1["cache_hit"] is False
    assert tech1["summary"]["total"] >= 1
    assert ws.last_cache_key != ""

    # 2. Export a clean semantic report JSON
    sem = ws._check_start({"analyzers": ["semantic"]})
    sem_path = tmp_path / "semantic.json"
    ws._report_export({"format": "json", "output_path": str(sem_path)})
    assert sem["summary"]["total"] == 0

    # 3. Run technical again (caches technical key)
    tech2 = ws._check_start({"analyzers": ["technical"]})
    assert tech2["summary"]["total"] >= 1
    assert ws.last_cache_key != ""

    # 4. Import semantic JSON -> must clear last_cache_key!
    ws._report_import_json({"report_path": str(sem_path)})
    assert ws.last_cache_key == ""

    # 5. Re-request technical WITHOUT force -> MUST re-run (not return semantic's 0!)
    tech3 = ws._check_start({"analyzers": ["technical"]})
    assert tech3["cache_hit"] is False
    assert tech3["summary"]["total"] == tech1["summary"]["total"]


def test_qa_fix_02_plan_recheck_delegates_to_incremental_planner(tmp_path: Path) -> None:
    ws, _ = _open_worker(tmp_path)
    p_typo = ws._plan_recheck("typo", {"r1"})
    assert p_typo.mode == "subset"
    assert p_typo.record_ids == {"r1"}

    p_name = ws._plan_recheck("name", {"r1"})
    assert p_name.mode == "full_project"

    p_dict = ws._plan_recheck("profile_or_dict", set(), affected_analyzers={"terminology"})
    assert p_dict.mode == "full_analyzer"
    assert p_dict.analyzers == {"terminology"}


def test_qa_fix_04_cache_key_tracks_dict_decisions_and_lt() -> None:
    base = cache_key_for_run(profile_id="skyrim", file_sha256="abc", analyzers=["spelling"])
    diff_dict = cache_key_for_run(profile_id="skyrim", file_sha256="abc", analyzers=["spelling"], dict_sha256="d1")
    diff_dec = cache_key_for_run(profile_id="skyrim", file_sha256="abc", analyzers=["spelling"], decisions_sha256="dec1")
    diff_lt = cache_key_for_run(profile_id="skyrim", file_sha256="abc", analyzers=["spelling"], lt_available=True)
    assert len({base, diff_dict, diff_dec, diff_lt}) == 4


def test_qa_fix_05_stale_result_blocks_cache_hit_and_fresh_export(tmp_path: Path) -> None:
    ws, _ = _open_worker(tmp_path)
    r1 = ws._check_start({"analyzers": ["technical"]})
    assert r1["cache_hit"] is False
    ws._result_stale = True
    with pytest.raises(ServiceError) as exc:
        ws._report_export({"format": "json", "output_path": str(tmp_path / "out.json"), "require_fresh": True})
    assert exc.value.code == "conflict"
    r2 = ws._check_start({"analyzers": ["technical"]})
    assert r2["cache_hit"] is False
