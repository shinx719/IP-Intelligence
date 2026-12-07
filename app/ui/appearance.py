"""Настройки → «Оформление»: управление темами, предпросмотр и редактор design tokens с живым применением."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.core import themes as T
from app.core.risk import RISK_LEVELS
from app.ui.flow import FlowRow
from app.ui.theme import theme_font
from app.ui.widgets import accent, danger

LIVE_DELAY_MS = 300  # всё приложение — после паузы в правке (образец в редакторе обновляется сразу)


class Swatch(QToolButton):
    """Образец цвета — рисуется вручную (без отдельной таблицы стилей: смена темы остаётся быстрой)."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Swatch")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._color = QColor()  # задаётся set_color() сразу после создания

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        border = self.palette().color(self.palette().ColorRole.Mid)
        if self.underMouse() or self.hasFocus():
            border = self.palette().color(self.palette().ColorRole.Link)
        p.setPen(QPen(border, 2 if self.hasFocus() else 1))
        p.setBrush(self._color)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 5, 5)
        p.end()


class ColorField(QWidget):
    """Цвет токена: образец (открывает QColorDialog), поле HEX/RGB."""

    changed = Signal(str, str)  # (token, '#rrggbb')

    def __init__(self, key: str, label: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self._color = ""  # задаётся set_color() из черновика темы
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.label = QLabel(label)
        self.label.setWordWrap(True)
        self.label.setMinimumWidth(110)
        self.swatch = Swatch()
        self.swatch.setFixedSize(34, 26)
        self.swatch.setToolTip("Выбрать цвет…")
        self.swatch.setAccessibleName(f"{label}: выбрать цвет")
        self.swatch.clicked.connect(self.pick)
        self.edit = QLineEdit()
        self.edit.setMaxLength(24)
        self.edit.setFixedWidth(96)
        self.edit.setToolTip("#RRGGBB, #RGB, rgb(r, g, b) или r, g, b")
        self.edit.setAccessibleName(f"{label}: значение цвета")
        self.edit.editingFinished.connect(self._text_entered)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.swatch)
        layout.addWidget(self.edit)

    def color(self) -> str:
        return self._color

    def set_color(self, color: str) -> None:
        self._color = color
        self.edit.setText(color)
        self._set_invalid(False)
        self.swatch.set_color(color)

    def apply_text(self, text: str) -> bool:
        parsed = T.parse_color(text)
        if parsed is None:
            self._set_invalid(True)
            return False
        if parsed != self._color:
            self.set_color(parsed)
            self.changed.emit(self.key, parsed)
        else:
            self.set_color(parsed)
        return True

    def _text_entered(self) -> None:
        if self.edit.text().strip().lower() != self._color:
            self.apply_text(self.edit.text())

    def _set_invalid(self, invalid: bool) -> None:
        self.edit.setProperty("invalid", invalid)
        self.edit.setToolTip("Некорректный цвет: используйте #RRGGBB или rgb(r, g, b)" if invalid
                             else "#RRGGBB, #RGB, rgb(r, g, b) или r, g, b")
        self.edit.style().unpolish(self.edit)
        self.edit.style().polish(self.edit)

    def pick(self) -> None:
        """Полноценный QColorDialog; цвет применяется в реальном времени, «Отмена» возвращает прежний."""
        original = self._color
        dialog = QColorDialog(QColor(original), self)
        dialog.setWindowTitle(self.label.text())
        dialog.currentColorChanged.connect(lambda c: self.apply_text(c.name()))
        if dialog.exec() == QColorDialog.DialogCode.Accepted:
            self.apply_text(dialog.selectedColor().name())
        else:
            self.apply_text(original)


