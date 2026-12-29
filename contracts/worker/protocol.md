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
- **Проект:** `project.open`, `project.resume`, `project.close`
- **Проверка:** `check.start`, `check.cancel`, `check.pause`, `check.resume`
- **Замечания:** `issues.list`, `issues.get`
- **Записи:** `record.get`, `record.recheck`
- **Правки и история:** `patch.apply`, `patch.bulk_replace`, `history.list`, `history.undo`
- **Решения и экспорт:** `decision.save`, `report.export`

Неизвестные методы всегда отклоняются с кодом `method_not_found`.
