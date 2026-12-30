# ModQA Worker Protocol (`modqa worker --stdio`)

- **Транспорт:** `stdin` / `stdout` (JSON Lines, UTF-8, `\n`), **без открытия сетевых портов**.
- **Диагностика:** только `stderr`, без полных пользовательских текстов.
- **Версия протокола:** `"1.0"`.
- **Лимит размера строки:** `8 MiB` (`MAX_LINE_BYTES = 8_388_608`).

## Формат сообщений

Запрос (client → worker):
```json
{"request_id": "req_1", "method": "engine.info", "params": {"protocol_version": "1.0"}}
```

Ответ (worker → client):
```json
{"request_id": "req_1", "ok": true, "result": {"protocol_version": "1.0", "engine_version": "0.1.0"}}
```

Ошибка:
```json
{"request_id": "req_1", "ok": false, "error": {"code": "bad_request", "message": "..."}}
```

Событие (worker → client):
```json
{"event": "check.progress", "run_id": "run_abc", "data": {"phase": "analyzing", "processed": 100, "total": 500}}
```

## Коды ошибок

`bad_request`, `method_not_found`, `not_found`, `conflict`, `forbidden`, `protocol_mismatch`, `payload_too_large`, `internal_error`.

## Зарегистрированные методы

- **Движок:** `engine.info`, `engine.health`, `profiles.list`, `analyzers.list`
- **Проект:** `project.inspect`, `project.open`, `project.resume`, `project.close`, `project.check_version`, `project.sync_external`
- **Проверка:** `check.start`, `check.cancel`, `check.pause`, `check.resume`
- **Замечания:** `issues.list`, `issues.get`
- **Записи:** `record.get`, `record.recheck`
- **Правки и история:** `patch.apply`, `patch.bulk_replace`, `history.list`, `history.undo`
- **Решения и отчёты:** `decision.save`, `decisions.export`, `report.export`, `report.import_json`, `release.preflight`

Неизвестные методы всегда отклоняются с кодом `method_not_found`.

`issues.list` принимает необязательный `issue_id`. При его наличии Worker применяет точное сравнение с сохранённым `issue_id` и совместимым ID `qai_...` до пагинации и группировки. Строка замечания содержит `issue_id`, `analyzer` и вычисляемый `agent_issue_id`. Импорт старого JSON без исходных ID сообщает количество таких строк в `result.issue_ids_missing`.

## Импорт отчёта и готовность к выпуску

`report.import_json` сверяет `file_sha256` отчёта с фактическим открытым XML. При отсутствующем или несовпадающем хеше Worker возвращает `conflict` и не загружает замечания. Старый или неполный отчёт с совпадающим хешем можно импортировать для просмотра. В ответе `result.validation_errors` перечисляет ограничения схемы.

`release.preflight` использует одну оценку для импортированного отчёта и результата `check.start`. `ready` может быть `true` только при совпадающем профиле и хеше, завершённом охвате, подтверждённом запуске каждого обязательного анализатора, отсутствии блокирующих замечаний и доступном состоянии черновиков. Для пустой области возвращается статус `no_records`. Неподтверждённое покрытие возвращает `unverified` или `partial`.

Ответ `release.preflight` содержит `validation_errors` с кодами причин, `validation_messages` с пояснениями, `missing_mandatory_analyzers`, `optional_limitations`, `drafts_available`, `records_total` и `records_checked`. `records_total` — число записей открытого XML в области проверки, `records_checked` — число подтверждённо проверенных записей. Ограничение необязательного анализатора показывается отдельно как `ready_with_warnings`, если остальные условия выполнены.
