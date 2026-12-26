from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from mod_translation_qa._version import __version__
from mod_translation_qa.integrations.eet import OblivionTranslatorIntegration
from mod_translation_qa.profiles.loader import load_profile

ALLOWED_LABELS = (
    "ошибка подтверждена",
    "ошибка вероятна",
    "корректный перевод",
    "рекомендация",
    "неясно",
)

ALLOWED_PROVENANCE = (
    "objective_structural_check",
    "ai_single_reviewer_draft",
    "human_verified",
    "human_double_verified",
    "unreviewed",
)

HISTORICAL_340_OBSERVATION = {
    "observation_id": "stage10_historical_340",
    "source_commit": "02aaf709f67755cd54481ed826e5785b3a088971",
    "source_doc": "docs/STAGE10_ACCEPTANCE.md (removed in 2f7b9c8)",
    "recorded_date": "2026-12-24",
    "mode": "technical analyzer only, LanguageTool disabled",
    "reproducible_as_original_340": False,
    "reason_not_reproducible": (
        "Per-issue JSON reports from commit 02aaf70 were not persisted to disk, "
        "and Stage 10.4 subsequently refined noisy technical rules "
        "(tag attribute normalization, book dropcaps, line breaks, copied_original/untranslated_fragment). "
        "Per Stage 10.2 protocol, the original 340 count is preserved strictly as a historical observation "
        "and is NOT padded or forced to 340 on the current codebase."
    ),
    "corpora": {
        "ShroudOverStalrousManor": {
            "records_checked": 1423,
            "total_issues": 5,
            "by_rule": {
                "placeholder_mismatch": 3,
                "line_break_mismatch": 2,
            },
        },
        "OrdenDesDrachen_fresh": {
            "records_checked": 19268,
            "total_issues": 335,
            "by_rule": {
                "copied_original": 261,
                "tag_mismatch": 23,
                "placeholder_mismatch": 16,
                "untranslated_fragment": 17,
                "line_break_mismatch": 13,
                "book_dropcap_mismatch": 4,
                "space_before_punctuation": 1,
            },
        },
    },
    "total_historical_issues": 340,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_directory_files(directory: Path, patterns: tuple[str, ...] = ("*.yaml", "*.yml")) -> dict[str, str]:
    digests: dict[str, str] = {}
    if not directory.is_dir():
        return digests
    files = sorted(p for pat in patterns for p in directory.glob(pat) if p.is_file())
    for file_path in files:
        digests[file_path.relative_to(directory).as_posix()] = sha256_file(file_path)
    return digests


def combined_digest(file_digests: dict[str, str]) -> str:
    payload = json.dumps(file_digests, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def make_readonly(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IREAD)
    except OSError:
        pass


def copy_frozen(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            os.chmod(dst, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
    shutil.copy2(src, dst)
    make_readonly(dst)
    return sha256_file(dst)


def assign_defect_ids(issues: list[dict]) -> tuple[list[dict], int]:
    enriched: list[dict] = []
    groups: dict[tuple, str] = {}
    counter = 0
    for item in issues:
        rec_id = str(item.get("record_uid") or item.get("record_id") or "")
        start = item.get("fragment_start")
        end = item.get("fragment_end")
        frag = str(item.get("original_fragment") or "").strip().casefold()
        if start is not None and end is not None:
            key = (rec_id, "span", int(start), int(end))
        elif frag:
            key = (rec_id, "frag", frag)
        else:
            key = (rec_id, "rule", str(item.get("rule_id") or ""))
        defect_id = groups.get(key)
        if defect_id is None:
            counter += 1
            defect_id = f"def_{counter:05d}"
            groups[key] = defect_id
        row = dict(item)
        row["defect_id"] = defect_id
        enriched.append(row)
    return enriched, counter


def parse_raw_xml_records(xml_path: Path) -> list[dict]:
    """Parse raw EET XML records BEFORE any QA filters (including empty fields and STATUS=0)."""
    root = ET.parse(xml_path).getroot()
    records: list[dict] = []
    for ordinal, esp in enumerate(root.findall("ESP")):
        grup = (esp.findtext("GRUP") or "").strip()
        champ = (esp.findtext("CHAMP") or "").strip()
        form_id = (esp.findtext("ID") or "").strip()
        edid = (esp.findtext("EDID") or "").strip()
        index = (esp.findtext("INDEX") or "0").strip()
        record_id = f"{grup}:{form_id}:{edid}:{champ}:{index}"
        record_uid = f"{grup}|{form_id}|{edid}|{champ}|{index}"
        records.append({
            "record_ordinal": ordinal,
            "record_id": record_id,
            "record_uid": record_uid,
            "grup": grup,
            "champ": champ,
            "edid": edid,
            "status": (esp.findtext("STATUS") or "").strip(),
            "original": esp.findtext("ORIGINAL") or "",
            "translation": esp.findtext("TRADUIT") or "",
        })
    return records


def build_stratified_sample(
    records: list[dict],
    *,
    flagged_record_keys: set[tuple[str, int]],
    flagged_record_ids: set[str],
    seed: str,
    target_size: int,
    snapshot_sha256: str,
    corpus: str,
) -> tuple[list[dict], dict[str, dict]]:
    """Deterministic SHA-256 stratified sample by (GRUP, CHAMP) from raw unflagged records."""
    strata: dict[str, list[dict]] = defaultdict(list)
    for rec in records:
        if (rec["record_uid"], rec["record_ordinal"]) in flagged_record_keys:
            continue
        if rec["record_id"] in flagged_record_ids:
            continue
        stratum = f"{rec['grup']}.{rec['champ']}"
        strata[stratum].append(rec)

    total_pool = sum(len(v) for v in strata.values())
    if total_pool == 0:
        return [], {}

    effective_target = min(target_size, total_pool)
    allocations: dict[str, int] = {}
    for s_key, items in sorted(strata.items()):
        allocations[s_key] = max(1, round(effective_target * len(items) / total_pool))

    while sum(allocations.values()) > effective_target:
        largest = max((k for k, v in allocations.items() if v > 1), key=lambda k: allocations[k], default=None)
        if largest is None:
            break
        allocations[largest] -= 1
    while sum(allocations.values()) < effective_target:
        candidates = [k for k in sorted(strata) if allocations[k] < len(strata[k])]
        if not candidates:
            break
        best = max(candidates, key=lambda k: len(strata[k]) - allocations[k])
        allocations[best] += 1

    sampled: list[dict] = []
    strata_meta: dict[str, dict] = {}
    for s_key, items in sorted(strata.items()):
        ranked = sorted(
            items,
            key=lambda r: hashlib.sha256(
                f"{seed}:{r['record_uid']}:{r['record_ordinal']}".encode("utf-8")
            ).hexdigest(),
        )
        take = min(allocations.get(s_key, 0), len(ranked))
        weight = round(len(ranked) / take, 6) if take > 0 else 0.0
        strata_meta[s_key] = {
            "population": len(ranked),
            "sampled": take,
            "weight": weight,
        }
        for rec in ranked[:take]:
            sampled.append({
                "corpus": corpus,
                "snapshot_sha256": snapshot_sha256,
                "seed": seed,
                "record_ordinal": rec["record_ordinal"],
                "record_id": rec["record_id"],
                "record_uid": rec["record_uid"],
                "grup": rec["grup"],
                "champ": rec["champ"],
                "edid": rec["edid"],
                "stratum": s_key,
                "stratum_weight": weight,
                "status": rec["status"],
                "original": rec["original"],
                "translation": rec["translation"],
                "label": "",
                "missed_defects": [],
                "rationale": "",
                "source": "",
                "reviewer_provenance": "unreviewed",
                "second_reviewer": None,
                "disputed": False,
            })
    return sampled, strata_meta


def build_issue_rows(
    corpus: str,
    snapshot_sha256: str,
    report: dict,
) -> tuple[list[dict], int]:
    raw_issues = report.get("issues") or []
    enriched, unique_defects = assign_defect_ids(raw_issues)
    rows: list[dict] = []
    for item in enriched:
        rows.append({
            "corpus": corpus,
            "snapshot_sha256": snapshot_sha256,
            "defect_id": item["defect_id"],
            "issue_id": item.get("issue_id"),
            "record_id": item.get("record_id"),
            "record_uid": item.get("record_uid"),
            "record_ordinal": item.get("record_ordinal"),
            "analyzer": item.get("analyzer"),
            "rule_id": item.get("rule_id"),
            "severity": item.get("severity"),
            "category": item.get("category"),
            "original": item.get("original_text") or "",
            "translation": item.get("translated_text") or "",
            "original_fragment": item.get("original_fragment"),
            "suggestion": item.get("suggestion"),
            "message": item.get("message"),
            "label": "",
            "rationale": "",
            "source": "",
            "reviewer_provenance": "unreviewed",
            "second_reviewer": None,
            "disputed": False,
        })
    return rows, unique_defects


def git_info(repo_root: Path) -> tuple[str, bool]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"], cwd=repo_root, capture_output=True, text=True
        ).stdout.strip()
    )
    return commit, dirty


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare Stage 10.2 frozen snapshots, issue sets, and stratified unflagged samples.")
    parser.add_argument("--output-root", default="qa_workspace/stage10_protocol")
    parser.add_argument("--seed", default="stage10_v1")
    parser.add_argument("--sample-size", type=int, default=300)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    out_root = (repo_root / args.output_root).resolve()
    frozen_root = out_root / "frozen_corpora"
    tech_runs_root = out_root / "technical_runs"
    labeling_root = out_root / "labeling_10_2"
    for d in (frozen_root, tech_runs_root, labeling_root):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Persist historical 340 observation
    hist_path = out_root / "historical_340_observation.json"
    hist_path.write_text(
        json.dumps(HISTORICAL_340_OBSERVATION, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    profile = load_profile("oblivion")
    profile_dir = repo_root / "src" / "mod_translation_qa" / "profiles" / "oblivion"
    profile_files = sha256_directory_files(profile_dir)
    profile_digest = combined_digest(profile_files)
    commit, is_dirty = git_info(repo_root)

    manifest = {
        "protocol_version": "10.2",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "qa_version": __version__,
        "git_commit": commit,
        "git_dirty": is_dirty,
        "profile_id": profile.meta.id,
        "profile_version": profile.version,
        "profile_sha256": profile_digest,
        "seed": args.seed,
        "target_unflagged_sample_size": args.sample_size,
        "allowed_labels": list(ALLOWED_LABELS),
        "allowed_provenance": list(ALLOWED_PROVENANCE),
        "historical_340_observation": str(hist_path),
        "corpora": {},
    }

    # 2. Freeze ShroudOverStalrousManor & OrdenDesDrachen_fresh
    shroud_dir = frozen_root / "shroud"
    shroud_dir.mkdir(parents=True, exist_ok=True)
    shroud_src = copy_frozen(
        Path(r"D:\Projects\oblivion-mod-translator\work\ShroudOverStalrousManor\orig_backup.xml"),
        shroud_dir / "source_ShroudOverStalrousManor.xml",
    )
    shroud_tr_path = shroud_dir / "translated_ShroudOverStalrousManor.xml"
    shroud_tr_sha = copy_frozen(
        Path(r"D:\Projects\ESP\Проверка EET4\Поместье перевод.xml"),
        shroud_tr_path,
    )

    orden_dir = frozen_root / "orden"
    orden_dir.mkdir(parents=True, exist_ok=True)
    orden_src = copy_frozen(
        Path(r"D:\Projects\oblivion-mod-translator\work\OrdenDesDrachen_fresh\orig_backup.xml"),
        orden_dir / "source_OrdenDesDrachen_fresh.xml",
    )
    orden_tr_path = orden_dir / "effective_OrdenDesDrachen_fresh.xml"
    if orden_tr_path.exists():
        try:
            os.chmod(orden_tr_path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
    adapter = OblivionTranslatorIntegration()
    adapter.materialize_work_xml(
        Path(r"D:\Projects\oblivion-mod-translator\work\OrdenDesDrachen_fresh"),
        orden_tr_path,
    )
    make_readonly(orden_tr_path)
    orden_tr_sha = sha256_file(orden_tr_path)

    # Run technical-only QA on frozen shroud and orden
    tech_specs = [
        ("shroud", shroud_tr_path, shroud_tr_sha, shroud_src, "regression_technical"),
        ("orden", orden_tr_path, orden_tr_sha, orden_src, "regression_technical"),
    ]
    for cname, xml_path, xml_sha_before, src_sha, split_role in tech_specs:
        report_path = tech_runs_root / f"{cname}_frozen_technical.json"
        cli_cmd = [
            sys.executable, "-m", "mod_translation_qa",
            "check", str(xml_path),
            "--profile", "oblivion",
            "--analyzers", "technical",
            "--no-language-tool",
            "--report", "json",
            "--output", str(report_path),
            "--quiet",
        ]
        proc = subprocess.run(cli_cmd, cwd=repo_root, capture_output=True, text=True, encoding="utf-8")
        if proc.returncode not in (0, 2):
            raise RuntimeError(f"modqa check failed for {cname}: {proc.stderr}")
        xml_sha_after = sha256_file(xml_path)
        assert xml_sha_before == xml_sha_after, f"Frozen XML mutated for {cname}!"

        report = json.loads(report_path.read_text(encoding="utf-8"))
        issue_rows, unique_defects = build_issue_rows(cname, xml_sha_before, report)
        issues_path = labeling_root / f"{cname}_issues_10_2.jsonl"
        write_jsonl(issues_path, issue_rows)

        raw_records = parse_raw_xml_records(xml_path)
        flagged_keys = {(str(r["record_uid"] or ""), int(r["record_ordinal"])) for r in issue_rows if r["record_ordinal"] is not None}
        flagged_ids = {str(r["record_id"] or "") for r in issue_rows}
        sample_rows, strata_meta = build_stratified_sample(
            raw_records,
            flagged_record_keys=flagged_keys,
            flagged_record_ids=flagged_ids,
            seed=args.seed,
            target_size=args.sample_size,
            snapshot_sha256=xml_sha_before,
            corpus=cname,
        )
        sample_path = labeling_root / f"{cname}_unflagged_10_2.jsonl"
        write_jsonl(sample_path, sample_rows)

        manifest["corpora"][cname] = {
            "corpus": cname,
            "split_role": split_role,
            "mode": "technical_only_frozen_xml",
            "source_xml_sha256": src_sha,
            "frozen_xml_path": str(xml_path),
            "frozen_xml_sha256": xml_sha_before,
            "immutable_verified": xml_sha_before == xml_sha_after,
            "raw_xml_records": len(raw_records),
            "issue_count": len(issue_rows),
            "unique_defect_count": unique_defects,
            "unflagged_sample_count": len(sample_rows),
            "strata_count": len(strata_meta),
            "strata": strata_meta,
            "report_json": str(report_path),
            "issues_jsonl": str(issues_path),
            "unflagged_jsonl": str(sample_path),
        }
        print(
            f"[10.2 PREP] {cname}: sha={xml_sha_before[:12]} issues={len(issue_rows)} "
            f"unique_defects={unique_defects} unflagged={len(sample_rows)}/{len(raw_records)}"
        )

    # 3. Enrich existing Stage 10.1 standalone corpora (saturalia, thundercat) into labeling_10_2
    p10_1 = json.loads((out_root / "protocol_10_1_manifest.json").read_text(encoding="utf-8"))
    for cname in ("saturalia", "thundercat"):
        cinfo = p10_1["corpora"][cname]
        xml_path = Path(cinfo["frozen_xml_path"])
        xml_sha = sha256_file(xml_path)
        assert xml_sha == cinfo["frozen_xml_sha256"], f"Stage 10.1 frozen XML hash mismatch for {cname}!"
        report_path = Path(cinfo["artifacts"]["report_json"])
        report = json.loads(report_path.read_text(encoding="utf-8"))
        issue_rows, unique_defects = build_issue_rows(cname, xml_sha, report)
        issues_path = labeling_root / f"{cname}_issues_10_2.jsonl"
        write_jsonl(issues_path, issue_rows)

        raw_records = parse_raw_xml_records(xml_path)
        flagged_keys = {(str(r["record_uid"] or ""), int(r["record_ordinal"])) for r in issue_rows if r["record_ordinal"] is not None}
        flagged_ids = {str(r["record_id"] or "") for r in issue_rows}
        sample_rows, strata_meta = build_stratified_sample(
            raw_records,
            flagged_record_keys=flagged_keys,
            flagged_record_ids=flagged_ids,
            seed=args.seed,
            target_size=args.sample_size,
            snapshot_sha256=xml_sha,
            corpus=cname,
        )
        sample_path = labeling_root / f"{cname}_unflagged_10_2.jsonl"
        write_jsonl(sample_path, sample_rows)

        manifest["corpora"][cname] = {
            "corpus": cname,
            "split_role": cinfo["split_role"],
            "mode": "standalone_full_frozen_xml",
            "source_xml_sha256": cinfo["source_xml_sha256"],
            "frozen_xml_path": str(xml_path),
            "frozen_xml_sha256": xml_sha,
            "immutable_verified": True,
            "raw_xml_records": len(raw_records),
            "issue_count": len(issue_rows),
            "unique_defect_count": unique_defects,
            "unflagged_sample_count": len(sample_rows),
            "strata_count": len(strata_meta),
            "strata": strata_meta,
            "report_json": str(report_path),
            "issues_jsonl": str(issues_path),
            "unflagged_jsonl": str(sample_path),
        }
        print(
            f"[10.2 PREP] {cname}: sha={xml_sha[:12]} issues={len(issue_rows)} "
            f"unique_defects={unique_defects} unflagged={len(sample_rows)}/{len(raw_records)}"
        )

    manifest_path = out_root / "stage10_2_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Stage 10.2 manifest written: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
