"""Blinking Cursor — minimalistic bookshelf markdown writer."""

from __future__ import annotations

import signal
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from blinking_cursor.core.i18n import get_i18n, tr
from blinking_cursor.core.platform_app import configure_qt_application, prepare_platform_identity
from blinking_cursor.ui.main_window import MainWindow
from blinking_cursor.ui.theme import get_theme

__version__ = "1.0.0"


def main(argv: list[str] | None = None) -> int:
    # Override native OS app identity (e.g. macOS CFBundleName) BEFORE QApplication boots
    prepare_platform_identity(app_name="Blinking Cursor")

    app = QApplication(argv if argv is not None else sys.argv)
    get_i18n().load_saved_language()
    get_theme().load_saved_theme()
    configure_qt_application(app, version=__version__)
    app.setApplicationDisplayName(tr("app.name"))

    window = MainWindow()
    window.restore_preferences()
    window.show()

    # Handle SIGTERM/SIGINT cleanly across POSIX and Windows so state flushes before exit
    def _graceful_quit(*_: object) -> None:
        window.book_view.close_book()
        app.quit()

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _graceful_quit)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, _graceful_quit)
    # Periodic tick lets Python deliver signals promptly while Qt's event loop runs
    sig_timer = QTimer()
    sig_timer.start(150)
    sig_timer.timeout.connect(lambda: None)

    return app.exec()
