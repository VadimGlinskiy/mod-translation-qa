from __future__ import annotations

from collections import Counter
from html import escape
from pathlib import Path

from mod_translation_qa.core.models import Issue, QaRunResult

_SEVERITY_LABELS = {
    "critical": "Критично",
    "error": "Ошибка",
    "warning": "Предупреждение",
    "info": "Информация",
}
_SEVERITY_ORDER = {"critical": 0, "error": 1, "warning": 2, "info": 3}
_ANALYZER_LABELS = {
    "technical": "Техническая проверка",
    "spelling": "Орфография",
    "grammar": "Грамматика",
    "morphology": "Морфология",
    "syntax": "Синтаксис",
    "terminology": "Термины",
    "consistency": "Единообразие",
    "style": "Стиль",
    "semantic": "Смысл",
    "game_rules": "Правила игры",
    "context_plot": "Сюжетный контекст",
}
_STATUS_LABELS = {
    "passed": "Ошибок нет",
    "passed_with_warnings": "Есть предупреждения",
    "review_required": "Нужна проверка",
    "issues_found": "Есть блокирующие ошибки",
    "failed": "Проверка не пройдена",
    "error": "Ошибка проверки",
    "not_checked": "Не проверено",
}

_CATEGORY_LABELS = {
    "spelling": "Орфография", "grammar": "Грамматика", "morphology": "Морфология",
    "syntax": "Синтаксис", "terminology": "Термины", "consistency": "Единообразие",
    "context_plot": "Сюжетный контекст",
    "style": "Стиль", "semantic": "Смысл", "technical": "Техническая ошибка", "game_rules": "Правила игры",
}
_PROFILE_LABELS = {
    "morrowind": "Morrowind", "oblivion": "Oblivion", "skyrim": "Skyrim",
    "fallout3": "Fallout 3", "fallout4": "Fallout 4", "vegas": "Fallout: New Vegas",
    "falloutnv": "Fallout: New Vegas",
}
_SOURCE_LABELS = {
    "profile": "Профиль", "eet": "XML-файл", "canon": "Канон", "project": "Проект",
    "plot": "Сюжет", "user": "Пользователь", "ai": "ИИ", "heuristic": "Эвристика",
}
_CONTEXT_KIND_LABELS = {
    "canon_glossary": "Канонический глоссарий",
    "master_glossary": "Глоссарий мода",
    "micro_glossary": "Микроглоссарий чанка",
    "project_glossary_json": "JSON-глоссарий проекта",
    "plot_summary": "Сюжетная сводка",
    "translator_manifest": "Манифест переводчика",
    "original_backup": "Резервная копия XML",
    "translator_duplicates": "Список дублей",
    "translator_status_issues": "Ошибки статусов",
    "translator_output": "Результат чанка",
    "one_c_references": "Ссылки на 1С",
    "translator_audit_report": "Аудит переводчика",
}
_BINDING_LABELS = {
    "stem": "Каталог мода",
    "manifest:path": "Путь из манифеста совпал",
    "manifest:sha256": "SHA-256 из манифеста совпал",
    "manifest:filename": "Совпало имя XML в манифесте",
    "manifest:unverified": "Связь манифеста не подтверждена",
    "backup:sha256": "SHA-256 резервной копии совпал",
    "backup:record-identities": "Совпали идентификаторы записей",
    "backup:mismatch": "Идентификаторы записей не совпали",
}
_RULE_LABELS = {
    "missing_traduit_field": "Отсутствует поле перевода", "empty_translation": "Пустой перевод",
    "missing_record_fields": "Повреждена запись",
    "translation_without_original": "Перевод без исходного текста", "placeholder_mismatch": "Не совпадают подстановочные метки",
    "copied_original": "Перевод совпадает с оригиналом",
    "untranslated_fragment": "Найден непереведённый фрагмент",
    "placeholder_case_or_order": "Отличается порядок или регистр подстановочных меток",
    "tag_mismatch": "Не совпадают форматные теги",
    "control_marker_mismatch": "Не совпадают управляющие метки",
    "line_break_mismatch": "Не совпадает количество переносов строк",
    "forbidden_glyph": "Символ не поддерживается игровым шрифтом",
    "charset_error": "Символ не поддерживается кодировкой", "control_character": "Найден управляющий символ",
    "space_before_punctuation": "Пробел перед знаком препинания", "invalid_status": "Некорректный статус записи",
    "inconsistent_translation": "Для исходного текста используются разные переводы",
    "number_mismatch": "Не совпадают числа в исходном тексте и переводе", "negation_lost": "В переводе пропало отрицание",
    "negation_added": "В переводе появилось лишнее отрицание", "possible_omission": "Возможен пропуск части исходного текста",
    "suspiciously_short": "Перевод заметно короче исходного текста", "suspiciously_long": "Перевод заметно длиннее исходного текста",
    "question_lost": "В переводе пропал вопросительный смысл",
    "adjective_noun_agreement": "Нарушено согласование прилагательного с существительным",
    "preposition_case": "Возможна ошибка падежа после предлога",
    "numeral_noun_agreement": "Нарушено согласование числительного с существительным",
    "forbidden_term_variant": "Использован запрещённый вариант термина", "missing_approved_term": "Не использован утверждённый термин",
    "context_source_conflict": "Перевод расходится с контекстным источником",
    "formal_player_address": "Обращение к игроку должно быть неформальным",
    "status_80_needs_review": "Запись со статусом 80 требует проверки", "unbalanced_pair": "Не совпадают парные символы",
    "unbalanced_quotes": "Не совпадают кавычки", "repeated_punctuation": "Повторяется знак препинания",
    "repeated_word": "Повторяется слово", "double_space": "Два пробела подряд", "long_sentence": "Слишком длинное предложение",
    "style_cliche": "Шаблонный оборот", "lt_spelling": "Возможная орфографическая ошибка",
    "hunspell_unknown_word": "Слово не найдено в словаре", "translator_pending": "Перевод ожидает проверки",
}
_CONTEXT_LABELS = {
    "missing": "Отсутствуют", "extra": "Лишние", "variants": "Варианты перевода", "variant_count": "Количество вариантов",
    "source_term": "Исходный термин", "approved": "Утверждённые варианты", "speaker": "Персонаж", "quest": "Задание",
    "GRUP": "Группа записи", "EDID": "Внутреннее имя записи", "CHAMP": "Поле записи", "INDEX": "Индекс записи",
    "same_group": "Та же группа записей", "context_order_reliable": "Порядок контекста достоверен",
    "previous": "Предыдущая запись", "next": "Следующая запись", "record_id": "Код записи", "ordinal": "Номер записи",
    "original": "Исходный текст", "translation": "Перевод", "rule_id": "Код проверки",
    "replacements": "Возможные исправления", "suggestions": "Варианты исправления",
}
_ANALYZER_FALLBACK_RULES = {
    "technical": "Техническая проверка", "spelling": "Проверка орфографии", "grammar": "Проверка грамматики",
    "morphology": "Проверка формы слова", "syntax": "Проверка синтаксиса", "terminology": "Проверка терминов",
    "consistency": "Проверка единообразия", "style": "Проверка стиля", "semantic": "Проверка смысла",
    "game_rules": "Проверка правил игры",
}
_CSS = """
:root {
  color-scheme: light;
  --ink: #203439;
  --muted: #587077;
  --line: #d7e1df;
  --paper: #f2f6f5;
  --panel: #ffffff;
  --teal: #126a6d;
  --teal-soft: #e6f2f0;
  --red: #a52e32;
  --red-soft: #fbebea;
  --amber: #80530c;
  --amber-soft: #fff3d8;
  --blue: #345e82;
  --blue-soft: #eaf1f7;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  color: var(--ink);
  background: var(--paper);
  font-family: "Segoe UI", Arial, sans-serif;
  font-size: 15px;
  line-height: 1.5;
}
button, select { font: inherit; }
.page { max-width: 1440px; margin: 0 auto; padding: 34px 42px 64px; }
.masthead {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 24px;
  padding: 0 0 25px;
  border-bottom: 3px solid var(--teal);
}
.eyebrow { margin: 0 0 8px; color: var(--teal); font-weight: 700; font-size: 13px; }
h1 { margin: 0; font-size: clamp(24px, 3vw, 36px); line-height: 1.15; letter-spacing: -.025em; overflow-wrap: anywhere; }
.status-pill {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-top: 21px;
  padding: 7px 12px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: #fff;
  font-weight: 700;
}
.status-pill::before { width: 9px; height: 9px; border-radius: 50%; background: var(--teal); content: ""; }
.status-pill[data-status="failed"]::before,
.status-pill[data-status="issues_found"]::before,
.status-pill[data-status="error"]::before { background: var(--red); }
.status-pill[data-status="passed_with_warnings"]::before,
.status-pill[data-status="review_required"]::before { background: #bd7d15; }
.run-meta {
  display: grid;
  grid-template-columns: repeat(4, minmax(130px, 1fr));
  margin: 0 0 25px;
  border-bottom: 1px solid var(--line);
  background: var(--panel);
}
.meta-item { min-width: 0; padding: 15px 19px 16px; border-right: 1px solid var(--line); }
.meta-item:last-child { border-right: 0; }
.meta-item span { display: block; color: var(--muted); font-size: 12px; }
.meta-item strong { display: block; margin-top: 3px; font-size: 16px; overflow-wrap: anywhere; }
.summary-line { display: flex; align-items: baseline; gap: 10px; margin: 0 0 8px; }
.summary-line h2 { margin: 0; font-size: 19px; }
.summary-line p { margin: 0; color: var(--muted); }
.count-strip { display: flex; flex-wrap: wrap; margin: 0 0 27px; border: 1px solid var(--line); background: var(--panel); }
.count-item { display: flex; align-items: center; gap: 9px; min-width: 150px; padding: 11px 15px; border-right: 1px solid var(--line); }
.count-item:last-child { border-right: 0; }
.count-item strong { font-size: 21px; line-height: 1; }
.count-item span { color: var(--muted); font-size: 13px; }
.count-item.critical, .count-item.error { color: var(--red); }
.count-item.warning { color: var(--amber); }
.count-item.info { color: var(--blue); }
.filters {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 18px 22px;
  margin: 0 0 25px;
  padding: 16px 18px;
  border-left: 3px solid var(--teal);
  background: #e8efee;
}
.filter-field { display: grid; gap: 5px; min-width: 190px; }
.filter-field label { color: var(--muted); font-size: 12px; font-weight: 700; }
.filter-field select {
  min-height: 44px;
  padding: 7px 34px 7px 10px;
  border: 1px solid #aebfbc;
  border-radius: 3px;
  color: var(--ink);
  background: #fff;
}
.filter-field select:focus-visible, .reset-button:focus-visible, summary:focus-visible { outline: 3px solid #288a8b; outline-offset: 2px; }
.reset-button {
  min-height: 44px;
  padding: 7px 18px;
  border: 1px solid #aebfbc;
  border-radius: 3px;
  color: var(--teal);
  background: #fff;
  cursor: pointer;
  font-weight: 650;
}
.filter-result { align-self: center; margin: 0 0 0 auto; color: var(--muted); font-size: 13px; }
.issue-section { margin: 0 0 28px; }
.section-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin: 0 0 10px; }
.section-title { display: flex; align-items: baseline; gap: 10px; }
.section-title h2 { margin: 0; font-size: 20px; }
.section-title p { margin: 0; color: var(--muted); font-size: 13px; }
.section-count { min-width: 34px; padding: 2px 9px; border: 1px solid var(--line); border-radius: 99px; background: #fff; text-align: center; font-weight: 700; }
.issue-section.blocking .section-title h2 { color: var(--red); }
.issue-section.warnings .section-title h2 { color: var(--amber); }
.issue-section.information .section-title h2 { color: var(--blue); }
.issue-list { overflow: hidden; border: 1px solid var(--line); background: var(--panel); }
.table-head, .issue-summary {
  display: grid;
  grid-template-columns: minmax(118px, .9fr) minmax(105px, .8fr) minmax(142px, 1.1fr) minmax(170px, 1.4fr) minmax(150px, 1.2fr) minmax(94px, .7fr);
  align-items: stretch;
  column-gap: 0;
}
.table-head { padding: 9px 14px; color: var(--muted); background: #e8efee; font-size: 11px; font-weight: 700; }
.issue-row { border-top: 1px solid var(--line); }
.issue-row:first-of-type { border-top: 0; }
.issue-summary { min-height: 70px; padding: 0 14px; cursor: pointer; list-style: none; }
.issue-summary::-webkit-details-marker { display: none; }
.issue-summary::marker { content: ""; }
.issue-summary:hover { background: #f7faf9; }
.issue-summary > span { min-width: 0; display: flex; align-items: center; padding: 11px 9px; border-right: 1px solid #edf1f0; }
.issue-summary > span:first-child { padding-left: 0; }
.issue-summary > span:last-child { border-right: 0; }
.severity-badge { display: inline-flex; align-items: center; padding: 3px 8px; border-radius: 3px; font-size: 12px; font-weight: 700; }
.severity-critical, .severity-error { color: var(--red); background: var(--red-soft); }
.severity-warning { color: var(--amber); background: var(--amber-soft); }
.severity-info { color: var(--blue); background: var(--blue-soft); }
.record-id { font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; overflow-wrap: anywhere; }
.analyzer-cell { display: block !important; }
.analyzer-cell strong { display: block; font-size: 13px; }
.analyzer-cell small { display: block; margin-top: 3px; color: var(--muted); font-family: Consolas, monospace; font-size: 11px; overflow-wrap: anywhere; }
.finding-cell { font-size: 14px; }
.fragment-cell { display: block !important; }
.fragment-cell code { display: block; max-height: 3.2em; overflow: hidden; color: var(--ink); font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere; }
.fragment-cell .suggestion { margin-top: 5px; color: var(--teal); }
.fragment-cell .empty-value { color: #788a8c; font-size: 12px; font-style: italic; }
.expand-cell { justify-content: flex-end; color: var(--teal); font-size: 12px; font-weight: 700; white-space: nowrap; }
.expand-cell::before { margin-right: 6px; font-size: 16px; content: "+"; }
.toggle-open { display: none; }
.issue-row[open] .toggle-closed { display: none; }
.issue-row[open] .toggle-open { display: inline; }
.issue-row[open] .expand-cell::before { content: "−"; }
.detail-panel { padding: 17px 22px 19px; border-top: 1px solid var(--line); background: #f8faf9; }
.detail-grid { display: grid; grid-template-columns: repeat(3, minmax(160px, 1fr)); gap: 13px 20px; margin: 0; }
.detail-item { min-width: 0; }
.detail-item dt { margin-bottom: 3px; color: var(--muted); font-size: 11px; font-weight: 700; }
.detail-item dd { margin: 0; font-size: 13px; overflow-wrap: anywhere; }
.detail-item code { font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; }
.detail-context { grid-column: 1 / -1; }
.context-list, .context-nested { display: grid; gap: 7px; margin: 0; }
.context-entry { display: grid; grid-template-columns: minmax(130px, .7fr) minmax(0, 1.3fr); gap: 10px; padding: 7px 10px; border-left: 2px solid #9bb9b5; background: #eef4f3; }
.context-entry dt { color: var(--muted); font-size: 11px; font-weight: 700; }
.context-entry dd { margin: 0; overflow-wrap: anywhere; }
.context-list ul { margin: 0; padding-left: 19px; }
.mobile-label { display: none; }
.section-empty { margin: 0; padding: 16px 18px; border: 1px solid var(--line); color: var(--muted); background: #fff; }
.no-filter-results { display: none; margin: 16px 0; padding: 18px; border: 1px dashed #aebfbc; color: var(--muted); text-align: center; }
.no-filter-results.visible { display: block; }
.footer { padding-top: 17px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12px; }
.footer code { font-family: Consolas, monospace; }
.context-files { margin: 0 0 25px; border: 1px solid var(--line); background: var(--panel); }
.context-files > summary { padding: 12px 16px; cursor: pointer; color: var(--teal); font-weight: 700; }
.context-files[open] > summary { border-bottom: 1px solid var(--line); }
.context-files table { display: block; width: 100%; overflow-x: auto; border-collapse: collapse; font-size: 12px; }
.context-files th, .context-files td { padding: 9px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; overflow-wrap: anywhere; }
.context-files th { color: var(--muted); background: #e8efee; white-space: nowrap; }
.context-files code { font-family: Consolas, "Cascadia Mono", monospace; }
.context-files .file-path { color: var(--muted); }
[hidden] { display: none !important; }
@media (max-width: 1020px) {
  .page { padding: 25px 22px 44px; }
  .table-head, .issue-summary {
    grid-template-columns: minmax(112px, .85fr) minmax(100px, .8fr) minmax(128px, 1fr) minmax(155px, 1.25fr) minmax(135px, 1.1fr) minmax(88px, .7fr);
  }
  .issue-summary { padding-left: 10px; padding-right: 10px; }
  .issue-summary > span { padding-left: 6px; padding-right: 6px; }
}

@media (max-width: 680px) {
  .page { padding: 19px 13px 34px; }
  .table-head { display: none; }
  .masthead { display: block; }
  .status-pill { margin-top: 14px; }
  .run-meta { grid-template-columns: 1fr 1fr; }
  .meta-item:nth-child(2) { border-right: 0; }
  .meta-item:nth-child(n + 3) { border-top: 1px solid var(--line); }
  .count-item { flex: 1 1 45%; min-width: 135px; }
  .count-item:nth-child(2) { border-right: 0; }
  .count-item:nth-child(n + 3) { border-top: 1px solid var(--line); }
  .filter-field { flex: 1 1 100%; }
  .filters { gap: 16px; }
  .reset-button { margin-top: 2px; padding-left: 18px; padding-right: 18px; }
  .filter-result { flex: 1 1 100%; margin: 0; }
  .mobile-label { display: block; color: var(--muted); font-size: 10px; font-weight: 700; }
  .issue-summary .severity-cell, .issue-summary .record-cell, .issue-summary .finding-cell { flex-direction: column; align-items: flex-start; }
  .issue-summary .analyzer-cell { padding-top: 7px; }
  .section-title { display: block; }
  .section-title p { margin-top: 2px; }
  .issue-summary { grid-template-columns: minmax(0, 1fr) auto; gap: 0 9px; padding: 9px 12px; }
  .issue-summary > span { border-right: 0; padding: 5px 0; }
  .issue-summary > span:first-child { padding-left: 0; }
  .issue-summary .severity-cell { grid-column: 1; grid-row: 1; }
  .issue-summary .record-cell { grid-column: 1; grid-row: 2; }
  .issue-summary .analyzer-cell { grid-column: 1 / -1; grid-row: 3; }
  .issue-summary .finding-cell { grid-column: 1 / -1; grid-row: 4; }
  .issue-summary .fragment-cell { grid-column: 1 / -1; grid-row: 5; }
  .issue-summary .expand-cell { grid-column: 2; grid-row: 1; }
  .detail-panel { padding: 14px; }
  .detail-grid { grid-template-columns: 1fr 1fr; }
}
@media print {
  body { background: #fff; }
  .page { max-width: none; padding: 0; }
  .filters { display: none; }
  .issue-row { break-inside: avoid; }
  .issue-row[open] .detail-panel { display: block; }
  .footer { margin-top: 20px; }
}
"""


