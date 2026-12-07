"""Unsaved-changes prompt with buttons sized to their own captions.

``QMessageBox`` lays its buttons out on a shared grid, so a long English
caption such as "Discard changes" can be clipped on high-DPI displays.  This
dialog uses a normal layout and gives every button enough room for its text.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from ..app.i18n import current_language, tr


class UnsavedChangesDialog(QDialog):
    """Ask whether to save, discard or cancel pending changes."""

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._choice = "cancel"
        self.setObjectName("UnsavedDialog")
        self.setWindowTitle(tr("未保存的更改"))
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 16)
        root.setSpacing(16)

        body = QHBoxLayout()
        body.setSpacing(14)
        icon = QLabel()
        icon.setObjectName("WarningIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        icon.setPixmap(
            self.style()
            .standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning)
            .pixmap(36, 36)
        )
        body.addWidget(icon)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(8)
        if current_language() == "zh":
            headline = f"「{name}」有尚未保存的更改。"
        else:
            headline = f"“{name}” has unsaved changes."
        title = QLabel(headline)
        title.setObjectName("DialogTitle")
        title.setWordWrap(True)
        hint = QLabel(tr("保存后再继续，或放弃这些更改。"))
        hint.setObjectName("DialogHint")
        hint.setWordWrap(True)
        text_layout.addWidget(title)
        text_layout.addWidget(hint)
        body.addLayout(text_layout, 1)
        root.addLayout(body)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        save_button = QPushButton(tr("保存"))
        save_button.setObjectName("PrimaryButton")
        discard_button = QPushButton(tr("放弃更改"))
        cancel_button = QPushButton(tr("取消"))
        save_button.clicked.connect(lambda: self._finish("save"))
        discard_button.clicked.connect(lambda: self._finish("discard"))
        cancel_button.clicked.connect(lambda: self._finish("cancel"))
        for button in (save_button, discard_button, cancel_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        save_button.setDefault(True)
        save_button.setAutoDefault(True)
        root.addLayout(buttons)

        self.setMinimumWidth(520)
        self._fit_buttons((save_button, discard_button, cancel_button))

    @staticmethod
    def _fit_buttons(buttons: tuple[QPushButton, ...]) -> None:
        """Give every caption its natural width plus a small safety margin."""
        for button in buttons:
            button.ensurePolished()
            hint = button.sizeHint().width()
            button.setMinimumWidth(max(hint + 8, 96))

    def _finish(self, choice: str) -> None:
        self._choice = choice
        if choice == "cancel":
            self.reject()
        else:
            self.accept()

    def choice(self) -> str:
        return self._choice
