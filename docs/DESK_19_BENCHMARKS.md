# DESK-19 · Замеры производительности и регрессии

Воспроизводимый скрипт: `scripts/bench_desk19.py` (профиль `skyrim`, `language_tool=False`, `analyzers={"technical", "game_rules"}`).

## 1. Масштабирование Python-движка (`1k / 10k / 50k` записей)

| Записей | Размер XML | `EetParser` | Пик RAM (parse) | `fast_check` | Скорость | Пик RAM (check) | Замечаний |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 000 | 0.24 MB | 219.4 ms | 2.1 MB | 1 786.5 ms | ~560 rec/s | 4.4 MB | 50 |
| 10 000 | 2.40 MB | 2 139.9 ms | 20.3 MB | 17 798.5 ms | ~562 rec/s | 44.1 MB | 500 |
| 50 000 | 12.11 MB | 10 868.7 ms | 103.3 MB | 89 907.5 ms | ~556 rec/s | 228.3 MB | 2 500 |

## 2. Оболочка Desktop (Rust + Tauri 2, из `DESK-00`)

- `modqa-desktop.exe`: `8.28 MB` (`embedBootstrapper`).
- Холодное появление окна: **`419 мс`**.
- Память (7 процессов): **`355 MB WorkingSet` / `213.2 MB Private`** (`modqa-desktop.exe`: `26.6 MB WS / 5.4 MB Private`; 6× `msedgewebview2.exe`: `328.2 MB WS / 207.8 MB Private`).
- Виртуальная таблица на 100 000 строк: генерация `104.3 мс`, в DOM `16` строк, прокрутка **`16.7 / 16.9 мс`** (avg/p95, ~60 FPS), фильтр `8.9 мс`.

## 3. Выводы для `native/modqa-core` (PyO3, `DESK-19.13`)

- Масштабирование строго линейное `O(N)` без утечек.
- На 50 000 записях **`EetParser` занимает ~12% времени** (`10.9 s` из `89.9 s`), а **`~88%` уходит в проверки `TechnicalAnalyzer` / `GameRulesAnalyzer`**.
- Вывод: **переписывать XML-парсер на Rust отдельно невыгодно**. Наибольший эффект даст профилирование hot-regex в `TechnicalAnalyzer` и устранение повторных чтений XML. Вопрос о `native/modqa-core` (PyO3) оставить открытым до профилирования конкретных функций анализаторов.

## 4. Реальные моды (read-only прогон `scripts/smoke_real_mods_desk19.py`)

| Файл | Профиль | Размер | Записей (переведено) | Авто-профиль | `project.inspect` | `fast_check` | Сигналов / уник. записей |
|---|---|---:|---:|---|---:|---:|---:|
| `LondonWorldSpace_AC4EA662.xml` | `fallout4` | 40.81 MB | 100 082 (2 982) | `fallout4` | 7 853 ms | 48 928 ms | 97 453 / 97 405 (`err=0 warn=184 info=97269`) |
| `Guards_84C20E98.xml` | `oblivion` | 0.56 MB | 1 286 (256) | `oblivion` | 115 ms | 620 ms | 629 / 627 (`err=7 warn=17 info=605`) |
| `Big Business_CEC8BC70_ru.xml` | `oblivion` | 0.09 MB | 185 (142) | `oblivion` | 30 ms | 116 ms | 7 / 7 (`err=7 warn=0 info=0`) |

## 5. Регрессионный прогон

`pytest tests/test_results_desk09.py tests/test_catalog_desk08.py tests/test_preflight_desk07.py tests/test_draft_validate_desk05.py tests/test_worker_desk04.py tests/test_project_store_desk03.py tests/test_xml_safety_desk02.py tests/test_services_desk01.py tests/test_rules_catalog_desk11.py tests/test_context_desk12.py tests/test_context_sources_desk13.py tests/test_external_change_desk15.py tests/test_export_desk16.py tests/test_serve.py tests/test_bdd_lore_terms.py tests/test_script_code_integrity_qa.py -q`
→ **`39 passed`** (exit `0`, `16s`).


## Повторный прогон после AUD-09–11 (AUD-24, 2026-12-30)

Команда: `.\.venv\Scripts\python.exe -u scripts/smoke_real_mods_desk19.py` (read-only, exit `0`, `1m10s`).

| Файл | Профиль | Размер | Записей | `inspect` | `fast_check` | Сигналов | `err / warn / info` |
|---|---|---:|---:|---:|---:|---:|---|
| `LondonWorldSpace_AC4EA662.xml` | `fallout4` | 40.81 MB | 100 082 | `7891 ms` | `49199 ms` | `97 453` | `0 / 184 / 97269` |
| `Guards_84C20E98.xml` | `oblivion` | 0.56 MB | 1 286 | `104 ms` | `602 ms` | `629` | `7 / 17 / 605` |
| `Big Business_CEC8BC70_ru.xml` | `oblivion` | 0.09 MB | 185 | `17 ms` | `121 ms` | `7` | `7 / 0 / 0` |

**Вывод:** совпадение итоговых сигналов с базовым прогоном `DESK-19` **100%** (97 453 / 629 / 7), регрессий по скорости после добавления `issue_callback`, `pause_event`/`cancel_event` и `_record_index` нет.


## Оценка вклада Rust/PyO3 (AUD2-20, 2026-12-30)

Набор: 200 проходов, ~18 КБ кириллического HTML на проход (`native/modqa-core`, `pyo3 v0.23.5`, `abi3-py310`, `src/mod_translation_qa/core/native.py`).

