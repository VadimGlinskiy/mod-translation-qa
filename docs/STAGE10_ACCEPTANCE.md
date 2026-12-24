# Этап 10: измерения и приёмка

Замеры выполнены 24 декабря 2026 года на Windows 11 x64, CPython 3.12.16. Для синтетического бенчмарка LanguageTool выключен, AI Reviewer не запускался. Для portable-проверки собраны CPython 3.12.16, Java 21.0.12, LanguageTool 6.8 и русский Hunspell.

## Время и память

`scripts/benchmark_synthetic.py` создаёт EET/XML с одинаковыми короткими записями и запускает анализаторы `technical`, `game_rules`, `syntax`, `style`, `semantic` и `context_plot`. Каждый замер выполняется в отдельном процессе. Память — пиковый рабочий набор процесса по Windows PSAPI, включая Python, декодированный XML и индекс соседних записей. Это сравнимый профильный набор лёгких локальных анализаторов, а не худший случай со всеми анализаторами и LanguageTool.

| Записей | Потоки | XML | Полный запуск | Записей/с | Пик памяти |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 000 | 1 | 0,21 МБ | 0,86 с | 1 168 | 41 МБ |
| 1 000 | 4 | 0,21 МБ | 1,07 с | 934 | 42 МБ |
| 25 000 | 1 | 5,33 МБ | 20,76 с | 1 204 | 123 МБ |
| 25 000 | 4 | 5,33 МБ | 26,07 с | 959 | 122 МБ |
| 100 000 | 1 | 21,30 МБ | 86,73 с | 1 153 | 372 МБ |
| 125 000 | 1 | 26,63 МБ | 101,41 с | 1 233 | 447 МБ |

Параллельный режим ограничен четырьмя потоками и включается через `QA_ANALYZER_WORKERS` или `QaConfig.analyzer_workers`. По умолчанию остаётся один поток: в измеренном CPU-нагруженном наборе четыре потока замедлили прогон на 1 000 и 25 000 записей. Анализаторы с общим изменяемым состоянием выполняются последовательно. Порядок замечаний в отчёте при параллельной работе сохраняется.

Во время первого замера обнаружилась отдельная причина лишней памяти: парсер передавал `read()` лимит файла 512 МБ даже для XML размером 20 КБ. Теперь объём первого чтения ограничен фактическим размером файла с одним байтом запаса. Проверка не позволяет молча принять файл, изменившийся во время чтения. После исправления замер на 1 000 записей занял около 41 МБ вместо примерно 575 МБ до исправления.

Повторить измерения из корня проекта:

```powershell
uv run --locked python .\scripts\benchmark_synthetic.py
uv run --locked python .\scripts\benchmark_synthetic.py --records 25000 --workers 1 4
```

## Регрессия на XML пользователя

Проверены копии Oblivion work-проектов и XML Morrowind. Запускался только технический анализатор с выключенным LanguageTool. Замечания ниже — вывод анализатора; для метрик качества их ещё нужно сверить с экспертной разметкой.

| Набор | Проверено строк | Замечания | Время пайплайна | Наблюдение |
| --- | ---: | ---: | ---: | --- |
| `ShroudOverStalrousManor` | 1 423 | 5 | 0,58 с | 3 `placeholder_mismatch`, 2 `line_break_mismatch` |
| `OrdenDesDrachen_fresh` | 19 268 | 335 | 7,47 с | 261 `copied_original`, 23 `tag_mismatch`, 16 `placeholder_mismatch`, 13 `line_break_mismatch`, 17 `untranslated_fragment`, 4 `book_dropcap_mismatch`, 1 `space_before_punctuation` |
| TR_Mainland | 5 896 | 204 | 28,86 с | все 204 — `copied_original`; по тегам, плейсхолдерам, запрещённым глифам, кодировке и пробелам перед пунктуацией замечаний нет |

Нулевые находки в перечисленных технических категориях TR_Mainland подтверждены этим XML и этой версией профиля. Это не доказывает нулевой FPR на других модах. 335 и 5 замечаний в Oblivion пока не названы ложными срабатываниями или подтверждёнными ошибками: проверенные эталонные метки для них отсутствуют.

## Эталонные примеры анализаторов

В тестах есть вручную выбранные пары «ошибка / корректный пример» для анализаторов активного профиля Morrowind:

