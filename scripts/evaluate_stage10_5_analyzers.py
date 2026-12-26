from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from mod_translation_qa.config import QaConfig
from mod_translation_qa.core.engine import QAEngine

Z_95 = 1.959963984540054


def _wilson_95(s: int, n: int) -> str:
    if n <= 0:
        return "нет данных"
    p = s / n
    z2 = Z_95 * Z_95
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (Z_95 * math.sqrt((p * (1.0 - p) / n) + (z2 / (4.0 * n * n)))) / denom
    lo = max(0.0, center - half) * 100.0
    hi = min(1.0, center + half) * 100.0
    return f"{p*100:.1f}% [{lo:.1f}–{hi:.1f}%]"


def _write_xml(path: Path, records: list[dict]) -> Path:
    parts = ['<?xml version="1.0" encoding="utf-8"?><DocumentElement>']
    for idx, rec in enumerate(records, 1):
        parts.append(
            f"<ESP><ID>010000{idx:02X}</ID><GRUP>{rec['grup']}</GRUP><CHAMP>{rec['champ']}</CHAMP>"
            f"<EDID>{rec['edid']}</EDID><INDEX>{idx}</INDEX>"
            f"<ORIGINAL>{xml_escape(rec['orig'])}</ORIGINAL><TRADUIT>{xml_escape(rec['trad'])}</TRADUIT>"
            f"<STATUS>50</STATUS></ESP>"
        )
    parts.append("</DocumentElement>")
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def evaluate_golden_sets(
    golden_path: Path,
    *,
    use_language_tool: bool = True,
    hunspell_dict: Path | None = None,
) -> list[dict]:
    payload = json.loads(golden_path.read_text(encoding="utf-8"))
    rows: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="stage10_5_") as tmp:
        tmp_root = Path(tmp)
        for profile_id, pspec in payload["profiles"].items():
            glossary_md = pspec.get("project_glossary_md")
            for analyzer_name, aspec in pspec["analyzers"].items():
                tp = fp = fn = tn = 0
                statuses: set[str] = set()
                case_dir = tmp_root / profile_id / analyzer_name
                case_dir.mkdir(parents=True, exist_ok=True)
                if glossary_md:
                    (case_dir / "GLOSSARY.md").write_text(glossary_md, encoding="utf-8")

                cfg = QaConfig(
                    enable_language_tool=use_language_tool and analyzer_name in {"grammar", "spelling"},
                    hunspell_dict=hunspell_dict if analyzer_name == "spelling" else None,
                )
                engine = QAEngine(profile=profile_id, config=cfg)

                for case in aspec.get("cases", []):
                    xml_path = _write_xml(case_dir / f"{case['id']}.xml", [case])
                    res = engine.check_project(
                        xml_path,
                        analyzers={analyzer_name},
                        progress=False,
                    )
                    st = res.analyzer_status.get(analyzer_name, "unknown")
                    statuses.add(st)
                    hit = any(i.analyzer == analyzer_name for i in res.issues)
                    if case["expected_hit"]:
                        if hit:
                            tp += 1
                        else:
                            fn += 1
                    else:
                        if hit:
                            fp += 1
                        else:
                            tn += 1

                for gcase in aspec.get("group_cases", []):
                    xml_path = _write_xml(case_dir / f"{gcase['id']}.xml", gcase["records"])
                    res = engine.check_project(xml_path, analyzers={analyzer_name}, progress=False)
                    statuses.add(res.analyzer_status.get(analyzer_name, "unknown"))
                    hit = any(i.analyzer == analyzer_name for i in res.issues)
                    if gcase["expected_hit"]:
                        if hit:
                            tp += 1
                        else:
                            fn += 1
                    else:
                        if hit:
                            fp += 1
                        else:
                            tn += 1

                rows.append({
                    "profile": profile_id,
                    "analyzer": analyzer_name,
                    "status": ",".join(sorted(statuses)) or "unknown",
                    "requires_external_tool": aspec.get("requires_external_tool"),
                    "TP": tp,
                    "FP": fp,
                    "FN": fn,
                    "TN": tn,
                    "precision": _wilson_95(tp, tp + fp),
                    "recall": _wilson_95(tp, tp + fn),
                    "fpr": _wilson_95(fp, fp + tn),
                })
    return rows


def render_markdown(rows: list[dict]) -> str:
    lines = [
        "# Матрица эталонных проверок обязательных анализаторов v1.0 (Этап 10.5)",
        "",
        "Метрики измерены **отдельно для каждого профиля (`oblivion`, `morrowind`) и каждого из 6 обязательных анализаторов**.",
        "Технический прогон **не** является подтверждением качества полной конфигурации.",
        "",
        "> **Ограничение:** это эталонные контрастные пары (smoke/regression), а не независимый размеченный корпус модов. Для `spelling` и `grammar` при недоступности внешнего Hunspell/LanguageTool статус явно отражается как `partial`/`unavailable`.",
        "",
        "| Профиль | Анализатор | Статус | TP | FP | FN | TN | Precision (95% ДИ) | Recall (95% ДИ) | FPR (95% ДИ) |",
        "|---|---|---|---:|---:|---:|---:|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| `{r['profile']}` | `{r['analyzer']}` | `{r['status']}` | "
            f"{r['TP']} | {r['FP']} | {r['FN']} | {r['TN']} | "
            f"{r['precision']} | {r['recall']} | {r['fpr']} |"
        )
    lines.extend([
        "",
        "## Пересмотр опциональных эвристик (`semantic`, `style`, `context_plot`)",
        "",
        "- **`semantic`:** по данным этапа 10.3 (`saturalia`) правила `negation_lost` (`FPR=4.1%`), `negation_added` (`FPR=7.7%`) и `possible_omission` (`FPR=2.1%`) превышают порог шума 1%. Они переведены/удерживаются в неблокирующем уровне `info` и явно помечены текстом «Подсказка: ... (проверьте вручную)».",
        "- **`style`:** рекомендательный анализатор, никогда не повышается до блокирующей ошибки и не применяется автоматически.",
        "- **`context_plot`:** выдаёт замечания только при наличии явных структурированных метаданных или конспекта с обязательной ссылкой на источник; без них не шумит.",
        "",
    ])
    return "\n".join(lines)


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    golden_path = repo_root / "tests" / "regression" / "stage10_5_analyzer_golden_sets.json"
    hunspell = Path(r"D:\Projects\ESP\Dictionaries\ru_RU.aff")
    rows = evaluate_golden_sets(
        golden_path,
        use_language_tool=True,
        hunspell_dict=hunspell if hunspell.is_file() else None,
    )
    out_md = repo_root / "docs" / "STAGE10_5_ANALYZERS_MATRIX.md"
    out_md.write_text(render_markdown(rows), encoding="utf-8")
    out_json = repo_root / "qa_workspace" / "stage10_protocol" / "stage10_5_analyzers_matrix.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} rows to {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
