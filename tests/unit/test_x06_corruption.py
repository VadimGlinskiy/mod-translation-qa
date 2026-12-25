from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import AutofixLevel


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


def test_x06_detects_corruption_and_ignores_valid_punctuation_names_and_ciphers(tmp_path: Path) -> None:
    mojibake = "Привет".encode("utf-8").decode("cp1251", errors="replace")
    xml_path = _make_xml(
        tmp_path / "x06.xml",
        [
            ("QMarks", "Hello friend", "????? ????"),
            ("ReplacementChar", "Hello", "Прив\ufffdт"),
            ("Mojibake", "Hello", mojibake),
            ("MixedScript", "Iron sword", "Железный мeч"),  # Latin 'e' inside Cyrillic 'меч'
            ("ValidPunct", "What?! Really?!", "Что?! Правда?!"),
            ("ValidLatinName", "Visit Cyrodiil", "Посети Cyrodiil"),
            ("ValidCipher", "Code X9A-44B", "Код X9A-44B"),
            ("ValidTripleQ", "What???", "Что???"),
        ],
    )
    result = QAEngine(profile="oblivion").check_project(xml_path, analyzers={"technical"}, progress=False)
    by_edid: dict[str, list] = {}
    for issue in result.issues:
        edid = issue.record_id.split(":")[2]
        by_edid.setdefault(edid, []).append(issue)

    assert any(i.rule_id == "text_corruption_question_marks" and i.autofix_level == AutofixLevel.NONE for i in by_edid.get("QMarks", []))
    assert any(i.rule_id == "text_corruption_replacement_char" and i.autofix_level == AutofixLevel.NONE for i in by_edid.get("ReplacementChar", []))
    assert any(i.rule_id == "text_corruption_mojibake" and i.autofix_level == AutofixLevel.NONE for i in by_edid.get("Mojibake", []))
    assert any(i.rule_id == "text_corruption_mixed_script" and i.autofix_level == AutofixLevel.NONE for i in by_edid.get("MixedScript", []))

    for clean_edid in ("ValidPunct", "ValidLatinName", "ValidCipher", "ValidTripleQ"):
        assert not any(i.rule_id.startswith("text_corruption_") for i in by_edid.get(clean_edid, []))
