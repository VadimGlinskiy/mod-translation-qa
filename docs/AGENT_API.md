# Интерфейс `modqa agent`

Команды возвращают структурированный JSON. Сводка и проблема идут в stdout. Ошибки и отклонённые патчи идут в stderr с JSON-объектом; код завершения `0` означает успех, `2` — устаревшие данные или отклонённое изменение, `1` — ошибка запуска проверки.

## Цикл проверки

```powershell
modqa check "D:\path\to\mod.xml" --profile morrowind --report json --quiet
modqa agent summary "D:\path\to\mod.xml" --profile morrowind
modqa agent issue "D:\path\to\mod.xml" --issue-id qai_... --with-context --profile morrowind
modqa agent apply-patch "D:\path\to\mod.xml" --patch "patch.json" --profile morrowind --recheck
modqa agent summary "D:\path\to\mod.xml" --profile morrowind
```

Для проекта вместо XML указывайте каталог. При нескольких файлах ID дополнительно различает полный путь и хеш конкретного XML. После любого изменения файла старый ID и patch считаются устаревшими.

## Формат патча

```json
{
  "schema_version": "1.0",
  "file_path": "D:\\mods\\translated.xml",
  "file_sha256": "64 lowercase hexadecimal characters",
  "changes": [
    {
      "record_ordinal": 0,
      "record_id": "INFO:0001:dialogue:NAME:-1",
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

- `file_sha256` — SHA-256 исходных байтов XML.
- `record_ordinal` — нулевой порядковый номер записи в XML; вместе с `record_id` защищает от подмены целевой записи.
- `translation_sha256` — SHA-256 текущего текста перевода после кодирования в UTF-8.
- `start` и `end` — нулевые индексы Python Unicode символов в полном текущем переводе. `before` должен точно совпасть с выделенным диапазоном. Вставка имеет `start == end` и пустое `before`.
- Диапазоны одной записи не должны пересекаться. Для нескольких изменений передавайте исходные координаты одной и той же исходной строки, а не пересчитывайте их после каждой замены.

Команда проверяет структуру JSON, путь и хеши, ID записи, точность диапазонов, теги и плейсхолдеры, запрещённые символы, кодировку профиля и корректность XML-текста. Затем запускает технический, морфологический и терминологический анализаторы на временной копии. При успехе сохраняет патч с резервной копией и журналом и перепроверяет изменённые записи после записи. Если проверка после записи не проходит, пытается откатить эту запись.

При `status: applied` результат содержит `backup_path`, `journal_path`, новый хеш и статус повторной проверки. При отказе код возврата равен `2`; не повторяйте применение без обновлённого контекста и нового патча.
