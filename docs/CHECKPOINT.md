# CHECKPOINT

**Версия:** 1.1.0 · **Дата:** 2026-12-07 · **Статус:** скроллбары, автопереход к результатам и лимиты по ключу готовы; EXE пересобран.

## Выполнено
- Архитектура и SSOT-документация (`docs/`).
- Ядро, парсеры, SQLite (сессии/очередь/кэш/лимит), API-клиент, демо-клиент, движок проверки.
- GUI: 5 разделов, тёмная/светлая темы, флаги, контекстное меню, фильтры, колонки, экспорт.
- Экспорт XLSX/CSV/JSON/TXT.
- 102 автотеста (из них 42 новых в 1.1.0), визуальная проверка, аудит, lint (ruff F/E9/B).
- 1.1.0: скроллбары с увеличенной зоной захвата, автопереход к результатам, Ctrl+Enter, лимиты API по ключу.
- Сборка `dist\IP-Intelligence.exe` (onefile, ~48 МБ) и проверка EXE.

## Результаты тестирования
Команда: `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` → **102 passed** (≈85–105 с; прогон дважды подряд — стабильно).

| Требование раздела 11 | Как проверено |
|---|---|
| Импорт 1000 адресов | `test_parsers::test_import_1000_addresses_fast` (1000 уникальных + 100 дублей) |
| IPv4 и IPv6, порты, нормализация | `test_parsers::test_ipv4_ipv6_ports_and_brackets`, `test_ipv6_normalization_and_mapped_ipv4` |
| Некорректные адреса | `test_parsers::test_invalid_addresses_counted_not_checked` |
| Дубликаты | `test_parsers::test_duplicates_removed_preserving_order` |
| Локальные/специальные адреса | `test_parsers::test_local_and_special_addresses_excluded` |
| Отсутствующие поля API, недоверенные данные | `test_core::test_missing_fields_are_no_data`, `test_untrusted_values_sanitized` |
| Истечение дневного лимита | `test_api_client::test_daily_limit_429`, `test_engine::test_daily_limit_stops_and_keeps_queue` |
| Неверный ключ (401/403) | `test_api_client::test_invalid_key_401`, `test_403`, `test_engine::test_invalid_key_stops_without_losing_queue` |
| 422, 5xx, короткий 429, не-JSON | `test_api_client::*`, `test_engine::test_422_marks_single_ip_error` |
| Потеря интернет-соединения | `test_api_client::test_network_unavailable`, `test_engine::test_network_loss_pauses_and_resumes` |
| Перезапуск во время проверки | `test_engine::test_stop_and_restart_continues_only_pending`, `test_crash_during_run_recovers`, `test_ui::test_stop_then_continue_after_restart` |
| Работа кэша (TTL, период, принудительная перепроверка) | `test_engine::test_cache_hit_skips_requests`, `test_cache_respects_period_ttl_and_force` |
| Пауза и возобновление | `test_engine::test_pause_and_resume`, `test_ui::test_pause_resume_and_ui_responsive` |
| Параллельность ≤ 5 | `test_engine::test_full_run_respects_concurrency` (ровно 5 одновременно), `test_concurrency_setting_lower` |
| Экспорт во все форматы, formula injection | `test_exporters::*` (в т.ч. проверка отсутствия `<f>` в XML листа) |
| Флаги | `test_core::test_flags_present_and_valid` (257 PNG), скриншоты таблицы/статистики, `--selftest` в EXE |
| 1920×1080 | `test_ui::test_layout_1920x1080`, скриншоты окна 1920×1040 (тёмная и светлая темы) |
| Отсутствие зависаний | `test_ui::test_pause_resume_and_ui_responsive`: макс. пауза цикла событий < 0,5 с во время проверки |
| Отсутствие утечки ключа | `test_security::*`: побайтовый поиск ключа в SQLite/WAL, журналах, настройках, всех экспортах |
| Скроллбары: hitbox 24/20 px, толщина 7→11 px, бегунок ≥ 48 px, tracking, ScrollPerPixel (20/100/1000 IP, обе темы) | `test_scrollbar::test_geometry_modes_and_min_handle`, `test_hover_expands_without_geometry_change` |
| Захват рядом с бегунком, клик по дорожке, контраст при перетаскивании, Shift+колесо | `test_scrollbar::test_press_beside_visible_handle_starts_drag`, `test_press_near_handle_end_and_vertical_side`, `test_track_click_pages_instead_of_drag`, `test_drag_is_more_contrast`, `test_shift_wheel_scrolls_horizontally` |
| Нет сброса позиции/размера при обновлениях и во время перетаскивания | `test_scrollbar::test_updates_do_not_move_or_resize_during_drag`, `test_updates_keep_scroll_position` |
| Масштаб Windows 100/125/150 % | `test_scrollbar::test_windows_scaling` (отдельный процесс с `QT_SCALE_FACTOR`), контактные листы скриншотов |
| Автопереход к результатам (успех, всё из кэша, без модальных окон) | `test_ui_flow::test_success_opens_results_without_modal`, `test_all_from_cache_opens_results` |
| Нет перехода: пауза/остановка, лимит, 401, пользователь ушёл, настройка выключена | `test_ui_flow::test_pause_and_stop_do_not_switch`, `test_limit_exhausted_does_not_switch`, `test_critical_error_does_not_switch`, `test_user_navigation_during_run_is_respected`, `test_option_disabled_keeps_page` |
| Настройка по умолчанию, Ctrl+Enter | `test_ui_flow::test_auto_open_setting_default_and_persisted`, `test_ctrl_enter_starts_check[Return/Enter]` |
| Лимиты: смена ключа/аккаунта, любой тариф, «Не синхронизировано», удаление ключа | `test_ui_flow::test_key_replacement_resets_and_resyncs_limits`, `test_same_key_resave_keeps_limits_and_delete_resets`, `test_unsaved_key_test_does_not_touch_saved_limits`, `test_no_rate_headers_shows_not_synced`, `test_key_change_blocked_while_running` |
| Лимиты при параллельных ответах не по порядку | `test_engine::test_parallel_out_of_order_responses_keep_true_remaining` (тариф 7500, случайные задержки), `test_rate_merge_out_of_order_and_new_window`, `test_reset_rate_state` |
| Демо-режим без ключа | `test_engine::test_demo_mode_no_cache_no_rate_state`, `test_ui::test_full_demo_run_results_and_filters` |

