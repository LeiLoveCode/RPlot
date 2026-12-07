"""Interactive pyqtgraph view with viewport-aware min/max decimation.

The view owns one ``PlotDataItem`` per :class:`Curve`.  Every X-range or resize
change re-sends only the visible slice, reduced to a bounded number of points,
so multi-million sample curves stay responsive while spikes remain visible.
"""

from __future__ import annotations

import math
import os
from typing import Iterable

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QOffscreenSurface, QOpenGLContext, QPen
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsEllipseItem,
    QGraphicsRectItem,
    QVBoxLayout,
    QWidget,
)

from ..app.i18n import trf
from ..app.theme import (
    ACCENT,
    BG_DEEP,
    BORDER,
    BORDER_SUBTLE,
    ORANGE,
    TEXT_DIM,
    TEXT_MUTED,
    plot_colors,
    TEXT_SECONDARY,
)
from ..data.curve import Curve
from ..render.decimate import CurveLod

MODE_PAN = "pan"
MODE_BOX = "box"
MODE_CROSSHAIR = "crosshair"
MODE_INTERVAL = "interval"
MODE_STATS = "stats"
MODE_ANNOTATION = "annotation"
MODES = (
    MODE_PAN,
    MODE_BOX,
    MODE_CROSSHAIR,
    MODE_INTERVAL,
    MODE_STATS,
    MODE_ANNOTATION,
)

REFRESH_INTERVAL_MS = 16
POINTS_PER_PIXEL = 2
MAX_POINTS_PER_CURVE = 8000

_PEN_STYLES = {
    "solid": Qt.PenStyle.SolidLine,
    "dash": Qt.PenStyle.DashLine,
    "dot": Qt.PenStyle.DotLine,
    "dashdot": Qt.PenStyle.DashDotLine,
}

_TICK_DENSITY = {"sparse": 0.7, "standard": 1.0, "dense": 1.5}
_TICK_LENGTH = {"in": 5, "out": -5, "none": 0}


def _opengl_requested() -> bool:
    if os.environ.get("RPLOT_OPENGL", "1").lower() in {"0", "false", "off", "no"}:
        return False
    try:
        import OpenGL  # noqa: F401
    except ImportError:
        return False
    return True


def _configure_pyqtgraph() -> None:
    pg.setConfigOptions(background=BG_DEEP, foreground=TEXT_MUTED, antialias=False)
    pg.setConfigOption("useOpenGL", _opengl_requested())


def _opengl_usable() -> bool:
    """Verify that a real GL context can be created; otherwise use the CPU path."""
    if not pg.getConfigOption("useOpenGL"):
        return False
    app = QApplication.instance()
    if app is not None and app.platformName().lower() in {"offscreen", "minimal"}:
        return False
    try:
        context = QOpenGLContext()
        if not context.create():
            return False
        surface = QOffscreenSurface()
        surface.setFormat(context.format())
        surface.create()
        if not surface.isValid():
            return False
        usable = bool(context.makeCurrent(surface))
        context.doneCurrent()
        return usable
    except Exception:
        return False


_configure_pyqtgraph()


def pen_style(line_style: str) -> Qt.PenStyle:
    return _PEN_STYLES.get(line_style, Qt.PenStyle.SolidLine)


def _error_pair(values):
    if values is None:
        return None
    if isinstance(values, (tuple, list)):
        if len(values) != 2:
            return None
        low = np.abs(np.asarray(values[0], dtype=np.float64))
        high = np.abs(np.asarray(values[1], dtype=np.float64))
        if low.shape != high.shape or low.ndim != 1:
            return None
        return low, high
    array = np.abs(np.asarray(values, dtype=np.float64))
    if array.ndim != 1:
        return None
    return array, array