def _label(value: str, labels: dict[str, str]) -> str:
    return labels.get(value, "Другое")


def _rule_label(issue: Issue) -> str:
    return _RULE_LABELS.get(issue.rule_id, _ANALYZER_FALLBACK_RULES.get(issue.analyzer, "Дополнительная проверка"))


def _context_value(value: object) -> str:
    if isinstance(value, dict):
        if not value:
            return "Нет"
        rows = []
        for key, nested in value.items():
            label = _CONTEXT_LABELS.get(str(key), "Дополнительные сведения")
            rows.append(f'<div class="context-entry"><dt>{escape(label)}</dt><dd>{_context_value(nested)}</dd></div>')
        return '<dl class="context-nested">' + "".join(rows) + "</dl>"
    if isinstance(value, (list, tuple)):
        if not value:
            return "Нет"
        return '<ul class="context-list">' + "".join(f"<li>{_context_value(item)}</li>" for item in value) + "</ul>"
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if value is None:
        return "Не указано"
    return escape(str(value))


def _render_context(context: dict) -> str:
    rows = []
    for key, value in context.items():
        label = _CONTEXT_LABELS.get(str(key), "Дополнительные сведения")
        rows.append(f'<div class="context-entry"><dt>{escape(label)}</dt><dd>{_context_value(value)}</dd></div>')
    return '<dl class="context-list">' + "".join(rows) + "</dl>"


