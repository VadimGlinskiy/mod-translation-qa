from __future__ import annotations

from mod_translation_qa.core.models import QaRunResult, Severity

_ORDER = {
    Severity.CRITICAL: 0,
    Severity.ERROR: 1,
    Severity.WARNING: 2,
    Severity.INFO: 3,
}


def render_console(result: QaRunResult, *, max_issues: int = 30) -> str:
    lines = [
        f"QA {result.status.value}  score={result.score:.1f}  {result.file_path}",
        f"profile={result.profile_id} {result.profile_version}  engine={result.engine_version}  "
        f"records={result.document.record_count:,} checked={result.summary.records_checked:,}  "
        f"time={result.duration_seconds:.1f}s",
        f"issues={result.summary.total:,}  " + "  ".join(f"{k}={v}" for k, v in sorted(result.summary.by_severity.items())),
    ]
    if result.analyzer_status:
        lines.append("analyzers: " + ", ".join(f"{k}={v}" for k, v in result.analyzer_status.items()))
    if result.analyzer_errors:
        lines.append("analyzer errors:")
        lines.extend(f"  ! {err}" for err in result.analyzer_errors[:10])
    lines.append(f"Контекстные файлы: {len(result.context_files)}")
    for item in result.context_files:
        lines.append(
            f"  - {item.file_name} [{item.kind}], {item.size_bytes} байт, "
            f"изменён {item.modified_at}, привязка: {item.mod_binding}"
        )
        lines.append(f"    SHA-256: {item.sha256}")
        lines.append(f"    Путь: {item.path}")
    issues = sorted(result.issues, key=lambda i: (_ORDER.get(i.severity, 9), i.record_ordinal, i.rule_id))
    for issue in issues[:max_issues]:
        head = f"[{issue.severity.value}] {issue.record_id} {issue.analyzer}/{issue.rule_id}: {issue.message}"
        lines.append(head)
        if issue.suggestion:
            lines.append(f"    -> {issue.suggestion}")
    if len(issues) > max_issues:
        lines.append(f"... and {len(issues) - max_issues} more issues (use --report json for the full list)")
    return "\n".join(lines)
