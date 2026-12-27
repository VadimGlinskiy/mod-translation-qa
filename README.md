# Mod Translation QA

Проверка русских переводов модов для **The Elder Scrolls** и **Fallout**. Программа сравнивает оригинал и перевод в XML из ESP-ESM Translator и показывает, какие строки стоит перечитать.

**[Навык для агента](skills/mod-translation-qa/SKILL.md)** · [Игровые профили](docs/GAME_PROFILES.md) · [Формат отчётов для агента](docs/AGENT_API.md)

## Проверить перевод с агентом

Достаточно передать агенту путь к XML и название игры. Агент сам найдёт или скачает этот репозиторий, прочитает инструкцию навыка, подготовит проверяльщик и разберёт результаты. Устанавливать навык и запускать команды вручную не требуется. Для первого запуска могут понадобиться доступ к сети и разрешение на установку зависимостей.

Скопируйте запрос и замените путь и игру на свои:

> Проверь русский перевод мода для Oblivion в `D:\Mods\MyMod_ru.xml`. Найди или скачай репозиторий https://github.com/VadimGlinskiy/mod-translation-qa, прочитай его `skills/mod-translation-qa/SKILL.md` и сам подготовь всё необходимое для проверки. Покажи сначала ошибки, которые могут сломать текст в игре; для спорных мест приведи оригинал и перевод. Файл не меняй.

### Примеры запросов

Каждый запрос можно отправить отдельно: замените путь и название игры на свои. Агент использует готовый XML и сохраняет результаты проверки отдельно от папки `work` переводчика.

**Проверить перевод целиком**

> Проверь русский перевод мода для Skyrim в `D:\Mods\MyMod_ru.xml` с помощью https://github.com/VadimGlinskiy/mod-translation-qa: прочитай `skills/mod-translation-qa/SKILL.md` и сам подготовь проверку. Расскажи, насколько полным был прогон, какие анализаторы не работали и что нужно исправить в первую очередь. XML не меняй.

**Проверить технические ошибки**

> Проверь перевод Fallout 4 в `D:\Mods\MyMod_ru.xml` с помощью https://github.com/VadimGlinskiy/mod-translation-qa: прочитай `skills/mod-translation-qa/SKILL.md` и сам подготовь проверку. Обрати особое внимание на пропавшие теги и подстановки, повреждённый текст и пустые переводы. Для каждого подтверждённого случая покажи оригинал и перевод. Файл не меняй.

**Разобрать смысл и названия**

> Проверь перевод Fallout: New Vegas в `D:\Mods\MyMod_ru.xml` с помощью https://github.com/VadimGlinskiy/mod-translation-qa: прочитай `skills/mod-translation-qa/SKILL.md` и сам подготовь проверку. Разбери замечания о смысле, числах и названиях: сверяй их с оригиналом и контекстом. Отдельно покажи возможные ошибки и спорные варианты. Файл не меняй.

**Подготовить предложения без правок**

> Проверь перевод Morrowind в `D:\Mods\MyMod_ru.xml` с помощью https://github.com/VadimGlinskiy/mod-translation-qa: прочитай `skills/mod-translation-qa/SKILL.md` и сам подготовь проверку. Для подтверждённых ошибок предложи исправления с оригиналом, текущим и предлагаемым переводом. Сомнительные замечания перечисли отдельно. XML пока не меняй.

**Проверить и исправить**

> Проверь перевод Oblivion в `D:\Mods\MyMod_ru.xml` с помощью https://github.com/VadimGlinskiy/mod-translation-qa: прочитай `skills/mod-translation-qa/SKILL.md` и сам подготовь проверку. Исправь подтверждённые ошибки, а спорные места оставь для моего решения. После правок повтори проверку и покажи, что изменилось и что осталось непроверенным.

**Исправить конкретное замечание**

> Разбери замечание `ISSUE_ID` в переводе Fallout 3 `D:\Mods\MyMod_ru.xml` с помощью https://github.com/VadimGlinskiy/mod-translation-qa: прочитай `skills/mod-translation-qa/SKILL.md` и сам подготовь проверку. Посмотри оригинал и контекст; если ошибка подтверждается, исправь её и перепроверь. Если контекста недостаточно, покажи варианты и не меняй строку.

