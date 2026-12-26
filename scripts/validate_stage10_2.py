from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ALLOWED_LABELS = frozenset({
    "ошибка подтверждена",
    "ошибка вероятна",
    "корректный перевод",
    "рекомендация",
    "неясно",
})

ALLOWED_PROVENANCE = frozenset({
    "objective_structural_check",
    "ai_single_reviewer_draft",
    "human_verified",
    "human_double_verified",
})


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_labeled_row(row: dict, *, is_issue: bool) -> list[str]:
    errors: list[str] = []
    required_common = (
        "corpus",
        "snapshot_sha256",
        "record_uid",
        "record_ordinal",
        "original",
        "translation",
        "label",
        "rationale",
        "source",
        "reviewer_provenance",
    )
    for field in required_common:
        if field not in row:
            errors.append(f"missing field: {field}")
    if is_issue:
        for field in ("analyzer", "rule_id", "defect_id"):
            if not row.get(field):
                errors.append(f"missing issue field: {field}")
    else:
        for field in ("stratum", "stratum_weight", "seed", "missed_defects"):
            if field not in row:
                errors.append(f"missing unflagged field: {field}")

    label = row.get("label")
    if label not in ALLOWED_LABELS:
        errors.append(f"invalid label: {label!r}")

    prov = row.get("reviewer_provenance")
    if prov not in ALLOWED_PROVENANCE:
        errors.append(f"invalid reviewer_provenance: {prov!r}")

    if not str(row.get("rationale") or "").strip():
        errors.append("empty rationale")
    if not str(row.get("source") or "").strip():
        errors.append("empty source")

    # Stage 10.2 second-reviewer invariant: disputed cases without a 2nd reviewer MUST remain 'неясно'
    if row.get("disputed") and not row.get("second_reviewer") and label != "неясно":
        errors.append(
            f"disputed row without second_reviewer must have label='неясно', got {label!r}"
        )

    return errors


def validate_stage10_2_workspace(protocol_root: Path) -> tuple[bool, dict]:
    manifest_path = protocol_root / "stage10_2_manifest.json"
    hist_path = protocol_root / "historical_340_observation.json"
    labeling_dir = protocol_root / "labeling_10_2"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    hist = json.loads(hist_path.read_text(encoding="utf-8"))

    all_errors: list[str] = []
    summary = {
        "protocol_version": manifest.get("protocol_version"),
        "seed": manifest.get("seed"),
        "historical_340_preserved": hist.get("total_historical_issues") == 340
        and hist.get("reproducible_as_original_340") is False,
        "corpora": {},
    }

    for cname, cinfo in manifest["corpora"].items():
        frozen_xml = Path(cinfo["frozen_xml_path"])
        actual_sha = sha256_file(frozen_xml)
        if actual_sha != cinfo["frozen_xml_sha256"]:
            all_errors.append(f"{cname}: frozen XML sha256 mismatch")

        issues_path = labeling_dir / f"{cname}_issues_labeled.jsonl"
        unflagged_path = labeling_dir / f"{cname}_unflagged_labeled.jsonl"

        issue_rows = [json.loads(l) for l in issues_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        unflagged_rows = [json.loads(l) for l in unflagged_path.read_text(encoding="utf-8").splitlines() if l.strip()]

        for idx, r in enumerate(issue_rows):
            errs = validate_labeled_row(r, is_issue=True)
            if r.get("snapshot_sha256") != actual_sha:
                errs.append("snapshot_sha256 mismatch")
            if errs:
                all_errors.append(f"{cname} issue[{idx}]: {'; '.join(errs)}")

        flagged_uids = {r["record_uid"] for r in issue_rows}
        for idx, r in enumerate(unflagged_rows):
            errs = validate_labeled_row(r, is_issue=False)
            if r.get("snapshot_sha256") != actual_sha:
                errs.append("snapshot_sha256 mismatch")
            if r.get("record_uid") in flagged_uids:
                errs.append("unflagged row overlaps with flagged issue record_uid")
            if errs:
                all_errors.append(f"{cname} unflagged[{idx}]: {'; '.join(errs)}")

        # Check minimum 300 unflagged when population permits
        raw_total = int(cinfo["raw_xml_records"])
        if raw_total - len(flagged_uids) >= 300 and len(unflagged_rows) < 300:
            all_errors.append(f"{cname}: unflagged sample {len(unflagged_rows)} < 300")

        # Check stratum weights match population / sampled
        for s_key, smeta in cinfo["strata"].items():
            if smeta["sampled"] > 0:
                expected_w = round(smeta["population"] / smeta["sampled"], 6)
                if abs(expected_w - smeta["weight"]) > 1e-5:
                    all_errors.append(f"{cname} stratum {s_key}: weight mismatch")

        summary["corpora"][cname] = {
            "immutable_verified": actual_sha == cinfo["frozen_xml_sha256"],
            "issues_labeled": len(issue_rows),
            "issues_by_label": dict(Counter(r["label"] for r in issue_rows)),
            "issues_by_provenance": dict(Counter(r["reviewer_provenance"] for r in issue_rows)),
            "unflagged_labeled": len(unflagged_rows),
            "unflagged_by_label": dict(Counter(r["label"] for r in unflagged_rows)),
            "unflagged_missed_defects": sum(len(r.get("missed_defects") or []) for r in unflagged_rows),
            "strata_count": len(cinfo["strata"]),
        }

    summary["validation_ok"] = len(all_errors) == 0
    summary["error_count"] = len(all_errors)
    summary["errors"] = all_errors[:20]
    return len(all_errors) == 0, summary


def main() -> int:
    protocol_root = Path(__file__).resolve().parent.parent / "qa_workspace" / "stage10_protocol"
    ok, summary = validate_stage10_2_workspace(protocol_root)
    out_path = protocol_root / "stage10_2_validation_summary.json"
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
