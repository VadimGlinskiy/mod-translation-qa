# Оценка качества и производительности `mod-translation-qa` (QA-D06)

Последнее обновление: **2026-12-28**.

## 1. Производительность и шум на реальных модах всех 6 игр (`language_tool=False`)

Все 6 профилей отработали без падений (`ok=9/11`, отключены только LT-зависимые `grammar`/`spelling`).

| Игра | Мод (`work/` / `ESP/`) | Размер | Проверено записей | Было замечаний | Стало замечаний | Примечание |
|---|---|---:|---:|---:|---:|---|
| `oblivion` | `Big Business_CEC8BC70_ru.xml` | 0,09 МБ | 142 | 7 | **1** | Убраны `DUMMY CELL`, идиомы, баг `не хватает`/`ничего` |
| `oblivion` | `The Last Thundercat_EFC39925_ru.xml` | 0,06 МБ | 100 | 3 | **1** | Убран `Dummy cell` |
| `oblivion` | `Guards_84C20E98_ru.xml` | 0,68 МБ | 874 | 92 | **84** | — |
| `oblivion` | `TRKSaturaliaNewLifeHome_75B9961_ru.xml` | 0,32 МБ | 456 | 64 | **62** | — |
| `vegas` | `MojaveArchive_222B00D4_ru.xml` | 0,48 МБ | 815 | 31 | **16** | `adjective_noun_agreement`: **`16 → 1`** (`|`, `^` барьеры) |
| `fallout3` | `ab_v4\B_with_skill.xml` | 4,81 МБ | 9 749 | 876 | **841** | `4 260` повторных вызовов устранено мемоизацией (`11,28 с`) |
| `morrowind` | `ab_v2\B_with_skill.xml` | 3,24 МБ | 4 026 | 783 | **517** | `missing_approved_term`: **`401 → 163`** (`-59%`) |
| `skyrim` | `ab_v2\B_with_skill.xml` | 1,30 МБ | 2 624 | 158 | **150** | — |
| `fallout4` | `LondonWorldSpace_ru.xml` | 42,20 МБ | 31 513 | — | `placeholder_mismatch`: **`303 → 21`** | Частичный `--only entity`; `untranslated_status_zero: 68 539` |

## 2. Офлайн-проверка `dist/modqa/modqa.exe` (урезанный `PATH`)

- `version` → `rc=0` (`0.1.0`)
- `profile list` → `rc=0` (все 6 игр)
- `check --no-language-tool` (501 уникальная строка) → `rc=2`, `6 800,9 мс`, JSON `6 446 Б`, HTML `23 804 Б`, найдена ошибка `%s`
- Встроенный `runtime/java` + `runtime/languagetool` (3 строки, чистый `PATH`) → `rc=2`, `14 291,2 мс`, `complete_check: true`, `4` замечания (`technical`, `spelling`, `grammar`, `style`), после выхода Java не остаётся
- Отсутствие Java (`JAVA_HOME=C:\no_java`) → чистый фолбэк за `624,8 мс` (`status='unavailable'`)

## 3. Независимые метрики Precision / Recall / FPR

Слепой пакет для второго проверяющего человека подготовлен в `qa_workspace/qa_a11_holdout_kit/` (**412 строк** по 7 реальным модам всех 6 игр, `seed=20261228`, `scripts/build_holdout_labeling_kit.py`). До заполнения `reviewer_1_label` / `reviewer_2_label` людьми **корпусные Precision/Recall/FPR считаются не подтверждёнными**.
