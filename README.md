# Universal Mod Translation QA

![Format](https://img.shields.io/badge/format-EET4%20XML-2f81f7?style=flat)
![Python](https://img.shields.io/badge/python-3.12-3776ab?style=flat&logo=python&logoColor=white)
![Games](https://img.shields.io/badge/games-TES%20III--V%20%7C%20Fallout%203%2FNV%2F4-d29922?style=flat)
![Mode](https://img.shields.io/badge/mode-100%25%20offline-2ea043?style=flat)
![Tests](https://img.shields.io/badge/tests-315%20passed-2ea043?style=flat)
![License](https://img.shields.io/badge/license-GPL--3.0-lightgrey?style=flat)

CLI-инструмент (`modqa`) и скилл для нейросетей ([SKILL.md](skills/mod-translation-qa/SKILL.md)), которые проверяют переведённые моды в формате EET4/XML. Достаточно одного готового XML и названия игры — интернет и LLM не нужны. Поддерживаются **Morrowind, Oblivion, Skyrim, Fallout 3, Fallout: New Vegas и Fallout 4**.

> [!IMPORTANT]
> Команда `check` никогда не меняет исходный XML. Отчёты, базы и патчи сохраняй отдельно от входного файла и за пределами папки `work/` переводчика — инструмент сам заблокирует опасные пути.

## Что проверяет

- **Полноту и структуру:** пустые и пропавшие `<TRADUIT>`, непереведённые строки, возможные пропуски при `STATUS=0`, случайные правки `ORIGINAL` и служебных полей.
- **Теги и формат:** совпадение и порядок плейсхолдеров (`%s`, `%d`, `%.0f`, `%%`, `%PCName`, `{0}`, `<Alias=...>`), HTML-теги книг (с учётом `<BR>`/`<IMG>` и буквиц), забытые маркеры вроде `[[P1]]`, переносы строк и запрещённые символы шрифта игры.
- **Порчу текста:** кириллицу, сломанную в `?????`, символы `U+FFFD`, кракозябры UTF-8/cp1251, смешение латиницы и кириллицы в одном слове.
- **Язык и смысл:** орфографию (Hunspell и локальный LanguageTool), грамматику, морфологию (`pymorphy3`), термины, единообразие, стиль, а также локальные смысловые ошибки (потерянные отрицания, расхождение чисел, перевёрнутые условия).
- **Безопасные правки и кэш:** `fix` и `agent apply-patch` проверяют хеши строк, делают бэкап и умеют откатываться; повторные прогоны кэшируются в SQLite (`qa_workspace/qa.sqlite`).

## Как работает скилл внутри

1. **Прогон 11 офлайн-анализаторов (`agent summary`).** Скрипт проверяет XML по профилю выбранной игры, сам собирает имена NPC, рас и локаций из этого же файла (чтобы не шуметь на выдуманные имена мода), сохраняет снимок прогона по `run_id` и отдаёт агенту сгруппированную сводку.
2. **Разбор с контекстом (`agent issue --with-context --run-id`).** Агент смотрит подозрительные строки вместе с оригиналом и соседними репликами диалога **без повторного запуска анализаторов** и сам отсеивает ложные срабатывания.
3. **Точечное исправление (`agent apply-patch --recheck`).** На реальные ошибки агент собирает `patch.json` с проверкой SHA-256 файла и каждой строки. Перед записью `modqa` проверяет теги, плейсхолдеры и валидность XML, сохраняет бэкап и журнал, применяет правки и тут же перепроверяет изменённые строки (при сбое откатывает).

**Где хранятся файлы:** кэш проверок — в `qa_workspace\qa.sqlite` (при флаге `--save` или `--db`), снимки `--run-id` для агента — в `%TEMP%\modqa_agent_runs\`, резервные копии и журнал правок — в `.qa_backups\` и `.qa_journal\`.

## Быстрый старт

### 1. Скачать и установить

Нужны Windows 10/11 x64, Python 3.12 и `uv`:

```powershell
git clone https://github.com/VadimGlinskiy/mod-translation-qa.git D:\Projects\mod-translation-qa
cd D:\Projects\mod-translation-qa
winget install --id=astral-sh.uv -e
uv python install 3.12
uv sync --locked --extra dev --python 3.12
```

LanguageTool включён по умолчанию (нужна Java 17+; при первом запуске скачается локальный сервер, дальше всё работает офлайн). Если Java нет — он просто пропустится, остальные проверки отработают как обычно.

### 2. Подключить скилл

Запусти скрипт установки (работает отдельно и не трогает скиллы переводчиков):

```powershell
.\scripts\install-skill.ps1
```

Либо скопируй [skills/mod-translation-qa/SKILL.md](skills/mod-translation-qa/SKILL.md) вручную в `C:\Users\ТВОЕ_ИМЯ\.agents\skills\mod-translation-qa\SKILL.md`.

### 3. Проверить перевод

**Вариант А — через агента (по умолчанию).** Напиши агенту:

```text
Проверь перевод мода по скиллу mod-translation-qa:
Файл: D:\Mods\MyMod_ru.xml
Игра: oblivion
```

Агент сам запустит `modqa`, посмотрит сводку и соседние реплики диалогов, отсеет ложные срабатывания (например, выдуманные имена из мода) и покажет реальные ошибки.

Если хочешь, чтобы агент сразу аккуратно их исправил:

```text
Проверь перевод мода по скиллу mod-translation-qa, отсей ложные срабатывания и исправь реальные ошибки через patch:
Файл: D:\Mods\MyMod_ru.xml
Игра: oblivion
```

Доступные профили игр: `morrowind`, `oblivion`, `skyrim`, `fallout3`, `vegas`, `fallout4`.

**Вариант Б — вручную из консоли.** Запусти проверку и открой HTML-отчёт в браузере:

```powershell
uv run --locked modqa check "D:\Mods\MyMod_ru.xml" --profile oblivion --report html --output ".\qa_workspace\MyMod.report.html"
```

## Основные команды

```powershell
# Список игровых профилей
uv run --locked modqa profile list

# HTML-отчёт для человека
uv run --locked modqa check "D:\Mods\MyMod_ru.xml" --profile oblivion --report html --output ".\qa_workspace\MyMod.report.html"

# JSON-отчёт (с сохранением кэша в qa_workspace\qa.sqlite через --save)
uv run --locked modqa check "D:\Mods\MyMod_ru.xml" --profile oblivion --report json --output ".\qa_workspace\MyMod.report.json" --save --quiet

# Предпросмотр безопасных автоисправлений (ничего не меняет)
uv run --locked modqa fix "D:\Mods\MyMod_ru.xml" --profile oblivion --safe --dry-run
```

<details>
<summary>Команды агента, коды выхода, portable-сборка и опциональный AI Reviewer</summary>

### Команды для агента (`modqa agent`)

```powershell
# 1. Сводка (сохраняет снимок прогона по run_id, есть пагинация)
modqa agent summary "D:\Mods\MyMod_ru.xml" --profile oblivion --limit 50 --offset 0

# 2. Следующая страница или детали замечания БЕЗ повторного прогона анализаторов
modqa agent summary "D:\Mods\MyMod_ru.xml" --run-id <RUN_ID> --limit 50 --offset 50
modqa agent issue "D:\Mods\MyMod_ru.xml" --issue-id qai_... --run-id <RUN_ID> --with-context --profile oblivion

# 3. Точечное применение проверенного патча с перепроверкой
modqa agent apply-patch "D:\Mods\MyMod_ru.xml" --patch "patch.json" --profile oblivion --recheck
```

- **Коды выхода `check`:** `0` — блокирующих ошибок нет; `2` — найдены блокирующие ошибки; `1` — ошибка запуска, XML, пути или анализатора.
- **Словарь Hunspell:** можно передать флагом `--hunspell-dict "ПУТЬ\к\ru_RU.aff"` или через переменную `QA_HUNSPELL_DICT`.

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
modqa ai review "D:\Mods\MyMod_ru.xml" --record-id "INFO:0001:dialogue:NAM1:0" --profile oblivion
```

Для внешнего HTTPS-сервера дополнительно нужны `QA_AI_ALLOW_EXTERNAL=1` и API-ключ в переменной `QA_AI_API_KEY` (или заданной через `QA_AI_API_KEY_ENV`).

</details>

## Документация

- [docs/AGENT_API.md](docs/AGENT_API.md) — JSON-контракт `modqa agent`, пагинация, `--run-id` и формат патча.
- [docs/GAME_PROFILES.md](docs/GAME_PROFILES.md) — устройство и добавление игровых профилей.
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — разработка, запуск тестов (`pytest`) и сборка.

## Переводчики модов

| Серия | Репозитории |
|---|---|
| **The Elder Scrolls** | [TES III: Morrowind](https://github.com/VadimGlinskiy/morrowind-mod-translator) · [TES IV: Oblivion](https://github.com/VadimGlinskiy/oblivion-mod-translator) · [TES V: Skyrim](https://github.com/VadimGlinskiy/skyrim-mod-translator) |
| **Fallout** | [Fallout 3](https://github.com/VadimGlinskiy/fallout3-mod-translator) · [Fallout: New Vegas](https://github.com/VadimGlinskiy/vegas-mod-translator) · [Fallout 4](https://github.com/VadimGlinskiy/fallout4-mod-translator) |

## Лицензия

[GPL-3.0](LICENSE)
