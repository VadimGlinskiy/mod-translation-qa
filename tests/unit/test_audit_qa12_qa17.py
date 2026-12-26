"""Tests for re-audit tasks QA12-QA17."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mod_translation_qa.agent_api import save_run_snapshot
from mod_translation_qa.ai.budget import plan_token_window
from mod_translation_qa.ai.cache import review_cache_key
from mod_translation_qa.ai.reviewer import AiReviewer
from mod_translation_qa.cli import app
from mod_translation_qa.core.models import (
    DocumentInfoModel,
    EetRecord,
    Issue,
    IssueCategory,
    QaRunResult,
    QaStatus,
    RecordIdentity,
    Severity,
)
from mod_translation_qa.core.run_diff import compare_run_results
from mod_translation_qa.profiles.loader import load_profile
from mod_translation_qa.storage.decisions import compare_qa_runs as storage_compare_qa_runs

runner = CliRunner()


class _RecordingProvider:
    def __init__(self, record_id: str) -> None:
        self.calls: list[tuple[str, str]] = []
        self._record_id = record_id

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return json.dumps(
            {
                "record_id": self._record_id,
                "verdict": "ok",
                "issues": [],
                "summary": "ok",
            },
            ensure_ascii=False,
        )


def _make_record() -> EetRecord:
    return EetRecord(
        ordinal=0,
        identity=RecordIdentity(grup="INFO", form_id="0001", edid="dlg01", champ="NAM1", index="0"),
        original="Hello friend",
        translation="Привет друг",
        status="50",
        comment="",
        idstexte="",
        icon="",
        perso="Guard",
        fields={},
        block_start=0,
        block_end=10,
        trad_tag_start=0,
        trad_tag_end=10,
        trad_content_start=0,
        trad_content_end=10,
        trad_self_closing=False,
    )


def _make_issue(
    issue_id: str,
    *,
    file_path: str = "D:/Mods/ModA.xml",
    record_uid: str = "INFO|0001|dlg01|NAM1|0",
    analyzer: str = "spell",
    rule_id: str = "lt_spelling",
    fragment: str = "привет",
    translated_text: str = "привет мир",
    start: int | None = 0,
    end: int | None = 6,
    evidence: list[str] | None = None,
) -> Issue:
    return Issue(
        issue_id=issue_id,
        record_uid=record_uid,
        record_id=record_uid,
        file_path=file_path,
        analyzer=analyzer,
        rule_id=rule_id,
        category=IssueCategory.SPELLING,
        severity=Severity.WARNING,
        message="msg",
        original_text="hello",
        translated_text=translated_text,
        original_fragment=fragment,
        fragment_start=start,
        fragment_end=end,
        evidence=evidence if evidence is not None else [f"ev_{issue_id}"],
    )


def _make_run(
    run_id: str,
    issues: list[Issue],
    *,
    analyzer_status: dict[str, str] | None = None,
    coverage: dict | None = None,
) -> QaRunResult:
    return QaRunResult(
        run_id=run_id,
        engine_version="0.1.0",
        profile_id="oblivion",
        profile_version="1.0",
        file_path="D:/Mods/ModA.xml",
        file_sha256="a" * 64,
        started_at="2026-01-01T00:00:00Z",
        finished_at="2026-01-01T00:00:01Z",
        duration_seconds=1.0,
        document=DocumentInfoModel(
            path="D:/Mods/ModA.xml",
            size_bytes=100,
            encoding="cp1251",
            bom=False,
            newline="\n",
            record_count=1,
            root_tag="SSTXMLRessources",
        ),
        status=QaStatus.ISSUES_FOUND if issues else QaStatus.PASSED,
        score=90.0,
        issues=issues,
        analyzer_status=analyzer_status or {"spell": "ok"},
        coverage=coverage or {"complete_check": True, "limitations": []},
    )


def test_qa12_review_prepared_sends_exact_messages_and_excludes_unselected_evidence() -> None:
    record = _make_record()
    profile = load_profile("oblivion")
    i1 = _make_issue("qai_1", evidence=["QUOTE_ALPHA"])
    i2 = _make_issue("qai_2", evidence=["QUOTE_BETA"])
    i3 = _make_issue("qai_3", evidence=["QUOTE_GAMMA"])

    provider = _RecordingProvider(record.record_id)
    reviewer = AiReviewer(provider)

    # Preview only the selected issue (i2)
    sys_prompt, usr_prompt = reviewer.request(record, [i2], profile)
    assert "QUOTE_BETA" in usr_prompt
    assert "QUOTE_ALPHA" not in usr_prompt
    assert "QUOTE_GAMMA" not in usr_prompt
    assert i1.issue_id != i2.issue_id and i3.issue_id != i2.issue_id

    # review_prepared must send exact previewed messages character-for-character
    reviewer.review_prepared(record, sys_prompt, usr_prompt)
    assert len(provider.calls) == 1
    assert provider.calls[0] == (sys_prompt, usr_prompt)

    # Verify unknown/excluded evidence label is rejected
    class _BadEvidenceProvider:
        def complete(self, _s: str, _u: str) -> str:
            return json.dumps(
                {
                    "record_id": record.record_id,
                    "verdict": "error",
                    "issues": [
                        {
                            "rule_id": "lt_spelling",
                            "severity": "warning",
                            "fragment": "Привет",
                            "explanation": "bad",
                            "evidence": ["QUOTE_ALPHA"],
                            "confidence": 0.9,
                        }
                    ],
                },
                ensure_ascii=False,
            )

    with pytest.raises(ValueError, match="unknown evidence labels"):
        AiReviewer(_BadEvidenceProvider()).review_prepared(record, sys_prompt, usr_prompt)


def test_qa13_token_window_no_double_counting_and_oversized_rejected() -> None:
    sys_prompt = "System instructions."
    user_prompt = "x" * 1000
    plan_ok = plan_token_window(
        instructions=sys_prompt,
        schema_text="",
        original="",
        translation="",
        evidence_items=[user_prompt],
        window_tokens=4096,
    )
    assert plan_ok.fits is True

    huge_prompt = "я" * 20_000
    plan_big = plan_token_window(
        instructions=sys_prompt,
        schema_text="",
        original="",
        translation="",
        evidence_items=[huge_prompt],
        window_tokens=4096,
    )
    assert plan_big.fits is False


def test_qa14_cache_key_v2_isolates_selection_model_params_and_evidence() -> None:
    k_a1 = review_cache_key(
        "sys",
        "usr_A",
        provider="openai-compatible",
        model="m1",
        base_url="http://localhost:1234/v1",
        selected_issue_ids=["qai_A"],
        params={"context_window": 4096},
    )
    k_b = review_cache_key(
        "sys",
        "usr_B",
        provider="openai-compatible",
        model="m1",
        base_url="http://localhost:1234/v1",
        selected_issue_ids=["qai_B"],
        params={"context_window": 4096},
    )
    k_a2 = review_cache_key(
        "sys",
        "usr_A",
        provider="openai-compatible",
        model="m1",
        base_url="http://localhost:1234/v1/",
        selected_issue_ids=["qai_A"],
        params={"context_window": 4096},
    )
    k_model = review_cache_key(
        "sys",
        "usr_A",
        provider="openai-compatible",
        model="m2",
        base_url="http://localhost:1234/v1",
        selected_issue_ids=["qai_A"],
        params={"context_window": 4096},
    )
    k_param = review_cache_key(
        "sys",
        "usr_A",
        provider="openai-compatible",
        model="m1",
        base_url="http://localhost:1234/v1",
        selected_issue_ids=["qai_A"],
        params={"context_window": 8192},
    )
    k_ev = review_cache_key(
        "sys",
        "usr_A_changed_evidence",
        provider="openai-compatible",
        model="m1",
        base_url="http://localhost:1234/v1",
        selected_issue_ids=["qai_A"],
        params={"context_window": 4096},
    )
    assert k_a1 == k_a2
    assert len({k_a1, k_b, k_model, k_param, k_ev}) == 5


def test_qa15_qa16_unified_run_diff_and_repeated_book_occurrences() -> None:
    old_text = "В начале главы была ошыбка в первом абзаце.\n\nПотом снова ошыбка во втором абзаце."
    new_text = (
        "В начале главы была ошибка в первом абзаце.\n\n"
        "Новый длинный абзац вставлен перед вторым местом.\n\n"
        "Потом снова ошыбка во втором абзаце."
    )
    old_i1 = _make_issue(
        "old_1",
        record_uid="BOOK|0001|bk1|DESC|0",
        fragment="ошыбка",
        translated_text=old_text,
        start=old_text.find("ошыбка"),
        end=old_text.find("ошыбка") + len("ошыбка"),
    )
    old_second_pos = old_text.rfind("ошыбка")
    old_i2 = _make_issue(
        "old_2",
        record_uid="BOOK|0001|bk1|DESC|0",
        fragment="ошыбка",
        translated_text=old_text,
        start=old_second_pos,
        end=old_second_pos + len("ошыбка"),
    )
    new_pos = new_text.find("ошыбка")
    new_i2 = _make_issue(
        "new_2",
        record_uid="BOOK|0001|bk1|DESC|0",
        fragment="ошыбка",
        translated_text=new_text,
        start=new_pos,
        end=new_pos + len("ошыбка"),
    )

    prev_run = _make_run("run_old", [old_i1, old_i2])
    curr_run = _make_run("run_new", [new_i2])

    r_core = compare_run_results(prev_run, curr_run)
    r_storage = storage_compare_qa_runs(prev_run, curr_run)
    assert r_core == r_storage
    assert r_core["counts"] == {"new": 0, "remaining": 1, "resolved": 1, "unverified": 0}
    assert r_core["resolved"][0]["fragment_start"] == old_i1.fragment_start
    assert r_core["remaining"][0]["fragment_start"] == new_i2.fragment_start

    cross_old = _make_run("r1", [_make_issue("a", file_path="D:/Mods/ModA.xml")])
    cross_new = _make_run("r2", [_make_issue("b", file_path="D:/Mods/ModB.xml")])
    cross_diff = compare_run_results(cross_old, cross_new)
    assert cross_diff["counts"] == {"new": 1, "remaining": 0, "resolved": 1, "unverified": 0}


def test_qa15_disabled_analyzer_marks_unverified_not_resolved() -> None:
    prev_run = _make_run("r_prev", [_make_issue("i1", analyzer="languagetool")], analyzer_status={"languagetool": "ok"})
    curr_run = _make_run("r_curr", [], analyzer_status={"languagetool": "disabled"})
    diff = compare_run_results(prev_run, curr_run)
    assert diff["counts"] == {"new": 0, "remaining": 0, "resolved": 0, "unverified": 1}
    assert diff["unverified"][0]["reason"] == "analyzer_not_run_or_unavailable"


def test_qa17_cli_agent_compare_json_text_and_missing_run(tmp_path: Path) -> None:
    cache_dir = tmp_path / "runs"
    prev_run = _make_run("run_v1", [_make_issue("i1", fragment="ошибка1"), _make_issue("i2", fragment="ошибка2")])
    curr_run = _make_run("run_v2", [_make_issue("i2_new", fragment="ошибка2"), _make_issue("i3_new", fragment="ошибка3")])
    save_run_snapshot(prev_run, cache_dir=cache_dir)
    save_run_snapshot(curr_run, cache_dir=cache_dir)

    res_json = runner.invoke(
        app,
        ["agent", "compare", "--old-run", "run_v1", "--new-run", "run_v2", "--cache-dir", str(cache_dir), "--json"],
    )
    assert res_json.exit_code == 0, res_json.stdout
    data = json.loads(res_json.stdout)
    assert data["counts"] == {"new": 1, "remaining": 1, "resolved": 1, "unverified": 0}

    res_txt = runner.invoke(
        app,
        ["agent", "compare", "--old-run", "run_v1", "--new-run", "run_v2", "--cache-dir", str(cache_dir), "--no-json"],
    )
    assert res_txt.exit_code == 0
    assert "new=1 remaining=1 resolved=1 unverified=0" in res_txt.stdout

    res_missing = runner.invoke(
        app,
        ["agent", "compare", "--old-run", "does_not_exist", "--new-run", "run_v2", "--cache-dir", str(cache_dir)],
    )
    assert res_missing.exit_code == 2
    err = json.loads(res_missing.output)
    assert err["status"] == "not_found"
