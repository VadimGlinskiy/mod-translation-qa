from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.agent_api import group_issues_by_defect, summary_payload
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import Issue, IssueCategory, Severity


def test_x08_groups_overlapping_signals_and_keeps_independent_defects_separate() -> None:
    # 3 signals on the SAME span [0, 5) -> 1 defect group with 3 signals
    # 1 independent signal on [12, 16) -> 2nd defect group with 1 signal
    issues = [
        Issue(
            record_id="INFO:1:E1:NAM1:0", record_uid="INFO|1|E1|NAM1|0", record_ordinal=0,
            analyzer="technical", rule_id="rule_a", severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL, message="sig A", original_fragment="hello",
            fragment_start=0, fragment_end=5, file_path="a.xml",
        ),
        Issue(
            record_id="INFO:1:E1:NAM1:0", record_uid="INFO|1|E1|NAM1|0", record_ordinal=0,
            analyzer="spelling", rule_id="rule_b", severity=Severity.ERROR,
            category=IssueCategory.SPELLING, message="sig B", original_fragment="hello",
            fragment_start=0, fragment_end=5, file_path="a.xml",
        ),
        Issue(
            record_id="INFO:1:E1:NAM1:0", record_uid="INFO|1|E1|NAM1|0", record_ordinal=0,
            analyzer="style", rule_id="rule_c", severity=Severity.INFO,
            category=IssueCategory.STYLE, message="sig C", original_fragment="ell",
            fragment_start=1, fragment_end=4, file_path="a.xml",
        ),
        Issue(
            record_id="INFO:1:E1:NAM1:0", record_uid="INFO|1|E1|NAM1|0", record_ordinal=0,
            analyzer="technical", rule_id="space_before_punctuation", severity=Severity.WARNING,
            category=IssueCategory.TECHNICAL, message="independent", original_fragment=" !",
            fragment_start=12, fragment_end=14, file_path="a.xml",
        ),
    ]
    groups = group_issues_by_defect(issues, {}, "0" * 64)
    assert len(groups) == 2
    assert len(groups[0]["signals"]) == 3
    assert set(groups[0]["rules"]) == {"rule_a", "rule_b", "rule_c"}
    assert groups[0]["severity"] == "error"
    assert len(groups[1]["signals"]) == 1
    assert groups[1]["rules"] == ["space_before_punctuation"]


def test_x08_deterministic_order_and_pagination_across_repeated_runs(tmp_path: Path) -> None:
    xml_path = tmp_path / "x08.xml"
    rows = [
        ("E1", "Hello!", "Привет !"),
        ("E2", "Really?", "Правда ?"),
        ("E3", "Wait!", "Стой !"),
        ("E4", "What?", "Что ?"),
        ("E5", "Stop!", "Стоп !"),
    ]
    parts = ['<?xml version="1.0" standalone="yes"?><DocumentElement>']
    for i, (edid, orig, trad) in enumerate(rows, 1):
        parts.append(
            f'<ESP><ID>010000{i:02X}</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP>'
            f'<EDID>{edid}</EDID><INDEX>0</INDEX>'
            f'<ORIGINAL>{escape(orig)}</ORIGINAL><TRADUIT>{escape(trad)}</TRADUIT><STATUS>50</STATUS></ESP>'
        )
    parts.append("</DocumentElement>")
    xml_path.write_text("\n".join(parts), encoding="utf-8-sig")

    engine = QAEngine(profile="oblivion")
    r1 = engine.check_project(xml_path, analyzers={"technical"}, progress=False)
    r2 = engine.check_project(xml_path, analyzers={"technical"}, progress=False)

    assert [(i.record_id, i.rule_id, i.fragment_start) for i in r1.issues] == [
        (i.record_id, i.rule_id, i.fragment_start) for i in r2.issues
    ]

    # Paginate 5 issues with page size 2 -> 2 + 2 + 1 with zero gaps
    p1 = summary_payload(r1, limit=2, offset=0)
    p2 = summary_payload(r1, limit=2, offset=2)
    p3 = summary_payload(r1, limit=2, offset=4)
    assert p1["page"]["next_offset"] == 2
    assert p2["page"]["next_offset"] == 4
    assert p3["page"]["next_offset"] is None
    paged_ids = [i["id"] for p in (p1, p2, p3) for i in p["issues"]]
    assert len(paged_ids) == len(r1.issues)
    assert len(set(paged_ids)) == len(r1.issues)
