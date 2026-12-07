# Архитектура IP Intelligence

## Слои
```
UI (PySide6, главный поток)
  MainWindow ─ CheckPage / ResultsPage / StatsPage / HistoryPage / SettingsPage
  AppState (контроллер, сигналы) ── CheckWorker (QThread + собственный asyncio-цикл)
                                        │
services ─ CheckEngine (asyncio, без Qt) ─┼─ api: AbuseIPDBClient | DemoClient
         ─ import_service / stats / secrets / selftest
                                        │
database ─ Repository (SQLite WAL; отдельное соединение на поток)
parsers  ─ ip_extractor, file_import          exporters ─ xlsx / csv / json / txt
core     ─ IPResult, normalize, columns, risk, labels, countries, flags, settings, paths, logging
```
Код UI не обращается к сети напрямую; движок не зависит от Qt и тестируется отдельно.
Компоновка: строки инструментов и фильтров — `app/ui/flow.py` (`FlowRow`), страницы без собственной прокрутки
обёрнуты в `PageScroll`; боковое меню сворачивается в `MainWindow._apply_sidebar_mode`.

## Темы оформления (1.3)
```
app/core/themes.py (без Qt)          app/ui/theme.py                         потребители
  COLOR_TOKENS (33 цвета)   ──►  apply_theme(app, Theme):               ◄── token()/qcolor(): делегат score,
  Theme: цвета, шрифт,             шрифт + QPalette + style.qss с @токенами      диаграммы, HitScrollBar, образцы
  плотность, радиус, толщина     ThemeManager (QObject):                    ◄── signal changed → MainWindow:
  скроллбара, анимации             preview / commit / activate /               меню, высота строк таблиц,
  BUILTIN_THEMES (8) + system      restore_defaults, CRUD, импорт/экспорт       скроллбары, статистика
  theme_from_dict / ThemeStore   AppearanceEditor (Настройки → Оформление)
```
- **Источник истины цветов** — design tokens. `style.qss` содержит только `@имя`; ручная отрисовка берёт цвета
  через `token()`. Уровни Abuse Confidence Score — токены `risk_*`; в таблице к числу добавлена краткая подпись
  уровня («выс.», «крит.» …), чтобы цвет не был единственным признаком.
- **Схема файла темы** (версия 1): `{"format": "ip-intelligence-theme", "version": 1, "name", "kind", "base",
  "colors": {токен: "#rrggbb"}, "font": {"family", "size"}, "density", "radius", "scrollbar_width", "animations"}`.
  `theme_from_dict` — структурные ошибки (не объект, чужой формат, новая версия схемы) → `ThemeError`; неверные
  значения → значение базовой темы + предупреждение; неизвестные поля (QSS, код, ссылки) игнорируются. Шрифт —
  только `[\w .-]{1,64}`, цвета — только HEX/RGB. Файл ≤ 64 КБ, UTF-8.
- **Хранение.** `settings.theme` — id активной темы (`dark`, `light` из 1.2 совместимы; неизвестный id → `dark`).
  Изменения встроенной темы — отличия в `settings.theme_overrides`; пользовательские темы —
  `%LOCALAPPDATA%\IP-Intelligence\themes\user-<slug>-<hex8>.json` (атомарная запись). Повреждённый файл
  пропускается с записью в журнал; если повреждена активная тема — применяется Original Dark.
- **Живое применение.** Редактор меняет черновик; образец в редакторе обновляется сразу, всё приложение — через
  300 мс после паузы (`ThemeManager.preview`, без сохранения). «Применить» → `commit`, «Отменить» → прежняя тема.
  Виджеты не пересоздаются, поэтому результаты, фильтры, выделение и прокрутка сохраняются.
- **Скорость.** Перестилизация всех виджетов (`QApplication.setStyleSheet`) ≈ 0,3 с — основная стоимость смены темы.
  Её снижают: кэш размеров `FlowLayout` до `invalidate()`, пропуск одинаковой таблицы стилей, ленивое создание
  редактора (при первом открытии вкладки), образцы цветов и меню без собственных таблиц стилей (свойства QSS).
- **Толщина скроллбаров** (4–12 px) меняет только видимую часть `HitScrollBar`; зона захвата 20/24 px неизменна.

