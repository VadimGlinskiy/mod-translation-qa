# Добавление игрового профиля

Профили находятся в `src/mod_translation_qa/profiles/<game-id>/`. Они описывают данные и правила игры; общие проверки остаются в анализаторах QA Engine.

## Состав профиля

Создайте каталог, например `src/mod_translation_qa/profiles/fallout3/`, и скопируйте структуру Morrowind:

- `profile.yaml` — метаданные, список включённых анализаторов и ссылки на файлы ниже;
- `game_rules.yaml` — поля записи, теги, плейсхолдеры, кодировка и правила обращения;
- `terminology.yaml` — подтверждённые пары оригинала и перевода;
- `proper_names.yaml` — канонические формы имён и их склонение;
- `exceptions.yaml` — разрешённые игровые слова и другие явные исключения.

Минимальный `profile.yaml`:

```yaml
profile:
  id: fallout3
  name: Fallout 3
  language: ru
  source_language: en
  version: 1.0.0
  description: Fallout 3 EET/XML

analyzers:
  technical:
    enabled: true
  spelling:
    enabled: true
    options:
      use_hunspell: true
      use_language_tool: true
  grammar:
    enabled: true
  morphology:
    enabled: true
  terminology:
    enabled: true
  consistency:
    enabled: true
  game_rules:
    enabled: true

dictionaries:
  terminology: terminology.yaml
  proper_names: proper_names.yaml
  exceptions: exceptions.yaml

rules: game_rules.yaml
```

Имена анализаторов и опции берите из существующего профиля и текущей реализации. Не включайте в конфигурацию функции, которых ещё нет в Engine.

## Правила игры

Начните с подтверждённых особенностей экспортированного XML этой игры. Не копируйте настройки Morrowind без проверки: наборы плейсхолдеров, теги, группы и кодировка могут отличаться.

Пример `game_rules.yaml`:

```yaml
check_cp1251: true
charset: cp1251
html_tags: [BR, DIV, FONT, IMG, P]
placeholder_patterns:
  - '%[A-Za-z][A-Za-z0-9_]*'
skip_fields:
  - SCPT.SCTX
script_fields:
  - SCPT.SCTX
book_text_fields:
  - BOOK.TEXT
```

Поля правил валидируются моделью `GameRules` в `profiles/base.py`. Можно задать запрещённые глифы и замены, поля скриптов, типы текстовых полей, допустимые статусы пустого перевода, обращения «ты/вы» и максимальную длину предложения.

## Словари

Терминологическая запись имеет поля `source`, `target` и, при наличии, `origin`:

```yaml
terms:
  - source: Nerevar
    target: Неревар
    origin: подтверждённый глоссарий мода
```

Для имён используйте `canonical`, `source`, `gender`, `animacy` и подтверждённые формы по падежам. Не придумывайте парадигмы автоматически. В `exceptions.yaml` можно хранить разрешённые игровые слова; сохраняйте действующую структуру файла-примера.

## Подключение и проверка

1. Добавьте профильные YAML в каталог игры.
2. Если формат проекта отличается от обычного EET/XML или нужна загрузка его рабочих артефактов, добавьте адаптер в `src/mod_translation_qa/integrations/`.
3. Убедитесь, что YAML соответствует моделям профиля, и добавьте тесты в категорию `tests/adapters`.
4. После включения профиля в пакет проверьте его через `modqa profile list`, затем запустите `modqa check <file.xml> --profile fallout3`.

Профиль не должен менять EET `STATUS` и не может выставлять `STATUS=99`. Изменения в репозитории `fallout3-mod-translator` и его Translation Skill не нужны для добавления QA-профиля.
