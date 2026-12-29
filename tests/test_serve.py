"""Tests for local `modqa serve` P0 guarantees (SRV-01..SRV-05)."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.server import create_server

FIXTURE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<DocumentElement>\n'
    '  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>LineA</EDID>'
    '<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>I joined the Brotherhood of Steel.</ORIGINAL>'
    '<TRADUIT>Я вступил в Братство Железа.</TRADUIT></ESP>\n'
    '  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>LineB</EDID>'
    '<CHAMP>NAM1</CHAMP><INDEX>1</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>Hello %PCName!</ORIGINAL>'
    '<TRADUIT>Привет !</TRADUIT></ESP>\n'
    '  <ESP><GRUP>SCPT</GRUP><ID>00000003</ID><EDID>MyScript</EDID>'
    '<CHAMP>SCTX</CHAMP><INDEX>2</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>MessageBox "Братство Железа"</ORIGINAL>'
    '<TRADUIT>MessageBox "Братство Железа"</TRADUIT></ESP>\n'
    '</DocumentElement>\n'
)


def _req(url: str, *, method: str = "GET", headers: dict | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def test_serve_p0_guarantees(tmp_path: Path) -> None:
    xml_path = tmp_path / "mod.xml"
    original_bytes = b"\xef\xbb\xbf" + FIXTURE_XML.encode("utf-8")
    xml_path.write_bytes(original_bytes)

    recs = list(EetParser().iter_records(xml_path))
    rec_a, rec_b = recs[0], recs[1]
    result = QAEngine("fallout4").check_file(xml_path, progress=False)
    server, state = create_server(xml_path, result, port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        headers = {"Content-Type": "application/json", "X-ModQA-Token": state.token}

        with urllib.request.urlopen(base + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "Применить исправление" in html
            assert "isRowVisible" in html
            assert state.token in html

        # CSRF check
        st, _ = _req(base + "/api/apply", method="POST", body={"record_id": rec_a.record_id, "after_text": "x"})
        assert st == 403

        # Stale expected_text -> 409
        st, _ = _req(
            base + "/api/apply",
            method="POST",
            headers=headers,
            body={"record_id": rec_a.record_id, "after_text": "new", "expected_text": "WRONG"},
        )
        assert st == 409

        # SRV-01 + SRV-02: Apply edit A (clean) and edit B (still missing %PCName -> remaining)
        st, op_a = _req(
            base + "/api/apply",
            method="POST",
            headers=headers,
            body={
                "record_id": rec_a.record_id,
                "after_text": "Я вступил в Братство Стали.",
                "expected_text": rec_a.translation,
            },
        )
        assert st == 200 and op_a["ok"] is True and op_a["op_id"]
        assert op_a["recheck_status"] == "fixed"

        st, op_b = _req(
            base + "/api/apply",
            method="POST",
            headers=headers,
            body={
                "record_id": rec_b.record_id,
                "after_text": "Привет!",
                "expected_text": rec_b.translation,
            },
        )
        assert st == 200 and op_b["ok"] is True
        assert op_b["recheck_status"] == "remaining"
        assert any(i["rule_id"] == "placeholder_mismatch" for i in op_b["remaining_issues"])

        # SRV-01: Undo op_a MUST restore rec_a while keeping rec_b intact!
        st, undo_a = _req(
            base + "/api/rollback",
            method="POST",
            headers=headers,
            body={"op_id": op_a["op_id"]},
        )
        assert st == 200 and undo_a["ok"] is True
        text_after_undo = xml_path.read_text(encoding="utf-8-sig")
        assert "Братство Железа" in text_after_undo  # rec_a restored
        assert "<TRADUIT>Привет!</TRADUIT>" in text_after_undo  # rec_b preserved!

        # SRV-03: Report is now stale compared to modified XML
        st, status = _req(base + "/api/status")
        assert st == 200 and status["stale_report"] is True
        with urllib.request.urlopen(base + "/", timeout=5) as resp:
            assert "Файл изменился после проверки" in resp.read().decode("utf-8")

        # SRV-04: Bulk replace skips SCPT/SCTX script records & enforces preview_sha256
        st, prev = _req(
            base + "/api/bulk-replace",
            method="POST",
            headers=headers,
            body={"find": "Братство Железа", "replace": "Братство Стали", "scope": "all", "dry_run": True},
        )
        assert st == 200 and prev["matched_records"] == 1 and prev["skipped_protected"] == 1

        st, _ = _req(
            base + "/api/bulk-replace",
            method="POST",
            headers=headers,
            body={
                "find": "Братство Железа",
                "replace": "Братство Стали",
                "scope": "all",
                "dry_run": False,
                "preview_sha256": "deadbeef",
            },
        )
        assert st == 409

        st, bulk = _req(
            base + "/api/bulk-replace",
            method="POST",
            headers=headers,
            body={
                "find": "Братство Железа",
                "replace": "Братство Стали",
                "scope": "all",
                "dry_run": False,
                "preview_sha256": prev["preview_sha256"],
            },
        )
        assert st == 200 and bulk["applied_records"] == 1 and bulk["skipped_protected"] == 1
        assert 'MessageBox "Братство Железа"' in xml_path.read_text(encoding="utf-8-sig")

        # Reject persists to .qa_decisions.json
        st, rej = _req(
            base + "/api/reject",
            method="POST",
            headers=headers,
            body={"record_id": rec_a.record_id, "rule_id": "test_rule", "scope": "record"},
        )
        assert st == 200 and rej["ok"] is True
        saved = json.loads(Path(rej["decisions_path"]).read_text(encoding="utf-8"))
        assert len(saved) == 1 and saved[0]["verdict"] == "false_positive"

        # SRV-06/09/10/11: Review state persistence & P1 UI hooks
        st, sv = _req(
            base + "/api/state",
            method="POST",
            headers=headers,
            body={"view_mode": "review", "rule_filter": "placeholder_mismatch", "auto_next": False},
        )
        assert st == 200 and sv["state"]["view_mode"] == "review"
        st, got = _req(base + "/api/state", headers=headers)
        assert st == 200 and got["state"]["rule_filter"] == "placeholder_mismatch"
        assert "modqaViewModeBtn" in html and "modqaMoreBtn" in html and "Потеряна или изменена служебная метка" in html
        assert "modqaHotkeysHelp" in html

        # SRV-14: Server-side paginated /api/issues endpoint
        st, page = _req(base + "/api/issues?offset=0&limit=1", headers=headers)
        assert st == 200 and page["ok"] is True and page["limit"] == 1 and len(page["issues"]) <= 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
