from __future__ import annotations

import json
import re
from collections import Counter
from html import escape
from pathlib import Path

from mod_translation_qa.core.models import Issue, QaRunResult, classify_issue_disposition


def _safe_json_for_script(value: object) -> str:
    """Serialize JSON safely for inline <script> blocks (HTML-12)."""
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")

_SEVERITY_LABELS = {
    "critical": "Критично",
    "error": "Ошибка",
    "warning": "Предупреждение",
    "info": "Информация",
}
_SEVERITY_ORDER = {"critical": 0, "error": 1, "warning": 2, "info": 3}
_ANALYZER_LABELS = {
    "technical": "Техническая проверка",
    "profanity": "Обсценная лексика",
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
_ANALYZER_STATUS_LABELS = {
    "ok": "выполнен",
    "disabled": "отключён",
    "unavailable": "недоступен",
    "fallback_no_hunspell": "без словаря Hunspell",
    "error": "ошибка",
    "skipped": "пропущен",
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
    "spelling": "Орфография",
    "grammar": "Грамматика",
    "morphology": "Морфология",
    "syntax": "Синтаксис",
    "terminology": "Термины",
    "consistency": "Единообразие",
    "context_plot": "Сюжетный контекст",
    "style": "Стиль",
    "semantic": "Смысл",
    "technical": "Техническая ошибка",
    "game_rules": "Правила игры",
}
_PROFILE_LABELS = {
    "morrowind": "Morrowind",
    "oblivion": "Oblivion",
    "skyrim": "Skyrim",
    "fallout3": "Fallout 3",
    "fallout4": "Fallout 4",
    "vegas": "Fallout: New Vegas",
    "falloutnv": "Fallout: New Vegas",
}
_SOURCE_LABELS = {
    "profile": "Профиль",
    "eet": "XML-файл",
    "canon": "Канон",
    "project": "Проект",
    "plot": "Сюжет",
    "user": "Пользователь",
    "ai": "ИИ",
    "heuristic": "Эвристика",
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
    "missing_traduit_field": "Отсутствует поле перевода",
    "empty_translation": "Пустой перевод",
    "missing_record_fields": "Повреждена запись",
    "translation_without_original": "Перевод без исходного текста",
    "placeholder_mismatch": "Не совпадают подстановочные метки",
    "copied_original": "Перевод совпадает с оригиналом",
    "untranslated_fragment": "Найден непереведённый фрагмент",
    "placeholder_case_or_order": "Отличается порядок или регистр подстановочных меток",
    "tag_mismatch": "Не совпадают форматные теги",
    "control_marker_mismatch": "Не совпадают управляющие метки",
    "line_break_mismatch": "Не совпадает количество переносов строк",
    "forbidden_glyph": "Символ не поддерживается игровым шрифтом",
    "charset_error": "Символ не поддерживается кодировкой",
    "control_character": "Найден управляющий символ",
    "space_before_punctuation": "Пробел перед знаком препинания",
    "invalid_status": "Некорректный статус записи",
    "inconsistent_translation": "Для исходного текста используются разные переводы",
    "number_mismatch": "Не совпадают числа в исходном тексте и переводе",
    "negation_lost": "В переводе пропало отрицание",
    "negation_added": "В переводе появилось лишнее отрицание",
    "possible_omission": "Возможен пропуск части исходного текста",
    "suspiciously_short": "Перевод заметно короче исходного текста",
    "suspiciously_long": "Перевод заметно длиннее исходного текста",
    "question_lost": "В переводе пропал вопросительный смысл",
    "adjective_noun_agreement": "Нарушено согласование прилагательного с существительным",
    "preposition_case": "Возможна ошибка падежа после предлога",
    "numeral_noun_agreement": "Нарушено согласование числительного с существительным",
    "forbidden_term_variant": "Использован запрещённый вариант термина",
    "missing_approved_term": "Не использован утверждённый термин",
    "context_source_conflict": "Перевод расходится с контекстным источником",
    "formal_player_address": "Обращение к игроку должно быть неформальным",
    "status_80_needs_review": "Запись со статусом 80 требует проверки",
    "unbalanced_pair": "Не совпадают парные символы",
    "unbalanced_quotes": "Не совпадают кавычки",
    "repeated_punctuation": "Повторяется знак препинания",
    "repeated_word": "Повторяется слово",
    "double_space": "Два пробела подряд",
    "long_sentence": "Слишком длинное предложение",
    "style_cliche": "Шаблонный оборот",
    "anachronism_hint": "Возможный анахронизм",
    "modern_slang_hint": "Современный сленг",
    "calque_hint": "Возможная калька",
    "contextual_register_hint": "Несоответствие регистра речи",
    "lt_spelling": "Возможная орфографическая ошибка",
    "hunspell_unknown_word": "Слово не найдено в словаре",
    "translator_pending": "Перевод ожидает проверки",
}
_CONTEXT_LABELS = {
    "missing": "Отсутствуют",
    "extra": "Лишние",
    "variants": "Варианты перевода",
    "variant_count": "Количество вариантов",
    "source_term": "Исходный термин",
    "approved": "Утверждённые варианты",
    "speaker": "Персонаж",
    "quest": "Задание",
    "GRUP": "Группа записи",
    "EDID": "Внутреннее имя записи",
    "CHAMP": "Поле записи",
    "INDEX": "Индекс записи",
    "same_group": "Та же группа записей",
    "context_order_reliable": "Порядок контекста достоверен",
    "previous": "Предыдущая запись",
    "next": "Следующая запись",
    "record_id": "Код записи",
    "ordinal": "Номер записи",
    "original": "Исходный текст",
    "translation": "Перевод",
    "rule_id": "Код проверки",
    "replacements": "Возможные исправления",
    "suggestions": "Варианты исправления",
}
_ANALYZER_FALLBACK_RULES = {
    "technical": "Техническая проверка",
    "profanity": "Проверка обсценной лексики",
    "spelling": "Проверка орфографии",
    "grammar": "Проверка грамматики",
    "morphology": "Проверка формы слова",
    "syntax": "Проверка синтаксиса",
    "terminology": "Проверка терминов",
    "consistency": "Проверка единообразия",
    "style": "Проверка стиля",
    "semantic": "Проверка смысла",
    "game_rules": "Проверка правил игры",
}

_PREVIEW_LIMIT = 280
_PAGE_BATCH_THRESHOLD = 300
_PAGE_BATCH_SIZE = 100

_CSS = """
:root {
  color-scheme: light;
  --ink: #1e3136;
  --muted: #586e74;
  --line: #d4dfdd;
  --paper: #f1f5f4;
  --panel: #ffffff;
  --panel-alt: #f7faf9;
  --chip-bg: #e8efee;
  --teal: #116669;
  --teal-soft: #e4f1ef;
  --red: #a32c30;
  --red-soft: #fbeae9;
  --amber: #7e510b;
  --amber-soft: #fff2d6;
  --blue: #2f5a7f;
  --blue-soft: #e8f0f7;
  --mark-bg: #ffe08a;
  --mark-ink: #3a2600;
  --mark-del-bg: #f8d0cf;
  --mark-del-ink: #6a1316;
  --mark-ins-bg: #c8ebd8;
  --mark-ins-ink: #0f4428;
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --ink: #e2ecea;
  --muted: #9ab0ae;
  --line: #2d4043;
  --paper: #121c1e;
  --panel: #192629;
  --panel-alt: #1f2f32;
  --chip-bg: #223336;
  --teal: #58c0bc;
  --teal-soft: #1b3a3a;
  --red: #ff8b8e;
  --red-soft: #3c1f21;
  --amber: #f0be67;
  --amber-soft: #382c16;
  --blue: #89bde8;
  --blue-soft: #1b2f40;
  --mark-bg: #6b5211;
  --mark-ink: #fff2c2;
  --mark-del-bg: #5c2224;
  --mark-del-ink: #ffd7d8;
  --mark-ins-bg: #1d4a33;
  --mark-ins-ink: #cff5e0;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    color-scheme: dark;
    --ink: #e2ecea;
    --muted: #9ab0ae;
    --line: #2d4043;
    --paper: #121c1e;
    --panel: #192629;
    --panel-alt: #1f2f32;
    --chip-bg: #223336;
    --teal: #58c0bc;
    --teal-soft: #1b3a3a;
    --red: #ff8b8e;
    --red-soft: #3c1f21;
    --amber: #f0be67;
    --amber-soft: #382c16;
    --blue: #89bde8;
    --blue-soft: #1b2f40;
    --mark-bg: #6b5211;
    --mark-ink: #fff2c2;
    --mark-del-bg: #5c2224;
    --mark-del-ink: #ffd7d8;
    --mark-ins-bg: #1d4a33;
    --mark-ins-ink: #cff5e0;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  color: var(--ink);
  background: var(--paper);
  font-family: "Segoe UI", Arial, sans-serif;
  font-size: 14px;
  line-height: 1.45;
}
button, select, input { font: inherit; color: inherit; }
.page { max-width: 1480px; margin: 0 auto; padding: 14px 20px 44px; }

/* Compact header & summary (HTML-01) */
.topbar {
  background: var(--panel);
  border: 1px solid var(--line);
  border-top: 3px solid var(--teal);
  border-radius: 6px;
  padding: 10px 14px;
  margin-bottom: 10px;
}
.topbar-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
}
.brand-title {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
  margin-right: auto;
}
.eyebrow { color: var(--teal); font-weight: 700; font-size: 11px; text-transform: uppercase; letter-spacing: .04em; white-space: nowrap; }
h1 { margin: 0; font-size: 18px; line-height: 1.2; overflow-wrap: anywhere; }
.status-pill {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 3px 9px; border: 1px solid var(--line); border-radius: 99px;
  background: var(--panel-alt); font-size: 12px; font-weight: 700; white-space: nowrap;
}
.status-pill::before { width: 8px; height: 8px; border-radius: 50%; background: var(--teal); content: ""; }
.status-pill[data-status="failed"]::before,
.status-pill[data-status="issues_found"]::before,
.status-pill[data-status="error"]::before { background: var(--red); }
.status-pill[data-status="passed_with_warnings"]::before,
.status-pill[data-status="review_required"]::before,
.status-pill[data-incomplete="true"]::before { background: #c58214; }
.meta-chips {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px;
  margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--line);
  font-size: 12px; color: var(--muted);
}
.meta-chips strong { color: var(--ink); font-weight: 650; }
.sev-chip {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 9px; border: 1px solid var(--line); border-radius: 99px;
  background: var(--panel-alt); cursor: pointer; font-size: 12px; font-weight: 650;
}
.sev-chip[aria-pressed="true"] { outline: 2px solid var(--teal); outline-offset: 1px; }
.sev-chip.critical, .sev-chip.error { color: var(--red); background: var(--red-soft); border-color: transparent; }
.sev-chip.warning { color: var(--amber); background: var(--amber-soft); border-color: transparent; }
.sev-chip.info { color: var(--blue); background: var(--blue-soft); border-color: transparent; }
.coverage-warn {
  margin-top: 6px; padding: 6px 10px; border-radius: 4px;
  background: var(--amber-soft); color: var(--amber); font-size: 12px; font-weight: 600;
}
.coverage-warn details summary { cursor: pointer; }
.coverage-list { margin: 4px 0 0; padding-left: 18px; font-weight: 400; color: var(--ink); }
.util-btn {
  padding: 3px 9px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--panel-alt); color: var(--ink); cursor: pointer; font-size: 12px;
}
.util-btn:hover { border-color: var(--teal); color: var(--teal); }
.ctx-inline { margin-left: auto; font-size: 12px; color: var(--muted); }

/* Compact single-row filter bar (HTML-04) */
.toolbar {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px;
  padding: 8px 10px; margin-bottom: 10px;
  background: var(--panel); border: 1px solid var(--line); border-radius: 6px;
}
.search-input {
  flex: 1 1 220px; min-width: 180px; height: 32px;
  padding: 4px 9px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--panel-alt); font-size: 13px;
}
.toolbar select {
  height: 32px; padding: 3px 8px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--panel-alt); font-size: 12px;
}
.toolbar button {
  height: 32px; padding: 3px 10px; border: 1px solid var(--line); border-radius: 4px;
  background: var(--panel-alt); cursor: pointer; font-size: 12px; color: var(--teal); font-weight: 600;
}
.toolbar button:hover { border-color: var(--teal); }
.filter-result { margin: 0 0 0 auto; color: var(--muted); font-size: 12px; white-space: nowrap; }
:focus-visible { outline: 2px solid var(--teal); outline-offset: 2px; }

/* Collapsible stats & context panels (HTML-05) */
.aux-panel {
  margin-bottom: 10px; border: 1px solid var(--line); border-radius: 6px;
  background: var(--panel); font-size: 12px;
}
.aux-panel > summary { padding: 7px 12px; cursor: pointer; font-weight: 650; color: var(--teal); }
.aux-panel[open] > summary { border-bottom: 1px solid var(--line); }
.stats-grid { display: grid; grid-template-columns: repeat(2, minmax(220px, 1fr)); gap: 14px; padding: 12px; }
.stats-grid h3 { margin: 0 0 8px; font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
.bar-row { display: grid; grid-template-columns: minmax(110px, 1.1fr) minmax(80px, 2fr) 36px; align-items: center; gap: 8px; margin-bottom: 5px; }
.bar-track { height: 8px; border-radius: 99px; background: var(--chip-bg); overflow: hidden; }
.bar-fill { height: 100%; background: var(--teal); border-radius: 99px; }
.bar-count { text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; }
.aux-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.aux-table th, .aux-table td { padding: 6px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; overflow-wrap: anywhere; }
.aux-table th { background: var(--panel-alt); color: var(--muted); }
.aux-table code { font-family: Consolas, "Cascadia Mono", monospace; font-size: 11px; }

/* Issue sections & rows (HTML-02) */
.issue-section { margin-bottom: 14px; }
.section-heading { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin: 0 0 6px; }
.section-title { display: flex; align-items: baseline; gap: 8px; }
.section-title h2 { margin: 0; font-size: 15px; }
.section-title p { margin: 0; color: var(--muted); font-size: 12px; }
.section-count { padding: 1px 8px; border: 1px solid var(--line); border-radius: 99px; background: var(--panel); font-size: 12px; font-weight: 700; }
.issue-section.blocking .section-title h2 { color: var(--red); }
.issue-section.warnings .section-title h2 { color: var(--amber); }
.issue-section.information .section-title h2 { color: var(--blue); }
.issue-list { border: 1px solid var(--line); border-radius: 6px; background: var(--panel); overflow: hidden; }
.issue-row { border-top: 1px solid var(--line); }
.issue-row:first-child { border-top: 0; }
.issue-row.is-active { box-shadow: inset 3px 0 0 var(--teal); }
.issue-row[data-review="resolved"] { opacity: 0.62; }
.issue-row[data-review="false_positive"] { opacity: 0.55; }
.issue-summary {
  display: grid;
  grid-template-columns: 118px minmax(150px, 1.1fr) minmax(220px, 1.7fr) auto;
  gap: 8px 12px;
  align-items: start;
  padding: 9px 12px;
  cursor: pointer;
  list-style: none;
}
.issue-summary::-webkit-details-marker { display: none; }
.issue-summary::marker { content: ""; }
.issue-summary:hover { background: var(--panel-alt); }
.severity-badge {
  display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 3px;
  font-size: 11px; font-weight: 700;
}
.severity-critical, .severity-error { color: var(--red); background: var(--red-soft); }
.severity-warning { color: var(--amber); background: var(--amber-soft); }
.severity-info { color: var(--blue); background: var(--blue-soft); }
.row-meta { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.record-id { font-family: Consolas, "Cascadia Mono", monospace; font-size: 11px; overflow-wrap: anywhere; color: var(--ink); }
.rule-sub { font-size: 11px; color: var(--muted); }
.row-main { min-width: 0; }
.finding-msg { font-weight: 600; font-size: 13px; margin-bottom: 4px; }
.compare-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-top: 4px;
}
.compare-box {
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--panel-alt);
  padding: 5px 8px;
  min-width: 0;
}
.compare-label {
  display: flex; justify-content: space-between; gap: 6px;
  font-size: 10px; font-weight: 700; color: var(--muted); text-transform: uppercase; margin-bottom: 2px;
}
.compare-text {
  font-size: 12.5px; line-height: 1.45; white-space: pre-wrap; overflow-wrap: anywhere;
}
.compare-text.is-empty { color: var(--muted); font-style: italic; }
mark.hl {
  background: var(--mark-bg); color: var(--mark-ink); border-radius: 2px; padding: 0 2px;
  font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px;
}
mark.hl-del {
  background: var(--mark-del-bg); color: var(--mark-del-ink); border-radius: 2px; padding: 0 2px;
  font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px;
}
mark.hl-ins {
  background: var(--mark-ins-bg); color: var(--mark-ins-ink); border-radius: 2px; padding: 0 2px;
}
.missing-pill {
  display: inline-block; margin-left: 4px; padding: 0 5px; border-radius: 3px;
  background: var(--mark-del-bg); color: var(--mark-del-ink);
  font-family: Consolas, "Cascadia Mono", monospace; font-size: 11px; font-weight: 700;
}
.marker-strip { margin-top: 4px; font-size: 11px; color: var(--muted); }
.suggestion-line {
  margin-top: 4px; font-size: 12px; color: var(--teal);
  font-family: Consolas, "Cascadia Mono", monospace;
}
.row-actions { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
.expand-label { font-size: 11px; color: var(--teal); font-weight: 700; white-space: nowrap; }
.toggle-open { display: none; }
.issue-row[open] .toggle-closed { display: none; }
.issue-row[open] .toggle-open { display: inline; }
.review-select {
  height: 24px; padding: 0 4px; font-size: 11px; border: 1px solid var(--line);
  border-radius: 3px; background: var(--panel-alt);
}
.detail-panel { padding: 10px 14px 12px; border-top: 1px solid var(--line); background: var(--panel-alt); }
.detail-toolbar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.detail-grid { display: grid; grid-template-columns: repeat(4, minmax(140px, 1fr)); gap: 8px 14px; margin: 0; font-size: 12px; }
.detail-item dt { color: var(--muted); font-size: 10px; font-weight: 700; text-transform: uppercase; }
.detail-item dd { margin: 2px 0 0; overflow-wrap: anywhere; }
.detail-full { grid-column: 1 / -1; }
.context-list, .context-nested { display: grid; gap: 5px; margin: 0; }
.context-entry { display: grid; grid-template-columns: minmax(120px, .5fr) minmax(0, 1.5fr); gap: 8px; padding: 4px 8px; border-left: 2px solid var(--teal); background: var(--panel); }
.context-entry dt { color: var(--muted); font-size: 11px; font-weight: 700; }
.context-entry dd { margin: 0; overflow-wrap: anywhere; }
.context-list ul { margin: 0; padding-left: 16px; }
.full-text-block { margin-top: 6px; }
.full-text-block > summary { font-size: 11px; color: var(--teal); cursor: pointer; font-weight: 600; }
.group-wrap { margin-bottom: 12px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel); overflow: hidden; }
.group-header {
  display: flex; justify-content: space-between; align-items: center;
  padding: 7px 12px; background: var(--chip-bg); cursor: pointer; font-weight: 700; font-size: 13px;
}
.load-more-bar { display: flex; gap: 8px; justify-content: center; margin: 12px 0; }
.section-empty { margin: 0; padding: 12px 14px; border: 1px solid var(--line); border-radius: 6px; color: var(--muted); background: var(--panel); font-size: 13px; }
.no-filter-results { display: none; margin: 14px 0; padding: 16px; border: 1px dashed var(--line); border-radius: 6px; color: var(--muted); text-align: center; }
.no-filter-results.visible { display: block; }
.footer { margin-top: 18px; padding-top: 10px; border-top: 1px solid var(--line); color: var(--muted); font-size: 11px; display: flex; flex-wrap: wrap; gap: 8px 14px; }
.toast {
  position: fixed; right: 16px; bottom: 16px; padding: 7px 12px;
  border-radius: 4px; background: var(--ink); color: var(--panel); font-size: 12px;
  opacity: 0; pointer-events: none; transition: opacity .2s;
}
.toast.show { opacity: 1; }
[hidden] { display: none !important; }

:focus-visible { outline: 2px solid var(--teal); outline-offset: 2px; }
@media (max-width: 960px) {
  .compare-grid { grid-template-columns: 1fr; }
  .issue-id, .meta-chips, .compare-text { overflow-wrap: anywhere; }
  .issue-summary { grid-template-columns: 1fr auto; }
  .row-meta { grid-column: 1 / -1; flex-direction: row; flex-wrap: wrap; gap: 6px 12px; }
  .row-main { grid-column: 1 / -1; }
  .detail-grid { grid-template-columns: 1fr 1fr; }
  .stats-grid { grid-template-columns: 1fr; }
}
@media print {
  body { background: #fff; color: #000; }
  .page { max-width: none; padding: 0; }
  .toolbar, .util-btn, .review-select, .detail-toolbar, .load-more-bar, .toast { display: none !important; }
  .issue-row { break-inside: avoid; }
  .issue-row[open] .detail-panel { display: block; }
}
"""


def _label(value: str, labels: dict[str, str]) -> str:
    return labels.get(value, "Другое")


def _rule_label(issue: Issue) -> str:
    return _RULE_LABELS.get(issue.rule_id, _ANALYZER_FALLBACK_RULES.get(issue.analyzer, "Дополнительная проверка"))


def _safe_excerpt(text: str, start: int | None, end: int | None, window: int = _PREVIEW_LIMIT) -> tuple[str, int | None, int | None, bool]:
    """Trim very long strings around defect span; returns (excerpt, adj_start, adj_end, was_trimmed)."""
    if not text or len(text) <= window * 2:
        return text, start, end, False
    if start is None:
        return text[: window * 2] + "…", None, None, True
    s = max(0, start)
    e = max(s, end if end is not None else s)
    left = max(0, s - window)
    right = min(len(text), e + window)
    prefix = "…" if left > 0 else ""
    suffix = "…" if right < len(text) else ""
    adj_s = len(prefix) + (s - left)
    adj_e = len(prefix) + (e - left)
    return prefix + text[left:right] + suffix, adj_s, adj_e, True


def _highlight_tokens(escaped_text: str, tokens: list[str], css_class: str) -> str:
    out = escaped_text
    for tok in sorted({t for t in tokens if t}, key=len, reverse=True):
        esc_tok = escape(tok)
        out = out.replace(esc_tok, f'<mark class="{css_class}">{esc_tok}</mark>')
    return out


def _highlight_span(text: str, start: int | None, end: int | None, fragment: str, css_class: str) -> str:
    if not text:
        return ""
    if start is not None and 0 <= start <= len(text):
        e = end if end is not None and start <= end <= len(text) else start + len(fragment or "")
        e = min(len(text), max(start, e))
        if e > start:
            return (
                escape(text[:start])
                + f'<mark class="{css_class}">'
                + escape(text[start:e])
                + "</mark>"
                + escape(text[e:])
            )
    if fragment and fragment in text:
        idx = text.find(fragment)
        return (
            escape(text[:idx])
            + f'<mark class="{css_class}">'
            + escape(fragment)
            + "</mark>"
            + escape(text[idx + len(fragment) :])
        )
    return escape(text)


def _render_compare_block(issue: Issue) -> str:
    orig = issue.original_text or ""
    trad = issue.translated_text or ""
    missing = [str(x) for x in (issue.context.get("missing") or [])] if isinstance(issue.context, dict) else []
    extra = [str(x) for x in (issue.context.get("extra") or [])] if isinstance(issue.context, dict) else []

    if not orig and not trad:
        frag = escape(issue.original_fragment) if issue.original_fragment else '<span class="empty-value">Фрагмент не указан</span>'
        sug = f'<div class="suggestion-line">→ {escape(issue.suggestion)}</div>' if issue.suggestion else ""
        return f'<div class="compare-text"><code>{frag}</code></div>{sug}'

    # Compute excerpt around fragment_start/end for translation (or first missing token in original)
    orig_focus = orig.find(missing[0]) if (missing and missing[0] in orig) else None
    orig_ex, _, _, orig_trimmed = _safe_excerpt(
        orig,
        orig_focus,
        (orig_focus + len(missing[0])) if orig_focus is not None else None,
        window=160,
    )
    trad_ex, adj_s, adj_e, trad_trimmed = _safe_excerpt(
        trad,
        issue.fragment_start,
        issue.fragment_end,
        window=160,
    )

    if missing:
        orig_html = _highlight_tokens(escape(orig_ex), missing, "hl-ins")
    else:
        orig_html = _highlight_span(orig_ex, None, None, issue.original_fragment if not trad else "", "hl")

    if trad:
        if extra:
            trad_html = _highlight_tokens(escape(trad_ex), extra, "hl-del")
        else:
            trad_html = _highlight_span(trad_ex, adj_s, adj_e, issue.original_fragment, "hl")
        if missing:
            pills = "".join(f'<mark class="hl-ins">{escape(m)}</mark>' for m in missing[:8])
            trad_html += f'<div class="marker-strip">Должно быть (как в оригинале): {pills}</div>'
    else:
        trad_html = '<span class="is-empty">(пустой перевод)</span>'

    sug_html = f'<div class="suggestion-line">Предложение: <mark class="hl-ins">{escape(issue.suggestion)}</mark></div>' if issue.suggestion else ""
    extra_note = ""
    if extra:
        pills = "".join(f'<span class="missing-pill">{escape(x)}</span>' for x in extra[:8])
        extra_note = f'<div class="marker-strip">Лишнее / ошибочное в переводе: {pills}</div>'

    full_html = ""
    if orig_trimmed or trad_trimmed:
        full_html = (
            '<details class="full-text-block"><summary>Показать полный текст записи</summary>'
            '<div class="compare-grid">'
            f'<div class="compare-box"><div class="compare-label"><span>Оригинал (весь)</span></div><div class="compare-text">{escape(orig)}</div></div>'
            f'<div class="compare-box"><div class="compare-label"><span>Перевод (весь)</span></div><div class="compare-text">{escape(trad)}</div></div>'
            "</div></details>"
        )

    return (
        '<div class="compare-grid">'
        f'<div class="compare-box"><div class="compare-label"><span>Оригинал</span></div><div class="compare-text">{orig_html or "<span class=is-empty>(пусто)</span>"}</div></div>'
        f'<div class="compare-box"><div class="compare-label"><span>Перевод</span></div><div class="compare-text">{trad_html}</div>{extra_note}{sug_html}</div>'
        "</div>"
        f"{full_html}"
    )


def _context_value(value: object) -> str:
    if isinstance(value, dict):
        if not value:
            return "Нет"
        rows = []
        for key, nested in value.items():
            label = _CONTEXT_LABELS.get(str(key), str(key))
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
        if key in ("previous", "next"):
            continue
        label = _CONTEXT_LABELS.get(str(key), str(key))
        rows.append(f'<div class="context-entry"><dt>{escape(label)}</dt><dd>{_context_value(value)}</dd></div>')
    if not rows:
        return ""
    return '<dl class="context-list">' + "".join(rows) + "</dl>"


def _render_neighbor_context(context: dict) -> str:
    parts = []
    for key, title in (("previous", "Предыдущая реплика"), ("next", "Следующая реплика")):
        val = context.get(key)
        if val:
            parts.append(f'<div class="context-entry"><dt>{title}</dt><dd>{_context_value(val)}</dd></div>')
    if not parts:
        return ""
    return f'<div class="detail-item detail-full"><dt>Соседний контекст</dt><dd><dl class="context-list">{"".join(parts)}</dl></dd></div>'


def _render_context_files(result: QaRunResult) -> str:
    if not result.context_files:
        return ""
    rows = []
    for item in result.context_files:
        kind = _CONTEXT_KIND_LABELS.get(item.kind, item.kind)
        binding = _BINDING_LABELS.get(item.mod_binding, item.mod_binding or "Не указана")
        rows.append(
            "<tr>"
            f"<td>{escape(item.file_name)}</td>"
            f"<td>{escape(kind)}</td>"
            f"<td>{item.size_bytes}</td>"
            f"<td><code>{escape(item.sha256)}</code></td>"
            f"<td>{escape(binding)}</td>"
            f"<td>{escape(item.path)}</td>"
            "</tr>"
        )
    return (
        f'<details class="aux-panel" id="context-files-panel"><summary>Использованные контекстные файлы: {len(rows)}</summary>'
        '<table class="aux-table"><thead><tr><th>Файл</th><th>Тип</th><th>Размер</th>'
        '<th>SHA-256</th><th>Привязка</th><th>Путь</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></details>"
    )


def _render_stats_panel(issues: list[Issue]) -> str:
    if not issues:
        return ""
    by_analyzer = Counter(issue.analyzer for issue in issues)
    by_rule = Counter(issue.rule_id for issue in issues)
    max_a = max(by_analyzer.values(), default=1)
    max_r = max(by_rule.values(), default=1)

    a_rows = "".join(
        f'<div class="bar-row"><span>{escape(_ANALYZER_LABELS.get(k, k))}</span>'
        f'<div class="bar-track"><div class="bar-fill" style="width:{max(4, round(v * 100 / max_a))}%"></div></div>'
        f'<span class="bar-count">{v}</span></div>'
        for k, v in by_analyzer.most_common()
    )
    r_rows = "".join(
        f'<div class="bar-row"><span title="{escape(k)}">{escape(_RULE_LABELS.get(k, k))}</span>'
        f'<div class="bar-track"><div class="bar-fill" style="width:{max(4, round(v * 100 / max_r))}%"></div></div>'
        f'<span class="bar-count">{v}</span></div>'
        for k, v in by_rule.most_common(10)
    )
    return (
        '<details class="aux-panel"><summary>Статистика качества (по анализаторам и топ-10 правил)</summary>'
        f'<div class="stats-grid"><div><h3>По анализаторам</h3>{a_rows}</div>'
        f'<div><h3>Частые правила</h3>{r_rows}</div></div></details>'
    )


def _render_coverage_banner(result: QaRunResult) -> tuple[bool, str]:
    cov = result.coverage or {}
    bad_analyzers = [
        (name, status)
        for name, status in sorted((result.analyzer_status or {}).items())
        if status not in ("ok", "fallback_no_hunspell")
    ]
    bad_names = {name for name, _ in bad_analyzers}
    limitations = [
        str(x) for x in (cov.get("limitations") or [])
        if x and not (str(x).startswith("analyzer_unavailable:") and str(x).split(":", 1)[1] in bad_names)
    ]
    incomplete = (cov.get("complete_check") is False) or bool(limitations) or bool(bad_analyzers)
    if not incomplete:
        return False, ""
    items = [f"<li>{escape(lim)}</li>" for lim in limitations]
    items.extend(
        f"<li>{escape(_ANALYZER_LABELS.get(name, name))}: {escape(_ANALYZER_STATUS_LABELS.get(status, status))}</li>"
        for name, status in bad_analyzers
    )
    if not items:
        items.append("<li>Проверка была выполнена не полностью.</li>")
    return (
        True,
        '<div class="coverage-warn"><details><summary>Проверка неполная — часть анализаторов или записей пропущена</summary>'
        f'<ul class="coverage-list">{"".join(items)}</ul></details></div>',
    )


def _search_blob(issue: Issue, rule_label: str) -> str:
    parts = [
        issue.record_id,
        issue.analyzer,
        issue.rule_id,
        rule_label,
        issue.message,
        issue.original_fragment,
        issue.suggestion or "",
        (issue.original_text or "")[:500],
        (issue.translated_text or "")[:500],
    ]
    return re.sub(r"\s+", " ", " ".join(parts)).strip().casefold()


def _render_issue(issue: Issue, game_id: str, idx: int) -> str:
    severity = issue.severity.value
    analyzer = _ANALYZER_LABELS.get(issue.analyzer, "Другая проверка")
    rule_label = _rule_label(issue)
    issue_key = escape(f"{issue.record_id}|{issue.analyzer}|{issue.rule_id}|{issue.fragment_start if issue.fragment_start is not None else -1}|{idx}")
    compare_html = _render_compare_block(issue)

    detail_values = [
        ("Правило", f"{escape(rule_label)} (<code>{escape(issue.rule_id)}</code>)"),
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
    ctx_html = ""
    if isinstance(issue.context, dict) and issue.context:
        detail_items += _render_neighbor_context(issue.context)
        ctx_rendered = _render_context(issue.context)
        if ctx_rendered:
            ctx_html = f'<div class="detail-item detail-full"><dt>Дополнительный контекст</dt><dd>{ctx_rendered}</dd></div>'

    copy_frag = escape(issue.original_fragment or issue.original_text[:200] or "")
    search_attr = escape(_search_blob(issue, rule_label))

    finding_msg = issue.message
    if issue.rule_id == "placeholder_mismatch" and isinstance(issue.context, dict):
        miss_keys = [str(x) for x in (issue.context.get("missing") or [])]
        extra_keys = [str(x) for x in (issue.context.get("extra") or [])]
        if miss_keys and extra_keys:
            finding_msg = f"Ожидалось {', '.join(miss_keys)} → в переводе {', '.join(extra_keys)}"
        elif miss_keys:
            finding_msg = f"В переводе потеряна метка: {', '.join(miss_keys)}"
        elif extra_keys:
            finding_msg = f"В переводе лишняя метка: {', '.join(extra_keys)}"
    return f"""<details class="issue-row" data-key="{issue_key}" data-game="{escape(game_id)}" data-category="{escape(issue.category.value)}" data-severity="{escape(severity)}" data-analyzer="{escape(issue.analyzer)}" data-rule="{escape(issue.rule_id)}" data-rule-label="{escape(rule_label)}" data-record="{escape(issue.record_id)}" data-suggestion="{escape(issue.suggestion or '')}" data-chunk="{escape(issue.chunk)}" data-search="{search_attr}" data-review="open">
  <summary class="issue-summary">
    <span class="severity-cell"><span class="severity-badge severity-{escape(severity)}">{escape(_label(severity, _SEVERITY_LABELS))}</span></span>
    <span class="row-meta"><code class="record-id">{escape(issue.record_id)}</code><span class="rule-sub">{escape(analyzer)} · {escape(rule_label)}</span></span>
    <span class="row-main"><div class="finding-msg">{escape(finding_msg)}</div>{compare_html}</span>
    <span class="row-actions">
      <select class="review-select" data-review-for="{issue_key}" aria-label="Статус вычитки" onclick="event.stopPropagation()">
        <option value="open">Открыто</option>
        <option value="in_progress">В работу</option>
        <option value="resolved">Проверено</option>
        <option value="false_positive">Ложное</option>
      </select>
      <span class="expand-label"><span class="toggle-closed">+ Детали</span><span class="toggle-open">− Свернуть</span></span>
    </span>
  </summary>
  <div class="detail-panel">
    <div class="detail-toolbar">
      <button type="button" class="util-btn copy-btn" data-copy="{escape(issue.record_id)}">Копировать ID записи</button>
      <button type="button" class="util-btn copy-btn" data-copy="{copy_frag}">Копировать фрагмент</button>
    </div>
    <dl class="detail-grid">{detail_items}{ctx_html}</dl>
  </div>
</details>"""


def _render_section(section_id: str, title: str, description: str, issues: list[Issue], game_id: str, start_idx: int) -> str:
    if issues:
        rows_html = "".join(_render_issue(issue, game_id, start_idx + i) for i, issue in enumerate(issues))
        contents = f'<div class="issue-list" role="region" aria-label="{escape(title)}">{rows_html}</div>'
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


def _render_coverage_details(
    result: QaRunResult,
    *,
    blocking_count: int,
    warnings_count: int,
    info_count: int,
    affected_records: int,
) -> str:
    """Explicit coverage vs result summary block (HTML-09)."""
    cov = result.coverage or {}
    scope = str(cov.get("scope") or "unknown")
    complete = bool(cov.get("complete_check"))
    lims = cov.get("limitations") or []
    skipped = max(0, int(result.document.record_count) - int(result.summary.records_checked))
    lim_html = escape(", ".join(str(x) for x in lims[:8])) if lims else "нет"
    return (
        '<details class="context-panel" id="coverage-details">'
        f'<summary>Охват проверки и итоги: проверено {result.summary.records_checked} из {result.document.record_count}'
        f' · область: {escape(scope)} · {"полная" if complete else "неполная"}</summary>'
        '<div class="stats-grid">'
        f'<div class="aux-table"><table>'
        f'<tr><td>В файле</td><td><strong>{result.document.record_count}</strong></td></tr>'
        f'<tr><td>Проверено</td><td><strong>{result.summary.records_checked}</strong></td></tr>'
        f'<tr><td>Пропущено / вне области</td><td><strong>{skipped}</strong></td></tr>'
        f'<tr><td>Затронуто записей</td><td><strong>{affected_records}</strong></td></tr>'
        f'<tr><td>Блокирующих / предупр. / инфо</td><td><strong>{blocking_count} / {warnings_count} / {info_count}</strong></td></tr>'
        f'<tr><td>Ограничения</td><td>{lim_html}</td></tr>'
        '</table></div></div></details>'
    )


def _render_comparison_block(comparison: dict | None) -> str:
    """Render run-to-run diff summary when a compatible previous run is passed (HTML-17)."""
    if not comparison or not isinstance(comparison, dict):
        return ""
    counts = comparison.get("counts") or {}
    return (
        '<section class="context-panel" id="run-comparison" aria-label="Сравнение с прошлой проверкой">'
        f'<h3>Сравнение с прошлой проверкой</h3>'
        '<div class="meta-chips">'
        f'<span>Новые: <strong>{counts.get("new", 0)}</strong></span>'
        f'<span>Оставшиеся: <strong>{counts.get("remaining", 0)}</strong></span>'
        f'<span>Устранённые: <strong>{counts.get("resolved", 0)}</strong></span>'
        f'<span>Непроверенные: <strong>{counts.get("unverified", 0)}</strong></span>'
        '</div></section>'
    )


def render_html(result: QaRunResult, *, comparison: dict | None = None) -> str:
    issues = sorted(
        result.issues,
        key=lambda issue: (_SEVERITY_ORDER.get(issue.severity.value, 9), issue.record_ordinal, issue.rule_id),
    )
    counts = Counter(issue.severity.value for issue in issues)
    blocking: list[Issue] = []
    warnings: list[Issue] = []
    information: list[Issue] = []
    for issue in issues:
        if classify_issue_disposition(issue)["blocking"]:
            blocking.append(issue)
        elif issue.severity.value == "info":
            information.append(issue)
        else:
            warnings.append(issue)

    count_strip = "".join(
        f'<button type="button" class="sev-chip {severity}" data-chip-sev="{severity}" aria-pressed="false">'
        f'{escape(_label(severity, _SEVERITY_LABELS))}: <strong>{counts[severity]}</strong></button>'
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
    game_options = f'<option value="{escape(game_id)}">{escape(_PROFILE_LABELS.get(game_id, game_id))}</option>'

    file_name = escape(Path(result.file_path).name)
    status = result.status.value
    incomplete, coverage_banner = _render_coverage_banner(result)
    status_label = _label(status, _STATUS_LABELS)
    if incomplete and status == "passed":
        status_label = "Ошибок нет (проверка неполная)"

    non_empty_sections = []
    if blocking:
        non_empty_sections.append(_render_section("blocking", "Блокирующие ошибки", "критичные и блокирующие", blocking, game_id, 0))
    if warnings:
        non_empty_sections.append(_render_section("warnings", "Предупреждения", "требуют внимания", warnings, game_id, len(blocking)))
    if information:
        non_empty_sections.append(_render_section("information", "Информация", "заметки и стиль", information, game_id, len(blocking) + len(warnings)))
    sections = "".join(non_empty_sections) or '<section class="issue-section"><p class="empty-section">Замечаний не найдено.</p></section>'
    context_files = _render_context_files(result)
    ctx_count_badge = f'<span class="ctx-inline">Контекст: <strong>{len(result.context_files)}</strong></span>'
    stats_panel = _render_stats_panel(issues)
    coverage_details = _render_coverage_details(
        result,
        blocking_count=len(blocking),
        warnings_count=len(warnings),
        info_count=len(information),
        affected_records=len({issue.record_id for issue in issues}),
    )
    comparison_block = _render_comparison_block(comparison)
    storage_key = json.dumps(f"modqa_review_{result.file_sha256[:16]}")
    analyzer_labels_js = json.dumps(_ANALYZER_LABELS, ensure_ascii=False)

    # Keep DOM IDs for compatibility, visually hide single/empty filters (HTML-04)
    game_hidden = " hidden"
    chunk_hidden = " hidden" if len(chunks) < 2 else ""

    template = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>QA — __FILE_NAME__</title>
  <style>__CSS__</style>
</head>
<body>
  <main class="page">
    <header class="topbar">
      <div class="topbar-row">
        <div class="brand-title"><span class="eyebrow">Mod Translation QA</span><h1>__FILE_NAME__</h1></div>
        <span class="status-pill" data-status="__STATUS__" data-incomplete="__INCOMPLETE__">__STATUS_LABEL__</span>
        <button type="button" class="util-btn" id="theme-toggle" title="Переключить тему">Тема</button>
        <button type="button" class="util-btn" id="export-decisions" title="Скачать локальные пометки вычитки">Экспорт решений JSON</button>
        <button type="button" class="util-btn" id="import-decisions-btn" title="Восстановить пометки для этого снимка">Импорт решений JSON</button>
        <input type="file" id="import-decisions-file" accept=".json,application/json" hidden>
      </div>
      <div class="meta-chips">
        <span>Профиль: <strong>__PROFILE__</strong></span>
        <span>Записи: <strong>__CHECKED__ / __RECORDS__</strong></span>
        __COUNTS__
        __CTX_BADGE__
      </div>
      __COVERAGE_BANNER__
    </header>

    <section class="toolbar" aria-label="Поиск и фильтры">
      <input type="search" id="search-input" class="search-input" placeholder="Поиск по ID, тексту, правилу… (/)">
      <select id="severity-filter" aria-label="Важность">
        <option value="">Важность: все</option>
        <option value="critical">Критично</option>
        <option value="error">Ошибка</option>
        <option value="warning">Предупреждение</option>
        <option value="info">Информация</option>
      </select>
      <select id="game-filter" aria-label="Игра"__GAME_HIDDEN__><option value="">Все игры</option>__GAMES__</select>
      <select id="category-filter" aria-label="Категория"><option value="">Категория: все</option>__CATEGORIES__</select>
      <select id="chunk-filter" aria-label="Файл или чанк"__CHUNK_HIDDEN__><option value="">Все файлы</option>__CHUNKS__</select>
      <select id="analyzer-filter" aria-label="Проверка"><option value="">Проверка: все</option>__ANALYZERS__</select>
      <select id="group-mode" aria-label="Группировка">
        <option value="severity">Вид: по важности</option>
        <option value="rule">Вид: по правилу</option>
        <option value="record">Вид: по записи</option>
        <option value="analyzer">Вид: по анализатору</option>
      </select>
      <button type="button" id="next-unreviewed">Следующее непроверенное</button>
      <button type="button" id="toggle-all">Раскрыть всё</button>
      <button type="button" id="reset-filters">Сброс</button>
      <p class="filter-result" id="filter-result" aria-live="polite">Показано __TOTAL__ из __TOTAL__</p>
    </section>

    <div id="issue-sections">__SECTIONS__</div>
    <div id="grouped-view" hidden></div>
    <div class="load-more-bar" id="load-more-bar" hidden>
      <button type="button" class="util-btn" id="load-more-btn">Показать ещё 100</button>
      <button type="button" class="util-btn" id="load-all-btn">Показать все</button>
    </div>
    <p class="no-filter-results" id="no-filter-results" role="status">По выбранным фильтрам замечаний нет.</p>

    __COMPARISON_BLOCK__
    __COVERAGE_DETAILS__
    __STATS_PANEL__
    __CONTEXT_FILES__

    <footer class="footer">
      <span>Движок __ENGINE__</span>
      <span>Запуск __STARTED__</span>
      <span>Клавиши: / поиск · j/k навигация · Esc сброс</span>
      <span>Автономный отчёт (работает без интернета)</span>
    </footer>
  </main>
  <div class="toast" id="toast" role="status" aria-live="polite"></div>
  <script>
    (() => {
      const STORAGE_KEY = __STORAGE_KEY__;
      const THEME_KEY = "modqa_theme";
      const ANALYZER_LABELS = __ANALYZER_LABELS__;
      const BATCH_THRESHOLD = __BATCH_THRESHOLD__;
      const BATCH_SIZE = __BATCH_SIZE__;

      const search = document.getElementById("search-input");
      const severity = document.getElementById("severity-filter");
      const game = document.getElementById("game-filter");
      const category = document.getElementById("category-filter");
      const chunk = document.getElementById("chunk-filter");
      const analyzer = document.getElementById("analyzer-filter");
      const groupMode = document.getElementById("group-mode");
      const toggleAllBtn = document.getElementById("toggle-all");
      const reset = document.getElementById("reset-filters");
      const result = document.getElementById("filter-result");
      const empty = document.getElementById("no-filter-results");
      const sectionsWrap = document.getElementById("issue-sections");
      const groupedWrap = document.getElementById("grouped-view");
      const loadMoreBar = document.getElementById("load-more-bar");
      const loadMoreBtn = document.getElementById("load-more-btn");
      const loadAllBtn = document.getElementById("load-all-btn");
      const toast = document.getElementById("toast");
      const rows = Array.from(document.querySelectorAll(".issue-row"));
      const sections = Array.from(document.querySelectorAll(".issue-section"));
      const sevChips = Array.from(document.querySelectorAll("[data-chip-sev]"));

      let visibleLimit = rows.length > BATCH_THRESHOLD ? BATCH_SIZE : Infinity;
      let activeIdx = -1;
      let searchTimer = null;

      const showToast = (msg) => {
        toast.textContent = msg;
        toast.classList.add("show");
        setTimeout(() => toast.classList.remove("show"), 1600);
      };

      // Theme persistence (HTML-07)
      const savedTheme = localStorage.getItem(THEME_KEY);
      if (savedTheme === "dark" || savedTheme === "light") {
        document.documentElement.setAttribute("data-theme", savedTheme);
      }
      document.getElementById("theme-toggle").addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme");
        const next = cur === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", next);
        localStorage.setItem(THEME_KEY, next);
      });

      // Local review marks (HTML-06)
      let decisions = {};
      try { decisions = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}") || {}; } catch (_) { decisions = {}; }
      rows.forEach((row) => {
        const key = row.dataset.key;
        const st = decisions[key] || "open";
        row.dataset.review = st;
        const sel = row.querySelector(".review-select");
        if (sel) {
          sel.value = st;
          sel.addEventListener("change", () => {
            decisions[key] = sel.value;
            row.dataset.review = sel.value;
            try { localStorage.setItem(STORAGE_KEY, JSON.stringify(decisions)); } catch (_) {}
          });
        }
      });

      document.getElementById("export-decisions").addEventListener("click", () => {
        const payload = {
          schema_version: "1.0",
          run_id: __RUN_ID_JSON__,
          file_sha256: __FILE_SHA256__,
          file_name: __FILE_NAME_JSON__,
          exported_at: new Date().toISOString(),
          decisions,
        };
        const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "modqa_decisions.json";
        a.click();
        URL.revokeObjectURL(url);
        showToast("Решения выгружены в JSON");
      });

      const importBtn = document.getElementById("import-decisions-btn");
      const importInput = document.getElementById("import-decisions-file");
      if (importBtn && importInput) {
        importBtn.addEventListener("click", () => importInput.click());
        importInput.addEventListener("change", () => {
          const file = importInput.files && importInput.files[0];
          if (!file) return;
          const reader = new FileReader();
          reader.onload = () => {
            try {
              const data = JSON.parse(String(reader.result || ""));
              if (!data || typeof data !== "object" || typeof data.decisions !== "object") {
                showToast("Ошибка: некорректный JSON решений");
                return;
              }
              if (data.file_sha256 && data.file_sha256 !== __FILE_SHA256__) {
                showToast("Отклонено: файл решений относится к другому снимку");
                return;
              }
              const knownIds = new Set(rows.map((r) => r.dataset.issueId).filter(Boolean));
              let accepted = 0, conflicts = 0, unknown = 0;
              Object.entries(data.decisions).forEach(([id, val]) => {
                if (!knownIds.has(id)) { unknown += 1; return; }
                if (decisions[id] && decisions[id] !== val) { conflicts += 1; return; }
                decisions[id] = val;
                accepted += 1;
              });
              saveDecisions();
              rows.forEach((row) => {
                const id = row.dataset.issueId;
                const sel = row.querySelector(".review-select");
                if (sel && decisions[id]) {
                  sel.value = decisions[id];
                  row.dataset.review = decisions[id];
                }
              });
              showToast(`Импорт: принято ${accepted}, конфликтов ${conflicts}, неизвестных ${unknown}`);
            } catch (_e) {
              showToast("Ошибка: не удалось разобрать JSON");
            } finally {
              importInput.value = "";
            }
          };
          reader.readAsText(file, "utf-8");
        });
      }

      // Copy buttons with file:// fallback
      document.addEventListener("click", (ev) => {
        const btn = ev.target.closest(".copy-btn");
        if (!btn) return;
        const text = btn.dataset.copy || "";
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(() => showToast("Скопировано")).catch(() => fallbackCopy(text));
        } else {
          fallbackCopy(text);
        }
      });
      const fallbackCopy = (text) => {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand("copy"); showToast("Скопировано"); } catch (_) { showToast("Не удалось скопировать"); }
        document.body.removeChild(ta);
      };

      const renderGrouped = (matchedRows) => {
        const mode = groupMode.value;
        while (groupedWrap.firstChild) groupedWrap.removeChild(groupedWrap.firstChild);
        if (mode === "severity") {
          sectionsWrap.hidden = false;
          groupedWrap.hidden = true;
          return;
        }
        sectionsWrap.hidden = true;
        groupedWrap.hidden = false;
        const groups = new Map();
        matchedRows.forEach((row) => {
          let k = "";
          let label = "";
          if (mode === "rule") { k = row.dataset.rule; label = `${row.dataset.ruleLabel} (${k})`; }
          else if (mode === "record") { k = row.dataset.record; label = k; }
          else if (mode === "analyzer") { k = row.dataset.analyzer; label = ANALYZER_LABELS[k] || k; }
          if (!groups.has(k)) groups.set(k, { label, items: [] });
          groups.get(k).items.push(row);
        });
        Array.from(groups.values())
          .sort((a, b) => b.items.length - a.items.length)
          .forEach((grp) => {
            const box = document.createElement("details");
            box.className = "group-wrap";
            box.open = grp.items.length <= 5;
            const sum = document.createElement("summary");
            sum.className = "group-header";
            const nameSpan = document.createElement("span");
            nameSpan.textContent = grp.label;
            const cntSpan = document.createElement("span");
            cntSpan.className = "section-count";
            cntSpan.textContent = String(grp.items.length);
            sum.appendChild(nameSpan);
            sum.appendChild(cntSpan);
            box.appendChild(sum);
            const list = document.createElement("div");
            list.className = "issue-list";
            grp.items.forEach((origRow) => {
              const clone = origRow.cloneNode(true);
              clone.hidden = false;
              const origSel = origRow.querySelector(".review-select");
              const cloneSel = clone.querySelector(".review-select");
              if (origSel && cloneSel) {
                cloneSel.value = origSel.value;
                cloneSel.addEventListener("change", () => {
                  origSel.value = cloneSel.value;
                  origSel.dispatchEvent(new Event("change"));
                  clone.dataset.review = origRow.dataset.review || "";
                });
              }
              list.appendChild(clone);
            });
            box.appendChild(list);
            groupedWrap.appendChild(box);
          });
      };

      const update = () => {
        const q = (search.value || "").trim().toLowerCase();
        const matched = [];
        let shown = 0;
        rows.forEach((row) => {
          const ok = (!severity.value || row.dataset.severity === severity.value)
            && (!game.value || row.dataset.game === game.value)
            && (!category.value || row.dataset.category === category.value)
            && (!chunk.value || row.dataset.chunk === chunk.value)
            && (!analyzer.value || row.dataset.analyzer === analyzer.value)
            && (!q || (row.dataset.search || "").includes(q));
          if (ok) {
            matched.push(row);
            if (groupMode.value === "severity" && shown < visibleLimit) {
              row.hidden = false;
              shown += 1;
            } else {
              row.hidden = groupMode.value === "severity";
            }
          } else {
            row.hidden = true;
          }
        });

        sevChips.forEach((chip) => {
          chip.setAttribute("aria-pressed", chip.dataset.chipSev === severity.value ? "true" : "false");
        });

        if (groupMode.value === "severity") {
          sections.forEach((section) => {
            const sRows = Array.from(section.querySelectorAll(".issue-row"));
            if (sRows.length) section.hidden = !sRows.some((r) => !r.hidden);
          });
          sectionsWrap.hidden = false;
          groupedWrap.hidden = true;
          loadMoreBar.hidden = !(matched.length > visibleLimit);
        } else {
          renderGrouped(matched);
          loadMoreBar.hidden = true;
        }

        result.textContent = `Показано ${matched.length} из ${rows.length}`;
        empty.classList.toggle("visible", rows.length > 0 && matched.length === 0);
      };

      sevChips.forEach((chip) => {
        chip.addEventListener("click", () => {
          severity.value = severity.value === chip.dataset.chipSev ? "" : chip.dataset.chipSev;
          update();
        });
      });

      search.addEventListener("input", () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(update, 120);
      });
      severity.addEventListener("change", update);
      game.addEventListener("change", update);
      category.addEventListener("change", update);
      chunk.addEventListener("change", update);
      analyzer.addEventListener("change", update);
      groupMode.addEventListener("change", update);

      loadMoreBtn.addEventListener("click", () => { visibleLimit += BATCH_SIZE; update(); });
      loadAllBtn.addEventListener("click", () => { visibleLimit = Infinity; update(); });

      let allOpen = false;
      toggleAllBtn.addEventListener("click", () => {
        allOpen = !allOpen;
        document.querySelectorAll(".issue-row").forEach((r) => { if (!r.hidden) r.open = allOpen; });
        toggleAllBtn.textContent = allOpen ? "Свернуть всё" : "Раскрыть всё";
      });

      reset.addEventListener("click", () => {
        search.value = "";
        severity.value = "";
        game.value = "";
        category.value = "";
        chunk.value = "";
        analyzer.value = "";
        groupMode.value = "severity";
        visibleLimit = rows.length > BATCH_THRESHOLD ? BATCH_SIZE : Infinity;
        update();
      });

      // Keyboard navigation (HTML-06)
      document.addEventListener("keydown", (ev) => {
        const tag = (ev.target && ev.target.tagName) || "";
        if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") {
          if (ev.key === "Escape") { ev.target.blur(); }
          return;
        }
        if (ev.key === "/") { ev.preventDefault(); search.focus(); return; }
        if (ev.key === "Escape") { reset.click(); return; }
        if (ev.key === "j" || ev.key === "k") {
          const vis = rows.filter((r) => !r.hidden);
          if (!vis.length) return;
          vis.forEach((r) => r.classList.remove("is-active"));
          activeIdx = ev.key === "j" ? Math.min(vis.length - 1, activeIdx + 1) : Math.max(0, activeIdx - 1);
          const cur = vis[activeIdx];
          cur.classList.add("is-active");
          cur.scrollIntoView({ block: "nearest" });
        }
      });

      const nextUnrevBtn = document.getElementById("next-unreviewed");
      if (nextUnrevBtn) {
        nextUnrevBtn.addEventListener("click", () => {
          const target = rows.find((r) => !r.hidden && (!r.dataset.review || r.dataset.review === ""));
          if (target) {
            target.open = true;
            target.scrollIntoView({ behavior: "smooth", block: "center" });
          } else {
            showToast("Непроверенных замечаний в текущей выборке нет");
          }
        });
      }

      update();
    })();
  </script>
