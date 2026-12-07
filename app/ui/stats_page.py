"""Раздел «Статистика» по текущей сессии."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from app.core.themes import RISK_TOKENS
from app.exporters.common import SCORE_DISCLAIMER
from app.services.stats import compute_stats
from app.ui.results_model import flag_icon
from app.ui.flow import FlowRow
from app.ui.state import AppState
from app.ui.theme import token
from app.ui.widgets import BarList, StatCard, page_header

TOP_N = 15


class StatsPage(QWidget):
    def __init__(self, state: AppState, results_provider, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.state = state
        self._results = results_provider
        self._timer = QTimer(self, singleShot=True, interval=700, timeout=self.refresh)
        self._build()
        state.session_loaded.connect(lambda _id: self.refresh())
        state.result_updated.connect(lambda _r: self._timer.start() if not self._timer.isActive() else None)
        state.settings_changed.connect(self.refresh)

    def _panel(self, title: str, widget: QWidget) -> QFrame:
        frame = QFrame()
        frame.setObjectName("Card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 12, 16, 12)
        label = QLabel(title)
        label.setObjectName("SectionTitle")
        layout.addWidget(label)
        layout.addWidget(widget)
        layout.addStretch(1)
        return frame

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("Page")
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        root.addWidget(page_header("Статистика", SCORE_DISCLAIMER))
        self.session_label = QLabel("Сессия не выбрана")
        self.session_label.setObjectName("Muted")
        root.addWidget(self.session_label)

        cards = FlowRow(h_spacing=12, v_spacing=12, uniform=True)
        self.card_total = StatCard("Всего адресов")
        self.card_checked = StatCard("Проверено (вкл. кэш)")
        self.card_high = StatCard("Score ≥ 50%", accent="risk_high")
        self.card_tor = StatCard("Адресов Tor", accent="info")
        self.card_errors = StatCard("Ошибок", accent="danger")
        self.card_pending = StatCard("В очереди")
        for card in (self.card_total, self.card_checked, self.card_high, self.card_tor, self.card_errors,
                     self.card_pending):
            cards.add(card, 1)
        root.addWidget(cards)

        # две панели в ряд при широком окне, одна — при узком
        grid = FlowRow(h_spacing=14, v_spacing=14, uniform=True, max_columns=2)
        self.risk_bars = BarList()
        self.country_bars = BarList()
        self.isp_bars = BarList()
        self.usage_bars = BarList()
        for title, bars in (("Распределение по уровню риска", self.risk_bars),
                            ("Типы использования сети", self.usage_bars),
                            (f"Страны (топ-{TOP_N})", self.country_bars),
                            (f"Интернет-провайдеры (топ-{TOP_N})", self.isp_bars)):
            panel = self._panel(title, bars)
            panel.setMinimumWidth(340)
            grid.add(panel, 1)
        root.addWidget(grid)
        root.addStretch(1)

    def refresh(self) -> None:
        if self.state.closed:
            return
        results = self._results()
        stats = compute_stats(results, self.state.lang, top=TOP_N)
        accent = token("accent")
        for card in (self.card_high, self.card_tor, self.card_errors):
            card.restyle()
        info = (self.state.repo.get_session(self.state.current_session_id)
                if self.state.current_session_id else None)
        self.session_label.setText(f"Сессия #{info.id} · {info.name}" if info else "Сессия не выбрана")
        self.card_total.set_value(stats.total)
        self.card_checked.set_value(stats.checked)
        self.card_high.set_value(sum(n for lvl, n in stats.by_risk if lvl.key in ("high", "critical")))
        self.card_tor.set_value(stats.tor)
        self.card_errors.set_value(stats.errors)
        self.card_pending.set_value(stats.pending)
        self.risk_bars.set_items([(lvl.label, n, token(RISK_TOKENS[lvl.key]), None) for lvl, n in stats.by_risk])
        self.country_bars.set_items([(name, n, accent, flag_icon(code)) for code, name, n in stats.countries])
        self.isp_bars.set_items([(isp, n, accent, None) for isp, n in stats.isps])
        self.usage_bars.set_items([(u, n, accent, None) for u, n in stats.usage_types])