def _render_context_files(result: QaRunResult) -> str:
    if not result.context_files:
        return '<details class="context-files"><summary>Контекстные файлы: не использовались</summary></details>'
    rows = []
    for item in result.context_files:
        kind = _CONTEXT_KIND_LABELS.get(item.kind, item.kind)
        binding = _BINDING_LABELS.get(item.mod_binding, item.mod_binding or "Не указана")
        rows.append(
            "<tr>"
            f"<td>{escape(item.file_name)}</td>"
            f"<td>{escape(kind)}</td>"
            f"<td>{item.size_bytes}</td>"
            f"<td>{escape(item.modified_at)}</td>"
            f"<td><code>{escape(item.sha256)}</code></td>"
            f"<td>{escape(binding)}</td>"
            f"<td class=\"file-path\">{escape(item.path)}</td>"
            "</tr>"
        )
    return (
        f'<details class="context-files"><summary>Использованные контекстные файлы: {len(rows)}</summary>'
        '<table><thead><tr><th>Файл</th><th>Тип</th><th>Размер, байт</th>'
        '<th>Изменён (UTC)</th><th>SHA-256</th><th>Привязка</th><th>Путь</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></details>"
    )

def _render_issue(issue: Issue, game_id: str) -> str:
    severity = issue.severity.value
    analyzer = _ANALYZER_LABELS.get(issue.analyzer, "Другая проверка")
    rule_label = _rule_label(issue)
    fragment = escape(issue.original_fragment) if issue.original_fragment else '<span class="empty-value">Фрагмент не указан</span>'
    if issue.suggestion:
        suggestion = f'<code class="suggestion">Предложение: {escape(issue.suggestion)}</code>'
    else:
        suggestion = ""

    detail_values = [
        ("Что проверяется", escape(rule_label)),
        ("Категория", escape(_label(issue.category.value, _CATEGORY_LABELS))),
        ("Уверенность", f"{issue.confidence:.0%}"),
        ("Источник", escape(_label(issue.source, _SOURCE_LABELS)) if issue.source else "Не указан"),
    ]
    if issue.fragment_start is not None:
        end = issue.fragment_end if issue.fragment_end is not None else issue.fragment_start
        detail_values.append(("Позиция", f"{issue.fragment_start}–{end}"))
    if issue.evidence:
        detail_values.append(("Основание", escape(", ".join(issue.evidence))))
    if issue.file_path:
        detail_values.append(("Файл", escape(issue.file_path)))
    if issue.chunk:
        detail_values.append(("Группа файла", escape(issue.chunk)))

    detail_items = "".join(
        f'<div class="detail-item"><dt>{escape(name)}</dt><dd>{value}</dd></div>'
        for name, value in detail_values
    )
    if issue.context:
        detail_items += (
            '<div class="detail-item detail-context"><dt>Дополнительный контекст</dt>'
            f'<dd>{_render_context(issue.context)}</dd></div>'
        )

    return f"""<details class="issue-row" data-game="{escape(game_id)}" data-category="{escape(issue.category.value)}" data-severity="{escape(severity)}" data-analyzer="{escape(issue.analyzer)}" data-chunk="{escape(issue.chunk)}">
  <summary class="issue-summary">
    <span class="severity-cell"><span class="mobile-label">Важность</span><span class="severity-badge severity-{escape(severity)}">{escape(_label(severity, _SEVERITY_LABELS))}</span></span>
    <span class="record-cell"><span class="mobile-label">Запись</span><code class="record-id">{escape(issue.record_id)}</code></span>
    <span class="analyzer-cell"><span class="mobile-label">Проверка</span><strong>{escape(analyzer)}</strong><small>{escape(rule_label)}</small></span>
    <span class="finding-cell"><span class="mobile-label">Что найдено</span>{escape(issue.message)}</span>
    <span class="fragment-cell"><span class="mobile-label">Фрагмент и вариант</span><code>{fragment}</code>{suggestion}</span>
    <span class="expand-cell"><span class="toggle-closed">Подробнее</span><span class="toggle-open">Свернуть</span></span>
  </summary>
  <div class="detail-panel"><dl class="detail-grid">{detail_items}</dl></div>
</details>"""


