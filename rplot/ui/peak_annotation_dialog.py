"""Editable peak annotations shown after peak detection."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class PeakAnnotationDialog(QDialog):
    """Review detected peaks and edit the text drawn next to each one."""

    def __init__(
        self,
        peaks: list[tuple[float, float, str]],
        parent: QWidget | None = None,
        *,
        title: str = "峰标注",
    ) -> None:
        super().__init__(parent)
        self._defaults = [text for _x, _y, text in peaks]
        self.setObjectName("PeakAnnotationDialog")
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(620, min(520, 180 + 34 * max(1, len(peaks))))

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        heading = QLabel(
            f"检测到 {len(peaks)} 个峰 · 可修改每条峰旁的标注文字"
        )
        heading.setObjectName("DialogTitle")
        root.addWidget(heading)
        hint = QLabel(
            "默认文字为「X：坐标值；Y：坐标值」。绘图区会用虚线标出峰的 "
            "X / Y 位置。"
        )
        hint.setObjectName("DialogHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._table = QTableWidget(len(peaks), 3, self)
        self._table.setObjectName("PeakAnnotationTable")
        self._table.setHorizontalHeaderLabels(["X", "Y", "标注文字"])
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self._table.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked
            | QTableWidget.EditTrigger.SelectedClicked
            | QTableWidget.EditTrigger.EditKeyPressed
        )
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for row, (x, y, text) in enumerate(peaks):
            x_item = QTableWidgetItem(f"{x:.6g}")
            y_item = QTableWidgetItem(f"{y:.6g}")
            for item in (x_item, y_item):
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            text_item = QTableWidgetItem(text)
            self._table.setItem(row, 0, x_item)
            self._table.setItem(row, 1, y_item)
            self._table.setItem(row, 2, text_item)
        root.addWidget(self._table, 1)

        footer = QHBoxLayout()
        reset_button = QPushButton("恢复默认文字")
        reset_button.clicked.connect(self._restore_defaults)
        footer.addWidget(reset_button)
        footer.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        ok_button.setText("添加标注")
        ok_button.setObjectName("PrimaryButton")
        cancel_button.setText("跳过")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        root.addLayout(footer)

    def _restore_defaults(self) -> None:
        for row, text in enumerate(self._defaults):
            item = self._table.item(row, 2)
            if item is not None:
                item.setText(text)

    def texts(self) -> list[str]:
        values: list[str] = []
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 2)
            values.append(item.text().strip() if item is not None else "")
        return values
