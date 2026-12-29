from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>TermLine</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Wood Handle</ORIGINAL><TRADUIT>Деревянная ручка</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_context_discover_is_strictly_readonly(tmp_path: Path) -> None:
    xml = tmp_path / "term_mod.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    # Simulate a translator work folder with JSON glossary
    work_dir = tmp_path / "work" / "term_mod"
    work_dir.mkdir(parents=True)
    glossary_path = work_dir / "glossary.json"
    glossary_raw = json.dumps(
        [{"source": "Wood Handle", "target": "Деревянная рукоять", "approved": True}],
        ensure_ascii=False,
    ).encode("utf-8")
    glossary_path.write_bytes(glossary_raw)
    before_sha = sha256_bytes(glossary_raw)

    reqs = [
        json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "d", "method": "context.discover", "params": {}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip())}

    assert by_id["d"]["ok"] is True
    assert by_id["d"]["result"]["bdd_loaded"] is False
    # Glossary and work directory untouched (read-only guarantee)
    assert sha256_bytes(glossary_path.read_bytes()) == before_sha
    assert sorted(p.name for p in work_dir.iterdir()) == ["glossary.json"]
