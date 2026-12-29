from __future__ import annotations

import io
import json

from mod_translation_qa.worker import WorkerServer


def test_worker_rules_catalog_returns_human_russian_entries() -> None:
    req = json.dumps({"request_id": "rc1", "method": "rules.catalog", "params": {}}) + "\n"
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO(req), stdout=out, stderr=io.StringIO()).serve_forever()
    msg = json.loads(out.getvalue().strip())
    assert msg["ok"] is True
    rules = msg["result"]["rules"]
    assert "placeholder_mismatch" in rules
    assert "script_code_modified" in rules
    for rule_id, entry in rules.items():
        assert entry.get("title"), f"missing title for {rule_id}"
        assert entry.get("consequence"), f"missing consequence for {rule_id}"
        assert entry.get("recommendation"), f"missing recommendation for {rule_id}"
