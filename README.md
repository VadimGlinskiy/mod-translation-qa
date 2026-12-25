# Universal Mod Translation QA

Универсальный контроль качества переводов игровых модификаций в формате EET4/XML. Есть профили Morrowind, Oblivion, Skyrim, Fallout 3, Fallout: New Vegas и Fallout 4.

## Что уже есть

- потоковый парсер EET4/XML с сохранением точных смещений записей;
- безопасная запись только целевого фрагмента `TRADUIT` с сохранением BOM, CRLF, порядка и служебных полей;
- игровые профили на YAML для шести игр;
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

Скрипт `packaging/build_windows.ps1` создаёт папку `dist\modqa\`. Это готовая portable-сборка для Windows 10/11 x64: на компьютере, где её запускают, отдельно устанавливать Python, `uv`, Java или LanguageTool не нужно.

### Что входит в текущую сборку

| Компонент | Путь в папке сборки | Назначение |
| --- | --- | --- |
| CLI `modqa` | `modqa.exe` | Запускает команды `modqa check`, `modqa fix`, `modqa profile` и другие. |
| Python runtime и зависимости | `_internal` и `modqa.exe` | Включает CPython 3.12, код QA Engine, `pymorphy3` с `pymorphy3_dicts_ru`, `spylls`, `pydantic`, `PyYAML`, `Typer`, `RapidFuzz`, клиент LanguageTool и их Python-зависимости. |
| Java runtime | `runtime\java` | Урезанный runtime Java 21, собранный через `jlink`; используется локальным LanguageTool. |
| LanguageTool | `runtime\languagetool\LanguageTool-6.8` | Локальный грамматический проверяющий сервер версии 6.8 с языковыми правилами. |
| Hunspell | `data\dictionaries\ru_RU.aff` и `ru_RU.dic` | Русский словарь проверки орфографии. В текущую сборку включён; при сборке его добавляет параметр `-HunspellAff`. |

Текущая проверенная сборка содержит 2 513 файлов и занимает около 541,9 МиБ. В ней нет весов нейросетей, пользовательских XML модов или данных конкретного перевода. Если переносишь сборку на другой компьютер, скопируй `dist\modqa\` из репозитория в любое место назначения, например `C:\Tools\modqa\`. Рядом с `modqa.exe` должны остаться папки `_internal`, `runtime` и `data`, которые ему нужны для запуска. Если используешь сборку на том же компьютере, перемещать её не нужно.

Из библиотек ТЗ `pymorphy3` и `spylls` уже входят в MVP и сборку; Hunspell-словарь является отдельным файлом данных. `Natasha` и `razdel` отложены как необязательное расширение после оценки качества. `sentence-transformers` и его модель не входят в 1.0; это пункт P2.

При сборке нужны dev-окружение проекта на Python 3.12, JDK 21 с `jlink.exe`, локальный кэш LanguageTool 6.8 и, если нужен Hunspell, пара файлов `.aff`/`.dic`. Portable launcher сам задаёт временный каталог для внутреннего Java-сокета; вручную настраивать `JAVA_TOOL_OPTIONS` для готовой сборки не требуется.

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
uv run --locked modqa check "D:\Projects\ModWork\Girls" --profile morrowind --chunk-pattern "girls-*.xml" --report html --output report.html
uv run --locked modqa check mod.xml --analyzers technical,terminology --only-translated
uv run --locked modqa fix mod.xml --safe --dry-run
uv run --locked modqa fix mod.xml --safe --export-patch "work\MyMod\out\qa_fixes.json"
```

`--export-patch` writes a translator-compatible `out/*.json` patch: XML record indices map to complete updated translations. The source XML stays unchanged, and the translator's normal `apply` can merge the patch with other pending `out/*.json` files.

AutoFix writes only translation text. It does not invoke the translator's `--force` mode or change EET `STATUS` values.

`--chunk-pattern` groups versioned XML filenames by a stable prefix. For example, `girls-*.xml` gives files such as `girls-7441178D.xml` the filter label `girls`; the full filename and its ID remain in each finding's details. Repeat the option to add more groups.

## Интерфейс для агента и отдельный Skill

Команды `modqa agent` возвращают JSON и позволяют агенту запрашивать только сводку и контекст выбранной записи:

```powershell
modqa agent summary "D:\path\to\mod.xml" --profile morrowind
modqa agent issue "D:\path\to\mod.xml" --issue-id qai_... --with-context --profile morrowind
modqa agent apply-patch "D:\path\to\mod.xml" --patch "patch.json" --profile morrowind --recheck
```

