# Universal Mod Translation QA

Универсальный контроль качества переводов игровых модификаций. Первый профиль — TES III: Morrowind, формат EET4/XML.

## Что уже есть

- потоковый парсер EET4/XML с сохранением точных смещений записей;
- безопасная запись только целевого фрагмента `TRADUIT` с сохранением BOM, CRLF, порядка и служебных полей;
- профили игр на YAML (Morrowind);
- анализаторы: технический, орфография, грамматика, морфология, терминология, единообразие, стиль, семантика, игровые правила;
- AutoFix с уровнями `safe`, `review`, `ai`, резервной копией, журналом и откатом;
- JSON/HTML/консольные отчёты;
- CLI и Python API;
- SQLite-история проверок и исправлений.

## Установка

Нужны Windows 10/11 x64, CPython 3.12.x и `uv`. Если `uv` ещё не установлен, откройте PowerShell и выполните:

```powershell
winget install --id=astral-sh.uv -e
```

После установки откройте новое окно PowerShell и проверьте `uv --version`. Затем из корня проекта установите управляемый Python 3.12 и зависимости:

```powershell
uv python install 3.12
uv sync --locked --extra dev --python 3.12
```

Другие способы установки `uv` описаны в [официальной документации](https://docs.astral.sh/uv/getting-started/installation/).

`uv.lock` фиксирует версии прямых и транзитивных зависимостей. После первоначальной установки окружение можно запускать без сети, если пакеты уже есть в локальном кэше.

LanguageTool включён по умолчанию. Нужна Java 17+; при первом использовании `language_tool_python` скачает локальный сервер, поэтому для первоначальной настройки нужен интернет. Затем сервер хранится в кэше и доступен офлайн. Чтобы скачать заранее, выполните:

```powershell
uv run --locked python -c "import language_tool_python; tool = language_tool_python.LanguageTool('ru-RU'); tool.close()"
```

Если Java или сервер недоступны, LanguageTool пропускается, а остальные проверки продолжаются. Hunspell использует отдельные файлы словаря `.aff` и `.dic`; например, укажите `D:\Projects\ESP\Dictionaries\ru_RU.aff` через `--hunspell-dict`. Файлы уже есть в каталоге `D:\Projects\ESP\Dictionaries`, скачивать их не нужно.

## Portable-сборка для Windows

Скрипт `packaging/build_windows.ps1` собирает `dist\modqa\modqa.exe` вместе с Python-зависимостями, Java runtime, LanguageTool 6.8 и переданной парой словарей Hunspell. Для сборки нужны dev-окружение проекта, JDK 21 с `jlink.exe` и локальный кэш LanguageTool. На компьютере, где запускают готовую папку, Python, `uv` и Java устанавливать не нужно. Launcher автоматически задаёт временный каталог для внутреннего Java-сокета, поэтому вручную настраивать `JAVA_TOOL_OPTIONS` не требуется.

```powershell
.\packaging\build_windows.ps1 `
  -JavaHome "C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot" `
  -HunspellAff "D:\Projects\ESP\Dictionaries\ru_RU.aff"
```

Запуск из папки проекта:

```powershell
.\dist\modqa\modqa.exe check "D:\path\to\mod.xml" --profile morrowind
```

Чтобы вызывать команду как `modqa` из любого каталога, добавьте `dist\modqa` в `PATH`. Готовая сборка содержит сторонние runtime-файлы и словарь; перед публичным распространением проверьте условия их лицензий.

## Быстрый старт

```powershell
uv run --locked modqa version
uv run --locked modqa profile list
uv run --locked modqa check "D:\Projects\ESP\morriwnd\00 Core\TR_Mainland_D6BB02AC.xml" --profile morrowind --report json --output report.json
uv run --locked modqa check mod.xml --analyzers technical,terminology --only-translated
uv run --locked modqa fix mod.xml --safe --dry-run
```

## Документация

- [docs/STAGE0_RESEARCH.md](docs/STAGE0_RESEARCH.md) — исследование и архитектурные решения.
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — установка и разработка.
- [docs/GAME_PROFILES.md](docs/GAME_PROFILES.md) — создание игрового профиля.

## Статус

Релиз 1.0 охватывает независимый офлайн-движок, локальные языковые проверки, профили Morrowind и Oblivion и отдельный QA Skill. AI Reviewer, модельная семантическая проверка и остальные игровые профили вынесены в последующие этапы. Движок не обещает стопроцентной грамотности: качество измеряется на тестовом корпусе.