def _render_section(
    section_id: str, title: str, description: str, issues: list[Issue], game_id: str
) -> str:
    if issues:
        headings = """<div class="table-head" role="row">
  <span role="columnheader">Важность</span><span role="columnheader">Запись</span>
  <span role="columnheader">Проверка</span><span role="columnheader">Что найдено</span>
  <span role="columnheader">Фрагмент и вариант</span><span role="columnheader">Подробности</span>
</div>"""
        contents = '<div class="issue-list" role="table">' + headings + "".join(_render_issue(issue, game_id) for issue in issues) + "</div>"
    else:
        message = {
            "blocking": "Блокирующих ошибок не найдено.",
            "warnings": "Предупреждений не найдено.",
            "information": "Дополнительных замечаний нет.",
        }[section_id]
        contents = f'<p class="section-empty">{message}</p>'
    return f"""<section class="issue-section {section_id}" data-section="{section_id}">
  <header class="section-heading">
    <div class="section-title"><h2>{title}</h2><p>{description}</p></div>
    <span class="section-count">{len(issues)}</span>
  </header>
  {contents}
</section>"""


def render_html(result: QaRunResult) -> str:
    issues = sorted(
        result.issues,
        key=lambda issue: (_SEVERITY_ORDER.get(issue.severity.value, 9), issue.record_ordinal, issue.rule_id),
    )
    counts = Counter(issue.severity.value for issue in issues)
    blocking = [issue for issue in issues if issue.severity.value in {"critical", "error"}]
    warnings = [issue for issue in issues if issue.severity.value == "warning"]
    information = [issue for issue in issues if issue.severity.value == "info"]
    count_strip = "".join(
        f'<div class="count-item {severity}"><strong>{counts[severity]}</strong><span>{escape(_label(severity, _SEVERITY_LABELS))}</span></div>'
        for severity in ("critical", "error", "warning", "info")
    )
    analyzers = sorted({issue.analyzer for issue in issues})
    analyzer_options = "".join(
        f'<option value="{escape(name)}">{escape(_label(name, _ANALYZER_LABELS))}</option>' for name in analyzers
    )
    categories = sorted({issue.category.value for issue in issues})
    category_options = "".join(
        f'<option value="{escape(name)}">{escape(_label(name, _CATEGORY_LABELS))}</option>'
        for name in categories
    )
    chunks = sorted({issue.chunk for issue in issues if issue.chunk})
    chunk_options = "".join(f'<option value="{escape(name)}">{escape(name)}</option>' for name in chunks)
    game_id = result.profile_id
    game_options = (
        f'<option value="{escape(game_id)}">'
        f'{escape(_PROFILE_LABELS.get(game_id, game_id))}</option>'
    )
    file_name = escape(Path(result.file_path).name)
    status = result.status.value
    status_label = _label(status, _STATUS_LABELS)
    sections = "".join(
        (
            _render_section("blocking", "Блокирующие ошибки", "Критичные и блокирующие замечания", blocking, game_id),
            _render_section("warnings", "Предупреждения", "требуют внимания, но не останавливают проверку", warnings, game_id),
            _render_section("information", "Информация", "заметки без блокирующего статуса", information, game_id),
        )
    )
    context_files = _render_context_files(result)

    template = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Отчёт проверки — __FILE_NAME__</title>
  <style>__CSS__</style>