class ThemePreview(QWidget):
    """Миниатюра интерфейса в цветах темы — предпросмотр без применения."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.theme: T.Theme | None = None
        self.setMinimumSize(240, 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Предпросмотр темы")

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(340, 176)

    def set_theme(self, theme: T.Theme) -> None:
        self.theme = theme
        self.setToolTip(f"Предпросмотр: {theme.name}")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if self.theme is None:
            return
        c = {k: QColor(v) for k, v in self.theme.colors.items()}
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, r = self.width(), self.height(), float(self.theme.radius)
        p.setPen(QPen(c["border"], 1))
        p.setBrush(c["bg"])
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), r + 2, r + 2)
        side = 64
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c["sidebar"])
        p.drawRoundedRect(QRectF(1, 1, side, h - 2), r + 2, r + 2)
        for i in range(4):  # пункты меню, первый — активный
            p.setBrush(c["surface2"] if i == 0 else c["sidebar"])
            p.drawRoundedRect(QRectF(8, 12 + i * 26, side - 16, 20), r / 2, r / 2)
            p.setBrush(c["accent"] if i == 0 else c["muted"])
            p.drawRoundedRect(QRectF(14, 19 + i * 26, side - 28, 6), 3, 3)
        x0 = side + 10
        p.setFont(theme_font(self.theme, max(7.0, self.theme.font_size * 0.8)))
        p.setPen(c["text"])
        p.drawText(QRectF(x0, 6, w - x0 - 8, 18), Qt.AlignmentFlag.AlignVCenter, self.theme.name)
        p.setPen(c["muted"])
        p.drawText(QRectF(x0, 22, w - x0 - 8, 14), Qt.AlignmentFlag.AlignVCenter, "Вторичный текст")
        # кнопки
        p.setPen(QPen(c["accent"], 1))
        p.setBrush(c["accent"])
        p.drawRoundedRect(QRectF(x0, 42, 70, 20), r / 2, r / 2)
        p.setPen(c["accent_text"])
        p.drawText(QRectF(x0, 42, 70, 20), Qt.AlignmentFlag.AlignCenter, "Запуск")
        p.setPen(QPen(c["border"], 1))
        p.setBrush(c["button_bg"])
        p.drawRoundedRect(QRectF(x0 + 78, 42, 70, 20), r / 2, r / 2)
        p.setPen(c["button_text"])
        p.drawText(QRectF(x0 + 78, 42, 70, 20), Qt.AlignmentFlag.AlignCenter, "Кнопка")
        # таблица: строки, выделение, значки риска с подписью уровня
        table = QRectF(x0, 70, w - x0 - 10, h - 80)
        p.setPen(QPen(c["border"], 1))
        p.setBrush(c["table_bg"])
        p.drawRoundedRect(table, r / 2, r / 2)
        row_h = (table.height() - 4) / 4
        levels = [RISK_LEVELS[4], RISK_LEVELS[2], RISK_LEVELS[1], RISK_LEVELS[0]]
        for i, level in enumerate(levels):
            y = table.top() + 2 + i * row_h
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c["selection"] if i == 1 else (c["table_alt"] if i % 2 else c["table_bg"]))
            p.drawRect(QRectF(table.left() + 1, y, table.width() - 12, row_h))
            p.setPen(c["selection_text"] if i == 1 else c["text"])
            p.drawText(QRectF(table.left() + 8, y, 90, row_h), Qt.AlignmentFlag.AlignVCenter, f"10.0.0.{i + 1}")
            badge = QColor(self.theme.colors[T.RISK_TOKENS[level.key]])
            pill = QRectF(table.left() + 100, y + 3, 64, row_h - 6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(badge)
            p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
            p.setPen(QColor(T.readable_on(badge.name())))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, level.short)
        # скроллбар
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c["scrollbar"])
        t = float(self.theme.scrollbar_width)
        p.drawRoundedRect(QRectF(table.right() - t - 2, table.top() + 4, t, table.height() / 2), t / 2, t / 2)
        p.end()


def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("Card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 14, 18, 14)
    layout.setSpacing(10)
    label = QLabel(title)
    label.setObjectName("SectionTitle")
    layout.addWidget(label)
    return frame, layout


class AppearanceEditor(QWidget):
    """Подраздел «Оформление»: темы, предпросмотр, редактор с живым применением."""

    def __init__(self, state, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.state = state
        self.themes = state.themes
        self.committed: T.Theme = self.themes.saved()
        self.draft: T.Theme = self.committed.copy()
        self.dirty = False
        self._loading = False
        self._live = QTimer(self, singleShot=True, interval=LIVE_DELAY_MS, timeout=self._apply_live)
        self.fields: dict[str, ColorField] = {}
        self._build()
        self.reload_list()
        self._load_draft()
        self.themes.themes_changed.connect(self.reload_list)
        self.themes.changed.connect(self._on_external_change)

    # ---------- построение ----------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 12, 0, 24)
        root.setSpacing(14)

        frame, box = _card("Темы")
        top = FlowRow(h_spacing=14)
        self.list = QListWidget()
        self.list.setObjectName("ThemeList")
        self.list.setMinimumSize(220, 160)
        self.list.setAccessibleName("Список тем")
        self.list.currentItemChanged.connect(self._on_selected)
        self.list.itemDoubleClicked.connect(lambda _i: self.apply_selected())
        self.preview = ThemePreview()
        top.add(self.list, 1)
        top.add(self.preview, 1)
        box.addWidget(top)
        hint = QLabel("Выбор темы в списке показывает предпросмотр. «Применить тему» делает её активной.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        box.addWidget(hint)
        manage = FlowRow()
        self.btn_use = accent(QPushButton("Применить тему"))
        self.btn_use.clicked.connect(self.apply_selected)
        self.btn_duplicate = QPushButton("Дублировать")
        self.btn_duplicate.clicked.connect(self.duplicate_selected)
        self.btn_rename = QPushButton("Переименовать…")
        self.btn_rename.clicked.connect(self.rename_selected)
        self.btn_delete = danger(QPushButton("Удалить"))
        self.btn_delete.clicked.connect(self.delete_selected)
        self.btn_import = QPushButton("Импорт JSON…")
        self.btn_import.clicked.connect(self.import_theme)
        self.btn_export = QPushButton("Экспорт JSON…")
        self.btn_export.clicked.connect(self.export_theme)
        for b in (self.btn_use, self.btn_duplicate, self.btn_rename, self.btn_delete, self.btn_import, self.btn_export):
            manage.add(b)
        box.addWidget(manage)
        root.addWidget(frame)

        frame, box = _card("Редактор оформления")
        self.editing_label = QLabel()
        self.editing_label.setObjectName("Muted")
        self.editing_label.setWordWrap(True)
        box.addWidget(self.editing_label)
        self.warnings = QLabel()
        self.warnings.setObjectName("Warning")
        self.warnings.setWordWrap(True)
        self.warnings.setAccessibleName("Предупреждения о контрастности")
        box.addWidget(self.warnings)
        groups: dict[str, list[tuple[str, str]]] = {}
        for key, (group, label) in T.COLOR_TOKENS.items():
            groups.setdefault(group, []).append((key, label))
        for group, items in groups.items():
            title = QLabel(group)
            title.setObjectName("SubTitle")
            box.addWidget(title)
            grid = FlowRow(h_spacing=16, v_spacing=8, uniform=True, max_columns=2)
            for key, label in items:
                fld = ColorField(key, label)
                fld.setMinimumWidth(270)
                fld.changed.connect(self._on_color)
                self.fields[key] = fld
                grid.add(fld, 1)
            box.addWidget(grid)

        title = QLabel("Шрифт, плотность и элементы")
        title.setObjectName("SubTitle")
        box.addWidget(title)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        self.font_family = QFontComboBox()
        self.font_family.setMinimumWidth(160)
        self.font_family.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.font_family.setMinimumContentsLength(12)
        self.font_family.currentFontChanged.connect(lambda f: self._on_value("font_family", f.family()))
        form.addRow("Шрифт:", self.font_family)
        self.font_size = QSpinBox()
        self.font_size.setRange(*T.FONT_SIZE)
        self.font_size.setSuffix(" pt")
        self.font_size.valueChanged.connect(lambda v: self._on_value("font_size", v))
        form.addRow("Размер шрифта:", self.font_size)
        self.density = QComboBox()
        for key in T.DENSITIES:
            self.density.addItem(T.DENSITY_LABELS[key], key)
        self.density.currentIndexChanged.connect(lambda _i: self._on_value("density", self.density.currentData()))
        form.addRow("Плотность интерфейса:", self.density)
        self.radius = QSpinBox()
        self.radius.setRange(*T.RADIUS)
        self.radius.setSuffix(" px")
        self.radius.valueChanged.connect(lambda v: self._on_value("radius", v))
        form.addRow("Радиус скругления:", self.radius)
        self.scrollbar = QSpinBox()
        self.scrollbar.setRange(*T.SCROLLBAR)
        self.scrollbar.setSuffix(" px")
        self.scrollbar.setToolTip("Визуальная толщина; область захвата скроллбаров таблицы остаётся 20/24 px")
        self.scrollbar.valueChanged.connect(lambda v: self._on_value("scrollbar_width", v))
        form.addRow("Толщина скроллбаров:", self.scrollbar)
        self.animations = QCheckBox("Анимации интерфейса")
        self.animations.toggled.connect(lambda v: self._on_value("animations", v))
        form.addRow(self.animations)  # на всю ширину: флажок не переносится
        box.addLayout(form)

        actions = FlowRow()
        self.btn_apply = accent(QPushButton("Применить"))
        self.btn_apply.clicked.connect(self.apply_changes)
        self.btn_cancel = QPushButton("Отменить")
        self.btn_cancel.clicked.connect(self.cancel_changes)
        self.btn_save_as = QPushButton("Сохранить как новую тему…")
        self.btn_save_as.clicked.connect(self.save_as_new)
        self.btn_restore = danger(QPushButton("Восстановить стандартные настройки"))
        self.btn_restore.clicked.connect(self.restore_defaults)
        for b in (self.btn_apply, self.btn_cancel, self.btn_save_as, self.btn_restore):
            actions.add(b)
        box.addWidget(actions)
        self.status = QLabel()
        self.status.setObjectName("Muted")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        root.addWidget(frame)
        root.addStretch(1)

    # ---------- список тем ----------
    def reload_list(self) -> None:
        current = self.selected_id() or self.state.settings.theme
        self.list.blockSignals(True)
        self.list.clear()
        for theme_id, name, is_builtin in self.themes.list_themes():
            label = name + ("  · встроенная" if is_builtin else "")
            if theme_id == self.state.settings.theme:
                label += "  · активная"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, theme_id)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.select(current)

    def select(self, theme_id: str) -> None:
        for row in range(self.list.count()):
            if self.list.item(row).data(Qt.ItemDataRole.UserRole) == theme_id:
                self.list.setCurrentRow(row)
                return
        self.list.setCurrentRow(0)

    def selected_id(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _theme_for(self, theme_id: str) -> T.Theme:
        if theme_id == self.state.settings.theme:
            return self.draft if self.dirty else self.themes.saved()
        return self.themes.factory(theme_id)

    def _on_selected(self, *_args) -> None:
        theme_id = self.selected_id()
        if theme_id is None:
            return
        self.preview.set_theme(self._theme_for(theme_id))
        user = not self.themes.is_builtin(theme_id)
        self.btn_rename.setEnabled(user)
        self.btn_delete.setEnabled(user)
        self.btn_use.setEnabled(theme_id != self.state.settings.theme or self.dirty)

    def apply_selected(self) -> None:
        theme_id = self.selected_id()
        if theme_id is None:
            return
        self._live.stop()
        self.dirty = False
        self.themes.activate(theme_id)
        self._reset_from_saved(f"Тема «{self.committed.name}» применена.")
        self.reload_list()

    def duplicate_selected(self) -> None:
        theme_id = self.selected_id()
        if theme_id:
            created = self.themes.duplicate(theme_id)
            self.select(created.id)
            self.status.setText(f"Создана тема «{created.name}».")

    def rename_selected(self) -> None:
        theme_id = self.selected_id()
        if not theme_id or self.themes.is_builtin(theme_id):
            return
        old = self.themes.factory(theme_id).name
        name, ok = QInputDialog.getText(self, "Переименовать тему", "Новое название:", text=old)
        if ok and name.strip():
            theme = self.themes.rename(theme_id, name)
            if theme_id == self.state.settings.theme:
                self.committed = self.committed.copy(name=theme.name)
                self.draft.name = theme.name
                self._update_status()
            self.select(theme_id)

    def delete_selected(self) -> None:
        theme_id = self.selected_id()
        if not theme_id or self.themes.is_builtin(theme_id):
            return
        name = self.themes.factory(theme_id).name
        answer = QMessageBox.question(self, "Удалить тему", f"Удалить пользовательскую тему «{name}»? "
                                                            "Файл темы будет удалён.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        was_active = theme_id == self.state.settings.theme
        self.themes.delete(theme_id)
        if was_active:
            self.dirty = False
            self._reset_from_saved("Активная тема удалена — применена Original Dark.")

    def import_theme(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт темы", "", "Тема IP Intelligence (*.json)")
        if not path:
            return
        try:
            theme, warnings = self.themes.import_file(Path(path))
        except T.ThemeError as exc:
            QMessageBox.warning(self, "Импорт темы", f"Тема не импортирована.\n{exc}")
            return
        self.select(theme.id)
        text = f"Тема «{theme.name}» импортирована. Выберите «Применить тему», чтобы включить её."
        if warnings:
            text += "\n\nИсправлено при проверке:\n• " + "\n• ".join(warnings[:10])
            QMessageBox.information(self, "Импорт темы", text)
        self.status.setText(text.split("\n")[0])

    def export_theme(self) -> None:
        theme_id = self.selected_id()
        if not theme_id:
            return
        name = self._theme_for(theme_id).name
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт темы", f"{name}.json", "Тема IP Intelligence (*.json)")
        if not path:
            return
        try:
            self.themes.export_file(theme_id, Path(path))
        except OSError as exc:
            QMessageBox.warning(self, "Экспорт темы", f"Не удалось сохранить файл: {exc}")
            return
        self.status.setText(f"Тема «{name}» сохранена в {path}")

    # ---------- редактор ----------
    def _load_draft(self) -> None:
        self._loading = True
        try:
            for key, fld in self.fields.items():
                fld.set_color(self.draft.colors[key])
            self.font_family.setCurrentFont(QFont(self.draft.font_family))
            self.font_size.setValue(self.draft.font_size)
            self.density.setCurrentIndex(max(0, self.density.findData(self.draft.density)))
            self.radius.setValue(self.draft.radius)
            self.scrollbar.setValue(self.draft.scrollbar_width)
            self.animations.setChecked(self.draft.animations)
        finally:
            self._loading = False
        self._update_status()

    def _on_color(self, key: str, value: str) -> None:
        if self._loading:
            return
        self.draft.colors[key] = value
        self._changed()

    def _on_value(self, attr: str, value) -> None:
        if self._loading:
            return
        if attr == "font_family" and not T.valid_font_family(value):
            self.status.setText(f"Шрифт «{value}» нельзя использовать в теме — выберите другой.")
            return
        setattr(self.draft, attr, value)
        self._changed()

    def _changed(self) -> None:
        self.dirty = not self.draft.same_look(self.committed)
        self._live.start()  # применение — после короткой паузы, без блокировки интерфейса
        self._update_status()

    def _apply_live(self) -> None:
        self.themes.preview(self.draft)

    def _update_status(self) -> None:
        kind = "встроенная" if self.draft.builtin else "пользовательская"
        self.editing_label.setText(f"Редактируется активная тема: «{self.draft.name}» ({kind}). "
                                   "Изменения видны сразу во всём приложении.")
        issues = T.contrast_issues(self.draft)
        self.warnings.setText(("Плохая читаемость (WCAG):\n• " + "\n• ".join(str(i) for i in issues))
                              if issues else "")
        self.warnings.setVisible(bool(issues))
        self.btn_apply.setEnabled(self.dirty)
        self.btn_cancel.setEnabled(self.dirty)
        if self.dirty:
            self.status.setText("Есть неприменённые изменения: «Применить» сохранит их, «Отменить» вернёт прежние.")
        if self.selected_id() == self.state.settings.theme:
            self.preview.set_theme(self.draft)

    def apply_changes(self) -> None:
        self._live.stop()
        self.committed = self.themes.commit(self.draft).copy()
        self.draft = self.committed.copy()
        self.dirty = False
        self._update_status()
        self.status.setText("Изменения применены и сохранены.")

    def cancel_changes(self) -> None:
        self._live.stop()
        self.dirty = False
        self.draft = self.committed.copy()
        self._load_draft()
        self.themes.preview(self.committed)
        self.status.setText("Изменения отменены.")

    def save_as_new(self) -> None:
        name, ok = QInputDialog.getText(self, "Новая тема", "Название темы:", text=f"{self.draft.name} — моя")
        if not ok or not name.strip():
            return
        self._live.stop()
        created = self.themes.create(self.draft, name)
        self.dirty = False
        self.themes.commit(created)
        self._reset_from_saved(f"Создана и применена тема «{created.name}».")
        self.reload_list()
        self.select(created.id)

    def restore_defaults(self) -> None:
        answer = QMessageBox.question(self, "Оформление", "Восстановить стандартное оформление (Original Dark)? "
                                                          "Несохранённые изменения будут потеряны.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._live.stop()
        self.dirty = False
        self.themes.restore_defaults()
        self._reset_from_saved("Восстановлено стандартное оформление.")
        self.reload_list()

    def _reset_from_saved(self, message: str) -> None:
        self.committed = self.themes.saved()
        self.draft = self.committed.copy()
        self._load_draft()
        self.status.setText(message)

    def _on_external_change(self, _theme) -> None:
        """Тему сменили в другом месте (раздел «Основные»): редактор следует за активной темой."""
        if not self.dirty and not self._live.isActive() and self.state.settings.theme != self.committed.id:
            self._reset_from_saved(f"Активная тема: «{self.themes.saved().name}».")
            self.reload_list()
            self.select(self.state.settings.theme)  # список и образец следуют за активной темой
