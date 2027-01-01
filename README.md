# Mod Translation QA

ModQA проверяет переводы модов из XML ESP-ESM Translator и может проверять пару исходного/переведённого ESP/ESM/ESL через `bethesda-plugin-core`. Он ищет пропуски, потерянные переменные, изменения в коде скриптов, ошибки разметки и расхождения в названиях. Замечания по смыслу и стилю стоит сверять с оригиналом.

**Игры** — Morrowind, Oblivion, Skyrim, Fallout 3, Fallout: New Vegas и Fallout 4.

**Статус и базы локализации.** Архивы официальных баз локализации (BDD) для всех шести игр уже входят в репозиторий (`data/<game>/BDD_*.xml.gz`) и автоматически распаковываются в SQLite при первом использовании — запускать `bdd-import` вручную не требуется.

**Визуальная вычитка (`ModQA Desktop`).** Для ручной проверки и правок есть готовое приложение `ModQA.exe` (выбор BDD прямо из списка, контекст соседних реплик, история и откат решений). Сборка описана в [desktop/README.md](desktop/README.md).

**Опциональный MCP-сервер.** Если агент поддерживает локальный MCP, можно подключить `QaMcpStdioServer` (`python -m mod_translation_qa.mcp_server --allowed-root "D:\Mods"`): доступны 12 инструментов `modqa_*`, включая `modqa_doctor`, `modqa_check`, `modqa_issues`, `modqa_context`, `modqa_review`, `modqa_apply_patch` и `modqa_undo`. CLI остаётся полностью рабочим.

## Установка

Отправьте агенту один запрос:

> Установи навык `mod-translation-qa` из https://github.com/VadimGlinskiy/mod-translation-qa для текущего клиента: клонируй репозиторий в постоянную папку, установи зависимости целиком (`uv sync --locked` или `pip install -e .`, не выборочными пакетами), скопируй `skills/mod-translation-qa/SKILL.md` с сохранением структуры `<папка_навыков>/mod-translation-qa/SKILL.md` (не переименовывай файл; OpenCode: `~/.config/opencode/skills/`, Claude Code: `~/.claude/skills/`, Codex: `~/.codex/skills/`, Antigravity/общая: `~/.agents/skills/`), запиши `modqa_repo`, `modqa_work_dir` (и `modqa_desktop_exe`, если есть) в `~/.config/bethesda-skills/paths.json` с сохранением остальных ключей (`bmt_*`), и проверь работу через `modqa doctor --profile oblivion`. Не меняй существующие настройки, серверы и XML-файлы, проверку модов пока не начинай. Если нужно подключить опциональный MCP-сервер (`python -m mod_translation_qa.mcp_server`), не выдумывай `--allowed-root` — спроси или оставь CLI. После проверки покажи пути, статус Java/LanguageTool и баз BDD.

<details>
<summary>Что произойдёт после отправки запроса</summary>

1. **Проверка окружения.** Агент определит текущий клиент и проверит наличие `git` и `uv` (или Python 3.12+).
2. **Загрузка в постоянную папку.** Репозиторий клонируется не во временную папку — в нём лежат код CLI/MCP, архивы официальных баз `data/<game>/BDD_*.xml.gz` и зависимости.
3. **Установка зависимостей и навыка.** Создаётся окружение (`uv sync --locked`) и копируется `skills/mod-translation-qa/SKILL.md` в каталог навыков клиента.
4. **Диагностика (`modqa doctor`).** Проверяется доступность `modqa`, баз BDD всех шести игр и опциональных Java / LanguageTool (для проверки грамматики).
5. **Опциональный MCP.** Если хотите работать через 12 инструментов `modqa_*`, агент подключит `python -m mod_translation_qa.mcp_server` (при необходимости с вашим `--allowed-root`) и попросит перезапустить клиент. Без MCP навык полностью работает через CLI.

На этом этапе никакие XML-файлы не изменяются и проверка модов не запускается.

</details>

<details>
<summary>Проверить установку (если сомневаетесь, всё ли подключилось)</summary>

Отправьте агенту этот запрос:

> Проверь установку `mod-translation-qa` без запуска проверки модов. Выполни `modqa doctor --profile oblivion` и покажи: путь к репозиторию, путь к установленному навыку, статус Java/LanguageTool и доступность баз BDD. Если подключён MCP — отдельно вызови `modqa_doctor` в чате и покажи его ответ.

