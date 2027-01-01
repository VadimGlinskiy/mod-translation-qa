# ModQA Desktop (Rust + Tauri 2)

Нативная Windows-оболочка для вычитки и исправления переводов EET/XML поверх существующего Python-движка `mod-translation-qa` (`modqa worker --stdio`).

- Без локального HTTP-сервера, браузера, `.NET`, `Node.js` и обязательного сборщика фронтенда (`vanilla HTML/CSS/JS`).
- Все правила анализа, парсеры/писатели XML, SQLite и решения `.qa_decisions.json` остаются в Python (`src/mod_translation_qa/`).

## Быстрый старт (пользователь)

1. Распакуйте portable-архив:
   - `ModQA-Desktop-light-win-x64.zip` — использует системный WebView2 (Windows 10/11).
   - `ModQA-Desktop-offline-win-x64.zip` — включает `WebView2Runtime/` для полностью офлайн-машин / LTSC.
2. Запустите `ModQA.exe` (или перетащите `.xml` прямо на EXE / в окно программы).
3. По умолчанию выбран безопасный режим **«Работа с копией»** (`*_qa_copy.xml`), исходный файл не изменяется.
4. Выберите профиль игры и пресет (`Быстрая`, `Рекомендуемая`, `Полная`, `Терминология`, `Литературная вычитка`, `Перед релизом`) → **«Проверить»**.

### Горячие клавиши
- `Ctrl+O` — открыть XML
- `Ctrl+H` — безопасная массовая замена (пропускает скрипты `SCPT`/`SCTX`/`SCDA`, требует предпросмотра)
- `/` — поиск по замечаниям (`Esc` — очистить / закрыть панель)
- `J` / `K` — следующая / предыдущая карточка (или шаг в режиме **«Вычитка»**)
- `E` — открыть редактор выбранной карточки
- `?` — показать/скрыть справку

## Восстановление и внешние изменения
- **Каждое сохранение** создаёт резервную копию в `.qa_backups/` и запись в `.qa_journal/`.
- Кнопка **«Отменить»** / **«Отменить пакет»** выполняет пооперационный откат по `op_id` и отказывается перезаписывать более поздние правки.
- **Hot-reload и внешние изменения:** при возврате фокуса (и каждые 3 с) программа автоматически точечно перепроверяет записи, изменённые агентом или другим редактором (`project.sync_external`), убирает исправленные ошибки и не трогает несохранённые черновики.
- **Обновления:** кнопка **«Обновления»** в шапке проверяет GitHub Releases (`VadimGlinskiy/mod-translation-qa`) через `releases.atom` (без лимитов REST API), **сверяет SHA-256** архива с `SHA256SUMS.txt` до распаковки, проверяет отсутствие path-traversal, останавливает только собственный `engine\modqa.exe`, сохраняет резервную копию и откатывает `ModQA.exe` при сбое.
- **База канона `bdd.sqlite`:** хранится отдельно для каждого профиля игры, показывает статус (`BDD: N пар` или предупреждение схемы) и кнопку **«Подставить из BDD»** прямо в карточке замечания. Для конвертации `.xml`/`.tsv`/`.csv` используйте `modqa bdd-import <src> <bdd.sqlite>`.
- **Надёжность:** неизменённые сохранения не закрывают замечание (`unchanged`), черновики и история хранятся в SQLite, массовая замена привязана к одноразовому `preview_id`, `Ctrl+R`/`F5` и браузерное меню перезагрузки отключены.
- **Проверка ESP/ESM/ESL:** portable engine может содержать общий `bethesda-plugin-core.exe` рядом с `engine/modqa.exe`. При сборке его версия, протокол, список игр и SHA-256 проверяются; лицензия ядра и тексты лицензий зависимостей включаются в архив. Установленный Rust конечному пользователю не нужен.
- **Производительность:** потоковая выдача `issues.added`, по-записный кэш SQLite, многопоточные `analyzer_workers`, мультиплексор команд в Rust `EngineClient`, батчинг `LanguageToolService.check_batch` и опциональный нативный ускоритель `native/modqa-core` (Rust/PyO3).

## Сборка (разработчик)

```powershell
# 1. Собрать общий plugin core (нужен Rust + Cargo; конечному пользователю Rust не нужен)
cd ..\bethesda-plugin-core
cargo build --locked --release

# 2. Перейти в корень ModQA и собрать portable-движок
cd ..\mod-translation-qa
.\packaging\build_windows.ps1 -JavaHome "C:\path\to\jdk-17"

# 3. Собрать release-бинарник оболочки и portable-архив
cd desktop\src-tauri
cargo build --release
cd ..\..
.\packaging\build_desktop.ps1 -Mode light -BuildProfile release -SkipCargoBuild

# Полностью офлайн-архив с Fixed Runtime:
.\packaging\build_desktop.ps1 -Mode offline -FixedRuntimePath "C:\path\to\Microsoft.WebView2.FixedVersionRuntime" -SkipCargoBuild
```

## Документация и контракты
- Скриншоты экранов (`1440×900`): [старт (тёмная тема)](../docs/screenshots/01_start_dark.png), [виртуализация 100k строк (светлая тема)](../docs/screenshots/02_vtable_light.png), [редактор `BOOK.DESC`](../docs/screenshots/03_book_editor.png)
- Протокол `modqa worker --stdio`: [contracts/worker/protocol.md](../contracts/worker/protocol.md)
- Архитектура сервисов: [application_architecture.md](../docs/application_architecture.md)
- Замеры производительности и выводы по PyO3: [performance_benchmarks.md](../docs/performance_benchmarks.md)

## HTML-экспорт и удаление `modqa serve`
- **Автономный HTML-экспорт** (`--report html` / кнопка **«Экспорт HTML»**) сохраняется навсегда и открывается без сети и без приложения.
- Локальная серверная оболочка `modqa serve` удалена. Интерактивная вычитка выполняется в `ModQA.exe` поверх `modqa worker --stdio`.
- Решения вычитки (`.qa_decisions.json`) полностью общие для CLI и `ModQA Desktop`.
