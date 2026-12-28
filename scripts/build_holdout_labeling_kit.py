"""Generate a reproducible 6-game blinded labeling kit for QA-A11 (no pre-filled AI labels)."""
from __future__ import annotations

import csv
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.parsers.eet_parser import EetParser

CORPORA: list[tuple[str, str, str]] = [
    ("oblivion", "BigBusiness", r"D:\Projects\ESP\oblivion\Big Business_CEC8BC70_ru.xml"),
    ("oblivion", "Guards", r"D:\Projects\oblivion-mod-translator\work\Guards_84C20E98\Guards_84C20E98_ru.xml"),
    ("fallout3", "FO3_ab_v4", r"D:\Projects\follaut3-mod-translator\work\ab_v4\B_with_skill.xml"),
    ("vegas", "MojaveArchive", r"D:\Projects\vegas-mod-translator\work\MojaveArchive_222B00D4\MojaveArchive_222B00D4_ru.xml"),
    ("morrowind", "MW_ab_v2", r"D:\Projects\morrowind-mod-translator\work\ab_v2\B_with_skill.xml"),
    ("skyrim", "SK_ab_v2", r"D:\Projects\skyrim-mod-translator\work\ab_v2\B_with_skill.xml"),
    ("fallout4", "LondonWorldSpace", r"D:\Projects\fallout4-mod-translator\work\LondonWorldSpace_AC4EA662\LondonWorldSpace_ru.xml"),
]

SEED = 20261228
MAX_FLAGGED_PER_RULE = 5
MAX_UNFLAGGED_PER_GAME = 20


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    rng = random.Random(SEED)
    out_dir = Path("qa_workspace/qa_a11_holdout_kit")
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = QaConfig(language_tool=False)
    rows: list[dict[str, str]] = []
    manifest_sources: list[dict[str, object]] = []

    for game, label, raw_path in CORPORA:
        path = Path(raw_path)
        if not path.is_file():
            continue
        res = QAEngine(profile=game, config=cfg).check_project(path, progress=False)
        flagged_by_rule: dict[str, list] = defaultdict(list)
        flagged_ids: set[str] = set()
        for issue in res.issues:
            # Skip partial-export untranslated_status_zero noise from holdout precision sampling
            if issue.rule_id == "untranslated_status_zero":
                continue
            flagged_by_rule[f"{issue.analyzer}.{issue.rule_id}"].append(issue)
            flagged_ids.add(issue.record_id)

        picked_flagged = 0
        for rule_key, items in sorted(flagged_by_rule.items()):
            sample = items if len(items) <= MAX_FLAGGED_PER_RULE else rng.sample(items, MAX_FLAGGED_PER_RULE)
            for iss in sample:
                rows.append(
                    {
                        "sample_id": f"{game}_{label}_F_{picked_flagged:03d}",
                        "game": game,
                        "mod": label,
                        "bucket": "flagged",
                        "rule": rule_key,
                        "record_id": iss.record_id,
                        "original": iss.original_text[:400],
                        "translation": iss.translated_text[:400],
                        "fragment": iss.original_fragment[:200],
                        "reviewer_1_label": "",
                        "reviewer_2_label": "",
                        "reviewer_notes": "",
                    }
                )
                picked_flagged += 1

        parser = EetParser(max_file_bytes=cfg.max_file_bytes, max_field_chars=cfg.max_field_chars)
        unflagged = [r for r in parser.iter_records(path) if r.has_translation and r.record_id not in flagged_ids]
        unflagged_sample = (
            unflagged if len(unflagged) <= MAX_UNFLAGGED_PER_GAME else rng.sample(unflagged, MAX_UNFLAGGED_PER_GAME)
        )
        for idx, rec in enumerate(unflagged_sample):
            rows.append(
                {
                    "sample_id": f"{game}_{label}_U_{idx:03d}",
                    "game": game,
                    "mod": label,
                    "bucket": "unflagged",
                    "rule": "",
                    "record_id": rec.record_id,
                    "original": rec.original[:400],
                    "translation": rec.translation[:400],
                    "fragment": "",
                    "reviewer_1_label": "",
                    "reviewer_2_label": "",
                    "reviewer_notes": "",
                }
            )

        manifest_sources.append(
            {
                "game": game,
                "mod": label,
                "file": str(path),
                "sha256": _sha256_file(path),
                "records_checked": res.summary.records_checked,
                "flagged_sampled": picked_flagged,
                "unflagged_sampled": len(unflagged_sample),
            }
        )

    jsonl_path = out_dir / "holdout_6games_sample.jsonl"
    csv_path = out_dir / "holdout_6games_sample.csv"
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    fieldnames = list(rows[0].keys()) if rows else []
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    manifest = {
        "schema_version": "1.0",
        "task": "QA-A11",
        "seed": SEED,
        "language_tool_enabled": False,
        "total_rows": len(rows),
        "allowed_labels": ["TP", "FP", "FN", "TN", "unclear"],
        "sources": manifest_sources,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Generated {len(rows)} rows across {len(manifest_sources)} corpora in {out_dir}")


if __name__ == "__main__":
    main()
