"""Раздел «Результаты»: интерактивная таблица, поиск, фильтры, колонки, экспорт, контекстное меню."""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QModelIndex, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.core.columns import COLUMN_INDEX, COLUMNS, display_value
from app.core.countries import country_name
from app.core.labels import usage_type_label
from app.core.models import IPResult
from app.core.paths import settings_path
from app.exporters import FORMATS
from app.ui.export_dialog import export_with_dialog
from app.ui.flow import FlowRow
from app.ui.results_model import (
    RISK_FILTERS,
    SCORE_COL,
    ResultsModel,
    ResultsProxy,
    ScoreDelegate,
    flag_icon,
)
from app.ui.scrollbar import install_hit_scrollbars
from app.ui.state import AppState
from app.ui.theme import table_row_height
from app.ui.widgets import page_header

ANY = "__any__"


class ResultsPage(QWidget):
    def __init__(self, state: AppState, status_callback, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.state = state
        self._status = status_callback
        self.model = ResultsModel(lambda: state.lang, self)
        self.proxy = ResultsProxy(lambda: state.lang, self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setDynamicSortFilter(False)
        self._filter_refresh = QTimer(self, singleShot=True, interval=1500, timeout=self._rebuild_filter_options)
        # пересортировка/фильтрация во время проверки — не чаще раза в 400 мс, а не на каждый результат
        self._resort = QTimer(self, singleShot=True, interval=400, timeout=self._refresh_view)
        self._build()
        state.session_loaded.connect(self.load_session)
        state.result_updated.connect(self._on_result)
        state.settings_changed.connect(self._on_settings_changed)

    # ---------- UI ----------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        # Строки ниже — FlowRow: при широком окне всё в одну строку, при узком элементы переносятся
        header = FlowRow(h_spacing=12)
        header.add(page_header("Результаты"), 1)
        self.session_label = QLabel("Сессия не выбрана")
        self.session_label.setObjectName("Muted")
        header.add(self.session_label)
        root.addWidget(header)

        filters = self.filters_row = FlowRow()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск: IP, провайдер, домен, hostname, страна…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(320)
        self.search.textChanged.connect(lambda t: self._apply_filters())
        filters.add(self.search, 3, solo=True)  # при переносе поиск занимает отдельную строку
        self.risk_combo = QComboBox()
        for key, label in RISK_FILTERS:
            self.risk_combo.addItem(label, key)
        self.country_combo = QComboBox()
        self.isp_combo = QComboBox()
        self.usage_combo = QComboBox()
        for combo, width in ((self.risk_combo, 170), (self.country_combo, 160), (self.isp_combo, 170),
                             (self.usage_combo, 160)):
            combo.setMinimumWidth(width)
            # минимальная ширина не зависит от длины названий стран/провайдеров; полный текст — в подсказке
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)
            combo.setMaxVisibleItems(25)
            combo.currentIndexChanged.connect(lambda _=0: self._apply_filters())
            combo.currentTextChanged.connect(combo.setToolTip)
            filters.add(combo, 1)
        self.btn_suspicious = QPushButton("Подозрительные")
        self.btn_suspicious.setToolTip("Показать адреса с Abuse Confidence Score ≥ 25%")
        self.btn_suspicious.clicked.connect(lambda: self.risk_combo.setCurrentIndex(self.risk_combo.findData("ge25")))
        self.btn_reset = QPushButton("Сбросить")
        self.btn_reset.clicked.connect(self.reset_filters)
        filters.add(self.btn_suspicious)
        filters.add(self.btn_reset)
        root.addWidget(filters)

        actions = FlowRow()
        self.count_label = QLabel("Показано: 0 из 0")
        self.count_label.setObjectName("Muted")
        actions.add(self.count_label, 1)
        self.btn_copy = QPushButton("Копировать IP")
        self.btn_copy.clicked.connect(self.copy_selected_ips)
        actions.add(self.btn_copy)
        self.btn_columns = QToolButton()
        self.btn_columns.setText("Колонки ▾")
        self.btn_columns.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.columns_menu = QMenu(self)
        self.btn_columns.setMenu(self.columns_menu)
        actions.add(self.btn_columns)
        self.btn_export = QToolButton()
        self.btn_export.setText("Экспорт ▾")
        self.btn_export.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_export.setMenu(self._build_export_menu())
        actions.add(self.btn_export)
        root.addWidget(actions)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(SCORE_COL, Qt.SortOrder.DescendingOrder)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setIconSize(QSize(20, 15))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(table_row_height())
        self.table.setItemDelegateForColumn(SCORE_COL, ScoreDelegate(self.table))
        install_hit_scrollbars(self.table)  # широкий hitbox, ScrollPerPixel, Shift + колесо
        header = self.table.horizontalHeader()
        header.setSectionsMovable(False)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap)
        header.setMinimumHeight(52)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(lambda pos: self.columns_menu.exec(header.mapToGlobal(pos)))
        widths = {"ip": 170, "score": 150, "flag": 70, "country": 160, "isp": 220, "usage_type": 190, "domain": 170,
                  "hostnames": 220, "total_reports": 100, "distinct_users": 110, "last_reported_at": 140,
                  "is_tor": 60, "is_whitelisted": 80, "categories": 320, "checked_at": 130, "status": 120,
                  "url": 300}
        for key, width in widths.items():
            self.table.setColumnWidth(COLUMN_INDEX[key], width)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(self._open_index)
        root.addWidget(self.table, 1)

        QShortcut(QKeySequence.StandardKey.Copy, self.table, activated=self.copy_selected_ips)
        self.proxy.rowsInserted.connect(self._update_count)
        self.proxy.rowsRemoved.connect(self._update_count)
        self.proxy.modelReset.connect(self._update_count)
        self.proxy.layoutChanged.connect(self._update_count)
        self._build_columns_menu()
        self._rebuild_filter_options()

    def _build_columns_menu(self) -> None:
        self.columns_menu.clear()
        hidden = set(self.state.settings.hidden_columns)
        for idx, column in enumerate(COLUMNS):
            action = QAction(column.title, self.columns_menu, checkable=True)
            action.setChecked(column.key not in hidden)
            action.setEnabled(column.key != "ip")
            action.toggled.connect(lambda checked, i=idx: self._toggle_column(i, checked))
            self.columns_menu.addAction(action)
            self.table.setColumnHidden(idx, column.key in hidden)

    def _toggle_column(self, idx: int, visible: bool) -> None:
        self.table.setColumnHidden(idx, not visible)
        self.state.settings.hidden_columns = [c.key for i, c in enumerate(COLUMNS) if self.table.isColumnHidden(i)]
        self.state.settings.save(settings_path())

    def _build_export_menu(self) -> QMenu:
        menu = QMenu(self)
        for scope, label in (("all", "Вся таблица"), ("filtered", "Текущий отфильтрованный результат"),
                             ("selected", "Выбранные строки")):
            sub = menu.addMenu(label)
            for fmt, (title, _) in FORMATS.items():
                sub.addAction(title, lambda s=scope, f=fmt: self.export(s, f))
        return menu

    # ---------- данные ----------
    def load_session(self, session_id: int) -> None:
        info = self.state.repo.get_session(session_id)
        results = self.state.repo.session_results(session_id)
        self.model.set_results(results)
        if info:
            demo = " · ДЕМО-данные" if info.demo else ""
            self.session_label.setText(f"Сессия #{info.id} · {info.name} · период {info.max_age_days} дн.{demo}")
        self._rebuild_filter_options()
        self.proxy.sort(self.proxy.sortColumn(), self.proxy.sortOrder())
        self._update_count()

    def _on_result(self, result: IPResult) -> None:
        self.model.upsert(result)
        if not self._resort.isActive():
            self._resort.start()
        if not self._filter_refresh.isActive():
            self._filter_refresh.start()

    def refresh_now(self) -> None:
        """Немедленная пересортировка и обновление фильтров (например, после завершения проверки)."""
        self._resort.stop()
        self._filter_refresh.stop()
        self._rebuild_filter_options()
        self._refresh_view()

    def _user_is_scrolling(self) -> bool:
        return self.table.horizontalScrollBar().isSliderDown() or self.table.verticalScrollBar().isSliderDown()

    def _refresh_view(self) -> None:
        if self._user_is_scrolling():  # не перестраивать таблицу под перетаскиваемым бегунком
            self._resort.start()
            return
        self.proxy.invalidate()
        self._update_count()

    def apply_theme_metrics(self) -> None:
        """Тема изменилась: высота строк (плотность), скроллбары, перерисовка. Данные, фильтры, выделение
        и позиция прокрутки не затрагиваются."""
        self.table.verticalHeader().setDefaultSectionSize(table_row_height())
        for bar in (self.table.horizontalScrollBar(), self.table.verticalScrollBar()):
            if hasattr(bar, "restyle"):
                bar.restyle()
        self.table.viewport().update()

    def _on_settings_changed(self) -> None:
        self.model.refresh_all()
        self._rebuild_filter_options()

    def _rebuild_filter_options(self) -> None:
        if self._user_is_scrolling():
            self._filter_refresh.start()
            return
        results = self.model.results()
        lang = self.state.lang
        checked = [r for r in results if r.is_checked]
        countries = Counter(r.country_code or "" for r in checked)
        isps = Counter(r.isp or "" for r in checked)
        usage = Counter(r.usage_type or "" for r in checked)

        def fill(combo: QComboBox, all_label: str, items: list[tuple[str, str, int]], with_flags=False) -> None:
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(all_label, ANY)
            for value, label, count in items:
                icon = flag_icon(value) if with_flags else None
                if icon:
                    combo.addItem(icon, f"{label} ({count})", value)
                else:
                    combo.addItem(f"{label} ({count})", value)
            idx = combo.findData(current)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)

        fill(self.country_combo, "Все страны", sorted(
            ((c, country_name(c, lang) or (c or "Нет данных"), n) for c, n in countries.items()),
            key=lambda t: t[1].casefold()), with_flags=True)
        fill(self.isp_combo, "Все провайдеры", [(v, v or "Нет данных", n) for v, n in isps.most_common()])
        fill(self.usage_combo, "Все типы сети",
             [(v, usage_type_label(v, lang) or "Нет данных", n) for v, n in usage.most_common()])
        self._apply_filters()

    def _apply_filters(self) -> None:
        def value(combo: QComboBox):
            data = combo.currentData()
            return None if data in (ANY, None) else data

        self.proxy.set_filters(text=self.search.text(), country=value(self.country_combo), isp=value(self.isp_combo),
                               usage=value(self.usage_combo), risk=self.risk_combo.currentData() or "all")
        self._update_count()

    def reset_filters(self) -> None:
        for combo in (self.risk_combo, self.country_combo, self.isp_combo, self.usage_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.search.clear()
        self._apply_filters()

    def _update_count(self, *args) -> None:
        self.count_label.setText(f"Показано: {self.proxy.rowCount()} из {self.model.rowCount()}")

    # ---------- выборки ----------
    def selected_results(self) -> list[IPResult]:
        rows = sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.result_at(r) for r in rows]

    def filtered_results(self) -> list[IPResult]:
        return [self.model.result_at(self.proxy.mapToSource(self.proxy.index(r, 0)).row())
                for r in range(self.proxy.rowCount())]

    def results_for(self, scope: str) -> list[IPResult]:
        if scope == "selected":
            return self.selected_results()
        if scope == "filtered":
            return self.filtered_results()
        return self.model.results()

    # ---------- действия ----------
    def copy_selected_ips(self) -> None:
        selected = self.selected_results()
        if not selected:
            self._status("Не выбрано ни одной строки")
            return
        QApplication.clipboard().setText("\n".join(r.ip for r in selected))
        self._status(f"Скопировано IP-адресов: {len(selected)}")

    def copy_selected_rows(self) -> None:
        selected = self.selected_results()
        if not selected:
            return
        lang = self.state.lang
        visible = [c for i, c in enumerate(COLUMNS) if not self.table.isColumnHidden(i)]
        lines = ["\t".join(c.title for c in visible)]
        lines += ["\t".join(display_value(c.key, r, lang) for c in visible) for r in selected]
        QApplication.clipboard().setText("\n".join(lines))
        self._status(f"Скопировано строк: {len(selected)}")

    def _open_index(self, index: QModelIndex) -> None:
        if index.isValid():
            result = self.model.result_at(self.proxy.mapToSource(index).row())
            self.open_in_abuseipdb([result])

    def open_in_abuseipdb(self, results: list[IPResult]) -> None:
        if len(results) > 10:
            answer = QMessageBox.question(self, "Открыть в браузере", f"Открыть {len(results)} вкладок браузера?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        for r in results:
            QDesktopServices.openUrl(QUrl(r.abuseipdb_url))

    def recheck(self, results: list[IPResult]) -> None:
        if not results:
            return
        if self.state.is_running:
            QMessageBox.information(self, "Перепроверка", "Дождитесь завершения текущей проверки.")
            return
        ips = [r.ip for r in results]
        session_id = self.state.create_session(ips, f"Перепроверка — {len(ips)} IP", force_refresh=True)
        error = self.state.start(session_id)
        if error:
            QMessageBox.warning(self, "Перепроверка", error)

    def export(self, scope: str, fmt: str) -> None:
        results = self.results_for(scope)
        info = self.state.repo.get_session(self.state.current_session_id) if self.state.current_session_id else None
        export_with_dialog(self, fmt, results, lang=self.state.lang,
                           max_age_days=info.max_age_days if info else None, on_status=self._status)

    def _context_menu(self, pos) -> None:
        selected = self.selected_results()
        if not selected:
            return
        menu = QMenu(self)
        menu.addAction(f"Копировать IP ({len(selected)})", self.copy_selected_ips)
        menu.addAction("Копировать строки", self.copy_selected_rows)
        menu.addSeparator()
        menu.addAction("Открыть в AbuseIPDB", lambda: self.open_in_abuseipdb(selected))
        menu.addAction("Перепроверить (без кэша)", lambda: self.recheck(selected))
        menu.addSeparator()
        export_menu = menu.addMenu("Экспорт выбранных")
        for fmt, (title, _) in FORMATS.items():
            export_menu.addAction(title, lambda f=fmt: self.export("selected", f))
        menu.exec(self.table.viewport().mapToGlobal(pos))