Проверка EXE (`dist\IP-Intelligence.exe`):
- `IP-Intelligence.exe --selftest report.json` → код 0, `all_ok: true`, `frozen: true`: Babel ru/en, флаги, парсер,
  keyring = `WinVaultKeyring`, хранилище сертификатов Windows, экспорт XLSX, TLS до `api.abuseipdb.com`
  (HTTP 401 без ключа — ожидаемо).
- Запуск GUI с отдельной папкой данных: окно «IP Intelligence — AbuseIPDB Bulk Checker» открывается, корректно
  закрывается (`Завершение работы` в журнале), создаются БД и журнал.

## Не проверено / ограничения
- **Реальный ключ AbuseIPDB не использовался** (его нет в среде разработки). Контракт запроса сверен с
  официальной документацией и закреплён тестом; первая проверка с настоящим ключом — на стороне пользователя
  («Настройки → Проверить ключ», расходует 1 запрос).
- Заголовки `X-RateLimit-*` в документации показаны для ответа 429; если API не присылает их на успешных
  ответах, лимит отображается как «Не синхронизировано» до первого ответа с заголовками, а счётчик
  «запросов сегодня» ведётся локально.
- Масштабирование 125/150 % проверено через `QT_SCALE_FACTOR` (offscreen-рендер), а не на физическом мониторе
  с системным масштабом; Qt использует тот же механизм device pixel ratio.
- EXE не подписан — Windows SmartScreen может показать предупреждение при первом запуске.
- Onefile-EXE распаковывается во временную папку: первый запуск занимает несколько секунд.
- Интерфейс только на русском; настройка «Язык» меняет язык названий стран/категорий/типов сети.
- Значки навигации используют системный шрифт Segoe Fluent Icons / Segoe MDL2 Assets (есть в Windows 10/11).

## Принятые архитектурные решения
См. `ARCHITECTURE.md`, таблица «Ключевые решения» (D1–D8).

## Следующие действия
1. Проверка с реальным ключом: «Проверить ключ», затем 10–20 IP; сверить значения с сайтом AbuseIPDB.
2. По результатам — при необходимости скорректировать отображение лимита (наличие заголовков на 200).
3. Пункты `ROADMAP.md` v1.2 (подпись EXE, инсталлятор).
