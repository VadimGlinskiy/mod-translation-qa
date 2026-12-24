# Разработка

## Поддерживаемая среда

Проект поддерживает Windows 10/11 x64 и CPython 3.12.x. Локально проверена версия Python 3.12.10. Java 21 нужна только для локального сервера LanguageTool; без неё остальные анализаторы продолжают работу.

## Установка

Установите `uv`. Если CPython 3.12 ещё не установлен, выполните `uv python install 3.12`. Затем из корня репозитория выполните:

```powershell
uv sync --locked --extra dev
```

Команда создаёт или обновляет `.venv` строго по `uv.lock`; `--extra dev` добавляет pytest. При смене зависимостей обновите lock командой `uv lock`, просмотрите diff `uv.lock`, затем проверьте его командой `uv lock --check`.

CLI запускается через `uv run`, без активации окружения:

```powershell
uv run --locked modqa version
uv run --locked modqa profile list
```

При первой настройке LanguageTool скачивает локальный сервер. После этого его проверки работают без сети. Словарь Hunspell в репозиторий не входит; его путь передаётся параметром `--hunspell-dict`.
## Проверки

Когда в тестовых каталогах есть тесты, запускайте их из корня:

```powershell
uv run --locked python -m pytest -q
```

В каталогах `tests/unit`, `tests/integration`, `tests/adapters`, `tests/autofix` и `tests/regression` пока нет тестовых модулей. Общая фикстура и XML-пример остаются в корне `tests`. Назначение каждой категории описано в [tests/README.md](../tests/README.md).

Для ручного запуска CLI используйте небольшой XML из `tests/fixtures` или изолированную копию пользовательского файла:

```powershell
uv run --locked modqa check .\tests\fixtures\mini_mod.xml --profile morrowind --report json --output .\work\qa-report.json
```

`check` только читает входной XML. Команды `fix` применяют изменения и должны использоваться с предусмотренным режимом backup/rollback.

## Границы проекта

QA Engine и `skills/mod-translation-qa` разрабатываются в этом репозитории. Игровые `*-mod-translator` остаются отдельными проектами: игровые правила и адаптеры добавляются сюда, не копированием переводчика или его Skill. Для нового профиля см. [GAME_PROFILES.md](GAME_PROFILES.md).

В репозитории пока нет CI workflow. При добавлении CI его Python-версия должна совпадать с `pyproject.toml`.
