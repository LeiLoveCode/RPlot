"""RPlot main window: toolbar, three-column workspace and status bar."""

from __future__ import annotations

from collections import deque
from dataclasses import replace
from datetime import datetime
from functools import partial
import math
import os
from pathlib import Path
import tempfile
from uuid import uuid4

import numpy as np
from PySide6.QtCore import QSettings, QSize, Qt, QTimer, qVersion
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QToolBar,
    QToolButton,
    QWidget,
)

from .. import __version__
from ..data.curve import Curve, Interval, curve_color
from ..data.model import (
    SUPPORTED_SUFFIXES,
    ImportResult,
    ImportSummary,
    SourceInfo,
)
from ..export.settings import PRESETS, CurveSnapshot, ExportSettings
from ..processing import analysis, operations
from ..processing.derive import DERIVE_LABELS, derive_from_arrays
from ..processing.operations import OperationError
from ..project import (
    ProjectLoadResult,
    ProjectSaveResult,
    build_manifest,
    normalize_project_path,
)
from ..ui.about_dialog import show_about
from ..ui.canvas import PlotCanvas
from ..ui.export_dialog import ExportDialog, ExportPreviewDialog
from ..ui.icons import DEFAULT_ICON_COLOR, app_icon, make_icon
from ..ui.import_dialog import ColumnSelectionDialog, ImportProgressDialog
from ..ui.panels import DataPanel, HistoryPanel, InspectorPanel
from ..ui.peak_annotation_dialog import PeakAnnotationDialog
from ..ui.processing_dialog import ProcessingDialog
from .theme import ACCENT, apply_theme, plot_colors
from .i18n import (
    apply_language,
    current_language,
    install_qt_translator,
    set_language,
    tr,
    trf,
)
from .workers import (
    ExportWorker,
    ImportWorker,
    ProbeWorker,
    ProcessingWorker,
    ProjectLoadWorker,
    ProjectSaveWorker,
)


