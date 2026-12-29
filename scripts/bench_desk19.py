"""Reproducible DESK-19 benchmark for EetParser and QAEngine (1k / 10k / 50k records)."""
from __future__ import annotations

import tempfile
import time
import tracemalloc
from pathlib import Path

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine
from mod_translation_qa.parsers.eet_parser import EetParser


def make_xml(path: Path, n: int) -> None:
    parts = ['<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n']
    for i in range(n):
        orig = f"Hello %PCName, item {i} is ready."
        trad = f"Привет, предмет {i} готов ." if i % 20 == 0 else f"Привет, %PCName, предмет {i} готов."
        parts.append(
            f"  <ESP><GRUP>INFO</GRUP><ID>{i:08X}</ID><EDID>Line{i}</EDID>"
            f"<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
            f"<ORIGINAL>{orig}</ORIGINAL><TRADUIT>{trad}</TRADUIT></ESP>\n"
        )
    parts.append("</DocumentElement>\n")
    path.write_text("".join(parts), encoding="utf-8")


def main() -> None:
    engine = QAEngine("skyrim", QaConfig(language_tool=False))
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        for n in (1_000, 10_000, 50_000):
            p = d / f"bench_{n}.xml"
            make_xml(p, n)
            tracemalloc.start()
            t0 = time.perf_counter()
            recs = list(EetParser().iter_records(p))
            t_parse = (time.perf_counter() - t0) * 1000
            _, peak_parse = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            tracemalloc.start()
            t1 = time.perf_counter()
            res = engine.check_file(p, analyzers={"technical", "game_rules"}, progress=False)
            t_check = (time.perf_counter() - t1) * 1000
            _, peak_check = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            print(
                f"n={n:6d} | size={p.stat().st_size/1024/1024:5.2f} MB | "
                f"parse={t_parse:7.1f} ms (peak {peak_parse/1024/1024:5.1f} MB) | "
                f"fast_check={t_check:7.1f} ms (peak {peak_check/1024/1024:5.1f} MB) | "
                f"records={len(recs)} | issues={len(res.issues)}"
            )


if __name__ == "__main__":
    main()
