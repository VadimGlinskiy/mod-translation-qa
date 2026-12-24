from __future__ import annotations

import sqlite3

from mod_translation_qa.context.discovery import ContextDiscovery


def _create_bdd(path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute(
            """CREATE TABLE bdd (
                grup TEXT, champ TEXT, edid TEXT, orig TEXT,
                orig_norm TEXT, orig_lower TEXT, trad TEXT
            )"""
        )


def test_context_discovery_reads_bdd_pairs_read_only_and_marks_consensus(tmp_path) -> None:
    project = tmp_path / "translator"
    work = project / "work"
    data = project / "data"
    work.mkdir(parents=True)
    xml_path = work / "mod.xml"
    xml_path.write_text("<DocumentElement />", encoding="utf-8")
    bdd_path = data / "bdd.sqlite"
    _create_bdd(bdd_path)
    with sqlite3.connect(bdd_path) as connection:
        connection.executemany(
            "INSERT INTO bdd VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("BOOK", "TEXT", "A", "Ancient gate", "Ancient gate", "ancient gate", "Древние врата"),
                ("BOOK", "TEXT", "B", "Ancient gate", "Ancient gate", "ancient gate", "Древние врата"),
                ("INFO", "NAM1", "C", "Open the gate", "Open the gate", "open the gate", "Открой ворота"),
                ("INFO", "NAM1", "D", "Open the gate", "Open the gate", "open the gate", "Откройте врата"),
            ],
        )
    before = bdd_path.read_bytes()

    context = ContextDiscovery().discover(xml_path)

    confirmed = next(pair for pair in context.reference_pairs if pair.original == "Ancient gate")
    ambiguous = [pair for pair in context.reference_pairs if pair.original == "Open the gate"]
    database_file = next(file for file in context.files if file.kind == "bdd_database")
    assert confirmed.confirmed is True
    assert confirmed.count == 2
    assert {pair.translation for pair in ambiguous} == {"Открой ворота", "Откройте врата"}
    assert all(pair.confirmed is False for pair in ambiguous)
    assert database_file.sha256
    assert bdd_path.read_bytes() == before
