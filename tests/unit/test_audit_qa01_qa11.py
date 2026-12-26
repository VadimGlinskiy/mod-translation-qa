from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from mod_translation_qa.cli import app
from mod_translation_qa.context.discovery import ContextDiscovery
from mod_translation_qa.core.models import EetRecord, Issue, IssueCategory, RecordIdentity, Severity
from mod_translation_qa.core.run_diff import compare_qa_runs

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _load_script(name: str):
    path = _REPO_ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rec(idx: int, form_id: str, edid: str, orig: str, trad: str, comment: str = "") -> EetRecord:
    return EetRecord(
        ordinal=idx,
        identity=RecordIdentity(grup="INFO", form_id=form_id, edid=edid, champ="NAM1", index="1"),
        original=orig,
        translation=trad,
        status="50",
        comment=comment,
        idstexte="",
        icon="",
        perso="",
        fields={},
        block_start=0,
        block_end=0,
        trad_tag_start=0,
        trad_tag_end=0,
        trad_content_start=0,
        trad_content_end=0,
        trad_self_closing=False,
    )


def test_qa01_unflagged_defaults_to_unverified_and_preserves_manual_labels() -> None:
    mod = _load_script("label_stage10_2_unflagged.py")
    raw = [
        {"corpus": "orden", "record_uid": "INFO|1|D1|NAM1|1", "record_ordinal": 10, "snapshot_sha256": "abc", "champ": "NAM1", "grup": "INFO"},
        {"corpus": "orden", "record_uid": "INFO|2|D2|NAM1|1", "record_ordinal": 20, "snapshot_sha256": "abc", "champ": "NAM1", "grup": "INFO"},
    ]
    existing = {
        ("INFO|2|D2|NAM1|1", 20): {
            "corpus": "orden",
            "record_uid": "INFO|2|D2|NAM1|1",
            "record_ordinal": 20,
            "label": "корректный перевод",
            "reviewer_provenance": "human_verified",
            "missed_defects": [],
        }
    }
    labeled = mod.label_unflagged_rows(raw, existing_by_key=existing)
    assert labeled[0]["label"] == "не проверено"
    assert labeled[0]["reviewer_provenance"] == "unreviewed"
    # Manual label preserved across re-run
    assert labeled[1]["label"] == "корректный перевод"
    assert labeled[1]["reviewer_provenance"] == "human_verified"


def test_qa02_exact_tp_fp_fn_tn_and_unverified_rows_do_not_change_matrix() -> None:
    mod = _load_script("compute_stage10_3_metrics.py")
    # Acceptance example: TP=2, FP=1, FN=1, TN=6 -> Precision=66.7%, Recall=66.7%, FPR=14.3%
    issues = [
        {"analyzer": "semantic", "rule_id": "negation_lost", "record_uid": "INFO|1|D1|NAM1|1", "label": "ошибка подтверждена", "reviewer_provenance": "human_verified"},
        {"analyzer": "semantic", "rule_id": "negation_lost", "record_uid": "INFO|2|D2|NAM1|1", "label": "ошибка подтверждена", "reviewer_provenance": "human_verified"},
        {"analyzer": "semantic", "rule_id": "negation_lost", "record_uid": "INFO|3|D3|NAM1|1", "label": "корректный перевод", "reviewer_provenance": "human_verified"},
    ]
    unflagged = [
        {"grup": "INFO", "champ": "NAM1", "edid": "U1", "original": "A", "translation": "Б", "stratum_weight": 1.0, "label": "ошибка подтверждена", "reviewer_provenance": "human_verified", "missed_defects": [{"analyzer": "semantic", "rule_id": "negation_lost"}]},
        *[
            {"grup": "INFO", "champ": "NAM1", "edid": f"T{i}", "original": "A", "translation": "Б", "stratum_weight": 1.0, "label": "корректный перевод", "reviewer_provenance": "human_verified", "missed_defects": []}
            for i in range(6)
        ],
    ]
    m1 = mod.compute_corpus_matrix(profile_id="oblivion", corpus="t", mode="standalone", issue_rows=issues, unflagged_rows=unflagged)[0]
    assert m1["counts"]["TP"] == 2
    assert m1["counts"]["FP"] == 1
    assert m1["counts"]["FN_raw"] == 1
    assert m1["counts"]["TN_raw"] == 6
    assert round(m1["precision"]["value"] * 100, 1) == 66.7
    assert round(m1["recall"]["value"] * 100, 1) == 66.7
    assert round(m1["fpr"]["value"] * 100, 1) == 14.3

    # Adding 100 unreviewed rows MUST NOT change TP/FP/FN/TN or metrics
    extra_unreviewed = [
        {"grup": "INFO", "champ": "NAM1", "edid": f"X{i}", "original": "A", "translation": "Б", "stratum_weight": 1.0, "label": "не проверено", "reviewer_provenance": "unreviewed", "missed_defects": []}
        for i in range(100)
    ]
    m2 = mod.compute_corpus_matrix(profile_id="oblivion", corpus="t", mode="standalone", issue_rows=issues, unflagged_rows=unflagged + extra_unreviewed)[0]
    assert m2["counts"]["unreviewed_unflagged_raw"] == 100
    assert m2["precision"]["value"] == m1["precision"]["value"]
    assert m2["recall"]["value"] == m1["recall"]["value"]
    assert m2["fpr"]["value"] == m1["fpr"]["value"]


