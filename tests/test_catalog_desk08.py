from __future__ import annotations

import io
import json

from mod_translation_qa.core.registry import ANALYZER_ORDER
from mod_translation_qa.services.catalog import ANALYZER_META, CHECK_PRESETS, get_analyzers_catalog
from mod_translation_qa.worker import WorkerServer


def test_catalog_covers_all_analyzers_and_valid_presets() -> None:
    data = get_analyzers_catalog()
    assert data["analyzers"] == list(ANALYZER_ORDER)
    for name in ANALYZER_ORDER:
        assert name in ANALYZER_META
        assert ANALYZER_META[name]["title"]
        assert ANALYZER_META[name]["description"]
    assert len(CHECK_PRESETS) == 6
    valid = set(ANALYZER_ORDER)
    for preset_id, preset in CHECK_PRESETS.items():
        assert preset["title"]
        assert preset["analyzers"]
        assert set(preset["analyzers"]).issubset(valid), f"bad analyzer in preset {preset_id}"


def test_worker_analyzers_list_returns_catalog_and_presets() -> None:
    req = json.dumps({"request_id": "cat1", "method": "analyzers.list", "params": {}}) + "\n"
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO(req), stdout=out, stderr=io.StringIO()).serve_forever()
    msg = json.loads(out.getvalue().strip())
    assert msg["ok"] is True
    assert len(msg["result"]["catalog"]) == len(ANALYZER_ORDER)
    assert "recommended" in msg["result"]["presets"]
    assert "pre_release" in msg["result"]["presets"]
