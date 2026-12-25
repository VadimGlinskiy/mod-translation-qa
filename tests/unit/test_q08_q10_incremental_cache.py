from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine


def _write_records(path: Path, rows: list[tuple[str, str, str, str]]) -> Path:
    parts = ['<?xml version="1.0" standalone="yes"?><DocumentElement>']
    for form_id, edid, orig, trad in rows:
        parts.append(
            f'<ESP><ID>{form_id}</ID><GRUP>INFO</GRUP><CHAMP>NAM1</CHAMP>'
            f'<EDID>{edid}</EDID><INDEX>0</INDEX>'
            f'<ORIGINAL>{escape(orig)}</ORIGINAL><TRADUIT>{escape(trad)}</TRADUIT><STATUS>50</STATUS></ESP>'
        )
    parts.append("</DocumentElement>")
    path.write_text("\n".join(parts), encoding="utf-8-sig")
    return path


def test_q08_q09_incremental_cache_rechecks_only_edited_rows_and_matches_full_run(tmp_path: Path) -> None:
    db_path = tmp_path / "qa_cache.sqlite"
    xml_path = tmp_path / "mod.xml"
    rows = [(f"0100{i:04X}", f"Line{i}", f"Hello traveler {i}.", f"Привет, путник {i}.") for i in range(40)]
    _write_records(xml_path, rows)

    cfg_cached = QaConfig(db_path=db_path)
    engine = QAEngine(profile="oblivion", config=cfg_cached)

    # 1) Cold run: all 40 cache misses
    r1 = engine.check_project(xml_path, analyzers={"technical", "consistency"}, progress=False)
    assert r1.cache_hits == 0
    assert r1.cache_misses == 40

    # 2) Unchanged repeat: all 40 cache hits, 0 misses
    r2 = engine.check_project(xml_path, analyzers={"technical", "consistency"}, progress=False)
    assert r2.cache_hits == 40
    assert r2.cache_misses == 0

    # 3) Edit 3 rows (introduce 2 space-before-punctuation errors, fix 0) + reverse record order!
    edited = list(rows)
    edited[5] = ("01000005", "Line5", "Hello traveler 5!", "Привет, путник 5 !")
    edited[15] = ("0100000F", "Line15", "Hello traveler 15?", "Привет, путник 15 ?")
    edited[25] = ("01000019", "Line25", "Hello traveler 25.", "Доброго пути 25.")
    edited.reverse()
    _write_records(xml_path, edited)

    r_inc = engine.check_project(xml_path, analyzers={"technical", "consistency"}, progress=False)
    assert r_inc.cache_hits == 37
    assert r_inc.cache_misses == 3

    # 4) Compare against fresh full run (no DB cache) -> identical issues, severities, and status!
    r_full = QAEngine(profile="oblivion", config=QaConfig(db_path=None)).check_project(
        xml_path, analyzers={"technical", "consistency"}, progress=False
    )
    assert r_inc.status == r_full.status
    assert [(i.record_uid, i.rule_id, i.severity) for i in r_inc.issues] == [
        (i.record_uid, i.rule_id, i.severity) for i in r_full.issues
    ]
