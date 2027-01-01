# Интерфейс `modqa agent`

Команды возвращают структурированный JSON. Сводка и детали замечания идут в stdout. Ошибки и отклонённые патчи идут в stderr с JSON-объектом; код завершения `0` — успех, `2` — устаревшие данные или отклонённое изменение, `1` — ошибка запуска проверки.

## Сводка, пагинация и кэширование прогона

```powershell
# 1. Запустить проверку один раз — снимок сохраняется по run_id
modqa agent summary "D:\Mods\MyMod.ru.xml" --profile oblivion --limit 50 --offset 0

# 2. Читать следующие страницы и подробности БЕЗ повторного запуска анализаторов
modqa agent summary "D:\Mods\MyMod.ru.xml" --run-id <RUN_ID> --limit 50 --offset 50
modqa agent issue "D:\Mods\MyMod.ru.xml" --issue-id qai_... --run-id <RUN_ID> --with-context --profile oblivion
```

- По умолчанию `agent summary` и `check` проверяют полноту и пустые/теговые переводы до фильтра `only_translated`, не передавая пустые строки в языковые сервисы.
- Сводка возвращает `run_id`, `coverage` (охват по файлам и анализаторам, `complete_check`, `limitations`), `issue_count`, `unique_defect_count`, `defect_groups` (сгруппированные сигналы одного дефекта) и `page` (`offset`, `limit`, `returned`, `next_offset`).
- При передаче `--run-id` (и опционального `--cache-dir`) анализаторы не перезапускаются. Если XML на диске изменился после сохранения снимка, в ответе выставляется `"historical": true` и предупреждение `stale_warning` — патчить по устаревшему снимку нельзя.
- Если в `record.translation` вернулось поле `truncated: true`, запросите полный текст через `--max-context-chars` (до 100 000). Не вычисляйте смещения по усечённому тексту.

## Исправление самостоятельного XML

Команда изменяет только самостоятельный XML по явному патчу. Карта `idx → текст` от `fix --export-patch` для этой команды не подходит.

```powershell
modqa agent apply-patch "D:\Mods\MyMod.ru.xml" --patch "patch.json" --profile oblivion --recheck
```

## Формат патча

```json
{
  "schema_version": "1.0",
  "file_path": "D:\\mods\\translated.xml",
  "file_sha256": "64 lowercase hexadecimal characters",
  "changes": [
    {
      "record_ordinal": 0,
      "record_id": "INFO:0001:dialogue:NAM1:0",
      "translation_sha256": "64 lowercase hexadecimal characters",
      "edits": [
        {
          "start": 6,
          "end": 6,
          "before": "",
          "after": " %Name%"
        }
      ]
    }
  ]
}
```

- `file_sha256` — SHA-256 байтов XML.
- `record_ordinal` — порядковый номер записи в XML (вместе с `record_id` защищает от подмены при дублирующихся ID).
- `translation_sha256` — SHA-256 текущего текста перевода в UTF-8.
- `start` и `end` — нулевые индексы символов Python в полном текущем переводе (`before` должен точно совпадать; вставка имеет `start == end` и `before: ""`). Диапазоны внутри одной записи не должны пересекаться.

Перед записью команда проверяет хеши, ID, точность диапазонов, теги, вложенность, порядок позиционных плейсхолдеров (`%s`/`%d`), отсутствие остаточных позиционных маркеров, глифы, кодировку и валидность XML, прогоняет проверку на временной копии, сохраняет резервную копию и журнал и перепроверяет изменённые записи. При ошибке после записи откатывает правку.