Применение патча требует `--recheck`. QA сверяет хеш файла и перевода, ID записи, диапазоны правок, плейсхолдеры, XML и кодировку. Сначала проверяет временную копию, затем записывает правку с резервной копией и журналом и проверяет изменённые записи повторно. Небезопасный или устаревший патч отклоняется.

Канонический Skill хранится в `skills/mod-translation-qa/` и не копирует Python-анализаторы. Установить его отдельно от игровых Translator Skills в пользовательский каталог Codex можно так:

```powershell
.\scripts\install-skill.ps1
```

Установщик копирует Skill в `$env:USERPROFILE\.agents\skills\mod-translation-qa`. Чтобы установить его для конкретного проекта, укажите `-Scope Project -ProjectRoot "D:\path\to\project"`. Если такая папка уже существует, установщик остановится и сохранит её без изменений.

Полная схема патча и порядок команд описаны в [docs/AGENT_API.md](docs/AGENT_API.md). Подтверждённые решения пользователя и источники для них записываются в [docs/QA_DECISIONS.md](docs/QA_DECISIONS.md). После изменения словаря проверяйте его командой `modqa dictionary validate --profile <game>`.

## Сюжетный и AI-анализ

Локальный `context_plot` использует только явные данные из `PLOT_SUMMARY.md`, глоссариев, профиля и `COMMENTAIRE`; каждое замечание указывает источники. Он сверяет пол говорящего с явными формами первого лица, конфликтующие метаданные, а также имя персонажа или фракцию, если в оригинале и переводе явно обнаружены разные известные сущности. Для контекста персонажа можно задать строку `- Ada | gender: female | faction: Mages Guild | role: healer` под разделом `## Персонажи`. Быстрый `semantic` анализ сравнивает длину, числа, предложения и признаки отрицания. Стилистические и смысловые находки остаются рекомендациями без AutoFix.

AI Reviewer выключен по умолчанию и вызывается отдельно для одной записи, уже отмеченной локальными анализаторами. Например, для локального OpenAI-compatible сервера в PowerShell:

```powershell
$env:QA_AI_ENABLED = "1"
$env:QA_AI_PROVIDER = "openai-compatible"
$env:QA_AI_MODEL = "local-model"
$env:QA_AI_BASE_URL = "http://127.0.0.1:1234/v1"
modqa ai review "D:\path\to\mod.xml" --record-id "INFO:0001:dialogue:NAME:-1" --profile oblivion
```

Перед каждым незакэшированным запросом CLI показывает endpoint и точное тело запроса, затем ждёт подтверждения пользователя. Внешний HTTPS endpoint дополнительно требует `QA_AI_ALLOW_EXTERNAL=1` и ключ в переменной, указанной `QA_AI_API_KEY_ENV` (по умолчанию `QA_AI_API_KEY`); ключ передаётся отдельно в заголовке HTTP `Authorization`. В тело запроса входят одна запись и ограниченные локальные замечания/контекст; полный XML, путь и соседние записи не включаются. Для локального endpoint заголовок авторизации не добавляется. Результат проверяется по строгой JSON-схеме, сохраняется локально в SQLite-кэше и никогда не применяется автоматически.

`sentence-transformers` не входит в 1.0: решение и критерии пересмотра описаны в [docs/STAGE9_ANALYSIS.md](docs/STAGE9_ANALYSIS.md).

## Документация

- [docs/CROSS_CUTTING_RULES.md](docs/CROSS_CUTTING_RULES.md) — сквозные гарантии, их тесты и оставшиеся границы оценки качества.
- [docs/STAGE0_RESEARCH.md](docs/STAGE0_RESEARCH.md) — исследование и архитектурные решения.
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — установка и разработка.
- [docs/GAME_PROFILES.md](docs/GAME_PROFILES.md) — создание игрового профиля.
- [docs/STAGE10_ACCEPTANCE.md](docs/STAGE10_ACCEPTANCE.md) — производительность, регрессия, portable smoke-проверка и незакрытые критерии выпуска.

## Статус

Движок поддерживает отдельный EET-адаптер для рабочих папок переводчиков Morrowind, Oblivion, Skyrim, Fallout 3, New Vegas и Fallout 4. Профиль выбирается параметром `--profile`: `morrowind`, `oblivion`, `skyrim`, `fallout3`, `vegas` или `fallout4`. AI Reviewer остаётся отдельной необязательной командой; модельный анализ не участвует в стандартном запуске QA. Качество анализаторов измеряется на тестовых корпусах; отчёт требует ручной проверки вероятных замечаний.
