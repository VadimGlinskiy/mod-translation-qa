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

Нужны Windows 10/11 x64, CPython 3.12.x и `uv`. Установите `uv`, а если CPython 3.12 ещё не установлен — выполните `uv python install 3.12`. Затем из корня проекта:

```powershell
uv sync --locked --extra dev
```

`uv.lock` фиксирует версии прямых и транзитивных зависимостей. После первоначальной установки окружение можно запускать без сети, если пакеты уже есть в локальном кэше.

LanguageTool включён по умолчанию. Нужна Java 21+ и однократная загрузка локального сервера; после кэширования проверка работает офлайн. Если Java или сервер недоступны, этот анализатор пропускается, остальные проверки продолжаются.
Hunspell-словарь русского языка не входит в репозиторий: укажите путь к `ru_RU.aff/.dic` через `--hunspell-dict`.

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
