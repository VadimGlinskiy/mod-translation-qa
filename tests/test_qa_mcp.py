"""Tests for QaMcpStdioServer (QA-MCP-01..03)."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from mod_translation_qa.mcp_server import QaMcpStdioServer

MINI_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>DialA</EDID><CHAMP>NAM1</CHAMP>"
    "<INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Hello %PCName!</ORIGINAL><TRADUIT>Привет!</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _rpc(srv: QaMcpStdioServer, out: io.StringIO, msg: dict) -> dict:
    pos = out.tell()
    srv.handle_line(json.dumps(msg, ensure_ascii=False))
    out.seek(pos)
    return json.loads(out.readline())


def test_qa_mcp_lifecycle_check_and_guards(tmp_path: Path) -> None:
    xml = tmp_path / "mini.xml"
    xml.write_text(MINI_XML, encoding="utf-8")
    outside = tmp_path.parent / "outside_mod.xml"
    out = io.StringIO()
    srv = QaMcpStdioServer(stdout=out, stderr=io.StringIO(), allowed_roots=[tmp_path])

    r_init = _rpc(srv, out, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r_init["result"]["serverInfo"]["name"] == "mod-translation-qa"

    r_list = _rpc(srv, out, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = {t["name"] for t in r_list["result"]["tools"]}
    assert {"modqa_engine_info", "modqa_doctor", "modqa_project_open", "modqa_check", "modqa_issues", "modqa_apply_patch", "modqa_undo"}.issubset(names)

    r_doc = _rpc(srv, out, {"jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {"name": "modqa_doctor", "arguments": {}}})
    assert r_doc["result"]["isError"] is False
    doc_payload = json.loads(r_doc["result"]["content"][0]["text"])
    assert doc_payload["result"]["client_connected"] == "unknown"
    assert doc_payload["result"]["session_verified"] == "unknown"
    assert "java_available" in doc_payload["result"]

    # Unknown method / tool / parse error
    assert _rpc(srv, out, {"jsonrpc": "2.0", "id": 3, "method": "no.such.method"})["error"]["code"] == -32601
    assert _rpc(srv, out, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "no_tool"}})["error"]["code"] == -32602
    pos = out.tell()
    srv.handle_line("{bad json")
    out.seek(pos)
    assert json.loads(out.readline())["error"]["code"] == -32700

    # Path outside allowed_roots rejected
    r_forb = _rpc(srv, out, {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "modqa_project_open", "arguments": {"xml_path": str(outside), "profile_id": "oblivion"}}})
    assert r_forb["result"]["isError"] is True
    assert "forbidden_path" in r_forb["result"]["content"][0]["text"]

    # Open + check technical
    r_open = _rpc(srv, out, {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "modqa_project_open", "arguments": {"xml_path": str(xml), "profile_id": "oblivion", "project_dir": str(tmp_path / "proj"), "read_only": True}}})
    assert r_open["result"]["isError"] is False

    r_chk = _rpc(srv, out, {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "modqa_check", "arguments": {"analyzers": ["technical"]}}})
    assert r_chk["result"]["isError"] is False
    payload = json.loads(r_chk["result"]["content"][0]["text"])
    assert payload["result"]["summary"]["total"] >= 1

    # Read-only blocks patch apply
    r_ro = _rpc(srv, out, {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "modqa_apply_patch", "arguments": {"record_id": "INFO:00000001:DialA:NAM1:0", "after_text": "Привет, %PCName!"}}})
    assert r_ro["result"]["isError"] is True
