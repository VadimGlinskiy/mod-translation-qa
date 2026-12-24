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

Поддерживается Windows 10/11 x64 и CPython 3.12.x. Проверено на Python 3.12.10.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

LanguageTool включён по умолчанию. Нужна Java 21+ и однократная загрузка локального сервера; после кэширования проверка работает офлайн. Если Java или сервер недоступны, этот анализатор пропускается, остальные проверки продолжаются.
Hunspell-словарь русского языка не входит в репозиторий: укажите путь к `ru_RU.aff/.dic` через `--hunspell-dict`.

## Быстрый старт

```powershell
modqa version
modqa profile list
modqa check "D:\Projects\ESP\morriwnd\00 Core\TR_Mainland_D6BB02AC.xml" --profile morrowind --report json --output report.json
modqa check mod.xml --analyzers technical,terminology --only-translated
modqa fix mod.xml --safe --dry-run
```

## Документация

- `docs/STAGE0_RESEARCH.md` — исследование реальных файлов и архитектурный план.
- `docs/ARCHITECTURE.md` — устройство движка.
- `docs/API.md` — Python API и JSON-отчёт.
- `docs/CONFIGURATION.md` — конфигурация и профили.
- `docs/GAME_PROFILES.md` — как добавить игру.
- `docs/DEVELOPMENT.md` — тесты и разработка.

## Статус

Релиз 1.0 охватывает независимый офлайн-движок, локальные языковые проверки, профили Morrowind и Oblivion и отдельный QA Skill. AI Reviewer, модельная семантическая проверка и остальные игровые профили вынесены в последующие этапы. Движок не обещает стопроцентной грамотности: качество измеряется на тестовом корпусе.