</head>
<body>
  <main class="page">
    <header class="masthead">
      <div><p class="eyebrow">Отчёт проверки перевода</p><h1>__FILE_NAME__</h1></div>
      <div class="status-pill" data-status="__STATUS__">__STATUS_LABEL__</div>
    </header>
    <section class="run-meta" aria-label="Сведения о запуске">
      <div class="meta-item"><span>Профиль</span><strong>__PROFILE__</strong></div>
      <div class="meta-item"><span>Проверено записей</span><strong>__CHECKED__ из __RECORDS__</strong></div>
      <div class="meta-item"><span>Оценка</span><strong>__SCORE__ / 100</strong></div>
      <div class="meta-item"><span>Время проверки</span><strong>__DURATION__ с</strong></div>
    </section>
    __CONTEXT_FILES__
    <section aria-label="Сводка замечаний">
      <div class="summary-line"><h2>Найдено замечаний: __TOTAL__</h2><p>Сводка по важности</p></div>
      <div class="count-strip">__COUNTS__</div>
    </section>
    <section class="filters" aria-label="Фильтры замечаний">
      <div class="filter-field"><label for="severity-filter">Важность</label>
        <select id="severity-filter"><option value="">Все уровни</option>
          <option value="critical">Критично</option><option value="error">Ошибка</option>
          <option value="warning">Предупреждение</option><option value="info">Информация</option>
        </select>
      </div>
      <div class="filter-field"><label for="game-filter">Игра</label>
        <select id="game-filter"><option value="">Все игры</option>__GAMES__</select>
      </div>
      <div class="filter-field"><label for="category-filter">Категория</label>
        <select id="category-filter"><option value="">Все категории</option>__CATEGORIES__</select>
      </div>
      <div class="filter-field"><label for="chunk-filter">Файл или чанк</label>
        <select id="chunk-filter"><option value="">Все файлы</option>__CHUNKS__</select>
      </div>
      <div class="filter-field"><label for="analyzer-filter">Проверка</label>
        <select id="analyzer-filter"><option value="">Все проверки</option>__ANALYZERS__</select>
      </div>
      <button class="reset-button" id="reset-filters" type="button">Сбросить фильтры</button>
      <p class="filter-result" id="filter-result" aria-live="polite">Показано __TOTAL__ из __TOTAL__</p>
    </section>
    <div id="issue-sections">__SECTIONS__</div>
    <p class="no-filter-results" id="no-filter-results" role="status">По выбранным фильтрам замечаний нет.</p>
    <footer class="footer">Движок __ENGINE__ · запуск __STARTED__ · отчёт можно открыть без интернета.</footer>
  </main>
  <script>
    (() => {
      const severity = document.getElementById("severity-filter");
      const game = document.getElementById("game-filter");
      const category = document.getElementById("category-filter");
      const chunk = document.getElementById("chunk-filter");
      const analyzer = document.getElementById("analyzer-filter");
      const result = document.getElementById("filter-result");
      const empty = document.getElementById("no-filter-results");
      const rows = Array.from(document.querySelectorAll(".issue-row"));
      const sections = Array.from(document.querySelectorAll(".issue-section"));
      const reset = document.getElementById("reset-filters");
      const update = () => {
        let visible = 0;
        rows.forEach((row) => {
          const matches = (!severity.value || row.dataset.severity === severity.value)
            && (!game.value || row.dataset.game === game.value)
            && (!category.value || row.dataset.category === category.value)
            && (!chunk.value || row.dataset.chunk === chunk.value)
            && (!analyzer.value || row.dataset.analyzer === analyzer.value);
          row.hidden = !matches;
          if (matches) visible += 1;
        });
        sections.forEach((section) => {
          const sectionRows = Array.from(section.querySelectorAll(".issue-row"));
          if (sectionRows.length) section.hidden = !sectionRows.some((row) => !row.hidden);
        });
        result.textContent = `Показано ${visible} из ${rows.length}`;
        empty.classList.toggle("visible", rows.length > 0 && visible === 0);
      };
      severity.addEventListener("change", update);
      game.addEventListener("change", update);
      category.addEventListener("change", update);
      chunk.addEventListener("change", update);
      analyzer.addEventListener("change", update);
      reset.addEventListener("click", () => {
        severity.value = "";
        game.value = "";
        category.value = "";
        chunk.value = "";
        analyzer.value = "";
        update();
      });
      update();
    })();
  </script>
</body>
</html>
"""
    values = {
        "__FILE_NAME__": file_name,
        "__STATUS__": escape(status),
        "__STATUS_LABEL__": escape(status_label),
        "__PROFILE__": escape(_PROFILE_LABELS.get(result.profile_id, result.profile_id)),
        "__CHECKED__": str(result.summary.records_checked),
        "__RECORDS__": str(result.document.record_count),
        "__SCORE__": f"{result.score:.1f}",
        "__DURATION__": f"{result.duration_seconds:.1f}",
        "__TOTAL__": str(len(issues)),
        "__COUNTS__": count_strip,
        "__ANALYZERS__": analyzer_options,
        "__GAMES__": game_options,
        "__CATEGORIES__": category_options,
        "__CHUNKS__": chunk_options,
        "__SECTIONS__": sections,
        "__CONTEXT_FILES__": context_files,
        "__ENGINE__": escape(result.engine_version),
        "__STARTED__": escape(result.started_at),
        "__CSS__": _CSS,
    }
    for placeholder, value in values.items():
        template = template.replace(placeholder, value)
    return template


def write_html_report(result: QaRunResult, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_html(result), encoding="utf-8")
    return target
