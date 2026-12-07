# CHECKPOINT

**Версия:** 1.4.0 · **Дата:** 2026-12-07 · **Статус:** ввод IP для SOC-аналитика готов, релиз v1.4.0 опубликован.

## Выполнено
- Архитектура и SSOT-документация (`docs/`).
- Ядро, парсеры, SQLite (сессии/очередь/кэш/лимит), API-клиент, демо-клиент, движок проверки.
- GUI: 5 разделов, тёмная/светлая темы, флаги, контекстное меню, фильтры, колонки, экспорт.
- Экспорт XLSX/CSV/JSON/TXT.
- 102 автотеста (из них 42 новых в 1.1.0), визуальная проверка, аудит, lint (ruff F/E9/B).
- 1.1.0: скроллбары с увеличенной зоной захвата, автопереход к результатам, Ctrl+Enter, лимиты API по ключу.
- 1.2.0: адаптивная компоновка всех разделов, сворачиваемое меню, минимальный размер окна 640×480,
  аудит компоновки (`tests/layout_audit.py`) и 24 GUI-теста адаптивности; всего 126 автотестов.
- 1.3.0: система тем (design tokens, 8 встроенных тем + «Системная»), редактор «Настройки → Оформление»,
  пользовательские темы, импорт/экспорт JSON, проверка WCAG, подписи уровня риска; 87 новых тестов
  (`tests/test_themes.py`), аудит компоновки охватывает вкладку «Оформление»; всего 213 автотестов.
- 1.4.0: ввод IP для SOC-аналитика — автоматический локальный анализ (debounce 300 мс, в фоне), подсветка
  адресов в исходном тексте, предпросмотр уникальных адресов с ручным исключением, «Оставить только IP» (с Ctrl+Z),
  «Копировать извлечённые IP», обезвреженные IOC `[.]`/`(.)`, фильтр по явно указанным полям Source/Destination,
  счётчики (найдено/уникальных/исключено/некорректных/в кэше/запросов к API); 59 новых тестов
  (`tests/test_ioc_input.py`, корпус `tests/data/soc_logs.txt`); всего 272 автотеста.
- Сборка `dist\IP-Intelligence.exe` (onefile, ~48 МБ) и проверка EXE.

