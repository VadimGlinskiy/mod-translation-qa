# Этап 10: приёмка качества и статус метрик

Документ фиксирует результаты этапов **10.1–10.3** на профиле `oblivion` (`mod_translation_qa 0.1.0`, `seed = stage10_v1`).

## Опубликованные артефакты

- **Протокол оценки:** [EVALUATION_PROTOCOL.md](EVALUATION_PROTOCOL.md)
- **Скрипт расчёта метрик и экспорта:** [compute_stage10_3_metrics.py](../scripts/compute_stage10_3_metrics.py)
- **Матрица метрик (JSON-агрегаты и Markdown):** [STAGE10_3_METRICS_MATRIX.md](STAGE10_3_METRICS_MATRIX.md)
- **Обезличенная разметка без текста корпусов (1 244 строки):**
  - [stage10_3_labels_sanitized.json](../tests/regression/stage10_3_labels_sanitized.json)
  - [stage10_3_labels_sanitized.csv](../tests/regression/stage10_3_labels_sanitized.csv)
- **Размеченные положительные и контрастные фикстуры (26 кейсов):** [stage10_2_positive_fixtures.json](../tests/regression/stage10_2_positive_fixtures.json)

## Зафиксированные пороги приёмки (до разметки)

Пороги применяются к **границам 95% доверительного интервала Вилсона**:
- **Структурные правила:** нижняя граница `Precision ≥ 99%`, нижняя граница `Recall ≥ 99%`, верхняя граница `FPR ≤ 1%`; блокирующая серьёзность `error` допустима.
- **Эвристики непереведённого текста и смысла:** нижняя граница `Precision ≥ 90%`, верхняя граница `FPR ≤ 1%`; только неблокирующая серьёзность (`warning` / `info`).
- **Языковые и стилевые (`language_style`):** неблокирующий информационный режим.

## Что измерено

| Набор | Режим | Замечаний / уникальных дефектов | Контрольная выборка (без замечаний) |
|---|---|---:|---:|
| `ShroudOverStalrousManor` (`shroud`) | `technical` | 3 / 3 | 300 записей (36 страт), 0 пропусков |
| `OrdenDesDrachen_fresh` (`orden`) | `technical` | 136 / 136 | 300 записей (47 страт), 1 пропуск (`ODDBuch2920C`, `book_dropcap_mismatch`) |
| `TRKSaturaliaNewLifeHome` (`saturalia`) | полный самостоятельный прогон | 86 / 86 | 300 записей (23 страты), 0 пропусков |
| `The Last Thundercat` (`thundercat`) | полный самостоятельный прогон | 3 / 3 | 116 записей (100% пула, 26 страт), 0 пропусков |
| Искусственные/граничные фикстуры | `technical` + `semantic` | 26 кейсов (TP=13, FP=0, FN=1, TN=12) | отдельно от реальных корпусов |

- **Отдельные предупреждения vs уникальные дефекты** посчитаны раздельно без выдуманного `TN` (см. раздел 2 в [STAGE10_3_METRICS_MATRIX.md](STAGE10_3_METRICS_MATRIX.md)).
- **Исторические 340 замечаний** коммита `02aaf70` сохранены отдельно как невоспроизводимое историческое наблюдение (`historical_340_observation.json`).

## Решения по правилам (Oblivion)

На текущих регрессионных данных **ни одно проверенное правило пока не достигает строгой нижней границы 95% ДИ ≥ 99% / ≥ 90%** без дополнительных данных либо доработки:

- **Не принято — шум / не достигает порога (требуется доработка или перевод в информационный режим):**
  - `technical.placeholder_mismatch`: ложные срабатывания на `Demonic2/3/4` (`shroud`, 0/3) и нечувствительность к регистру `Gold001` в скриптах (`orden`, 1/4).
  - `technical.tag_mismatch`: ложные срабатывания на допустимых книжных заменах/вёрстке (`orden`, 1/12).
  - `technical.line_break_mismatch`: ложные срабатывания на переносах строк в `BOOK.DESC` и завершающем `\n` в `SCTX` (`orden`, 0/7).
  - `technical.book_dropcap_mismatch`: реальный пропуск `FN` в `orden` (`ODDBuch2920C`, пробел после `>`), малая выборка `BOOK.DESC`.
  - `technical.copied_original` (`orden`, Precision 56.8%) и `technical.untranslated_fragment` (`orden`, Precision 0.0%): основной шум — вымышленные языки и допустимые сокращения (`P.S.`).
  - `semantic.negation_added` (FPR 7.7%), `semantic.negation_lost` (FPR 4.1%), `semantic.possible_omission` (FPR 2.1% на `saturalia`): превышают порог FPR ≤ 1%, должны оставаться неблокирующими подсказками.
- **Информационный режим (неблокирующие рекомендации):**
  - `technical.space_before_punctuation`, `spelling.lt_spelling`, `grammar.lt_doublene`, `grammar.lt_opredelenia`, `grammar.lt_uppercase_sentence_start`, `grammar.lt_vvodnoe_slovo`, `grammar.lt_many_pnn`.

## По каким данным информации недостаточно

- **Независимая отложенная выборка (holdout):** отсутствует. Все 4 корпуса Oblivion относятся к регрессионному набору; требуется минимум один ранее не просмотренный мод.
- **Второй проверяющий-человек:** отсутствует. Спорные смысловые и смешанные случаи (`4` в `orden`, `9` в `saturalia`) оставлены со статусом `неясно`; черновые оценки языковых и смысловых правил помечены как `ai_single_reviewer_draft` и не считаются эталоном человека.
- **Объём выборок по редким правилам:** для большинства структурных правил `TP + FP` и `TN` недостаточны, чтобы сузить 95% ДИ Вилсона ниже/выше порогов 99% и 1%.
- **Другие игры и профили:** корпусная точность для `morrowind`, `skyrim`, `fallout3`, `vegas`, `fallout4` на данном этапе не измерялась (не переносить выводы с Oblivion).
- **Чистая Windows без сети:** отдельная проверка `dist/modqa/` на чистой машине без Python/`uv`/Java и при полностью отключённой сети остаётся открытой в этапе 10.6.