class PlotView(QWidget):
    """Multi-curve interactive plot with automatic viewport decimation."""

    intervalCreated = Signal(float, float)
    regionStatistics = Signal(float, float)
    viewRangeChanged = Signal(float, float, float, float)
    annotationsChanged = Signal()
    statusMessage = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PlotView")
        self.setMinimumSize(320, 240)

        self._curves: dict[str, Curve] = {}
        self._items: dict[str, pg.PlotDataItem] = {}
        self._item_views: dict[str, object] = {}
        self._bar_items: dict[str, pg.BarGraphItem] = {}
        self._error_items: dict[str, pg.ErrorBarItem] = {}
        self._aux_signature: dict[str, tuple] = {}
        self._annotation_items: list = []
        self._annotations: list[dict] = []
        self._lods: dict[str, CurveLod] = {}
        self._positive_min: dict[str, float | None] = {}
        self._rendered_points: dict[str, int] = {}
        self._visible_state: dict[str, bool] = {}
        self._mode = MODE_PAN
        self._x_log = False
        self._y_log = False
        self._selected: str | None = None
        self._active_interval_id: str | None = None
        self._last_key: tuple | None = None
        self._x_title = "X"
        self._y_title = "Y"
        self._grid_visible = True
        self._minor_ticks = True
        self._tick_direction = "in"
        self._tick_density = "standard"
        self._legend_visible = True
        self._theme = "dark"
        self._preset_line_scale = 1.0
        self._preset_spine_width = 0.8
        self._preset_tick_length = 3.5
        self._preset_grid_scale = 1.0

        self._interval_items: dict[str, dict[str, list]] = {}
        self._interval_signature: dict[str, tuple] = {}
        self._drag_region: pg.LinearRegionItem | None = None
        self._drag_start: float | None = None
        self._drag_kind = MODE_INTERVAL
        self._drag_active = False
        self._annotation_drag_index: int | None = None
        self._annotation_drag_last: tuple[float, float] | None = None
        self._annotation_drag_moved = False

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_INTERVAL_MS)
        self._refresh_timer.timeout.connect(self._refresh_lod)

        if not _opengl_usable():
            pg.setConfigOption("useOpenGL", False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._plot = pg.PlotWidget(parent=self)
        self._plot.setObjectName("ScientificPlot")
        self._plot.setBackground(BG_DEEP)
        self._plot.setMinimumSize(240, 180)
        layout.addWidget(self._plot)

        self._plot_item = self._plot.getPlotItem()
        self._plot_item.setMenuEnabled(False)
        self._plot_item.hideButtons()
        self._view_box = self._plot_item.getViewBox()
        self._view_box.setDefaultPadding(0.04)
        self._view_box.setMouseMode(pg.ViewBox.PanMode)
        self._view_box.sigXRangeChanged.connect(self._schedule_refresh)
        self._view_box.sigResized.connect(self._schedule_refresh)

        self._configure_axes()
        self._build_right_axis()
        self._legend = self._plot_item.addLegend(
            offset=(14, 12),
            pen=pg.mkPen(BORDER_SUBTLE),
            brush=pg.mkBrush(13, 17, 23, 205),
            labelTextColor=TEXT_SECONDARY,
        )
        self._build_crosshair()
        self._plot.scene().sigMouseMoved.connect(self._on_mouse_moved)
        self._plot.scene().sigMouseClicked.connect(self._on_scene_clicked)
        self._plot.viewport().installEventFilter(self)

    # ------------------------------------------------------------------ setup
    def _configure_axes(self) -> None:
        tick_font = QFont(self.font())
        tick_font.setPixelSize(10)
        for name in ("bottom", "left"):
            axis = self._plot_item.getAxis(name)
            axis.setPen(pg.mkPen(BORDER, width=self._preset_spine_width))
            axis.setTextPen(pg.mkPen(TEXT_DIM))
            axis.setStyle(
                tickFont=tick_font,
                tickLength=5,
                tickTextOffset=8,
                maxTickLevel=2,
            )
            axis.setTickDensity(_TICK_DENSITY["standard"])
        self._plot_item.showAxis("top", False)
        self._plot_item.showAxis("right", False)
        self._plot_item.setLabel("bottom", "X", color=TEXT_MUTED)
        self._plot_item.setLabel("left", "Y", color=TEXT_MUTED)
        self._plot_item.showGrid(x=True, y=True, alpha=0.16)

    def _build_right_axis(self) -> None:
        """Create the secondary Y axis used by curves with ``y_axis='right'``."""
        self._right_view = pg.ViewBox()
        self._right_view.setDefaultPadding(0.04)
        self._right_view.setMouseEnabled(False, False)
        self._right_view.setXLink(self._view_box)
        self._plot_item.scene().addItem(self._right_view)
        axis = self._plot_item.getAxis("right")
        axis.linkToView(self._right_view)
        axis.setPen(pg.mkPen(BORDER, width=self._preset_spine_width))
        axis.setTextPen(pg.mkPen(TEXT_DIM))
        axis.setStyle(
            tickFont=QFont(self.font()),
            tickLength=int(round(self._preset_tick_length)),
            tickTextOffset=8,
        )
        axis.setLabel("Y2", color=TEXT_MUTED)
        self._plot_item.showAxis("right", False)
        self._right_view.setGeometry(self._view_box.sceneBoundingRect())
        self._view_box.sigResized.connect(self._sync_right_geometry)

    def _sync_right_geometry(self, *_args) -> None:
        if not hasattr(self, "_right_view"):
            return
        self._right_view.setGeometry(self._view_box.sceneBoundingRect())

    def _update_right_axis(self) -> None:
        visible = any(
            curve.y_axis == "right" for curve in self._curves.values()
        )
        self._plot_item.showAxis("right", visible)
        self._right_view.setVisible(visible)
        if visible:
            self._right_view.enableAutoRange(axis=pg.ViewBox.YAxis)

    def _target_view(self, curve: Curve):
        if curve.y_axis == "right":
            return self._right_view
        return self._plot_item

    def _add_to_view(self, view, item, *, ignore_bounds: bool = True) -> None:
        if view is self._plot_item:
            self._plot_item.addItem(item, ignoreBounds=ignore_bounds)
        else:
            view.addItem(item, ignoreBounds=ignore_bounds)

    def _remove_from_view(self, view, item) -> None:
        if view is self._plot_item:
            self._plot_item.removeItem(item)
        else:
            view.removeItem(item)

    def _build_crosshair(self) -> None:
        line_pen = pg.mkPen(TEXT_DIM, width=1, style=Qt.PenStyle.DashLine)
        self._vline = pg.InfiniteLine(angle=90, movable=False, pen=line_pen)
        self._hline = pg.InfiniteLine(angle=0, movable=False, pen=line_pen)
        for line in (self._vline, self._hline):
            line.setZValue(20)
            line.setVisible(False)
            self._plot_item.addItem(line, ignoreBounds=True)

        self._readout = pg.TextItem(
            color=TEXT_SECONDARY,
            fill=pg.mkBrush(10, 14, 20, 215),
            border=pg.mkPen(BORDER_SUBTLE),
            anchor=(0.0, 1.0),
        )
        self._readout.setZValue(21)
        self._readout.setVisible(False)
        self._plot_item.addItem(self._readout, ignoreBounds=True)

    def set_theme(self, theme: str) -> None:
        """Recolour the canvas for the dark/light application theme."""
        self._theme = "light" if theme == "light" else "dark"
        colors = plot_colors(self._theme)
        pg.setConfigOptions(
            background=colors["background"], foreground=colors["foreground"]
        )
        self._plot.setBackground(colors["background"])
        for name in ("left", "bottom", "right"):
            axis = self._plot_item.getAxis(name)
            axis.setPen(pg.mkPen(colors["border"], width=self._preset_spine_width))
            axis.setTextPen(pg.mkPen(colors["axis_text"]))
        self._plot_item.setLabel("bottom", self._x_title, color=colors["label"])
        self._plot_item.setLabel("left", self._y_title, color=colors["label"])
        self._plot_item.getAxis("right").setLabel(
            "Y2", color=colors["label"]
        )
        cross_pen = pg.mkPen(
            colors["crosshair"], width=1, style=Qt.PenStyle.DashLine
        )
        self._vline.setPen(cross_pen)
        self._hline.setPen(cross_pen)
        self._readout.setColor(colors["readout_text"])
        self._readout.fill = pg.mkBrush(*colors["readout_fill"])
        self._readout.border = pg.mkPen(colors["subtle"])
        self._readout.update()
        setter = getattr(self._legend, "setLabelTextColor", None)
        if callable(setter):
            setter(colors["legend_text"])
        self._legend.setPen(pg.mkPen(colors["subtle"]))
        self._legend.setBrush(pg.mkBrush(*colors["legend_bg"]))
        self._plot_item.showGrid(
            x=self._grid_visible,
            y=self._grid_visible,
            alpha=colors["grid_alpha"] * self._preset_grid_scale,
        )
        if self._annotations:
            self.set_annotations(self._annotations)

    @property
    def theme(self) -> str:
        return self._theme

    # ---------------------------------------------------------------- backend
    @property
    def uses_opengl(self) -> bool:
        return bool(pg.getConfigOption("useOpenGL"))

    @property
    def backend_label(self) -> str:
        return "OpenGL 渲染" if self.uses_opengl else "CPU 渲染"

    @property
    def rendered_points(self) -> int:
        return sum(self._rendered_points.values())

    # ------------------------------------------------------------------ curves
    def set_curves(self, curves: Iterable[Curve]) -> None:
        incoming = {curve.id: curve for curve in curves}
        was_empty = not self._items
        needs_fit = False

        for curve_id in list(self._items):
            if curve_id not in incoming:
                self._remove_curve(curve_id)

        for curve in incoming.values():
            previous_aux = self._aux_signature.get(curve.id)
            if previous_aux is None:
                if curve.plot_kind != "curve" or curve.error_pct > 0:
                    needs_fit = True
            else:
                if previous_aux[2] != curve.plot_kind:
                    needs_fit = True
                if (
                    curve.plot_kind == "histogram"
                    and previous_aux[3] != curve.histogram_bins
                ):
                    needs_fit = True
                if previous_aux[6] != curve.error_pct:
                    needs_fit = True
            item = self._items.get(curve.id)
            view = self._target_view(curve)
            if item is None:
                item = pg.PlotDataItem(
                    pen=pg.mkPen(
                        curve.color,
                        width=curve.line_width * self._preset_line_scale,
                    )
                )
                item.setDownsampling(auto=False)
                item.setClipToView(False)
                self._add_to_view(view, item)
                self._items[curve.id] = item
                self._item_views[curve.id] = view
                self._lods[curve.id] = CurveLod(curve.x, curve.y)
                self._positive_min.pop(curve.id, None)
                self._legend.addItem(item, trf(curve.name))
            else:
                if self._item_views.get(curve.id) is not view:
                    self._remove_aux_items(curve.id)
                    self._remove_from_view(
                        self._item_views.get(curve.id, self._plot_item), item
                    )
                    self._legend.removeItem(item)
                    self._add_to_view(view, item)
                    self._item_views[curve.id] = view
                    self._legend.addItem(item, trf(curve.name))
                lod = self._lods.get(curve.id)
                if lod is None or lod.x is not curve.x or lod.y is not curve.y:
                    self._lods[curve.id] = CurveLod(curve.x, curve.y)
                    self._positive_min.pop(curve.id, None)
                    self._legend.removeItem(item)
                    self._legend.addItem(item, trf(curve.name))
            self._curves[curve.id] = curve
            self._rebuild_aux_items(curve)
            self.apply_curve_style(curve)
            signature = self._curve_interval_signature(curve)
            if signature != self._interval_signature.get(curve.id):
                self._sync_intervals(curve, refresh=False)

        self._update_right_axis()
        if was_empty and self._items:
            self._fit_all()
        elif needs_fit:
            self._fit_all()
        else:
            self._refresh_lod(force=True)
        self._rebuild_legend()

    def _rebuild_legend(self) -> None:
        """Keep the legend in sync with curve visibility."""
        self._legend.clear()
        for curve_id, item in self._items.items():
            curve = self._curves.get(curve_id)
            if curve is not None and curve.visible:
                self._legend.addItem(item, trf(curve.name))

    def _remove_curve(self, curve_id: str) -> None:
        self._clear_interval_items(curve_id)
        self._interval_signature.pop(curve_id, None)
        self._remove_aux_items(curve_id)
        item = self._items.pop(curve_id, None)
        view = self._item_views.pop(curve_id, self._plot_item)
        self._curves.pop(curve_id, None)
        self._lods.pop(curve_id, None)
        self._positive_min.pop(curve_id, None)
        self._rendered_points.pop(curve_id, None)
        self._visible_state.pop(curve_id, None)
        if item is not None:
            self._legend.removeItem(item)
            self._remove_from_view(view, item)
        if self._selected == curve_id:
            self._selected = None
            self._cancel_interval_drag()
        self._update_right_axis()

    def _aux_key(self, curve: Curve) -> tuple:
        return (
            id(curve.x),
            id(curve.y),
            curve.plot_kind,
            curve.histogram_bins,
            id(curve.xerr),
            id(curve.yerr),
            curve.error_pct,
            curve.y_axis,
        )

    def _refresh_aux_range(self, view) -> None:
        try:
            if view.autoRangeEnabled()[1]:
                view.updateAutoRange()
        except Exception:
            return

    def _remove_aux_items(self, curve_id: str) -> None:
        for mapping in (self._bar_items, self._error_items):
            item = mapping.pop(curve_id, None)
            if item is not None:
                view = self._item_views.get(curve_id, self._plot_item)
                self._remove_from_view(view, item)
        self._aux_signature.pop(curve_id, None)

    def _rebuild_aux_items(self, curve: Curve) -> None:
        """Build bar/histogram and error-bar items when their inputs change."""
        key = self._aux_key(curve)
        if self._aux_signature.get(curve.id) == key:
            return
        self._remove_aux_items(curve.id)
        self._aux_signature[curve.id] = key
        view = self._target_view(curve)
        color = QColor(curve.color)

        if curve.plot_kind == "bar" and curve.x.size:
            width = 0.8
            if curve.x.size > 1:
                diffs = np.abs(np.diff(curve.x))
                positive = diffs[diffs > 0]
                if positive.size:
                    width = float(np.median(positive)) * 0.8
            bar = pg.BarGraphItem(
                x=curve.x,
                height=curve.y,
                width=width,
                brush=pg.mkBrush(color),
                pen=pg.mkPen(
                    color.darker(130),
                    width=0.8 * self._preset_line_scale,
                ),
            )
            bar.setZValue(2)
            bar.setVisible(curve.visible)
            self._add_to_view(view, bar, ignore_bounds=False)
            self._bar_items[curve.id] = bar
            self._refresh_aux_range(view)
        elif curve.plot_kind == "histogram":
            values = np.asarray(curve.y, dtype=np.float64)
            values = values[np.isfinite(values)]
            if values.size:
                bins = (
                    int(curve.histogram_bins)
                    if curve.histogram_bins > 0
                    else min(60, max(10, int(np.sqrt(values.size))))
                )
                bins = max(1, min(bins, int(values.size)))
                counts, edges = np.histogram(values, bins=bins)
                centers = (edges[:-1] + edges[1:]) * 0.5
                bar = pg.BarGraphItem(
                    x=centers,
                    height=counts,
                    width=float(edges[1] - edges[0]) * 0.9,
                    brush=pg.mkBrush(color),
                    pen=pg.mkPen(
                        color.darker(130),
                        width=0.8 * self._preset_line_scale,
                    ),
                )
                bar.setZValue(2)
                bar.setVisible(curve.visible)
                self._add_to_view(view, bar, ignore_bounds=False)
                self._bar_items[curve.id] = bar
                self._refresh_aux_range(view)

        if curve.plot_kind != "histogram" and (
            curve.xerr is not None
            or curve.yerr is not None
            or curve.error_pct > 0
        ):
            yerr_input = curve.yerr
            if yerr_input is None and curve.error_pct > 0:
                yerr_input = np.abs(curve.y) * (curve.error_pct / 100.0)
            yerr = _error_pair(yerr_input)
            xerr = _error_pair(curve.xerr)
            if (yerr is not None and yerr[0].size != curve.x.size) or (
                xerr is not None and xerr[0].size != curve.x.size
            ):
                return
            kwargs = {}
            if yerr is not None:
                kwargs["top"] = yerr[1]
                kwargs["bottom"] = yerr[0]
            if xerr is not None:
                kwargs["right"] = xerr[1]
                kwargs["left"] = xerr[0]
            try:
                error = pg.ErrorBarItem(
                    x=curve.x,
                    y=curve.y,
                    pen=pg.mkPen(
                        color, width=max(1.0, self._preset_line_scale)
                    ),
                    **kwargs,
                )
            except Exception:
                return
            error.setZValue(3)
            error.setVisible(curve.visible)
            self._add_to_view(view, error, ignore_bounds=False)
            self._error_items[curve.id] = error
            self._refresh_aux_range(view)

    def apply_curve_style(self, curve: Curve) -> None:
        item = self._items.get(curve.id)
        if item is None:
            return
        color = QColor(curve.color)
        show_symbols = curve.mode in {"scatter", "both"}
        if curve.mode == "scatter":
            item.setPen(None)
        else:
            item.setPen(
                pg.mkPen(
                    curve.color,
                    width=curve.line_width * self._preset_line_scale,
                    style=pen_style(curve.line_style),
                )
            )
        if show_symbols:
            item.setSymbol("o")
            item.setSymbolSize(float(curve.marker_size))
            item.setSymbolBrush(pg.mkBrush(color))
            item.setSymbolPen(
                pg.mkPen(plot_colors(self._theme)["background"], width=1)
            )
        else:
            item.setSymbol(None)
        if curve.fill and curve.y.size:
            item.setFillLevel(float(np.nanmin(curve.y)))
            fill = QColor(color)
            fill.setAlpha(48)
            item.setBrush(pg.mkBrush(fill))
        else:
            item.setFillLevel(None)
            item.setBrush(None)
        bar = self._bar_items.get(curve.id)
        if bar is not None:
            bar.setOpts(
                brush=pg.mkBrush(color),
                pen=pg.mkPen(
                    color.darker(130),
                    width=0.8 * self._preset_line_scale,
                ),
            )
            bar.setVisible(curve.visible)
        error = self._error_items.get(curve.id)
        if error is not None:
            error.setOpts(
                pen=pg.mkPen(
                    color, width=max(1.0, self._preset_line_scale)
                )
            )
            error.setVisible(curve.visible)
        was_visible = self._visible_state.get(curve.id)
        if was_visible is not None and was_visible != curve.visible:
            self._last_key = None
            self._schedule_refresh()
        self._visible_state[curve.id] = curve.visible
        item.setVisible(curve.visible)
        item.setZValue(10 if curve.id == self._selected else 0)
        self._curves[curve.id] = curve
        groups = self._interval_items.get(curve.id)
        if groups is not None:
            for region in groups["regions"]:
                region.setVisible(curve.visible)
            for overlay, _lod in groups["overlays"]:
                overlay.setVisible(curve.visible)
            for marker in groups["markers"]:
                marker.setVisible(curve.visible)

    def set_selected(self, curve_id: str | None) -> None:
        self._selected = curve_id
        for cid, item in self._items.items():
            item.setZValue(10 if cid == curve_id else 0)
        self._style_intervals()

    def set_active_interval(self, interval_id: str | None) -> None:
        """Remember which interval owns the single visible selection box."""
        self._active_interval_id = interval_id

    @property
    def selected_curve(self) -> str | None:
        return self._selected

    @property
    def mode(self) -> str:
        return self._mode

    # -------------------------------------------------------------------- view
    def set_mode(self, mode: str) -> None:
        self._mode = mode if mode in MODES else MODE_PAN
        if self._mode == MODE_BOX:
            self._view_box.setMouseMode(pg.ViewBox.RectMode)
            self._plot.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self._view_box.setMouseMode(pg.ViewBox.PanMode)
            self._plot.setCursor(
                Qt.CursorShape.CrossCursor
                if self._mode
                in {MODE_CROSSHAIR, MODE_INTERVAL, MODE_STATS, MODE_ANNOTATION}
                else Qt.CursorShape.OpenHandCursor
            )
        drag_mode = self._mode in {MODE_INTERVAL, MODE_STATS, MODE_ANNOTATION}
        self._view_box.setMouseEnabled(not drag_mode, not drag_mode)
        if self._mode not in {MODE_INTERVAL, MODE_STATS}:
            self._cancel_interval_drag()
        if self._mode != MODE_ANNOTATION:
            self._cancel_annotation_drag()
        if self._mode != MODE_CROSSHAIR:
            self._hide_crosshair()
        if self._mode == MODE_INTERVAL and self._selected is None:
            self.statusMessage.emit(
                "区间模式 · 请先在左侧选择一条曲线，再沿曲线拖拽创建区间"
            )
        elif self._mode == MODE_STATS:
            self.statusMessage.emit(
                "区间统计 · 在绘图区拖拽 X 范围，统计所有可见曲线"
            )
        elif self._mode == MODE_ANNOTATION:
            self.statusMessage.emit(
                "移动标注 · 拖拽文本、峰标注线或图形标注调整位置"
            )

    def zoom_in(self) -> None:
        self._zoom(0.8)

    def zoom_out(self) -> None:
        self._zoom(1.25)

    def _zoom(self, factor: float) -> None:
        _, y_auto = self._view_box.autoRangeEnabled()
        self._view_box.scaleBy((factor, 1.0 if y_auto else factor))

    def reset_view(self) -> None:
        self._fit_all()

    def _fit_all(self) -> None:
        visible = [
            curve
            for curve in self._curves.values()
            if curve.visible and curve.n_points > 0
        ]
        if not visible:
            return
        ranges: list[tuple[float, float]] = []
        for curve in visible:
            if curve.plot_kind == "histogram":
                values = np.asarray(curve.y, dtype=np.float64)
                values = values[np.isfinite(values)]
                if values.size:
                    ranges.append(
                        (float(np.min(values)), float(np.max(values)))
                    )
                continue
            bounds = curve.x_range
            if bounds is not None:
                ranges.append(bounds)
        if not ranges:
            return
        x_min = min(item[0] for item in ranges)
        x_max = max(item[1] for item in ranges)

        if self._x_log:
            positives = [
                value
                for value in (self._positive_x_min(curve) for curve in visible)
                if value is not None
            ]
            if not positives:
                return
            low = math.log10(min(positives))
            high = math.log10(x_max) if x_max > 0 else low + 1.0
        else:
            low, high = x_min, x_max

        if not math.isfinite(low) or not math.isfinite(high):
            return
        if high <= low:
            high = low + 1.0
        self._view_box.setXRange(low, high, padding=0.02)
        self._view_box.enableAutoRange(axis=pg.ViewBox.YAxis)
        if any(curve.y_axis == "right" for curve in visible):
            self._right_view.enableAutoRange(axis=pg.ViewBox.YAxis)
        try:
            self._view_box.updateAutoRange()
            if self._right_view.isVisible():
                self._right_view.updateAutoRange()
        except Exception:
            pass
        self._last_key = None
        self._refresh_lod(force=True)
        self._emit_current_range()

    def set_log_axes(self, x_log: bool, y_log: bool) -> None:
        if x_log == self._x_log and y_log == self._y_log:
            return
        self._x_log = bool(x_log)
        self._y_log = bool(y_log)
        self._plot_item.setLogMode(x=self._x_log, y=self._y_log)
        self._last_key = None
        self._fit_all()

    def set_axis_titles(self, x_title: str, y_title: str) -> None:
        self._x_title = x_title or "X"
        self._y_title = y_title or "Y"
        label_color = plot_colors(self._theme)["label"]
        self._plot_item.setLabel(
            "bottom", self._x_title, color=label_color
        )
        self._plot_item.setLabel("left", self._y_title, color=label_color)

    def set_axis_style(
        self, grid: bool, minor: bool, direction: str, density: str
    ) -> None:
        self._grid_visible = bool(grid)
        self._minor_ticks = bool(minor)
        self._tick_direction = str(direction)
        self._tick_density = str(density)
        tick_length = self._tick_length_value()
        tick_density = _TICK_DENSITY.get(density, 1.0)
        max_level = 2 if minor else 0
        for name in ("bottom", "left"):
            axis = self._plot_item.getAxis(name)
            axis.setStyle(maxTickLevel=max_level, tickLength=tick_length)
            axis.setTickDensity(tick_density)
        self._plot_item.showGrid(
            x=grid,
            y=grid,
            alpha=plot_colors(self._theme)["grid_alpha"]
            * self._preset_grid_scale,
        )

    def _tick_length_value(self) -> int:
        if self._tick_direction == "none":
            return 0
        magnitude = int(round(self._preset_tick_length))
        return magnitude if self._tick_direction == "in" else -magnitude

    def apply_preset_style(
        self,
        *,
        line_scale: float = 1.0,
        spine_width: float = 0.8,
        tick_length: float = 3.5,
        grid_scale: float = 1.0,
    ) -> None:
        """Apply a publication preset to the interactive canvas immediately."""
        self._preset_line_scale = max(0.1, float(line_scale))
        self._preset_spine_width = max(0.1, float(spine_width))
        self._preset_tick_length = max(0.0, float(tick_length))
        self._preset_grid_scale = max(0.0, float(grid_scale))
        colors = plot_colors(self._theme)
        for name in ("left", "bottom", "right"):
            axis = self._plot_item.getAxis(name)
            axis.setPen(
                pg.mkPen(colors["border"], width=self._preset_spine_width)
            )
        self.set_axis_style(
            self._grid_visible,
            self._minor_ticks,
            self._tick_direction,
            self._tick_density,
        )
        for curve in list(self._curves.values()):
            self.apply_curve_style(curve)
        self._style_intervals()

    def set_legend_visible(self, visible: bool) -> None:
        self._legend_visible = bool(visible)
        self._legend.setVisible(bool(visible))

    # ------------------------------------------------------------- annotations
    def _clear_annotations(self) -> None:
        for container, item in self._annotation_items:
            try:
                container.removeItem(item)
            except Exception:
                continue
        self._annotation_items = []

    def _annotation_text_fill(self) -> tuple[int, int, int, int]:
        if self._theme == "light":
            return (255, 255, 255, 225)
        return (10, 14, 20, 190)

    def set_annotations(self, annotations) -> None:
        self._annotations = [
            dict(item) for item in (annotations or []) if isinstance(item, dict)
        ]
        self._clear_annotations()
        for item in self._annotations:
            kind = str(item.get("type") or "")
            color = str(item.get("color") or ORANGE)
            try:
                if kind == "text":
                    text = pg.TextItem(
                        str(item.get("text") or ""),
                        color=color,
                        anchor=(0.0, 0.5),
                        fill=pg.mkBrush(*self._annotation_text_fill()),
                    )
                    text.setPos(
                        float(item.get("x", 0.0)),
                        float(item.get("y", 0.0)),
                    )
                    text.setZValue(30)
                    self._plot_item.addItem(text, ignoreBounds=True)
                    self._annotation_items.append((self._plot_item, text))
                elif kind in {"hline", "vline"}:
                    line = pg.InfiniteLine(
                        pos=(
                            float(item.get("y", 0.0))
                            if kind == "hline"
                            else float(item.get("x", 0.0))
                        ),
                        angle=0 if kind == "hline" else 90,
                        movable=False,
                        pen=pg.mkPen(color, width=1.0, style=Qt.PenStyle.DashLine),
                    )
                    line.setZValue(25)
                    self._plot_item.addItem(line, ignoreBounds=True)
                    self._annotation_items.append((self._plot_item, line))
                elif kind == "peak":
                    x = float(item.get("x", 0.0))
                    y = float(item.get("y", 0.0))
                    text_dx = float(item.get("text_dx", 0.0) or 0.0)
                    text_dy = float(item.get("text_dy", 0.0) or 0.0)
                    for angle, pos in ((90, x), (0, y)):
                        line = pg.InfiniteLine(
                            pos=pos,
                            angle=angle,
                            movable=False,
                            pen=pg.mkPen(
                                color,
                                width=0.9,
                                style=Qt.PenStyle.DashLine,
                            ),
                        )
                        line.setZValue(24)
                        self._plot_item.addItem(line, ignoreBounds=True)
                        self._annotation_items.append((self._plot_item, line))
                    text = pg.TextItem(
                        str(item.get("text") or ""),
                        color=color,
                        anchor=(
                            (0.0, 1.0) if text_dx >= 0 else (1.0, 1.0)
                        ),
                        fill=pg.mkBrush(*self._annotation_text_fill()),
                    )
                    text.setPos(x + text_dx, y + text_dy)
                    text.setZValue(30)
                    self._plot_item.addItem(text, ignoreBounds=True)
                    self._annotation_items.append((self._plot_item, text))
                elif kind == "arrow":
                    x1 = float(item.get("x1", 0.0))
                    y1 = float(item.get("y1", 0.0))
                    x2 = float(item.get("x2", 0.0))
                    y2 = float(item.get("y2", 0.0))
                    shaft = pg.PlotDataItem(
                        [x1, x2], [y1, y2], pen=pg.mkPen(color, width=1.2)
                    )
                    shaft.setZValue(26)
                    self._plot_item.addItem(shaft, ignoreBounds=True)
                    self._annotation_items.append((self._plot_item, shaft))
                    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
                    head = pg.ArrowItem(
                        pos=(x2, y2),
                        angle=angle,
                        headLen=10,
                        tipAngle=28,
                        brush=pg.mkBrush(color),
                        pen=pg.mkPen(color),
                    )
                    head.setZValue(27)
                    self._plot_item.addItem(head, ignoreBounds=True)
                    self._annotation_items.append((self._plot_item, head))
                elif kind in {"rect", "ellipse"}:
                    rect = QRectF(
                        float(item.get("x", 0.0)),
                        float(item.get("y", 0.0)),
                        float(item.get("width", 1.0)),
                        float(item.get("height", 1.0)),
                    )
                    if rect.width() == 0 or rect.height() == 0:
                        continue
                    if kind == "rect":
                        shape = QGraphicsRectItem(rect)
                    else:
                        shape = QGraphicsEllipseItem(rect)
                    shape.setPen(QPen(QColor(color), 1.2))
                    shape.setBrush(QBrush(Qt.BrushStyle.NoBrush))
                    shape.setZValue(25)
                    self._view_box.addItem(shape, ignoreBounds=True)
                    self._annotation_items.append((self._view_box, shape))
            except Exception:
                continue

    @property
    def annotations(self) -> list[dict]:
        return [dict(item) for item in self._annotations]

    def apply_view_state(self, state: dict) -> None:
        """Restore axis, legend and view-range settings from a project."""
        if not isinstance(state, dict):
            return
        self.set_axis_titles(
            str(state.get("x_title") or "X"),
            str(state.get("y_title") or "Y"),
        )
        self.set_axis_style(
            bool(state.get("grid", True)),
            bool(state.get("minor", True)),
            str(state.get("tick_direction") or "in"),
            str(state.get("tick_density") or "standard"),
        )
        self.set_legend_visible(bool(state.get("legend", True)))
        self.set_annotations(state.get("annotations") or [])
        self.set_log_axes(bool(state.get("x_log")), bool(state.get("y_log")))
        self.set_view_range(state.get("xlim"), state.get("ylim"))

    def set_view_range(self, xlim, ylim) -> None:
        """Restore a saved viewport; log axes expect data-space limits."""
        try:
            x_low, x_high = float(xlim[0]), float(xlim[1])
            y_low, y_high = float(ylim[0]), float(ylim[1])
        except (TypeError, ValueError, IndexError):
            return
        if not all(
            math.isfinite(value) for value in (x_low, x_high, y_low, y_high)
        ):
            return
        if x_high <= x_low or y_high <= y_low:
            return
        if self._x_log:
            if x_low <= 0:
                return
            x_low, x_high = math.log10(x_low), math.log10(x_high)
        if self._y_log:
            if y_low <= 0:
                return
            y_low, y_high = math.log10(y_low), math.log10(y_high)
        self._view_box.setRange(
            xRange=(x_low, x_high), yRange=(y_low, y_high), padding=0
        )
        self._last_key = None
        self._refresh_lod(force=True)
        self._emit_current_range()

    def export_state(self) -> dict:
        """Snapshot current axis/legend settings for the export renderer."""
        (x_low, x_high), (y_low, y_high) = self._view_box.viewRange()
        if self._x_log:
            x_low, x_high = 10.0 ** float(x_low), 10.0 ** float(x_high)
        if self._y_log:
            y_low, y_high = 10.0 ** float(y_low), 10.0 ** float(y_high)
        return {
            "x_title": self._x_title,
            "y_title": self._y_title,
            "x_log": self._x_log,
            "y_log": self._y_log,
            "grid": self._grid_visible,
            "minor": self._minor_ticks,
            "tick_direction": self._tick_direction,
            "tick_density": self._tick_density,
            "legend": self._legend_visible,
            "mode": self._mode,
            "xlim": (float(x_low), float(x_high)),
            "ylim": (float(y_low), float(y_high)),
            "annotations": [dict(item) for item in self._annotations],
        }

    # ------------------------------------------------------------- decimation
    def _schedule_refresh(self, *_args) -> None:
        # Throttle instead of debounce: keep repainting while the user drags.
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _visible_x(self) -> tuple[float, float]:
        (low, high), _ = self._view_box.viewRange()
        if self._x_log:
            return 10.0 ** float(low), 10.0 ** float(high)
        return float(low), float(high)

    def _visible_y(self) -> tuple[float, float]:
        _, (low, high) = self._view_box.viewRange()
        if self._y_log:
            return 10.0 ** float(low), 10.0 ** float(high)
        return float(low), float(high)

    def _emit_current_range(self) -> None:
        x_low, x_high = self._visible_x()
        y_low, y_high = self._visible_y()
        if not all(
            math.isfinite(value)
            for value in (x_low, x_high, y_low, y_high)
        ):
            return
        self.viewRangeChanged.emit(
            float(x_low), float(x_high), float(y_low), float(y_high)
        )

    def _refresh_lod(self, force: bool = False) -> None:
        if not self._items:
            return
        x_min, x_max = self._visible_x()
        if not (math.isfinite(x_min) and math.isfinite(x_max)):
            return
        if x_max < x_min:
            x_min, x_max = x_max, x_min
        width = max(64, int(self._plot.width()))
        max_points = min(MAX_POINTS_PER_CURVE, width * POINTS_PER_PIXEL)
        key = (x_min, x_max, width, self._x_log)
        if not force and key == self._last_key:
            return
        self._last_key = key

        empty_x = np.empty(0, dtype=np.float64)
        empty_y = np.empty(0, dtype=np.float64)
        for curve_id, curve in self._curves.items():
            item = self._items.get(curve_id)
            if item is None:
                continue
            if curve.plot_kind != "curve":
                item.setData(x=empty_x, y=empty_y)
                self._rendered_points[curve_id] = 0
                self._refresh_interval_overlays(curve_id, x_min, x_max, max_points)
                continue
            if not curve.visible:
                item.setData(x=empty_x, y=empty_y)
                self._rendered_points[curve_id] = 0
                self._refresh_interval_overlays(curve_id, x_min, x_max, max_points)
                continue
            xs, ys = self._lods[curve_id].decimate(x_min, x_max, max_points)
            item.setData(x=xs, y=ys)
            self._rendered_points[curve_id] = int(xs.size)
            self._refresh_interval_overlays(curve_id, x_min, x_max, max_points)
        self._emit_current_range()

    def _refresh_interval_overlays(
        self,
        curve_id: str,
        x_min: float,
        x_max: float,
        max_points: int,
    ) -> None:
        groups = self._interval_items.get(curve_id)
        if not groups:
            return
        visible = self._curves[curve_id].visible
        empty = np.empty(0, dtype=np.float64)
        for overlay, lod in groups["overlays"]:
            if not visible:
                overlay.setData(x=empty, y=empty)
                continue
            xs, ys = lod.decimate(x_min, x_max, max_points)
            overlay.setData(x=xs, y=ys)
        for marker in groups["markers"]:
            marker.setVisible(visible)

    # --------------------------------------------------------------- intervals
    @staticmethod
    def _curve_interval_signature(curve: Curve) -> tuple:
        return tuple(
            (
                interval.id,
                interval.x_start,
                interval.x_end,
                id(interval.processed_data),
                id(interval.markers),
                len(interval.operation_history),
            )
            for interval in curve.intervals
        )

    def refresh_intervals(self, curve: Curve) -> None:
        """Rebuild shading, processed overlays and peak markers for a curve."""
        self._curves[curve.id] = curve
        if curve.id not in self._items:
            self._interval_signature.pop(curve.id, None)
            return
        self._sync_intervals(curve, refresh=True)

    def _clear_interval_items(self, curve_id: str) -> None:
        groups = self._interval_items.pop(curve_id, None)
        if not groups:
            return
        for region in groups["regions"]:
            self._plot_item.removeItem(region)
        view = groups.get("view", self._plot_item)
        for overlay, _lod in groups["overlays"]:
            self._remove_from_view(view, overlay)
        for marker in groups["markers"]:
            self._remove_from_view(view, marker)

    def _sync_intervals(self, curve: Curve, *, refresh: bool) -> None:
        self._clear_interval_items(curve.id)
        regions: list[pg.LinearRegionItem] = []
        overlays: list[tuple[pg.PlotDataItem, CurveLod]] = []
        markers: list[pg.ScatterPlotItem] = []
        selected = curve.id == self._selected
        color = QColor(curve.color)
        view = self._target_view(curve)
        active_id = self._active_interval_id
        if curve.intervals and active_id not in {
            interval.id for interval in curve.intervals
        }:
            active_id = curve.intervals[-1].id

        for interval in curve.intervals:
            low, high = interval.bounds
            fill = QColor(color)
            fill.setAlpha(46 if selected else 18)
            border = QColor(color)
            border.setAlpha(180 if selected else 70)
            region = pg.LinearRegionItem(
                values=(low, high),
                orientation="vertical",
                movable=False,
                brush=pg.mkBrush(fill),
                pen=pg.mkPen(border, width=1, style=Qt.PenStyle.DashLine),
            )
            region.setZValue(-20)
            region.setVisible(curve.visible and interval.id == active_id)
            tooltip = [f"区间 X {low:.6g} – {high:.6g}"]
            if interval.processed_data is not None:
                tooltip.append("已处理曲线")
            if interval.markers is not None:
                tooltip.append(f"{interval.peak_count} 个峰标记")
            region.setToolTip("\n".join(tooltip))
            self._plot_item.addItem(region, ignoreBounds=True)
            regions.append(region)

            if interval.processed_data is not None:
                px, py = interval.processed_data
                if px.size:
                    overlay = pg.PlotDataItem(
                        pen=self._processed_pen(color, selected)
                    )
                    overlay.setDownsampling(auto=False)
                    overlay.setClipToView(False)
                    overlay.setZValue(12)
                    overlay.setVisible(curve.visible)
                    self._add_to_view(view, overlay)
                    overlays.append((overlay, CurveLod(px, py)))

            if interval.markers is not None and interval.markers[0].size:
                mx, my = interval.markers
                marker = pg.ScatterPlotItem(
                    x=mx,
                    y=my,
                    size=8 if selected else 6,
                    symbol="o",
                    pen=pg.mkPen(
                        plot_colors(self._theme)["background"], width=1
                    ),
                    brush=pg.mkBrush(ORANGE),
                    pxMode=True,
                )
                marker.setZValue(14)
                marker.setVisible(curve.visible)
                self._add_to_view(view, marker)
                markers.append(marker)

        self._interval_items[curve.id] = {
            "regions": regions,
            "overlays": overlays,
            "markers": markers,
            "view": view,
        }
        self._interval_signature[curve.id] = self._curve_interval_signature(curve)
        if refresh:
            self._last_key = None
            self._refresh_lod(force=True)

    def _processed_pen(self, color: QColor, selected: bool) -> QPen:
        """A dashed, high-contrast pen that makes processed overlays obvious."""
        base = QColor(color)
        base = base.darker(125) if self._theme == "light" else base.lighter(150)
        return pg.mkPen(
            base,
            width=(2.2 if selected else 1.7) * self._preset_line_scale,
            style=Qt.PenStyle.DashLine,
        )

    def _style_intervals(self) -> None:
        for curve_id, groups in self._interval_items.items():
            curve = self._curves.get(curve_id)
            if curve is None:
                continue
            selected = curve_id == self._selected
            color = QColor(curve.color)
            fill = QColor(color)
            fill.setAlpha(46 if selected else 18)
            border = QColor(color)
            border.setAlpha(180 if selected else 70)
            for region in groups["regions"]:
                region.setBrush(pg.mkBrush(fill))
                for line in region.lines:
                    line.setPen(
                        pg.mkPen(
                            border,
                            width=1,
                            style=Qt.PenStyle.DashLine,
                        )
                    )
            for overlay, _lod in groups["overlays"]:
                overlay.setPen(self._processed_pen(color, selected))
            for marker in groups["markers"]:
                marker.setSize(8 if selected else 6)

    # ------------------------------------------------------- interval dragging
    def eventFilter(self, obj, event) -> bool:
        if obj is not self._plot.viewport():
            return super().eventFilter(obj, event)
        if self._mode == MODE_ANNOTATION:
            handled = self._filter_annotation_event(event)
            if handled is not None:
                return handled
            return super().eventFilter(obj, event)
        if self._mode not in {
            MODE_INTERVAL,
            MODE_STATS,
        }:
            return super().eventFilter(obj, event)

        event_type = event.type()
        if (
            event_type == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        ):
            x = self._event_x(event)
            if x is None:
                return super().eventFilter(obj, event)
            if self._mode == MODE_INTERVAL and (
                self._selected is None or self._selected not in self._items
            ):
                self.statusMessage.emit(
                    "请先在左侧选择一条曲线，再拖拽创建区间"
                )
                return True
            if self._mode == MODE_STATS and not self._items:
                self.statusMessage.emit("暂无曲线 · 无法统计区间")
                return True
            self._drag_kind = self._mode
            self._begin_interval_drag(x)
            return True
        if event_type == QEvent.Type.MouseMove and self._drag_active:
            x = self._event_x(event)
            if x is not None:
                self._update_interval_drag(x)
            return True
        if (
            event_type == QEvent.Type.MouseButtonRelease
            and self._drag_active
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._finish_interval_drag()
            return True
        return super().eventFilter(obj, event)

    def _event_x(self, event) -> float | None:
        scene_pos = self._plot.mapToScene(event.position().toPoint())
        if not self._view_box.sceneBoundingRect().contains(scene_pos):
            return None
        view_pos = self._view_box.mapSceneToView(scene_pos)
        value = float(view_pos.x())
        return 10.0 ** value if self._x_log else value

    def _visible_width(self) -> float:
        low, high = self._visible_x()
        width = abs(high - low)
        return width if width > 0 else 1.0

    def _begin_interval_drag(self, x: float) -> None:
        self._cancel_interval_drag()
        self._drag_start = x
        self._drag_active = True
        width = max(self._visible_width() * 0.002, 1e-12)
        region = pg.LinearRegionItem(
            values=(x, x + width),
            orientation="vertical",
            movable=False,
            brush=pg.mkBrush(88, 166, 255, 48),
            pen=pg.mkPen(ACCENT, width=1, style=Qt.PenStyle.DashLine),
        )
        region.setZValue(30)
        self._plot_item.addItem(region, ignoreBounds=True)
        self._drag_region = region

    def _update_interval_drag(self, x: float) -> None:
        if self._drag_region is None or self._drag_start is None:
            return
        low, high = sorted((self._drag_start, x))
        if high - low <= 0:
            high = low + max(self._visible_width() * 0.0001, 1e-12)
        self._drag_region.setRegion((low, high))

    def _finish_interval_drag(self) -> None:
        region = self._drag_region
        start = self._drag_start
        self._drag_region = None
        self._drag_start = None
        self._drag_active = False
        if region is None or start is None:
            return
        low, high = region.getRegion()
        self._plot_item.removeItem(region)
        low, high = sorted((float(low), float(high)))
        if not (math.isfinite(low) and math.isfinite(high)):
            return
        if high - low < self._visible_width() * 0.002:
            self.statusMessage.emit("区间过窄 · 请拖拽更长的 X 范围")
            return
        if self._drag_kind == MODE_STATS:
            self.regionStatistics.emit(low, high)
        else:
            self.intervalCreated.emit(low, high)

    def _cancel_interval_drag(self) -> None:
        if self._drag_region is not None:
            self._plot_item.removeItem(self._drag_region)
        self._drag_region = None
        self._drag_start = None
        self._drag_active = False

    # ------------------------------------------------------ annotation dragging
    def _filter_annotation_event(self, event) -> bool | None:
        event_type = event.type()
        if event_type not in {
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonRelease,
        }:
            return None
        scene_pos = self._plot.mapToScene(event.position().toPoint())
        inside = self._view_box.sceneBoundingRect().contains(scene_pos)
        if event_type == QEvent.Type.MouseButtonPress:
            if event.button() != Qt.MouseButton.LeftButton or not inside:
                return None
            index = self._annotation_hit_index(scene_pos)
            data = self._scene_to_data(scene_pos)
            if index is None or data is None:
                self.statusMessage.emit(
                    "移动标注 · 请拖拽已有标注（文本、峰标注线或图形）"
                )
                return True
            self._annotation_drag_index = index
            self._annotation_drag_last = data
            self._annotation_drag_moved = False
            self._plot.setCursor(Qt.CursorShape.ClosedHandCursor)
            return True
        if event_type == QEvent.Type.MouseMove:
            if self._annotation_drag_index is not None:
                data = self._scene_to_data(scene_pos)
                if data is not None and self._annotation_drag_last is not None:
                    dx = data[0] - self._annotation_drag_last[0]
                    dy = data[1] - self._annotation_drag_last[1]
                    if self._translate_annotation(
                        self._annotation_drag_index, dx, dy
                    ):
                        self._annotation_drag_last = data
                        self._annotation_drag_moved = True
                return True
            if inside:
                hit = self._annotation_hit_index(scene_pos) is not None
                self._plot.setCursor(
                    Qt.CursorShape.SizeAllCursor
                    if hit
                    else Qt.CursorShape.CrossCursor
                )
            return None
        if (
            event_type == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
            and self._annotation_drag_index is not None
        ):
            self._finish_annotation_drag()
            return True
        return None

    def _scene_to_data(self, scene_pos) -> tuple[float, float] | None:
        if not self._view_box.sceneBoundingRect().contains(scene_pos):
            return None
        view_pos = self._view_box.mapSceneToView(scene_pos)
        x = float(view_pos.x())
        y = float(view_pos.y())
        if self._x_log:
            x = 10.0 ** x
        if self._y_log:
            y = 10.0 ** y
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        return x, y

    def _data_to_scene(self, x: float, y: float) -> QPointF | None:
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        if self._x_log and x <= 0:
            return None
        if self._y_log and y <= 0:
            return None
        view_x = math.log10(x) if self._x_log else x
        view_y = math.log10(y) if self._y_log else y
        return self._view_box.mapViewToScene(QPointF(view_x, view_y))

    @staticmethod
    def _segment_distance(
        px: float,
        py: float,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
    ) -> float:
        dx = x2 - x1
        dy = y2 - y1
        if dx == 0 and dy == 0:
            return math.hypot(px - x1, py - y1)
        t = ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)
        t = max(0.0, min(1.0, t))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    def _annotation_hit_index(
        self, scene_pos, threshold: float = 14.0
    ) -> int | None:
        """Return the annotation whose on-screen shape is nearest the cursor."""
        px = float(scene_pos.x())
        py = float(scene_pos.y())
        best_index: int | None = None
        best_distance = threshold
        x_center = sum(self._visible_x()) * 0.5
        y_center = sum(self._visible_y()) * 0.5
        for index, item in enumerate(self._annotations):
            kind = str(item.get("type") or "")
            distance: float | None = None
            if kind in {"text", "peak"}:
                x = float(item.get("x", 0.0))
                y = float(item.get("y", 0.0))
                if kind == "peak":
                    x += float(item.get("text_dx", 0.0) or 0.0)
                    y += float(item.get("text_dy", 0.0) or 0.0)
                anchor = self._data_to_scene(x, y)
                if anchor is None:
                    continue
                distance = math.hypot(px - anchor.x(), py - anchor.y())
            elif kind in {"hline", "vline"}:
                if kind == "hline":
                    point = self._data_to_scene(
                        x_center, float(item.get("y", 0.0))
                    )
                    if point is not None:
                        distance = abs(py - point.y())
                else:
                    point = self._data_to_scene(
                        float(item.get("x", 0.0)), y_center
                    )
                    if point is not None:
                        distance = abs(px - point.x())
            elif kind == "arrow":
                start = self._data_to_scene(
                    float(item.get("x1", 0.0)), float(item.get("y1", 0.0))
                )
                end = self._data_to_scene(
                    float(item.get("x2", 0.0)), float(item.get("y2", 0.0))
                )
                if start is not None and end is not None:
                    distance = self._segment_distance(
                        px, py, start.x(), start.y(), end.x(), end.y()
                    )
            elif kind in {"rect", "ellipse"}:
                width = float(item.get("width", 0.0))
                height = float(item.get("height", 0.0))
                if width == 0 or height == 0:
                    continue
                corner_a = self._data_to_scene(
                    float(item.get("x", 0.0)), float(item.get("y", 0.0))
                )
                corner_b = self._data_to_scene(
                    float(item.get("x", 0.0)) + width,
                    float(item.get("y", 0.0)) + height,
                )
                if corner_a is None or corner_b is None:
                    continue
                rect = QRectF(corner_a, corner_b).normalized()
                if rect.adjusted(-2.0, -2.0, 2.0, 2.0).contains(scene_pos):
                    distance = 0.0
                else:
                    dx = max(rect.left() - px, 0.0, px - rect.right())
                    dy = max(rect.top() - py, 0.0, py - rect.bottom())
                    distance = math.hypot(dx, dy)
            if distance is not None and distance < best_distance:
                best_distance = distance
                best_index = index
        return best_index

    def _translate_annotation(self, index: int, dx: float, dy: float) -> bool:
        if not 0 <= index < len(self._annotations):
            return False
        if not (math.isfinite(dx) and math.isfinite(dy)):
            return False
        if dx == 0 and dy == 0:
            return False
        item = dict(self._annotations[index])
        kind = str(item.get("type") or "")
        if kind in {"text", "rect", "ellipse"}:
            item["x"] = float(item.get("x", 0.0)) + dx
            item["y"] = float(item.get("y", 0.0)) + dy
        elif kind == "peak":
            item["text_dx"] = float(item.get("text_dx", 0.0) or 0.0) + dx
            item["text_dy"] = float(item.get("text_dy", 0.0) or 0.0) + dy
        elif kind == "hline":
            item["y"] = float(item.get("y", 0.0)) + dy
        elif kind == "vline":
            item["x"] = float(item.get("x", 0.0)) + dx
        elif kind == "arrow":
            for key, delta in (("x1", dx), ("x2", dx), ("y1", dy), ("y2", dy)):
                item[key] = float(item.get(key, 0.0)) + delta
        else:
            return False
        self._annotations[index] = item
        self.set_annotations(self._annotations)
        return True

    def _finish_annotation_drag(self) -> None:
        was_dragging = self._annotation_drag_index is not None
        moved = self._annotation_drag_moved
        self._annotation_drag_index = None
        self._annotation_drag_last = None
        self._annotation_drag_moved = False
        self._plot.setCursor(Qt.CursorShape.CrossCursor)
        if was_dragging and moved:
            self.annotationsChanged.emit()

    def _cancel_annotation_drag(self) -> None:
        moved = self._annotation_drag_moved
        self._annotation_drag_index = None
        self._annotation_drag_last = None
        self._annotation_drag_moved = False
        if moved:
            self.annotationsChanged.emit()

    # -------------------------------------------------------------------- log
    def _positive_x_min(self, curve: Curve) -> float | None:
        if curve.id not in self._positive_min:
            positive = curve.x[curve.x > 0]
            self._positive_min[curve.id] = (
                float(np.min(positive)) if positive.size else None
            )
        return self._positive_min[curve.id]

    # --------------------------------------------------------------- crosshair
    def _hide_crosshair(self) -> None:
        self._vline.setVisible(False)
        self._hline.setVisible(False)
        self._readout.setVisible(False)

    def _on_mouse_moved(self, scene_pos) -> None:
        if self._mode != MODE_CROSSHAIR or not self._items:
            return
        if not self._plot.sceneBoundingRect().contains(scene_pos):
            self._hide_crosshair()
            return

        view_pos = self._view_box.mapSceneToView(scene_pos)
        raw_x = 10.0 ** view_pos.x() if self._x_log else view_pos.x()
        raw_y = 10.0 ** view_pos.y() if self._y_log else view_pos.y()
        self._vline.setPos(view_pos.x())
        self._hline.setPos(view_pos.y())
        lines = [f"X  {raw_x:.5g}", f"Y  {raw_y:.5g}"]
        shown = 0
        for curve in self._curves.values():
            if shown >= 8:
                break
            if not curve.visible or curve.plot_kind != "curve" or curve.x.size == 0:
                continue
            xs = curve.x
            if xs.size >= 2 and np.all(xs[1:] >= xs[:-1]):
                index = int(np.searchsorted(xs, raw_x))
                index = min(max(index, 0), xs.size - 1)
                if index > 0 and abs(xs[index - 1] - raw_x) < abs(xs[index] - raw_x):
                    index -= 1
            else:
                index = int(np.argmin(np.abs(xs - raw_x)))
            label = curve.name
            if len(label) > 22:
                label = label[:21] + "…"
            lines.append(f"{label}:  {float(curve.y[index]):.5g}")
            shown += 1
        self._readout.setText("\n".join(lines))
        self._readout.setPos(view_pos)
        self._vline.setVisible(True)
        self._hline.setVisible(True)
        self._readout.setVisible(True)

    def _on_scene_clicked(self, event) -> None:
        if event.double() and self._plot.sceneBoundingRect().contains(event.scenePos()):
            self._fit_all()

    # ------------------------------------------------------------------ helpers
    def curve_count(self) -> int:
        return len(self._items)

    def has_curve(self, curve_id: str) -> bool:
        return curve_id in self._items