## Результаты тестирования
1.3.0: `.\build.ps1` (pytest + PyInstaller) → **213 passed** за 5 мин 37 с, EXE 48,0 МБ,
SHA-256 `AC61563BFAF1244F094C5A648E19789970BC0F6FECE027F13B8ADE183CAE2092`. Lint: `uvx ruff@latest check app tests main.py scripts --select F,E9,B --ignore B008,B905 --line-length 120` → без замечаний.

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
| Адаптивность: 1920×1080, 1600×900, 1366×768, 1280×720, 1024×768 и минимум 640×480, обе темы | `test_responsive::test_no_overlap_clipping_or_overflow` — аудит всех 5 разделов: пересечения, обрезание текста (в т.ч. перенесённого и заголовков таблиц), выход за границы окна/области, горизонтальное переполнение |
| Перенос строк: широкое окно — прежняя раскладка, узкое — поиск отдельно, фильтры в несколько рядов; зазоры ≥ 8 px | `test_responsive::test_results_toolbar_single_row_wide_and_wraps_narrow`, `test_spacing_at_least_8px` |
| Свёрнутое меню с подсказками | `test_responsive::test_sidebar_collapses_to_icons_with_tooltips`, `test_compact_limit_text` |
| Минимальный размер окна | `test_responsive::test_minimum_size_is_small_and_enforced` |
| Сохранение фильтров, выделения, прокрутки; отсутствие мерцания | `test_responsive::test_filters_selection_and_scroll_preserved_on_resize`, `test_resize_sweep_is_stable_without_flicker` (проход 1920→640→1920 px: ни одного показа/скрытия элементов, меню переключается ровно 2 раза, геометрия детерминирована) |
| Адаптивность при масштабе 125/150 % | `test_responsive::test_windows_scaling_layout` (разрешения экрана → логический размер окна, аудит всех разделов), скриншоты |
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
| Темы: все встроенные темы во всех разделах (включая обе вкладки «Настроек») | `test_themes::test_every_builtin_theme_in_every_section` — аудит компоновки, QSS и палитра каждой темы, hitbox скроллбара |
| Переключение и сохранение активной темы между запусками | `test_themes::test_active_theme_persists_across_restart`, `test_settings_compatibility` (настройки 1.2 `dark`/`light`) |
| Живой предпросмотр, «Отменить», «Применить», «Восстановить стандартные настройки», некорректный цвет | `test_themes::test_editor_live_preview_cancel_apply_and_restore` |
| Создание/переименование/дублирование/удаление, импорт/экспорт, повреждённый импорт | `test_themes::test_user_theme_management`, `test_import_export`, `test_store_*` |
| Некорректные значения, повреждённые/слишком большие/не UTF-8 файлы, QSS/код/внешние ресурсы | `test_themes::test_invalid_values_fall_back_with_warnings`, `test_structural_errors_rejected`, `test_store_skips_corrupted_and_oversized_files`, `test_qss_code_and_external_resources_ignored`, `test_invalid_font_names`, `test_corrupted_active_user_theme_falls_back` |
| Смена темы во время проверки IP | `test_themes::test_theme_change_during_running_check` (60 IP, 3 темы + живая правка, проверка завершается) |
| Результаты, фильтры, выделение, сортировка, прокрутка не сбрасываются | `test_themes::test_theme_change_keeps_results_filters_selection_scroll` |
| Шрифты (Segoe UI 14, Arial 8, Times New Roman 12) и плотности при 640×480; редактор при 640×480 | `test_themes::test_fonts_and_densities_at_minimum_window`, `test_editor_fits_minimum_window` |
| Толщина скроллбаров 4/12 px при неизменном hitbox 20/24 px, анимации выключены | `test_themes::test_scrollbar_visual_thickness_keeps_hitbox` |
| «Системная» тема следует Windows; контраст WCAG встроенных тем; нет жёстко заданных цветов в `app/ui` и QSS | `test_themes::test_system_theme_follows_windows`, `test_builtin_themes_complete_and_readable`, `test_hardcoded_colors_removed_from_ui_sources` |
| Темы при масштабе 100/125/150 % | контактные листы 9 тем × 6 разделов (1366×768 физ.), аудит компоновки без замечаний; `test_responsive::test_windows_scaling_layout` |
| SOC-ввод: обезвреженные IOC `8[.]8[.]8[.]8`, `8(.)8(.)8(.)8`, `[dot]`; позиции в исходном тексте | `test_ioc_input::test_defanged_iocs_positions_in_source_text`, `test_defanged_extraction_and_counts` |
| Форматы обезличенных журналов: syslog/sshd, RFC 5424, CEF, LEEF, FortiGate, ECS JSON, Suricata EVE (IPv6), Windows XML/текст 4625/5156, nginx, URL, Cisco ASA, PAN-OS CSV, тикет, письмо с IOC | `test_ioc_input::test_soc_log_formats_extracted` (корпус `tests/data/soc_logs.txt`) |
| Направление только из явно указанных полей (src/dst, Source IP, source.ip, `<Source><Ip>`, `src outside:` …), без угадывания | `test_ioc_input::test_soc_log_directions_are_explicit_only`, `test_key_direction`, `test_field_direction_contexts` |
| Фильтр по полю, ручное исключение, кэш, ожидаемый расход API | `test_ioc_input::test_selection_filter_exclusions_and_cache`, `test_exclusion_filter_and_start_use_selected_addresses` |
| Автоанализ с debounce не обращается к API (клиенты подменены на падающие) | `test_ioc_input::test_auto_analysis_is_debounced_and_local` |
| Подсветка различает состояния не только цветом; смена темы перекрашивает | `test_ioc_input::test_highlighting_marks_states_not_only_by_color` |
| Исходный текст меняется только по «Оставить только IP», Ctrl+Z возвращает; копирование | `test_ioc_input::test_keep_only_ips_is_explicit_and_undoable`, `test_copy_extracted_ips`, `test_empty_and_fully_excluded_input` |
| Большие объёмы без зависания | `test_ioc_input::test_large_log_extraction_is_linear`, `test_large_paste_keeps_ui_responsive` (макс. пауза цикла событий < 0,5 с, обновление подсветки < 0,2 с) |
| Исходные журналы не попадают на диск | `test_ioc_input::test_source_logs_are_not_written_to_disk` (маркер ищется побайтово во всех файлах папки данных) |
| Компоновка раздела ввода 1366/1024/640, светлая и Dracula; анализ после закрытия приложения | `test_ioc_input::test_check_page_layout_with_logs`, `test_analysis_finishing_after_shutdown_is_ignored`; аудит `test_responsive` |
| Демо-режим без ключа | `test_engine::test_demo_mode_no_cache_no_rate_state`, `test_ui::test_full_demo_run_results_and_filters` |