## Этап 10.6: офлайн-приёмка сборки, регрессия и замеры на уникальных строках

### 1. Замеры на корпусе с уникальными строками (`scripts/benchmark_synthetic.py --unique`)

| Режим | Уникальных записей | Время | Записей/с | Пик памяти Python | Память Java |
|---|---:|---:|---:|---:|---|
| Lightweight (6 локальных анализаторов, `workers=1`) | 5 000 | 6,39 с | 782,3 | 52,3 МБ | 0 МБ (не запускается) |
| Full (все 11 анализаторов + LT 6.8 + Hunspell, `workers=1`) | 100 | 35,38 с (с холодным стартом LT) | 2,8 | 374,7 МБ | не измерена в пике (`QAEngine.check_file` завершает дочерний Java-процесс до возврата) |

### 2. Аудит и portable smoke-прогон `dist/modqa/`

- **Аудит содержимого:** в `dist/modqa/` найдено `0` лишних файлов (`.env`, `.key`, `.pfx`, `.p12`, `.sqlite`, `.db`, `.log`, кроме штатного `certifi\cacert.pem`). Состав, версии и лицензии перечислены в [README.md](../README.md).
- **Portable smoke с очищенным окружением:** `modqa.exe` запускался с `PATH=%SystemRoot%\System32`, без `JAVA_HOME` и `LTP_PATH`, с `HTTP_PROXY=http://127.0.0.1:1`, `HTTPS_PROXY=http://127.0.0.1:1`, `NO_PROXY=localhost,127.0.0.1`:
  - `modqa.exe version` → `rc=0` (`0.1.0`)
  - `modqa.exe profile list` → `rc=0` (все 6 профилей)
  - `modqa.exe check tests/fixtures/mini_mod.xml --profile morrowind --report json` → `rc=2` (`issues_found`, 9 записей, 8 замечаний, **все 11/11 анализаторов `ok`**).

### 3. Регрессия приёмки 1.0

- `tests/unit/test_x01_completeness.py` … `test_x08_grouping_determinism.py` и `test_q01_q04_work_adapter.py`: **`20/20 passed`**.
- `tests/unit/test_stage10_4_rule_precision.py` и `tests/test_stage10_2_labeling.py`: **`4/4 passed`** (включая `SCDA`, `Gold001` и `ODDBuch2920C`).
- `tests/test_stage10_5_analyzers.py`: **`2/2 passed`**, матрица 6 анализаторов × 2 профиля (`oblivion`, `morrowind`) в [STAGE10_5_ANALYZERS_MATRIX.md](STAGE10_5_ANALYZERS_MATRIX.md) — **12/12 `ok`**.

### 4. Отложенный прогон (holdout, QA03): `Big Business_CEC8BC70_ru.xml`

Прогон выполнен **без изменения правил** в самостоятельном режиме (`--profile oblivion --report json`):
- **Снимок:** `D:\Projects\ESP\oblivion\Big Business_CEC8BC70_ru.xml` (`sha256:14b73c588cad8c0242e50177fe5adba7b3b3ad33b3b21fb672a1fd45bf246eae`)
- **Охват:** `records_seen=185`, `records_checked=142`, всего замечаний: **`16`** (`spelling` в статусе `partial` — Hunspell не подключён).
- **Разбор всех 16 срабатываний (источник: `ai_single_reviewer_draft` / `objective_structural_check`, без второго человека):**
  - `spelling.lt_spelling`: **9** срабатываний (`Ра`, `Шакса`, `Драдом`/`Драда`/`Драду`, `огры`/`ограми`) — **0 TP / 9 FP** (все — корректные имена и существа Oblivion).
  - `semantic.negation_added`: **6** срабатываний (`«не помешают»`, `«Ничего.»`, `«не только поля»`, `«не разобрать»`, `«не иссякла»` и др.) — **0 TP / 6 FP** (идиоматичные переводы).
  - `technical.copied_original`: **1** срабатывание (`DUMMY CELL`) — **0 TP / 1 FP** (служебная ячейка-заглушка в верхнем регистре).
- **Контрольные записи без замечаний (126 записей):** оставлены **`не проверено`** (`TN=0`, `Recall=нет данных`, `FPR=нет данных`) согласно QA01–QA02.
- **Вывод QA03:** на текущих данных **утверждение о подтверждённой корпусной точности снято** — ни одно правило не прошло строгие пороги на независимой разметке. Одиночные пары `TP/TN` в `stage10_5_analyzer_golden_sets.json` и `stage11_3_lore_dataset.json` являются **регрессионными примерами**, а не оценкой точности на корпусе.

### 5. Остаётся открытым до финального закрытия 10.6

- Прогон `dist/modqa/` на **отдельной чистой Windows x64 VM** без Python, `uv` и системной Java (на текущей машине выполнен только прогон с очищенным `PATH`/`JAVA_HOME`/`LTP_PATH` и заблокированным прокси).
- Отдельный замер **пиковой памяти Java-процесса в процессе работы** (фоновый опрос RSS дочернего процесса во время `check`).
- Полная проверка физического отключения сети (в текущем прогоне использовались заблокированные `HTTP_PROXY`/`HTTPS_PROXY`).
- Подтверждение игровых интеграций `Q05` (6 игр) и `skyrim`/`fallout3`/`vegas`/`fallout4` относится к этапу 12.