## Поток проверки
1. Ввод (вставка, буфер, файлы, drag-and-drop) → `extract_ips` в фоновом потоке → сводка
   (найдено / уникальных / исключено / некорректных / в кэше / к запросу).
2. `Repository.create_session` записывает все уникальные глобальные IP в `session_items` со статусом `pending`.
3. `CheckWorker` запускает `CheckEngine.run()`:
   - кэш: свежие записи (TTL, тот же `maxAgeInDays`, verbose) сразу получают статус `cached` — без запроса;
   - если известно, что лимит исчерпан до `reset_at`, запросы не отправляются (статус `limit`);
   - до N ≤ 5 рабочих задач берут IP из очереди и вызывают `client.check()`;
   - каждый результат сразу сохраняется в SQLite и в кэш, UI получает сигнал.
4. Итог сессии: `completed`, `stopped`, `paused`, `limit`, `auth_error`, `network`, `error`.
   Необработанные IP остаются `pending` — их можно продолжить в любой момент, в т.ч. после перезапуска.

## Контракт AbuseIPDB (проверено по https://docs.abuseipdb.com/)
- `GET https://api.abuseipdb.com/api/v2/check?ipAddress=<urlencoded>&maxAgeInDays=<1..365>[&verbose]`
- Заголовки: `Key`, `Accept: application/json`, `User-Agent: IP-Intelligence/<версия>`. Больше ничего не передаётся.
- Используемые поля `data`: `abuseConfidenceScore, countryCode, usageType, isp, domain, hostnames, isTor,
  isWhitelisted, totalReports, numDistinctUsers, lastReportedAt, reports[].categories` (+ `ipAddress`).
- `reports` возвращается только с `verbose` и ограничен API 10 000 элементами → в таблице помечается
  «по N из M жалоб», если N < totalReports.
- Заголовки лимитов: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` (epoch), `Retry-After` (сек).
  Документация показывает их на ответе 429; на успешных ответах они учитываются, если присутствуют.

### Обработка ответов
| Ответ | Действие |
|---|---|
| 200 | нормализация → `ok`, кэш |
| 401 / 403 | `AuthError` → остановка всей проверки (`auth_error`), очередь сохраняется |
| 422 | `InvalidRequestError` → ошибка только этого IP, проверка продолжается |
| 429, `Remaining=0` или `Retry-After` > 60 с | `QuotaExceededError` → остановка (`limit`), сохраняется `reset_at` |
| 429 с коротким `Retry-After` | ожидание и повтор (до `max_retries`) |
| 5xx | повтор с экспоненциальной задержкой (1, 2, 4 с), затем ошибка IP |
| сетевые ошибки / таймаут | повтор, затем `NetworkUnavailableError` → пауза (`network`), очередь сохраняется |
| ошибка TLS-сертификата | `TlsError` → остановка, проверка сертификата не отключается |
| не JSON / нет `data` | ошибка IP |

Если `remaining = 0`, но время сброса неизвестно, допускается один пробный запрос: API вернёт 429 с
`X-RateLimit-Reset`, после чего проверка остановится до сброса.

## Хранилище (SQLite, `PRAGMA user_version = 1`)
- `sessions(id, name, created_at, updated_at, max_age_days, verbose, force_refresh, demo, status, message)`
- `session_items(session_id, position, ip, status, result_json, updated_at)` — очередь и результаты.
- `cache(ip, max_age_days, verbose, fetched_at, result_json)` — нормализованные результаты (не сырой ответ).
- `api_state(key, value)` — `limit, remaining, reset_at, used_today, day`. Значения относятся к текущему
  сохранённому ключу: замена/удаление ключа очищает таблицу (`Repository.reset_rate_state`), лимит берётся только
  из заголовков AbuseIPDB (`RateState.merge`). В пределах одного окна (тот же `limit` и `reset_at`) хранится
  минимальный `remaining` — опоздавшие параллельные ответы его не завышают; новое окно/тариф заменяет значения.
  Нет данных → UI показывает «Не синхронизировано».
Демо-результаты и ошибки не кэшируются. API-ключ в БД отсутствует (проверяется тестом).

## Колонки и экспорт
`app/core/columns.py` — единственное описание 17 колонок (порядок зафиксирован требованиями). Его используют
модель таблицы, CSV и XLSX. Значения: `raw_value` (типизированное, для Excel и сортировки), `display_value`
(текст: «Нет данных» для отсутствующих полей проверенного IP, «—» для непроверенного).

Excel: лист «Результаты» (заливка score, флаги-изображения, гиперссылки, закреплённая шапка, автофильтр,
форматы `0` и `DD.MM.YYYY HH:MM`) и лист «Статистика». Защита от formula injection: в XLSX строки всегда
записываются как текст (`data_type = "s"`), в CSV значения, начинающиеся с `= + - @ Tab CR LF`, экранируются `'`.
CSV — UTF-8 с BOM, разделитель `;` (стандарт Excel с русской локалью).

