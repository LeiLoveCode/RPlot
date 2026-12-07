"""Central plot canvas: empty state plus the interactive pyqtgraph view."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from ..app.i18n import apply_language, current_language, trf
from ..app.theme import ACCENT, plot_colors
from ..data.curve import Curve
from ..data.model import SUPPORTED_SUFFIXES
from .icons import illustration_pixmap, make_icon
from .plot_view import PlotView


class _EmptyView(QWidget):
    """Painted placeholder shown while no curve is loaded."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyPlotView")
        self._drag_active = False
        self._theme = "dark"
        self._backend_label = "OPENGL · 视口降采样"
        self._build_card()

    def _build_card(self) -> None:
        self._empty_card = QFrame(self)
        self._empty_card.setObjectName("EmptyStateCard")
        self._empty_card.setFixedWidth(460)

        card = QVBoxLayout(self._empty_card)
        card.setContentsMargins(28, 22, 28, 22)
        card.setSpacing(7)
        card.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        illustration = QLabel()
        illustration.setObjectName("EmptyIllustration")
        illustration.setFixedSize(320, 178)
        illustration.setAlignment(Qt.AlignmentFlag.AlignCenter)
        illustration.setPixmap(
            illustration_pixmap("empty-state", 320, 178)
        )
        card.addWidget(illustration, 0, Qt.AlignmentFlag.AlignHCenter)
        card.addSpacing(2)

        title = QLabel("拖入数据文件，开始绘制")
        title.setObjectName("EmptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.addWidget(title)
        self._empty_title = title

        subtitle = QLabel("支持 CSV · TSV · Excel · 百万级采样点")
        subtitle.setObjectName("EmptySubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        card.addWidget(subtitle)
        self._empty_subtitle = subtitle

        card.addSpacing(10)
        import_button = QPushButton("导入数据文件")
        import_button.setObjectName("PrimaryButton")
        import_button.setIcon(make_icon("file-plus", "#FFFFFF", 16))
        import_button.setCursor(Qt.CursorShape.PointingHandCursor)
        import_button.setMinimumHeight(34)
        import_button.setMinimumWidth(168)
        import_button.clicked.connect(self._request_import)
        card.addWidget(import_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self._import_button = import_button

        hint = QLabel("也可以将文件直接拖入窗口 · 滚轮缩放 · 拖拽平移")
        hint.setObjectName("EmptyHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.addWidget(hint)
        self._empty_hint = hint

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addStretch(1)
        root.addWidget(self._empty_card, 0, Qt.AlignmentFlag.AlignHCenter)
        root.addStretch(1)

    def _request_import(self) -> None:
        canvas = self.parentWidget()
        while canvas is not None and not isinstance(canvas, PlotCanvas):
            canvas = canvas.parentWidget()
        if isinstance(canvas, PlotCanvas):
            canvas.importRequested.emit()

    def set_dataset_summary(
        self, points: int, curves: int, memory_mb: float
    ) -> None:
        if curves <= 0:
            self.reset_summary()
            return
        self._empty_title.setText(trf("数据已就绪"))
        if current_language() == "zh":
            summary = f"{points:,} 点 · {curves} 条曲线 · {memory_mb:.1f} MB"
        else:
            summary = f"{points:,} points · {curves} curves · {memory_mb:.1f} MB"
        self._empty_subtitle.setText(summary)
        self._empty_hint.setText(
            trf("交互渲染已启用 · 曲线可在左侧查看")
        )
        self._import_button.setText(trf("继续导入数据"))

    def reset_summary(self) -> None:
        self._empty_title.setText(trf("拖入数据文件，开始绘制"))
        self._empty_subtitle.setText(
            trf("支持 CSV · TSV · Excel · 百万级采样点")
        )
        self._empty_hint.setText(
            trf("也可以将文件直接拖入窗口 · 滚轮缩放 · 拖拽平移")
        )
        self._import_button.setText(trf("导入数据文件"))

    def set_backend_label(self, label: str) -> None:
        self._backend_label = label
        self.update()

    def set_theme(self, theme: str) -> None:
        self._theme = "light" if theme == "light" else "dark"
        self.update()

    def set_drag_active(self, active: bool) -> None:
        if active == self._drag_active:
            return
        self._drag_active = active
        self._empty_card.setProperty("dragActive", active)
        style = self._empty_card.style()
        style.unpolish(self._empty_card)
        style.polish(self._empty_card)
        self._empty_card.update()

    # --------------------------------------------------------------- painting
    def paintEvent(self, event) -> None:
        colors = plot_colors(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(colors["empty_bg"]))

        card_rect = QRectF(self.rect()).adjusted(12, 12, -12, -12)
        card_path = QPainterPath()
        card_path.addRoundedRect(card_rect, 10, 10)
        painter.fillPath(card_path, QColor(colors["empty_card"]))
        painter.setPen(QPen(QColor(colors["subtle"]), 1))
        painter.drawPath(card_path)

        plot_rect = card_rect.adjusted(64, 38, -26, -46)
        if plot_rect.width() > 80 and plot_rect.height() > 60:
            self._paint_grid(painter, plot_rect)

        self._paint_chips(painter, card_rect)
        painter.end()

    def _paint_grid(self, painter: QPainter, plot_rect: QRectF) -> None:
        painter.save()
        painter.setClipRect(plot_rect)

        x_divisions = 10
        y_divisions = 4
        colors = plot_colors(self._theme)
        if self._theme == "light":
            minor_pen = QPen(QColor(87, 96, 106, 34), 1)
            major_pen = QPen(QColor(9, 105, 218, 46), 1)
        else:
            minor_pen = QPen(QColor(139, 148, 158, 22), 1)
            major_pen = QPen(QColor(88, 166, 255, 40), 1)

        for index in range(1, x_divisions):
            x = plot_rect.left() + plot_rect.width() * index / x_divisions
            painter.setPen(major_pen if index % 2 == 0 else minor_pen)
            painter.drawLine(
                QPointF(x, plot_rect.top()), QPointF(x, plot_rect.bottom())
            )
        for index in range(1, y_divisions):
            y = plot_rect.top() + plot_rect.height() * index / y_divisions
            painter.setPen(minor_pen)
            painter.drawLine(QPointF(plot_rect.left(), y), QPointF(plot_rect.right(), y))

        painter.restore()

        axis_pen = QPen(QColor(colors["border"]), 1)
        painter.setPen(axis_pen)
        painter.drawLine(plot_rect.bottomLeft(), plot_rect.bottomRight())
        painter.drawLine(plot_rect.topLeft(), plot_rect.bottomLeft())

        tick_pen = QPen(QColor(colors["axis_text"]), 1)
        label_font = QFont(self.font())
        label_font.setPixelSize(10)
        painter.setFont(label_font)

        for index in range(x_divisions + 1):
            x = plot_rect.left() + plot_rect.width() * index / x_divisions
            painter.setPen(tick_pen)
            painter.drawLine(
                QPointF(x, plot_rect.bottom()), QPointF(x, plot_rect.bottom() - 5)
            )
            if index % 2 == 0:
                painter.setPen(QColor(colors["axis_text"]))
                painter.drawText(
                    QRectF(x - 32, plot_rect.bottom() + 8, 64, 16),
                    Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                    f"{index / x_divisions:.1f}",
                )

        for index in range(1, y_divisions + 1):
            y = plot_rect.bottom() - plot_rect.height() * index / y_divisions
            painter.setPen(tick_pen)
            painter.drawLine(
                QPointF(plot_rect.left(), y), QPointF(plot_rect.left() + 5, y)
            )
            painter.setPen(QColor(colors["axis_text"]))
            painter.drawText(
                QRectF(plot_rect.left() - 44, y - 8, 36, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{index * 25}",
            )

    def _paint_chips(self, painter: QPainter, card_rect: QRectF) -> None:
        chip_font = QFont(self.font())
        chip_font.setPixelSize(9)
        chip_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(chip_font)

        colors = plot_colors(self._theme)
        self._draw_chip(
            painter,
            QPointF(card_rect.left() + 16, card_rect.top() + 12),
            trf("PLOT CANVAS · 交互视图"),
            colors["empty_hint"],
            (
                QColor(255, 255, 255, 220)
                if self._theme == "light"
                else QColor(22, 27, 34, 210)
            ),
            QColor(colors["subtle"]),
        )
        self._draw_chip(
            painter,
            QPointF(card_rect.right() - 16, card_rect.top() + 12),
            trf(self._backend_label),
            ACCENT,
            QColor(88, 166, 255, 24),
            QColor(88, 166, 255, 90),
            right_align=True,
        )

    @staticmethod
    def _draw_chip(
        painter: QPainter,
        anchor: QPointF,
        text: str,
        foreground: str,
        background: QColor,
        border: QColor,
        *,
        right_align: bool = False,
    ) -> None:
        metrics = QFontMetricsF(painter.font())
        width = metrics.horizontalAdvance(text) + 20
        height = 22.0
        left = anchor.x() - width if right_align else anchor.x()
        rect = QRectF(left, anchor.y(), width, height)

        painter.setPen(QPen(border, 1))
        painter.setBrush(background)
        painter.drawRoundedRect(rect, height / 2, height / 2)
        painter.setPen(QColor(foreground))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.setBrush(Qt.BrushStyle.NoBrush)


class PlotCanvas(QWidget):
    """Drop target that switches between the empty state and the plot view."""

    importRequested = Signal()
    fileDropped = Signal(list)
    intervalCreated = Signal(float, float)
    regionStatistics = Signal(float, float)
    viewRangeChanged = Signal(float, float, float, float)
    annotationsChanged = Signal()
    statusMessage = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PlotCanvas")
        self.setMinimumSize(420, 320)
        self.setAcceptDrops(True)

        self._empty_view = _EmptyView(self)
        self._plot_view = PlotView(self)
        self._plot_view.intervalCreated.connect(self.intervalCreated.emit)
        self._plot_view.regionStatistics.connect(self.regionStatistics.emit)
        self._plot_view.viewRangeChanged.connect(self.viewRangeChanged.emit)
        self._plot_view.annotationsChanged.connect(self.annotationsChanged.emit)
        self._plot_view.statusMessage.connect(self.statusMessage.emit)
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._empty_view)
        self._stack.addWidget(self._plot_view)
        self._stack.setCurrentWidget(self._empty_view)
        self._empty_view.set_backend_label(
            "OPENGL · 视口降采样"
            if self._plot_view.uses_opengl
            else "CPU · 视口降采样"
        )

    # ------------------------------------------------------------------ view
    @property
    def plot_view(self) -> PlotView:
        return self._plot_view

    @property
    def uses_opengl(self) -> bool:
        return self._plot_view.uses_opengl

    @property
    def backend_label(self) -> str:
        return self._plot_view.backend_label

    def export_state(self) -> dict:
        return self._plot_view.export_state()

    def apply_view_state(self, state: dict) -> None:
        self._plot_view.apply_view_state(state)

    def set_view_range(self, xlim, ylim) -> None:
        self._plot_view.set_view_range(xlim, ylim)

    @property
    def mode(self) -> str:
        return self._plot_view.mode

    def set_curves(self, curves: Iterable[Curve]) -> None:
        curve_list = list(curves)
        self._plot_view.set_curves(curve_list)
        self._stack.setCurrentWidget(
            self._plot_view if curve_list else self._empty_view
        )

    def set_selected(self, curve_id: str | None) -> None:
        self._plot_view.set_selected(curve_id)

    def set_active_interval(self, interval_id: str | None) -> None:
        self._plot_view.set_active_interval(interval_id)

    def apply_preset_style(
        self,
        *,
        line_scale: float = 1.0,
        spine_width: float = 0.8,
        tick_length: float = 3.5,
        grid_scale: float = 1.0,
    ) -> None:
        self._plot_view.apply_preset_style(
            line_scale=line_scale,
            spine_width=spine_width,
            tick_length=tick_length,
            grid_scale=grid_scale,
        )

    def refresh_intervals(self, curve: Curve) -> None:
        self._plot_view.refresh_intervals(curve)

    def apply_curve_style(self, curve: Curve) -> None:
        self._plot_view.apply_curve_style(curve)

    def set_annotations(self, annotations) -> None:
        self._plot_view.set_annotations(annotations)

    def set_theme(self, theme: str) -> None:
        self._plot_view.set_theme(theme)
        self._empty_view.set_theme(theme)

    def retranslate(self) -> None:
        apply_language(self)

    @property
    def annotations(self) -> list[dict]:
        return self._plot_view.annotations

    def set_mode(self, mode: str) -> None:
        self._plot_view.set_mode(mode)

    def zoom_in(self) -> None:
        self._plot_view.zoom_in()

    def zoom_out(self) -> None:
        self._plot_view.zoom_out()

    def reset_view(self) -> None:
        self._plot_view.reset_view()

    def set_log_axes(self, x_log: bool, y_log: bool) -> None:
        self._plot_view.set_log_axes(x_log, y_log)

    def set_axis_titles(self, x_title: str, y_title: str) -> None:
        self._plot_view.set_axis_titles(x_title, y_title)

    def set_axis_style(
        self, grid: bool, minor: bool, direction: str, density: str
    ) -> None:
        self._plot_view.set_axis_style(grid, minor, direction, density)

    def set_legend_visible(self, visible: bool) -> None:
        self._plot_view.set_legend_visible(visible)

    def set_dataset_summary(
        self, points: int, curves: int, memory_mb: float
    ) -> None:
        self._empty_view.set_dataset_summary(points, curves, memory_mb)
        if curves <= 0:
            self._stack.setCurrentWidget(self._empty_view)

    def reset_summary(self) -> None:
        self._empty_view.reset_summary()
        self._stack.setCurrentWidget(self._empty_view)

    # ------------------------------------------------------------------- dnd
    def _supported_paths(self, mime) -> list[str]:
        if not mime.hasUrls():
            return []
        paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        return [p for p in paths if Path(p).suffix.lower() in SUPPORTED_SUFFIXES]

    def dragEnterEvent(self, event) -> None:
        if self._supported_paths(event.mimeData()):
            self._empty_view.set_drag_active(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._supported_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._empty_view.set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        paths = self._supported_paths(event.mimeData())
        self._empty_view.set_drag_active(False)
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        self.fileDropped.emit(paths)
