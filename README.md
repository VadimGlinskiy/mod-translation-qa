# Mod Translation QA

Проверка русских переводов модов для **The Elder Scrolls** и **Fallout**. Программа сравнивает оригинал и перевод в XML из ESP-ESM Translator и показывает, какие строки стоит перечитать.

**[Навык для агента](skills/mod-translation-qa/SKILL.md)** · [Игровые профили](docs/GAME_PROFILES.md) · [Формат отчётов для агента](docs/AGENT_API.md)

## Проверить один файл

Понадобятся готовый XML и название игры. Перевод мог сделать человек или любой переводчик. Команда `check` оставляет XML без изменений и не вызывает нейросеть.

**Windows 10/11 x64.** Если уже есть папка portable-сборки, замените в команде проверки `uv run --locked modqa` на путь к `modqa.exe`. Для установки из исходников нужны Git и `uv`.

```powershell
git clone https://github.com/VadimGlinskiy/mod-translation-qa.git
Set-Location mod-translation-qa
uv python install 3.12
uv sync --locked --python 3.12
```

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

## Разобрать замечания с агентом

Из папки проекта выполните `.\scripts\install-skill.ps1`. Навык устанавливается отдельно от переводчиков. Откройте проект в агенте и попросите его проверить файл.

> Проверь перевод для Oblivion в `D:\Mods\MyMod_ru.xml` по навыку `mod-translation-qa`. Покажи сначала ошибки, которые могут сломать текст в игре. Для спорных мест приведи оригинал и перевод. Файл не меняй.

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
```

После изменения XML получите новую сводку. Применение исправлений описано в [инструкции по патчам](docs/AGENT_API.md).

</details>

<details>
<summary>Сборка для Windows и дополнительная проверка моделью</summary>

### Portable-сборка (`dist\modqa\`)

Скрипт `packaging/build_windows.ps1` собирает автономную папку `dist\modqa\` (`modqa.exe`, Python, урезанная Java 21, LanguageTool 6.8 и Hunspell) — на другом ПК не нужно ставить Python, `uv` или Java:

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

[Oblivion](https://github.com/VadimGlinskiy/oblivion-mod-translator) · [Morrowind](https://github.com/VadimGlinskiy/morrowind-mod-translator) · [Skyrim](https://github.com/VadimGlinskiy/skyrim-mod-translator) · [Fallout 3](https://github.com/VadimGlinskiy/fallout3-mod-translator) · [Fallout: New Vegas](https://github.com/VadimGlinskiy/vegas-mod-translator) · [Fallout 4](https://github.com/VadimGlinskiy/fallout4-mod-translator)
