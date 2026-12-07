"""Column mapping dialog and cancellable import progress dialog."""

from __future__ import annotations

import time

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..app.i18n import tr, trf
from ..app.theme import ACCENT, TEXT_DIM, TEXT_SECONDARY
from ..data.model import SourceInfo
from .icons import icon_pixmap, make_icon

_CHECK_FLAGS = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable


class ColumnSelectionDialog(QDialog):
    """Preview the file and map one X column + one or more Y columns."""

    sheetChangeRequested = Signal(str)
    commentChangeRequested = Signal(str)
    rangeChangeRequested = Signal(int, int, str)

    def __init__(self, info: SourceInfo, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.info = info
        self._updating = False
        self._sheet_combo: QComboBox | None = None
        self._comment_edit = None
        self._start_row_spin: QSpinBox | None = None
        self._start_col_spin: QSpinBox | None = None
        self._header_combo: QComboBox | None = None
        self._chip_labels: dict[str, QLabel] = {}

        self.setObjectName("ColumnDialog")
        self.setWindowTitle(f"{tr('选择绘图列')} — {info.name}")
        self.setModal(True)
        self.resize(1040, 700)
        self.setMinimumSize(880, 600)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        root.addLayout(self._build_header())
        sheet_row = self._build_sheet_row()
        if sheet_row is not None:
            root.addLayout(sheet_row)
        comment_row = self._build_comment_row()
        if comment_row is not None:
            root.addLayout(comment_row)
        root.addLayout(self._build_range_row())
        root.addLayout(self._build_chips())

        preview_header = QHBoxLayout()
        preview_header.setSpacing(8)
        preview_title = QLabel("数据预览")
        preview_title.setObjectName("DialogSection")
        preview_hint = QLabel(f"前 {len(info.preview_rows)} 行 · 列类型自动推断")
        preview_hint.setObjectName("DialogHint")
        preview_header.addWidget(preview_title)
        preview_header.addStretch(1)
        preview_header.addWidget(preview_hint)
        root.addLayout(preview_header)

        self._table = QTableWidget()
        self._table.setObjectName("PreviewTable")
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._table.setWordWrap(False)
        self._table.verticalHeader().setDefaultSectionSize(25)
        self._table.horizontalHeader().setDefaultSectionSize(140)
        self._table.horizontalHeader().setMaximumSectionSize(260)
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self._table.setMinimumHeight(220)
        self._populate_table()
        root.addWidget(self._table, 1)

        root.addWidget(self._build_selection_card())
        root.addLayout(self._build_footer())

        self._on_x_changed()

    # ------------------------------------------------------------------ build
    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)

        icon_label = QLabel()
        icon_label.setObjectName("DialogIcon")
        icon_label.setFixedSize(40, 40)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(icon_pixmap("database", ACCENT, 20))
        header.addWidget(icon_label)

        text = QVBoxLayout()
        text.setSpacing(2)
        title = QLabel(self.info.name)
        title.setObjectName("DialogTitle")
        subtitle = QLabel(
            f"{self.info.path.parent}  ·  {self.info.size_label}"
        )
        subtitle.setObjectName("DialogSubtitle")
        subtitle.setWordWrap(True)
        subtitle.setToolTip(str(self.info.path))
        subtitle.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        text.addWidget(title)
        text.addWidget(subtitle)
        header.addLayout(text, 1)
        return header

    def _build_sheet_row(self) -> QHBoxLayout | None:
        if self.info.kind != "excel" or len(self.info.sheet_names) <= 1:
            return None
        row = QHBoxLayout()
        row.setSpacing(10)
        label = QLabel("工作表")
        label.setObjectName("FieldLabel")
        label.setFixedWidth(96)
        self._sheet_combo = QComboBox()
        self._sheet_combo.setMinimumWidth(240)
        self._sheet_combo.addItems(self.info.sheet_names)
        if self.info.sheet_name:
            self._sheet_combo.setCurrentText(self.info.sheet_name)
        self._sheet_combo.currentTextChanged.connect(self._on_sheet_combo_changed)
        row.addWidget(label)
        row.addWidget(self._sheet_combo)
        row.addStretch(1)
        count = QLabel(f"{len(self.info.sheet_names)} 个工作表")
        count.setObjectName("DialogHint")
        row.addWidget(count)
        return row

    def _on_sheet_combo_changed(self, sheet_name: str) -> None:
        if self._updating or not sheet_name:
            return
        self.sheetChangeRequested.emit(sheet_name)

    def _build_comment_row(self) -> QHBoxLayout | None:
        if self.info.kind != "csv":
            return None
        row = QHBoxLayout()
        row.setSpacing(10)
        label = QLabel("注释前缀")
        label.setObjectName("FieldLabel")
        label.setFixedWidth(96)
        self._comment_edit = QLineEdit(self.info.comment_prefix)
        self._comment_edit.setMaxLength(1)
        self._comment_edit.setFixedWidth(80)
        self._comment_edit.setPlaceholderText("如 #")
        self._comment_edit.setToolTip(
            "以该字符开头的行会被跳过；留空表示不忽略任何行"
        )
        self._comment_edit.editingFinished.connect(self._on_comment_edited)
        hint = QLabel("单个字符；留空表示不忽略注释行")
        hint.setObjectName("DialogHint")
        row.addWidget(label)
        row.addWidget(self._comment_edit)
        row.addWidget(hint)
        row.addStretch(1)
        return row

    def _on_comment_edited(self) -> None:
        if self._comment_edit is None:
            return
        prefix = self._comment_edit.text().strip()[:1]
        if prefix == self.info.comment_prefix:
            return
        self.commentChangeRequested.emit(prefix)

    def _build_range_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        label = QLabel("数据范围")
        label.setObjectName("FieldLabel")
        label.setFixedWidth(96)

        self._start_row_spin = QSpinBox()
        self._start_row_spin.setRange(1, 10_000_000)
        self._start_row_spin.setValue(max(1, self.info.start_row))
        self._start_row_spin.setSuffix(" 行")
        self._start_row_spin.setFixedWidth(110)
        self._start_row_spin.setToolTip("从第几行开始读取，忽略之前的标题/说明")

        self._start_col_spin = QSpinBox()
        self._start_col_spin.setRange(1, 100_000)
        self._start_col_spin.setValue(max(1, self.info.start_col))
        self._start_col_spin.setSuffix(" 列")
        self._start_col_spin.setFixedWidth(110)
        self._start_col_spin.setToolTip("从第几列开始读取，忽略左侧的序号/说明列")

        self._header_combo = QComboBox()
        self._header_combo.addItem("自动识别表头", "auto")
        self._header_combo.addItem("首行作为列名", "yes")
        self._header_combo.addItem("无表头", "no")
        index = self._header_combo.findData(self.info.header_mode)
        if index >= 0:
            self._header_combo.setCurrentIndex(index)
        self._header_combo.setToolTip("指定起始行是否为列名；无表头时自动生成列名")

        apply_button = QPushButton("应用范围")
        apply_button.setObjectName("GhostButton")
        apply_button.clicked.connect(self._on_range_applied)

        hint = QLabel("忽略起始行之前、起始列之前的内容")
        hint.setObjectName("DialogHint")
        row.addWidget(label)
        row.addWidget(self._start_row_spin)
        row.addWidget(self._start_col_spin)
        row.addWidget(self._header_combo)
        row.addWidget(apply_button)
        row.addWidget(hint)
        row.addStretch(1)
        return row

    def _on_range_applied(self) -> None:
        if self._start_row_spin is None:
            return
        values = self.range_settings()
        if values == (
            self.info.start_row,
            self.info.start_col,
            self.info.header_mode,
        ):
            return
        self.rangeChangeRequested.emit(*values)

    def range_settings(self) -> tuple[int, int, str]:
        row = self._start_row_spin.value() if self._start_row_spin else 1
        col = self._start_col_spin.value() if self._start_col_spin else 1
        mode = (
            str(self._header_combo.currentData())
            if self._header_combo is not None
            else "auto"
        )
        return int(row), int(col), mode

    def restore_range(self) -> None:
        """Revert the range controls after a failed re-probe."""
        for widget, value in (
            (self._start_row_spin, self.info.start_row),
            (self._start_col_spin, self.info.start_col),
        ):
            if widget is None:
                continue
            blocker = QSignalBlocker(widget)
            try:
                widget.setValue(int(value))
            finally:
                del blocker
        if self._header_combo is not None:
            index = self._header_combo.findData(self.info.header_mode)
            blocker = QSignalBlocker(self._header_combo)
            try:
                if index >= 0:
                    self._header_combo.setCurrentIndex(index)
            finally:
                del blocker

    def _build_chips(self) -> QHBoxLayout:
        chips = QHBoxLayout()
        chips.setSpacing(8)
        for key in ("format", "rows", "cols", "header", "cache"):
            label = self._chip("")
            self._chip_labels[key] = label
            chips.addWidget(label)
        chips.addStretch(1)
        self._refresh_chips()
        return chips

    def _refresh_chips(self) -> None:
        labels = self._chip_labels
        if not labels:
            return
        labels["format"].setText(trf(self.info.format_label))
        labels["rows"].setText(trf(self.info.rows_label))
        labels["cols"].setText(trf(f"{self.info.n_cols} 列"))
        labels["header"].setText(
            trf(f"表头{'已识别' if self.info.has_header else '未识别'}")
        )
        labels["cache"].setText(tr("已有 Parquet 缓存"))
        labels["cache"].setVisible(self.info.cached)
        hint = getattr(self, "_hint", None)
        if hint is not None:
            hint.setText(
                tr(
                    "所选列会写入 Parquet 缓存，重复导入同一组列可秒级加载"
                )
                if not self.info.cached
                else tr("检测到已有缓存；选择相同列时将直接读取缓存")
            )

    def restore_sheet_selection(self) -> None:
        """Revert the combo after a failed worksheet probe."""
        if self._sheet_combo is None or not self.info.sheet_name:
            return
        blocker = QSignalBlocker(self._sheet_combo)
        try:
            self._sheet_combo.setCurrentText(self.info.sheet_name)
        finally:
            del blocker

    def restore_comment_prefix(self) -> None:
        """Revert the comment field after a failed re-probe."""
        if self._comment_edit is None:
            return
        blocker = QSignalBlocker(self._comment_edit)
        try:
            self._comment_edit.setText(self.info.comment_prefix)
        finally:
            del blocker

    def update_source(self, info: SourceInfo) -> None:
        """Apply a re-probed worksheet while preserving the chosen columns."""
        previous_x = self._x_combo.currentText()
        previous_y = set(self._checked_y())
        self.info = info
        self._refresh_chips()
        if self._comment_edit is not None:
            blocker = QSignalBlocker(self._comment_edit)
            try:
                self._comment_edit.setText(info.comment_prefix)
            finally:
                del blocker
        for widget, value in (
            (self._start_row_spin, info.start_row),
            (self._start_col_spin, info.start_col),
        ):
            if widget is None:
                continue
            blocker = QSignalBlocker(widget)
            try:
                widget.setValue(int(value))
            finally:
                del blocker
        if self._header_combo is not None:
            index = self._header_combo.findData(info.header_mode)
            blocker = QSignalBlocker(self._header_combo)
            try:
                if index >= 0:
                    self._header_combo.setCurrentIndex(index)
            finally:
                del blocker
        if self._sheet_combo is not None:
            blocker = QSignalBlocker(self._sheet_combo)
            try:
                if info.sheet_name:
                    self._sheet_combo.setCurrentText(info.sheet_name)
            finally:
                del blocker
        self._populate_table()
        self._rebuild_columns(previous_x, previous_y)
        self.set_sheet_busy(False)
        self._refresh_summary()

    def _rebuild_columns(
        self, previous_x: str, previous_y: set[str]
    ) -> None:
        names = [column.name for column in self.info.columns]
        blocker = QSignalBlocker(self._x_combo)
        try:
            self._x_combo.clear()
            self._x_combo.addItems(names)
            if previous_x in names:
                self._x_combo.setCurrentText(previous_x)
        finally:
            del blocker

        list_blocker = QSignalBlocker(self._y_list)
        try:
            self._y_list.clear()
            checked_any = False
            for column in self.info.columns:
                item = QListWidgetItem(column.name)
                item.setData(Qt.ItemDataRole.UserRole, column.name)
                item.setFlags(_CHECK_FLAGS)
                checked = column.name in previous_y
                if checked:
                    checked_any = True
                item.setCheckState(
                    Qt.CheckState.Checked
                    if checked
                    else Qt.CheckState.Unchecked
                )
                item.setToolTip(f"{column.name} · 类型：{column.dtype}")
                self._y_list.addItem(item)
            if not checked_any and self._y_list.count() > 1:
                target = 1
                for index, column in enumerate(self.info.columns):
                    if column.numeric and column.name != previous_x:
                        target = index
                        break
                self._y_list.item(target).setCheckState(
                    Qt.CheckState.Checked
                )
        finally:
            del list_blocker
        self._on_x_changed()

    def set_sheet_busy(self, busy: bool) -> None:
        for widget in (
            self._sheet_combo,
            self._comment_edit,
            self._start_row_spin,
            self._start_col_spin,
            self._header_combo,
            self._table,
            self._x_combo,
            self._y_list,
        ):
            if widget is not None:
                widget.setEnabled(not busy)
        if busy:
            self._import_button.setEnabled(False)
            self._summary.setText("正在读取工作表…")
        else:
            self._refresh_summary()

    @staticmethod
    def _chip(text: str, *, accent: bool = False) -> QLabel:
        label = QLabel(text)
        label.setObjectName("MetaChipAccent" if accent else "MetaChip")
        return label

    def _populate_table(self) -> None:
        preview = self.info.preview_rows
        self._table.setRowCount(len(preview))
        self._table.setColumnCount(self.info.n_cols)
        self._table.setHorizontalHeaderLabels(
            [column.name for column in self.info.columns]
        )
        for index, column in enumerate(self.info.columns):
            header_item = self._table.horizontalHeaderItem(index)
            if header_item is not None:
                header_item.setToolTip(f"{column.name} · 类型：{column.dtype}")
        for row_index, row in enumerate(preview):
            for column_index in range(self.info.n_cols):
                value = row[column_index] if column_index < len(row) else "—"
                item = QTableWidgetItem(str(value))
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                column = self.info.columns[column_index]
                alignment = (
                    Qt.AlignmentFlag.AlignRight
                    if column.numeric
                    else Qt.AlignmentFlag.AlignLeft
                )
                item.setTextAlignment(alignment | Qt.AlignmentFlag.AlignVCenter)
                self._table.setItem(row_index, column_index, item)
        self._table.resizeColumnsToContents()
        header = self._table.horizontalHeader()
        if self.info.n_cols <= 6:
            header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        else:
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            header.setStretchLastSection(True)
            for index in range(self.info.n_cols):
                if self._table.columnWidth(index) > 260:
                    self._table.setColumnWidth(index, 260)

    def _build_selection_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("SelectionCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        x_row = QHBoxLayout()
        x_row.setSpacing(10)
        x_label = QLabel("X 轴（单列）")
        x_label.setObjectName("FieldLabel")
        x_label.setFixedWidth(96)
        self._x_combo = QComboBox()
        self._x_combo.setMinimumWidth(220)
        self._x_combo.addItems([column.name for column in self.info.columns])
        x_row.addWidget(x_label)
        x_row.addWidget(self._x_combo)
        x_row.addStretch(1)
        self._x_type = QLabel("")
        self._x_type.setObjectName("DialogHint")
        x_row.addWidget(self._x_type)
        layout.addLayout(x_row)

        y_header = QHBoxLayout()
        y_label = QLabel("Y 轴（可多选）")
        y_label.setObjectName("FieldLabel")
        y_label.setFixedWidth(96)
        y_header.addWidget(y_label)
        y_header.addStretch(1)
        select_all = QPushButton("全选")
        select_all.setObjectName("LinkButton")
        select_all.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_all = QPushButton("清空")
        clear_all.setObjectName("LinkButton")
        clear_all.setCursor(Qt.CursorShape.PointingHandCursor)
        select_all.clicked.connect(self._select_all_y)
        clear_all.clicked.connect(self._clear_all_y)
        y_header.addWidget(select_all)
        y_header.addWidget(clear_all)
        layout.addLayout(y_header)

        self._y_list = QListWidget()
        self._y_list.setObjectName("YColumnList")
        self._y_list.setMinimumHeight(96)
        self._y_list.setMaximumHeight(132)
        self._y_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._y_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for index, column in enumerate(self.info.columns):
            item = QListWidgetItem(column.name)
            item.setData(Qt.ItemDataRole.UserRole, column.name)
            item.setFlags(_CHECK_FLAGS)
            item.setCheckState(
                Qt.CheckState.Checked if index == 1 else Qt.CheckState.Unchecked
            )
            item.setToolTip(f"{column.name} · 类型：{column.dtype}")
            self._y_list.addItem(item)
        layout.addWidget(self._y_list)

        self._summary = QLabel("")
        self._summary.setObjectName("SelectionSummary")
        layout.addWidget(self._summary)

        self._x_combo.currentIndexChanged.connect(self._on_x_changed)
        self._y_list.itemChanged.connect(self._refresh_summary)
        return card

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(10)
        hint = QLabel(
            "所选列会写入 Parquet 缓存，重复导入同一组列可秒级加载"
            if not self.info.cached
            else "检测到已有缓存；选择相同列时将直接读取缓存"
        )
        hint.setObjectName("DialogHint")
        hint.setWordWrap(True)
        self._hint = hint
        footer.addWidget(hint, 1)

        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.setMinimumWidth(80)
        cancel.clicked.connect(self.reject)

        self._import_button = QPushButton("开始导入")
        self._import_button.setObjectName("PrimaryButton")
        self._import_button.setIcon(make_icon("file-plus", "#FFFFFF", 16))
        self._import_button.setMinimumWidth(116)
        self._import_button.setDefault(True)
        self._import_button.clicked.connect(self._on_import_clicked)

        footer.addWidget(cancel)
        footer.addWidget(self._import_button)
        return footer

    # --------------------------------------------------------------- mapping
    def _on_x_changed(self) -> None:
        if self._updating:
            return
        self._updating = True
        selected_x = self._x_combo.currentText()
        for index in range(self._y_list.count()):
            item = self._y_list.item(index)
            name = str(item.data(Qt.ItemDataRole.UserRole))
            if name == selected_x:
                item.setCheckState(Qt.CheckState.Unchecked)
                item.setFlags(Qt.ItemFlag(0))
                item.setForeground(QColor(TEXT_DIM))
            else:
                item.setFlags(_CHECK_FLAGS)
                item.setForeground(QColor(TEXT_SECONDARY))
        self._updating = False

        column = next(
            (column for column in self.info.columns if column.name == selected_x),
            None,
        )
        self._x_type.setText(f"类型：{column.dtype}" if column else "")
        self._refresh_summary()

    def _checked_y(self) -> list[str]:
        names: list[str] = []
        for index in range(self._y_list.count()):
            item = self._y_list.item(index)
            if item.checkState() == Qt.CheckState.Checked and item.flags() & Qt.ItemFlag.ItemIsEnabled:
                names.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return names

    def _select_all_y(self) -> None:
        self._updating = True
        for index in range(self._y_list.count()):
            item = self._y_list.item(index)
            if item.flags() & Qt.ItemFlag.ItemIsEnabled:
                item.setCheckState(Qt.CheckState.Checked)
        self._updating = False
        self._refresh_summary()

    def _clear_all_y(self) -> None:
        self._updating = True
        for index in range(self._y_list.count()):
            item = self._y_list.item(index)
            if item.flags() & Qt.ItemFlag.ItemIsEnabled:
                item.setCheckState(Qt.CheckState.Unchecked)
        self._updating = False
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        checked = self._checked_y()
        selected_x = self._x_combo.currentText()
        if self.info.n_rows == 0:
            self._summary.setText(
                tr("当前文件/工作表只有表头，没有数据行，无法绘图。")
            )
            self._import_button.setEnabled(False)
            return
        if not checked:
            self._summary.setText(
                trf(f"X = {selected_x} · 请至少勾选一个 Y 列")
                if selected_x
                else tr("请选择 X 列与至少一个 Y 列")
            )
            self._import_button.setEnabled(False)
            return
        by_name = {column.name: column for column in self.info.columns}
        non_numeric = [
            name
            for name in [selected_x, *checked]
            if name in by_name and not by_name[name].numeric
        ]
        suffix = (
            " · 非数值列将在导入时强制转换"
            if non_numeric
            else ""
        )
        self._summary.setText(
            trf(
                f"将创建 {len(checked)} 条曲线 · X = {selected_x} · "
                f"Y = {', '.join(checked)}{suffix}"
            )
        )
        self._import_button.setEnabled(bool(selected_x))

    def _on_import_clicked(self) -> None:
        if not self._import_button.isEnabled():
            return
        if self.selection() is None:
            return
        self.accept()

    def selection(self) -> tuple[str, list[str]] | None:
        x_column = self._x_combo.currentText()
        y_columns = self._checked_y()
        if not x_column or not y_columns:
            return None
        return x_column, y_columns


class ImportProgressDialog(QDialog):
    """Progress dialog for imports, project loading and figure export."""

    cancelRequested = Signal()

    def __init__(
        self,
        file_name: str,
        parent: QWidget | None = None,
        *,
        title: str = "正在读取并缓存数据",
        cancellable: bool = True,
        cancel_text: str = "取消导入",
    ) -> None:
        super().__init__(parent)
        self._finished = False
        self._cancellable = cancellable
        self._cancel_requested = False
        self._started = time.perf_counter()
        self._stage = "正在准备读取…"

        self.setObjectName("ProgressDialog")
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setFixedWidth(500)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)
        icon_label = QLabel()
        icon_label.setObjectName("DialogIcon")
        icon_label.setFixedSize(36, 36)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(icon_pixmap("download", ACCENT, 18))
        header.addWidget(icon_label)
        text = QVBoxLayout()
        text.setSpacing(2)
        title_label = QLabel(title)
        title_label.setObjectName("DialogTitle")
        file_label = QLabel(file_name)
        file_label.setObjectName("DialogSubtitle")
        text.addWidget(title_label)
        text.addWidget(file_label)
        header.addLayout(text, 1)
        root.addLayout(header)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setTextVisible(True)
        self._bar.setFormat("%p%")
        self._bar.setMinimumHeight(16)
        root.addWidget(self._bar)

        self._detail = QLabel(tr(self._stage))
        self._detail.setObjectName("ProgressDetail")
        root.addWidget(self._detail)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self._cancel_button = QPushButton(cancel_text)
        self._cancel_button.setObjectName("GhostButton")
        self._cancel_button.setMinimumWidth(96)
        self._cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_button.clicked.connect(self._request_cancel)
        self._cancel_button.setVisible(cancellable)
        footer.addWidget(self._cancel_button)
        root.addLayout(footer)

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh_detail)
        self._timer.start()

    # --------------------------------------------------------------- progress
    def set_progress(self, done: int, total: int, text: str | None = None) -> None:
        if self._cancel_requested:
            return
        if total > 0:
            if self._bar.maximum() == 0:
                self._bar.setRange(0, 100)
            percent = max(0, min(100, int(done / total * 100)))
            self._bar.setValue(percent)
            self._stage = (
                text
                if text is not None
                else f"{done:,} / 约 {max(total, done):,} 行"
            )
        else:
            if self._bar.maximum() != 0:
                self._bar.setRange(0, 0)
            self._stage = text if text is not None else f"已读取 {done:,} 行"
        self._refresh_detail()

    def set_stage(self, text: str) -> None:
        if not self._cancel_requested:
            self._stage = text
            self._refresh_detail()

    def set_busy(self, text: str) -> None:
        """Show an indeterminate bar with a stage label."""
        if self._cancel_requested:
            return
        if self._bar.maximum() != 0:
            self._bar.setRange(0, 0)
        self._stage = text
        self._refresh_detail()

    def _refresh_detail(self) -> None:
        if self._cancel_requested:
            return
        elapsed = time.perf_counter() - self._started
        self._detail.setText(trf(f"{self._stage} · {elapsed:.1f} s"))

    # ------------------------------------------------------------------ close
    def _request_cancel(self) -> None:
        if not self._cancellable or self._cancel_requested or self._finished:
            return
        self._cancel_requested = True
        self._timer.stop()
        self._cancel_button.setEnabled(False)
        self._detail.setText(tr("正在取消，请稍候…"))
        self.cancelRequested.emit()

    def finish(self) -> None:
        self._finished = True
        self._timer.stop()
        self.accept()

    def reject(self) -> None:
        if self._finished:
            super().reject()
        elif self._cancellable:
            self._request_cancel()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._finished:
            event.accept()
            return
        if not self._cancellable:
            event.ignore()
            return
        self._request_cancel()
        event.ignore()
