from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from mod_translation_qa.config import QaConfig
from mod_translation_qa.integrations.plugin_core import (
    PluginQaError,
    _merge_projection,
    _request,
    _worker_batch,
    check_plugin_pair,
    resolve_plugin_core,
)
from mod_translation_qa.parsers.eet_parser import EetParser


def _write_projection(path: Path, rows: list[tuple[str, str, str]]) -> None:
    blocks = ["<DocumentElement>"]
    for form_id, original, translation in rows:
        blocks.append(
            "<ESP>"
            "<GRUP>NPC_</GRUP>"
            f"<ID>{form_id}</ID>"
            f"<EDID>Record{form_id}</EDID>"
            "<CHAMP>FULL</CHAMP>"
            "<INDEX>1</INDEX>"
            f"<ORIGINAL>{original}</ORIGINAL>"
            f"<TRADUIT>{translation}</TRADUIT>"
            "<STATUS>1</STATUS>"
            "</ESP>"
        )
    blocks.append("</DocumentElement>")
    path.write_text("\n".join(blocks), encoding="utf-8")


def test_merge_projection_uses_matching_binary_field_identity_and_preserves_source_context(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    output = tmp_path / "translated.xml"
    merged = tmp_path / "qa.xml"
    _write_projection(source, [("00000001", "Guard", ""), ("00000002", "Close", "")])
    _write_projection(output, [("00000001", "Стражник", ""), ("00000002", "Закрыть", "")])

    assert _merge_projection(source, output, merged) == 2
    rows = list(EetParser().iter_records(merged))
    assert [(row.original, row.translation) for row in rows] == [
        ("Guard", "Стражник"),
        ("Close", "Закрыть"),
    ]


def test_merge_projection_rejects_identity_or_order_drift(tmp_path: Path) -> None:
    source = tmp_path / "source.xml"
    output = tmp_path / "translated.xml"
    merged = tmp_path / "qa.xml"
    _write_projection(source, [("00000001", "Guard", "")])
    _write_projection(output, [("00000002", "Стражник", "")])

    with pytest.raises(PluginQaError, match="identity differs"):
        _merge_projection(source, output, merged)


def test_real_oblivion_plugin_pair_runs_modqa_through_rust_projection(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    paths_file = repo.parent / "bethesda-plugin-core" / "tests" / "corpus" / "local_paths.json"
    if not paths_file.is_file():
        pytest.skip("local real-plugin path config is unavailable")
    guards = Path(json.loads(paths_file.read_text(encoding="utf-8"))["paths"]["obl.guards"])
    if not guards.is_file():
        pytest.skip("real Oblivion Guards plugin is unavailable")
    output = tmp_path / "Guards_copy.esp"
    shutil.copyfile(guards, output)
    package = tmp_path / "expected.package.json"
    projection_xml = tmp_path / "source.xml"
    core = resolve_plugin_core()
    _worker_batch(
        core,
        [
            _request(
                "extract-test-source",
                "extract",
                {
                    "game": "oblivion",
                    "input_path": str(guards.resolve()),
                    "package_path": str(package),
                    "xml_path": str(projection_xml),
                    "encoding": "windows1251",
                },
            )
        ],
    )

    result = check_plugin_pair(
        source_plugin=guards,
        translated_plugin=output,
        game="oblivion",
        encoding="windows1251",
        expected_package=package,
        analyzers={"technical"},
        only_translated=True,
        limit=5,
        config=QaConfig(language_tool=False),
        progress=False,
    )

    plugin_summary = result.options["plugin_mode"]
    assert plugin_summary["read_only"] is True
    assert plugin_summary["external_checker"] == "not_run"
    assert plugin_summary["authorized_diff_status"] == "passed"
    assert plugin_summary["source_record_count"] > 0
    assert plugin_summary["translated_record_count"] > 0
    assert plugin_summary["matched_projection_rows"] > 0
    assert plugin_summary["unmatched_projection_rows"] == 0
    assert result.file_path == str(output.resolve())
    assert all(issue.file_path == str(output.resolve()) for issue in result.issues)


def test_damaged_plugin_is_rejected_without_modifying_either_input(tmp_path: Path) -> None:
    source = tmp_path / "damaged-source.esp"
    translated = tmp_path / "damaged-output.esp"
    source.write_bytes(b"not a Bethesda plugin\\x00\\xff")
    translated.write_bytes(b"separate output bytes")
    source_before = source.read_bytes()
    translated_before = translated.read_bytes()

    with pytest.raises(PluginQaError):
        check_plugin_pair(
            source_plugin=source,
            translated_plugin=translated,
            game="oblivion",
            encoding="windows1251",
            analyzers={"technical"},
            config=QaConfig(language_tool=False),
            progress=False,
        )

    assert source.read_bytes() == source_before
    assert translated.read_bytes() == translated_before
