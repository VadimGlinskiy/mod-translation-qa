from __future__ import annotations

import gzip
import io
import sqlite3
from pathlib import Path

from mod_translation_qa.context.discovery import resolve_bdd_sqlite
from mod_translation_qa.worker.server import WorkerServer


def test_bdd_list_returns_all_six_builtin_archives() -> None:
    srv = WorkerServer(stdin=io.StringIO(""), stdout=io.StringIO(), stderr=io.StringIO())
    res = srv._bdd_list({})
    games = {d["game"] for d in res["databases"]}
    assert games == {"skyrim", "fallout4", "fallout3", "vegas", "oblivion", "morrowind"}
    for item in res["databases"]:
        assert Path(item["path"]).is_file()
        assert item["file_name"].endswith(".xml.gz")


def test_resolve_bdd_sqlite_unpacks_xml_gz_once(tmp_path: Path) -> None:
    gz = tmp_path / "BDD_Test.xml.gz"
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        "<DocumentElement>"
        "<BDD><GRUP>MISC</GRUP><ID>00000001</ID><EDID>Key1</EDID>"
        "<CHAMP>FULL</CHAMP><ORIGINAL>Iron Key</ORIGINAL><TRADUIT>Железный ключ</TRADUIT></BDD>"
        "</DocumentElement>"
    )
    with gzip.open(gz, "wt", encoding="utf-8") as fh:
        fh.write(xml)

    db = resolve_bdd_sqlite(gz)
    assert db == tmp_path / "bdd.sqlite"
    assert db.is_file()
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute("SELECT grup, champ, orig, trad FROM bdd").fetchall()
    finally:
        conn.close()
    assert rows == [("MISC", "FULL", "Iron Key", "Железный ключ")]

    # Second call reuses existing bdd.sqlite.
    assert resolve_bdd_sqlite(gz) == db