Проверка EXE (`dist\IP-Intelligence.exe`):
- `IP-Intelligence.exe --selftest report.json` → код 0, `all_ok: true`, `frozen: true`: Babel ru/en, флаги, парсер,
  keyring = `WinVaultKeyring`, хранилище сертификатов Windows, экспорт XLSX, TLS до `api.abuseipdb.com`
  (HTTP 401 без ключа — ожидаемо).
- Запуск GUI с отдельной папкой данных: окно «IP Intelligence — AbuseIPDB Bulk Checker» открывается, корректно
  закрывается (`Завершение работы` в журнале), создаются БД, журнал и папка `themes`. (1.3.0: `--selftest` →
  `all_ok: true`, `version: 1.3.0`.)

1.4.0: `.\build.ps1` → **272 passed** за 6 мин 39 с, EXE 48,0 МБ,
SHA-256 `A2F0DE8CC851A9738611CD977D63EC7C7F8305105DE6DF9A5B617E07CB9A3DE5`; `--selftest` → `all_ok: true`,
`version: 1.4.0`, `frozen: true`; lint (та же команда ruff) → без замечаний. Замеры offscreen на машине разработки:
2,5 МБ текста — анализ 1,6 с, макс. пауза интерфейса 42 мс; 12,7 МБ (216 тыс. адресов) — анализ 6–7 с,
макс. пауза 75 мс; обновление подсветки 4–7 мс.

## Не проверено / ограничения
- **Реальный ключ AbuseIPDB не использовался** (его нет в среде разработки). Контракт запроса сверен с
  официальной документацией и закреплён тестом; первая проверка с настоящим ключом — на стороне пользователя
  («Настройки → Проверить ключ», расходует 1 запрос).
- Заголовки `X-RateLimit-*` в документации показаны для ответа 429; если API не присылает их на успешных
  ответах, лимит отображается как «Не синхронизировано» до первого ответа с заголовками, а счётчик
  «запросов сегодня» ведётся локально.
- Тесты интерфейса используют offscreen-платформу со шрифтами Windows (`QT_QPA_FONTDIR`), поэтому метрики текста
  совпадают с реальными; окно на физическом мониторе вручную не проверялось.
- Масштабирование 125/150 % проверено через `QT_SCALE_FACTOR` (offscreen-рендер), а не на физическом мониторе
  с системным масштабом; Qt использует тот же механизм device pixel ratio.
- EXE не подписан — Windows SmartScreen может показать предупреждение при первом запуске.
- Onefile-EXE распаковывается во временную папку: первый запуск занимает несколько секунд.
- Интерфейс только на русском; настройка «Язык» меняет язык названий стран/категорий/типов сети.
- Смена темы занимает ≈ 0,3–0,6 с (перестилизация всех виджетов Qt, синхронная операция главного потока; измерено
  offscreen на машине разработки). Проверка IP идёт в отдельном потоке и не прерывается; живая правка в редакторе
  применяется ко всему окну после паузы 300 мс, образец редактора обновляется мгновенно.
- Шрифт «Segoe UI Variable Text» (по умолчанию в темах) есть в Windows 11; в Windows 10 используется Segoe UI.
- SOC-ввод: направление определяется только по имени поля непосредственно перед адресом (ключ JSON/XML, `src=`,
  `Source IP:`); позиционные форматы без имён полей (PAN-OS CSV, строка nginx) остаются «без направления» и при
  включённом фильтре Source/Destination не проверяются. Подсвечивается видимая часть текста (до 4000 адресов
  на экран). Анализ очень больших вставок (десятки МБ) занимает секунды — интерфейс отзывчив, кнопки дожидаются
  результата. Исходный текст хранится только в памяти; в журнал пишется лишь сводка счётчиков.
- Значки навигации используют системный шрифт Segoe Fluent Icons / Segoe MDL2 Assets (есть в Windows 10/11).

## Принятые архитектурные решения
См. `ARCHITECTURE.md`, таблица «Ключевые решения» (D1–D16), разделы «Темы оформления» и «Ввод для SOC».

## Следующие действия
1. Проверка с реальным ключом: «Проверить ключ», затем 10–20 IP; сверить значения с сайтом AbuseIPDB.
2. По результатам — при необходимости скорректировать отображение лимита (наличие заголовков на 200).
3. Отдельная задача: подпись EXE через SignPath (`ROADMAP.md`); затем кандидаты v1.5.
