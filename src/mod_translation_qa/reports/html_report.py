from __future__ import annotations

from html import escape
from pathlib import Path

from mod_translation_qa.core.models import QaRunResult

_CSS = """
body{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:24px;color:#1d1d1f;background:#fafafa}
h1{font-size:20px;margin:0 0 4px}
.meta{color:#555;font-size:13px;margin-bottom:16px}
.cards{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 20px}
.card{background:#fff;border:1px solid #ddd;border-radius:6px;padding:8px 12px;min-width:90px}
.card b{display:block;font-size:18px}
table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}
th,td{border:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f0f0f0;position:sticky;top:0}
tr.critical td:first-child{color:#7a0000;font-weight:700}
tr.error td:first-child{color:#b00020;font-weight:600}
tr.warning td:first-child{color:#9a6700}
tr.info td:first-child{color:#555}
code{background:#f3f3f3;padding:1px 3px;border-radius:3px}
"""


def render_html(result: QaRunResult) -> str:
    rows = []
    for issue in sorted(result.issues, key=lambda i: (i.severity.value, i.record_ordinal, i.rule_id)):
        rows.append(
            f"<tr class=\"{escape(issue.severity.value)}\">"
            f"<td>{escape(issue.severity.value)}</td>"
            f"<td><code>{escape(issue.record_id)}</code></td>"
            f"<td>{escape(issue.analyzer)}/{escape(issue.rule_id)}</td>"
            f"<td>{escape(issue.message)}</td>"
            f"<td>{escape(issue.original_fragment)}</td>"
            f"<td>{escape(issue.suggestion or '')}</td>"
            f"<td>{issue.confidence:.2f}</td>"
            "</tr>"
        )
    counts = "".join(
        f"<div class=\"card\"><b>{value}</b>{escape(name)}</div>"
        for name, value in sorted(result.summary.by_severity.items())
    )
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><title>QA report {escape(Path(result.file_path).name)}</title>
<style>{_CSS}</style></head><body>
<h1>QA report: {escape(Path(result.file_path).name)}</h1>
<div class="meta">profile {escape(result.profile_id)} {escape(result.profile_version)} · engine {escape(result.engine_version)} ·
records {result.document.record_count:,} · checked {result.summary.records_checked:,} · {result.duration_seconds:.1f}s ·
status <b>{escape(result.status.value)}</b> · score {result.score:.1f}</div>
<div class="cards"><div class="card"><b>{result.summary.total}</b>issues</div>{counts}</div>
<table><thead><tr><th>Severity</th><th>Record</th><th>Analyzer/rule</th><th>Message</th><th>Fragment</th><th>Suggestion</th><th>Conf.</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</body></html>
"""


def write_html_report(result: QaRunResult, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_html(result), encoding="utf-8")
    return target
