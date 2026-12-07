"""Раздел «История»: сохранённые сессии, просмотр, повторный экспорт и повторная проверка."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.core.timeutil import format_local
from app.database.repository import SessionStatus
from app.exporters import FORMATS
from app.ui.export_dialog import export_with_dialog
from app.ui.flow import FlowRow
from app.ui.state import AppState
from app.ui.theme import table_row_height
from app.ui.widgets import accent, danger, fit_stretch_column, page_header

HEADERS = ["#", "Дата", "Название", "IP", "Проверено", "Ошибки", "В очереди", "Статус", "Режим"]


class HistoryPage(QWidget):
    open_results = Signal()
    continue_session = Signal(int)

    def __init__(self, state: AppState, status_callback, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.state = state
        self._status = status_callback
        self._build()
        state.history_changed.connect(self.refresh)
        state.run_state_changed.connect(lambda _s: self.refresh())
        self.refresh()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        root.addWidget(page_header("История проверок", "Сессии хранятся локально в SQLite."))
        bar = FlowRow()
        self.btn_open = accent(QPushButton("Открыть результаты"))
        self.btn_open.clicked.connect(self._open)
        self.btn_continue = QPushButton("Продолжить")
        self.btn_continue.clicked.connect(self._continue)
        self.btn_recheck = QPushButton("Повторная проверка")
        self.btn_recheck.setToolTip("Создать новую сессию с теми же адресами без использования кэша")
        self.btn_recheck.clicked.connect(self._recheck)
        self.btn_export = QToolButton()
        self.btn_export.setText("Экспорт ▾")
        self.btn_export.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        for fmt, (title, _) in FORMATS.items():
            menu.addAction(title, lambda f=fmt: self._export(f))
        self.btn_export.setMenu(menu)
        self.btn_delete = danger(QPushButton("Удалить"))
        self.btn_delete.clicked.connect(self._delete)
        for w in (self.btn_open, self.btn_continue, self.btn_recheck, self.btn_export):
            bar.add(w)
        bar.add_stretch(1)
        bar.add(self.btn_delete)
        root.addWidget(bar)

        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(table_row_height())
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        fit_stretch_column(self.table, 2)  # «Название» растягивается, пока колонки помещаются
        self.table.doubleClicked.connect(lambda _i: self._open())
        self.table.itemSelectionChanged.connect(self._update_buttons)
        root.addWidget(self.table, 1)

    def apply_theme_metrics(self) -> None:
        self.table.verticalHeader().setDefaultSectionSize(table_row_height())

    def refresh(self) -> None:
        selected = self._selected_id()
        sessions = self.state.repo.list_sessions()
        self.table.setRowCount(len(sessions))
        for row, s in enumerate(sessions):
            values = [s.id, format_local(s.created_at) or "", s.name, s.total, s.checked, s.errors, s.pending,
                      SessionStatus.label(s.status), "Демо" if s.demo else "API"]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if isinstance(value, int):
                    item.setData(Qt.ItemDataRole.DisplayRole, value)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == 7 and s.message:
                    item.setToolTip(s.message)
                item.setData(Qt.ItemDataRole.UserRole, s.id)
                self.table.setItem(row, col, item)
            if s.id == selected:
                self.table.selectRow(row)
        self._update_buttons()

    def _selected_id(self) -> int | None:
        items = self.table.selectedItems()
        return items[0].data(Qt.ItemDataRole.UserRole) if items else None

    def _update_buttons(self) -> None:
        sid = self._selected_id()
        has = sid is not None
        running = self.state.is_running
        info = self.state.repo.get_session(sid) if has else None
        self.btn_open.setEnabled(has)
        self.btn_export.setEnabled(has)
        self.btn_recheck.setEnabled(has and not running)
        self.btn_continue.setEnabled(bool(info and info.pending > 0 and not running))
        self.btn_delete.setEnabled(has and not (running and self.state.worker and self.state.worker.session_id == sid))

    def _open(self) -> None:
        sid = self._selected_id()
        if sid is not None:
            self.state.load_session(sid)
            self.open_results.emit()

    def _continue(self) -> None:
        sid = self._selected_id()
        if sid is not None:
            self.continue_session.emit(sid)

    def _recheck(self) -> None:
        sid = self._selected_id()
        if sid is None or self.state.is_running:
            return
        ips = self.state.repo.session_ips(sid)
        answer = QMessageBox.question(
            self, "Повторная проверка",
            f"Создать новую сессию и заново запросить {len(ips)} адрес(ов) без кэша?\n"
            "Каждый адрес расходует один запрос дневного лимита API.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        new_id = self.state.create_session(ips, f"Повтор сессии #{sid} — {len(ips)} IP", force_refresh=True)
        self.continue_session.emit(new_id)

    def _export(self, fmt: str) -> None:
        sid = self._selected_id()
        if sid is None:
            return
        info = self.state.repo.get_session(sid)
        results = self.state.repo.session_results(sid)
        export_with_dialog(self, fmt, results, lang=self.state.lang,
                           max_age_days=info.max_age_days if info else None, on_status=self._status,
                           suffix=f"_session{sid}")

    def _delete(self) -> None:
        sid = self._selected_id()
        if sid is None:
            return
        answer = QMessageBox.question(self, "Удаление", f"Удалить сессию #{sid} и её результаты? Действие необратимо.")
        if answer == QMessageBox.StandardButton.Yes:
            self.state.repo.delete_session(sid)
            if self.state.current_session_id == sid:
                self.state.current_session_id = None
                self.state.session_loaded.emit(-1)
            self.refresh()
