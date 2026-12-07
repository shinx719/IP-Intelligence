"""Точка входа GUI."""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from app import __app_name__, __version__
from app.core.logging_setup import setup_logging
from app.core.paths import assets_dir, data_dir, db_path, log_dir, settings_path
from app.core.settings import Settings
from app.ui.main_window import MainWindow
from app.ui.state import AppState
from app.ui.theme import apply_theme

log = logging.getLogger(__name__)


def _set_windows_app_id() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("IPIntelligence.AbuseIPDB.BulkChecker")
        except (AttributeError, OSError):
            pass


def run() -> int:
    setup_logging(log_dir())
    log.info("Запуск %s %s", __app_name__, __version__)
    _set_windows_app_id()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Segoe UI Variable Text", "Segoe UI"])
    font.setPointSizeF(10)
    app.setFont(font)
    icon = assets_dir() / "icons" / "app.ico"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))

    lock = QLockFile(str(data_dir() / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.warning(None, __app_name__, "Приложение уже запущено.")
        return 1

    settings = Settings.load(settings_path())
    apply_theme(app, settings.theme)
    state = AppState(settings, db_path())
    window = MainWindow(state)
    window.show()
    code = app.exec()
    lock.unlock()
    log.info("Завершение работы")
    return code
