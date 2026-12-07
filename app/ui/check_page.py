"""Раздел «Проверка IP»: ввод/импорт адресов, сводка, запуск, пауза, стоп, прогресс."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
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
from app.services.import_service import ImportSummary, summarize_files, summarize_text
from app.ui.flow import FlowRow
from app.ui.state import AppState
from app.ui.tasks import run_in_background
from app.ui.widgets import accent, danger, page_header

MAX_LOG_LINES = 300


class IpInput(QPlainTextEdit):
    files_dropped = Signal(list)
    submit_requested = Signal()  # Ctrl+Enter

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IpInput")
        self.setAcceptDrops(True)
        self.setPlaceholderText(
            "Вставьте IP-адреса, список или фрагмент журнала (IPv4, IPv6, адреса с портами).\n"
            "Можно перетащить сюда файлы TXT, LOG, CSV или XLSX.\n\n"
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
        self._summary: ImportSummary | None = None
        self._summary_text: str | None = None
        self._busy = False
        self._build()
        state.progress.connect(self._on_progress)
        state.log_message.connect(self.append_log)
        state.run_state_changed.connect(self._on_run_state)
        state.settings_changed.connect(self._invalidate_summary)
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
        self.btn_analyze = QPushButton("Анализировать")
        self.btn_analyze.clicked.connect(lambda: self._analyze())
        for b in (self.btn_paste, self.btn_import, self.btn_clear):
            toolbar.add(b)
        toolbar.add_stretch(1)
        toolbar.add(self.btn_analyze)
        root.addWidget(toolbar)

        self.input = IpInput()
        self.input.files_dropped.connect(self._import_files)
        self.input.textChanged.connect(self._invalidate_summary)
        root.addWidget(self.input, 3)

        self.summary_box = QFrame()
        self.summary_box.setObjectName("Summary")
        sl = QVBoxLayout(self.summary_box)
        sl.setContentsMargins(14, 10, 14, 10)
        self.summary_label = QLabel("Нажмите «Анализировать» или «Запустить», чтобы увидеть сводку по адресам.")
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
            if not ips:
                self._show_summary(summary)
                self.append_log("В файлах не найдено глобальных IP-адресов")
                return
            existing = self.input.toPlainText().strip()
            self.input.setPlainText((existing + "\n" if existing else "") + "\n".join(ips))
            self.append_log(f"Импортировано из файлов: {len(ips)} уникальных глобальных адрес(ов)")
            self._show_summary(summary, from_files=True)

        run_in_background(job, done, self._on_task_error)

    def _invalidate_summary(self) -> None:
        self._summary = None
        self._summary_text = None

    # ---------- анализ и запуск ----------
    def _analyze(self, then_start: bool = False) -> None:
        text = self.input.toPlainText()
        if not text.strip():
            self.summary_label.setText("Поле ввода пустое: вставьте адреса или импортируйте файл.")
            self.summary_details.clear()
            return
        s = self.state.settings
        self._set_busy(True, "Анализ адресов…")

        def job():
            return summarize_text(text, self.state.db_path, max_age_days=s.max_age_days, verbose=s.verbose,
                                  ttl_hours=s.cache_ttl_hours, use_cache=not s.demo_mode)

        def done(summary: ImportSummary):
            self._set_busy(False)
            self._summary, self._summary_text = summary, text
            self._show_summary(summary)
            if then_start:
                self._create_and_start(summary)

        run_in_background(job, done, self._on_task_error)

    def _show_summary(self, summary: ImportSummary, from_files: bool = False) -> None:
        prefix = "Файлы: " if from_files else ""
        self.summary_label.setText(prefix + summary.describe())
        details = []
        if summary.exclusion_details():
            details.append("Исключены: " + summary.exclusion_details())
        if summary.extraction.invalid_samples:
            details.append("Некорректные (примеры): " + ", ".join(summary.extraction.invalid_samples[:8]))
        if summary.extraction.duplicates:
            details.append(f"Дубликатов удалено: {summary.extraction.duplicates}")
        rate = self.state.rate_state()
        if not self.state.settings.demo_mode and rate.remaining is not None and summary.to_request > rate.remaining:
            details.append(
                f"Внимание: к запросу {summary.to_request}, а остаток дневного лимита {rate.remaining}. "
                "Проверка остановится при исчерпании лимита; очередь сохранится."
            )
        self.summary_details.setText("\n".join(details))

    def _start_from_shortcut(self) -> None:
        if self.btn_start.isEnabled():
            self._start()

    def _start(self) -> None:
        if self.state.is_running:
            return
        text = self.input.toPlainText()
        if self._summary is not None and self._summary_text == text:
            self._create_and_start(self._summary)
        else:
            self._analyze(then_start=True)

    def _create_and_start(self, summary: ImportSummary) -> None:
        ips = summary.extraction.unique
        if not ips:
            QMessageBox.information(self, "Нет адресов", "Не найдено ни одного глобального IP-адреса для проверки.")
            return
        stamp = datetime.now().strftime("%d.%m.%Y %H:%M")
        name = f"{stamp} — {len(ips)} IP"
        session_id = self.state.create_session(ips, name)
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
        self.btn_analyze.setEnabled(not self._busy)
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