Как читать результат: `modqa doctor` должен вернуть корректный статус окружения и баз (а `java_available: false` означает лишь, что отключён опциональный LanguageTool — остальные проверки работают).

</details>

## Обновление

Отправьте агенту этот запрос, когда выйдет новая версия:

> Обнови навык `mod-translation-qa` для текущего клиента: сделай `git pull` в папке репозитория, обнови зависимости (`uv sync --locked`), найди уже установленную копию `mod-translation-qa/SKILL.md` и обнови именно её из `skills/mod-translation-qa/SKILL.md` (с сохранением резервной копии, не создавая дубликат в другой папке) и проверь `modqa doctor`. Мои отчёты (`work/`), XML-файлы и настройки остальных серверов не трогай. Если подключён MCP, напомни перезапустить клиент и вызови `modqa_doctor`.

<details>
<summary>Что нужно знать при обновлении</summary>

- **Отчёты и XML в безопасности:** папка `work/`, сохранённые базы проверок и исходные XML при обновлении не изменяются.
- **Если менялся только код:** достаточно `git pull` и `uv sync --locked` (плюс перезапуск клиента, если используется MCP).
- **Если менялись инструкции навыка:** обязательно перекопировать `skills/mod-translation-qa/SKILL.md` в каталог навыков клиента (вручную или через агента).
- **Desktop (`ModQA.exe`):** при обновлении готовой сборки сохраните прежнюю папку до проверки новой.

</details>

## Общий файл путей (`paths.json`)

Чтобы `mod-translation-qa` и `bethesda-mod-translate` всегда находили друг друга (и переводчик не клонировал дубликат ModQA), оба навыка используют общий локальный файл **`~/.config/bethesda-skills/paths.json`** (Windows: `C:\Users\<Имя>\.config\bethesda-skills\paths.json`, вне Git).

<details>
<summary>Описание ключей и значений</summary>

| Ключ | Значение | Кто заполняет |
|---|---|---|
| `schema_version` | Версия формата файла (`1`) | Скрипт / агент |
| `modqa_repo` | Папка, где установлен репозиторий `mod-translation-qa` | Агент при установке/обновлении ModQA |
| `modqa_work_dir` | Папка отчётов и баз проверок ModQA (`<modqa_repo>\work`) | Агент при установке/обновлении ModQA |
| `modqa_desktop_exe` | Путь к `ModQA.exe` для визуальной вычитки (если собран) | Агент при установке/обновлении ModQA |
| `bmt_repo` | Папка, где установлен `bethesda-mod-translate` | `bethesda_translate.py setup` |
| `bmt_work_dir` | Папка рабочих проектов перевода (`<bmt_repo>\work`) | `bethesda_translate.py setup` |
| `xml_roots` | Список разрешённых папок с XML-экспортами (`--allowed-root`) | `bethesda_translate.py setup` |

Запись `modqa_*` обновляется **автоматически** с сохранением ключей `bmt_*`. Если путь в файле устарел, агент обязан проверить его существование на диске и обновить запись, не клонируя дубликат молча.

</details>

## Проверка с агентом

Замените игру и путь к файлу в примере. Агент может подготовить инструменты и выполнить разовую проверку без предварительной установки навыка.

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Oblivion. Сохрани HTML-отчёт и укажи, что осталось непроверенным. XML не меняй.

## Проверка пары плагинов

CLI-команда `modqa check-plugin` требует собранный `bethesda-plugin-core` worker, валидирует оба бинарных файла, извлекает сопоставимые EET-строки и запускает существующие анализаторы ModQA. Engine portable-сборки включает worker рядом с `modqa.exe`, если он собран в sibling-репозитории `bethesda-plugin-core`; для другого расположения доступны `BETHESDA_PLUGIN_CORE_EXE` и `--core`. При сборке worker проверяется через `info`, а рядом сохраняются версия, protocol/schema, игры, SHA-256 и лицензионные notices. Проверка только для чтения. Она не исправляет и не перезаписывает плагины.

```powershell
modqa check-plugin "D:\Mods\MyMod.esp" "D:\Mods\MyMod_ru.esp" `
  --game oblivion --encoding windows1251 --analyzers technical,game_rules `
  --report html --output ".\qa_workspace\MyMod.plugin-report.html"
```