| Анализатор | Примеры |
| --- | --- |
| Технический | `tests/unit/test_technical_analyzer.py`: несовпадающие плейсхолдеры и корректное сохранение тегов, маркеров и пунктуации |
| Игровые правила | `tests/unit/test_game_rules_analyzer.py`: неверное обращение к игроку в настроенном поле и отсутствие замечания в другом поле |
| Грамматика | `tests/unit/test_language_analyzers.py`: ошибочное согласование и корректная фраза |
| Орфография | `tests/unit/test_language_analyzers.py`: опечатка и корректная фраза |
| Морфология | `tests/unit/test_morphology_analyzer.py`: неверное согласование и правильное согласование |
| Синтаксис | `tests/unit/test_syntax_analyzer.py`: несбалансированные знаки/повторная пунктуация и корректная пунктуация |
| Терминология | `tests/unit/test_terminology_analyzer.py`: неодобренная форма и одобренные варианты |
| Единообразие | `tests/integration/test_consistency_analyzer.py`: разный перевод одинакового оригинала и допустимые словоформы |
| Стиль | `tests/unit/test_stage9_analyzer_contracts.py`: повтор слова и чистая фраза |
| Семантика | `tests/unit/test_stage9_analyzer_contracts.py`: потерянное отрицание/пропуск и сохранённые числа, отрицание и предложения |
| Контекст и сюжет | `tests/unit/test_context_plot_analyzer.py`: конфликт явных данных и отказ от вывода без подтверждённого источника |

Это эталонные тестовые примеры правил, а не независимо размеченный корпус игровых переводов. Они проверяют конкретные ожидаемые результаты и не дают оценки Precision, Recall или FPR.

## LanguageTool и portable-запуск

Пересобран `dist/modqa/`. Проверка portable CLI запускалась с абсолютным путём к `.exe`, при `PATH` только с `System32`, без `JAVA_HOME`, `LTP_PATH` и переменной пути Hunspell. Команда версии отработала. Проверка fixture обработала 9 переводов, все 11 анализаторов получили статус `ok`, AI Reviewer не включался.

Отдельная проверка LanguageTool прошла с `HTTP_PROXY` и `HTTPS_PROXY`, указывающими на закрытый локальный порт, а `NO_PROXY` разрешал только localhost. Встроенный Java 21 запустил LanguageTool 6.8; фраза «Привет как дела?» получила ожидаемое правило `lt_pozhalujsta`, ошибок анализатора не было. Это подтверждает локальный путь к LanguageTool без настроенных внешних прокси на этой машине. Проверки на отдельной чистой Windows-машине и с полностью отключённой сетью не проводились.

Unit-тесты также проверяют статус `unavailable` при недоступном LanguageTool и продолжение запуска; проверка полного набора проходит без вызова AI Reviewer.

## Команды и пример JSON

Основные CLI-примеры и параметры установки описаны в корневом `README.md`. Примеры команд для проверки и инспекции результата:

```powershell
modqa version
modqa profile list
modqa dictionary validate --profile morrowind
modqa check "D:\Projects\ESP\morriwnd\00 Core\TR_Mainland_D6BB02AC.xml" --profile morrowind --report json --output report.json
modqa check .\mod.xml --profile morrowind --report html --output report.html
modqa diff .\mod.xml --profile morrowind
modqa fix .\mod.xml --safe --dry-run
modqa db init --db .\qa.sqlite
modqa db history --db .\qa.sqlite
modqa db show "RUN_ID" --db .\qa.sqlite
modqa agent summary .\mod.xml --profile morrowind
modqa agent issue .\mod.xml --issue-id "ISSUE_ID" --with-context --profile morrowind
modqa agent apply-patch .\mod.xml --patch .\patch.json --profile morrowind --recheck
modqa ai review .\mod.xml --record-id "INFO:0001:dialogue:NAME:-1" --profile morrowind
modqa rollback "RUN_ID"
```

`modqa ai review` требует явной настройки провайдера и подтверждения конкретного запроса. При `check` код возврата `2` может означать, что замечания найдены; это не обязательно сбой запуска.

Сокращённый пример JSON-структуры отчёта:

```json
{
  "status": "review_required",
  "profile_id": "morrowind",
  "summary": { "records_checked": 1, "total": 1 },
  "analyzer_status": { "grammar": "ok" },
  "skipped_analyzers": [],
  "context_files": [
    { "file_name": "GLOSSARY.md", "sha256": "0000000000000000000000000000000000000000000000000000000000000000" }
  ],
  "issues": [
    { "analyzer": "grammar", "rule_id": "lt_pozhalujsta", "message": "Пропущена запятая" }
  ]
}
```

## Что осталось для выпуска 1.0

- Для метрик Precision, Recall и FPR нужна независимая ручная разметка замечаний на изолированных копиях `ShroudOverStalrousManor` и `OrdenDesDrachen_fresh`. Сейчас известны только количества и типы найденных замечаний.
- Синтетический бенчмарк покрывает шесть локальных анализаторов и не оценивает полный запуск с морфологией, терминологией и LanguageTool на 100 000+ строках.
- Portable-сборка проверена на этой Windows-машине с очищенными переменными окружения и ограниченным `PATH`, но не на отдельной чистой Windows без установленного Python/uv/Java.
- Проверка LanguageTool использовала включённый локальный сервер и заблокированный HTTP(S)-proxy; полностью отключённая сеть не имитировалась.

Поэтому текущие измерения и регрессионные проверки готовы, но полный критерий выпуска 1.0 из раздела 13.2 ТЗ пока не закрыт.
