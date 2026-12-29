# Changelog

## Unreleased (подготовка 1.0)
- **Исправления:**
  - `parsers/eet_writer.py`: восстановление внутренних маркеров `[[EETREF_<hex>]]` обратно в исходные числовые ссылки (`&#x2;` и др.) при безопасной записи.
  - `profiles/fallout4/game_rules.yaml`, `profiles/skyrim/game_rules.yaml`: `charset: utf-8`, раздельные `xml_encoding`, `target_charset`, `dictionary_encoding`.
  - `profiles/fallout4/game_rules.yaml`: добавлены поля отображаемых имён Fallout 4 в `ignore_identifier_tokens_fields` (`placeholder_mismatch` на `LondonWorldSpace_ru.xml`: `303 → 21`).
  - `analyzers/terminology.py`: защита от ошибочной лемматизации `pymorphy3` (`Кимер`/`Двемер`), словообразовательные прилагательные и дедупликация `missing_approved_term` (Morrowind: `401 → 163`).
  - `morphology/agreement.py`: разделители `|`, `^`, `\t` в `_PUNCT_BARRIER` (Vegas `adjective_noun_agreement`: `16 → 1`).
  - `analyzers/semantic.py`: безопасное разделение `_RU_BENIGN_NEGATION` только для `negation_added`, добавлены `unless`/`without`/`некогда`/`без оружия`, пропуск `original == translation`.
  - `analyzers/technical.py`: исключены технические заглушки `DUMMY CELL` / `Dummy cell`.
- **Новые возможности:**
  - `integrations/qa_export.py` (`QA-A01`), `dictionaries/project_dict.py` (`QA-A04`), `core/review_batch.py` (`QA-B01`/`B02`), `core/incremental_plan.py` (`QA-B04`), `core/protocol.py` (`QA-B06`), `analyzers/context_consistency.py` (`QA-C01`–`C05`), `core/doctor.py` + `modqa doctor` (`QA-D02`).
  - `core/pipeline.py`: поанализаторные `elapsed_ms`, `memo_hits`, `coverage.cache` и мемоизация для `morphology`/`syntax`/`style`/`semantic`.
  - `analyzers/style.py`: `contextual_register_hint` (`DIALOGUE` / `BOOK_TEXT`).
  - `reports/html_report.py`: вместо абстрактной оценки `X / 100` выводится фактическая разбивка по серьёзности; эталон в оригинале подсвечивается зелёным (`hl-ins`), ошибка в переводе — красным (`hl-del`).
  - `dictionaries/manager.py`, `analyzers/terminology.py`: сверка лорных терминов из `bdd.sqlite` внутри длинных строк (`bdd_lore_term_mismatch`, нормализация `ё`/`е`, падежные окончания редких топонимов и многословных прилагательных вроде `Воронья Скала` ↔ `Воронью Скалу`); флаг `--bdd <path>` в `modqa check` и `modqa serve`.
  - `analyzers/technical.py`: независимая проверка неизменности кода скриптов (`script_code_modified`).
  - `analyzers/style_appropriateness.py`: fallback на леммы срабатывает только при `len(required_lemmas) >= 2` (убраны ложные срабатывания на одиночные `'газы'`/`'ресурсы'`).
  - `server.py` + `modqa serve` (`SRV-01`–`SRV-16`): локальный интерактивный сервер с живыми кнопками **Применить исправление** / **Откатить** (по-записный undo по `op_id` + `Ctrl+Z`) / **Отклонить (ложное)** (`DecisionStore` → `.qa_decisions.json`), автоперепроверкой после сохранения, защитой от устаревшего отчёта (`file_sha256`), безопасной массовой заменой (область, `preview_sha256`, пропуск скриптов), режимом **Вычитка**, компактной панелью с меню `⋯`, каталогом человеческих описаний `resources/rules/common.ru.json`, сохранением состояния `.qa_review_state.json`, `--run-id`, `/api/issues` и горячими клавишами (`J`/`K`, `E`, `Ctrl+Enter`, `S`, `/`, `Esc`, `?`).
  - `scripts/build_holdout_labeling_kit.py`: генератор слепого пакета разметки на 6 игр.
