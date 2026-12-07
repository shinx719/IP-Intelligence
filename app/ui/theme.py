"""Применение тем в Qt: QSS из шаблона + design tokens, палитра, менеджер тем (живой предпросмотр, хранение).

Единственный источник цветов для отрисовки вручную (делегаты, диаграммы, скроллбары) — `token()` / `tokens()`.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from app.core import themes as T
from app.core.paths import assets_dir, settings_path
from app.core.settings import Settings

log = logging.getLogger(__name__)

ICON_FONT = "Segoe Fluent Icons"
ICON_FONT_FALLBACK = "Segoe MDL2 Assets"
MONO_FONT = "Cascadia Mono"

# плотность интерфейса → отступы (px) и высота строки таблицы
DENSITY = {
    "compact": {"pad_btn": "4px 10px", "pad_input": "3px 6px", "pad_nav": "6px 10px", "pad_header": "4px",
                "pad_item": "1px 4px", "pad_menu": "4px 18px", "row": 26},
    "normal": {"pad_btn": "7px 14px", "pad_input": "6px 8px", "pad_nav": "9px 12px", "pad_header": "6px",
               "pad_item": "2px 6px", "pad_menu": "6px 22px", "row": 30},
    "comfortable": {"pad_btn": "10px 18px", "pad_input": "9px 10px", "pad_nav": "12px 14px", "pad_header": "9px",
                    "pad_item": "4px 8px", "pad_menu": "8px 24px", "row": 36},
}
# размеры шрифтов относительно базового (как в исходном оформлении при 10 pt)
FONT_RATIOS = {"fs_base": 1.0, "fs_small": 0.9, "fs_tiny": 0.85, "fs_nav": 1.05, "fs_section": 1.1,
               "fs_limit": 1.2, "fs_app": 1.3, "fs_title": 1.7, "fs_card": 2.0}

_current: T.Theme = T.builtin(T.DEFAULT_ID)


def current_theme() -> T.Theme:
    return _current


def token(name: str) -> str:
    return _current.colors[name]


def qcolor(name: str) -> QColor:
    return QColor(_current.colors[name])


def table_row_height() -> int:
    return DENSITY[_current.density]["row"]


def scrollbar_thickness() -> tuple[float, float]:
    """(в покое, при наведении) — визуальная толщина; hitbox скроллбара от неё не зависит."""
    thin = float(_current.scrollbar_width)
    return thin, thin + 4


def animations_enabled() -> bool:
    return _current.animations


def qss_values(theme: T.Theme) -> dict[str, str]:
    values = dict(theme.colors)
    values["font_family"] = theme.font_family
    for key, ratio in FONT_RATIOS.items():
        values[key] = f"{round(theme.font_size * ratio, 1):g}pt"
    r = theme.radius
    values.update(radius=f"{r}px", radius_md=f"{r + 2}px", radius_lg=f"{r + 4}px",
                  radius_sm=f"{max(0, r - 2)}px", radius_xs=f"{max(0, r - 4)}px")
    values.update({k: v for k, v in DENSITY[theme.density].items() if k.startswith("pad_")})
    return values


def build_stylesheet(theme: T.Theme) -> str:
    qss = (assets_dir() / "themes" / "style.qss").read_text(encoding="utf-8")
    values = qss_values(theme)
    for key in sorted(values, key=len, reverse=True):  # длинные имена первыми (@surface2 раньше @surface)
        qss = qss.replace(f"@{key}", values[key])
    return qss


def build_palette(theme: T.Theme) -> QPalette:
    c = theme.colors
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, key in ((roles.Window, "bg"), (roles.Base, "table_bg"), (roles.AlternateBase, "table_alt"),
                      (roles.Text, "text"), (roles.WindowText, "text"), (roles.ButtonText, "button_text"),
                      (roles.Button, "button_bg"), (roles.Highlight, "selection"),
                      (roles.HighlightedText, "selection_text"), (roles.PlaceholderText, "muted"),
                      (roles.ToolTipBase, "surface2"), (roles.ToolTipText, "text"), (roles.Link, "accent"),
                      (roles.Mid, "border"), (roles.Midlight, "hover")):
        palette.setColor(role, QColor(c[key]))
    return palette


def apply_theme(app: QApplication, theme: T.Theme | str) -> T.Theme:
    """Применяет тему ко всему приложению без перезапуска. Строка — id встроенной темы (совместимость)."""
    global _current
    if isinstance(theme, str):
        theme = T.builtin(theme)
    _current = theme.copy()
    font = theme_font(theme)
    if app.font() != font:
        app.setFont(font)
    app.setPalette(build_palette(theme))
    qss = build_stylesheet(theme)
    if app.styleSheet() != qss:  # перестилизация всех виджетов — самая дорогая часть; повтор не нужен
        app.setStyleSheet(qss)
    return _current


def theme_font(theme: T.Theme, point_size: float | None = None) -> QFont:
    """Шрифт темы с запасным Segoe UI (как в таблице стилей)."""
    font = QFont()
    font.setFamilies([theme.font_family, "Segoe UI"])
    font.setPointSizeF(point_size or theme.font_size)
    return font


def system_kind() -> str:
    """Светлая или тёмная схема Windows (Qt 6.5+: styleHints().colorScheme())."""
    try:
        scheme = QGuiApplication.styleHints().colorScheme()
    except AttributeError:  # pragma: no cover
        return "dark"
    return "light" if scheme == Qt.ColorScheme.Light else "dark"


class ThemeManager(QObject):
    """Активная тема, черновик редактора (живой предпросмотр), пользовательские темы.

    Встроенные темы не изменяются: правки встроенной темы хранятся в настройках как отличия
    (`theme_overrides`), правки пользовательской темы записываются в её файл.
    """

    changed = Signal(object)  # Theme — применена (в т.ч. предпросмотр)
    themes_changed = Signal()  # список тем изменился

    def __init__(self, settings: Settings, store: T.ThemeStore, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        self.store = store
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._on_system_scheme)

    # ---------- список и разрешение ----------
    def list_themes(self) -> list[tuple[str, str, bool]]:
        """[(id, название, встроенная)] — встроенные в фиксированном порядке, затем пользовательские."""
        items = [(tid, T.SYSTEM_NAME if tid == T.SYSTEM_ID else T.BUILTIN_THEMES[tid].name, True)
                 for tid in T.BUILTIN_ORDER]
        items += [(t.id, t.name, False) for t in self.store.list()]
        return items

    def factory(self, theme_id: str) -> T.Theme:
        """Тема без сохранённых изменений (для пользовательской — файл как есть)."""
        if theme_id == T.SYSTEM_ID:
            theme = T.builtin("light" if system_kind() == "light" else T.DEFAULT_ID)
            return theme.copy(id=T.SYSTEM_ID, name=T.SYSTEM_NAME, base=theme.id)
        if theme_id in T.BUILTIN_THEMES:
            return T.builtin(theme_id)
        theme = self.store.get(theme_id) if T.USER_ID.match(theme_id or "") else None
        return theme if theme is not None else T.builtin(T.DEFAULT_ID)

    def saved(self) -> T.Theme:
        """Сохранённая активная тема (с изменениями встроенной темы)."""
        theme = self.factory(self.settings.theme)
        if theme.id != self.settings.theme:  # пользовательская тема удалена/повреждена
            log.warning("Тема %s недоступна — используется %s", self.settings.theme, theme.name)
            self.settings.theme = theme.id
            self.settings.theme_overrides = {}
        if theme.builtin and self.settings.theme_overrides:
            theme = T.apply_overrides(theme, self.settings.theme_overrides)
        return theme

    def is_builtin(self, theme_id: str) -> bool:
        return theme_id in T.BUILTIN_ORDER

    # ---------- применение ----------
    def apply_saved(self) -> T.Theme:
        return self.preview(self.saved())

    def preview(self, theme: T.Theme) -> T.Theme:
        """Применяет тему немедленно, ничего не сохраняя (живой предпросмотр редактора)."""
        applied = apply_theme(QApplication.instance(), theme)
        self.changed.emit(applied)
        return applied

    def commit(self, theme: T.Theme) -> T.Theme:
        """Делает тему активной и сохраняет её (переживает перезапуск)."""
        if theme.builtin:
            self.settings.theme = theme.id
            self.settings.theme_overrides = T.overrides_of(theme, self.factory(theme.id))
        else:
            self.store.save(theme)
            self.settings.theme = theme.id
            self.settings.theme_overrides = {}
        self._save_settings()
        return self.preview(theme)

    def activate(self, theme_id: str) -> T.Theme:
        """Выбор другой темы: несохранённые изменения прежней встроенной темы не переносятся."""
        self.settings.theme = theme_id if T.valid_theme_id(theme_id) else T.DEFAULT_ID
        self.settings.theme_overrides = {}
        self._save_settings()
        return self.apply_saved()

    def restore_defaults(self) -> T.Theme:
        """Стандартное оформление: Original Dark без изменений."""
        return self.activate(T.DEFAULT_ID)

    def _on_system_scheme(self, *_args) -> None:
        if self.settings.theme == T.SYSTEM_ID:
            self.apply_saved()

    def _save_settings(self) -> None:
        self.settings.save(settings_path())

    # ---------- управление пользовательскими темами ----------
    def create(self, theme: T.Theme, name: str) -> T.Theme:
        created = self.store.create(theme, name)
        self.themes_changed.emit()
        return created

    def duplicate(self, theme_id: str) -> T.Theme:
        source = self.saved() if theme_id == self.settings.theme else self.factory(theme_id)
        return self.create(source, f"{source.name} (копия)")

    def rename(self, theme_id: str, name: str) -> T.Theme:
        theme = self.store.rename(theme_id, name)
        self.themes_changed.emit()
        return theme

    def delete(self, theme_id: str) -> None:
        if self.is_builtin(theme_id):
            raise T.ThemeError("Встроенную тему удалить нельзя")
        self.store.delete(theme_id)
        if self.settings.theme == theme_id:
            self.activate(T.DEFAULT_ID)
        self.themes_changed.emit()

    def import_file(self, path: Path) -> tuple[T.Theme, list[str]]:
        theme, warnings = self.store.import_file(path)
        self.themes_changed.emit()
        return theme, warnings

    def export_file(self, theme_id: str, path: Path) -> None:
        theme = self.saved() if theme_id == self.settings.theme else self.factory(theme_id)
        self.store.export_file(theme, path)


def icon_font(point_size: float = 12) -> QFont:
    font = QFont()
    font.setFamilies([ICON_FONT, ICON_FONT_FALLBACK])
    font.setPointSizeF(point_size)
    return font


def mono_font(point_size: float = 10) -> QFont:
    font = QFont()
    font.setFamilies([MONO_FONT, "Consolas", "Courier New"])
    font.setPointSizeF(point_size)
    return font
