# Сквозные правила проекта

Здесь собраны общие гарантии, которые действуют для всех этапов и профилей QA.

| Правило | Где обеспечивается | Подтверждение |
| --- | --- | --- |
| QA Engine — самостоятельный пакет; игровые правила не зашиты в универсальное ядро. | Пакет `mod-translation-qa` собирается из `src/`. Правила загружаются из игровых YAML-профилей, а особенности рабочих папок обрабатывают интеграции. Oblivion-аудит теперь импортирует Oblivion-адаптер через общий контракт интеграции. | `tests/adapters/test_eet_work_adapter.py`; тесты профилей и анализаторов. |
| QA Skill — отдельный устанавливаемый компонент. | Канонический Skill хранится в `skills/mod-translation-qa/`; `scripts/install-skill.ps1` копирует его отдельно в пользовательский или проектный `.agents/skills`. Skill вызывает `modqa` и не содержит реализации анализаторов. | Этап 8 в `TASKS.md`; `skills/mod-translation-qa/SKILL.md`. |
| CHECK не меняет XML и не смешивает EET `STATUS` со статусом QA. | `QaRunResult.status` — статус отчёта. EET-запись хранит исходный `STATUS`; обычная проверка не пишет файл, а AutoFix пишет только перевод. Writer сохраняет любое существующее значение статуса. | `tests/integration/test_cli_check.py::test_check_with_blocking_issue_does_not_write_xml_or_change_eet_status`; `tests/unit/test_eet_writer.py::test_writer_never_changes_status_for_any_existing_value`. |
| Анализатор только сообщает о проблемах; запись проходит контролируемый путь. | Анализаторы возвращают `Issue`. AutoFix проверяет исправления, применяет их через `EetWriter`, перепроверяет результат и откатывает изменения при новых блокирующих проблемах. | `tests/unit/test_cross_cutting_contracts.py::test_all_enabled_analyzers_leave_source_record_unchanged`; тесты AutoFix и writer. |
| Отсутствие необязательного контекста, словаря или LanguageTool не останавливает остальные проверки. | Контекст можно не передавать. Недоступные LanguageTool и Hunspell получают статус `unavailable`; доступные анализаторы продолжают работу. | `tests/integration/test_cli_check.py::test_check_runs_one_xml_without_work_or_context_files`; `tests/integration/test_language_tool_fallback.py::test_missing_language_tool_does_not_stop_other_analyzers`; `tests/unit/test_spelling_analyzer.py::test_missing_hunspell_dictionary_is_unavailable_without_false_errors`. |
| Новые и изменённые правила проверяются и на известную ошибку, и на корректный текст. | Для активного профиля Morrowind есть парные эталонные примеры в unit/integration-тестах. Эти примеры предотвращают очевидные ложные срабатывания на проверенных строках, но не заменяют независимую разметку большого корпуса. | Перечень тестов: `docs/STAGE10_ACCEPTANCE.md`, раздел «Эталонные примеры анализаторов». Корпусные Precision/Recall/FPR остаются незакрытой задачей Этапа 10. |

## Граница между CHECK и исправлением

`modqa check` строит отчёт и оставляет исходный XML байт-в-байт прежним, даже если нашёл блокирующую проблему. QA-статус находится в отчёте запуска; он не записывается в EET `STATUS`. Для исправления используется отдельная команда AutoFix или проверенный патч агента. Перед записью проверяются целостность файла, адрес записи и допустимость правки; затем изменённые записи проверяются повторно.

## Что ещё не доказано

Парные примеры проверяют конкретные ожидаемые случаи и помогают ловить регрессии. Они не дают независимых значений Precision, Recall и False Positive Rate на модах. Для этих метрик нужна ручная разметка замечаний на изолированных копиях `ShroudOverStalrousManor` и `OrdenDesDrachen_fresh`; этот пункт и проверка portable-сборки на отдельной чистой Windows остаются открытыми в Этапе 10.
