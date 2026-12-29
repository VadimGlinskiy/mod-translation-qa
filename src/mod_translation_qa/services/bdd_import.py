"""Convert EET XML, TSV, or CSV translation pairs into a ModQA bdd.sqlite database."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Iterable

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.parsers.text_normalizer import norm_text


def _iter_pairs_from_file(src: Path) -> Iterable[tuple[str, str, str, str]]:
    suffix = src.suffix.lower()
    if suffix == ".xml":
        for rec in EetParser().iter_records(src):
            orig = (rec.original or "").strip()
            trad = (rec.translation or "").strip()
            if orig and trad:
                yield (
                    str(getattr(rec.identity, "grup", "") or ""),
                    str(getattr(rec.identity, "champ", "") or ""),
                    orig,
                    trad,
                )
        return
    if suffix in {".tsv", ".csv"}:
        delim = "\t" if suffix == ".tsv" else ","
        with src.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            if not reader.fieldnames:
                return
            for row in reader:
                orig = str(row.get("orig") or row.get("original") or row.get("source") or "").strip()
                trad = str(row.get("trad") or row.get("translation") or row.get("target") or "").strip()
                if not orig or not trad:
                    continue
                grup = str(row.get("grup") or "").strip()
                champ = str(row.get("champ") or "").strip()
                yield (grup, champ, orig, trad)
        return
    raise ValueError(f"Unsupported BDD import format: {src.suffix} (use .xml, .tsv, or .csv)")


def import_to_bdd(src_path: str | Path, dst_sqlite: str | Path) -> int:
    """Create or append to a bdd.sqlite database with ModQA's expected schema."""
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"Source file not found: {src}")
    dst = Path(dst_sqlite)
    dst.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(dst))
    count = 0
    try:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS bdd (
                grup TEXT NOT NULL,
                champ TEXT NOT NULL,
                orig_norm TEXT NOT NULL,
                orig TEXT NOT NULL,
                trad TEXT NOT NULL
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_bdd_lookup ON bdd(grup, champ, orig_norm)")
        batch: list[tuple[str, str, str, str, str]] = []
        for grup, champ, orig, trad in _iter_pairs_from_file(src):
            batch.append((grup, champ, norm_text(orig), orig, trad))
            if len(batch) >= 1000:
                conn.executemany(
                    "INSERT INTO bdd(grup, champ, orig_norm, orig, trad) VALUES (?, ?, ?, ?, ?)",
                    batch,
                )
                count += len(batch)
                batch.clear()
        if batch:
            conn.executemany(
                "INSERT INTO bdd(grup, champ, orig_norm, orig, trad) VALUES (?, ?, ?, ?, ?)",
                batch,
            )
            count += len(batch)
        conn.commit()
    finally:
        conn.close()
    return count