Чтобы подтвердить, что различия бинарного результата точно разрешены переводами BMT, передайте фактический `projection_package_path` из ответа `bmt_plugin_finalize` через `--package`. Имя пакета содержит хэш и не фиксировано:

```powershell
modqa check-plugin "D:\Mods\MyMod.esp" "D:\Mods\MyMod_ru.esp" `
  --game oblivion --encoding windows1251 --package "<projection_package_path из ответа bmt_plugin_finalize>" `
  --report json --output ".\qa_workspace\MyMod.plugin-report.json"
```

Без `--package` ModQA честно показывает, что точный diff против разрешённого результата не выполнялся, и не выдаёт такой прогон за полностью подтверждённую запись. Для Skyrim/Fallout 4 с локализованными полями передайте JSON-файлы массивов source/output table paths через `--source-tables-json` и `--translated-tables-json`. xEdit и проверка загрузки в игре остаются внешними проверками.

**Полная проверка (все 11 анализаторов, включая пустые записи):**

> Используй навык `mod-translation-qa`. Выполни максимально полную проверку `D:\Mods\MyMod_ru.xml` для Oblivion (`--all-records`, встроенная база BDD) со всеми 11 анализаторами: `technical`, `game_rules`, `terminology`, `morphology`, `grammar`, `spelling`, `syntax`, `style`, `semantic`, `consistency`, `context_plot`. Сохрани HTML и JSON отчёты в `work/<mod>/` внутри `mod-translation-qa`. Сначала покажи критичные ошибки, затем сводку по категориям и честно укажи, какие проверки не запустились (например, LanguageTool/Java или Hunspell). XML не меняй.

**Исправить найденное после проверки:**

> Используй навык `mod-translation-qa`. На основе последнего отчёта `D:\Mods\MyMod_ru.xml` для Oblivion разбери все замечания. Подтверждённые технические и явные ошибки исправь (в отдельную копию XML, не перезаписывая оригинал), сначала показав план правок (`--dry-run` или список изменений). Спорные места по смыслу, стилю, лору и возможные ложные срабатывания не трогай автоматически — вынеси их отдельным списком с твоими вариантами. После правок повтори полную проверку и покажи, сколько замечаний закрыто и что осталось.

## Запросы по играм

Выберите игру и скопируйте нужный запрос. Для разбора замечания и сравнения проверок возьмите идентификаторы из предыдущих результатов.

<details>
<summary>Morrowind</summary>

**Проверка без изменений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Morrowind. Сначала покажи ошибки, которые помешают выпуску. Укажи, какие проверки не удалось выполнить. XML не меняй.

**Проверка с исправлениями**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Morrowind. Исправь подтверждённые ошибки, повтори проверку и покажи, что изменилось. Спорные места оставь для вычитки.

**Имена и названия**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Morrowind. Сверь имена персонажей, названия фракций и мест с контекстом и доступным глоссарием. Покажи спорные варианты рядом с оригиналом. XML не меняй.

**Технические ошибки**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Morrowind. Проверь подстановки вроде %PCName и разметку книг. Найди также пустые переводы и повреждённый текст. Покажи проблемные строки без правок.

**Смысл перевода**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Morrowind. Сравни числа, отрицания и условия с оригиналом. Объясни, где изменился смысл, а где нужен дополнительный контекст. XML не меняй.

**Варианты исправлений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Morrowind. Для каждой подтверждённой ошибки покажи оригинал, текущий перевод и свой вариант. Сомнительные случаи вынеси отдельно. XML не меняй.

**Одно замечание**

> Используй навык `mod-translation-qa`. Разбери замечание `ISSUE_ID` из проверки `RUN_ID` файла `D:\Mods\MyMod_ru.xml` для Morrowind. Сверь перевод с оригиналом и соседними записями. Если есть ошибка, предложи правку. XML не меняй.

**Сравнение двух проверок**

> Используй навык `mod-translation-qa`. Сравни проверки `OLD_RUN_ID` и `NEW_RUN_ID` для Morrowind. Покажи, что исправлено, что осталось, какие ошибки появились и что не удалось перепроверить. XML не меняй.

</details>

<details>
<summary>Oblivion</summary>

**Проверка без изменений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Oblivion. Сначала покажи ошибки, которые помешают выпуску. Укажи, какие проверки не удалось выполнить. XML не меняй.

**Проверка с исправлениями**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Oblivion. Исправь подтверждённые ошибки, повтори проверку и покажи, что изменилось. Спорные места оставь для вычитки.

