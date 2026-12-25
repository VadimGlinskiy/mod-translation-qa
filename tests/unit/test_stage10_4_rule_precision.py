from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.core.engine import QAEngine


def _make_xml(path: Path, rows: list[tuple[str, str, str, str, str]]) -> Path:
    parts = ['<?xml version="1.0" standalone="yes"?><DocumentElement>']
    for idx, (grup, champ, edid, orig, trad) in enumerate(rows, 1):
        parts.append(
            f'<ESP><ID>010000{idx:02X}</ID><GRUP>{grup}</GRUP><CHAMP>{champ}</CHAMP>'
            f'<EDID>{edid}</EDID><INDEX>0</INDEX>'
            f'<ORIGINAL>{escape(orig)}</ORIGINAL><TRADUIT>{escape(trad)}</TRADUIT><STATUS>50</STATUS></ESP>'
        )
    parts.append("</DocumentElement>")
    path.write_text("\n".join(parts), encoding="utf-8-sig")
    return path


def test_stage10_4_positive_and_negative_rule_precision_pairs(tmp_path: Path) -> None:
    xml_path = _make_xml(
        tmp_path / "stage10_4.xml",
        [
            # 1) Game identifier Demonic2 in prose is NOT a placeholder, while %PCName IS!
            ("INFO", "NAM1", "IdOk", "Speak with Demonic2 now.", "Поговори с Демоником сейчас."),
            ("INFO", "NAM1", "RealPlaceholderLost", "Hello %PCName!", "Привет!"),
            # 2) Valid localized Book_rus dropcap with different dimensions -> NO tag_mismatch or dropcap mismatch
            ("BOOK", "DESC", "DropcapOk", '<IMG src="Book/fancy_font/w_69x62.dds" width=69 height=62>What a tale.', '<IMG src="Book_rus/fancy_font/r_10.dds" width=65 height=70>Какая история.'),
            # Wrong dropcap asset for 'К' (r_01 is А, not К) -> book_dropcap_mismatch!
            ("BOOK", "DESC", "DropcapBad", '<IMG src="Book/fancy_font/w_69x62.dds" width=69 height=62>What a tale.', '<IMG src="Book_rus/fancy_font/r_01.dds" width=65 height=70>Какая история.'),
            # 3) Trailing serialization newline ignored in prose, internal newline loss caught!
            ("INFO", "NAM1", "TrailingNewlineOk", "Hello friend.\n", "Привет, друг."),
            ("INFO", "NAM1", "InternalNewlineLost", "Line one.\nLine two.", "Строка один. Строка два."),
            # 4) GREETING standard topic does not trigger copied_original, normal copied line does!
            ("DIAL", "FULL", "GREETING", "GREETING", "GREETING"),
            ("INFO", "NAM1", "CopiedReal", "This should be translated.", "This should be translated."),
        ],
    )
    result = QAEngine(profile="oblivion").check_project(xml_path, analyzers={"technical"}, progress=False)
    by_edid: dict[str, set[str]] = {}
    for issue in result.issues:
        edid = issue.record_id.split(":")[2]
        by_edid.setdefault(edid, set()).add(issue.rule_id)

    assert "placeholder_mismatch" not in by_edid.get("IdOk", set())
    assert "placeholder_mismatch" in by_edid.get("RealPlaceholderLost", set())

    assert "tag_mismatch" not in by_edid.get("DropcapOk", set())
    assert "book_dropcap_mismatch" not in by_edid.get("DropcapOk", set())
    assert "book_dropcap_mismatch" in by_edid.get("DropcapBad", set())

    assert "line_break_mismatch" not in by_edid.get("TrailingNewlineOk", set())
    assert "line_break_mismatch" in by_edid.get("InternalNewlineLost", set())

    assert "copied_original" not in by_edid.get("GREETING", set())
    assert "copied_original" in by_edid.get("CopiedReal", set())
