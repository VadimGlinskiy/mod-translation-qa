"""Tests for local `modqa serve` live Apply / Rollback HTTP server."""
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
    '  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>TestLine</EDID>'
    '<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>I joined the Brotherhood of Steel.</ORIGINAL>'
    '<TRADUIT>Я вступил в Братство Железа.</TRADUIT></ESP>\n'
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


def test_serve_apply_conflict_csrf_and_rollback(tmp_path: Path) -> None:
    xml_path = tmp_path / "mod.xml"
    original_bytes = b"\xef\xbb\xbf" + FIXTURE_XML.encode("utf-8")
    xml_path.write_bytes(original_bytes)

    rec = next(EetParser().iter_records(xml_path))
    result = QAEngine("fallout4").check_file(xml_path, progress=False)
    server, state = create_server(xml_path, result, port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(base + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "Применить исправление" in html
            assert state.token in html

        # Missing CSRF token -> 403
        st, _ = _req(base + "/api/apply", method="POST", body={"record_id": rec.record_id, "after_text": "x"})
        assert st == 403

        headers = {"Content-Type": "application/json", "X-ModQA-Token": state.token}

        # Stale expected_text -> 409 without modifying file
        st, _ = _req(
            base + "/api/apply",
            method="POST",
            headers=headers,
            body={"record_id": rec.record_id, "after_text": "new", "expected_text": "WRONG"},
        )
        assert st == 409
        assert xml_path.read_bytes() == original_bytes

        # Valid apply -> writes XML, returns backup_path
        st, data = _req(
            base + "/api/apply",
            method="POST",
            headers=headers,
            body={
                "record_id": rec.record_id,
                "after_text": "Я вступил в Братство Стали.",
                "expected_text": rec.translation,
            },
        )
        assert st == 200 and data["ok"] is True
        assert "Братство Стали" in xml_path.read_text(encoding="utf-8-sig")
        assert Path(data["backup_path"]).is_file()

        # Rollback -> restores exact original bytes
        st, rb = _req(
            base + "/api/rollback",
            method="POST",
            headers=headers,
            body={"backup_path": data["backup_path"]},
        )
        assert st == 200 and rb["ok"] is True
        assert xml_path.read_bytes() == original_bytes

        # Reject -> persists false_positive decision into .qa_decisions.json
        st, rej = _req(
            base + "/api/reject",
            method="POST",
            headers=headers,
            body={"record_id": rec.record_id, "rule_id": "test_rule", "scope": "record"},
        )
        assert st == 200 and rej["ok"] is True
        dec_path = Path(rej["decisions_path"])
        assert dec_path.is_file()
        saved = json.loads(dec_path.read_text(encoding="utf-8"))
        assert len(saved) == 1
        assert saved[0]["verdict"] == "false_positive"
        assert saved[0]["record_uid"] == rec.record_id
        assert saved[0]["rule_id"] == "test_rule"

        # Bulk replace dry_run -> does not touch file
        st, prev = _req(
            base + "/api/bulk-replace",
            method="POST",
            headers=headers,
            body={"find": "Братство Железа", "replace": "Братство Стали", "dry_run": True},
        )
        assert st == 200 and prev["matched_records"] == 1 and prev["occurrences"] == 1
        assert xml_path.read_bytes() == original_bytes

        # Bulk replace apply -> updates atomically with backup, then rollback restores bytes
        st, bulk = _req(
            base + "/api/bulk-replace",
            method="POST",
            headers=headers,
            body={"find": "Братство Железа", "replace": "Братство Стали", "dry_run": False},
        )
        assert st == 200 and bulk["applied_records"] == 1
        assert "Братство Стали" in xml_path.read_text(encoding="utf-8-sig")
        st, rb2 = _req(base + "/api/rollback", method="POST", headers=headers, body={"backup_path": bulk["backup_path"]})
        assert st == 200 and rb2["ok"] is True
        assert xml_path.read_bytes() == original_bytes
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
