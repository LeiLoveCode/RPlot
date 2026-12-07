"""Application bootstrap."""

from __future__ import annotations

import sys
from typing import Sequence

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from .. import APP_NAME, APP_ORG, __version__
from ..ui.icons import app_icon
from .i18n import install_language_filter
from .main_window import MainWindow
from .theme import apply_theme


def _set_windows_app_id() -> None:
    """Give Windows a stable AppUserModelID so the taskbar uses our icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            f"{APP_ORG}.{APP_NAME}.{__version__}"
        )
    except Exception:
        # Never block startup because of a cosmetic Windows call.
        pass


def create_application(argv: Sequence[str] | None = None) -> QApplication:
    """Create the QApplication with the RPlot theme applied."""
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName(APP_ORG)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("rplot")

    theme = str(QSettings(APP_ORG, APP_NAME).value("ui/theme_v2", "light"))
    apply_theme(app, "light" if theme != "dark" else "dark")
    install_language_filter(app)
    app.setWindowIcon(app_icon())
    return app


def main(argv: Sequence[str] | None = None) -> int:
    _set_windows_app_id()
    app = create_application(argv)
    window = MainWindow()
    window.show()
    return app.exec()
