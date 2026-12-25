# Universal Mod Translation QA

![Format](https://img.shields.io/badge/format-EET4%20XML-2f81f7?style=flat)
![Python](https://img.shields.io/badge/python-3.12-3776ab?style=flat&logo=python&logoColor=white)
![Games](https://img.shields.io/badge/games-TES%20III--V%20%7C%20Fallout%203%2FNV%2F4-d29922?style=flat)
![Mode](https://img.shields.io/badge/mode-100%25%20offline-2ea043?style=flat)
![Tests](https://img.shields.io/badge/tests-309%20passed-2ea043?style=flat)
![License](https://img.shields.io/badge/license-GPL--3.0-lightgrey?style=flat)

Независимая проверка переведённых модов в формате EET4/XML. Достаточно одного готового XML и профиля игры — переводчик, интернет и LLM не нужны. Поддерживаются **Morrowind, Oblivion, Skyrim, Fallout 3, Fallout: New Vegas и Fallout 4**.

> [!IMPORTANT]
> Команда `check` никогда не меняет исходный XML. Отчёты, базы и патчи сохраняйте отдельно от входного файла и за пределами папки `work/` переводчика — инструмент сам заблокирует опасные пути.

## Что проверяет

- **Полнота и структура:** отсутствующие теги `TRADUIT`, пустые или состоящие только из тегов переводы, возможные пропуски при `STATUS=0`, сравнение с контрольным экспортом (удалённые/добавленные записи, порча `ORIGINAL` и служебных полей).
- **Теги и форматирование:** точное совпадение и порядок плейсхолдеров (`%s`, `%d`, `%.0f`, `%%`, `%PCName`, `{0}`, `<Alias=...>`), вложенность HTML-тегов книг (с учётом `<BR>`/`<IMG>` и буквиц `Book_rus/fancy_font`), остаточные маркеры вроде `[[P1]]`, переносы строк и запрещённые символы шрифта игры.
- **Порча текста:** замена кириллицы на `?????`, символ замены Unicode (`U+FFFD`), кракозябры UTF-8/cp1251, смешение латиницы и кириллицы в одном слове.
- **Язык и смысл:** орфография (Hunspell / LanguageTool), грамматика, морфология (`pymorphy3`), терминология, единообразие, стиль, локальная семантика без LLM (числа, отрицания, направление условия/действия) и сюжетный контекст.
- **Безопасные правки и кэш:** `fix` и `agent apply-patch` проверяют хеши и диапазоны, делают бэкап и умеют откатываться; повторные прогоны кэшируются в SQLite, а запросы агента по `--run-id` не перезапускают анализаторы.

## Быстрый старт

Нужны Windows 10/11 x64, Python 3.12 и `uv`:

```powershell
winget install --id=astral-sh.uv -e
uv python install 3.12
uv sync --locked --extra dev --python 3.12
```

LanguageTool включён по умолчанию (нужна Java 17+; при первом запуске скачается локальный сервер, дальше всё работает офлайн). Если Java нет, LanguageTool пропустится, остальные проверки отработают как обычно. Словарь Hunspell можно передать через `--hunspell-dict "ПУТЬ\к\ru_RU.aff"`.

## Основные команды

### Проверка готового XML

```powershell
# Список игровых профилей
uv run --locked modqa profile list

# HTML-отчёт для человека
uv run --locked modqa check "D:\Mods\MyMod.ru.xml" --profile oblivion --report html --output ".\qa_workspace\MyMod.report.html"

# Компактный JSON-отчёт
uv run --locked modqa check "D:\Mods\MyMod.ru.xml" --profile oblivion --report json --output ".\qa_workspace\MyMod.report.json" --quiet
```

- В отчёте выводится `coverage` по файлам и анализаторам (`execution`, `scope`, `complete_check`, `limitations`). Статус `passed` ставится только при полном проходе без пропусков и сбоев.
- **Коды выхода `check`:** `0` — блокирующих ошибок нет; `2` — найдены блокирующие ошибки; `1` — ошибка запуска, XML, пути или анализатора.

### Предпросмотр автоисправлений

```powershell
uv run --locked modqa fix "D:\Mods\MyMod.ru.xml" --profile oblivion --safe --dry-run
```

Если экспортируете предложения через `--export-patch`, указывайте путь вне папки `work/` переводчика.

### Режим для агента и отдельный Skill

```powershell
# 1. Сводка (сохраняет снимок прогона по run_id, есть пагинация)
modqa agent summary "D:\Mods\MyMod.ru.xml" --profile oblivion --limit 50 --offset 0

# 2. Следующая страница или детали замечания БЕЗ повторного прогона анализаторов
modqa agent summary "D:\Mods\MyMod.ru.xml" --run-id <RUN_ID> --limit 50 --offset 50
modqa agent issue "D:\Mods\MyMod.ru.xml" --issue-id qai_... --run-id <RUN_ID> --with-context --profile oblivion

# 3. Точечное применение проверенного патча с перепроверкой
modqa agent apply-patch "D:\Mods\MyMod.ru.xml" --patch "patch.json" --profile oblivion --recheck
```

Установить QA-скилл (работает отдельно и не заменяет переводческие скиллы):

```powershell
.\scripts\install-skill.ps1
```

<details>
<summary>Portable-сборка для Windows и опциональный AI Reviewer</summary>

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
modqa ai review "D:\Mods\MyMod.ru.xml" --record-id "INFO:0001:dialogue:NAM1:0" --profile oblivion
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
