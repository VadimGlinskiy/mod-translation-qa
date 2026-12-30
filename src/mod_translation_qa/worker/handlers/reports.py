"""HTML/JSON/CSV report and decisions export helpers (AUD2-15)."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mod_translation_qa.reports.html_report import write_html_report
from mod_translation_qa.reports.json_report import write_json_report
from mod_translation_qa.services import ServiceError


def _csv_safe(val: Any) -> str:
    s = "" if val is None else str(val)
    if s and s[0] in ("=", "+", "-", "@"):
        return "'" + s
    return s


def export_report(last_result: Any, fmt: str, out_path: Path) -> Path:
    fmt_low = fmt.lower()
    if fmt_low == "html":
        return write_html_report(last_result, out_path)
    if fmt_low == "json":
        return write_json_report(last_result, out_path)
    if fmt_low == "csv":
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                ["severity", "category", "analyzer", "rule_id", "record_id", "message", "original_fragment", "suggestion"]
            )
            for i in last_result.issues:
                writer.writerow([
                    _csv_safe(i.severity.value),
                    _csv_safe(i.category.value),
                    _csv_safe(i.analyzer),
                    _csv_safe(i.rule_id),
                    _csv_safe(i.record_id),
                    _csv_safe(i.message),
                    _csv_safe(i.original_fragment),
                    _csv_safe(i.suggestion or ""),
                ])
        return out_path
    raise ServiceError("bad_request", f"unsupported export format: {fmt}")


def export_decisions_json(
    *,
    decisions_path: Path,
    xml_path: Path,
    profile_id: str,
    out_path: Path,
) -> dict[str, Any]:
    from mod_translation_qa.services.safety import sha256_file
    from mod_translation_qa.storage.decisions import DecisionStore

    items = [
        d.to_dict()
        for d in DecisionStore(decisions_path)._load_all()
        if d.mod_scope == xml_path.stem
    ]
    payload = {
        "schema_version": "1.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "mod_scope": xml_path.stem,
        "profile_id": profile_id,
        "file_sha256": sha256_file(xml_path),
        "decisions": items,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"output_path": str(out_path), "count": len(items), "schema_version": "1.0"}
