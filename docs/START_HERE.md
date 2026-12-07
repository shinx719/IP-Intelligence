# START HERE — IP Intelligence

Точка входа для нового разработчика или нового AI-чата. Документы в `docs/` — источник истины (SSOT).

## Что это
Локальное Windows-приложение (PySide6) для массовой проверки репутации IP-адресов через официальный
AbuseIPDB API v2 (`GET /api/v2/check`). Без сервера, без телеметрии, до 1000 новых IP в сутки на бесплатном ключе.

## Порядок чтения
1. `REQUIREMENTS.md` — требования и их статус.
2. `ARCHITECTURE.md` — модули, потоки данных, контракты, ключевые решения.
3. `CHECKPOINT.md` — текущая версия, результаты тестов, известные проблемы, следующие шаги.
4. `ROADMAP.md`, `CHANGELOG.md`.

## Быстрый старт (разработка)
```powershell
uv venv --python 3.12 .venv            # или: py -3.12 -m venv .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python.exe main.py       # запуск GUI
.venv\Scripts\python.exe -m pytest -q  # тесты (mock API, реальные запросы не расходуются)
.\build.ps1                            # тесты + сборка dist\IP-Intelligence.exe
```
Проверка собранного EXE без GUI: `dist\IP-Intelligence.exe --selftest report.json` (код выхода 0 — всё в порядке;
добавьте `--offline`, чтобы пропустить TLS-проверку до api.abuseipdb.com).

## Где что лежит
| Путь | Назначение |
|---|---|
| `app/core` | модель `IPResult`, нормализация ответа API, колонки, шкала риска, справочники, настройки, пути, журнал, темы (`themes.py`: design tokens, схема JSON, проверка, хранилище) |
| `app/api` | клиент AbuseIPDB (aiohttp), разбор заголовков лимита, ошибки, демо-клиент |
| `app/database` | SQLite: схема/миграции, репозиторий (сессии, очередь, кэш, состояние лимита) |
| `app/parsers` | извлечение IP из текста/логов (в т.ч. обезвреженных IOC, позиции для подсветки), поля Source/Destination (`log_fields.py`), чтение TXT/CSV/XLSX |
| `app/services` | движок проверки (asyncio), хранение ключа (keyring), сводка импорта, статистика, самодиагностика |
| `app/exporters` | XLSX, CSV (UTF-8 BOM), JSON, TXT |
| `app/ui` | окно, разделы, подсветка и список адресов ввода (`ip_preview.py`), модель таблицы, рабочий поток, применение тем (`theme.py`), редактор «Оформление» (`appearance.py`) |
| `assets/` | флаги (PNG, flag-icons MIT), иконка, шаблон стилей `themes/style.qss` (только @токены, без цветов) |
| `scripts/` | `render_flags.py`, `make_icon.py` |
| `tests/` | pytest + pytest-qt, mock AbuseIPDB (`tests/mock_api.py`) |

## Данные пользователя
`%LOCALAPPDATA%\IP-Intelligence\` — `ipintel.sqlite3`, `settings.json`, `logs\`, `themes\` (пользовательские темы, JSON). API-ключ — только в диспетчере
учётных данных Windows (служба `IP-Intelligence`). Переменная `IPINTEL_HOME` переопределяет папку (тесты).

## Правила
- Не обходить лимиты AbuseIPDB, не парсить сайт, не отправлять жалобы и не блокировать IP.
- Никогда не записывать ключ в файлы, БД, журналы, экспорт; данные API — недоверенный ввод.
- Исходный текст из поля ввода (журналы клиента) не сохраняется на диск и не попадает в журнал приложения;
  в БД записываются только IP-адреса запущенной проверки (проверяется тестом).
- Цвета, шрифт, отступы и радиусы интерфейса — только через design tokens (`app/core/themes.py` → `app/ui/theme.py`
  `token()`/`qcolor()`); жёстко заданные цвета в `app/ui` и `style.qss` запрещены (проверяется тестом).
- После значимого этапа обновлять `CHECKPOINT.md` и `CHANGELOG.md`.
