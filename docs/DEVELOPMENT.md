# Разработка

## Поддерживаемая среда

Проект поддерживает Windows 10/11 x64 и CPython 3.12.x. Локально проверена версия Python 3.12.10. Java 21 нужна только для локального сервера LanguageTool; без неё остальные анализаторы продолжают работу.

## Установка

В PowerShell из корня репозитория:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Команда `modqa` устанавливается в `.venv\Scripts`. Её можно вызывать явно:

```powershell
.\.venv\Scripts\modqa.exe version
.\.venv\Scripts\modqa.exe profile list
```

При первой настройке LanguageTool скачивает локальный сервер. После этого его проверки работают без сети. Словарь Hunspell в репозиторий не входит; его путь передаётся параметром `--hunspell-dict`.

## Проверки

Когда в тестовых каталогах есть тесты, запускайте их из корня:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Сейчас в `tests` находятся общая фикстура и XML-пример; сами тестовые наборы ещё предстоит добавить. Категории тестов будут оформлены следующим пунктом этапа 0.

Для ручного запуска CLI используйте небольшой XML из `tests/fixtures` или изолированную копию пользовательского файла:

```powershell
.\.venv\Scripts\modqa.exe check .\tests\fixtures\mini_mod.xml --profile morrowind --report json --output .\work\qa-report.json
```

`check` только читает входной XML. Команды `fix` применяют изменения и должны использоваться с предусмотренным режимом backup/rollback.

## Границы проекта

QA Engine и `skills/mod-translation-qa` разрабатываются в этом репозитории. Игровые `*-mod-translator` остаются отдельными проектами: игровые правила и адаптеры добавляются сюда, не копированием переводчика или его Skill. Для нового профиля см. [GAME_PROFILES.md](GAME_PROFILES.md).

В репозитории пока нет CI workflow. При добавлении CI его Python-версия должна совпадать с `pyproject.toml`.
