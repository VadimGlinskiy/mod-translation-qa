from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

from typer.testing import CliRunner

from mod_translation_qa.cli import app

runner = CliRunner()


def test_q06_q07_agent_summary_caches_run_paginates_and_detects_stale_xml(tmp_path: Path) -> None:
    xml_path = tmp_path / "q06.xml"
    cache_dir = tmp_path / "cache"
    parts = ['<?xml version="1.0" standalone="yes"?><DocumentElement>']
    for i in range(1, 7):
        parts.append(
            f'<ESP><ID>010000{i:02X}</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP>'
            f'<EDID>E{i}</EDID><INDEX>0</INDEX>'
            f'<ORIGINAL>{escape(f"Wait {i}!")}</ORIGINAL><TRADUIT>{escape(f"Стой {i} !")}</TRADUIT><STATUS>50</STATUS></ESP>'
        )
    parts.append("</DocumentElement>")
    xml_path.write_text("\n".join(parts), encoding="utf-8-sig")

    # 1) First summary runs analysis once, saves snapshot, returns page 1 (2 of 6)
    r1 = runner.invoke(
        app,
        ["agent", "summary", str(xml_path), "-p", "oblivion", "--analyzers", "technical", "--limit", "2", "--offset", "0", "--cache-dir", str(cache_dir)],
    )
    assert r1.exit_code == 0, r1.output
    p1 = json.loads(r1.output)
    run_id = p1["run_id"]
    assert p1["issue_count"] == 6
    assert p1["page"] == {"offset": 0, "limit": 2, "returned": 2, "next_offset": 2}

    # 2) Second page via --run-id reads saved snapshot without re-running analyzers
    r2 = runner.invoke(
        app,
        ["agent", "summary", str(xml_path), "--run-id", run_id, "--limit", "2", "--offset", "2", "--cache-dir", str(cache_dir)],
    )
    assert r2.exit_code == 0, r2.output
    p2 = json.loads(r2.output)
    assert p2["run_id"] == run_id
    assert p2["page"]["returned"] == 2
    assert p2["page"]["next_offset"] == 4
    assert p1["issues"][0]["id"] != p2["issues"][0]["id"]

    # 3) agent issue via --run-id returns exact issue from snapshot
    first_id = p1["issues"][0]["id"]
    ri = runner.invoke(
        app,
        ["agent", "issue", str(xml_path), "--issue-id", first_id, "--run-id", run_id, "--cache-dir", str(cache_dir)],
    )
    assert ri.exit_code == 0, ri.output
    iss_data = json.loads(ri.output)
    assert iss_data["issue"]["id"] == first_id
    assert not iss_data.get("historical")

    # 4) Modifying XML marks saved run as historical/stale
    xml_path.write_text(xml_path.read_text(encoding="utf-8-sig").replace("Стой 1 !", "Стой 1!"), encoding="utf-8-sig")
    ri_stale = runner.invoke(
        app,
        ["agent", "issue", str(xml_path), "--issue-id", first_id, "--run-id", run_id, "--cache-dir", str(cache_dir)],
    )
    assert ri_stale.exit_code == 0, ri_stale.output
    assert json.loads(ri_stale.output).get("historical") is True
