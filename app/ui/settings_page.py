"""Раздел «Настройки»: API-ключ (keyring), параметры проверки, кэш, тема, язык."""

from __future__ import annotations

import asyncio

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.api.client import verify_key
from app.core.paths import data_dir
from app.core.settings import MAX_CONCURRENCY
from app.core.timeutil import format_epoch_local
from app.services import secrets
from app.ui.appearance import AppearanceEditor
from app.ui.flow import FlowRow, PageScroll
from app.ui.state import AppState
from app.ui.tasks import run_in_background
from app.ui.widgets import accent, danger, page_header


class SettingsPage(QWidget):
    def __init__(self, state: AppState, theme_callback, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.state = state
        self._apply_theme = theme_callback
        self._build()
        self._load()

    def _section(self, title: str) -> tuple[QFrame, QFormLayout]:
        frame = QFrame()
        frame.setObjectName("Card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(18, 14, 18, 14)
        label = QLabel(title)
        label.setObjectName("SectionTitle")
        layout.addWidget(label)
        form = QFormLayout()
        # при узком окне подпись переносится над полем, а не обрезается
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        layout.addLayout(form)
        return frame, form

    @property
    def appearance(self) -> AppearanceEditor:
        if self._appearance is None:
            self._appearance = AppearanceEditor(self.state)
            self._appearance_host.layout().addWidget(PageScroll(self._appearance))
        return self._appearance

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 0)
        outer.setSpacing(8)
        outer.addWidget(page_header("Настройки"))
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        outer.addWidget(self.tabs, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabs.addTab(scroll, "Основные")
        # редактор оформления создаётся при первом открытии вкладки: пока его нет, смена темы дешевле
        self._appearance: AppearanceEditor | None = None
        self._appearance_host = QWidget()
        QVBoxLayout(self._appearance_host).setContentsMargins(0, 0, 0, 0)
        self.tabs.addTab(self._appearance_host, "Оформление")
        self.tabs.currentChanged.connect(lambda i: self.appearance if i == 1 else None)
        body = QWidget()
        body.setObjectName("Page")
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 12, 0, 24)
        root.setSpacing(14)

        # --- API-ключ ---
        frame, form = self._section("API-ключ AbuseIPDB")
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Вставьте ключ из личного кабинета AbuseIPDB (раздел API)")
        self.key_edit.setMinimumWidth(220)
        key_row = QHBoxLayout()
        key_row.addWidget(self.key_edit, 1)
        self.btn_show_key = QPushButton("Показать")
        self.btn_show_key.setCheckable(True)
        self.btn_show_key.toggled.connect(lambda on: self.key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        key_row.addWidget(self.btn_show_key)
        form.addRow("Ключ:", key_row)
        buttons = FlowRow()
        self.btn_save_key = accent(QPushButton("Сохранить ключ"))
        self.btn_save_key.clicked.connect(self._save_key)
        self.btn_test_key = QPushButton("Проверить ключ")
        self.btn_test_key.setToolTip("Отправляет один запрос CHECK (1.1.1.1) — расходует 1 запрос дневного лимита")
        self.btn_test_key.clicked.connect(self._test_key)
        self.btn_delete_key = danger(QPushButton("Удалить ключ"))
        self.btn_delete_key.clicked.connect(self._delete_key)
        for b in (self.btn_save_key, self.btn_test_key, self.btn_delete_key):
            buttons.add(b)
        buttons.add_stretch(1)
        form.addRow("", buttons)
        self.key_status = QLabel()
        self.key_status.setObjectName("Muted")
        self.key_status.setWordWrap(True)
        form.addRow("Состояние:", self.key_status)
        note = QLabel("Ключ хранится в диспетчере учётных данных Windows и не записывается в настройки, "
                      "базу данных, журналы или экспортируемые файлы.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        form.addRow("", note)
        root.addWidget(frame)

        # --- Проверка ---
        frame, form = self._section("Параметры проверки")
        self.max_age = QSpinBox()
        self.max_age.setRange(1, 365)
        self.max_age.setSuffix(" дн.")
        form.addRow("Период анализа жалоб (maxAgeInDays):", self.max_age)
        self.cache_ttl = QSpinBox()
        self.cache_ttl.setRange(1, 24 * 30)
        self.cache_ttl.setSuffix(" ч")
        form.addRow("Время актуальности кэша:", self.cache_ttl)
        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, MAX_CONCURRENCY)
        form.addRow("Параллельных запросов (макс. 5):", self.concurrency)
        self.verbose = QCheckBox("Запрашивать категории жалоб (verbose)")
        form.addRow(self.verbose)  # строка без подписи — на всю ширину (флажок не переносится)
        self.demo = QCheckBox("Демонстрационный режим")
        form.addRow(self.demo)
        demo_note = QLabel("Синтетические данные, без запросов к API.")
        demo_note.setObjectName("Muted")
        demo_note.setWordWrap(True)
        form.addRow(demo_note)
        root.addWidget(frame)

        # --- Интерфейс ---
        frame, form = self._section("Интерфейс")
        self.theme = QComboBox()
        self.theme.setToolTip("Подробная настройка и управление темами — вкладка «Оформление»")
        self._fill_themes()
        self.state.themes.themes_changed.connect(self._fill_themes)
        self.state.themes.changed.connect(lambda _t: self._select_theme(self.state.settings.theme))
        form.addRow("Тема:", self.theme)
        self.language = QComboBox()
        self.language.addItem("Русский", "ru")
        self.language.addItem("English", "en")
        # короткая подпись: поля формы делят одну колонку, длинная подпись сужала бы и список тем
        form.addRow("Язык данных:", self.language)
        lang_note = QLabel("Названия стран, категорий жалоб и типов сети. Язык интерфейса приложения — русский.")
        lang_note.setObjectName("Muted")
        lang_note.setWordWrap(True)
        form.addRow("", lang_note)
        self.auto_open = QCheckBox("Открывать результаты после проверки")
        self.auto_open.setToolTip("Только при успешном завершении и если во время проверки не был открыт другой раздел")
        form.addRow(self.auto_open)
        root.addWidget(frame)

        # --- Данные ---
        frame, form = self._section("Данные")
        self.cache_label = QLabel()
        form.addRow("Записей в кэше:", self.cache_label)
        self.btn_clear_cache = danger(QPushButton("Очистить кэш"))
        self.btn_clear_cache.clicked.connect(self._clear_cache)
        form.addRow("", self.btn_clear_cache)
        path = str(data_dir())
        # длинный путь переносится по разделителям (U+200B), копируется без них — через контекстное меню
        path_label = QLabel(path.replace("\\", "\\​"))
        path_label.setObjectName("Muted")
        path_label.setWordWrap(True)
        path_label.setToolTip(f"{path}\nПравый щелчок — скопировать путь")
        path_label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        path_label.customContextMenuRequested.connect(lambda _pos: QApplication.clipboard().setText(path))
        form.addRow("Папка данных:", path_label)
        root.addWidget(frame)

        save_row = QHBoxLayout()
        save_row.addStretch(1)
        self.btn_save = accent(QPushButton("Сохранить настройки"))
        self.btn_save.clicked.connect(self._save)
        save_row.addWidget(self.btn_save)
        root.addLayout(save_row)
        root.addStretch(1)

    def _fill_themes(self) -> None:
        self.theme.blockSignals(True)
        self.theme.clear()
        for theme_id, name, _builtin in self.state.themes.list_themes():
            self.theme.addItem(name, theme_id)
        self.theme.blockSignals(False)
        self._select_theme(self.state.settings.theme)

    def _select_theme(self, theme_id: str) -> None:
        self.theme.setCurrentIndex(max(0, self.theme.findData(theme_id)))

    def _load(self) -> None:
        s = self.state.settings
        self.max_age.setValue(s.max_age_days)
        self.cache_ttl.setValue(s.cache_ttl_hours)
        self.concurrency.setValue(s.concurrency)
        self.verbose.setChecked(s.verbose)
        self.demo.setChecked(s.demo_mode)
        self.auto_open.setChecked(s.auto_open_results)
        self._select_theme(s.theme)
        self.language.setCurrentIndex(max(0, self.language.findData(s.country_language)))
        self.refresh_key_status()
        self.cache_label.setText(str(self.state.repo.cache_size()))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.cache_label.setText(str(self.state.repo.cache_size()))

    def refresh_key_status(self) -> None:
        stored = secrets.get_api_key()
        self.key_edit.clear()
        self.key_status.setText("Ключ сохранён в защищённом хранилище Windows" if stored else "Ключ не задан")

    def _key_change_blocked(self) -> bool:
        if self.state.is_running:
            QMessageBox.information(self, "API-ключ", "Дождитесь завершения или остановите текущую проверку: "
                                                      "она использует сохранённый ключ.")
            return True
        return False

    def _reset_limits(self) -> None:
        """Лимиты принадлежат конкретному ключу/аккаунту — при смене ключа они больше не актуальны."""
        self.state.repo.reset_rate_state()
        self.state.rate_changed.emit(self.state.rate_state())

    def _save_key(self) -> None:
        if self._key_change_blocked():
            return
        key = self.key_edit.text().strip()
        previous = secrets.get_api_key()
        try:
            secrets.set_api_key(key)
        except ValueError as exc:
            QMessageBox.warning(self, "API-ключ", str(exc))
            return
        except Exception as exc:
            QMessageBox.critical(self, "API-ключ", f"Не удалось сохранить ключ в хранилище: {type(exc).__name__}")
            return
        if key != previous:
            self._reset_limits()
        self.refresh_key_status()
        if key != previous:
            self.key_status.setText(self.key_status.text() + ". Лимиты не синхронизированы — нажмите «Проверить ключ»")

    def _delete_key(self) -> None:
        if self._key_change_blocked():
            return
        answer = QMessageBox.question(self, "API-ключ", "Удалить сохранённый API-ключ из хранилища Windows?")
        if answer == QMessageBox.StandardButton.Yes:
            secrets.delete_api_key()
            self._reset_limits()
            self.refresh_key_status()

    def _test_key(self) -> None:
        typed = self.key_edit.text().strip()
        key = typed or secrets.get_api_key()
        if not key:
            QMessageBox.information(self, "API-ключ", "Введите ключ или сохраните его перед проверкой.")
            return
        self.btn_test_key.setEnabled(False)
        self.key_status.setText("Проверка ключа…")

        def done(outcome):
            ok, message, rate = outcome
            self.btn_test_key.setEnabled(True)
            # Лимиты записываются, только если проверен именно сохранённый ключ (на момент ответа)
            is_saved_key = key == secrets.get_api_key()
            if is_saved_key and not self.state.is_running:
                state = self.state.repo.get_rate_state()
                state.count_request()
                if rate is not None:
                    state.merge(rate)
                self.state.repo.save_rate_state(state)
                self.state.rate_changed.emit(state)
            text = message
            if rate is not None and rate.limit is not None:
                remaining = rate.remaining if rate.remaining is not None else "?"
                text += f". Лимит по данным AbuseIPDB: {remaining} из {rate.limit}"
                if rate.reset_at:
                    text += f", сброс {format_epoch_local(rate.reset_at)}"
            elif ok:
                text += ". AbuseIPDB не вернул сведения о лимите — «Не синхронизировано»"
            if ok and not is_saved_key:
                text += " (ключ не сохранён)"
            self.key_status.setText(("✔ " if ok else "✖ ") + text)

        def failed(message: str):
            self.btn_test_key.setEnabled(True)
            self.key_status.setText("✖ " + message)

        run_in_background(lambda: asyncio.run(verify_key(key)), done, failed)

    def _clear_cache(self) -> None:
        answer = QMessageBox.question(self, "Кэш", "Удалить все кэшированные результаты? Повторная проверка "
                                                   "этих адресов будет расходовать лимит API.")
        if answer == QMessageBox.StandardButton.Yes:
            removed = self.state.repo.clear_cache()
            self.cache_label.setText(str(self.state.repo.cache_size()))
            QMessageBox.information(self, "Кэш", f"Удалено записей: {removed}")

    def _save(self) -> None:
        s = self.state.settings
        theme_changed = s.theme != self.theme.currentData()
        s.max_age_days = self.max_age.value()
        s.cache_ttl_hours = self.cache_ttl.value()
        s.concurrency = self.concurrency.value()
        s.verbose = self.verbose.isChecked()
        s.demo_mode = self.demo.isChecked()
        s.theme = self.theme.currentData()
        s.country_language = self.language.currentData()
        s.auto_open_results = self.auto_open.isChecked()
        self.state.save_settings()
        if theme_changed:
            self._apply_theme(s.theme)
        QMessageBox.information(self, "Настройки", "Настройки сохранены.")
