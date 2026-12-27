from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import Severity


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
            # Localized drop caps can replace the source image before a lowercase continuation.
            ("BOOK", "DESC", "DropcapLowercaseContinuation", '<IMG src="Book/fancy_font/e_78x61.dds" width=78 height=61>lder Council.', '<IMG src="Book_rus/fancy_font/r_17.dds" width=65 height=64>оветом старейшин.'),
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
    assert "tag_mismatch" not in by_edid.get("DropcapLowercaseContinuation", set())
    assert "book_dropcap_mismatch" not in by_edid.get("DropcapLowercaseContinuation", set())
    assert "book_dropcap_mismatch" in by_edid.get("DropcapBad", set())

    assert "line_break_mismatch" not in by_edid.get("TrailingNewlineOk", set())
    assert "line_break_mismatch" in by_edid.get("InternalNewlineLost", set())

    assert "copied_original" not in by_edid.get("GREETING", set())
    assert "copied_original" in by_edid.get("CopiedReal", set())


def test_stage10_4_script_pairing_and_dropcap_whitespace_regression(tmp_path: Path) -> None:
    xml_path = _make_xml(
        tmp_path / "stage10_4_pairing.xml",
        [
            # Shifted SCDA row: short token paired with unrelated message containing %.0f -> non-blocking WARNING
            ("SCPT", "SCDA", "ShiftedScda", "Abort", "Мефала, я жертвую тебе %.0f золотых монет, чтобы зарядить оружие."),
            # Properly paired SCDA row with genuinely lost %d -> blocking ERROR
            ("SCPT", "SCDA", "RealScdaLost", "You received %d gold coins from the shrine.", "Вы получили золотые монеты от святилища."),
            # Case-only identifier difference in SCTX (Gold001 == gold001) -> no mismatch
            ("INFO", "SCTX", "CaseOnlyScriptId", "Player.AddItem Gold001 300", "Player.additem gold001 300"),
            # Real corpus FN regression: English dropcap followed by space and Cyrillic word -> MUST be caught
            ("BOOK", "DESC", "DropcapSpaceBad", '<IMG src="Book/fancy_font/f_59x61.dds" width=59 height=61>rom their vantage point.', '<IMG src="Book/fancy_font/f_59x61.dds" width=59 height=61> отличной позиции.'),
            # Valid Russian dropcap followed by space -> clean
            ("BOOK", "DESC", "DropcapSpaceOk", '<IMG src="Book/fancy_font/f_59x61.dds" width=59 height=61>rom their vantage point.', '<IMG src="Book_rus/fancy_font/r_14.dds" width=65 height=64> отличной позиции.'),
        ],
    )
    result = QAEngine(profile="oblivion").check_project(xml_path, analyzers={"technical"}, progress=False)
    issues_by_edid: dict[str, list] = {}
    for issue in result.issues:
        edid = issue.record_id.split(":")[2]
        issues_by_edid.setdefault(edid, []).append(issue)

    shifted = [i for i in issues_by_edid.get("ShiftedScda", []) if i.rule_id == "placeholder_mismatch"]
    assert len(shifted) == 1
    assert shifted[0].severity == Severity.WARNING
    assert shifted[0].context["pairing_reliable"] is False

    real_lost = [i for i in issues_by_edid.get("RealScdaLost", []) if i.rule_id == "placeholder_mismatch"]
    assert len(real_lost) == 1
    assert real_lost[0].severity == Severity.ERROR
    assert real_lost[0].context["pairing_reliable"] is True

    assert not [i for i in issues_by_edid.get("CaseOnlyScriptId", []) if i.rule_id == "placeholder_mismatch"]

    bad_dropcap = [i for i in issues_by_edid.get("DropcapSpaceBad", []) if i.rule_id == "book_dropcap_mismatch"]
    assert len(bad_dropcap) == 1

    ok_dropcap = [i for i in issues_by_edid.get("DropcapSpaceOk", []) if i.rule_id == "book_dropcap_mismatch"]
    assert not ok_dropcap