## Безопасность
- Ключ: `keyring` → Windows Credential Manager (`WinVaultKeyring` задаётся явно в EXE). Журналы проходят
  через фильтр маскирования зарегистрированных секретов; `repr` клиента не содержит ключа.
- HTTPS с `ssl.create_default_context()`; редиректы не выполняются; размер ответа ≤ 5 МБ.
- Ответ API — недоверенный ввод: проверка типов и диапазонов, обрезка строк, удаление управляющих и
  bidi-символов, код страны только `[A-Z]{2}`.
- Исходные логи и файлы пользователя обрабатываются только локально.
- Нет телеметрии, автоматических жалоб, блокировок.

## Ключевые решения
| # | Решение | Обоснование |
|---|---|---|
| D1 | PySide6-Essentials вместо полного PySide6 | QtCharts/WebEngine не нужны; EXE ~48 МБ вместо ~200+ МБ. Диаграммы рисуются QPainter. |
| D2 | Флаги — PNG 64×48 из flag-icons (MIT), отрендеренные из SVG скриптом | Emoji-флаги не отображаются в Windows; openpyxl не вставляет SVG в Excel. |
| D3 | Очередь = `session_items.status = pending` в SQLite | Переживает перезапуск/сбой без отдельной структуры. |
| D4 | asyncio-цикл в QThread; управление через `call_soon_threadsafe` | UI не блокируется; движок тестируется без Qt. |
| D5 | Кэш хранит нормализованный результат, ключ — (ip, maxAgeInDays, verbose) | Учёт периода анализа; не хранит лишние данные API. |
| D6 | Один EXE (PyInstaller onefile), Babel только с локалями ru/en/root | Простое распространение; −30 МБ. |
| D7 | Лимит параллельности жёстко ≤ 5 | Требование; соблюдение правил AbuseIPDB. |
| D9 | Собственный `HitScrollBar` (QScrollBar с отрисовкой и обработкой мыши) вместо QSS | QSS не позволяет разделить зону захвата и видимую толщину, анимировать толщину и захватывать бегунок рядом с видимой частью. |
| D10 | Автопереход к результатам по сигналу `AppState.run_finished`, только при `completed` и если раздел не менялся во время проверки | Не прерывать пользователя; без модальных окон. |
| D11 | Лимиты API — по текущему ключу, источник истины — заголовки AbuseIPDB; сброс при смене ключа | Поддержка любых тарифов и смены аккаунта без устаревших значений. |
| D12 | Адаптивная компоновка: `FlowLayout` (перенос строк, stretch как у QHBoxLayout, `solo`, сетка `uniform`), `PageScroll` (высота страницы = max(окно, минимум для ширины)), сворачивание меню < 1100 px; минимум окна 640×480 | Без перекрытий и обрезания при любом размере; широкое окно выглядит как раньше; явный `setMinimumWidth` в строках не может опустить элемент ниже `minimumSizeHint`. |
| D13 | Темы — design tokens в `app/core/themes.py` + QSS-шаблон с `@токенами`; встроенные темы неизменяемы, их правки — отличия в настройках; пользовательские — проверенный JSON-файл | Один источник цветов; импорт не может внести QSS/код/внешние ресурсы; совместимость с `dark`/`light` 1.2. |
| D14 | Свёрнутое меню расширяется под содержимое (`_fit_sidebar`), строки форм без подписи — на всю ширину | Крупный шрифт темы не обрезает «ДЕМО» и флажки при 640×480. |
| D8 | Язык интерфейса — русский; настройка «Язык» меняет названия стран/категорий/типов сети (ru/en) | Требование «язык интерфейса: русский» + пункт «Язык» в настройках. |
