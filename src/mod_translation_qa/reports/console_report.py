from __future__ import annotations

from mod_translation_qa.core.models import QaRunResult, Severity

_ORDER = {
    Severity.CRITICAL: 0,
    Severity.ERROR: 1,
    Severity.WARNING: 2,
    Severity.INFO: 3,
}
_SEVERITY_LABELS = {
    Severity.CRITICAL: "Критично",
    Severity.ERROR: "Ошибка",
    Severity.WARNING: "Предупреждение",
    Severity.INFO: "Информация",
}
_STATUS_LABELS = {
    "not_checked": "не проверено",
    "passed": "ошибок нет",
    "passed_with_warnings": "есть предупреждения",
    "issues_found": "найдены блокирующие ошибки",
    "review_required": "нужна проверка",
    "failed": "проверка не пройдена",
    "error": "ошибка проверки",
}
_ANALYZER_LABELS = {
    "technical": "Техническая проверка",
    "profanity": "Обсценная лексика",
    "game_rules": "Правила игры",
    "terminology": "Термины",
    "morphology": "Морфология",
    "grammar": "Грамматика",
    "spelling": "Орфография",
    "syntax": "Синтаксис",
    "style": "Стиль",
    "semantic": "Смысл",
    "consistency": "Единообразие",
    "context_plot": "Сюжетный контекст",
}
_SERVICE_STATUS = {
    "ok": "готов",
    "partial": "частично доступен",
    "unavailable": "недоступен",
    "error": "ошибка",
    "not_started": "не запускался",
}


def render_console(result: QaRunResult, *, max_issues: int = 30) -> str:
    lines = [
        f"Результат: {_STATUS_LABELS.get(result.status.value, result.status.value)}  "
        f"оценка {result.score:.1f}/100",
        f"Файл: {result.file_path}",
        f"Профиль: {result.profile_id} {result.profile_version}  ·  движок {result.engine_version}",
        f"Записи: {result.summary.records_checked:,} проверено из {result.document.record_count:,}  "
        f"·  время {result.duration_seconds:.1f} с",
        f"Замечания: {result.summary.total:,}  "
        + "  ".join(
            f"{_SEVERITY_LABELS.get(Severity(key), key)} — {value}"
            for key, value in sorted(result.summary.by_severity.items())
        ),
    ]
    if result.analyzer_status:
        lines.append(
            "Проверки: "
            + ", ".join(
                f"{_ANALYZER_LABELS.get(name, name)} — {_SERVICE_STATUS.get(status, status)}"
                for name, status in result.analyzer_status.items()
            )
        )
    if result.skipped_analyzers:
        names = ", ".join(_ANALYZER_LABELS.get(name, name) for name in result.skipped_analyzers)
        lines.append(f"Пропущены проверки: {names}")
    if result.analyzer_errors:
        lines.append("Сбои анализаторов:")
        lines.extend(f"  • {err}" for err in result.analyzer_errors[:5])
    lines.append(f"Контекстные файлы: {len(result.context_files)}")
    for item in result.context_files:
        lines.append(f"  • {item.file_name} · SHA-256 {item.sha256}")
    issues = sorted(result.issues, key=lambda i: (_ORDER.get(i.severity, 9), i.record_ordinal, i.rule_id))
    for issue in issues[:max_issues]:
        analyzer = _ANALYZER_LABELS.get(issue.analyzer, issue.analyzer)
        head = (
            f"[{issue.severity.value}] [{_SEVERITY_LABELS.get(issue.severity, issue.severity.value)}] "
            f"{issue.record_id} {analyzer}/{issue.rule_id}: {issue.message}"
        )
        lines.append(head)
        if issue.suggestion:
            lines.append(f"    Вариант: {issue.suggestion}")
    if len(issues) > max_issues:
        lines.append(f"Показаны первые {max_issues}; полный список — в JSON ({len(issues)} всего).")
    return "\n".join(lines)
