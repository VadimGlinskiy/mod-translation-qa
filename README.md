# Universal Mod Translation QA

Независимая проверка переведённых модов в формате EET4/XML. Достаточно одного готового XML и профиля игры — переводчик, интернет и LLM не требуются. Поддерживаются Morrowind, Oblivion, Skyrim, Fallout 3, Fallout: New Vegas и Fallout 4.

## Что проверяет

- **Полнота и структура:** отсутствующие поля/теги `TRADUIT`, пустые/пробельные/состоящие только из тегов переводы (проверяются до фильтра `only_translated`, не отправляются в языковые сервисы), возможные пропуски при `STATUS=0`, сравнение с контрольным экспортом (удалённые/добавленные записи, изменение `ORIGINAL` и служебных полей).
- **Форматирование и теги:** точное совпадение плейсхолдеров (`%s`, `%d`, `%.0f`, `%%`, `%PCName`, `{0}`, `<Alias=...>`), порядок позиционных `%s`/`%d`, вложенность HTML-тегов книг (с допуском одиночных `<BR>`/`<IMG>` и локализованных буквиц `Book_rus/fancy_font`), остаточные маркеры вроде `[[P1]]`, переносы строк и запрещённые глифы шрифта игры.
- **Порча текста:** замена кириллицы на `?????`, символ замены Unicode (`U+FFFD`), кракозябры UTF-8/cp1251, смешение латиницы и кириллицы внутри слова.
- **Язык и смысл:** орфография (Hunspell / LanguageTool), грамматика, морфология (`pymorphy3`), терминология, единообразие, стиль, локальная семантика без LLM (числа, отрицания, смена направления условия и действия), сюжетный контекст (`context_plot`) и игровые правила профиля.
- **Безопасность:** `check` никогда не меняет XML; пути отчётов, БД и экспорта защищены от совпадения с исходниками и от записи внутрь `work/` переводчика; AutoFix (`safe` / `review` / `ai`) и `agent apply-patch` проверяют хеши и диапазоны, сохраняют резервную копию и журнал и умеют откатываться.
- **Повторные прогоны:** SQLite-кэш записей с инвалидацией по профилю, правилам, словарям и комментариям; кэш прогонов для `modqa agent` по `--run-id` и постраничная выдача `--offset`/`--limit`; локальные решения редактора (`DecisionStore`) и сравнение прогонов (`new` / `remaining` / `resolved` / `unverified`).

## Установка

Нужны Windows 10/11 x64, Python 3.12 и `uv`:

```powershell
winget install --id=astral-sh.uv -e
uv python install 3.12
uv sync --locked --extra dev --python 3.12
```

LanguageTool включён по умолчанию (нужна Java 17+; при первом запуске скачается локальный сервер, дальше работает офлайн). Если Java или сервер недоступны, LanguageTool пропускается, а остальные проверки продолжаются. Словарь Hunspell (`.aff`/`.dic`) можно передать через `--hunspell-dict "ПУТЬ\к\ru_RU.aff"`.

### Portable-сборка для Windows (`dist\modqa\`)

Скрипт `packaging/build_windows.ps1` собирает автономную папку `dist\modqa\` (`modqa.exe`, Python runtime, урезанная Java 21, LanguageTool 6.8 и словарь Hunspell) — на целевом ПК не нужно ставить Python, `uv` или Java:

```powershell
.\packaging\build_windows.ps1 `
  -JavaHome "C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot" `
  -HunspellAff "ПУТЬ\к\ru_RU.aff"
```

Запуск: `.\dist\modqa\modqa.exe check "ПУТЬ\к\mod.xml" --profile oblivion` (папки `_internal`, `runtime` и `data` должны лежать рядом с `modqa.exe`).

## Основные команды

### Проверка готового XML

```powershell
uv run --locked modqa profile list
uv run --locked modqa check "D:\Mods\MyMod.ru.xml" --profile oblivion --report html --output ".\qa_workspace\MyMod.report.html"
uv run --locked modqa check "D:\Mods\MyMod.ru.xml" --profile oblivion --report json --output ".\qa_workspace\MyMod.report.json" --quiet
```

- Отчёты и БД всегда сохраняйте отдельно от входного XML и за пределами каталога `work` переводчика.
- В отчёте (JSON и сводке агента) выводится `coverage` по файлам и анализаторам (`execution`, `scope`, `complete_check`, `limitations`). Полный статус `passed` выдаётся только при завершённом полном проходе без пропусков и сбоев.
- Коды возврата `check`: `0` — нет блокирующих ошибок; `2` — найдены блокирующие ошибки (`failed` / `issues_found`); `1` — ошибка запуска, разбора XML, коллизия пути или сбой анализатора.

### Предпросмотр автоисправлений

```powershell
uv run --locked modqa fix "D:\Mods\MyMod.ru.xml" --profile oblivion --safe --dry-run
```

Если нужен внешний экспорт предложений (`--export-patch`), указывайте путь вне каталога `work/` переводчика.

### Интерфейс для агента и отдельный Skill

```powershell
# 1. Сводка (сохраняет снимок прогона по run_id, поддерживает пагинацию)
modqa agent summary "D:\Mods\MyMod.ru.xml" --profile oblivion --limit 50 --offset 0

# 2. Следующая страница или детали замечания БЕЗ повторного запуска анализаторов
modqa agent summary "D:\Mods\MyMod.ru.xml" --run-id <RUN_ID> --limit 50 --offset 50
modqa agent issue "D:\Mods\MyMod.ru.xml" --issue-id qai_... --run-id <RUN_ID> --with-context --profile oblivion

# 3. Точечное применение проверенного патча
modqa agent apply-patch "D:\Mods\MyMod.ru.xml" --patch "patch.json" --profile oblivion --recheck
```

Установить отдельный QA Skill (не заменяет переводческие скиллы):

```powershell
.\scripts\install-skill.ps1
```

### Опциональный AI Reviewer

AI-проверка выключена по умолчанию и никогда не вызывается из `check`. Запускается вручную на одной выбранной записи, показывает точный запрос и ждёт подтверждения перед отправкой:

```powershell
$env:QA_AI_ENABLED = "1"
$env:QA_AI_PROVIDER = "openai-compatible"
$env:QA_AI_MODEL = "local-model"
$env:QA_AI_BASE_URL = "http://127.0.0.1:1234/v1"
modqa ai review "D:\Mods\MyMod.ru.xml" --record-id "INFO:0001:dialogue:NAM1:0" --profile oblivion
```

Для внешнего HTTPS-сервера дополнительно нужны `QA_AI_ALLOW_EXTERNAL=1` и API-ключ в переменной из `QA_AI_API_KEY_ENV` (по умолчанию `QA_AI_API_KEY`).

## Документация

- [docs/AGENT_API.md](docs/AGENT_API.md) — JSON-контракт `modqa agent`, пагинация, `--run-id` и схема патча.
- [docs/GAME_PROFILES.md](docs/GAME_PROFILES.md) — устройство и добавление игровых профилей.
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — разработка, тесты (`pytest`) и сборка.
