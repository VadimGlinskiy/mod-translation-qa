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
from mod_translation_qa.profiles.loader import load_profile

ALLOWED_LABELS = (
    "ошибка подтверждена",
    "ошибка вероятна",
    "корректный перевод",
    "рекомендация",
    "неясно",
)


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
    files = sorted(
        p for pat in patterns for p in directory.glob(pat) if p.is_file()
    )
    for file_path in files:
        digests[file_path.relative_to(directory).as_posix()] = sha256_file(file_path)
    return digests


def combined_digest(file_digests: dict[str, str]) -> str:
    payload = json.dumps(file_digests, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def snapshot_work_digests(work_dir: Path | None) -> dict[str, str]:
    if work_dir is None or not work_dir.is_dir():
        return {}
    digests: dict[str, str] = {}
    candidates = [
        work_dir / "manifest.json",
        work_dir / "GLOSSARY.md",
        work_dir / "PLOT_SUMMARY.md",
        work_dir / "orig_backup.xml",
    ]
    out_dir = work_dir / "out"
    if out_dir.is_dir():
        candidates.extend(sorted(out_dir.glob("*.json")))
    for p in candidates:
        if p.is_file():
            digests[p.relative_to(work_dir).as_posix()] = sha256_file(p)
    return digests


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
    """Group related issues on the same record/span under a shared defect_id."""
    enriched: list[dict] = []
    groups: dict[tuple, str] = {}
    counter = 0
    for item in issues:
        rec_id = str(item.get("record_id") or "")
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
        uid = f"{grup}:{form_id}:{edid}:{champ}:{index}"
        records.append({
            "record_ordinal": ordinal,
            "record_id": uid,
            "grup": grup,
            "champ": champ,
            "status": (esp.findtext("STATUS") or "").strip(),
            "original": esp.findtext("ORIGINAL") or "",
            "translation": esp.findtext("TRADUIT") or "",
        })
    return records


def build_stratified_sample(
    records: list[dict],
    *,
    flagged_record_ids: set[str],
    seed: str,
    target_size: int,
) -> tuple[list[dict], dict[str, dict]]:
    """Deterministic SHA-256 stratified sample by (GRUP, CHAMP) from raw unflagged records."""
    strata: dict[str, list[dict]] = defaultdict(list)
    for rec in records:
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

    # Adjust allocations to match effective_target exactly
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
            key=lambda r: hashlib.sha256(f"{seed}:{r['record_id']}:{r['record_ordinal']}".encode("utf-8")).hexdigest(),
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
                "record_ordinal": rec["record_ordinal"],
                "record_id": rec["record_id"],
                "stratum": s_key,
                "stratum_weight": weight,
                "status": rec["status"],
                "original": rec["original"],
                "translation": rec["translation"],
                "label": "",
                "missed_defects": [],
                "rationale": "",
                "source": "",
            })
    return sampled, strata_meta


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


