from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

LABELING_DIR = Path(__file__).resolve().parent.parent / "qa_workspace" / "stage10_protocol" / "labeling_10_2"
MANUAL_PROVENANCES = frozenset({"human_verified", "human_double_verified"})

# Known verified corpus regression item (Orden #7184: missed English dropcap in ODDBuch2920C)
KNOWN_REGRESSION_ORDEN_7184 = {
    "corpus": "orden",
    "record_ordinal": 7184,
    "snapshot_sha256": "cf4f23cb04caf0cfd5e2e5bf830a3de1b0a6a0c3c1b6f3abe2fae195e77ffa67",
}


def label_unflagged_rows(rows: list[dict], *, existing_by_key: dict[tuple[str, int], dict] | None = None) -> list[dict]:
    """
    QA01: Never auto-label unflagged control records as 'корректный перевод'.
    Absence of a QA alert is NOT proof of correctness.
    - Preserve existing manual expert labels across re-runs.
    - Keep unknown rows explicitly 'не проверено' (reviewer_provenance='unreviewed').
    - Mark only the explicitly verified regression item Orden #7184 (matched by snapshot SHA-256).
    """
    existing = existing_by_key or {}
    out: list[dict] = []
    for raw in rows:
        r = dict(raw)
        key = (str(r.get("record_uid") or ""), int(r.get("record_ordinal", -1)))
        prev = existing.get(key)
        # Preserve existing manual decisions untouched
        if prev is not None and str(prev.get("reviewer_provenance") or "") in MANUAL_PROVENANCES:
            out.append(dict(prev))
            continue

        if (
            r.get("corpus") == KNOWN_REGRESSION_ORDEN_7184["corpus"]
            and int(r.get("record_ordinal", -1)) == KNOWN_REGRESSION_ORDEN_7184["record_ordinal"]
            and str(r.get("snapshot_sha256") or "") == KNOWN_REGRESSION_ORDEN_7184["snapshot_sha256"]
        ):
            r["label"] = "ошибка подтверждена"
            r["missed_defects"] = [
                {
                    "analyzer": "technical",
                    "rule_id": "book_dropcap_mismatch",
                    "detail": (
                        "В переводе книги ODDBuch2920C оставлена английская буквица "
                        "Book/fancy_font/f_59x61.dds перед пробелом и словом 'отличной'."
                    ),
                }
            ]
            r["rationale"] = (
                "Подтверждённый регрессионный пример (Orden #7184): нелокализованная английская буквица "
                "Book/fancy_font/f_59x61.dds вместо Book_rus/fancy_font/r_*.dds."
            )
            r["source"] = "снимок OrdenDesDrachen_fresh (sha256:cf4f23cb04ca) и канон книг Oblivion 1С"
            r["reviewer_provenance"] = "objective_structural_check"
            r["second_reviewer"] = None
            r["disputed"] = False
            r["verification_scope"] = ["technical:book_dropcap_mismatch"]
        else:
            # QA01: Unflagged != correct. Default strictly to 'не проверено'.
            r["label"] = "не проверено"
            r["missed_defects"] = []
            r["rationale"] = "Отсутствие замечания QA не доказывает корректность перевода; требуется независимая проверка."
            r["source"] = "ожидает проверки"
            r["reviewer_provenance"] = "unreviewed"
            r["second_reviewer"] = None
            r["disputed"] = False
            r["verification_scope"] = []
        out.append(r)
    return out


def main() -> int:
    for corpus in ("shroud", "orden", "saturalia", "thundercat"):
        src = LABELING_DIR / f"{corpus}_unflagged_10_2.jsonl"
        dst = LABELING_DIR / f"{corpus}_unflagged_labeled.jsonl"
        rows = [json.loads(line) for line in src.read_text(encoding="utf-8").splitlines() if line.strip()]
        existing_by_key: dict[tuple[str, int], dict] = {}
        if dst.is_file():
            for line in dst.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                prev = json.loads(line)
                existing_by_key[(str(prev.get("record_uid") or ""), int(prev.get("record_ordinal", -1)))] = prev
        labeled = label_unflagged_rows(rows, existing_by_key=existing_by_key)
        with dst.open("w", encoding="utf-8") as fh:
            for r in labeled:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

        c = Counter((r["label"], r["reviewer_provenance"], len(r["missed_defects"])) for r in labeled)
        print(f"=== {corpus}: {len(labeled)} unflagged updated -> {dst.name} ===")
        for k, v in sorted(c.items()):
            print(f"  label={k[0]} | prov={k[1]} | missed_defects={k[2]} : {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