def _compact_number(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 10_000:
        return f"{value / 1_000:.0f}k"
    return f"{value:,}"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("MainWindow")
        self.setWindowTitle("RPlot — Scientific Plot Studio")
        self.resize(1480, 940)
        self.setMinimumSize(1120, 720)
        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)

        self._actions: dict[str, QAction] = {}
        self._action_icons: dict[str, tuple[str, str]] = {}
        self._theme = "dark"
        self._curves: list[Curve] = []
        self._curve_by_id: dict[str, Curve] = {}
        self._import_queue: deque[str] = deque()
        self._queued_paths: set[str] = set()
        self._import_active = False
        self._current_path: str | None = None
        self._probe_worker: ProbeWorker | None = None
        self._import_worker: ImportWorker | None = None
        self._progress_dialog: ImportProgressDialog | None = None
        self._selected_curve_id: str | None = None
        self._selected_interval_id: str | None = None
        self._undo_stacks: dict[str, list] = {}
        self._redo_stacks: dict[str, list] = {}
        self._derived_undo: list[tuple[str, Curve, str | None]] = []
        self._derived_redo: list[tuple[str, Curve, str | None]] = []
        self._processing_worker = None
        self._export_worker = None
        self._preview_worker = None
        self._last_export_path: str | None = None
        self._project_path: str | None = None
        self._project_dirty = False
        self._project_revision = 0
        self._project_save_worker: ProjectSaveWorker | None = None
        self._project_load_worker: ProjectLoadWorker | None = None
        self._save_revision = 0
        self._after_save: tuple[str, object] | None = None
        self._sheet_probe_worker: ProbeWorker | None = None
        self._export_progress_dialog: ImportProgressDialog | None = None

        set_language(
            str(QSettings("RPlot", "RPlot").value("ui/language_v2", "en"))
        )
        self._build_actions()
        self._build_menu_bar()
        self._build_toolbar()
        self._build_workspace()
        self._build_status_bar()
        self._connect_panels()
        self._refresh_title()
        self._update_processing_actions()
        self._update_export_action()
        self._init_theme()
        self._apply_style_preset(
            self.inspector.current_preset(),
            recolor=False,
            mark_dirty=False,
            announce=False,
        )
        self._init_language()
        self._update_annotation_actions()

    # --------------------------------------------------------------- actions
    def _register_action(
        self,
        key: str,
        text: str,
        icon_name: str,
        *,
        shortcut: str | QKeySequence.StandardKey | None = None,
        tooltip: str | None = None,
        checkable: bool = False,
        enabled: bool = True,
        handler=None,
        icon_color: str = DEFAULT_ICON_COLOR,
    ) -> QAction:
        action = QAction(make_icon(icon_name, icon_color, 18), text, self)
        action.setObjectName(f"action_{key}")
        self._action_icons[key] = (icon_name, icon_color)
        if shortcut is not None:
            sequence = (
                QKeySequence(shortcut)
                if isinstance(shortcut, str)
                else QKeySequence(shortcut)
            )
            action.setShortcut(sequence)
        action.setToolTip(tooltip or text)
        action.setStatusTip(tooltip or text)
        action.setCheckable(checkable)
        action.setEnabled(enabled)
        if handler is not None:
            action.triggered.connect(lambda _checked=False, h=handler: h())
        self._actions[key] = action
        return action

    def _build_actions(self) -> None:
        self._register_action(
            "import",
            "导入数据",
            "folder-open",
            shortcut="Ctrl+O",
            tooltip="导入 CSV / TSV / Excel 文件（Ctrl+O）",
            handler=self._on_import,
            icon_color=ACCENT,
        )
        self._register_action(
            "open_project",
            "打开工程",
            "folder-open",
            shortcut="Ctrl+Shift+O",
            tooltip="打开 .rplot 工程（Ctrl+Shift+O）",
            handler=self._on_open_project,
        )
        self._register_action(
            "save",
            "保存工程",
            "save",
            shortcut="Ctrl+S",
            tooltip="保存工程（Ctrl+S）",
            handler=self._on_save,
        )
        self._register_action(
            "save_as",
            "工程另存为",
            "save",
            shortcut="Ctrl+Shift+S",
            tooltip="将当前工程另存为新的 .rplot 文件（Ctrl+Shift+S）",
            handler=self._on_save_as,
        )
        self._register_action(
            "export",
            "导出图形",
            "download",
            shortcut="Ctrl+E",
            tooltip="出版级导出：PDF / SVG / PNG / TIFF / EPS（Ctrl+E）",
            handler=self._on_export,
            enabled=False,
        )
        self._register_action(
            "exit",
            "退出",
            "x",
            shortcut="Ctrl+Q",
            tooltip="退出 RPlot",
            handler=self.close,
        )

        self._register_action(
            "undo",
            "撤销",
            "undo-2",
            shortcut="Ctrl+Z",
            tooltip="撤销当前曲线的区间操作（Ctrl+Z）",
            handler=self._on_undo,
            enabled=False,
        )
        self._register_action(
            "redo",
            "重做",
            "redo-2",
            shortcut="Ctrl+Shift+Z",
            tooltip="重做当前曲线的区间操作（Ctrl+Shift+Z）",
            handler=self._on_redo,
            enabled=False,
        )
        self._register_action(
            "delete_interval",
            "删除区间",
            "trash-2",
            shortcut="Delete",
            tooltip="删除所选区间（Delete）",
            handler=self._on_delete_interval,
            enabled=False,
        )
        self._register_action(
            "delete_derived",
            "删除派生曲线",
            "trash-2",
            tooltip="删除当前选中的派生曲线（原始曲线不受影响）",
            handler=self._on_delete_derived,
            enabled=False,
        )
        self._register_action(
            "clear_annotations",
            "清除注释",
            "x",
            tooltip="清除绘图区中的所有注释对象",
            handler=self._on_clear_annotations,
        )
        self._register_action(
            "edit_peak_annotations",
            "编辑峰标注",
            "activity",
            tooltip="修改寻峰后各峰旁的标注文字",
            handler=self._on_edit_peak_annotations,
            enabled=False,
        )

        self._mode_group = QActionGroup(self)
        self._mode_group.setExclusive(True)
        for key, text, icon in (
            ("pan", "平移", "hand"),
            ("box_select", "框选放大", "box-select"),
            ("crosshair", "十字光标", "crosshair"),
            ("interval", "区间选择", "interval"),
            ("stats", "区间统计", "activity"),
            ("annotation", "移动标注", "move"),
        ):
            action = self._register_action(
                key,
                text,
                icon,
                checkable=True,
                tooltip=f"{text}模式（拖拽 / 框选 / 光标读数 / 创建区间）",
                handler=partial(self._set_mode, key),
            )
            self._mode_group.addAction(action)
        self._actions["pan"].setChecked(True)
        self._actions["pan"].setIcon(make_icon("hand", ACCENT, 18))
        self._action_icons["pan"] = ("hand", ACCENT)

        self._register_action(
            "zoom_in",
            "放大",
            "zoom-in",
            shortcut=QKeySequence.StandardKey.ZoomIn,
            tooltip="放大视图",
            handler=self._zoom_in,
        )
        self._register_action(
            "zoom_out",
            "缩小",
            "zoom-out",
            shortcut=QKeySequence.StandardKey.ZoomOut,
            tooltip="缩小视图",
            handler=self._zoom_out,
        )
        self._register_action(
            "reset_view",
            "适应窗口",
            "maximize",
            shortcut="Ctrl+0",
            tooltip="双击画布或 Ctrl+0 重置视图",
            handler=self._reset_view,
        )

        self._register_action(
            "find_peaks",
            "寻峰",
            "activity",
            tooltip="区间内寻峰：高度 / 间距 / 突出度 / 峰宽",
            handler=self._on_find_peaks,
        )
        self._register_action(
            "filter",
            "滤波",
            "settings-2",
            tooltip="Butterworth / Chebyshev / FIR，SOS 零相位",
            handler=self._on_filter,
        )
        self._register_action(
            "smooth",
            "平滑",
            "waves",
            tooltip="Savitzky-Golay / 移动平均",
            handler=self._on_smooth,
        )

        analysis_specs = (
            ("linear_fit", "线性拟合", "chart-line"),
            ("poly_fit", "多项式拟合", "activity"),
            ("fft", "FFT 功率谱", "activity"),
            ("integral", "累积积分", "waves"),
            ("derivative", "数值微分", "activity"),
            ("baseline", "基线校正", "settings-2"),
            ("describe", "描述统计", "database"),
            ("correlation", "曲线相关性", "crosshair"),
            ("peak_fit", "峰拟合", "waves"),
        )
        for key, text, icon in analysis_specs:
            self._register_action(
                key,
                text,
                icon,
                tooltip=f"{text} · 作用于当前曲线的整条数据",
                handler=partial(self._on_analysis, key),
            )

        self._theme_group = QActionGroup(self)
        self._theme_group.setExclusive(True)
        for key, text, theme in (
            ("theme_dark", "深色主题", "dark"),
            ("theme_light", "浅色主题", "light"),
        ):
            action = self._register_action(
                key,
                text,
                "settings-2",
                checkable=True,
                tooltip=f"切换到{text}",
                handler=partial(self._on_theme_selected, theme),
            )
            self._theme_group.addAction(action)

        self._language_group = QActionGroup(self)
        self._language_group.setExclusive(True)
        for key, text, language in (
            ("language_en", "English", "en"),
            ("language_zh", "中文", "zh"),
        ):
            action = self._register_action(
                key,
                text,
                "help-circle",
                checkable=True,
                tooltip=f"切换界面语言为{text}",
                handler=partial(self._on_language_selected, language),
            )
            self._language_group.addAction(action)

        self._register_action(
            "about",
            "关于 RPlot",
            "help-circle",
            tooltip="版本与组件信息",
            handler=self._show_about,
        )

    def _build_menu_bar(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("文件(&F)")
        file_menu.addAction(self._actions["import"])
        file_menu.addAction(self._actions["open_project"])
        file_menu.addSeparator()
        file_menu.addAction(self._actions["save"])
        file_menu.addAction(self._actions["save_as"])
        file_menu.addAction(self._actions["export"])
        file_menu.addSeparator()
        file_menu.addAction(self._actions["exit"])

        edit_menu = menu_bar.addMenu("编辑(&E)")
        edit_menu.addAction(self._actions["undo"])
        edit_menu.addAction(self._actions["redo"])
        edit_menu.addSeparator()
        edit_menu.addAction(self._actions["delete_interval"])
        edit_menu.addAction(self._actions["delete_derived"])

        view_menu = menu_bar.addMenu("视图(&V)")
        view_menu.addAction(self._actions["pan"])
        view_menu.addAction(self._actions["box_select"])
        view_menu.addAction(self._actions["crosshair"])
        view_menu.addAction(self._actions["interval"])
        view_menu.addAction(self._actions["stats"])
        view_menu.addAction(self._actions["annotation"])
        view_menu.addSeparator()
        view_menu.addAction(self._actions["zoom_in"])
        view_menu.addAction(self._actions["zoom_out"])
        view_menu.addAction(self._actions["reset_view"])
        view_menu.addSeparator()
        view_menu.addAction(self._actions["edit_peak_annotations"])
        view_menu.addAction(self._actions["clear_annotations"])
        theme_menu = view_menu.addMenu("主题")
        theme_menu.addAction(self._actions["theme_dark"])
        theme_menu.addAction(self._actions["theme_light"])
        language_menu = view_menu.addMenu("语言")
        language_menu.addAction(self._actions["language_en"])
        language_menu.addAction(self._actions["language_zh"])

        process_menu = menu_bar.addMenu("处理(&P)")
        process_menu.addAction(self._actions["find_peaks"])
        process_menu.addAction(self._actions["filter"])
        process_menu.addAction(self._actions["smooth"])

        analysis_menu = menu_bar.addMenu("分析(&A)")
        for key in (
            "linear_fit",
            "poly_fit",
            "fft",
            "integral",
            "derivative",
            "baseline",
            "describe",
            "correlation",
            "peak_fit",
        ):
            analysis_menu.addAction(self._actions[key])

        help_menu = menu_bar.addMenu("帮助(&H)")
        help_menu.addAction(self._actions["about"])

    # --------------------------------------------------------------- toolbar
    def _build_toolbar(self) -> None:
        toolbar = QToolBar("主工具栏", self)
        toolbar.setObjectName("MainToolBar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setIconSize(QSize(18, 18))
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)

        brand = QWidget()
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(2, 0, 10, 0)
        brand_layout.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(22, 22))
        logo.setFixedSize(22, 22)
        name = QLabel("RPlot")
        name.setObjectName("BrandName")
        badge = QLabel("SCIENCE")
        badge.setObjectName("BrandBadge")
        brand_layout.addWidget(logo)
        brand_layout.addWidget(name)
        brand_layout.addWidget(badge)
        toolbar.addWidget(brand)
        toolbar.addSeparator()

        for key in ("import", "open_project", "save", "export"):
            toolbar.addAction(self._actions[key])
        toolbar.addSeparator()
        for key in ("undo", "redo"):
            self._add_compact(toolbar, key)
        toolbar.addSeparator()
        for key in ("pan", "box_select", "crosshair", "interval", "stats", "annotation"):
            self._add_compact(toolbar, key)
        toolbar.addSeparator()
        for key in ("zoom_in", "zoom_out", "reset_view"):
            self._add_compact(toolbar, key)
        toolbar.addSeparator()
        for key in ("find_peaks", "filter", "smooth"):
            toolbar.addAction(self._actions[key])
        toolbar.addSeparator()
        for key in ("linear_fit", "fft"):
            self._add_compact(toolbar, key)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        qt_badge = QLabel(f"Qt {qVersion()}")
        qt_badge.setObjectName("ToolbarBadge")
        qt_badge.setToolTip("PySide6 / Qt 运行时版本")
        toolbar.addWidget(qt_badge)

    def _add_compact(self, toolbar: QToolBar, key: str) -> None:
        action = self._actions[key]
        toolbar.addAction(action)
        button = toolbar.widgetForAction(action)
        if isinstance(button, QToolButton):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)

    # ----------------------------------------------------------------- theme
    def _init_theme(self) -> None:
        settings = QSettings("RPlot", "RPlot")
        theme = str(settings.value("ui/theme_v2", "light"))
        self._apply_theme_ui(
            "light" if theme != "dark" else "dark", persist=False
        )

    def _init_language(self) -> None:
        settings = QSettings("RPlot", "RPlot")
        language = str(settings.value("ui/language_v2", "en"))
        self._apply_language_ui(language, persist=False)

    def _on_language_selected(self, language: str) -> None:
        self._apply_language_ui(language, persist=True)

    def _apply_language_ui(self, language: str, *, persist: bool) -> None:
        language = "zh" if str(language).lower().startswith("zh") else "en"
        set_language(language)
        app = QApplication.instance()
        if app is not None:
            install_qt_translator(app)
        apply_language(self)
        if language == "en":
            language_texts = {
                "language_en": ("English", "Switch UI language to English"),
                "language_zh": ("Chinese", "Switch UI language to Chinese"),
            }
        else:
            language_texts = {
                "language_en": ("英文", "切换界面语言为英文"),
                "language_zh": ("中文", "切换界面语言为中文"),
            }
        for key, (text, tooltip) in language_texts.items():
            action = self._actions[key]
            action.setText(text)
            action.setToolTip(tooltip)
            action.setStatusTip(tooltip)
        self._actions["language_en"].setChecked(language == "en")
        self._actions["language_zh"].setChecked(language == "zh")
        self._retranslate_dynamic()
        if persist:
            QSettings("RPlot", "RPlot").setValue(
                "ui/language_v2", language
            )
            label = "English" if language == "en" else "中文"
            self._last_status_raw = f"语言已切换 · {label}"
            self._status_message.setText(
                f"Language: {label}" if language == "en" else f"语言：{label}"
            )

    def _retranslate_dynamic(self) -> None:
        self._refresh_title()
        self._update_metrics()
        self._refresh_history_panel()
        curve = self._current_curve()
        if curve is not None:
            self.inspector.load_curve(curve)
            self.inspector.set_intervals(curve, self._selected_interval_id)
            self.canvas.set_active_interval(self._selected_interval_id)
            self.canvas.refresh_intervals(curve)
        else:
            self.inspector.clear_curve()
        self.data_panel.retranslate()
        self.canvas.retranslate()
        self._set_status(self._last_status_raw)

    def _on_theme_selected(self, theme: str) -> None:
        self._apply_theme_ui(theme, persist=True)

    def _on_style_preset_changed(self, name: str) -> None:
        self._apply_style_preset(
            name, recolor=True, mark_dirty=True, announce=True
        )

    def _apply_style_preset(
        self,
        name: str,
        *,
        recolor: bool,
        mark_dirty: bool,
        announce: bool,
    ) -> None:
        spec = PRESETS.get(name, PRESETS["自定义"])
        if recolor and spec.palette and self._curves:
            for index, curve in enumerate(self._curves):
                curve.color = spec.palette[index % len(spec.palette)]
                self.data_panel.update_curve_style(curve)
                if curve.id == self._selected_curve_id:
                    self.inspector.load_curve(curve)
            self.canvas.set_curves(self._curves)
            if self._selected_curve_id:
                self.canvas.set_selected(self._selected_curve_id)
        self.canvas.apply_preset_style(
            line_scale=spec.line_scale,
            spine_width=spec.spine_width,
            tick_length=spec.tick_length,
            grid_scale=spec.grid_scale,
        )
        if announce:
            self._set_status(
                f"排版预设已应用 · {name} · 画布与导出同步"
            )
        if mark_dirty:
            self._mark_dirty()

    def _apply_theme_ui(self, theme: str, *, persist: bool) -> None:
        theme = "light" if theme == "light" else "dark"
        self._theme = theme
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, theme)
        self.canvas.set_theme(theme)
        icon_color = plot_colors(theme)["icon"]
        for key, (icon_name, color) in self._action_icons.items():
            action = self._actions.get(key)
            if action is None:
                continue
            tint = icon_color if color == DEFAULT_ICON_COLOR else color
            action.setIcon(make_icon(icon_name, tint, 18))
        self._actions["theme_dark"].setChecked(theme == "dark")
        self._actions["theme_light"].setChecked(theme == "light")
        if persist:
            QSettings("RPlot", "RPlot").setValue("ui/theme_v2", theme)
            label = "浅色主题" if theme == "light" else "深色主题"
            self._set_status(f"已切换到{label}")

    # ------------------------------------------------------------- workspace
    def _build_workspace(self) -> None:
        self.data_panel = DataPanel()
        self.canvas = PlotCanvas()
        self.inspector = InspectorPanel()
        self.history_panel = HistoryPanel()

        top = QSplitter(Qt.Orientation.Horizontal)
        top.setObjectName("WorkspaceSplitter")
        top.setHandleWidth(1)
        top.setChildrenCollapsible(False)
        top.addWidget(self.data_panel)
        top.addWidget(self.canvas)
        top.addWidget(self.inspector)
        top.setStretchFactor(0, 0)
        top.setStretchFactor(1, 1)
        top.setStretchFactor(2, 0)
        top.setSizes([272, 900, 330])

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setObjectName("MainSplitter")
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(top)
        splitter.addWidget(self.history_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([720, 160])
        self.setCentralWidget(splitter)

    def _connect_panels(self) -> None:
        self.data_panel.importRequested.connect(self._on_import)
        self.data_panel.statusMessage.connect(self._set_status)
        self.data_panel.sourceRemoved.connect(self._on_source_removed)
        self.data_panel.curveSelected.connect(self._on_curve_selected)
        self.data_panel.curveVisibilityChanged.connect(
            self._on_curve_visibility_changed
        )
        self.inspector.statusMessage.connect(self._set_status)
        self.inspector.curveAppearanceChanged.connect(self._on_curve_appearance)
        self.inspector.curvePlotChanged.connect(self._on_curve_plot_changed)
        self.inspector.analysisRequested.connect(self._on_analysis)
        self.inspector.annotationRequested.connect(self._on_annotation_requested)
        self.inspector.editPeakAnnotationsRequested.connect(
            self._on_edit_peak_annotations
        )
        self.inspector.axisScaleChanged.connect(self._on_axis_scale)
        self.inspector.axisTitlesChanged.connect(self._on_axis_titles)
        self.inspector.axisRangeRequested.connect(self._on_axis_range)
        self.inspector.axisAutoRangeRequested.connect(self._on_axis_auto_range)
        self.canvas.viewRangeChanged.connect(
            lambda x_low, x_high, y_low, y_high: self.inspector.set_axis_range(
                (x_low, x_high), (y_low, y_high)
            )
        )
        self.inspector.axisStyleChanged.connect(self._on_axis_style)
        self.inspector.legendToggled.connect(self._on_legend_toggled)
        self.inspector.presetChanged.connect(self._on_style_preset_changed)
        self.inspector.intervalSelected.connect(self._on_interval_selected)
        self.inspector.intervalDeleteRequested.connect(
            self._on_delete_interval
        )
        self.inspector.findPeaksRequested.connect(self._on_find_peaks)
        self.inspector.filterRequested.connect(self._on_filter)
        self.inspector.smoothRequested.connect(self._on_smooth)
        self.history_panel.undoRequested.connect(self._on_undo)
        self.history_panel.redoRequested.connect(self._on_redo)
        self.history_panel.clearRequested.connect(self._on_clear_history)
        self.history_panel.historyActivated.connect(self._on_history_activated)
        self.canvas.importRequested.connect(self._on_import)
        self.canvas.fileDropped.connect(self._accept_files)
        self.canvas.intervalCreated.connect(self._on_interval_created)
        self.canvas.regionStatistics.connect(self._on_region_statistics)
        self.canvas.annotationsChanged.connect(self._on_annotations_changed)
        self.canvas.statusMessage.connect(self._set_status)

    # ------------------------------------------------------------ status bar
    def _build_status_bar(self) -> None:
        status_bar = QStatusBar(self)
        status_bar.setObjectName("StatusBar")
        status_bar.setSizeGripEnabled(False)
        self.setStatusBar(status_bar)

        dot = QLabel("●")
        dot.setObjectName("StatusDot")
        self._last_status_raw = "就绪 · 导入数据后开始"
        self._status_message = QLabel(trf(self._last_status_raw))
        self._status_message.setObjectName("StatusMessage")
        status_bar.addWidget(dot)
        status_bar.addWidget(self._status_message, 1)

        self._metric_points = QLabel("采样点 0")
        self._metric_curves = QLabel("曲线 0")
        self._metric_gpu = QLabel(self.canvas.backend_label)
        self._metric_gpu.setToolTip("视口感知 min-max 降采样已启用")
        for metric in (self._metric_points, self._metric_curves, self._metric_gpu):
            metric.setObjectName("StatusMetric")
            status_bar.addPermanentWidget(metric)

        version = QLabel(f"v{__version__}")
        version.setObjectName("StatusVersion")
        status_bar.addPermanentWidget(version)

    def _set_status(self, message: str) -> None:
        self._last_status_raw = message
        display = trf(message)
        self._status_message.setText(display)
        self._status_message.setToolTip(display)

    # ------------------------------------------------------------------ file
    def _on_import(self) -> None:
        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "导入科学数据",
            "",
            "数据文件 (*.csv *.tsv *.txt *.xlsx *.xls);;"
            "CSV / TSV (*.csv *.tsv *.txt);;"
            "Excel (*.xlsx *.xls);;"
            "所有文件 (*.*)",
        )
        if path:
            self._accept_files([path])

    def _accept_files(self, paths: list[str]) -> None:
        accepted = [
            str(Path(path))
            for path in paths
            if Path(path).suffix.lower() in SUPPORTED_SUFFIXES
        ]
        if not accepted:
            self._set_status("未识别到受支持的文件 · 请选择 CSV / TSV / Excel")
            return

        added: list[str] = []
        for path in accepted:
            if path in self._queued_paths:
                continue
            self._queued_paths.add(path)
            self._import_queue.append(path)
            self.data_panel.add_pending_file(path)
            added.append(path)

        if not added:
            self._set_status("文件已在导入队列或正在处理中")
            return
        self._set_status(f"已加入 {len(added)} 个文件 · 正在准备导入…")
        self._start_next_import()

    # ------------------------------------------------------------- importing
    def _start_next_import(self) -> None:
        if self._import_active or not self._import_queue:
            return
        if self._probe_worker is not None or self._import_worker is not None:
            QTimer.singleShot(50, self._start_next_import)
            return

        path = self._import_queue.popleft()
        self._import_active = True
        self._current_path = path
        self.data_panel.add_pending_file(path)
        self._set_status(
            f"正在分析 {Path(path).name} · 检测分隔符、表头与数值列…"
        )

        worker = ProbeWorker(path, parent=self)
        self._probe_worker = worker
        worker.succeeded.connect(self._on_probe_succeeded)
        worker.failed.connect(self._on_probe_failed)
        worker.finished.connect(lambda w=worker: self._clear_probe_worker(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_probe_succeeded(self, info: SourceInfo) -> None:
        source_path = str(info.path)
        if not self.data_panel.has_source(source_path):
            self._set_status(f"数据源已被移除 · 跳过 {info.name}")
            self._finish_cycle()
            return

        dialog = ColumnSelectionDialog(info, self)
        dialog.sheetChangeRequested.connect(
            lambda name, d=dialog: self._on_sheet_change_requested(d, name)
        )
        dialog.commentChangeRequested.connect(
            lambda prefix, d=dialog: self._on_comment_change_requested(
                d, prefix
            )
        )
        dialog.rangeChangeRequested.connect(
            lambda row, col, mode, d=dialog: self._on_range_change_requested(
                d, row, col, mode
            )
        )
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            selection = dialog.selection() if accepted else None
            selected_info = dialog.info
        finally:
            dialog.deleteLater()

        if selection is None:
            self.data_panel.remove_source_if_empty(source_path)
            self._set_status(f"已取消列选择 · {info.name}")
            self._finish_cycle()
            return

        x_column, y_columns = selection
        self._start_import(selected_info, x_column, y_columns)

    def _on_sheet_change_requested(
        self, dialog: ColumnSelectionDialog, sheet_name: str
    ) -> None:
        if self._sheet_probe_worker is not None:
            return
        if sheet_name == dialog.info.sheet_name:
            return
        dialog.set_sheet_busy(True)
        self._set_status(f"正在读取工作表 · {sheet_name} · 检测列与预览…")
        row, col, mode = dialog.range_settings()
        worker = ProbeWorker(
            str(dialog.info.path),
            sheet_name,
            dialog.info.comment_prefix,
            row,
            col,
            mode,
            self,
        )
        self._sheet_probe_worker = worker
        worker.succeeded.connect(
            lambda new_info, d=dialog, w=worker: self._on_sheet_probe_succeeded(
                d, w, new_info
            )
        )
        worker.failed.connect(
            lambda message, d=dialog, w=worker: self._on_sheet_probe_failed(
                d, w, message
            )
        )
        worker.finished.connect(lambda w=worker: self._clear_sheet_probe_worker(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_comment_change_requested(
        self, dialog: ColumnSelectionDialog, prefix: str
    ) -> None:
        if self._sheet_probe_worker is not None:
            return
        if prefix == dialog.info.comment_prefix:
            return
        dialog.set_sheet_busy(True)
        self._set_status(
            f"正在应用注释前缀 · {prefix or '不过滤'} · 重新探测列与行数…"
        )
        row, col, mode = dialog.range_settings()
        worker = ProbeWorker(
            str(dialog.info.path),
            dialog.info.sheet_name,
            prefix,
            row,
            col,
            mode,
            self,
        )
        self._sheet_probe_worker = worker
        worker.succeeded.connect(
            lambda new_info, d=dialog, w=worker: self._on_comment_probe_succeeded(
                d, w, new_info
            )
        )
        worker.failed.connect(
            lambda message, d=dialog: self._on_comment_probe_failed(
                d, message
            )
        )
        worker.finished.connect(lambda w=worker: self._clear_sheet_probe_worker(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_comment_probe_failed(
        self, dialog: ColumnSelectionDialog, message: str
    ) -> None:
        try:
            dialog.restore_comment_prefix()
            dialog.set_sheet_busy(False)
        except RuntimeError:
            return
        QMessageBox.warning(dialog, "无法应用注释前缀", message)

    def _on_range_change_requested(
        self,
        dialog: ColumnSelectionDialog,
        row: int,
        col: int,
        mode: str,
    ) -> None:
        if self._sheet_probe_worker is not None:
            return
        dialog.set_sheet_busy(True)
        self._set_status(
            f"正在应用数据范围 · 第 {row} 行 / 第 {col} 列 · 重新探测…"
        )
        worker = ProbeWorker(
            str(dialog.info.path),
            dialog.info.sheet_name,
            dialog.info.comment_prefix,
            row,
            col,
            mode,
            self,
        )
        self._sheet_probe_worker = worker
        worker.succeeded.connect(
            lambda new_info, d=dialog, w=worker: self._on_range_probe_succeeded(
                d, w, new_info
            )
        )
        worker.failed.connect(
            lambda message, d=dialog: self._on_range_probe_failed(
                d, message
            )
        )
        worker.finished.connect(lambda w=worker: self._clear_sheet_probe_worker(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_range_probe_failed(
        self, dialog: ColumnSelectionDialog, message: str
    ) -> None:
        try:
            dialog.restore_range()
            dialog.set_sheet_busy(False)
        except RuntimeError:
            return
        QMessageBox.warning(dialog, "无法应用数据范围", message)

    def _on_range_probe_succeeded(
        self, dialog: ColumnSelectionDialog, worker: ProbeWorker, info: SourceInfo
    ) -> None:
        try:
            dialog.update_source(info)
        except RuntimeError:
            return
        self._set_status(
            f"数据范围已更新 · 第 {info.start_row} 行 / 第 {info.start_col} 列 · "
            f"{info.n_rows:,} 行 · {info.n_cols} 列"
        )

    def _on_comment_probe_succeeded(
        self, dialog: ColumnSelectionDialog, worker: ProbeWorker, info: SourceInfo
    ) -> None:
        try:
            dialog.update_source(info)
        except RuntimeError:
            return
        prefix = info.comment_prefix or "不过滤"
        self._set_status(
            f"注释前缀已更新 · {prefix} · {info.n_rows:,} 行 · {info.n_cols} 列"
        )

    def _on_sheet_probe_succeeded(
        self, dialog: ColumnSelectionDialog, worker: ProbeWorker, info: SourceInfo
    ) -> None:
        try:
            dialog.update_source(info)
        except RuntimeError:
            return
        self._set_status(
            f"已切换到工作表 · {info.sheet_name} · "
            f"{info.n_rows:,} 行 · {info.n_cols} 列"
        )

    def _on_sheet_probe_failed(
        self,
        dialog: ColumnSelectionDialog,
        worker: ProbeWorker,
        message: str,
    ) -> None:
        try:
            dialog.restore_sheet_selection()
            dialog.restore_comment_prefix()
            dialog.set_sheet_busy(False)
        except RuntimeError:
            return
        QMessageBox.warning(dialog, "无法读取工作表", message)

    def _clear_sheet_probe_worker(self, worker: ProbeWorker) -> None:
        if self._sheet_probe_worker is worker:
            self._sheet_probe_worker = None

    def _on_probe_failed(self, message: str) -> None:
        if self._current_path is not None:
            self.data_panel.remove_source_if_empty(self._current_path)
        QMessageBox.warning(self, "无法分析文件", message)
        self._set_status("文件分析失败 · 请检查格式或文件编码")
        self._finish_cycle()

    def _clear_probe_worker(self, worker: ProbeWorker) -> None:
        if self._probe_worker is worker:
            self._probe_worker = None

    def _start_import(
        self, info: SourceInfo, x_column: str, y_columns: list[str]
    ) -> None:
        worker = ImportWorker(
            info,
            x_column,
            y_columns,
            color_offset=len(self._curves),
            parent=self,
        )
        dialog = ImportProgressDialog(info.name, self)
        dialog.cancelRequested.connect(worker.request_cancel)
        worker.progress.connect(dialog.set_progress)
        worker.succeeded.connect(self._on_import_succeeded)
        worker.failed.connect(self._on_import_failed)
        worker.cancelled.connect(self._on_import_cancelled)
        worker.finished.connect(lambda w=worker: self._clear_import_worker(w))
        worker.finished.connect(worker.deleteLater)

        self._import_worker = worker
        self._progress_dialog = dialog
        self._set_status(
            f"正在导入 {info.name} · {x_column} → {len(y_columns)} 条曲线…"
        )
        dialog.show()
        worker.start()

    def _on_import_succeeded(self, result: ImportResult) -> None:
        self._close_progress()
        if self._current_path is not None and not self.data_panel.has_source(
            self._current_path
        ):
            self._set_status("数据源已被移除 · 导入结果已丢弃")
            self._finish_cycle()
            return

        self._integrate_result(result)
        self._finish_cycle()

    def _integrate_result(self, result: ImportResult) -> None:
        """Merge an import into the session and refresh all UI summaries."""
        first_dataset = not self._curves
        existing = {curve.id: curve for curve in self._curves}
        for curve in result.curves:
            previous = existing.get(curve.id)
            if previous is not None:
                curve.color = previous.color

        new_ids = {curve.id for curve in result.curves}
        self._curves = [
            curve for curve in self._curves if curve.id not in new_ids
        ]
        self._curves.extend(result.curves)
        self._curve_by_id = {curve.id: curve for curve in self._curves}
        preset = PRESETS.get(
            self.inspector.current_preset(), PRESETS["自定义"]
        )
        if preset.palette:
            for index, curve in enumerate(self._curves):
                curve.color = preset.palette[index % len(preset.palette)]

        self.data_panel.finalize_source(result.summary, result.curves)
        if first_dataset and result.curves:
            y_columns = result.summary.y_columns
            y_title = y_columns[0] if len(y_columns) == 1 else "Y"
            self.canvas.set_axis_titles(result.summary.x_column, y_title)
            self.inspector.set_axis_titles(result.summary.x_column, y_title)
        self._update_metrics()

        message = self._summary_text(result.summary)
        self._set_status(message)
        if result.summary.warnings:
            self._status_message.setToolTip(
                message + "\n\n" + "\n".join(result.summary.warnings)
            )
        self._mark_dirty()

    def _on_import_failed(self, message: str) -> None:
        self._close_progress()
        if self._current_path is not None:
            self.data_panel.remove_source_if_empty(self._current_path)
        QMessageBox.critical(self, "导入失败", message)
        self._set_status("导入失败 · 请查看错误提示")
        self._finish_cycle()

    def _on_import_cancelled(self) -> None:
        self._close_progress()
        name = ""
        if self._current_path is not None:
            name = Path(self._current_path).name
            self.data_panel.remove_source_if_empty(self._current_path)
        self._set_status(f"已取消导入 · {name}".rstrip(" ·"))
        self._finish_cycle()

    def _clear_import_worker(self, worker: ImportWorker) -> None:
        if self._import_worker is worker:
            self._import_worker = None
        if not self._import_active and self._import_queue:
            QTimer.singleShot(0, self._start_next_import)

    def _close_progress(self) -> None:
        dialog = self._progress_dialog
        self._progress_dialog = None
        if dialog is not None:
            dialog.finish()
            dialog.deleteLater()

    def _finish_cycle(self) -> None:
        if self._current_path is not None:
            self._queued_paths.discard(self._current_path)
        self._current_path = None
        self._import_active = False
        if self._import_queue:
            QTimer.singleShot(0, self._start_next_import)

    @staticmethod
    def _summary_text(summary: ImportSummary) -> str:
        parts = [
            f"导入完成 · {summary.source.name}",
            f"{summary.n_rows:,} 行 × {summary.source.n_cols} 列",
            f"{len(summary.y_columns)} 条曲线",
        ]
        if summary.x_min is not None and summary.x_max is not None:
            parts.append(f"X {summary.x_min:.6g}–{summary.x_max:.6g}")
        if summary.from_cache:
            parts.append("缓存命中")
        parts.append(f"{summary.elapsed_s:.2f} s")
        parts.append(f"{summary.memory_mb:.1f} MB")
        if summary.n_skipped:
            parts.append(f"跳过 {summary.n_skipped:,} 行")
        if summary.warnings:
            parts.append(f"{len(summary.warnings)} 个 Y 列无有效数据")
        return " · ".join(parts)

    def _on_source_removed(self, path: str) -> None:
        source_path = str(Path(path))
        if self._current_path == source_path and self._import_worker is not None:
            self._import_worker.request_cancel()
        elif source_path in self._queued_paths:
            self._import_queue = deque(
                queued for queued in self._import_queue if queued != source_path
            )
            self._queued_paths.discard(source_path)

        self._curves = [
            curve for curve in self._curves if curve.source_path != source_path
        ]
        self._curve_by_id = {curve.id: curve for curve in self._curves}
        self._update_metrics()
        self._set_status(f"已移除数据源及其曲线 · {Path(path).name}")
        self._mark_dirty()

    def _on_curve_selected(self, curve_id: str) -> None:
        curve = self._curve_by_id.get(curve_id)
        if curve is None:
            return
        self._selected_curve_id = curve_id
        if self._selected_interval_id is not None and not any(
            interval.id == self._selected_interval_id
            for interval in curve.intervals
        ):
            self._selected_interval_id = None
        self.inspector.load_curve(curve)
        self.inspector.set_intervals(curve, self._selected_interval_id)
        self._refresh_history_panel()
        self.canvas.set_selected(curve_id)
        self.canvas.set_active_interval(self._selected_interval_id)
        self.canvas.refresh_intervals(curve)
        self._update_processing_actions()
        x_range = curve.x_range
        range_text = ""
        if x_range is not None:
            range_text = f" · X {x_range[0]:.6g}–{x_range[1]:.6g}"
        self._set_status(
            f"已选择曲线 · {curve.name} · {curve.n_points:,} 点"
            f"{range_text} · 原始数据只读"
        )

    def _on_curve_visibility_changed(
        self, curve_id: str, visible: bool
    ) -> None:
        curve = self._curve_by_id.get(curve_id)
        if curve is None or curve.visible == visible:
            return
        curve.visible = visible
        self.canvas.set_curves(self._curves)
        self.data_panel.set_curve_visible(curve_id, visible)
        self._update_export_action()
        self._set_status(
            f"曲线已{'显示' if visible else '隐藏'} · {curve.name} · "
            f"图例与导出同步"
        )
        self._mark_dirty()

    def _on_curve_appearance(
        self, curve_id: str, color: str, line_style: str, line_width: float
    ) -> None:
        curve = self._curve_by_id.get(curve_id)
        if curve is None:
            return
        curve.color = color
        curve.line_style = line_style
        curve.line_width = line_width
        self.canvas.apply_curve_style(curve)
        self.data_panel.update_curve_style(curve)
        self._set_status(
            f"曲线样式已更新 · {curve.name} · {color.upper()} · "
            f"{line_width:.1f} pt"
        )
        self._mark_dirty()

    def _on_curve_plot_changed(
        self,
        curve_id: str,
        plot_kind: str,
        mode: str,
        y_axis: str,
        fill: bool,
        marker_size: float,
        histogram_bins: int = 0,
        error_pct: float = 0.0,
    ) -> None:
        curve = self._curve_by_id.get(curve_id)
        if curve is None:
            return
        curve.plot_kind = plot_kind
        curve.mode = mode
        curve.y_axis = y_axis
        curve.fill = bool(fill)
        curve.marker_size = max(1.0, float(marker_size))
        curve.histogram_bins = max(0, int(histogram_bins))
        curve.error_pct = max(0.0, float(error_pct))
        self.canvas.set_curves(self._curves)
        self._set_status(
            f"绘制方式已更新 · {curve.name} · {plot_kind} · {mode} · "
            f"{curve.y_axis_label}"
        )
        self._mark_dirty()

    def _on_axis_scale(self, x_log: bool, y_log: bool) -> None:
        self.canvas.set_log_axes(x_log, y_log)
        self._mark_dirty()

    def _on_axis_titles(self, x_title: str, y_title: str) -> None:
        self.canvas.set_axis_titles(x_title, y_title)
        self._mark_dirty()

    def _on_axis_range(
        self, x_low: float, x_high: float, y_low: float, y_high: float
    ) -> None:
        state = self.canvas.export_state()
        if state.get("x_log") and (x_low <= 0 or x_high <= 0):
            self._set_status("X 轴为对数刻度 · 显示区间必须为正值")
            return
        if state.get("y_log") and (y_low <= 0 or y_high <= 0):
            self._set_status("Y 轴为对数刻度 · 显示区间必须为正值")
            return
        self.canvas.set_view_range((x_low, x_high), (y_low, y_high))
        self._set_status(
            f"显示区间已更新 · X {x_low:.6g}–{x_high:.6g} · "
            f"Y {y_low:.6g}–{y_high:.6g}"
        )
        self._mark_dirty()

    def _on_axis_auto_range(self) -> None:
        self.canvas.reset_view()
        self._set_status("已恢复自动显示范围")
        self._mark_dirty()

    def _on_axis_style(
        self, grid: bool, minor: bool, direction: str, density: str
    ) -> None:
        self.canvas.set_axis_style(grid, minor, direction, density)
        self._mark_dirty()

    def _on_legend_toggled(self, visible: bool) -> None:
        self.canvas.set_legend_visible(visible)
        self._mark_dirty()

    # ------------------------------------------------------- interval editing
    def _current_curve(self) -> Curve | None:
        if self._selected_curve_id is None:
            return None
        return self._curve_by_id.get(self._selected_curve_id)

    def _selected_interval(self):
        curve = self._current_curve()
        if curve is None or self._selected_interval_id is None:
            return curve, None
        for interval in curve.intervals:
            if interval.id == self._selected_interval_id:
                return curve, interval
        return curve, None

    def _on_interval_created(self, x_start: float, x_end: float) -> None:
        curve = self._current_curve()
        if curve is None:
            self._set_status("请先选择一条曲线 · 再拖拽创建区间")
            return
        low, high = sorted((float(x_start), float(x_end)))
        if not (math.isfinite(low) and math.isfinite(high)) or high <= low:
            return
        self._push_undo(curve)
        interval = Interval(
            id=f"iv-{uuid4().hex[:8]}",
            x_start=low,
            x_end=high,
        )
        curve.intervals.append(interval)
        self._selected_interval_id = interval.id
        self._refresh_processing_ui(curve)
        self._set_status(
            f"已创建区间 {len(curve.intervals)} · {curve.name} · "
            f"X {low:.6g}–{high:.6g} · 仅显示最新选择框"
        )
        self._mark_dirty()

    def _on_interval_selected(self, interval_id: str) -> None:
        curve = self._current_curve()
        if curve is None:
            return
        interval = next(
            (item for item in curve.intervals if item.id == interval_id),
            None,
        )
        if interval is None:
            return
        self._selected_interval_id = interval.id
        self._refresh_processing_ui(curve)
        low, high = interval.bounds
        self._set_status(
            f"已选择区间 · {curve.name} · X {low:.6g}–{high:.6g} · "
            f"{len(interval.operation_history)} 步操作"
        )

    def _refresh_processing_ui(self, curve: Curve) -> None:
        self.inspector.set_intervals(curve, self._selected_interval_id)
        self._refresh_history_panel()
        self.canvas.set_active_interval(self._selected_interval_id)
        self.canvas.refresh_intervals(curve)
        self._update_processing_actions()

    def _refresh_history_panel(self) -> None:
        self.history_panel.set_curves(self._curves)

    def _on_history_activated(self, curve_id: str, interval_id: str) -> None:
        curve = self._curve_by_id.get(curve_id)
        if curve is None:
            self._set_status("该操作的曲线已不存在")
            return
        self._selected_interval_id = None
        if interval_id and any(
            item.id == interval_id for item in curve.intervals
        ):
            self._selected_interval_id = interval_id
        self.data_panel.select_curve(curve.id)
        self._selected_curve_id = curve.id
        self.inspector.load_curve(curve)
        self._refresh_processing_ui(curve)
        if interval_id:
            interval = next(
                (
                    item
                    for item in curve.intervals
                    if item.id == interval_id
                ),
                None,
            )
            if interval is not None:
                low, high = interval.bounds
                self._set_status(
                    f"已定位到区间操作 · {curve.name} · "
                    f"X {low:.6g}–{high:.6g}"
                )
                return
        self._set_status(f"已定位到整曲线操作 · {curve.name}")

    def _update_processing_actions(self) -> None:
        curve = self._current_curve()
        undo_stack = self._undo_stacks.get(curve.id, []) if curve else []
        redo_stack = self._redo_stacks.get(curve.id, []) if curve else []
        _curve, interval = self._selected_interval()
        has_history = any(
            item.operation_history
            for candidate in self._curves
            for item in candidate.intervals
        )
        busy = self._processing_worker is not None
        self._actions["undo"].setEnabled(
            bool(undo_stack or self._derived_undo) and not busy
        )
        self._actions["redo"].setEnabled(
            bool(redo_stack or self._derived_redo) and not busy
        )
        self._actions["delete_interval"].setEnabled(
            interval is not None and not busy
        )
        self._actions["delete_derived"].setEnabled(
            curve is not None and curve.is_derived and not busy
        )
        for key in ("find_peaks", "filter", "smooth"):
            self._actions[key].setEnabled(curve is not None and not busy)
        for key in (
            "linear_fit",
            "poly_fit",
            "fft",
            "integral",
            "derivative",
            "baseline",
            "describe",
            "correlation",
            "peak_fit",
        ):
            self._actions[key].setEnabled(curve is not None and not busy)
        self.history_panel.set_state(
            bool(undo_stack or self._derived_undo) and not busy,
            bool(redo_stack or self._derived_redo) and not busy,
            has_history,
        )

    def _update_export_action(self) -> None:
        has_visible = any(
            curve.visible and curve.n_points > 0 for curve in self._curves
        )
        busy = self._export_worker is not None or self._preview_worker is not None
        self._actions["export"].setEnabled(has_visible and not busy)

    def _push_undo(self, curve: Curve) -> None:
        stack = self._undo_stacks.setdefault(curve.id, [])
        stack.append(self._snapshot_intervals(curve))
        if len(stack) > 40:
            stack.pop(0)
        self._redo_stacks[curve.id] = []

    @staticmethod
    def _snapshot_intervals(curve: Curve) -> list[Interval]:
        """Copy interval metadata while sharing the immutable result arrays."""
        return [
            Interval(
                id=interval.id,
                x_start=interval.x_start,
                x_end=interval.x_end,
                processed_data=interval.processed_data,
                markers=interval.markers,
                operation_history=[
                    dict(record) for record in interval.operation_history
                ],
            )
            for interval in curve.intervals
        ]

    def _drop_stale_interval_selection(self, curve: Curve) -> None:
        if self._selected_interval_id is None:
            return
        if not any(
            interval.id == self._selected_interval_id
            for interval in curve.intervals
        ):
            self._selected_interval_id = None

    def _on_undo(self) -> None:
        curve = self._current_curve()
        if self._derived_undo and (curve is None or curve.is_derived):
            if self._undo_derived():
                return
        if curve is None:
            return
        stack = self._undo_stacks.get(curve.id, [])
        if not stack:
            self._set_status("当前曲线没有可撤销的区间操作")
            return
        self._redo_stacks.setdefault(curve.id, []).append(
            self._snapshot_intervals(curve)
        )
        curve.intervals = stack.pop()
        self._drop_stale_interval_selection(curve)
        self._refresh_processing_ui(curve)
        self._set_status(
            f"已撤销 · {curve.name} · 剩余 {len(stack)} 步可撤销"
        )
        self._mark_dirty()

    def _on_redo(self) -> None:
        curve = self._current_curve()
        if self._derived_redo:
            action, target, base_id = self._derived_redo[-1]
            if curve is None or curve.id in {target.id, base_id}:
                if self._redo_derived():
                    return
        if curve is None:
            return
        stack = self._redo_stacks.get(curve.id, [])
        if not stack:
            self._set_status("当前曲线没有可重做的区间操作")
            return
        self._undo_stacks.setdefault(curve.id, []).append(
            self._snapshot_intervals(curve)
        )
        curve.intervals = stack.pop()
        self._drop_stale_interval_selection(curve)
        self._refresh_processing_ui(curve)
        self._set_status(
            f"已重做 · {curve.name} · 剩余 {len(stack)} 步可重做"
        )
        self._mark_dirty()

    def _on_delete_interval(self, interval_id: str | None = None) -> None:
        curve, selected = self._selected_interval()
        if curve is None:
            self._set_status("请先选择一条曲线 · 再删除区间")
            return
        target_id = interval_id or self._selected_interval_id
        if not target_id:
            self._set_status("请先选择一个区间 · 再删除")
            return
        target = next(
            (item for item in curve.intervals if item.id == target_id),
            None,
        )
        if target is None:
            return
        self._push_undo(curve)
        curve.intervals = [
            item for item in curve.intervals if item.id != target_id
        ]
        if self._selected_interval_id == target_id:
            self._selected_interval_id = None
        self._refresh_processing_ui(curve)
        low, high = target.bounds
        self._set_status(
            f"已删除区间 · {curve.name} · X {low:.6g}–{high:.6g}"
        )
        self._mark_dirty()

    def _on_delete_derived(self) -> None:
        curve = self._current_curve()
        if curve is None or not curve.is_derived:
            self._set_status("请先选择一条派生曲线 · 再删除")
            return
        self._derived_undo.append(
            ("create", curve, curve.source_curve_id)
        )
        self._derived_redo.clear()
        self._remove_derived_tree(curve.id)
        self._set_status(
            f"已删除派生曲线 · {curve.name} · 原始数据未受影响"
        )
        self._mark_dirty()

    def _remove_derived_tree(self, curve_id: str) -> None:
        remove_ids = {curve_id}
        changed = True
        while changed:
            changed = False
            for curve in self._curves:
                if (
                    curve.is_derived
                    and curve.source_curve_id in remove_ids
                    and curve.id not in remove_ids
                ):
                    remove_ids.add(curve.id)
                    changed = True
        for remove_id in remove_ids:
            self._curve_by_id.pop(remove_id, None)
            self._undo_stacks.pop(remove_id, None)
            self._redo_stacks.pop(remove_id, None)
            self.data_panel.remove_derived_curve(remove_id)
        self._curves = [
            curve for curve in self._curves if curve.id not in remove_ids
        ]
        if self._selected_curve_id in remove_ids:
            self._selected_curve_id = None
            self._selected_interval_id = None
            self.inspector.clear_curve()
            self._refresh_history_panel()
            self.canvas.set_selected(None)
        self._update_metrics()

    def _undo_derived(self) -> bool:
        if not self._derived_undo:
            return False
        action, curve, base_id = self._derived_undo[-1]
        if curve.id not in self._curve_by_id:
            self._derived_undo.pop()
            return self._undo_derived()
        self._derived_undo.pop()
        self._derived_redo.append((action, curve, base_id))
        self._remove_derived_tree(curve.id)
        if base_id and base_id in self._curve_by_id:
            self.data_panel.select_curve(base_id)
        self._set_status(
            f"已撤销派生曲线 · {curve.name} · 原始数据未修改"
        )
        self._mark_dirty()
        return True

    def _redo_derived(self) -> bool:
        if not self._derived_redo:
            return False
        action, curve, base_id = self._derived_redo[-1]
        if curve.id in self._curve_by_id:
            self._derived_redo.pop()
            return self._redo_derived()
        self._derived_redo.pop()
        self._curves.append(curve)
        self._curve_by_id[curve.id] = curve
        self.data_panel.add_derived_curve(curve)
        self._derived_undo.append((action, curve, base_id))
        self._update_metrics()
        self.data_panel.select_curve(curve.id)
        self._set_status(f"已重做派生曲线 · {curve.name}")
        self._mark_dirty()
        return True

    def _on_clear_history(self) -> None:
        targets = [
            curve
            for curve in self._curves
            if any(item.operation_history for item in curve.intervals)
        ]
        if not targets:
            self._set_status("当前没有可清空的操作记录")
            return
        for curve in targets:
            self._push_undo(curve)
            for interval in curve.intervals:
                interval.operation_history.clear()
        current = self._current_curve()
        if current is not None:
            self._refresh_processing_ui(current)
        else:
            self._refresh_history_panel()
            self._update_processing_actions()
        self._set_status(
            f"已清空全部区间操作记录 · {len(targets)} 条曲线 · 派生曲线保留"
        )
        self._mark_dirty()

    # ---------------------------------------------------- interval processing
    def _on_find_peaks(self) -> None:
        self._open_processing("peaks")

    def _on_filter(self) -> None:
        self._open_processing("filter")

    def _on_smooth(self) -> None:
        self._open_processing("smooth")

    @staticmethod
    def _readonly_pair(pair):
        """Freeze operation results before they enter the interval history."""
        if pair is None:
            return None
        xs, ys = pair
        xs.flags.writeable = False
        ys.flags.writeable = False
        return xs, ys

    @staticmethod
    def _interval_samples(
        curve: Curve, interval: Interval
    ) -> tuple:
        if interval.processed_data is not None:
            xs, ys = interval.processed_data
        else:
            low, high = interval.bounds
            mask = (curve.x >= low) & (curve.x <= high)
            xs = curve.x[mask]
            ys = curve.y[mask]
        if xs.size < operations.MIN_SAMPLES:
            raise OperationError(
                f"区间内只有 {xs.size} 个采样点，"
                f"至少需要 {operations.MIN_SAMPLES} 个"
            )
        return xs, ys

    def _open_processing(self, kind: str) -> None:
        curve, interval = self._selected_interval()
        if curve is None:
            self._set_status("请先选择一条曲线 · 再执行处理")
            return
        whole_curve = interval is None
        try:
            if whole_curve:
                xs = curve.x
                ys = curve.y
                if xs.size < operations.MIN_SAMPLES:
                    raise OperationError(
                        f"曲线只有 {xs.size} 个采样点，至少需要 "
                        f"{operations.MIN_SAMPLES} 个"
                    )
            else:
                xs, ys = self._interval_samples(curve, interval)
            step = operations.sample_step(xs)
        except OperationError as exc:
            QMessageBox.warning(self, "无法处理", str(exc))
            self._set_status(f"无法处理 · {exc}")
            return

        if whole_curve:
            interval_text = f"整条曲线 · {xs.size:,} 点"
        else:
            low, high = interval.bounds
            interval_text = f"X {low:.6g} – {high:.6g}"
        dialog = ProcessingDialog(
            kind,
            curve.name,
            interval_text,
            int(xs.size),
            step,
            self,
            whole_curve=whole_curve,
        )
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            params = dialog.params() if accepted else None
        finally:
            dialog.deleteLater()
        if params is None:
            return
        if whole_curve:
            self._apply_whole_operation(kind, params, curve, xs, ys)
        else:
            self._apply_operation(kind, params, curve, interval, xs, ys)

    def _apply_operation(
        self,
        kind: str,
        params: dict,
        curve: Curve,
        interval: Interval,
        xs,
        ys,
    ) -> None:
        if self._processing_worker is not None:
            self._set_status("已有区间处理任务正在运行 · 请稍候")
            return

        def job():
            if kind == "peaks":
                return operations.find_peaks(xs, ys, **params)
            if kind == "filter":
                return operations.filter_signal(xs, ys, **params)
            return operations.smooth_signal(xs, ys, **params)

        context = {
            "kind": kind,
            "params": params,
            "curve_id": curve.id,
            "interval_id": interval.id,
            "input_y": np.asarray(ys, dtype=np.float64),
        }
        worker = ProcessingWorker(job, self)
        worker.succeeded.connect(
            lambda result, ctx=context: self._on_processing_done(ctx, result)
        )
        worker.failed.connect(self._on_processing_failed)
        worker.finished.connect(
            lambda w=worker: self._clear_processing_worker(w)
        )
        worker.finished.connect(worker.deleteLater)
        self._processing_worker = worker
        self._set_processing_busy(True)
        label = {"peaks": "寻峰", "filter": "滤波", "smooth": "平滑"}.get(
            kind, "区间处理"
        )
        self._set_status(
            f"正在{label} · {curve.name} · 后台计算中，窗口仍可交互…"
        )
        worker.start()

    def _apply_whole_operation(
        self,
        kind: str,
        params: dict,
        curve: Curve,
        xs,
        ys,
    ) -> None:
        """Process the full curve and add the result as a derived curve."""
        if self._processing_worker is not None:
            self._set_status("已有处理任务正在运行 · 请稍候")
            return

        def job():
            if kind == "peaks":
                return operations.find_peaks(xs, ys, **params)
            if kind == "filter":
                return operations.filter_signal(xs, ys, **params)
            return operations.smooth_signal(xs, ys, **params)

        context = {
            "kind": kind,
            "params": params,
            "curve_id": curve.id,
            "interval_id": None,
        }
        worker = ProcessingWorker(job, self)
        worker.succeeded.connect(
            lambda result, ctx=context: self._on_processing_done(ctx, result)
        )
        worker.failed.connect(self._on_processing_failed)
        worker.finished.connect(
            lambda w=worker: self._clear_processing_worker(w)
        )
        worker.finished.connect(worker.deleteLater)
        self._processing_worker = worker
        self._set_processing_busy(True)
        label = {"peaks": "寻峰", "filter": "滤波", "smooth": "平滑"}.get(
            kind, "处理"
        )
        self._set_status(
            f"正在{label}整条曲线 · {curve.name} · 后台计算中…"
        )
        worker.start()

    def _set_processing_busy(self, busy: bool) -> None:
        self.inspector.set_processing_enabled(not busy)
        if busy:
            for key in (
                "find_peaks",
                "filter",
                "smooth",
                "undo",
                "redo",
                "delete_interval",
            ):
                self._actions[key].setEnabled(False)
            return
        self._update_processing_actions()

    def _clear_processing_worker(self, worker) -> None:
        if self._processing_worker is worker:
            self._processing_worker = None
            self._update_processing_actions()

    def _on_processing_done(self, context: dict, result) -> None:
        kind = context["kind"]
        params = context["params"]
        curve = self._curve_by_id.get(context["curve_id"])
        if curve is None:
            self._set_processing_busy(False)
            self._set_status("处理结果已丢弃 · 目标曲线已被移除")
            return
        if context.get("interval_id") is None:
            self._on_whole_processing_done(kind, params, curve, result)
            return
        interval = next(
            (
                item
                for item in curve.intervals
                if item.id == context["interval_id"]
            ),
            None,
        )
        if interval is None:
            self._set_processing_busy(False)
            self._set_status("处理结果已丢弃 · 目标区间已被移除")
            return

        if kind == "peaks":
            label = "寻峰"
            markers = self._readonly_pair((result.x, result.y))
            processed = None
            params_text = self._format_peak_params(params)
            summary = f"检测到 {result.count} 个峰"
            if result.count:
                strongest = int(result.y.argmax())
                summary += f" · 最高 X {result.x[strongest]:.6g}"
        elif kind == "filter":
            label = "滤波"
            markers = None
            processed = self._readonly_pair((result.x, result.y))
            params_text = self._format_filter_params(params)
            summary = self._effect_summary(
                params_text, context.get("input_y"), result.y
            )
        else:
            label = "平滑"
            markers = None
            processed = self._readonly_pair((result.x, result.y))
            params_text = self._format_smooth_params(params)
            summary = self._effect_summary(
                params_text, context.get("input_y"), result.y
            )

        self._push_undo(curve)
        if kind == "peaks":
            interval.markers = markers
        else:
            interval.processed_data = processed
            interval.markers = None
        interval.operation_history.append(
            {
                "label": label,
                "params": params_text,
                "summary": summary,
                "time": datetime.now().strftime("%H:%M:%S"),
            }
        )
        if self._selected_curve_id == curve.id:
            self._refresh_processing_ui(curve)
        else:
            self.canvas.set_active_interval(self._selected_interval_id)
            self.canvas.refresh_intervals(curve)
        low, high = interval.bounds
        derived = self._add_derived_curve(
            curve,
            result.x,
            result.y,
            label=f"{label} · X {low:.4g}–{high:.4g}",
            operation=kind,
            params=params,
            mode="scatter" if kind == "peaks" else "line",
            summary=summary,
            source_range=(float(low), float(high)),
            select=False,
        )
        if kind == "peaks" and result.count:
            self._annotate_peaks(curve, result.x, result.y)
        self._set_processing_busy(False)
        self._set_status(
            f"{label}完成 · {curve.name} · {summary} · "
            f"区间结果已加入派生曲线（{derived.name}）"
        )
        self._mark_dirty()

    def _on_whole_processing_done(
        self, kind: str, params: dict, curve: Curve, result
    ) -> None:
        label = {"peaks": "寻峰", "filter": "滤波", "smooth": "平滑"}.get(
            kind, "处理"
        )
        if kind == "peaks":
            if result.count == 0:
                self._set_processing_busy(False)
                self._set_status(
                    f"寻峰完成 · {curve.name} · 未检测到符合条件的峰"
                )
                return
            x = np.asarray(result.x, dtype=np.float64)
            y = np.asarray(result.y, dtype=np.float64)
            mode = "scatter"
            summary = f"检测到 {result.count} 个峰"
        else:
            x = np.asarray(result.x, dtype=np.float64)
            y = np.asarray(result.y, dtype=np.float64)
            mode = "line"
            summary = (
                self._effect_summary(
                    self._format_filter_params(params), curve.y, y
                )
                if kind == "filter"
                else self._effect_summary(
                    self._format_smooth_params(params), curve.y, y
                )
            )
        x.flags.writeable = False
        y.flags.writeable = False
        derived = self._add_derived_curve(
            curve,
            x,
            y,
            label=label,
            operation=kind,
            params=params,
            mode=mode,
            summary=summary,
        )
        if kind == "peaks":
            self._annotate_peaks(curve, x, y)
        self._set_processing_busy(False)
        self._set_status(
            f"{label}完成 · 已生成派生曲线 · {derived.name} · "
            f"{derived.n_points:,} 点 · 原始数据未修改"
        )
        self._mark_dirty()

    def _add_derived_curve(
        self,
        base: Curve,
        x,
        y,
        *,
        label: str,
        operation: str,
        params: dict | None = None,
        mode: str = "line",
        plot_kind: str = "curve",
        summary: str = "",
        source_range: tuple[float, float] | None = None,
        select: bool = True,
    ) -> Curve:
        preset = PRESETS.get(
            self.inspector.current_preset(), PRESETS["自定义"]
        )
        if preset.palette:
            color = preset.palette[len(self._curves) % len(preset.palette)]
        else:
            color = curve_color(len(self._curves))
        derived = Curve(
            id=f"derived-{uuid4().hex[:10]}",
            name=f"{base.name} · {label}",
            x=np.asarray(x, dtype=np.float64),
            y=np.asarray(y, dtype=np.float64),
            color=color,
            source_path=base.source_path,
            x_column=base.x_column,
            y_column=f"{base.y_column or 'Y'} · {label}",
            sheet_name=base.sheet_name,
            comment_prefix=base.comment_prefix,
            start_row=base.start_row,
            start_col=base.start_col,
            header_mode=base.header_mode,
            line_width=base.line_width,
            line_style=base.line_style,
            mode=mode,
            plot_kind=plot_kind,
            derived=True,
            source_curve_id=base.id,
            source_range=source_range,
            operation=operation,
            operation_params=dict(params or {}),
            operation_summary=summary,
            operation_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        self._curves.append(derived)
        self._curve_by_id[derived.id] = derived
        self.data_panel.add_derived_curve(derived)
        self._derived_undo.append(("create", derived, base.id))
        self._derived_redo.clear()
        self._update_metrics()
        if select:
            self.data_panel.select_curve(derived.id)
        if summary:
            self._set_status(f"{label} · {summary}")
        return derived

    def _on_processing_failed(self, message: str) -> None:
        self._set_processing_busy(False)
        QMessageBox.warning(self, "无法处理区间", message)
        self._set_status(f"处理失败 · {message}")

    @staticmethod
    def _effect_summary(base: str, input_y, output_y) -> str:
        """Append an RMS-difference hint so filtering visibly proves it ran."""
        try:
            before = np.asarray(input_y, dtype=np.float64)
            after = np.asarray(output_y, dtype=np.float64)
            if before.shape != after.shape or before.size == 0:
                return base
            finite = np.isfinite(before) & np.isfinite(after)
            if not np.any(finite):
                return base
            delta = float(
                np.sqrt(np.mean((after[finite] - before[finite]) ** 2))
            )
            scale = float(np.max(np.abs(before[finite]))) or 1.0
            text = f"{base} · RMS Δ {delta:.4g}"
            if delta <= max(1e-12, scale * 1e-6):
                text += (
                    " · 差异极小"
                    if current_language() == "zh"
                    else " · difference is negligible"
                )
            return text
        except (TypeError, ValueError):
            return base

    @staticmethod
    def _format_peak_params(params: dict) -> str:
        zh = current_language() == "zh"
        parts: list[str] = []
        if params.get("height") is not None:
            parts.append(
                f"高度≥{float(params['height']):.4g}"
                if zh
                else f"height ≥ {float(params['height']):.4g}"
            )
        if params.get("prominence") is not None:
            parts.append(
                f"突出度≥{float(params['prominence']):.4g}"
                if zh
                else f"prominence ≥ {float(params['prominence']):.4g}"
            )
        if params.get("distance") is not None:
            parts.append(
                f"间距≥{int(params['distance'])}点"
                if zh
                else f"distance ≥ {int(params['distance'])} pts"
            )
        if params.get("width") is not None:
            parts.append(
                f"峰宽≥{float(params['width']):.4g}点"
                if zh
                else f"width ≥ {float(params['width']):.4g} pts"
            )
        if parts:
            return " · ".join(parts)
        return "无限制" if zh else "no constraints"

    @staticmethod
    def _format_filter_params(params: dict) -> str:
        zh = current_language() == "zh"
        kind = str(params.get("kind", "butter"))
        label = operations.FILTER_LABELS.get(kind, kind)
        parts = [
            label,
            f"截止 {float(params['cutoff']):.6g}"
            if zh
            else f"cutoff {float(params['cutoff']):.6g}",
            f"{int(params['order'])} 阶"
            if zh
            else f"order {int(params['order'])}",
        ]
        if kind == "cheby1":
            parts.append(
                f"波纹 {float(params['ripple']):.4g} dB"
                if zh
                else f"ripple {float(params['ripple']):.4g} dB"
            )
        elif kind == "cheby2":
            parts.append(
                f"衰减 {float(params['ripple']):.4g} dB"
                if zh
                else f"attenuation {float(params['ripple']):.4g} dB"
            )
        return " · ".join(parts)

    @staticmethod
    def _format_smooth_params(params: dict) -> str:
        zh = current_language() == "zh"
        if params.get("method") == "moving":
            return (
                f"移动平均 · 窗口 {int(params['window'])} 点"
                if zh
                else f"Moving average · window {int(params['window'])} points"
            )
        if zh:
            return (
                f"Savitzky–Golay · 窗口 {int(params['window'])} 点 · "
                f"{int(params['polyorder'])} 阶"
            )
        return (
            f"Savitzky–Golay · window {int(params['window'])} points · "
            f"order {int(params['polyorder'])}"
        )

    # --------------------------------------------------------------- analysis
    def _on_analysis(self, kind: str) -> None:
        curve = self._current_curve()
        if curve is None:
            self._set_status("请先选择一条曲线 · 再执行分析")
            return
        if kind == "correlation":
            self._show_correlation()
            return
        if kind == "describe":
            try:
                stats = analysis.describe(curve.x, curve.y)
            except ValueError as exc:
                QMessageBox.warning(self, "无法统计", str(exc))
                self._set_status(f"统计失败 · {exc}")
                return
            QMessageBox.information(
                self, "描述统计", stats.as_text(curve.name)
            )
            self._set_status(
                f"统计完成 · {curve.name} · 均值 {stats.mean:.6g} · "
                f"标准差 {stats.std:.6g}"
            )
            return

        params: dict = {}
        if kind == "poly_fit":
            degree, accepted = QInputDialog.getInt(
                self, "多项式拟合", "阶数", 2, 1, 15, 1
            )
            if not accepted:
                return
            params["degree"] = int(degree)
        elif kind == "baseline":
            choice, accepted = QInputDialog.getItem(
                self,
                "基线校正",
                "基线类型",
                ["多项式（3 阶）", "线性", "常量偏移"],
                0,
                False,
            )
            if not accepted:
                return
            if choice.startswith("线性"):
                params = {"method": "linear"}
            elif choice.startswith("常量"):
                params = {"method": "offset"}
            else:
                params = {"method": "poly", "degree": 3}
        elif kind == "peak_fit":
            choice, accepted = QInputDialog.getItem(
                self,
                "峰拟合",
                "峰型",
                ["Gaussian", "Lorentzian"],
                0,
                False,
            )
            if not accepted:
                return
            params = {"kind": choice.lower()}

        try:
            result = derive_from_arrays(
                curve.x, curve.y, kind, params
            )
        except ValueError as exc:
            QMessageBox.warning(self, "无法分析", str(exc))
            self._set_status(f"分析失败 · {exc}")
            return

        if result.operation == "peaks" and result.x.size == 0:
            self._set_status(f"{curve.name} · 未检测到符合条件的峰")
            return
        derived = self._add_derived_curve(
            curve,
            result.x,
            result.y,
            label=result.label,
            operation=result.operation,
            params=params,
            mode=result.mode,
            plot_kind=result.plot_kind,
            summary=result.summary,
        )
        self._set_status(
            f"{result.label}完成 · {derived.name} · {result.summary}"
        )
        self._mark_dirty()

    def _show_correlation(self) -> None:
        curves = [
            curve
            for curve in self._curves
            if curve.visible and curve.n_points > 1
        ]
        if len(curves) < 2:
            self._set_status("相关性分析需要至少两条可见曲线")
            QMessageBox.information(
                self, "无法计算相关性", "请至少显示两条曲线后再计算 Pearson 相关系数。"
            )
            return
        first, second = curves[0], curves[1]
        try:
            value, samples = analysis.pearson_correlation(
                first.x, first.y, second.x, second.y
            )
        except ValueError as exc:
            QMessageBox.warning(self, "无法计算相关性", str(exc))
            self._set_status(f"相关性失败 · {exc}")
            return
        QMessageBox.information(
            self,
            "曲线相关性",
            f"{first.name}\n{second.name}\n\n"
            f"Pearson r = {value:.6f}\n"
            f"共同 X 网格: {samples:,} 点",
        )
        self._set_status(
            f"Pearson r = {value:.6f} · {first.name} ↔ {second.name}"
        )

    # ------------------------------------------------------------- annotation
    def _on_annotation_requested(self, kind: str) -> None:
        state = self.canvas.export_state()
        try:
            xlim = state.get("xlim") or (0.0, 1.0)
            ylim = state.get("ylim") or (0.0, 1.0)
            x_low, x_high = float(xlim[0]), float(xlim[1])
            y_low, y_high = float(ylim[0]), float(ylim[1])
        except (TypeError, ValueError, IndexError):
            x_low, x_high, y_low, y_high = 0.0, 1.0, 0.0, 1.0
        center_x = (x_low + x_high) * 0.5
        center_y = (y_low + y_high) * 0.5
        width = (x_high - x_low) * 0.25
        height = (y_high - y_low) * 0.25
        item: dict
        if kind == "text":
            text, accepted = QInputDialog.getText(
                self, "添加文本注释", "注释内容"
            )
            if not accepted or not text.strip():
                return
            item = {
                "type": "text",
                "text": text.strip(),
                "x": center_x,
                "y": center_y,
                "color": "#F0883E",
            }
        elif kind == "arrow":
            item = {
                "type": "arrow",
                "x1": center_x - width,
                "y1": center_y - height,
                "x2": center_x,
                "y2": center_y,
                "color": "#F0883E",
            }
        elif kind == "hline":
            item = {"type": "hline", "y": center_y, "color": "#F0883E"}
        elif kind == "vline":
            item = {"type": "vline", "x": center_x, "color": "#F0883E"}
        elif kind == "rect":
            item = {
                "type": "rect",
                "x": center_x - width / 2,
                "y": center_y - height / 2,
                "width": width,
                "height": height,
                "color": "#F0883E",
            }
        elif kind == "ellipse":
            item = {
                "type": "ellipse",
                "x": center_x - width / 2,
                "y": center_y - height / 2,
                "width": width,
                "height": height,
                "color": "#F0883E",
            }
        else:
            return
        annotations = list(self.canvas.annotations)
        annotations.append(item)
        self.canvas.set_annotations(annotations)
        self._update_annotation_actions()
        self._set_status(
            f"已添加注释 · {kind} · 将随工程保存并出现在导出图形中"
        )
        self._mark_dirty()

    def _on_clear_annotations(self) -> None:
        if not self.canvas.annotations:
            self._set_status("当前没有注释对象")
            return
        self.canvas.set_annotations([])
        self._update_annotation_actions()
        self._set_status("已清除全部注释对象")
        self._mark_dirty()

    def _peak_annotations(self) -> list[dict]:
        return [
            item
            for item in self.canvas.annotations
            if str(item.get("type")) == "peak"
        ]

    def _update_annotation_actions(self) -> None:
        annotations = self.canvas.annotations
        self._actions["edit_peak_annotations"].setEnabled(
            any(str(item.get("type")) == "peak" for item in annotations)
        )
        self._actions["clear_annotations"].setEnabled(bool(annotations))

    def _on_annotations_changed(self) -> None:
        self._update_annotation_actions()
        self._set_status(
            "标注位置已更新 · 将随工程保存并出现在导出图形中"
        )
        self._mark_dirty()

    def _annotate_peaks(self, curve: Curve, xs, ys) -> None:
        """Ask for editable labels and store X/Y marker annotations."""
        if current_language() == "zh":
            template = "X：{x:.6g}；Y：{y:.6g}"
        else:
            template = "X: {x:.6g}; Y: {y:.6g}"
        points = [
            (
                float(x),
                float(y),
                template.format(x=float(x), y=float(y)),
            )
            for x, y in zip(np.asarray(xs).ravel(), np.asarray(ys).ravel())
        ]
        if not points:
            return
        state = self.canvas.export_state()
        try:
            xlim = state.get("xlim") or (0.0, 1.0)
            ylim = state.get("ylim") or (0.0, 1.0)
            x_low, x_high = float(xlim[0]), float(xlim[1])
            y_low, y_high = float(ylim[0]), float(ylim[1])
        except (TypeError, ValueError, IndexError):
            x_low, x_high, y_low, y_high = 0.0, 1.0, 0.0, 1.0
        x_span = max(abs(x_high - x_low), 1e-9)
        y_span = max(abs(y_high - y_low), 1e-9)
        center_x = (x_low + x_high) * 0.5
        existing = [
            item
            for item in self.canvas.annotations
            if not (
                str(item.get("type")) == "peak"
                and item.get("curve_id") == curve.id
            )
        ]
        created: list[dict] = []
        for index, (x, y, default) in enumerate(points):
            tier = index % 5
            side = -1.0 if x > center_x else 1.0
            dx = side * x_span * (0.03 + 0.018 * (index % 3))
            dy = y_span * (0.06 + 0.045 * tier)
            if not (x_low <= x + dx <= x_high):
                dx = -dx
            if y + dy > y_high:
                dy = -abs(dy) - y_span * 0.03
            created.append(
                {
                    "type": "peak",
                    "x": x,
                    "y": y,
                    "text": default,
                    "text_dx": dx,
                    "text_dy": dy,
                    "color": curve.color,
                    "curve_id": curve.id,
                }
            )
        self.canvas.set_annotations(existing + created)
        self._update_annotation_actions()
        self._set_status(
            f"已添加 {len(created)} 条峰标注 · 文字已错层排布 · "
            f"可在「视图 → 编辑峰标注」修改"
        )
        self._mark_dirty()

    def _on_edit_peak_annotations(self) -> None:
        peaks = self._peak_annotations()
        if not peaks:
            self._set_status("当前没有峰标注")
            return
        points = [
            (
                float(item.get("x", 0.0)),
                float(item.get("y", 0.0)),
                str(item.get("text") or ""),
            )
            for item in peaks
        ]
        dialog = PeakAnnotationDialog(points, self, title="编辑峰标注")
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            texts = dialog.texts() if accepted else []
        finally:
            dialog.deleteLater()
        if not accepted:
            return
        annotated = []
        index = 0
        for item in self.canvas.annotations:
            if str(item.get("type")) == "peak":
                updated = dict(item)
                if index < len(texts) and texts[index].strip():
                    updated["text"] = texts[index].strip()
                annotated.append(updated)
                index += 1
            else:
                annotated.append(dict(item))
        self.canvas.set_annotations(annotated)
        self._update_annotation_actions()
        self._set_status(f"已更新 {len(peaks)} 条峰标注文字")
        self._mark_dirty()

    # --------------------------------------------------------- region statistics
    def _on_region_statistics(self, low: float, high: float) -> None:
        bounds = tuple(sorted((float(low), float(high))))
        lines: list[str] = []
        for curve in self._curves:
            if not curve.visible or curve.plot_kind != "curve":
                continue
            mask = (curve.x >= bounds[0]) & (curve.x <= bounds[1])
            if int(np.count_nonzero(mask)) < 2:
                continue
            try:
                stats = analysis.region_statistics(
                    curve.x[mask], curve.y[mask], bounds[0], bounds[1]
                )
            except ValueError:
                continue
            lines.append(
                f"{curve.name}\n"
                f"  n = {stats.n:,} · 均值 {stats.mean:.6g} · "
                f"标准差 {stats.std:.6g}\n"
                f"  最小 {stats.y_min:.6g} · 最大 {stats.y_max:.6g}\n"
                f"  积分 {stats.integral:.6g} · 面积 {stats.abs_area:.6g}"
            )
        if not lines:
            self._set_status(
                f"区间统计 · X {bounds[0]:.6g}–{bounds[1]:.6g} · 无可用曲线"
            )
            return
        QMessageBox.information(
            self,
            "区间统计",
            f"区间 X {bounds[0]:.6g} – {bounds[1]:.6g}\n\n"
            + "\n\n".join(lines),
        )
        self._set_status(
            f"区间统计完成 · X {bounds[0]:.6g}–{bounds[1]:.6g} · "
            f"{len(lines)} 条曲线"
        )

    # ------------------------------------------------------------ project file
    def _refresh_title(self) -> None:
        name = (
            Path(self._project_path).name
            if self._project_path
            else trf("未命名工程")
        )
        self.setWindowTitle(f"RPlot — {name}[*]")
        self.setWindowModified(self._project_dirty)

    def _mark_dirty(self) -> None:
        self._project_revision += 1
        if not self._project_dirty:
            self._project_dirty = True
            self._refresh_title()

    def _ask_save_discard(self) -> str:
        name = (
            Path(self._project_path).name
            if self._project_path
            else tr("未命名工程")
        )
        box = QMessageBox(self)
        box.setWindowTitle(tr("未保存的更改"))
        box.setIcon(QMessageBox.Icon.Warning)
        if current_language() == "zh":
            box.setText(f"「{name}」有尚未保存的更改。")
        else:
            box.setText(f"“{name}” has unsaved changes.")
        box.setInformativeText(tr("保存后再继续，或放弃这些更改。"))
        save_button = box.addButton(
            tr("保存"), QMessageBox.ButtonRole.AcceptRole
        )
        discard_button = box.addButton(
            tr("放弃更改"), QMessageBox.ButtonRole.DestructiveRole
        )
        box.addButton(tr("取消"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is None:
            return "cancel"
        # PySide may hand back a different Python wrapper for the same C++
        # button, so identity checks are unreliable.  Use the button role.
        role = box.buttonRole(clicked)
        if role == QMessageBox.ButtonRole.AcceptRole:
            return "save"
        if role == QMessageBox.ButtonRole.DestructiveRole:
            return "discard"
        return "cancel"

    def _default_project_dir(self) -> Path:
        if self._project_path:
            return Path(self._project_path).parent
        source = next(
            (curve.source_path for curve in self._curves if curve.source_path),
            None,
        )
        if source:
            return Path(source).parent
        return Path.home()

    def _on_save(self) -> None:
        self._start_save()

    def _on_save_as(self) -> None:
        self._start_save(choose=True)

    def _start_save(
        self,
        *,
        choose: bool = False,
        after: tuple[str, object] | None = None,
    ) -> bool:
        if self._project_save_worker is not None:
            self._set_status("已有工程保存任务正在运行 · 请稍候")
            return False
        if self._project_load_worker is not None:
            self._set_status("正在打开工程 · 请稍候再保存")
            return False
        if self._import_worker is not None or self._import_active:
            self._set_status("请等待数据导入完成后再保存工程")
            return False
        if self._processing_worker is not None:
            self._set_status("请等待区间处理完成后再保存工程")
            return False

        path = self._project_path
        if choose or path is None:
            default = path or str(
                self._default_project_dir() / "未命名工程.rplot"
            )
            chosen, _selected_filter = QFileDialog.getSaveFileName(
                self,
                "保存 RPlot 工程",
                default,
                "RPlot 工程 (*.rplot);;所有文件 (*.*)",
            )
            if not chosen:
                return False
            path = chosen

        target = normalize_project_path(path)
        view = self.canvas.export_state()
        manifest, arrays = build_manifest(
            self._curves,
            view,
            self.inspector.current_preset(),
            self._selected_curve_id,
            self._selected_interval_id,
        )

        worker = ProjectSaveWorker(str(target), manifest, arrays, self)
        worker.succeeded.connect(self._on_project_saved)
        worker.failed.connect(self._on_project_save_failed)
        worker.finished.connect(
            lambda w=worker: self._clear_project_save_worker(w)
        )
        worker.finished.connect(worker.deleteLater)
        self._project_save_worker = worker
        self._save_revision = self._project_revision
        self._after_save = after
        self._actions["save"].setEnabled(False)
        self._actions["save_as"].setEnabled(False)
        self._set_status(
            f"正在保存工程 · {target.name} · {len(self._curves)} 条曲线 · "
            f"{len(arrays)} 个结果数组…"
        )
        worker.start()
        return True

    def _on_project_saved(self, result: ProjectSaveResult) -> None:
        self._project_path = str(result.path)
        if self._project_revision == self._save_revision:
            self._project_dirty = False
        self._refresh_title()
        self._set_status(
            f"工程已保存 · {result.path.name} · {result.n_curves} 曲线 · "
            f"{result.n_intervals} 区间 · {result.n_bytes / 1024.0:.1f} KB · "
            f"{result.elapsed_s:.2f} s"
        )
        after = self._after_save
        self._after_save = None
        if after is None:
            return
        action, payload = after
        if action == "close":
            QTimer.singleShot(0, self.close)
        elif action == "open" and payload:
            target = str(payload)
            QTimer.singleShot(
                0, lambda path=target: self._start_project_load(path)
            )

    def _on_project_save_failed(self, message: str) -> None:
        self._after_save = None
        self._set_status(f"工程保存失败 · {message}")
        QMessageBox.critical(self, "保存工程失败", message)

    def _clear_project_save_worker(self, worker) -> None:
        if self._project_save_worker is worker:
            self._project_save_worker = None
            self._actions["save"].setEnabled(True)
            self._actions["save_as"].setEnabled(True)

    def _on_open_project(self) -> None:
        if (
            self._project_load_worker is not None
            or self._project_save_worker is not None
        ):
            self._set_status("工程任务正在运行 · 请稍候")
            return
        if (
            self._import_active
            or self._import_worker is not None
            or self._processing_worker is not None
            or self._export_worker is not None
        ):
            self._set_status("请等待当前任务完成后再打开工程")
            return

        path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "打开 RPlot 工程",
            str(self._default_project_dir()),
            "RPlot 工程 (*.rplot);;所有文件 (*.*)",
        )
        if not path:
            return
        if self._project_dirty:
            choice = self._ask_save_discard()
            if choice == "cancel":
                return
            if choice == "save":
                self._start_save(after=("open", path))
                return
        self._start_project_load(path)

    def _start_project_load(self, path: str) -> None:
        worker = ProjectLoadWorker(path, color_offset=0, parent=self)
        dialog = ImportProgressDialog(
            Path(path).name,
            self,
            title="正在打开工程",
            cancel_text="取消打开",
        )
        dialog.set_busy("正在读取工程文件…")
        dialog.cancelRequested.connect(worker.request_cancel)
        worker.stage.connect(dialog.set_busy)
        worker.succeeded.connect(self._on_project_loaded)
        worker.failed.connect(self._on_project_load_failed)
        worker.cancelled.connect(self._on_project_load_cancelled)
        worker.finished.connect(
            lambda w=worker: self._clear_project_load_worker(w)
        )
        worker.finished.connect(worker.deleteLater)

        self._project_load_worker = worker
        self._progress_dialog = dialog
        for key in ("import", "open_project", "save", "save_as"):
            self._actions[key].setEnabled(False)
        self._set_status(
            f"正在打开工程 · {Path(path).name} · 恢复数据源、区间与视图…"
        )
        dialog.show()
        worker.start()

    def _on_project_loaded(self, result: ProjectLoadResult) -> None:
        self._close_progress()
        self._reset_session()

        for source in result.sources:
            self.data_panel.finalize_source(source.summary, source.curves)
            self._curves.extend(source.curves)
        for curve in getattr(result, "derived", []):
            self.data_panel.add_derived_curve(curve)
            self._curves.append(curve)
        self._curve_by_id = {curve.id: curve for curve in self._curves}
        self._update_metrics()

        self.inspector.set_preset(result.preset)
        self.inspector.apply_axis_state(result.view)
        self.canvas.apply_view_state(result.view)
        self._apply_style_preset(
            result.preset, recolor=False, mark_dirty=False, announce=False
        )
        self._update_annotation_actions()
        mode = str(result.view.get("mode") or "pan")
        if mode not in {
            "pan",
            "box",
            "crosshair",
            "interval",
            "stats",
            "annotation",
        }:
            mode = "pan"
        action_key = "box_select" if mode == "box" else mode
        self._actions[action_key].setChecked(True)
        self.canvas.set_mode(mode)

        self._selected_curve_id = None
        self._selected_interval_id = None
        selected_curve_id = result.selected_curve_id
        curve = (
            self._curve_by_id.get(selected_curve_id)
            if selected_curve_id
            else None
        )
        if curve is not None:
            self.data_panel.select_curve(curve.id)
            self._selected_curve_id = curve.id
            selected_interval_id = result.selected_interval_id
            if selected_interval_id and any(
                interval.id == selected_interval_id
                for interval in curve.intervals
            ):
                self._selected_interval_id = selected_interval_id
            self.inspector.load_curve(curve)
            self.inspector.set_intervals(curve, self._selected_interval_id)
            self._refresh_history_panel()
            self.canvas.set_active_interval(self._selected_interval_id)
            self.canvas.refresh_intervals(curve)
            self._update_processing_actions()

        self._project_path = str(result.path) if result.path else None
        self._project_dirty = False
        self._project_revision = 0
        self._refresh_title()

        message = (
            f"工程已打开 · {Path(self._project_path or '').name} · "
            f"{len(self._curves)} 曲线 · {len(result.sources)} 数据源 · "
            f"{result.elapsed_s:.2f} s"
        )
        if result.warnings:
            message += f" · {len(result.warnings)} 个警告"
        self._set_status(message)
        if result.warnings:
            lines = [f"· {item}" for item in result.warnings[:12]]
            if len(result.warnings) > 12:
                lines.append(f"… 另有 {len(result.warnings) - 12} 条")
            QMessageBox.warning(
                self,
                "工程已部分恢复",
                "以下内容未能恢复：\n\n" + "\n".join(lines),
            )

    def _on_project_load_failed(self, message: str) -> None:
        self._close_progress()
        self._set_status(f"打开工程失败 · {message}")
        QMessageBox.critical(self, "打开工程失败", message)

    def _on_project_load_cancelled(self) -> None:
        self._close_progress()
        self._set_status("已取消打开工程 · 当前会话保持不变")

    def _clear_project_load_worker(self, worker) -> None:
        if self._project_load_worker is worker:
            self._project_load_worker = None
            for key in ("import", "open_project", "save", "save_as"):
                self._actions[key].setEnabled(True)

    def _reset_session(self) -> None:
        self._curves = []
        self._curve_by_id = {}
        self._undo_stacks.clear()
        self._redo_stacks.clear()
        self._derived_undo.clear()
        self._derived_redo.clear()
        self._selected_curve_id = None
        self._selected_interval_id = None
        self.data_panel.clear_all_sources()
        self.inspector.clear_curve()
        self._refresh_history_panel()
        self.canvas.set_selected(None)
        self.canvas.set_annotations([])
        self._update_annotation_actions()
        self._update_metrics()

    # ------------------------------------------------------- publication export
    def _default_export_path(self) -> str:
        if self._last_export_path:
            return self._last_export_path
        source = next(
            (
                curve.source_path
                for curve in self._curves
                if curve.source_path
            ),
            None,
        )
        if source:
            folder = Path(source).parent
            stem = Path(source).stem
        else:
            folder = Path.home()
            stem = "rplot"
        return str(folder / f"{stem}-figure.pdf")

    def _on_export(self) -> None:
        if self._export_worker is not None or self._preview_worker is not None:
            self._set_status("已有导出或预览任务正在运行 · 请稍候")
            return
        if self._processing_worker is not None:
            self._set_status("请等待区间处理完成后再导出")
            return
        curves = [
            curve
            for curve in self._curves
            if curve.visible and curve.n_points > 0
        ]
        if not curves:
            self._set_status("暂无可导出的可见曲线 · 请先导入数据")
            QMessageBox.information(
                self,
                "暂无可导出曲线",
                "请先导入数据，并确保至少一条曲线处于可见状态。",
            )
            return

        state = self.canvas.export_state()
        dialog = ExportDialog(
            self.inspector.current_preset(),
            self._default_export_path(),
            len(curves),
            state,
            self,
        )
        dialog.previewRequested.connect(self._on_preview_requested)
        settings: ExportSettings | None = None
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                settings = dialog.settings()
        except ValueError as exc:
            QMessageBox.warning(self, "无法导出", str(exc))
        finally:
            dialog.deleteLater()
        if settings is None:
            return

        snapshots = [CurveSnapshot.from_curve(curve) for curve in curves]
        self._start_export(snapshots, state, settings)

    def _on_preview_requested(self, settings: ExportSettings) -> None:
        dialog = self.sender()
        if self._export_worker is not None or self._preview_worker is not None:
            self._set_status("已有导出或预览任务正在运行 · 请稍候")
            return
        curves = [
            curve
            for curve in self._curves
            if curve.visible and curve.n_points > 0
        ]
        if not curves:
            QMessageBox.information(
                dialog or self, "暂无可预览曲线", "请先导入并显示至少一条曲线。"
            )
            return
        snapshots = [CurveSnapshot.from_curve(curve) for curve in curves]
        state = self.canvas.export_state()
        temp_path = Path(tempfile.gettempdir()) / (
            f"rplot-preview-{os.getpid()}-{uuid4().hex[:6]}.png"
        )
        preview_settings = replace(
            settings, path=temp_path, format="png", dpi=150
        )
        try:
            from ..export.matplotlib_export import export_curves
        except Exception as exc:
            QMessageBox.critical(
                dialog or self, "无法预览", f"Matplotlib 渲染器加载失败：\n{exc}"
            )
            return

        def job(progress):
            return export_curves(
                snapshots, state, preview_settings, progress=progress
            )

        worker = ExportWorker(job, self, with_progress=True)
        self._preview_worker = worker
        worker.succeeded.connect(
            lambda result, d=dialog, p=temp_path, s=preview_settings: (
                self._on_preview_ready(result, p, s, d)
            )
        )
        worker.failed.connect(
            lambda message, d=dialog: self._on_preview_failed(message, d)
        )
        worker.finished.connect(
            lambda w=worker, d=dialog, p=temp_path: self._clear_preview_worker(
                w, d, p
            )
        )
        worker.finished.connect(worker.deleteLater)
        if dialog is not None:
            try:
                dialog.set_preview_busy(True)
            except RuntimeError:
                pass
        self._update_export_action()
        self._set_status("正在后台渲染导出预览…")
        worker.start()

    def _on_preview_ready(
        self,
        result,
        path: Path,
        settings: ExportSettings,
        dialog,
    ) -> None:
        try:
            preview = ExportPreviewDialog(
                path,
                settings.width_in,
                settings.height_in,
                150,
                dialog,
            )
            preview.exec()
            preview.deleteLater()
            self._set_status(
                f"预览已生成 · {settings.width_in:.2f} × "
                f"{settings.height_in:.2f} in · {result.n_points:,} 点"
            )
        except RuntimeError:
            return

    def _on_preview_failed(self, message: str, dialog) -> None:
        self._set_status(f"预览失败 · {message}")
        QMessageBox.warning(dialog or self, "预览失败", message)

    def _clear_preview_worker(self, worker, dialog, path: Path) -> None:
        if self._preview_worker is worker:
            self._preview_worker = None
            if dialog is not None:
                try:
                    dialog.set_preview_busy(False)
                except RuntimeError:
                    pass
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            self._update_export_action()

    def _start_export(
        self,
        snapshots: list[CurveSnapshot],
        state: dict,
        settings: ExportSettings,
    ) -> None:
        # Matplotlib's first import must happen on the main thread; doing it
        # inside a QThread can deadlock on some Windows/Python builds.
        self._actions["export"].setEnabled(False)
        self._set_status("正在准备 Matplotlib 渲染器…")
        QApplication.processEvents()
        try:
            from ..export.matplotlib_export import export_curves
        except Exception as exc:
            self._update_export_action()
            self._set_status(f"无法加载 Matplotlib · {exc}")
            QMessageBox.critical(
                self,
                "无法导出",
                f"Matplotlib 渲染器加载失败：\n{exc}",
            )
            return

        def job(progress):
            return export_curves(snapshots, state, settings, progress=progress)

        worker = ExportWorker(job, self, with_progress=True)
        worker.progress.connect(self._on_export_progress)
        worker.succeeded.connect(self._on_export_succeeded)
        worker.failed.connect(self._on_export_failed)
        worker.finished.connect(
            lambda w=worker: self._clear_export_worker(w)
        )
        worker.finished.connect(worker.deleteLater)
        self._export_worker = worker

        progress_dialog = ImportProgressDialog(
            Path(settings.path).name,
            self,
            title="正在渲染出版级图形",
            cancellable=False,
        )
        progress_dialog.set_busy("正在准备 Matplotlib 渲染器…")
        progress_dialog.setWindowModality(Qt.WindowModality.NonModal)
        self._export_progress_dialog = progress_dialog
        QTimer.singleShot(
            250,
            lambda d=progress_dialog, w=worker: (
                d.show()
                if w.isRunning() and self._export_progress_dialog is d
                else None
            ),
        )

        self._update_export_action()
        self._set_status(
            f"正在导出 {settings.format.upper()} · "
            f"{settings.width_in:.2f} × {settings.height_in:.2f} in · "
            f"{settings.preset} · 后台渲染中…"
        )
        worker.start()

    def _on_export_progress(self, message: str, done: int, total: int) -> None:
        dialog = self._export_progress_dialog
        if dialog is not None:
            dialog.set_progress(done, total, message)

    def _close_export_progress(self) -> None:
        dialog = self._export_progress_dialog
        self._export_progress_dialog = None
        if dialog is not None:
            try:
                dialog.finish()
            except RuntimeError:
                pass
            dialog.deleteLater()

    def _clear_export_worker(self, worker) -> None:
        if self._export_worker is worker:
            self._export_worker = None
            self._update_export_action()

    def _on_export_succeeded(self, result) -> None:
        self._close_export_progress()
        self._last_export_path = str(result.path)
        self._set_status(
            f"导出完成 · {result.path.name} · "
            f"{result.n_points:,} 点 · "
            f"{result.n_bytes / 1024.0:.1f} KB · "
            f"{result.elapsed_s:.2f} s"
        )
        QMessageBox.information(
            self,
            "导出完成",
            "已写入：\n"
            f"{result.path}\n\n"
            f"{result.n_points:,} 个绘制点 · "
            f"{result.n_bytes / 1024.0:.1f} KB · "
            f"{result.elapsed_s:.2f} s",
        )

    def _on_export_failed(self, message: str) -> None:
        self._close_export_progress()
        self._set_status(f"导出失败 · {message}")
        QMessageBox.critical(self, "导出失败", message)

    def _update_metrics(self) -> None:
        points = sum(curve.n_points for curve in self._curves)
        memory_bytes = sum(curve.memory_bytes for curve in self._curves)
        self._metric_points.setText(
            trf(f"采样点 {_compact_number(points)}")
        )
        self._metric_curves.setText(trf(f"曲线 {len(self._curves)}"))
        self._metric_gpu.setText(trf(self.canvas.backend_label))
        if (
            self._selected_curve_id is not None
            and self._selected_curve_id not in self._curve_by_id
        ):
            self._selected_curve_id = None
            self._selected_interval_id = None
            self.inspector.clear_curve()
            self._refresh_history_panel()
            self.canvas.set_selected(None)
        live_ids = set(self._curve_by_id)
        for curve_id in list(self._undo_stacks):
            if curve_id not in live_ids:
                self._undo_stacks.pop(curve_id, None)
                self._redo_stacks.pop(curve_id, None)
        self._update_processing_actions()
        self._update_export_action()
        self.data_panel.set_metrics(
            points,
            len(self._curves),
            memory_bytes / (1024.0 * 1024.0) if self._curves else None,
        )
        self.canvas.set_curves(self._curves)
        selected_curve = (
            self._curve_by_id.get(self._selected_curve_id)
            if self._selected_curve_id is not None
            else None
        )
        if selected_curve is not None:
            self._drop_stale_interval_selection(selected_curve)
            self.inspector.set_intervals(
                selected_curve, self._selected_interval_id
            )
            self._refresh_history_panel()
            self.canvas.set_active_interval(self._selected_interval_id)
            self.canvas.refresh_intervals(selected_curve)
            self._update_processing_actions()
        self.canvas.set_dataset_summary(
            points,
            len(self._curves),
            memory_bytes / (1024.0 * 1024.0),
        )

    def _supported_from_mime(self, mime) -> list[str]:
        if not mime.hasUrls():
            return []
        return [
            url.toLocalFile()
            for url in mime.urls()
            if url.isLocalFile()
            and Path(url.toLocalFile()).suffix.lower() in SUPPORTED_SUFFIXES
        ]

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._supported_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._supported_from_mime(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = self._supported_from_mime(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self._accept_files(paths)

    # ---------------------------------------------------------------- helpers
    def _set_mode(self, mode: str) -> None:
        canvas_mode = "box" if mode == "box_select" else mode
        self.canvas.set_mode(canvas_mode)
        labels = {
            "pan": "平移",
            "box": "框选放大",
            "crosshair": "十字光标",
            "interval": "区间选择",
            "annotation": "移动标注",
        }
        if canvas_mode == "interval":
            self._set_status(
                "交互模式：区间选择 · 先选择曲线，再在绘图区沿 X 拖拽创建区间"
            )
            return
        if canvas_mode == "annotation":
            self._set_status(
                "交互模式：移动标注 · 拖拽文本、峰标注线或图形调整位置"
            )
            return
        self._set_status(
            f"交互模式：{labels.get(canvas_mode, canvas_mode)} · "
            "滚轮缩放 · 拖拽平移"
        )

    def _zoom_in(self) -> None:
        if not self._curves:
            self._set_status("暂无曲线 · 导入数据后可缩放视图")
            return
        self.canvas.zoom_in()
        self._set_status("视图已放大 · 双击画布或 Ctrl+0 适应窗口")

    def _zoom_out(self) -> None:
        if not self._curves:
            self._set_status("暂无曲线 · 导入数据后可缩放视图")
            return
        self.canvas.zoom_out()
        self._set_status("视图已缩小 · 双击画布或 Ctrl+0 适应窗口")

    def _reset_view(self) -> None:
        if not self._curves:
            self._set_status("暂无曲线 · 导入数据后可适应窗口")
            return
        self.canvas.reset_view()
        self._set_status("视图已适应全部曲线 · 按 X 范围自动缩放 Y")

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._export_worker is not None and self._export_worker.isRunning():
            if not self._export_worker.wait(8000):
                QMessageBox.warning(
                    self,
                    "正在导出图形",
                    "导出仍在后台进行，请稍候再关闭窗口。",
                )
                event.ignore()
                return
        if (
            self._processing_worker is not None
            and self._processing_worker.isRunning()
        ):
            if not self._processing_worker.wait(5000):
                QMessageBox.warning(
                    self,
                    "正在处理区间",
                    "区间计算仍在后台进行，请稍候再关闭窗口。",
                )
                event.ignore()
                return
        if self._import_worker is not None and self._import_worker.isRunning():
            self._import_worker.request_cancel()
            if not self._import_worker.wait(3000):
                QMessageBox.warning(
                    self, "正在取消导入", "数据仍在线程中读取，请稍候再关闭窗口。"
                )
                event.ignore()
                return
        if self._probe_worker is not None and self._probe_worker.isRunning():
            if not self._probe_worker.wait(3000):
                QMessageBox.warning(
                    self, "正在分析文件", "文件分析尚未结束，请稍候再关闭窗口。"
                )
                event.ignore()
                return
        if (
            self._sheet_probe_worker is not None
            and self._sheet_probe_worker.isRunning()
        ):
            if not self._sheet_probe_worker.wait(3000):
                QMessageBox.warning(
                    self,
                    "正在读取工作表",
                    "工作表读取尚未结束，请稍候再关闭窗口。",
                )
                event.ignore()
                return
        if (
            self._project_load_worker is not None
            and self._project_load_worker.isRunning()
        ):
            self._project_load_worker.request_cancel()
            if not self._project_load_worker.wait(5000):
                QMessageBox.warning(
                    self,
                    "正在打开工程",
                    "工程仍在恢复数据，请稍候再关闭窗口。",
                )
                event.ignore()
                return
        if (
            self._project_save_worker is not None
            and self._project_save_worker.isRunning()
        ):
            if not self._project_save_worker.wait(8000):
                QMessageBox.warning(
                    self,
                    "正在保存工程",
                    "工程仍在写入磁盘，请稍候再关闭窗口。",
                )
                event.ignore()
                return
        if self._project_dirty:
            choice = self._ask_save_discard()
            if choice == "cancel":
                event.ignore()
                return
            if choice == "save":
                self._start_save(after=("close", None))
                event.ignore()
                return
        if self._export_progress_dialog is not None:
            self._close_export_progress()
        if self._progress_dialog is not None:
            self._progress_dialog.finish()
        super().closeEvent(event)

    def _show_about(self) -> None:
        show_about(self)
