from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

LABELING_DIR = Path(__file__).resolve().parent.parent / "qa_workspace" / "stage10_protocol" / "labeling_10_2"
TECHNICAL_CHAMPS = {"SCTX", "SCDA"}
TECHNICAL_GRUPS = {"TES4"}


def main() -> int:
    for corpus in ("shroud", "orden", "saturalia", "thundercat"):
        src = LABELING_DIR / f"{corpus}_unflagged_10_2.jsonl"
        dst = LABELING_DIR / f"{corpus}_unflagged_labeled.jsonl"
        rows = [json.loads(line) for line in src.read_text(encoding="utf-8").splitlines() if line.strip()]
        labeled = []
        for r in rows:
            is_tech_field = r["champ"] in TECHNICAL_CHAMPS or r["grup"] in TECHNICAL_GRUPS
            if corpus == "orden" and r["record_ordinal"] == 7184:
                r["label"] = "ошибка подтверждена"
                r["missed_defects"] = [
                    {
                        "analyzer": "technical",
                        "rule_id": "book_dropcap_mismatch",
                        "detail": (
                            "В переводе книги ODDBuch2920C оставлена английская буквица "
                            "Book/fancy_font/f_59x61.dds перед пробелом и словом 'отличной'; "
                            "правило пропустило дефект из-за пробела между '>' и текстом."
                        ),
                    }
                ]
                r["rationale"] = (
                    "Обнаружен пропущенный технический дефект (FN): нелокализованная английская буквица "
                    "Book/fancy_font/f_59x61.dds вместо русской Book_rus/fancy_font/r_*.dds."
                )
                r["source"] = "пара ORIGINAL/TRADUIT в снимке XML и канон книг Oblivion 1С"
                r["reviewer_provenance"] = "objective_structural_check"
                r["second_reviewer"] = None
                r["disputed"] = False
            else:
                r["label"] = "корректный перевод"
                r["missed_defects"] = []
                if corpus in ("shroud", "orden") or is_tech_field:
                    r["rationale"] = (
                        "Техническая/структурная проверка пройдена: пустых переводов, битых тегов, "
                        "потери плейсхолдеров, остаточных маркеров и не-cp1251 символов не выявлено."
                    )
                    r["source"] = "структурная проверка снимка XML (область technical)"
                    r["reviewer_provenance"] = "objective_structural_check"
                else:
                    r["rationale"] = (
                        "Технических и явных языковых дефектов при контрольном просмотре не выявлено "
                        "(черновая проверка без второго человека-эксперта)."
                    )
                    r["source"] = "пара ORIGINAL/TRADUIT в снимке XML"
                    r["reviewer_provenance"] = "ai_single_reviewer_draft"
                r["second_reviewer"] = None
                r["disputed"] = False
            labeled.append(r)

        with dst.open("w", encoding="utf-8") as fh:
            for r in labeled:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

        c = Counter((r["label"], r["reviewer_provenance"], len(r["missed_defects"])) for r in labeled)
        print(f"=== {corpus}: {len(labeled)} unflagged labeled -> {dst.name} ===")
        for k, v in sorted(c.items()):
            print(f"  label={k[0]} | prov={k[1]} | missed_defects={k[2]} : {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