**Имена и названия**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Oblivion. Сверь имена персонажей, названия гильдий и городов с контекстом и доступным глоссарием. Покажи спорные варианты рядом с оригиналом. XML не меняй.

**Технические ошибки**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Oblivion. Проверь разметку книг и сохранность кода скриптов. Найди также пустые переводы и повреждённый текст. Покажи проблемные строки без правок.

**Смысл перевода**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Oblivion. Сравни числа, отрицания и условия с оригиналом. Объясни, где изменился смысл, а где нужен дополнительный контекст. XML не меняй.

**Варианты исправлений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Oblivion. Для каждой подтверждённой ошибки покажи оригинал, текущий перевод и свой вариант. Сомнительные случаи вынеси отдельно. XML не меняй.

**Одно замечание**

> Используй навык `mod-translation-qa`. Разбери замечание `ISSUE_ID` из проверки `RUN_ID` файла `D:\Mods\MyMod_ru.xml` для Oblivion. Сверь перевод с оригиналом и соседними записями. Если есть ошибка, предложи правку. XML не меняй.

**Сравнение двух проверок**

> Используй навык `mod-translation-qa`. Сравни проверки `OLD_RUN_ID` и `NEW_RUN_ID` для Oblivion. Покажи, что исправлено, что осталось, какие ошибки появились и что не удалось перепроверить. XML не меняй.

</details>

<details>
<summary>Skyrim</summary>

**Проверка без изменений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Skyrim. Сначала покажи ошибки, которые помешают выпуску. Укажи, какие проверки не удалось выполнить. XML не меняй.

**Проверка с исправлениями**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Skyrim. Исправь подтверждённые ошибки, повтори проверку и покажи, что изменилось. Спорные места оставь для вычитки.

**Имена и названия**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Skyrim. Сверь имена персонажей, названия фракций и владений с контекстом и доступным глоссарием. Покажи спорные варианты рядом с оригиналом. XML не меняй.

**Технические ошибки**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Skyrim. Проверь теги в диалогах и заданиях. Найди также пустые переводы и повреждённый текст. Покажи проблемные строки без правок.

**Смысл перевода**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Skyrim. Сравни числа, отрицания и условия с оригиналом. Объясни, где изменился смысл, а где нужен дополнительный контекст. XML не меняй.

**Варианты исправлений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Skyrim. Для каждой подтверждённой ошибки покажи оригинал, текущий перевод и свой вариант. Сомнительные случаи вынеси отдельно. XML не меняй.

**Одно замечание**

> Используй навык `mod-translation-qa`. Разбери замечание `ISSUE_ID` из проверки `RUN_ID` файла `D:\Mods\MyMod_ru.xml` для Skyrim. Сверь перевод с оригиналом и соседними записями. Если есть ошибка, предложи правку. XML не меняй.

**Сравнение двух проверок**

> Используй навык `mod-translation-qa`. Сравни проверки `OLD_RUN_ID` и `NEW_RUN_ID` для Skyrim. Покажи, что исправлено, что осталось, какие ошибки появились и что не удалось перепроверить. XML не меняй.

</details>

<details>
<summary>Fallout 3</summary>

**Проверка без изменений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 3. Сначала покажи ошибки, которые помешают выпуску. Укажи, какие проверки не удалось выполнить. XML не меняй.

**Проверка с исправлениями**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 3. Исправь подтверждённые ошибки, повтори проверку и покажи, что изменилось. Спорные места оставь для вычитки.

**Имена и названия**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 3. Сверь названия убежищ, фракций и предметов с контекстом и доступным глоссарием. Покажи спорные варианты рядом с оригиналом. XML не меняй.

**Технические ошибки**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 3. Проверь кодировку и подстановки в сообщениях. Найди также пустые переводы и повреждённый текст. Покажи проблемные строки без правок.

**Смысл перевода**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 3. Сравни числа, отрицания и условия с оригиналом. Объясни, где изменился смысл, а где нужен дополнительный контекст. XML не меняй.

**Варианты исправлений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 3. Для каждой подтверждённой ошибки покажи оригинал, текущий перевод и свой вариант. Сомнительные случаи вынеси отдельно. XML не меняй.

**Одно замечание**

