from __future__ import annotations

from pathlib import Path
from typing import Any

from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.parsers.eet_parser import EetParser

_SERVICE_FIELDS = ("GRUP", "ID", "EDID", "CHAMP", "INDEX")


def compare_against_control_export(
    translated_xml: str | Path,
    control_xml: str | Path,
) -> dict[str, Any]:
    """Compare a translated EET/XML against an explicit control export of the same version (X09)."""
    trad_path = Path(translated_xml).resolve()
    ctrl_path = Path(control_xml).resolve()
    parser = EetParser()
    trad_doc = parser.open(trad_path)
    ctrl_doc = parser.open(ctrl_path)

    ctrl_records = list(ctrl_doc.iter_records())
    trad_records = list(trad_doc.iter_records())

    ctrl_by_uid = {r.record_uid: r for r in ctrl_records}
    trad_by_uid = {r.record_uid: r for r in trad_records}

    deleted: list[dict[str, Any]] = []
    added: list[dict[str, Any]] = []
    original_changed: list[dict[str, Any]] = []
    service_changed: list[dict[str, Any]] = []

    for rec in ctrl_records:
        if rec.record_uid not in trad_by_uid:
            deleted.append({
                "record_uid": rec.record_uid,
                "record_id": rec.record_id,
                "ordinal": rec.ordinal,
                "original": rec.original[:160],
            })

    for rec in trad_records:
        if rec.record_uid not in ctrl_by_uid:
            added.append({
                "record_uid": rec.record_uid,
                "record_id": rec.record_id,
                "ordinal": rec.ordinal,
                "original": rec.original[:160],
            })
            continue
        base = ctrl_by_uid[rec.record_uid]
        if rec.original != base.original:
            original_changed.append({
                "record_uid": rec.record_uid,
                "record_id": rec.record_id,
                "control_original": base.original[:160],
                "translated_original": rec.original[:160],
            })
        for field in _SERVICE_FIELDS:
            if rec.fields.get(field, "") != base.fields.get(field, ""):
                service_changed.append({
                    "record_uid": rec.record_uid,
                    "record_id": rec.record_id,
                    "field": field,
                    "control_value": base.fields.get(field, ""),
                    "translated_value": rec.fields.get(field, ""),
                })
        if rec.status.strip() == "99" and base.status.strip() != "99":
            service_changed.append({
                "record_uid": rec.record_uid,
                "record_id": rec.record_id,
                "field": "STATUS",
                "control_value": base.status,
                "translated_value": rec.status,
                "reason": "disallowed_status_99",
            })

    common_ctrl_order = [r.record_uid for r in ctrl_records if r.record_uid in trad_by_uid]
    common_trad_order = [r.record_uid for r in trad_records if r.record_uid in ctrl_by_uid]
    order_preserved = common_ctrl_order == common_trad_order

    clean = not (deleted or added or original_changed or service_changed)
    return {
        "schema_version": "1.0",
        "translated_xml": str(trad_path),
        "translated_sha256": sha256_bytes(trad_path.read_bytes()),
        "control_xml": str(ctrl_path),
        "control_sha256": sha256_bytes(ctrl_path.read_bytes()),
        "control_count": len(ctrl_records),
        "translated_count": len(trad_records),
        "order_preserved": order_preserved,
        "clean": clean,
        "deleted_records": deleted,
        "added_records": added,
        "original_changed": original_changed,
        "service_field_changed": service_changed,
    }
