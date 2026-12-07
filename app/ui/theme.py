"""Темы оформления: шаблон QSS + наборы цветов (assets/themes)."""

from __future__ import annotations

import json
from functools import lru_cache

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from app.core.paths import assets_dir

ICON_FONT = "Segoe Fluent Icons"
ICON_FONT_FALLBACK = "Segoe MDL2 Assets"
MONO_FONT = "Cascadia Mono"


@lru_cache(maxsize=2)
def colors(theme: str) -> dict[str, str]:
    name = theme if theme in ("dark", "light") else "dark"
    return json.loads((assets_dir() / "themes" / f"{name}.json").read_text(encoding="utf-8"))


def build_stylesheet(theme: str) -> str:
    qss = (assets_dir() / "themes" / "style.qss").read_text(encoding="utf-8")
    for key in sorted(colors(theme), key=len, reverse=True):  # длинные имена первыми
        qss = qss.replace(f"@{key}", colors(theme)[key])
    return qss


def apply_theme(app: QApplication, theme: str) -> None:
    c = colors(theme)
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(c["bg"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(c["surface"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(c["surface2"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(c["surface2"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(c["selection"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["muted"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["surface2"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Link, QColor(c["accent"]))
    app.setPalette(palette)
    app.setStyleSheet(build_stylesheet(theme))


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