> Используй навык `mod-translation-qa`. Разбери замечание `ISSUE_ID` из проверки `RUN_ID` файла `D:\Mods\MyMod_ru.xml` для Fallout 3. Сверь перевод с оригиналом и соседними записями. Если есть ошибка, предложи правку. XML не меняй.

**Сравнение двух проверок**

> Используй навык `mod-translation-qa`. Сравни проверки `OLD_RUN_ID` и `NEW_RUN_ID` для Fallout 3. Покажи, что исправлено, что осталось, какие ошибки появились и что не удалось перепроверить. XML не меняй.

</details>

<details>
<summary>Fallout: New Vegas</summary>

**Проверка без изменений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout: New Vegas. Сначала покажи ошибки, которые помешают выпуску. Укажи, какие проверки не удалось выполнить. XML не меняй.

**Проверка с исправлениями**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout: New Vegas. Исправь подтверждённые ошибки, повтори проверку и покажи, что изменилось. Спорные места оставь для вычитки.

**Имена и названия**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout: New Vegas. Сверь названия фракций, поселений и предметов с контекстом и доступным глоссарием. Покажи спорные варианты рядом с оригиналом. XML не меняй.

**Технические ошибки**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout: New Vegas. Проверь переменные и переносы строк в репликах. Найди также пустые переводы и повреждённый текст. Покажи проблемные строки без правок.

**Смысл перевода**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout: New Vegas. Сравни числа, отрицания и условия с оригиналом. Объясни, где изменился смысл, а где нужен дополнительный контекст. XML не меняй.

**Варианты исправлений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout: New Vegas. Для каждой подтверждённой ошибки покажи оригинал, текущий перевод и свой вариант. Сомнительные случаи вынеси отдельно. XML не меняй.

**Одно замечание**

> Используй навык `mod-translation-qa`. Разбери замечание `ISSUE_ID` из проверки `RUN_ID` файла `D:\Mods\MyMod_ru.xml` для Fallout: New Vegas. Сверь перевод с оригиналом и соседними записями. Если есть ошибка, предложи правку. XML не меняй.

**Сравнение двух проверок**

> Используй навык `mod-translation-qa`. Сравни проверки `OLD_RUN_ID` и `NEW_RUN_ID` для Fallout: New Vegas. Покажи, что исправлено, что осталось, какие ошибки появились и что не удалось перепроверить. XML не меняй.

</details>

<details>
<summary>Fallout 4</summary>

**Проверка без изменений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 4. Сначала покажи ошибки, которые помешают выпуску. Укажи, какие проверки не удалось выполнить. XML не меняй.

**Проверка с исправлениями**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 4. Исправь подтверждённые ошибки, повтори проверку и покажи, что изменилось. Спорные места оставь для вычитки.

**Имена и названия**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 4. Сверь названия убежищ, фракций и поселений с контекстом и доступным глоссарием. Покажи спорные варианты рядом с оригиналом. XML не меняй.

**Технические ошибки**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 4. Проверь теги, переменные и разметку терминалов. Найди также пустые переводы и повреждённый текст. Покажи проблемные строки без правок.

**Смысл перевода**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 4. Сравни числа, отрицания и условия с оригиналом. Объясни, где изменился смысл, а где нужен дополнительный контекст. XML не меняй.

**Варианты исправлений**

> Используй навык `mod-translation-qa`. Проверь `D:\Mods\MyMod_ru.xml` для Fallout 4. Для каждой подтверждённой ошибки покажи оригинал, текущий перевод и свой вариант. Сомнительные случаи вынеси отдельно. XML не меняй.

**Одно замечание**

> Используй навык `mod-translation-qa`. Разбери замечание `ISSUE_ID` из проверки `RUN_ID` файла `D:\Mods\MyMod_ru.xml` для Fallout 4. Сверь перевод с оригиналом и соседними записями. Если есть ошибка, предложи правку. XML не меняй.

**Сравнение двух проверок**

> Используй навык `mod-translation-qa`. Сравни проверки `OLD_RUN_ID` и `NEW_RUN_ID` для Fallout 4. Покажи, что исправлено, что осталось, какие ошибки появились и что не удалось перепроверить. XML не меняй.

</details>

## Вычитка в Windows

