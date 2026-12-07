"""Publication export dialog: journal presets, formats and output options."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..app.i18n import trf
from ..app.theme import ACCENT
from ..export.settings import (
    DEFAULT_SIZE,
    FORMAT_FILTERS,
    FORMAT_LABELS,
    FORMATS,
    PRESET_NAMES,
    RASTER_FORMATS,
    SIZE_PRESETS,
    ExportSettings,
    normalize_path,
    validate_settings,
)
from .icons import icon_pixmap, make_icon


class ExportDialog(QDialog):
    """Collect Matplotlib export settings before rendering off the UI thread."""

    previewRequested = Signal(object)

    def __init__(
        self,
        preset: str,
        default_path: str,
        curve_count: int,
        state: dict,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._state = dict(state)
        self.setObjectName("ExportDialog")
        self.setWindowTitle("出版级导出")
        self.setModal(True)
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(9)
        root.addLayout(self._build_header())
        root.addLayout(self._build_chips(curve_count))
        root.addWidget(self._build_options(preset, default_path))
        root.addLayout(self._build_footer())

        self._size_changed()
        self._format_changed()
        self._preset_changed(self._preset.currentText())

    # ------------------------------------------------------------------ build
    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)
        icon = QLabel()
        icon.setObjectName("DialogIcon")
        icon.setFixedSize(40, 40)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(icon_pixmap("download", ACCENT, 20))
        header.addWidget(icon)

        text = QVBoxLayout()
        text.setSpacing(2)
        title = QLabel("出版级导出")
        title.setObjectName("DialogTitle")
        subtitle = QLabel("Matplotlib 渲染 · 期刊尺寸 · 矢量 / 位图输出")
        subtitle.setObjectName("DialogSubtitle")
        subtitle.setWordWrap(True)
        text.addWidget(title)
        text.addWidget(subtitle)
        header.addLayout(text, 1)
        return header

    def _build_chips(self, curve_count: int) -> QHBoxLayout:
        chips = QHBoxLayout()
        chips.setSpacing(8)
        chips.addWidget(self._chip(f"{curve_count} 条可见曲线"))
        if self._state.get("x_log") or self._state.get("y_log"):
            axes = []
            if self._state.get("x_log"):
                axes.append("X")
            if self._state.get("y_log"):
                axes.append("Y")
            chips.addWidget(self._chip("对数轴 " + " / ".join(axes)))
        chips.addWidget(self._chip("嵌入字体"))
        chips.addStretch(1)
        return chips

    @staticmethod
    def _chip(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("MetaChip")
        return label

    def _build_options(self, preset: str, default_path: str) -> QFrame:
        card = QFrame()
        card.setObjectName("ExportCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(7)

        section = QLabel("画布与排版")
        section.setObjectName("DialogSection")
        layout.addWidget(section)

        self._preset = QComboBox()
        for name in PRESET_NAMES:
            self._preset.addItem(name, name)
        preset_index = self._preset.findData(preset)
        if preset_index >= 0:
            self._preset.setCurrentIndex(preset_index)
        self._preset.currentIndexChanged.connect(self._preset_changed)
        layout.addWidget(self._form_row("排版预设", self._preset))

        self._size = QComboBox()
        for name in SIZE_PRESETS:
            self._size.addItem(name, name)
        default_index = self._size.findData(DEFAULT_SIZE)
        if default_index >= 0:
            self._size.setCurrentIndex(default_index)
        self._size.currentIndexChanged.connect(self._size_changed)
        layout.addWidget(self._form_row("画布尺寸", self._size))

        size_row = QWidget()
        size_layout = QHBoxLayout(size_row)
        size_layout.setContentsMargins(0, 0, 0, 0)
        size_layout.setSpacing(8)
        self._width = QDoubleSpinBox()
        self._width.setRange(1.0, 24.0)
        self._width.setDecimals(2)
        self._width.setSingleStep(0.25)
        self._width.setSuffix(" in")
        self._height = QDoubleSpinBox()
        self._height.setRange(1.0, 24.0)
        self._height.setDecimals(2)
        self._height.setSingleStep(0.25)
        self._height.setSuffix(" in")
        size_layout.addWidget(self._width, 1)
        times = QLabel("×")
        times.setObjectName("DialogHint")
        size_layout.addWidget(times)
        size_layout.addWidget(self._height, 1)
        layout.addWidget(self._form_row("宽 × 高", size_row))

        self._format = QComboBox()
        for key in FORMATS:
            self._format.addItem(FORMAT_LABELS[key], key)
        self._format.currentIndexChanged.connect(self._format_changed)
        layout.addWidget(self._form_row("文件格式", self._format))

        self._svg_text = QComboBox()
        self._svg_text.addItem("可编辑文本（推荐）", "editable")
        self._svg_text.addItem("转为轮廓", "outline")
        self._svg_text.currentIndexChanged.connect(
            lambda _index: self._sync_svg_text_hint()
        )
        self._svg_row = self._form_row("SVG 文字", self._svg_text)
        layout.addWidget(self._svg_row)

        self._dpi = QSpinBox()
        self._dpi.setRange(72, 1200)
        self._dpi.setSingleStep(50)
        self._dpi.setValue(600)
        self._dpi.setSuffix(" DPI")
        layout.addWidget(self._form_row("位图分辨率", self._dpi))

        self._font = QDoubleSpinBox()
        self._font.setRange(4.0, 24.0)
        self._font.setDecimals(1)
        self._font.setSingleStep(0.5)
        self._font.setValue(8.0)
        self._font.setSuffix(" pt")
        layout.addWidget(self._form_row("基准字号", self._font))

        self._preset_hint = QLabel()
        self._preset_hint.setObjectName("DialogHint")
        self._preset_hint.setWordWrap(True)
        layout.addWidget(self._preset_hint)

        section = QLabel("输出内容")
        section.setObjectName("DialogSection")
        layout.addWidget(section)

        checks = QWidget()
        checks_layout = QHBoxLayout(checks)
        checks_layout.setContentsMargins(0, 0, 0, 0)
        checks_layout.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(5)
        right = QVBoxLayout()
        right.setSpacing(5)

        self._grid_check = QCheckBox("显示网格")
        self._grid_check.setChecked(bool(self._state.get("grid", True)))
        self._legend_check = QCheckBox("显示图例")
        self._legend_check.setChecked(bool(self._state.get("legend", True)))
        self._processed_check = QCheckBox("叠加处理曲线")
        self._processed_check.setChecked(True)
        self._view_only_check = QCheckBox("仅导出当前视图范围")
        self._view_only_check.setChecked(True)
        left.addWidget(self._grid_check)
        left.addWidget(self._legend_check)
        left.addWidget(self._processed_check)
        left.addWidget(self._view_only_check)

        self._peaks_check = QCheckBox("显示峰标记")
        self._peaks_check.setChecked(True)
        self._shading_check = QCheckBox("显示区间阴影")
        self._shading_check.setChecked(False)
        self._transparent_check = QCheckBox("透明背景")
        self._transparent_check.setChecked(False)
        right.addWidget(self._peaks_check)
        right.addWidget(self._shading_check)
        right.addWidget(self._transparent_check)

        checks_layout.addLayout(left, 1)
        checks_layout.addLayout(right, 1)
        layout.addWidget(checks)

        self._simplify_check = QCheckBox("大数据自动简化（min-max，保留峰形）")
        self._simplify_check.setChecked(True)
        layout.addWidget(self._simplify_check)

        section = QLabel("输出文件")
        section.setObjectName("DialogSection")
        layout.addWidget(section)

        path_row = QWidget()
        path_layout = QHBoxLayout(path_row)
        path_layout.setContentsMargins(0, 0, 0, 0)
        path_layout.setSpacing(8)
        self._path_edit = QLineEdit(default_path)
        self._path_edit.setPlaceholderText("选择导出文件路径…")
        browse = QPushButton("浏览…")
        browse.setObjectName("IconTextButton")
        browse.setIcon(make_icon("folder-open", ACCENT, 15))
        browse.clicked.connect(self._browse)
        path_layout.addWidget(self._path_edit, 1)
        path_layout.addWidget(browse)
        layout.addWidget(path_row)

        return card

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(10)
        hint = QLabel("矢量格式嵌入字体；PNG / TIFF 按所选 DPI 输出。")
        hint.setObjectName("DialogHint")
        hint.setWordWrap(True)
        self._footer_hint = hint
        footer.addWidget(hint, 1)

        self._preview_button = QPushButton("预览")
        self._preview_button.setObjectName("GhostButton")
        self._preview_button.setIcon(make_icon("maximize", ACCENT, 15))
        self._preview_button.clicked.connect(self._request_preview)
        footer.addWidget(self._preview_button)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        ok_button.setText("导出")
        ok_button.setObjectName("PrimaryButton")
        cancel_button.setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        return footer

    @staticmethod
    def _form_row(title: str, widget: QWidget) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        label = QLabel(title)
        label.setObjectName("FieldLabel")
        label.setFixedWidth(96)
        layout.addWidget(label)
        layout.addWidget(widget, 1)
        return row

    # ----------------------------------------------------------------- events
    def _preset_changed(self, _index: int = -1) -> None:
        name = str(self._preset.currentData() or "")
        hints = {
            "SCIENCE 期刊": "细线条 · 刻度朝内 · 无边框图例，适合多数期刊。",
            "Nature 经典": "更小字号、略加粗曲线与紧凑网格，适合窄栏排版。",
            "色盲友好": "略加粗线条，配合色盲友好配色更清晰。",
            "高对比度": "加粗线条与坐标轴，适合投影或灰度印刷。",
            "自定义": "使用当前曲线样式与下面的字号设置。",
        }
        self._preset_hint.setText(trf(hints.get(name, "")))

    def _size_changed(self, *_args) -> None:
        spec = SIZE_PRESETS.get(
            str(self._size.currentData() or self._size.currentText())
        )
        custom = spec is None
        if spec is not None:
            self._width.setValue(float(spec[0]))
            self._height.setValue(float(spec[1]))
        self._width.setEnabled(custom)
        self._height.setEnabled(custom)

    def _sync_svg_text_hint(self) -> None:
        svg = self._format.currentData() == "svg"
        self._svg_row.setEnabled(svg)
        editable = self._svg_text.currentData() == "editable"
        self._svg_text.setToolTip(
            "文字保留为可编辑 <text> 元素，目标机器需具备相应字体"
            if editable
            else "文字转为路径，显示一致但不可在矢量软件中编辑"
        )

    def _format_changed(self, *_args) -> None:
        fmt = self._format.currentData()
        raster = fmt in RASTER_FORMATS
        self._sync_svg_text_hint()
        self._dpi.setEnabled(raster)
        self._dpi.setToolTip(
            "" if raster else "矢量格式与 DPI 无关，缩放不失真"
        )
        current = self._path_edit.text().strip()
        if current:
            try:
                self._path_edit.setText(str(normalize_path(current, fmt)))
            except ValueError:
                pass

    def _browse(self) -> None:
        fmt = self._format.currentData()
        current = self._path_edit.text().strip()
        start = current or str(Path.home() / f"rplot-figure.{fmt}")
        path, _selected = QFileDialog.getSaveFileName(
            self,
            tr("导出图形"),
            start,
            tr(FORMAT_FILTERS.get(fmt, "所有文件 (*.*)")),
        )
        if path:
            self._path_edit.setText(str(normalize_path(path, fmt)))

    # ----------------------------------------------------------------- result
    def _current_settings(self, path: Path) -> ExportSettings:
        return ExportSettings(
            path=path,
            preset=str(
                self._preset.currentData() or self._preset.currentText()
            ),
            width_in=float(self._width.value()),
            height_in=float(self._height.value()),
            format=str(self._format.currentData()),
            dpi=int(self._dpi.value()),
            font_size=float(self._font.value()),
            grid=self._grid_check.isChecked(),
            legend=self._legend_check.isChecked(),
            processed=self._processed_check.isChecked(),
            peaks=self._peaks_check.isChecked(),
            interval_shading=self._shading_check.isChecked(),
            transparent=self._transparent_check.isChecked(),
            view_only=self._view_only_check.isChecked(),
            simplify=self._simplify_check.isChecked(),
            svg_text_mode=str(self._svg_text.currentData()),
        )

    def settings(self) -> ExportSettings:
        text = self._path_edit.text().strip()
        if not text:
            raise ValueError("请选择导出文件路径")
        fmt = str(self._format.currentData())
        return self._current_settings(normalize_path(text, fmt))

    def _request_preview(self) -> None:
        try:
            settings = self._current_settings(Path("rplot-preview.png"))
            validate_settings(settings)
        except ValueError as exc:
            QMessageBox.warning(self, "无法预览", str(exc))
            return
        self.previewRequested.emit(settings)

    def set_preview_busy(self, busy: bool) -> None:
        self._preview_button.setEnabled(not busy)
        self._preview_button.setText("正在生成…" if busy else "预览")
        self._footer_hint.setText(
            "正在后台渲染预览…"
            if busy
            else "矢量格式嵌入字体；PNG / TIFF 按所选 DPI 输出。"
        )

    def accept(self) -> None:
        try:
            settings = self.settings()
            validate_settings(settings)
        except ValueError as exc:
            QMessageBox.warning(self, "无法导出", str(exc))
            return
        super().accept()


class ExportPreviewDialog(QDialog):
    """Show a rasterised preview of the current export layout."""

    def __init__(
        self,
        image_path: Path,
        width_in: float,
        height_in: float,
        dpi: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ExportPreviewDialog")
        self.setWindowTitle("导出预览")
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(8)

        title = QLabel("导出预览")
        title.setObjectName("DialogTitle")
        root.addWidget(title)

        pixmap = QPixmap(str(image_path))
        label = QLabel()
        label.setObjectName("PreviewImage")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if pixmap.isNull():
            label.setText("预览图像无法读取")
        else:
            label.setPixmap(
                pixmap.scaled(
                    900,
                    680,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        root.addWidget(label, 1)

        detail = QLabel(
            f"{width_in:.2f} × {height_in:.2f} in · {dpi} DPI · "
            f"{pixmap.width()} × {pixmap.height()} px（按目标尺寸等比缩放显示）"
        )
        detail.setObjectName("DialogHint")
        root.addWidget(detail)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        close_button.setText("关闭")
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
