from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.autofix.validator import validate
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.core.models import AutofixLevel, FixProposal
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.profiles.loader import load_profile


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


def test_x05_placeholder_order_percent_escape_nesting_and_markers(tmp_path: Path) -> None:
    xml_path = _make_xml(
        tmp_path / "x05.xml",
        [
            ("INFO", "NAM1", "SwapTypes", "Item %s costs %d gold.", "Цена %d золота за %s."),
            ("INFO", "NAM1", "SameOrder", "Item %s costs %d gold.", "Предмет %s стоит %d золота."),
            ("INFO", "NAM1", "LostPercent", "Bonus 50%% speed.", "Бонус 50% скорости."),
            ("INFO", "NAM1", "PrecisionChange", "Damage %.0f pts.", "Урон %.2f ед."),
            ("BOOK", "DESC", "CrossClosed", "<FONT face=\"3\"><DIV align=\"left\">Text</DIV></FONT>", "<FONT face=\"3\"><DIV align=\"left\">Текст</FONT></DIV>"),
            ("BOOK", "DESC", "SingleBR", "<FONT face=\"3\">Line 1<BR>Line 2</FONT>", "<FONT face=\"3\">Строка 1<BR>Строка 2</FONT>"),
            ("BOOK", "DESC", "AttrChange", "<FONT face=\"3\">Text</FONT>", "<FONT face=\"4\">Текст</FONT>"),
            ("BOOK", "DESC", "SmartAttrQuotes", "<FONT face=\"3\">Text</FONT>", "<FONT face=\u201d3\u201d>Текст</FONT>"),
            ("INFO", "NAM1", "ResidualMarker", "Hello friend.", "Привет [[P1]] друг."),
            ("INFO", "NAM1", "LiteralMarker", "Code [[T0]] ready.", "Код [[T0]] готов."),
        ],
    )
    result = QAEngine(profile="oblivion").check_project(xml_path, analyzers={"technical"}, progress=False)
    by_edid: dict[str, set[str]] = {}
    for issue in result.issues:
        edid = issue.record_id.split(":")[2]
        by_edid.setdefault(edid, set()).add(issue.rule_id)

    assert "placeholder_order_mismatch" in by_edid.get("SwapTypes", set())
    assert "placeholder_order_mismatch" not in by_edid.get("SameOrder", set())
    assert "placeholder_mismatch" in by_edid.get("LostPercent", set())
    assert "placeholder_mismatch" in by_edid.get("PrecisionChange", set())
    assert "tag_nesting_error" in by_edid.get("CrossClosed", set())
    assert "tag_nesting_error" not in by_edid.get("SingleBR", set())
    assert "tag_mismatch" not in by_edid.get("SingleBR", set())
    assert "tag_mismatch" in by_edid.get("AttrChange", set())
    assert "tag_mismatch" not in by_edid.get("SmartAttrQuotes", set())
    assert "residual_marker" in by_edid.get("ResidualMarker", set())
    assert "residual_marker" not in by_edid.get("LiteralMarker", set())


def test_x05_autofix_validator_rejects_residual_marker_and_broken_nesting(tmp_path: Path) -> None:
    xml_path = _make_xml(
        tmp_path / "x05_val.xml",
        [("INFO", "NAM1", "CleanLine", "Hello friend.", "Привет, друг.")],
    )
    record = next(EetParser().open(xml_path).iter_records())
    profile = load_profile("oblivion")

    bad_marker = FixProposal(
        issue_id="i1",
        record_ordinal=record.ordinal,
        record_id=record.record_id,
        analyzer="technical",
        rule_id="agent_patch",
        level=AutofixLevel.REVIEW,
        confidence=1.0,
        fragment_start=0,
        fragment_end=len(record.translation),
        before_fragment=record.translation,
        after_fragment="Привет [[P0]], друг.",
        before_text=record.translation,
        after_text="Привет [[P0]], друг.",
    )
    ok, reason = validate(bad_marker, record, profile)
    assert not ok
    assert "marker" in reason
