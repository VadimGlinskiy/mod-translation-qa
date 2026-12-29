from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.services import ServiceError
from mod_translation_qa.services.preflight import inspect_xml
from mod_translation_qa.worker import WorkerServer

_EET_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>Line1</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>{orig}</ORIGINAL>"
    "<TRADUIT>{trad}</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>Line2</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>1</INDEX><STATUS>0</STATUS>"
    "<ORIGINAL>Second line</ORIGINAL>"
    "<TRADUIT/></ESP>\n"
    "</DocumentElement>\n"
)


def test_inspect_xml_readonly_and_profile_hints(tmp_path: Path) -> None:
    ambig = tmp_path / "generic_mod.xml"
    raw = _EET_XML.format(orig="Hello traveler", trad="Привет, путник").encode("utf-8")
    ambig.write_bytes(raw)
    before = sha256_bytes(raw)

    info = inspect_xml(ambig)
    assert info["record_count"] == 2
    assert info["translated_count"] == 1
    assert info["encoding"] == "utf-8"
    assert info["suggested_profile"] is None  # Never blindly defaults to Skyrim!
    assert sha256_bytes(ambig.read_bytes()) == before

    fo4_dir = tmp_path / "fallout4"
    fo4_dir.mkdir()
    fo4 = fo4_dir / "quest_patch.xml"
    fo4.write_bytes(_EET_XML.format(orig="Welcome to the Commonwealth", trad="Добро пожаловать").encode("utf-8"))
    info_fo4 = inspect_xml(fo4)
    assert info_fo4["suggested_profile"] == "fallout4"


def test_inspect_xml_rejects_broken_structure(tmp_path: Path) -> None:
    broken = tmp_path / "broken.xml"
    broken.write_text("<NotEet><Foo/></NotEet>", encoding="utf-8")
    with pytest.raises(ServiceError) as exc:
        inspect_xml(broken)
    assert exc.value.code == "bad_request"


def test_worker_project_inspect(tmp_path: Path) -> None:
    xml = tmp_path / "skyrim_test.xml"
    xml.write_text(_EET_XML.format(orig="Welcome to Whiterun", trad="Добро пожаловать"), encoding="utf-8")
    reqs = [json.dumps({"request_id": "insp1", "method": "project.inspect", "params": {"xml_path": str(xml)}})]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    msg = json.loads(out.getvalue().strip())
    assert msg["ok"] is True
    assert msg["result"]["suggested_profile"] == "skyrim"
    assert msg["result"]["record_count"] == 2