**Сравнить результаты до и после**

> Сравни сохранённые результаты проверки `OLD_RUN_ID` и `NEW_RUN_ID` с помощью https://github.com/VadimGlinskiy/mod-translation-qa: прочитай `skills/mod-translation-qa/SKILL.md` и сам подготовь проверку. Покажи исправленные, оставшиеся и новые замечания, а также то, что нельзя сравнить из-за различий в проверках. XML не меняй.

## Ручной запуск

Понадобятся готовый XML и название игры. Перевод мог сделать человек или любой переводчик. Команда `check` оставляет XML без изменений и не вызывает нейросеть.

**Windows 10/11 x64.** Если уже есть папка portable-сборки, замените в команде проверки `uv run --locked modqa` на путь к `modqa.exe`. Для установки из исходников нужны Git и `uv`.

```powershell
git clone https://github.com/VadimGlinskiy/mod-translation-qa.git
Set-Location mod-translation-qa
uv python install 3.12
uv sync --locked --python 3.12
```

Чтобы заранее установить навык для агента, можно дополнительно запустить `.\scripts\install-skill.ps1` из папки проекта. Для сценария с запросом агенту выше это не требуется.

Укажите путь к переводу и замените `oblivion` на профиль своей игры.

```powershell
uv run --locked modqa check "D:\Mods\MyMod_ru.xml" --profile oblivion --all-records --report html --output ".\qa_workspace\MyMod.report.html"
```

Откройте **`qa_workspace\MyMod.report.html`** в браузере. Сначала посмотрите, сколько записей проверено и какие анализаторы были доступны. Параметр `--all-records` включает в проверку записи с пустым переводом.

| Игра | Профиль | Игра | Профиль |
|---|---|---|---|
| Morrowind | `morrowind` | Fallout 3 | `fallout3` |
| Oblivion | `oblivion` | Fallout: New Vegas | `vegas` |
| Skyrim | `skyrim` | Fallout 4 | `fallout4` |

## Как читать отчёт

| Что нашла проверка | Что делать |
|---|---|
| В оригинале есть `%s`, в переводе он пропал | Сверить подстановки и их порядок. Проверить теги, переносы и символы игрового шрифта. |
| Вместо реплики остались `?????` или английский текст | Проверить кодировку и назначение поля. Имя или внутренний код иногда нужно оставить как есть. |
| У одного предмета два названия | Сравнить их с глоссарием мода. Учесть падеж и контекст. |
| «Не менее пяти» превратилось в «не более пяти» | Сверить условие с оригиналом. Смысловые подсказки требуют вычитки. |

Для грамматики используется локальный LanguageTool. Ему нужна Java 17+, при первом запуске может потребоваться загрузка файлов. Чтобы пропустить его, добавьте `--no-language-tool`. Словарь Hunspell можно задать через `--hunspell-dict "D:\Dict\ru_RU.aff"`.

<details>
<summary>JSON, повторная проверка и просмотр исправлений</summary>

```powershell
uv run --locked modqa check "D:\Mods\MyMod_ru.xml" --profile oblivion --all-records --report json --output ".\qa_workspace\MyMod.report.json" --save --quiet
uv run --locked modqa fix "D:\Mods\MyMod_ru.xml" --profile oblivion --safe --dry-run
```

`--save` сохраняет результат в SQLite. `--dry-run` показывает предлагаемые изменения. Без него `fix --safe` может изменить XML. Храните отчёты отдельно от файлов переводчика.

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

Команда `agent compare` сравнивает два сохранённых прогона без повторного запуска анализаторов и без модели. Она различает `new`, `remaining`, `resolved` и `unverified` (например, если анализатор был отключён или прогон был частичным), а также повторные срабатывания внутри одной записи с учётом контекста и файла.

После изменения XML получите новую сводку. Применение исправлений описано в [инструкции по патчам](docs/AGENT_API.md).

