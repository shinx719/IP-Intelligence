"""Раздел «Проверка IP»: ввод/импорт адресов, автоматический локальный анализ, сводка, запуск, пауза, стоп.

Анализ выполняется в фоне через ANALYSIS_DELAY_MS после последнего изменения текста и не обращается к AbuseIPDB
(только локальный разбор и кэш SQLite). Исходный текст не сохраняется на диск и меняется только по кнопке
«Оставить только IP» (одно действие отмены — Ctrl+Z).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import shiboken6
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.database.repository import SessionStatus
from app.parsers.file_import import FILE_DIALOG_FILTER, SUPPORTED_SUFFIXES
from app.services.import_service import FIELD_FILTERS, ImportSummary, Selection, summarize_files, summarize_text
from app.ui.flow import FlowRow, SplitRow
from app.ui.ip_preview import CHECK, LEGEND, MANUAL, InputHighlighter, IpPreviewModel
from app.ui.state import AppState
from app.ui.tasks import run_in_background
from app.ui.widgets import accent, danger, page_header

MAX_LOG_LINES = 300
ANALYSIS_DELAY_MS = 300  # пауза после изменения текста перед автоматическим анализом
SPLIT_BREAKPOINT = 820  # ширина, с которой список адресов стоит справа от поля ввода


class IpInput(QPlainTextEdit):
    files_dropped = Signal(list)
    submit_requested = Signal()  # Ctrl+Enter

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IpInput")
        self.setAcceptDrops(True)
        self.setPlaceholderText(
            "Вставьте IP-адреса, список или фрагмент журнала: Syslog, CEF, LEEF, JSON, XML, URL, письма с IOC\n"
            "(в т.ч. 8[.]8[.]8[.]8). Адреса найдутся автоматически; можно перетащить файлы TXT, LOG, CSV, XLSX.\n\n"
            "Пример:\n185.220.101.1\n8.8.8.8:53\n[2606:4700:4700::1111]:443\n"
            "Dec 7 12:30:45 sshd[811]: Failed password for root from 45.33.32.156 port 22"
        )

    def keyPressEvent(self, event) -> None:
        ctrl = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if ctrl and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):  # Enter и Enter цифрового блока
            event.accept()
            self.submit_requested.emit()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class CheckPage(QWidget):
    open_results = Signal()

    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.state = state
        self._summary: ImportSummary | None = None  # последний анализ текста
        self._gen = 0  # номер версии текста/настроек
        self._summary_gen = -1  # версия, к которой относится _summary
        self._analysis_running = False
        self._after_analysis: list = []  # действия, ожидающие актуального анализа (запуск, копирование…)
        self._manual: set[str] = set()  # исключённые пользователем адреса
        self._busy = False
        self._debounce = QTimer(self, singleShot=True, interval=ANALYSIS_DELAY_MS, timeout=self._run_analysis)
        self._build()
        state.progress.connect(self._on_progress)
        state.log_message.connect(self.append_log)
        state.run_state_changed.connect(self._on_run_state)
        state.settings_changed.connect(self._on_text_changed)  # кэш и параметры — анализ заново
        state.themes.changed.connect(self._on_theme_changed)
        self.refresh_banner()
        self._update_buttons()

    # ---------- UI ----------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        root.addWidget(page_header(
            "Проверка IP-адресов",
            "Адреса извлекаются локально; в AbuseIPDB передаются только сами IP и параметры запроса.",
        ))

        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(14, 10, 14, 10)
        banner_row = FlowRow(h_spacing=10)
        self.banner_label = QLabel()
        self.banner_label.setWordWrap(True)
        self.banner_resume = accent(QPushButton("Продолжить проверку"))
        self.banner_resume.clicked.connect(self._resume_unfinished)
        self.banner_open = QPushButton("Открыть результаты")
        self.banner_open.clicked.connect(self._open_unfinished)
        self.banner_label.setMinimumWidth(240)
        banner_row.add(self.banner_label, 1)
        banner_row.add(self.banner_open)
        banner_row.add(self.banner_resume)
        banner_layout.addWidget(banner_row)
        root.addWidget(self.banner)
        self._unfinished_id: int | None = None

        toolbar = FlowRow()
        self.btn_paste = QPushButton("Вставить из буфера")
        self.btn_paste.clicked.connect(self._paste)
        self.btn_import = QPushButton("Импорт файла…")
        self.btn_import.clicked.connect(self._import_dialog)
        self.btn_clear = QPushButton("Очистить")
        self.btn_clear.clicked.connect(self._clear)
        self.btn_only_ips = QPushButton("Оставить только IP")
        self.btn_only_ips.setToolTip("Заменить текст списком найденных адресов (Ctrl+Z — вернуть исходный текст)")
        self.btn_only_ips.clicked.connect(self._only_ips)
        self.btn_copy_ips = QPushButton("Копировать извлечённые IP")
        self.btn_copy_ips.setToolTip("Скопировать в буфер обмена адреса, которые будут проверены")
        self.btn_copy_ips.clicked.connect(self._copy_ips)
        for b in (self.btn_paste, self.btn_import, self.btn_clear):
            toolbar.add(b)
        toolbar.add_stretch(1)
        toolbar.add(self.btn_only_ips)
        toolbar.add(self.btn_copy_ips)
        root.addWidget(toolbar)

        self.input = IpInput()
        self.input.setMinimumHeight(140)
        self.input.files_dropped.connect(self._import_files)
        self.input.textChanged.connect(self._on_text_changed)
        self.highlighter = InputHighlighter(self.input)

        preview = QFrame()
        preview.setObjectName("Summary")
        pl = QVBoxLayout(preview)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(8)
        head = FlowRow(h_spacing=10)
        title = QLabel("Извлечённые адреса")
        title.setObjectName("SubTitle")
        self.field_filter = QComboBox()
        for key, label in FIELD_FILTERS.items():
            self.field_filter.addItem(label, key)
        self.field_filter.setToolTip("Только адреса из явно названных полей журнала: Source IP, src_ip, src, "
                                     "srcip, source.ip, Destination IP, dst_ip, dst… Направление не угадывается.")
        self.field_filter.currentIndexChanged.connect(lambda _i: self._refresh_view())
        self.btn_include_all = QPushButton("Вернуть исключённые")
        self.btn_include_all.setToolTip("Снова включить в проверку адреса, исключённые вручную")
        self.btn_include_all.clicked.connect(self._include_all)
        head.add(title, 1)
        head.add(self.field_filter)
        head.add(self.btn_include_all)
        pl.addWidget(head)
        self.preview_model = IpPreviewModel(self)
        self.preview_model.toggled.connect(self._on_toggled)
        self.preview = QListView()
        self.preview.setObjectName("IpPreview")
        self.preview.setModel(self.preview_model)
        self.preview.setUniformItemSizes(True)
        self.preview.setMinimumHeight(120)
        pl.addWidget(self.preview, 1)
        self.legend = QLabel(LEGEND)
        self.legend.setObjectName("Muted")
        self.legend.setWordWrap(True)
        pl.addWidget(self.legend)
        preview.setMinimumWidth(260)
        self.split = SplitRow(self.input, preview, SPLIT_BREAKPOINT)
        root.addWidget(self.split, 3)

        self.summary_box = QFrame()
        self.summary_box.setObjectName("Summary")
        sl = QVBoxLayout(self.summary_box)
        sl.setContentsMargins(14, 10, 14, 10)
        self.summary_label = QLabel("Вставьте текст — адреса будут найдены автоматически.")
        self.summary_label.setWordWrap(True)
        self.summary_details = QLabel()
        self.summary_details.setObjectName("Muted")
        self.summary_details.setWordWrap(True)
        sl.addWidget(self.summary_label)
        sl.addWidget(self.summary_details)
        root.addWidget(self.summary_box)

        controls = FlowRow()
        self.btn_start = accent(QPushButton("Запустить проверку"))
        self.btn_start.clicked.connect(self._start)
        self.btn_start.setToolTip("Ctrl+Enter в поле ввода")
        self.input.submit_requested.connect(self._start_from_shortcut)
        self.btn_pause = QPushButton("Пауза")
        self.btn_pause.clicked.connect(self.state.pause)
        self.btn_resume = QPushButton("Продолжить")
        self.btn_resume.clicked.connect(self._resume_clicked)
        self.btn_stop = danger(QPushButton("Остановить"))
        self.btn_stop.clicked.connect(self.state.stop)
        for b in (self.btn_start, self.btn_pause, self.btn_resume, self.btn_stop):
            b.setMinimumWidth(120)
            controls.add(b)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setMinimumWidth(160)
        controls.add(self.progress, 1)
        self.counter = QLabel("Обработано: 0 из 0")
        self.counter.setMinimumWidth(170)
        self.counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        controls.add(self.counter)
        root.addWidget(controls)

        self.status_label = QLabel("Готово к работе")
        self.status_label.setObjectName("Muted")
        root.addWidget(self.status_label)

        self.log_list = QListWidget()
        self.log_list.setMaximumHeight(130)
        root.addWidget(self.log_list, 1)

    # ---------- банер незавершённой проверки ----------
    def refresh_banner(self) -> None:
        info = self.state.repo.latest_unfinished_session()
        running_id = self.state.worker.session_id if self.state.is_running else None
        if info is None or info.id == running_id:
            self.banner.hide()
            self._unfinished_id = None
            return
        self._unfinished_id = info.id
        mode = " (демо)" if info.demo else ""
        self.banner_label.setText(
            f"Незавершённая проверка #{info.id}{mode} «{info.name}»: обработано {info.total - info.pending} из "
            f"{info.total}, в очереди {info.pending}. Статус: {SessionStatus.label(info.status)}."
        )
        self.banner.show()

    def _resume_unfinished(self) -> None:
        if self._unfinished_id is not None:
            self.start_session(self._unfinished_id)

    def _open_unfinished(self) -> None:
        if self._unfinished_id is not None:
            self.state.load_session(self._unfinished_id)
            self.open_results.emit()

    # ---------- ввод ----------
    def _paste(self) -> None:
        text = QApplication.clipboard().text()
        if not text:
            self.append_log("Буфер обмена не содержит текста")
            return
        cursor = self.input.textCursor()
        if self.input.toPlainText() and not self.input.toPlainText().endswith("\n"):
            cursor.movePosition(cursor.MoveOperation.End)
            cursor.insertText("\n")
        cursor.insertText(text)

    def _clear(self) -> None:
        self._manual.clear()
        self.input.clear()

    def _import_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Импорт IP-адресов", "", FILE_DIALOG_FILTER)
        if files:
            self._import_files([Path(f) for f in files])

    def _import_files(self, paths: list[Path]) -> None:
        unsupported = [p.name for p in paths if p.suffix.lower() not in SUPPORTED_SUFFIXES]
        if unsupported:
            self.append_log("Формат не поддерживается, файл будет прочитан как текст: " + ", ".join(unsupported))
        s = self.state.settings
        self._set_busy(True, f"Чтение файлов: {len(paths)}…")

        def job():
            return summarize_files(paths, self.state.db_path, max_age_days=s.max_age_days, verbose=s.verbose,
                                   ttl_hours=s.cache_ttl_hours, use_cache=not s.demo_mode)

        def done(summary: ImportSummary):
            self._set_busy(False)
            for err in summary.file_errors:
                self.append_log("Ошибка импорта: " + err)
            ips = summary.extraction.unique
            self.append_log("Файлы: " + summary.describe())
            if not ips:
                self.append_log("В файлах не найдено глобальных IP-адресов")
                return
            existing = self.input.toPlainText().strip()
            self.input.setPlainText((existing + "\n" if existing else "") + "\n".join(ips))
            self.append_log(f"Импортировано из файлов: {len(ips)} уникальных глобальных адрес(ов)")

        run_in_background(job, done, self._on_task_error)

    # ---------- автоматический анализ (локально, без запросов к API) ----------
    def _on_text_changed(self) -> None:
        self._gen += 1
        self._debounce.start()

    @property
    def analysis_ready(self) -> bool:
        """Сводка соответствует текущему тексту и настройкам."""
        return self._summary_gen == self._gen and not self._analysis_running

    def _run_analysis(self) -> None:
        self._debounce.stop()
        if self.state.closed:
            return  # приложение закрывается
        if self._analysis_running:
            return  # по завершении текущего анализа будет запущен новый
        gen, text = self._gen, self.input.toPlainText()
        if not text.strip():
            self._apply_summary(None, gen)
            return
        s = self.state.settings
        self._analysis_running = True
        self.summary_label.setText("Анализ текста…")

        def job():
            return summarize_text(text, self.state.db_path, max_age_days=s.max_age_days, verbose=s.verbose,
                                  ttl_hours=s.cache_ttl_hours, use_cache=not s.demo_mode)

        def done(summary: ImportSummary):
            if self.state.closed or not shiboken6.isValid(self.preview):
                return  # окно или приложение закрыто, пока шёл анализ
            self._analysis_running = False
            self._apply_summary(summary, gen)
            if gen != self._gen and (self._after_analysis or not self._debounce.isActive()):
                self._run_analysis()  # текст изменился во время анализа

        def failed(message: str):
            if self.state.closed or not shiboken6.isValid(self.preview):
                return
            self._analysis_running = False
            self._after_analysis.clear()
            self._on_task_error(message)

        run_in_background(job, done, failed)

    def _apply_summary(self, summary: ImportSummary | None, gen: int) -> None:
        if gen != self._gen:
            return  # результат для устаревшего текста
        self._summary, self._summary_gen = summary, gen
        self._refresh_view()
        actions, self._after_analysis = self._after_analysis, []
        for action in actions:
            action()

    def _with_analysis(self, action) -> None:
        """Выполняет действие с актуальной сводкой (при необходимости — сразу после анализа)."""
        if self.analysis_ready:
            action()
            return
        self._after_analysis.append(action)
        if not self._analysis_running:
            self._run_analysis()

    def _field_filter(self) -> str:
        return self.field_filter.currentData() or "all"

    def selection(self) -> Selection | None:
        if self._summary is None:
            return None
        return self._summary.select(self._field_filter(), self._manual)

    def _refresh_view(self) -> None:
        bar = self.preview.verticalScrollBar()
        scroll = bar.value()
        status = self.preview_model.set_summary(self._summary, self._field_filter(), self._manual)
        bar.setValue(scroll)
        self.highlighter.set_status(status)
        self._update_counters()

    def _on_toggled(self, ip: str, include: bool) -> None:
        if include:
            self._manual.discard(ip)
        else:
            self._manual.add(ip)
        self.highlighter.status[ip] = CHECK if include else MANUAL
        self.highlighter.schedule()
        self._update_counters()

    def _include_all(self) -> None:
        if self._manual:
            self._manual.clear()
            self._refresh_view()

    def _on_theme_changed(self, _theme) -> None:
        self.highlighter.restyle()
        self.preview.viewport().update()

    def _update_counters(self) -> None:
        summary, sel = self._summary, self.selection()
        self.btn_include_all.setEnabled(bool(self._manual))
        if summary is None or sel is None:
            self.summary_label.setText("Поле ввода пустое: вставьте адреса, журнал или импортируйте файл."
                                       if not self.input.toPlainText().strip() else "IP-адреса не найдены.")
            self.summary_details.clear()
            return
        ex = summary.extraction
        self.summary_label.setText(summary.describe(sel))
        details = []
        if exclusions := summary.exclusion_details(sel):
            details.append("Исключены: " + exclusions)
        if ex.invalid_samples:
            details.append("Некорректные (примеры): " + ", ".join(ex.invalid_samples[:8]))
        if ex.duplicates:
            details.append(f"Дубликатов удалено: {ex.duplicates}")
        if ex.defanged:
            details.append(f"Обезвреженных записей (8[.]8[.]8[.]8): {ex.defanged}")
        if self._field_filter() != "all" and not ex.directions:
            details.append("В тексте нет явно названных полей Source/Destination — фильтр по полю не находит адресов.")
        demo = self.state.settings.demo_mode
        usage = (f"Ожидаемый расход лимита API: {sel.to_request} запрос(ов)"
                 + (" — демо-режим, лимит не расходуется." if demo else ". Запросы отправляются только после "
                    "запуска проверки."))
        details.append(usage)
        rate = self.state.rate_state()
        if not demo and rate.remaining is not None and sel.to_request > rate.remaining:
            details.append(
                f"Внимание: к запросу {sel.to_request}, а остаток дневного лимита {rate.remaining}. "
                "Проверка остановится при исчерпании лимита; очередь сохранится."
            )
        self.summary_details.setText("\n".join(details))

    # ---------- действия со списком ----------
    def _only_ips(self) -> None:
        self._with_analysis(self._only_ips_now)

    def _only_ips_now(self) -> None:
        summary = self._summary
        keep = [ip for ip in summary.extraction.unique if summary.passes(ip, self._field_filter())] if summary else []
        if not keep:
            self.status_label.setText("Нет адресов, которые можно оставить: текст не изменён.")
            return
        cursor = QTextCursor(self.input.document())
        cursor.beginEditBlock()  # одно действие: Ctrl+Z возвращает исходный текст
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText("\n".join(keep))
        cursor.endEditBlock()
        self.append_log(f"В поле оставлены только IP-адреса ({len(keep)}). Исходный текст — Ctrl+Z.")

    def _copy_ips(self) -> None:
        self._with_analysis(self._copy_ips_now)

    def _copy_ips_now(self) -> None:
        sel = self.selection()
        if not sel or not sel.ips:
            self.status_label.setText("Нет адресов для копирования.")
            return
        QApplication.clipboard().setText("\n".join(sel.ips))
        self.status_label.setText(f"Скопировано адресов: {len(sel.ips)}")

    # ---------- запуск ----------
    def _start_from_shortcut(self) -> None:
        if self.btn_start.isEnabled():
            self._start()

    def _start(self) -> None:
        if self.state.is_running:
            return
        self._with_analysis(self._start_now)

    def _start_now(self) -> None:
        if self.state.is_running:
            return
        sel = self.selection()
        if not sel or not sel.ips:
            reason = ("Все найденные адреса исключены вручную или фильтром полей."
                      if sel and (sel.user_excluded or sel.filtered)
                      else "Не найдено ни одного глобального IP-адреса для проверки.")
            QMessageBox.information(self, "Нет адресов", reason)
            return
        stamp = datetime.now().strftime("%d.%m.%Y %H:%M")
        session_id = self.state.create_session(sel.ips, f"{stamp} — {len(sel.ips)} IP")
        self.start_session(session_id)

    def start_session(self, session_id: int) -> None:
        error = self.state.start(session_id)
        if error:
            QMessageBox.warning(self, "Невозможно запустить проверку", error)
            return
        self.banner.hide()
        self.append_log(f"Сессия #{session_id}: проверка запущена")
        self._update_buttons()

    def _resume_clicked(self) -> None:
        if self.state.is_running:
            self.state.resume()
        elif self.state.current_session_id is not None:
            self.start_session(self.state.current_session_id)

    # ---------- события ----------
    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)
        self.counter.setText(f"Обработано: {done} из {total}")

    def _on_run_state(self, status: str) -> None:
        self.status_label.setText("Статус: " + SessionStatus.label(status))
        self._update_buttons()
        if not self.state.is_running:
            self.refresh_banner()

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self._busy = busy
        if message:
            self.status_label.setText(message)
        elif not busy:
            self.status_label.setText("Готово к работе")
        self._update_buttons()

    def _update_buttons(self) -> None:
        running = self.state.is_running
        paused = running and self.state.paused
        can_continue = (not running and self.state.current_session_id is not None
                        and (info := self.state.repo.get_session(self.state.current_session_id)) is not None
                        and info.pending > 0)
        self.btn_start.setEnabled(not running and not self._busy)
        self.btn_import.setEnabled(not self._busy)
        self.btn_pause.setEnabled(running and not paused)
        self.btn_resume.setEnabled(paused or bool(can_continue))
        self.btn_stop.setEnabled(running)

    def _on_task_error(self, message: str) -> None:
        self._set_busy(False)
        QMessageBox.critical(self, "Ошибка", message)

    def append_log(self, message: str) -> None:
        if not message:
            return
        self.log_list.addItem(f"{datetime.now():%H:%M:%S}  {message}")
        while self.log_list.count() > MAX_LOG_LINES:
            self.log_list.takeItem(0)
        self.log_list.scrollToBottom()
