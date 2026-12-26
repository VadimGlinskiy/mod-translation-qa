from __future__ import annotations

import hashlib
import json
from pathlib import Path

from typer.testing import CliRunner

from mod_translation_qa.cli import app


def _write_mod(path: Path, trad: str) -> str:
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?><DocumentElement>'
        '<ESP><ID>01000001</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP><EDID>OrgurLine</EDID><INDEX>1</INDEX>'
        '<COMMENTAIRE>NPC : Orgur</COMMENTAIRE>'
        f'<ORIGINAL>I was ready.</ORIGINAL><TRADUIT>{trad}</TRADUIT><STATUS>50</STATUS></ESP>'
        '</DocumentElement>',
        encoding="utf-8",
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_check(runner: CliRunner, xml: Path) -> list[dict]:
    out_json = xml.parent / "report.json"
    res = runner.invoke(
        app,
        ["check", str(xml), "--profile", "oblivion", "--analyzers", "context_plot", "--no-language-tool", "--report", "json", "--output", str(out_json), "--quiet"],
    )
    assert res.exit_code in (0, 2), res.output
    data = json.loads(out_json.read_text(encoding="utf-8"))
    return data["issues"]


def test_qa07_end_to_end_cli_lore_fact_to_report(tmp_path: Path) -> None:
    runner = CliRunner()

    # 1. Confirmed contradiction -> emits advisory gender_change with exact quotes & source; XML unchanged
    d1 = tmp_path / "case_contradiction"
    d1.mkdir()
    x1 = d1 / "mod.xml"
    sha_before = _write_mod(x1, "Я был готов.")
    (d1 / "PLOT_SUMMARY.md").write_text(
        "Обычная свободная заметка не становится каноном.\n"
        "gender: subject=Orgur; attribute=gender; value=female\n",
        encoding="utf-8",
    )
    issues1 = _run_check(runner, x1)
    assert len(issues1) == 1
    assert issues1[0]["rule_id"] == "gender_change"
    assert issues1[0]["severity"] in ("info", "warning")
    assert "PLOT_SUMMARY.md" in issues1[0]["message"]
    assert "I was ready." in issues1[0]["message"]
    assert "Я был" in issues1[0]["message"]
    assert hashlib.sha256(x1.read_bytes()).hexdigest() == sha_before

    # 2. Agreeing fact -> zero issues
    d2 = tmp_path / "case_agree"
    d2.mkdir()
    x2 = d2 / "mod.xml"
    _write_mod(x2, "Я была готова.")
    (d2 / "PLOT_SUMMARY.md").write_text("gender: subject=Orgur; attribute=gender; value=female\n", encoding="utf-8")
    assert _run_check(runner, x2) == []

    # 3. Conflicting equally reliable sources -> abstains (zero discrepancy issues)
    d3 = tmp_path / "case_conflict"
    d3.mkdir()
    x3 = d3 / "mod.xml"
    _write_mod(x3, "Я был готов.")
    (d3 / "PLOT_SUMMARY.md").write_text(
        "gender: subject=Orgur; attribute=gender; value=female\n"
        "gender: subject=Orgur; attribute=gender; value=male\n",
        encoding="utf-8",
    )
    assert _run_check(runner, x3) == []

    # 4. No context (or free prose only) -> zero issues
    d4 = tmp_path / "case_no_context"
    d4.mkdir()
    x4 = d4 / "mod.xml"
    _write_mod(x4, "Я был готов.")
    (d4 / "PLOT_SUMMARY.md").write_text("Кажется, Оргур женщина.\n", encoding="utf-8")
    assert _run_check(runner, x4) == []
