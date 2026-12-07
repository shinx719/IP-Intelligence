# IP Intelligence — AbuseIPDB Bulk Checker

Локальное Windows-приложение для массовой проверки репутации IP-адресов через официальный
[AbuseIPDB API v2](https://docs.abuseipdb.com/). Работает без сервера и без телеметрии; дневной лимит
зависит от тарифа AbuseIPDB (бесплатный — 1000 проверок в сутки) и берётся из ответов API.

![Результаты](docs/screenshots/results.png)

## Возможности
- Вставка списка или фрагмента журнала, импорт TXT/LOG/CSV/XLSX, drag-and-drop; IPv4, IPv6, адреса с портами.
- Автоматическое удаление дубликатов, нормализация IPv6, исключение частных/локальных/специальных адресов;
  сводка перед проверкой (найдено, уникальных, исключено, в кэше).
- Проверка до 5 параллельных запросов, пауза/продолжение/остановка, учёт дневного лимита API,
  продолжение незавершённой проверки после перезапуска.
- Кэш результатов (по умолчанию 24 ч) с учётом периода анализа жалоб.
- Таблица из 17 колонок с флагами стран, цветовой шкалой Abuse Confidence Score, поиском, фильтрами и сортировкой.
- Статистика, история проверок, повторный экспорт и повторная проверка.
- Экспорт: оформленный Excel (флаги, ссылки, автофильтр, лист статистики), CSV UTF-8 BOM, JSON, TXT.
- Демо-режим для знакомства с интерфейсом без API-ключа.

> Abuse Confidence Score — оценка AbuseIPDB на основе жалоб, а не вероятность вредоносности.
> Цветовая шкала приложения условная и не является стандартом AbuseIPDB.

## Запуск готового EXE
1. Соберите EXE (см. ниже) или возьмите `IP-Intelligence.exe`.
2. Запустите — установка Python не нужна.
3. «Настройки» → вставьте API-ключ (https://www.abuseipdb.com/account/api) → «Сохранить ключ» → «Проверить ключ».
4. «Проверка IP» → вставьте адреса → «Запустить проверку» (или Ctrl+Enter в поле ввода). После успешной проверки
   откроется раздел «Результаты» (отключается в «Настройках»). Shift+колесо мыши — горизонтальная прокрутка таблицы.

Ключ хранится в диспетчере учётных данных Windows. Данные приложения: `%LOCALAPPDATA%\IP-Intelligence\`.
В AbuseIPDB передаются только проверяемые IP-адреса и параметры запроса.

## Сборка из исходников
Требуется Windows 10/11 x64 и Python 3.12 (или [uv](https://docs.astral.sh/uv/)).
```powershell
.\build.ps1             # создаёт .venv, ставит зависимости, запускает тесты, собирает dist\IP-Intelligence.exe
.\build.ps1 -SkipTests  # только сборка
```
Разработка:
```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python.exe main.py
.venv\Scripts\python.exe -m pytest -q
```
Самодиагностика собранного EXE: `IP-Intelligence.exe --selftest report.json`.

## Документация
`docs/START_HERE.md` → `REQUIREMENTS.md` → `ARCHITECTURE.md` → `CHECKPOINT.md` → `ROADMAP.md` → `CHANGELOG.md`.

## Сторонние ресурсы
- Флаги стран: [flag-icons](https://github.com/lipis/flag-icons), MIT (`assets/flags/LICENSE-flag-icons.txt`).
- Названия стран: CLDR через [Babel](https://babel.pocoo.org/).
- Данные о репутации: [AbuseIPDB](https://www.abuseipdb.com/). Приложение не связано с AbuseIPDB.