| Операция | Python | Rust/PyO3 | Решение |
|---|---:|---:|---|
| `norm_whitespace` | `144.2 ms` | **`14.6 ms`** | **`9.86×` быстрее** — использовать Rust |
| `extract_html_tags` | `22.7 ms` | **`12.8 ms`** | **`1.77×` быстрее** — использовать Rust |
| `fast_search_count(case_sensitive=False)` | **`25.0 ms`** | `60.9 ms` | CPython `2.4×` быстрее (нет аллокации `to_lowercase()`) — роутинг на CPython |
| `fast_search_count_lowered` (по индексу) | **`1.0 ms`** | `2.0 ms` | CPython быстрее на одиночный `count` (нет FFI-накладных расходов) |

Fallback: при отсутствии `_native_core.pyd` модуль прозрачно переключается на чистый Python (`NATIVE_AVAILABLE = False`).


## Разбор 97 269 `info`-сигналов LondonWorldSpace (AUD2-21, 2026-12-30)

Файл: `D:\Projects\ESP\fallout4\LondonWorldSpace_AC4EA662.xml` (`fallout4`, `technical` + `game_rules`, `only_translated=False`, read-only, `52s`).

**Всего сигналов:** `97 453` (`184` warning + `97 269` info).

| Правило | Серьёзность | Количество |
|---|---|---:|
| `technical.untranslated_status_zero` | `info` | **`97 062`** (99.6%) |
| `game_rules.status_80_needs_review` | `info` | `207` |
| `technical.copied_original` | `warning` | `184` |

**Топ `GRUP.CHAMP` среди `info`:** `INFO.NAM1` (`58 628`), `MISC.FULL` (`2 756`), `NPC_.FULL` (`2 666`), `OMOD.FULL` (`2 650`), `INNR.WNAM` (`2 365`), `OMOD.DESC` (`2 276`), `TERM.ITXT` (`2 038`), `QUST.NNAM` (`1 900`), `TERM.UNAM` (`1 651`), `RACE.TTGP` (`1 559`).

**Вывод и рекомендация:** 99.6% шума — это честно непереведённые строки (`STATUS=0`), а не ложные ошибки. Категорию не подавлять; при вычитке готового перевода по умолчанию использовать `only_translated=True` (или группировку/фильтр по `untranslated_status_zero`).


## Полный замер собранного Desktop (`AUD2-19`, 2026-12-30)

Скрипт: `scripts/bench_aud2_19.py` (изолированные временные копии и `LOCALAPPDATA`, оригиналы не изменялись).

### Среда и сборка
- **ОС:** Windows 11 Pro (`10.0.26100`)
- **CPU / RAM:** Intel Xeon E5-2666 v3 (10 ядер / 20 потоков @ 2.90 ГГц), 31.9 ГБ RAM
- **Комплект:** `dist/ModQA-Desktop-light-win-x64/` — `ModQA.exe` (`9.16 MB`), `engine/modqa.exe` (`9.26 MB`)
- **Профиль проверки:** быстрый (`technical`, `game_rules`, `language_tool=False`, без BDD)

### Живое окно `ModQA.exe` (запуск и память в простое)
- **Первое появление окна (`MainWindowHandle`):** **`531.0 ms`**
- **Память (всего):** **`413.1 MB WS / 247.8 MB Private`**
  - `ModQA.exe` (Rust shell, 1 proc): `27.4 MB WS / 5.9 MB Private`
  - `msedgewebview2.exe` (WebView2, 6 proc): `334.8 MB WS / 205.6 MB Private`
  - `engine/modqa.exe` (Python worker, 1 proc): `50.9 MB WS / 36.3 MB Private`
- **Остаточных процессов после закрытия:** **`0`**

### Прогоны через собранный `engine/modqa.exe worker --stdio` (медиана / p95)

| Мод (размер, повторов) | `engine.info` | `project.open` | Первое замечание | Вся проверка | Карточка 1-я / посл. | Фильтр `warning` | Пик RSS worker | Сигналов (сверка с CLI) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `Big Business` (0.09 MB, N=3) | `672 / 688 ms` | `31 / 31 ms` | `375 / 406 ms` | `391 / 422 ms` | `<1 / <1 ms` | `<1 ms` | `54.9 MB` | `7` (`err=7`, 100%) |
| `Guards` (0.56 MB, N=3) | `687 / 688 ms` | `172 / 172 ms` | `969 / 984 ms` | `1 109 / 1 109 ms` | `<1 / <1 ms` | `<1 ms` | `62.9 MB` | `629` (`7/17/605`, 100%) |
| `LondonWorldSpace` (40.81 MB, N=1) | `688 ms` | `9 515 ms` | `26 594 ms` | `55 110 ms` | `1 047 / 1 031 ms` | `156 ms` | `918.1 MB` | `97 453` (`0/184/97 269`, 100%) |

Дополнительно на `Big Business` (N=3, медиана / p95): `patch.apply` **`172 / 172 ms`**, `history.undo` **`78 / 79 ms`**, `report.export` (JSON) **`<1 ms`**.

**Выводы:**
1. Количество и распределение дефектов на всех трёх реальных модах совпадают с базовым CLI-прогоном `DESK-19` на **100%**.
2. В простое собранный Desktop занимает `~413 MB WS` (`248 MB Private`), из которых `81%` WS — сам WebView2. На тяжёлом моде `40.8 MB / 100k` записей пиковый RSS воркера — `918.1 MB`.
3. Точка роста на `100k` записей — `issues.list` (группировка/сортировка на ~97k сигналах занимает `~1.03–1.05 s`) и время до первого стриминг-события (`26.6 s`).