</body>
</html>
"""
    values = {
        "__FILE_NAME__": file_name,
        "__FILE_NAME_JSON__": _safe_json_for_script(Path(result.file_path).name),
        "__FILE_SHA256__": _safe_json_for_script(result.file_sha256),
        "__RUN_ID_JSON__": _safe_json_for_script(result.run_id),
        "__STATUS__": escape(status),
        "__INCOMPLETE__": "true" if incomplete else "false",
        "__STATUS_LABEL__": escape(status_label),
        "__PROFILE__": escape(_PROFILE_LABELS.get(result.profile_id, result.profile_id)),
        "__CHECKED__": str(result.summary.records_checked),
        "__RECORDS__": str(result.document.record_count),
        "__SCORE_SUMMARY__": (
            f"критичных {result.summary.by_severity.get('critical', 0)}, "
            f"ошибок {result.summary.by_severity.get('error', 0)}, "
            f"предупр. {result.summary.by_severity.get('warning', 0)}, "
            f"инфо {result.summary.by_severity.get('info', 0)}"
        ),
        "__DURATION__": f"{result.duration_seconds:.1f}",
        "__TOTAL__": str(len(issues)),
        "__COUNTS__": count_strip,
        "__CTX_BADGE__": ctx_count_badge,
        "__COVERAGE_BANNER__": coverage_banner,
        "__COVERAGE_DETAILS__": coverage_details,
        "__COMPARISON_BLOCK__": comparison_block,
        "__STATS_PANEL__": stats_panel,
        "__ANALYZERS__": analyzer_options,
        "__GAMES__": game_options,
        "__CATEGORIES__": category_options,
        "__CHUNKS__": chunk_options,
        "__GAME_HIDDEN__": game_hidden,
        "__CHUNK_HIDDEN__": chunk_hidden,
        "__SECTIONS__": sections,
        "__CONTEXT_FILES__": context_files,
        "__ENGINE__": escape(result.engine_version),
        "__STARTED__": escape(result.started_at),
        "__STORAGE_KEY__": storage_key,
        "__ANALYZER_LABELS__": analyzer_labels_js,
        "__BATCH_THRESHOLD__": str(_PAGE_BATCH_THRESHOLD),
        "__BATCH_SIZE__": str(_PAGE_BATCH_SIZE),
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