Скачайте [ModQA Desktop](https://github.com/VadimGlinskiy/mod-translation-qa/releases), распакуйте архив и перетащите XML в окно `ModQA.exe`. Вариант `light` использует системный WebView2, а `offline` включает его в архив.

В [Desktop](desktop/README.md) можно сравнить перевод с оригиналом, открыть соседние записи и исправить текст. Перед массовой заменой проверьте список изменений. Если XML уже открыт в редакторе, не поручайте агенту одновременно менять этот файл.

Чтобы поделиться результатами, сохраните **автономный HTML-отчёт**. Его можно открыть в браузере без установки ModQA.

## Как читать отчёт

Сначала посмотрите, сколько записей проверено и какие анализаторы были доступны. Например, если LanguageTool не запустился, грамматические ошибки могли остаться незамеченными.

| Что нашла проверка | Что делать |
|---|---|
| В оригинале есть `%s`, в переводе он пропал | Сверить подстановки и их порядок. Проверить теги, переносы и символы игрового шрифта. |
| Вместо реплики остались `?????` или английский текст | Проверить кодировку и назначение поля. Имя или внутренний код иногда нужно оставить как есть. |
| У одного предмета два названия | Сравнить их с глоссарием мода. Учесть падеж и контекст. |
| «Не менее пяти» превратилось в «не более пяти» | Сверить условие с оригиналом. Смысловые подсказки требуют вычитки. |

## Командная строка

Команда `check` читает XML и не вызывает нейросеть. Для готовой сборки замените `uv run --locked modqa` в примерах на путь к `modqa.exe`.

<details>
<summary>Установка из исходников</summary>

Понадобятся Git и uv. Выполните в PowerShell следующие команды.

```powershell
git clone https://github.com/VadimGlinskiy/mod-translation-qa.git
Set-Location mod-translation-qa
uv python install 3.12
uv sync --locked --python 3.12
```

При необходимости навык можно установить вручную из папки проекта командой `.\scripts\install-skill.ps1`.

</details>

```powershell
uv run --locked modqa check "D:\Mods\MyMod_ru.xml" --profile oblivion --all-records --report html --output ".\qa_workspace\MyMod.report.html"
```

Откройте **`qa_workspace\MyMod.report.html`** в браузере. Параметр `--all-records` включает в проверку записи с пустым переводом.

| Игра | Профиль | Игра | Профиль |
|---|---|---|---|
| Morrowind | `morrowind` | Fallout 3 | `fallout3` |
| Oblivion | `oblivion` | Fallout: New Vegas | `vegas` |
| Skyrim | `skyrim` | Fallout 4 | `fallout4` |

Для проверки грамматики нужен локальный LanguageTool и Java 17+. При первом запуске из исходников может потребоваться загрузка файлов. Флаг `--no-language-tool` отключает эту проверку. Словарь Hunspell задаётся через `--hunspell-dict "D:\Dict\ru_RU.aff"`.

<details>
<summary>Диагностика, терминология и проверка стиля</summary>

```powershell
uv run --locked modqa doctor --profile oblivion
uv run --locked modqa bdd-import "D:\Dict\Oblivion.xml" "D:\Dict\Oblivion.sqlite"
uv run --locked modqa dictionary validate --profile oblivion
```

Команда `bdd-import` принимает XML, TSV и CSV и нужна только для **своих** словарей (официальные базы всех 6 игр уже встроены в `data/<game>/BDD_*.xml.gz`). Чтобы сверить названия с отдельной базой, добавьте к `check` параметр `--bdd "D:\Dict\Oblivion.sqlite"`. Замечания о сленге и анахронизмах носят рекомендательный характер. Например, выражение «бежать впереди паровоза» стоит оценить с учётом мира игры и персонажа.

</details>

<details>
<summary>Сохранить отчёт в JSON и посмотреть предлагаемые правки</summary>

```powershell
uv run --locked modqa check "D:\Mods\MyMod_ru.xml" --profile oblivion --bdd "D:\Dict\Oblivion.sqlite" --all-records --report json --output ".\qa_workspace\MyMod.report.json" --save --quiet
uv run --locked modqa fix "D:\Mods\MyMod_ru.xml" --profile oblivion --mode safe --dry-run
```

`--save` сохраняет результат в SQLite. `--dry-run` показывает предлагаемые изменения. Без него `fix --mode safe` может изменить XML. Храните отчёты отдельно от файлов переводчика.

</details>

<details>
<summary>Получить замечание по ID без повторного анализа</summary>

```powershell
uv run --locked modqa agent summary "D:\Mods\MyMod_ru.xml" --profile oblivion --limit 50
```

Подставьте `run_id` и ID замечания из ответа вместо `RUN_ID` и `ISSUE_ID`.

```powershell
uv run --locked modqa agent summary "D:\Mods\MyMod_ru.xml" --profile oblivion --run-id "RUN_ID" --offset 50 --limit 50
uv run --locked modqa agent issue "D:\Mods\MyMod_ru.xml" --profile oblivion --run-id "RUN_ID" --issue-id "ISSUE_ID" --with-context
uv run --locked modqa agent compare --old-run "OLD_RUN_ID" --new-run "NEW_RUN_ID" --json
```

В сравнении двух проверок `new` означает новое замечание, `remaining` — сохранившееся, `resolved` — устранённое. Метка `unverified` означает, что повторная проверка не подтвердила состояние записи, например из-за отключённого анализатора.

После изменения XML получите новую сводку. Применение исправлений описано в [инструкции по патчам](docs/AGENT_API.md).

</details>

<details>
<summary>Проверить отдельную запись с помощью модели</summary>

Команда `ai review` показывает запрос перед отправкой и ждёт подтверждения. Укажите имя модели и ID записи из своего файла.

```powershell
$env:QA_AI_ENABLED = "1"
$env:QA_AI_PROVIDER = "openai-compatible"
$env:QA_AI_MODEL = "local-model"
$env:QA_AI_BASE_URL = "http://127.0.0.1:1234/v1"
uv run --locked modqa ai review "D:\Mods\MyMod_ru.xml" --record-id "INFO:0001:dialogue:NAM1:0" --profile oblivion
```

Для внешнего HTTPS-сервера дополнительно нужны `QA_AI_ALLOW_EXTERNAL=1` и API-ключ в переменной `QA_AI_API_KEY` (или заданной через `QA_AI_API_KEY_ENV`).

</details>

<details>
<summary>Собрать CLI для Windows</summary>

Скрипт собирает папку `dist\modqa\`. Укажите пути к JDK и словарю. При переносе сохраните рядом с `modqa.exe` папки `_internal`, `runtime` и `data`.

```powershell
.\packaging\build_windows.ps1 `
  -JavaHome "C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot" `
  -HunspellAff "ПУТЬ\к\ru_RU.aff"
```

| Компонент | Путь в пакете | Версия / лицензия |
|---|---|---|
| `modqa.exe` + Python runtime | `modqa.exe`, `_internal\` | `mod-translation-qa` (GPL-3.0), CPython 3.12 (PSF) |
| Eclipse Temurin JRE (урезанная) | `runtime\java\` | Java 21 (GPL-2.0 with Classpath Exception) |
| LanguageTool | `runtime\languagetool\LanguageTool-6.8\` | 6.8 (LGPL-2.1+) |
| Словарь Hunspell `ru_RU` | `data\dictionaries\ru_RU.{aff,dic}` | Поставляется пользователем (например, из `ESP-ESM Translator` / LibreOffice `ru_RU`, GPL/LGPL/MPL) |
| Морфология `pymorphy3` + словари | `_internal\pymorphy3*` | `2.0.6` (MIT) / `pymorphy3-dicts-ru 2.4` (OpenCorpora, CC BY-SA 3.0) |
| Прочие Python-зависимости | `_internal\` | `pydantic 2.14.4` (MIT), `language-tool-python 4.0.0` (GPL-3.0), `psutil` (BSD-3-Clause), `tqdm` (MIT/MPL) |

</details>

## Документация

- [Карта документации](docs/README.md) помогает выбрать документ по задаче.
- [Инструкция для агента](skills/mod-translation-qa/SKILL.md) · [Профили игр](docs/GAME_PROFILES.md) · [Отчёты и патчи](docs/AGENT_API.md)
- [Сборка Desktop](desktop/README.md) · [Протокол worker](contracts/worker/protocol.md) · [Архитектура](docs/application_architecture.md) · [Производительность](docs/performance_benchmarks.md)
- [Разработка и тесты](docs/DEVELOPMENT.md) · [Методика оценки](docs/EVALUATION_PROTOCOL.md) · [Результаты по играм](docs/EVALUATION.md)
- [История изменений](CHANGELOG.md) · [Лицензия GPL-3.0](LICENSE)

Для перевода исходного XML с английского на русский используйте [bethesda-mod-translate](https://github.com/VadimGlinskiy/bethesda-mod-translate).
