# AUD-25 / AUD2-22 · Протокол автономности релизного архива

Дата: `2026-12-30`
Кандидат: `dist/ModQA-Desktop-light-win-x64.zip` (`340.16 MB`)
ОС хоста: Windows 11 Pro (`10.0.26100`)

## Контрольные суммы (`ModQA-Desktop-light-win-x64.SHA256SUMS.txt`)

| Файл | SHA-256 | Статус |
|---|---|---|
| `ModQA.exe` | `589219FC03ADEDE2E04A4CF00B2407E633A5486454F81CBA5C48EB14FB46CF70` | совпадает |
| `ModQA-Desktop-light-win-x64.zip` | `A1D3A9B96A96FF339ABB0AA828F992DDFE660DCEEC038C15862FC60F31422102` | совпадает |

## Фактически проверено на этой машине

1. **Распаковка архива и структура комплекта:**
   - Извлечён в путь с кириллицей и пробелами: `%TEMP%\ModQA Тест Кириллица`.
   - `ModQA.exe` и `engine\modqa.exe` присутствуют в корне архива.
   - Нативный модуль Rust/PyO3 присутствует: `engine\_internal\mod_translation_qa\_native_core.pyd` (`NATIVE_PYD_COUNT: 1`).
2. **Запуск с очищенным `PATH` (без Python, Rust, Node.js, uv, Java в `PATH`) и изолированным `LOCALAPPDATA`:**
   - `PATH=C:\Windows\System32;C:\Windows;C:\Windows\System32\WindowsPowerShell\v1.0`
   - Скрипт: `desktop/tests/e2e_built_bundle.py --bundle-dir "%TEMP%\ModQA Тест Кириллица"`
   - Результат: **`AUD2_16_BUILT_BUNDLE_E2E_OK`** (`exit=0`)
     - `engine.info`: `protocol_version=1.0`, `engine_version=0.2.0`
     - `streaming_events`: `["check.progress", "issues.added"]`
     - `worker_e2e`: **`PASS`** (открытие, отказ пустого списка модулей, проверка 3 ошибок, пауза/отмена, сохранение без изменений, частичное исправление, массовая замена, черновик + рестарт, откат, внешняя правка + конфликт, перепроверка, экспорт HTML/JSON/CSV, чистый EOF)
     - `gui_lifecycle`: **`PASS`** (`orphans_after_close: 0`)

## Матрица приёмки (остаётся для чистой VM)

| Конфигурация | Сеть | WebView2 | Статус |
|---|---|---|---|
| Windows 11 Pro (хост), распаковка в кириллицу, очищенный `PATH` | да (локальный E2E без сети) | предустановлен | **PASS** (`AUD2_16_BUILT_BUNDLE_E2E_OK`) |
| Чистая Windows Sandbox (`scripts/ModQA_CleanVM_Test.wsb`) | **Disable** | системный образ | **PENDING** (нужен ручной запуск `.wsb`) |
| Чистая Windows 10 x64 VM без dev-тулов (обычный пользователь) | отключена | есть / отсутствует (`embedBootstrapper`) | **PENDING** |
| Чистая Windows 11 x64 VM без dev-тулов (обычный пользователь) | отключена | отсутствует | **PENDING** |

## Как прогнать офлайн-песочницу в 1 клик

1. Дважды кликнуть [scripts/ModQA_CleanVM_Test.wsb](../scripts/ModQA_CleanVM_Test.wsb) (`WindowsSandbox.exe` на этой машине доступен: `C:\Windows\system32\WindowsSandbox.exe`).
2. Сеть в песочнице отключена (`<Networking>Disable</Networking>`), каталог `dist\ModQA-Desktop-light-win-x64` проброшен только для чтения на `C:\Users\WDAGUtilityAccount\Desktop\ModQA`.
3. Внутри песочницы запустить `ModQA.exe`, открыть тестовый XML, выполнить проверку, правку копии, закрыть и убедиться, что дочерних процессов не осталось.