def parse_corpus_arg(raw: str) -> dict:
    # Format: name=source_xml|translated_xml|work_dir|split_role
    if "=" not in raw:
        raise ValueError(f"Expected name=source|translated|work|role, got: {raw}")
    name, rest = raw.split("=", 1)
    parts = rest.split("|")
    if len(parts) < 2:
        raise ValueError(f"Expected at least source|translated in {raw}")
    return {
        "name": name.strip(),
        "source_xml": Path(parts[0].strip()),
        "translated_xml": Path(parts[1].strip()),
        "work_dir": Path(parts[2].strip()) if len(parts) > 2 and parts[2].strip() else None,
        "split_role": parts[3].strip() if len(parts) > 3 and parts[3].strip() else "regression",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Freeze Stage 10.1 reproducible evaluation protocol.")
    parser.add_argument("--corpus", action="append", required=True, help="name=source_xml|translated_xml|work_dir|split_role")
    parser.add_argument("--profile", default="oblivion")
    parser.add_argument("--output-root", default="qa_workspace/stage10_protocol")
    parser.add_argument("--seed", default="stage10_v1")
    parser.add_argument("--sample-size", type=int, default=300)
    parser.add_argument("--hunspell-dict", default=None)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    out_root = (repo_root / args.output_root).resolve()
    frozen_root = out_root / "frozen_corpora"
    runs_root = out_root / "standalone_runs"
    labeling_root = out_root / "labeling"
    for d in (frozen_root, runs_root, labeling_root):
        d.mkdir(parents=True, exist_ok=True)

    profile = load_profile(args.profile)
    profile_dir = repo_root / "src" / "mod_translation_qa" / "profiles" / args.profile
    profile_files = sha256_directory_files(profile_dir)
    profile_digest = combined_digest(profile_files)
    commit, is_dirty = git_info(repo_root)

    corpora_specs = [parse_corpus_arg(c) for c in args.corpus]
    manifest = {
        "protocol_version": "10.1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "qa_version": __version__,
        "git_commit": commit,
        "git_dirty": is_dirty,
        "profile_id": profile.meta.id,
        "profile_version": profile.version,
        "profile_sha256": profile_digest,
        "profile_files": profile_files,
        "seed": args.seed,
        "target_unflagged_sample_size": args.sample_size,
        "allowed_labels": list(ALLOWED_LABELS),
        "corpora": {},
    }

    for spec in corpora_specs:
        cname = spec["name"]
        cdir = frozen_root / cname
        cdir.mkdir(parents=True, exist_ok=True)

        src_frozen = cdir / f"source_{spec['source_xml'].name}"
        tr_frozen = cdir / f"translated_{spec['translated_xml'].name}"
        src_sha = copy_frozen(spec["source_xml"], src_frozen)
        tr_sha_before = copy_frozen(spec["translated_xml"], tr_frozen)
        work_digests = snapshot_work_digests(spec["work_dir"])

        report_path = runs_root / f"{cname}_standalone.json"
        cli_cmd = [
            sys.executable, "-m", "mod_translation_qa",
            "check", str(tr_frozen),
            "--profile", args.profile,
            "--report", "json",
            "--output", str(report_path),
            "--quiet",
        ]
        if args.hunspell_dict:
            cli_cmd.extend(["--hunspell-dict", args.hunspell_dict])

        proc = subprocess.run(cli_cmd, cwd=repo_root, capture_output=True, text=True, encoding="utf-8")
        if proc.returncode not in (0, 2):
            raise RuntimeError(f"modqa check failed for {cname} (rc={proc.returncode}):\n{proc.stderr}")

        tr_sha_after = sha256_file(tr_frozen)
        immutable_ok = tr_sha_before == tr_sha_after

        report = json.loads(report_path.read_text(encoding="utf-8"))
        raw_issues = report.get("issues") or []
        enriched_issues, unique_defects = assign_defect_ids(raw_issues)

        # Save issue labeling template
        issues_template = labeling_root / f"{cname}_issues_to_label.jsonl"
        with issues_template.open("w", encoding="utf-8") as fh:
            for item in enriched_issues:
                row = {
                    "corpus": cname,
                    "defect_id": item["defect_id"],
                    "record_id": item.get("record_id"),
                    "analyzer": item.get("analyzer"),
                    "rule_id": item.get("rule_id"),
                    "severity": item.get("severity"),
                    "category": item.get("category"),
                    "original_fragment": item.get("original_fragment"),
                    "suggestion": item.get("suggestion"),
                    "message": item.get("message"),
                    "label": "",
                    "rationale": "",
                    "source": "",
                }
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

        # Build raw XML stratified unflagged sample (before QA filters, including empty fields)
        raw_records = parse_raw_xml_records(tr_frozen)
        flagged_ids = {str(i.get("record_id") or "") for i in raw_issues}
        sample_rows, strata_meta = build_stratified_sample(
            raw_records,
            flagged_record_ids=flagged_ids,
            seed=args.seed,
            target_size=args.sample_size,
        )
        sample_path = labeling_root / f"{cname}_unflagged_sample.jsonl"
        with sample_path.open("w", encoding="utf-8") as fh:
            for row in sample_rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

        cov = report.get("coverage") or {}
        analyzers_cov = cov.get("analyzers") or {}
        passport = {
            "corpus": cname,
            "split_role": spec["split_role"],
            "mode": "standalone_without_work",
            "qa_version": __version__,
            "git_commit": commit,
            "git_dirty": is_dirty,
            "profile_id": profile.meta.id,
            "profile_version": profile.version,
            "profile_sha256": profile_digest,
            "cli_args": cli_cmd,
            "exit_code": proc.returncode,
            "source_xml_original_path": str(spec["source_xml"]),
            "source_xml_sha256": src_sha,
            "translated_xml_original_path": str(spec["translated_xml"]),
            "frozen_xml_path": str(tr_frozen),
            "frozen_xml_sha256": tr_sha_before,
            "immutable_verified": immutable_ok,
            "work_dir": str(spec["work_dir"]) if spec["work_dir"] else None,
            "work_files_sha256": work_digests,
            "context_files_used_in_run": [],
            "languagetool_status": (analyzers_cov.get("grammar") or {}).get("status", "unknown"),
            "hunspell_status": "configured" if args.hunspell_dict else "not_configured",
            "analyzers": analyzers_cov,
            "coverage": cov,
            "raw_xml_records": len(raw_records),
            "issue_count": len(enriched_issues),
            "unique_defect_count": unique_defects,
            "unflagged_sample_count": len(sample_rows),
            "strata": strata_meta,
            "artifacts": {
                "report_json": str(report_path),
                "issues_labeling_jsonl": str(issues_template),
                "unflagged_sample_jsonl": str(sample_path),
            },
        }
        (runs_root / f"{cname}_passport.json").write_text(
            json.dumps(passport, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        manifest["corpora"][cname] = passport
        print(
            f"[FROZEN] {cname}: sha={tr_sha_before[:12]} immutable={immutable_ok} "
            f"issues={len(enriched_issues)} unique_defects={unique_defects} "
            f"unflagged_sample={len(sample_rows)}/{len(raw_records)}"
        )

    manifest_path = out_root / "protocol_10_1_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Protocol 10.1 manifest written: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
