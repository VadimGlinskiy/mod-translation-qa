# Экспорт решений вычитки в переводчики (`decisions_export` v1.0)

Контракт для безопасного обратного импорта решений QA (`.qa_decisions.json`) в 6 переводчиков без прямой записи в чужие каталоги `work/`.

## Формат JSON

```json
{
  "schema_version": "1.0",
  "exported_at": "2026-12-29T19:00:00+00:00",
  "mod_scope": "MyMod_ru",
  "profile_id": "skyrim",
  "file_sha256": "<sha256 текущего XML>",
  "decisions": [
    {
      "mod_scope": "MyMod_ru",
      "record_uid": "INFO:00000001:Line:NAM1:0",
      "rule_id": "bdd_lore_term_mismatch",
      "rule_version": "1",
      "translation_sha256": "<sha256 перевода>",
      "verdict": "false_positive",
      "reason": "rejected_in_desktop",
      "scope": "record",
      "updated_at": "2026-12-29T18:55:00+00:00"
    }
  ]
}
```

## Правила импорта переводчиком
1. Сверить `profile_id` и `mod_scope`.
2. Для `scope = "record"` применять решение только если совпадает `translation_sha256` (или явно подтверждено пользователем).
3. Решения не перезаписывают канон `bdd.sqlite` и не удаляют существующие утверждённые записи глоссария без подтверждения.
