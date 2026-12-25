from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.core.engine import QAEngine


def _make_xml(path: Path, rows: list[tuple[str, str, str]]) -> Path:
    parts = ['<?xml version="1.0" standalone="yes"?><DocumentElement>']
    for idx, (edid, orig, trad) in enumerate(rows, 1):
        parts.append(
            f'<ESP><ID>010000{idx:02X}</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP>'
            f'<EDID>{edid}</EDID><INDEX>0</INDEX>'
            f'<ORIGINAL>{escape(orig)}</ORIGINAL><TRADUIT>{escape(trad)}</TRADUIT><STATUS>50</STATUS></ESP>'
        )
    parts.append("</DocumentElement>")
    path.write_text("\n".join(parts), encoding="utf-8-sig")
    return path


def test_x07_condition_direction_action_direction_word_numbers_and_antonyms(tmp_path: Path) -> None:
    xml_path = _make_xml(
        tmp_path / "x07.xml",
        [
            ("FlipBound", "Bring at least 5 pelts.", "Принеси не более 5 шкур."),
            ("ValidBound", "Bring at least 5 pelts.", "Принеси не менее 5 шкур."),
            ("FlipAction", "Give the ring to the guard.", "Получи кольцо у стражника."),
            ("ValidAction", "Give the ring to the guard.", "Отдай кольцо стражнику."),
            ("NumberAsWord", "Bring 5 apples.", "Принеси пять яблок."),
            ("AntonymNeg", "It is not possible.", "Это невозможно."),
        ],
    )
    result = QAEngine(profile="oblivion").check_project(xml_path, analyzers={"semantic"}, progress=False)
    by_edid: dict[str, set[str]] = {}
    for issue in result.issues:
        edid = issue.record_id.split(":")[2]
        by_edid.setdefault(edid, set()).add(issue.rule_id)

    assert "condition_direction_mismatch" in by_edid.get("FlipBound", set())
    assert "condition_direction_mismatch" not in by_edid.get("ValidBound", set())
    assert "action_direction_mismatch" in by_edid.get("FlipAction", set())
    assert "action_direction_mismatch" not in by_edid.get("ValidAction", set())
    assert "number_mismatch" not in by_edid.get("NumberAsWord", set())
    assert "negation_lost" not in by_edid.get("AntonymNeg", set())
