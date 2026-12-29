# DESK-01 · Общие сервисы движка ModQA

Документ фиксирует карту вызовов (`DESK-01.01`), матрицу паритета (`DESK-01.02`), правила решений (`DESK-01.06`), матрицу совместимости (`DESK-01.08`) и эталонные прогоны (`DESK-01.09`) перед переходом к `modqa worker --stdio` (`DESK-04`).

## 1. Карта вызовов и владельцы (`DESK-01.01`)

| Этап | Адаптеры (CLI / HTTP / Tauri worker) | Общий сервис / владелец |
|---|---|---|
| Открытие XML, `project_id`, `file_sha256` | `cli.py`, `server.py`, будущий `worker` | `services.ProjectService.open_project()` |
| Проверка устаревшего снимка | `server.py:/api/status`, будущий `worker` | `services.ProjectService.check_version()` |
| Возобновление и состояние UI (`view_mode`, `rule_filter`, `auto_next`, `last_record_id`) | `server.py:/api/state`, будущий `worker` | `services.ProjectService.resume_project()` / `save_review_state()` |
| Закрытие проекта | будущий `worker` | `services.ProjectService.close_project()` |
| Анализ (полный / одиночная запись) | `cli.py:check`, `services.EditingService.recheck_record()` | `core.engine.QAEngine` |
| Чтение одной записи | `server.py:/api/record` | `services.EditingService.get_record()` |
| Одиночная правка с проверкой `expected_text` и `SHA-256` | `server.py:/api/apply` | `services.EditingService.apply_single_edit()` → `parsers.eet_writer.EetWriter` |
| Безопасная массовая замена (пропуск `SCPT`/`SCTX`/`SCDA`, `preview_sha256`) | `server.py:/api/bulk-replace` | `services.EditingService.preview_or_apply_bulk_replace()` → `services.safety` |
| Безопасный откат конкретной операции (`op_id`) | `server.py:/api/rollback` | `services.EditingService.undo_operation()` |
| Сохранение решений (`false_positive` / `record` / `project`) | `server.py:/api/reject` | `services.EditingService.record_decision()` → `storage.decisions.DecisionStore` |
| Подавление отклонённых замечаний в отчёте | `cli.py:check` | `services.EditingService.filter_suppressed_issues()` |
| Автономный экспорт (HTML / JSON) | `cli.py:check` | `reports.html_report`, `reports.json_report` |
| Валидируемый агентский патч | `cli.py:agent apply-patch` | `agent_api.apply_agent_patch()` + общие гарды `services.safety` |

## 2. Матрица паритета HTML / `modqa serve` → Desktop (`DESK-01.02`)

| Функция HTML / `modqa serve` | Экран Desktop (Rust + Tauri 2) | Метод движка / сервиса | Тест / статус |
|---|---|---|---|
| Компактная шапка, счётчики, прогресс | Основная панель `DESK-09` | `ProjectService.snapshot_meta()` | `test_services_desk01.py` |
| Поиск, фильтр по правилу/важности, пагинация `/api/issues` | Виртуализированная таблица `DESK-09` | `DESK-04: issues.list` | `test_serve.py` |
| Редактор перевода + `/api/apply` | Редактор `DESK-10` | `EditingService.apply_single_edit()` | `test_services_desk01.py` |
| Повторная проверка записи после сохранения | Индикатор статуса `DESK-10.10` | `EditingService.recheck_record()` | `test_serve.py` |
| Откат конкретной операции (`op_id` / `Ctrl+Z`) | История и отмена `DESK-03` / `DESK-18` | `EditingService.undo_operation()` | `test_services_desk01.py` |
| Отклонить (`record` / `project`) | Решения вычитки `DESK-11` | `EditingService.record_decision()` + `filter_suppressed_issues()` | `test_services_desk01.py` |
| Безопасная массовая замена (с предпросмотром и пропуском скриптов) | Массовые операции `DESK-14` | `EditingService.preview_or_apply_bulk_replace()` | `test_services_desk01.py` |
| Баннер устаревшего отчёта (`file_sha256`) | Внешние изменения `DESK-15` | `ProjectService.check_version()` | `test_services_desk01.py` |
| Сохранение режима/фильтра/позиции | Возобновление сессии `DESK-03` | `ProjectService.load_review_state()` / `save_review_state()` | `test_services_desk01.py` |
| Пробел: потоковый анализ и отмена | `DESK-04` / `DESK-05` | Пока только пакетный `QAEngine.check_file()` | В плане `DESK-04/05` |
| Пробел: предпросмотр `BOOK.DESC` и контекст диалогов | `DESK-12` | Есть `QAEngine.get_record_context()`, нет UI | В плане `DESK-12` |

## 3. Локальные пометки HTML vs решения проекта (`DESK-01.06`)

- **Локальные пометки статического HTML** (`localStorage` в браузере): не привязаны к файловой системе, не видны CLI/агенту, сбрасываются при смене браузера или пути к файлу. Подходят только для разового просмотра автономного отчёта.
- **Решения проекта (`.qa_decisions.json`)**: единый JSON-формат `DecisionStore`, привязан к `mod_scope` (`xml.stem`), `record_uid`, `rule_id`, `translation_sha256`, `scope` (`record` / `project`). Читается и `cli.py:check`, и `EditingService.filter_suppressed_issues()`, и `modqa serve`, и будущим `worker`.
- **Состояние обзора (`.qa_review_state.json`)**: хранит только UI-позицию (`view_mode`, `rule_filter`, `auto_next`, `last_record_id`, `updated_at`), не влияет на набор дефектов.

## 4. Совместимость и версионирование (`DESK-01.08`)

Новые модели в `services/models.py` (`ProjectState`, `RunSnapshotMeta`, `EditOperation`) несут поле `schema_version = "1.0"`.

| Формат | Совместимость |
|---|---|
| EET/XML (6 игр) | Читается/пишется без переформатирования через `EetParser` / `EetWriter` с сохранением кодировки (`UTF-8` / `cp1251`), BOM и неизменённых байтов. |
| JSON-отчёт (`modqa check -r json`) | Прежний контракт сохранён; `file_sha256` используется для проверки актуальности (`ProjectService.check_version()`). |
| SQLite (история / кэш) | Миграции `storage/migrations/001–003` сохранены без изменений. |
| `.qa_decisions.json` | Старые записи без `scope` / `scope_key` / `original_sha256` читаются как `scope="record"` (`DecisionStore.from_dict()`). |
| `.qa_review_state.json` | Опциональный файл; повреждённый или отсутствующий JSON безопасно интерпретируется как `{}`. |

## 5. Эталонные прогоны (`DESK-01.09`)

- До переноса логики в `services/`:
  - `pytest tests/test_serve.py tests/test_script_code_integrity_qa.py -q` → `3 passed` (exit `0`).
- После переноса логики в `services/` (одинаковое поведение без HTTP):
  - `pytest tests/test_serve.py tests/test_script_code_integrity_qa.py tests/test_services_desk01.py -q`.
