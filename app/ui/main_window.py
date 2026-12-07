"""Главное окно: боковая навигация, разделы, индикатор лимита API."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import __app_name__, __version__
from app.core.paths import assets_dir
from app.core.timeutil import format_epoch_local
from app.database.repository import RateState, SessionStatus
from app.ui.check_page import CheckPage
from app.ui.history_page import HistoryPage
from app.ui.results_page import ResultsPage
from app.ui.settings_page import SettingsPage
from app.ui.state import AppState
from app.ui.stats_page import StatsPage
from app.ui.flow import PageScroll
from app.ui.widgets import NavButton

RESULTS_PAGE = 1
SIDEBAR_WIDTH = 232
SIDEBAR_COMPACT_WIDTH = 64
# уже этой ширины окна боковое меню сворачивается до значков (1024×768 — свёрнуто, 1280×720 — развёрнуто)
SIDEBAR_COLLAPSE_BELOW = 1100
MIN_WINDOW = (640, 480)

NAV = [
    ("", "Проверка IP"),
    ("", "Результаты"),
    ("", "Статистика"),
    ("", "История"),
    ("", "Настройки"),
]


class MainWindow(QMainWindow):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.setWindowTitle(f"{__app_name__} — AbuseIPDB Bulk Checker")
        icon_path = assets_dir() / "icons" / "app.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1480, 900)
        # Минимум задаётся по фактическому содержимому: строки переносятся, страницы прокручиваются по вертикали
        self.setMinimumSize(*MIN_WINDOW)
        self._compact: bool | None = None

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())

        self.stack = QStackedWidget()
        self.check_page = CheckPage(state)
        self.results_page = ResultsPage(state, self.show_status)
        self.stats_page = StatsPage(state, self.results_page.model.results)
        self.history_page = HistoryPage(state, self.show_status)
        self.settings_page = SettingsPage(state, self.apply_theme)
        for page in (self.check_page, self.results_page, self.stats_page, self.history_page, self.settings_page):
            # у «Статистики» и «Настроек» своя прокрутка, остальным — при недостатке высоты окна
            self.stack.addWidget(page if page in (self.stats_page, self.settings_page) else PageScroll(page))
        layout.addWidget(self.stack, 1)

        self.check_page.open_results.connect(lambda: self.navigate(1))
        self.history_page.open_results.connect(lambda: self.navigate(1))
        self.history_page.continue_session.connect(self._continue_session)
        state.rate_changed.connect(self.update_rate)
        state.settings_changed.connect(self._on_settings_changed)
        state.log_message.connect(self.show_status)
        state.run_started.connect(self._on_run_started)
        state.run_finished.connect(self._on_run_finished)
        self._run_origin_page: int | None = None
        self.statusBar().showMessage("Готово")
        self.navigate(0)
        self.update_rate(state.rate_state())
        self._on_settings_changed()
        self._apply_sidebar_mode()
        state.themes.changed.connect(self._on_theme_applied)
        state.themes.apply_saved()

        unfinished = state.repo.latest_unfinished_session()
        if unfinished is not None:
            state.load_session(unfinished.id)
        else:
            sessions = state.repo.list_sessions()
            if sessions:
                state.load_session(sessions[0].id)

    def _build_sidebar(self) -> QFrame:
        sidebar = self.sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(SIDEBAR_WIDTH)
        layout = self._sidebar_layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 20, 14, 16)
        layout.setSpacing(4)
        self.app_title = QLabel(__app_name__)
        self.app_title.setObjectName("AppTitle")
        self.app_subtitle = QLabel(f"AbuseIPDB Bulk Checker · v{__version__}")
        self.app_subtitle.setObjectName("AppSubtitle")
        layout.addWidget(self.app_title)
        layout.addWidget(self.app_subtitle)
        layout.addSpacing(18)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[NavButton] = []
        for idx, (glyph, text) in enumerate(NAV):
            button = NavButton(glyph, text)
            button.clicked.connect(lambda _=False, i=idx: self.navigate(i))
            self.nav_group.addButton(button, idx)
            self.nav_buttons.append(button)
            layout.addWidget(button)
        layout.addStretch(1)

        self.demo_badge = QLabel("ДЕМО-РЕЖИМ")
        self.demo_badge.setObjectName("DemoBadge")
        self.demo_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.demo_badge)
        layout.addSpacing(6)

        limit_box = QFrame()
        limit_box.setObjectName("LimitBox")
        lb = QVBoxLayout(limit_box)
        lb.setContentsMargins(12, 10, 12, 10)
        lb.setSpacing(2)
        caption = QLabel("Остаток лимита API")
        caption.setObjectName("Muted")
        self.limit_value = QLabel("—")
        self.limit_value.setObjectName("LimitValue")
        self.limit_hint = QLabel("")
        self.limit_hint.setObjectName("Muted")
        self.limit_hint.setWordWrap(True)
        lb.addWidget(caption)
        lb.addWidget(self.limit_value)
        lb.addWidget(self.limit_hint)
        layout.addWidget(limit_box)
        self.limit_box = limit_box
        # свёрнутая панель: краткий остаток лимита, подробности — в подсказке
        self.limit_compact = QLabel("—")
        self.limit_compact.setObjectName("LimitCompact")
        self.limit_compact.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.limit_compact)
        return sidebar

    @property
    def sidebar_compact(self) -> bool:
        return bool(self._compact)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_sidebar_mode()

    def _apply_sidebar_mode(self) -> None:
        compact = self.width() < SIDEBAR_COLLAPSE_BELOW
        if compact == self._compact:
            return
        self._compact = compact
        self.setUpdatesEnabled(False)  # одно перестроение без промежуточной отрисовки
        try:
            self._sidebar_layout.setContentsMargins(*((8, 16, 8, 12) if compact else (14, 20, 14, 16)))
            self.app_title.setVisible(not compact)
            self.app_subtitle.setVisible(not compact)
            self.sidebar.setToolTip(f"{__app_name__} · v{__version__}" if compact else "")
            for button in self.nav_buttons:
                button.set_compact(compact)
            self.demo_badge.setText("ДЕМО" if compact else "ДЕМО-РЕЖИМ")
            self.limit_box.setVisible(not compact)
            self.limit_compact.setVisible(compact)
            self._fit_sidebar()
        finally:
            self.setUpdatesEnabled(True)

    def _fit_sidebar(self) -> None:
        """Ширина меню; свёрнутое расширяется под крупный шрифт темы, чтобы «ДЕМО» и лимит не обрезались."""
        if not self._compact:
            self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
            return
        m = self._sidebar_layout.contentsMargins()
        need = max(w.sizeHint().width() for w in (self.demo_badge, self.limit_compact))
        self.sidebar.setFixedWidth(max(SIDEBAR_COMPACT_WIDTH, need + m.left() + m.right()))

    def navigate(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        if index == 4:
            self.settings_page.refresh_key_status()

    def show_status(self, message: str) -> None:
        if message:
            self.statusBar().showMessage(message, 15000)

    def update_rate(self, rate: RateState) -> None:
        self._fill_rate(rate)
        if self.state.settings.demo_mode:
            short = "—"
        elif rate.synced:
            short = _short_count(rate.remaining)
        else:
            short = "?"
        self.limit_compact.setText(short)
        if self._compact:
            self._fit_sidebar()
        self.limit_compact.setToolTip(f"Остаток лимита API: {self.limit_value.text()}\n{self.limit_hint.text()}")

    def _fill_rate(self, rate: RateState) -> None:
        if self.state.settings.demo_mode:
            self.limit_value.setText("Демо-режим")
            self.limit_hint.setText("Запросы к API не отправляются, лимит не расходуется")
            return
        hints = [f"Запросов сегодня (UTC): {rate.used_today}"]
        if not rate.synced:
            # Нет свежих данных от AbuseIPDB — устаревшие значения не показываются
            self.limit_value.setText("Не синхронизировано")
            hints.append("Обновится по заголовкам AbuseIPDB после запроса или «Проверить ключ»")
        else:
            limit = f" / {rate.limit}" if rate.limit is not None else ""
            self.limit_value.setText(f"{rate.remaining}{limit}")
            if rate.reset_at:
                hints.append(f"Сброс: {format_epoch_local(rate.reset_at)}")
        self.limit_hint.setText("\n".join(hints))

    def _on_settings_changed(self) -> None:
        self.demo_badge.setVisible(self.state.settings.demo_mode)
        self.update_rate(self.state.rate_state())

    def apply_theme(self, theme_id: str) -> None:
        """Делает тему активной (id встроенной или пользовательской темы) и сохраняет выбор."""
        self.state.themes.activate(theme_id)

    def _on_theme_applied(self, _theme) -> None:
        """Тема применена (в т.ч. живой предпросмотр): обновляет то, что рисуется вручную.
        Виджеты не пересоздаются — результаты, фильтры, выделение и прокрутка сохраняются."""
        for button in self.nav_buttons:
            button.restyle()
        self._fit_sidebar()
        self.results_page.apply_theme_metrics()
        self.history_page.apply_theme_metrics()
        self.stats_page.refresh()

    def _on_run_started(self, session_id: int) -> None:
        self._run_origin_page = self.stack.currentIndex()

    def _on_run_finished(self, session_id: int, status: str) -> None:
        """После успешной проверки открывает её результаты — без модальных окон.

        Не срабатывает при паузе, остановке, ошибке или исчерпании лимита, а также если во время
        проверки пользователь ушёл в другой раздел (его работа не прерывается).
        """
        origin, self._run_origin_page = self._run_origin_page, None
        if status != SessionStatus.COMPLETED or not self.state.settings.auto_open_results:
            return
        if origin is None or self.stack.currentIndex() != origin or origin == RESULTS_PAGE:
            return
        if self.state.current_session_id != session_id:
            self.state.load_session(session_id)
        self.results_page.refresh_now()
        self.navigate(RESULTS_PAGE)

    def _continue_session(self, session_id: int) -> None:
        self.navigate(0)
        self.check_page.start_session(session_id)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.state.is_running:
            answer = QMessageBox.question(
                self, "Проверка выполняется",
                "Проверка ещё выполняется. Остановить её и закрыть приложение?\n"
                "Необработанные адреса сохранятся, проверку можно будет продолжить после запуска.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.statusBar().showMessage("Завершение текущих запросов…")
            QApplication.processEvents()
        self.state.shutdown()
        event.accept()


def _short_count(value: int | None) -> str:
    """Краткая запись остатка для свёрнутой панели: 980, 49.9k, 1.2M."""
    if value is None:
        return "?"
    if value < 10_000:
        return str(value)
    if value < 1_000_000:
        return f"{value / 1000:.1f}k".replace(".0k", "k")
    return f"{value / 1_000_000:.1f}M".replace(".0M", "M")
