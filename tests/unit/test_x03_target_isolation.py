from __future__ import annotations

from pathlib import Path

from mod_translation_qa.core.engine import QAEngine


def _make_mod_xml(path: Path, orig: str, trad: str) -> Path:
    xml = f"""<?xml version="1.0" standalone="yes"?>
<DocumentElement>
  <ESP>
    <ID>01000001</ID><GRUP>WEAP</GRUP><CHAMP>FULL</CHAMP><EDID>IronBlade</EDID><INDEX>0</INDEX>
    <ORIGINAL>{orig}</ORIGINAL><TRADUIT>{trad}</TRADUIT><STATUS>50</STATUS>
  </ESP>
</DocumentElement>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(xml, encoding="utf-8-sig")
    return path


def test_x03_explicit_path_wins_and_directory_excludes_backups(tmp_path: Path) -> None:
    orig = _make_mod_xml(tmp_path / "orig_backup.xml", "Sun Blade", "")
    v1 = _make_mod_xml(tmp_path / "mod_v1.xml", "Sun Blade", "Солнечный клинок")
    v2 = _make_mod_xml(tmp_path / "mod_v2.xml", "Sun Blade", "Солнечный меч")

    # Explicit path v2 always analyzes ONLY v2
    res_explicit = QAEngine(profile="oblivion").check_project(v2, analyzers={"technical"}, progress=False)
    assert res_explicit.files == [str(v2.resolve())]
    sel = res_explicit.coverage["target_selection"]
    assert sel["profile"] == "oblivion"
    assert sel["selected_files"] == [str(v2.resolve())]
    assert sel["excluded_files"] == []

    # Directory scan excludes orig_backup.xml and reports it in excluded_files
    res_dir = QAEngine(profile="oblivion").check_project(tmp_path, analyzers={"technical"}, progress=False)
    dir_sel = res_dir.coverage["target_selection"]
    assert str(orig.resolve()) not in dir_sel["selected_files"]
    assert any(item["path"] == str(orig.resolve()) and item["reason"] == "backup_file" for item in dir_sel["excluded_files"])
    assert set(dir_sel["selected_files"]) == {str(v1.resolve()), str(v2.resolve())}


def test_x03_multi_mod_context_isolation_is_order_independent(tmp_path: Path) -> None:
    # Mod A: Sunblade -> Солнечный клинок (translation matches Mod A glossary!)
    mod_a_dir = tmp_path / "mod_a"
    mod_a = _make_mod_xml(mod_a_dir / "mod.xml", "Sunblade", "Солнечный клинок")
    (mod_a_dir / "GLOSSARY.md").write_text("# Glossary\n- Sunblade = Солнечный клинок\n", encoding="utf-8")

    # Mod B: same record ID, conflicting glossary (Sunblade -> Солнечный меч), translation uses wrong term "Солнечный топор"
    mod_b_dir = tmp_path / "mod_b"
    mod_b = _make_mod_xml(mod_b_dir / "mod.xml", "Sunblade", "Солнечный топор")
    (mod_b_dir / "GLOSSARY.md").write_text("# Glossary\n- Sunblade = Солнечный меч\n", encoding="utf-8")

    engine = QAEngine(profile="oblivion")
    res_ab = engine.check_project([mod_a, mod_b], analyzers={"terminology"}, progress=False)
    res_ba = engine.check_project([mod_b, mod_a], analyzers={"terminology"}, progress=False)

    def _sigs(res):
        return sorted((i.file_path, i.record_id, i.rule_id, i.suggestion or "") for i in res.issues)

    # Exact same issues per file regardless of order!
    assert _sigs(res_ab) == _sigs(res_ba)
    # Mod A must NOT be flagged by Mod B's conflicting glossary
    assert not any(i.file_path == str(mod_a.resolve()) for i in res_ab.issues)
    assert not any(i.file_path == str(mod_a.resolve()) for i in res_ba.issues)
