from __future__ import annotations

import sqlite3
from pathlib import Path

from mod_translation_qa.core.engine import QAEngine


def _write_xml(path: Path, translation: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="utf-8"?>
<DocumentElement>
  <ESP>
    <GRUP>BOOK</GRUP>
    <ID>0001</ID>
    <EDID>qa_ancient_gate</EDID>
    <CHAMP>TEXT</CHAMP>
    <ORIGINAL>Ancient gate entrance</ORIGINAL>
    <TRADUIT>{translation}</TRADUIT>
    <INDEX>-1</INDEX>
    <STATUS>50</STATUS>
  </ESP>
</DocumentElement>
""",
        encoding="utf-8",
        newline="",
    )


def test_current_mod_glossary_overrides_tm_suggestion(tmp_path: Path) -> None:
    project = tmp_path / "translator"
    xml_path = project / "work" / "mod.xml"
    tm_path = project / "data" / "tm.sqlite"
    tm_path.parent.mkdir(parents=True)
    with sqlite3.connect(tm_path) as connection:
        connection.execute(
            "CREATE TABLE tm (grup TEXT, champ TEXT, orig_norm TEXT, trad TEXT)"
        )
        connection.execute(
            "INSERT INTO tm VALUES (?, ?, ?, ?)",
            ("BOOK", "TEXT", "Ancient gate entrance", "Старый вариант из ТМ"),
        )
    (project / "GLOSSARY.md").write_text(
        "- Ancient gate entrance -> Врата древнего прохода\n",
        encoding="utf-8",
    )
    _write_xml(xml_path, "Старый вариант из ТМ")

    result = QAEngine("morrowind").check_file(
        xml_path,
        analyzers={"terminology"},
        progress=False,
    )

    assert any(issue.rule_id == "missing_approved_term" for issue in result.issues)
    assert not any(issue.rule_id == "tm_translation_hint" for issue in result.issues)
    assert any(file.kind == "tm_database" for file in result.context_files)