def test_qa04_agent_issue_with_context_blocks_live_read_on_stale_snapshot(tmp_path: Path) -> None:
    xml = tmp_path / "mod.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>D1</EDID><INDEX>1</INDEX>'
        '<ORIGINAL>Hello %PCName!</ORIGINAL><TRADUIT>Привет!</TRADUIT><STATUS>50</STATUS></ESP>'
        '</DocumentElement>',
        encoding="utf-8",
    )
    cache_dir = tmp_path / "cache"
    runner = CliRunner()
    s_res = runner.invoke(
        app,
        ["agent", "summary", str(xml), "--profile", "oblivion", "--analyzers", "technical", "--no-language-tool", "--cache-dir", str(cache_dir)],
    )
    assert s_res.exit_code == 0, s_res.output
    summary = json.loads(s_res.output)
    run_id = summary["run_id"]
    issue_id = summary["issues"][0]["id"]

    # Mutate XML after summary
    xml.write_text(xml.read_text(encoding="utf-8").replace("Привет!", "Измененный текст!"), encoding="utf-8")

    i_res = runner.invoke(
        app,
        ["agent", "issue", str(xml), "--run-id", run_id, "--issue-id", issue_id, "--with-context", "--profile", "oblivion", "--cache-dir", str(cache_dir)],
    )
    assert i_res.exit_code == 0, i_res.output
    payload = json.loads(i_res.output)
    assert payload.get("historical") is True
    assert payload.get("patch_template") is None
    assert "Измененный текст!" not in json.dumps(payload, ensure_ascii=False)


def test_qa08_discovery_isolates_winerror_1920_on_unrelated_entry(tmp_path: Path) -> None:
    xml = tmp_path / "mod.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>D1</EDID><INDEX>1</INDEX>'
        '<ORIGINAL>Hi</ORIGINAL><TRADUIT>Привет</TRADUIT><STATUS>50</STATUS></ESP></DocumentElement>',
        encoding="utf-8",
    )
    bad_sock = tmp_path / "socket_dead"
    bad_sock.write_text("", encoding="utf-8")

    orig_is_file = Path.is_file

    def fake_is_file(self: Path) -> bool:
        if self.name == "socket_dead":
            raise OSError(1920, "The file cannot be accessed by the system")
        return orig_is_file(self)

    with patch.object(Path, "is_file", fake_is_file):
        ctx = ContextDiscovery().discover(xml)
    assert any("socket_dead" in w for w in ctx.warnings)


def test_qa09_discovery_does_not_leak_sibling_parent_glossaries(tmp_path: Path) -> None:
    parent = tmp_path / "shared_parent"
    parent.mkdir()
    (parent / "GLOSSARY.md").write_text("| EN | RU |\n|---|---|\n| Sword | Чужой меч |\n", encoding="utf-8")
    mod_dir = parent / "my_mod"
    mod_dir.mkdir()
    xml = mod_dir / "my_mod.xml"
    xml.write_text('<?xml version="1.0" encoding="utf-8"?><DocumentElement></DocumentElement>', encoding="utf-8")

    ctx = ContextDiscovery().discover(xml)
    assert not any(e.canonical == "Чужой меч" for e in ctx.glossary)


def test_qa10_qa11_run_diff_never_closes_deleted_or_unavailable_issues() -> None:
    r_stay = _rec(0, "01000001", "D1", "Hi", "Привет")
    r_del = _rec(1, "01000002", "D2", "Bye", "Пока")
    r_chg = _rec(2, "01000003", "D3", "Go", "Иди")
    r_chg_new = _rec(2, "01000003", "D3", "Go", "Ступай")
    r_new = _rec(3, "01000004", "D4", "New", "Новое")

    i_del = Issue(issue_id="1", record_id=r_del.record_id, record_uid=r_del.record_uid, analyzer="technical", rule_id="copied_original", severity=Severity.WARNING, category=IssueCategory.TECHNICAL, message="m", original_text="Bye", translated_text="Пока")
    i_unavail = Issue(issue_id="2", record_id=r_stay.record_id, record_uid=r_stay.record_uid, analyzer="grammar", rule_id="lt_spelling", severity=Severity.WARNING, category=IssueCategory.GRAMMAR, message="m", original_text="Hi", translated_text="Привет")

    comp = compare_qa_runs(
        old_records=[r_stay, r_del, r_chg],
        new_records=[r_stay, r_chg_new, r_new],
        old_issues=[i_del, i_unavail],
        new_issues=[],
        new_analyzer_status={"technical": "ok", "grammar": "unavailable"},
    )
    assert comp.records.unchanged == [r_stay.record_uid]
    assert comp.records.changed == [r_chg.record_uid]
    assert comp.records.new == [r_new.record_uid]
    assert comp.records.removed == [r_del.record_uid]
    # Both issues MUST be unrechecked, NOT resolved!
    assert len(comp.issues.resolved) == 0
    assert len(comp.issues.unrechecked) == 2
    assert comp.recheck_scope == {r_chg.record_uid, r_new.record_uid}
