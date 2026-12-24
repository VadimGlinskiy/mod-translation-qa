# Разработка

## Поддерживаемая среда

Проект поддерживает Windows 10/11 x64 и CPython 3.12.x. Локально проверена версия Python 3.12.10. В `pyproject.toml` задано `requires-python = ">=3.12,<3.13"`, поэтому Python 3.15 намеренно отклоняется установщиком пакета. Это граница заявленной и проверенной поддержки, а не доказательство несовместимости самого кода; расширять её нужно после проверки зависимостей и тестов на новой версии. Для локального сервера LanguageTool 6.8 нужна Java 17 или новее; без Java остальные анализаторы продолжают работу.

## Установка

Если `uv` ещё не установлен, откройте PowerShell и выполните:

```powershell
winget install --id=astral-sh.uv -e
```

После установки откройте новое окно PowerShell и проверьте `uv --version`. Из корня репозитория выполните:

```powershell
uv python install 3.12
uv sync --locked --extra dev --python 3.12
```

`uv` установит Python 3.12 рядом с системными версиями и не удалит Python 3.15. Альтернативные способы установки описаны в [официальной документации](https://docs.astral.sh/uv/getting-started/installation/).

Команда создаёт или обновляет `.venv` строго по `uv.lock`; `--extra dev` добавляет pytest. При смене зависимостей обновите lock командой `uv lock`, просмотрите diff `uv.lock`, затем проверьте его командой `uv lock --check`.

CLI запускается через `uv run`, без активации окружения:

```powershell
uv run --locked modqa version
uv run --locked modqa profile list
```

При первом использовании `language_tool_python` автоматически скачивает локальный сервер LanguageTool. Для этого запуска нужна сеть. Сервер сохраняется в `%USERPROFILE%\.cache\language_tool_python`; после загрузки проверки работают офлайн. Скачать его заранее можно командой:

```powershell
uv run --locked python -c "import language_tool_python; tool = language_tool_python.LanguageTool('ru-RU'); tool.close()"
```

Hunspell запускается через Python-пакет `spylls` и использует словари Hunspell в виде пары `.aff` + `.dic`. Словарь в репозиторий не входит. В этой среде файлы уже находятся в `D:\Projects\ESP\Dictionaries\ru_RU.aff` и `ru_RU.dic`; передайте путь к одному из файлов параметром `--hunspell-dict`, например:

```powershell
uv run --locked modqa check .\mod.xml --profile morrowind --hunspell-dict "D:\Projects\ESP\Dictionaries\ru_RU.aff"
```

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
