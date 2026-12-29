from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.core.registry import ANALYZER_ORDER
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.services.validation import (
    ANALYZER_SCOPES,
    cache_key_for_run,
    validate_draft_text,
)
from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<DocumentElement>\n'
    '  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>DraftLine</EDID>'
    '<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>Hello %PCName!</ORIGINAL>'
    '<TRADUIT>Привет !</TRADUIT></ESP>\n'
    '</DocumentElement>\n'
)


def test_every_analyzer_has_dependency_scope() -> None:
    for name in ANALYZER_ORDER:
        assert name in ANALYZER_SCOPES
    assert ANALYZER_SCOPES["technical"] == "record"
    assert ANALYZER_SCOPES["terminology"] == "term"
    assert ANALYZER_SCOPES["context_plot"] == "dialogue"


def test_validate_draft_in_memory_without_modifying_xml(tmp_path: Path) -> None:
    xml_path = tmp_path / "draft_mod.xml"
    raw = _SAMPLE_XML.encode("utf-8")
    xml_path.write_bytes(raw)
    before_sha = sha256_bytes(raw)

    rec = next(iter(EetParser().iter_records(xml_path)))
    bad = validate_draft_text(rec, "Привет !", profile_id="skyrim", draft_revision=1)
    assert bad["preliminary"] is True
    assert bad["scope"] == "draft"
    assert any("PCName" in i["message"] or "метка" in i["message"].lower() or i["rule_id"] for i in bad["issues"])

    good = validate_draft_text(rec, "Привет, %PCName!", profile_id="skyrim", draft_revision=2)
    assert good["draft_revision"] == 2
    assert len(good["issues"]) < len(bad["issues"])

    # XML bytes remain untouched
    assert sha256_bytes(xml_path.read_bytes()) == before_sha


def test_cache_key_changes_with_inputs() -> None:
    base = cache_key_for_run(profile_id="skyrim", file_sha256="a" * 64, analyzers={"technical"})
    diff_profile = cache_key_for_run(profile_id="fallout4", file_sha256="a" * 64, analyzers={"technical"})
    diff_bdd = cache_key_for_run(profile_id="skyrim", file_sha256="a" * 64, analyzers={"technical"}, bdd_sha256="b" * 64)
    assert base != diff_profile
    assert base != diff_bdd


def test_worker_record_validate_and_stale_revision(tmp_path: Path) -> None:
    xml_path = tmp_path / "w_draft.xml"
    xml_path.write_text(_SAMPLE_XML, encoding="utf-8")
    rec_id = next(iter(EetParser().iter_records(xml_path))).record_id

    reqs = [
        json.dumps({"request_id": "open", "method": "project.open", "params": {"xml_path": str(xml_path), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "v2", "method": "record.validate", "params": {"record_id": rec_id, "draft_text": "Привет, %PCName!", "draft_revision": 2}}),
        json.dumps({"request_id": "v1_stale", "method": "record.validate", "params": {"record_id": rec_id, "draft_text": "Привет !", "draft_revision": 1}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip())}
    assert by_id["v2"]["ok"] is True
    assert by_id["v2"]["result"]["stale"] is False
    assert by_id["v1_stale"]["ok"] is True
    assert by_id["v1_stale"]["result"]["stale"] is True