</details>

<details>
<summary>Сборка для Windows и дополнительная проверка моделью</summary>

### Portable-сборка (`dist\modqa\`)

Скрипт `packaging/build_windows.ps1` собирает автономную папку `dist\modqa\` — на другом ПК не нужно ставить Python, `uv` или Java:

| Компонент | Путь в пакете | Версия / лицензия |
|---|---|---|
| `modqa.exe` + Python runtime | `modqa.exe`, `_internal\` | `mod-translation-qa 0.1.0` (GPL-3.0), CPython 3.12 (PSF) |
| Eclipse Temurin JRE (урезанная) | `runtime\java\` | Java 21 (GPL-2.0 with Classpath Exception) |
| LanguageTool | `runtime\languagetool\LanguageTool-6.8\` | 6.8 (LGPL-2.1+) |
| Словарь Hunspell `ru_RU` | `data\dictionaries\ru_RU.{aff,dic}` | Поставляется пользователем (например, из `ESP-ESM Translator` / LibreOffice `ru_RU`, GPL/LGPL/MPL) |
| Морфология `pymorphy3` + словари | `_internal\pymorphy3*` | `2.0.6` (MIT) / `pymorphy3-dicts-ru 2.4` (OpenCorpora, CC BY-SA 3.0) |
| Прочие Python-зависимости | `_internal\` | `pydantic 2.14.4` (MIT), `language-tool-python 4.0.0` (GPL-3.0), `psutil` (BSD-3-Clause), `tqdm` (MIT/MPL) |

- **Сеть и офлайн-работа:** при первом запуске из исходников `language-tool-python` может скачать архив LanguageTool 6.8. В готовой portable-папке `runtime\languagetool\LanguageTool-6.8\` уже включён — после кэширования или в portable-сборке все 11 анализаторов работают **полностью без внешней сети** (AI Reviewer выключен по умолчанию). При отсутствии Java или LanguageTool остальные проверки продолжают работу, а неполнота явно отражается в `coverage.analyzers`.

```powershell
.\packaging\build_windows.ps1 `
  -JavaHome "C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot" `
  -HunspellAff "ПУТЬ\к\ru_RU.aff"
```

Запуск: `.\dist\modqa\modqa.exe check "ПУТЬ\к\mod.xml" --profile oblivion` (папки `_internal`, `runtime` и `data` должны лежать рядом с `modqa.exe`).

### Опциональный AI Reviewer

Выключен по умолчанию и никогда не вызывается из `check`. Запускается вручную для одной записи, показывает точный запрос и ждёт подтверждения перед отправкой:

```powershell
$env:QA_AI_ENABLED = "1"
$env:QA_AI_PROVIDER = "openai-compatible"
$env:QA_AI_MODEL = "local-model"
$env:QA_AI_BASE_URL = "http://127.0.0.1:1234/v1"
uv run --locked modqa ai review "D:\Mods\MyMod_ru.xml" --record-id "INFO:0001:dialogue:NAM1:0" --profile oblivion
```

Для внешнего HTTPS-сервера дополнительно нужны `QA_AI_ALLOW_EXTERNAL=1` и API-ключ в переменной `QA_AI_API_KEY` (или заданной через `QA_AI_API_KEY_ENV`).

</details>

[Разработка и тесты](docs/DEVELOPMENT.md) · [Оценка точности](docs/EVALUATION_PROTOCOL.md) · [GPL-3.0](LICENSE)

---

**Переводчики для игр:**

[Oblivion](https://github.com/VadimGlinskiy/oblivion-mod-translator) · [Morrowind](https://github.com/VadimGlinskiy/morrowind-mod-translator) · [Skyrim](https://github.com/VadimGlinskiy/skyrim-mod-translator) · [Fallout 3](https://github.com/VadimGlinskiy/fallout3-mod-translator) · [Fallout: New Vegas](https://github.com/VadimGlinskiy/vegas-mod-translator) · [Fallout 4](https://github.com/VadimGlinskiy/fallout4-mod-translator)
