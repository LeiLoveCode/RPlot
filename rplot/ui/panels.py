"""Docked panels: data tree, inspector and interval history."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..app.i18n import current_language, tr, trf
from ..app.theme import ACCENT, GREEN, TEXT_DIM, TEXT_MUTED
from ..data.curve import Curve
from ..data.model import ImportSummary
from ..processing.derive import DERIVE_LABELS
from .icons import color_swatch, icon_pixmap, make_icon

_ROLE_PATH = int(Qt.ItemDataRole.UserRole)
_ROLE_KIND = _ROLE_PATH + 1
_ROLE_CURVE_ID = _ROLE_PATH + 2
_ROLE_VISIBLE = _ROLE_PATH + 3
_ROLE_RAW_TOOLTIP = _ROLE_PATH + 4
_ROLE_RAW_NAME = _ROLE_PATH + 5
_KIND_PLACEHOLDER = "placeholder"
_KIND_SOURCE = "source"
_KIND_CURVE = "curve"

_LINE_STYLE_ORDER = ("solid", "dash", "dot", "dashdot")
_TICK_DIRECTIONS = ("in", "out", "none")
_TICK_DENSITIES = ("sparse", "standard", "dense")

_PARAM_LABELS = {
    "kind": "类型",
    "cutoff": "截止",
    "order": "阶数",
    "ripple": "波纹",
    "window": "窗口",
    "polyorder": "多项式阶",
    "degree": "阶数",
    "method": "方法",
    "height": "高度",
    "prominence": "突出度",
    "distance": "间距",
    "width": "峰宽",
    "max_peaks": "峰数",
}


def _format_params(params: dict) -> str:
    if not params:
        return "默认参数"
    parts: list[str] = []
    for key, value in params.items():
        if isinstance(value, float):
            text = f"{value:.6g}"
        else:
            text = str(value)
        parts.append(f"{_PARAM_LABELS.get(str(key), str(key))}={text}")
    return " · ".join(parts)


def _compact_count(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 10_000:
        return f"{value / 1_000:.0f}k"
    if value >= 1_000:
        return f"{value / 1_000:.1f}k"
    return f"{value:,}"


def _format_size(size_bytes: int) -> str:
    value = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{value:.1f} GB"


def _icon_tool_button(
    icon_name: str,
    tooltip: str,
    *,
    color: str = TEXT_MUTED,
    enabled: bool = True,
) -> QToolButton:
    button = QToolButton()
    button.setObjectName("IconButton")
    button.setIcon(make_icon(icon_name, color, 16))
    button.setIconSize(QSize(16, 16))
    button.setFixedSize(26, 26)
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoRaise(True)
    button.setEnabled(enabled)
    return button


class PanelHeader(QFrame):
    """Title row with an accent icon chip and right-aligned action buttons."""

    def __init__(
        self,
        title: str,
        subtitle: str | None = None,
        icon_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PanelHeader")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 10)
        layout.setSpacing(9)

        if icon_name:
            icon_label = QLabel()
            icon_label.setObjectName("HeaderIcon")
            icon_label.setFixedSize(28, 28)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon_label.setPixmap(icon_pixmap(icon_name, ACCENT, 16))
            layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(1)
        title_label = QLabel(title)
        title_label.setObjectName("PanelTitle")
        text_layout.addWidget(title_label)
        if subtitle:
            subtitle_label = QLabel(subtitle)
            subtitle_label.setObjectName("PanelSubtitle")
            text_layout.addWidget(subtitle_label)
        layout.addLayout(text_layout, 1)

        self.actions = QHBoxLayout()
        self.actions.setContentsMargins(0, 0, 0, 0)
        self.actions.setSpacing(2)
        layout.addLayout(self.actions)

    def add_action(self, button: QWidget) -> None:
        self.actions.addWidget(button)


class DataPanel(QFrame):
    """Left column: imported sources and the curves derived from them."""

    importRequested = Signal()
    statusMessage = Signal(str)
    sourceRemoved = Signal(str)
    curveSelected = Signal(str)
    curveVisibilityChanged = Signal(str, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SidePanel")
        self.setMinimumWidth(248)
        self.setMaximumWidth(420)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        header = PanelHeader("数据与曲线", "数据源 · 曲线 · 区间", "database")
        self._import_icon = _icon_tool_button("file-plus", "导入数据文件", color=ACCENT)
        self._remove_icon = _icon_tool_button("trash-2", "移除所选数据源", enabled=False)
        header.add_action(self._import_icon)
        header.add_action(self._remove_icon)
        root.addWidget(header)

        self.search = QLineEdit()
        self.search.setObjectName("SearchField")
        self.search.setPlaceholderText("搜索数据源或曲线…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(make_icon("search", TEXT_DIM, 15), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._apply_filter)
        root.addWidget(self.search)

        self.tree = QTreeWidget()
        self.tree.setObjectName("DataTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAnimated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setExpandsOnDoubleClick(True)
        root.addWidget(self.tree, 1)

        self._source_items: dict[str, QTreeWidgetItem] = {}
        self._source_curve_items: dict[str, dict[str, QTreeWidgetItem]] = {}
        self._curve_items: dict[str, QTreeWidgetItem] = {}
        self._derived_items: dict[str, QTreeWidgetItem] = {}
        self._check_guard = False

        self._sources = QTreeWidgetItem(self.tree, ["数据源  ·  0"])
        self._sources.setIcon(0, make_icon("database", ACCENT, 16))
        self._curves = QTreeWidgetItem(self.tree, ["曲线  ·  0"])
        self._curves.setIcon(0, make_icon("chart-line", GREEN, 16))
        self._derived = QTreeWidgetItem(self.tree, ["派生曲线  ·  0"])
        self._derived.setIcon(0, make_icon("activity", "#D2A8FF", 16))
        for group in (self._sources, self._curves, self._derived):
            group_font = QFont(group.font(0))
            group_font.setBold(True)
            group.setFont(0, group_font)
        self._add_placeholder(self._sources, "拖入或导入 CSV / Excel 文件")
        self._add_placeholder(self._curves, "导入数据后在此创建曲线")
        self._add_placeholder(self._derived, "整条曲线处理或分析后在此显示结果")
        self.tree.expandAll()
        self.tree.currentItemChanged.connect(self._on_selection_changed)
        self.tree.itemChanged.connect(self._on_item_changed)

        root.addWidget(self._build_stats_card())

        self._import_button = QPushButton("导入数据")
        self._import_button.setObjectName("PrimaryButton")
        self._import_button.setIcon(make_icon("file-plus", "#FFFFFF", 16))
        self._import_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._import_button.setMinimumHeight(34)
        root.addWidget(self._import_button)

        self._import_icon.clicked.connect(lambda: self.importRequested.emit())
        self._import_button.clicked.connect(lambda: self.importRequested.emit())
        self._remove_icon.clicked.connect(self._remove_current_source)

    # ------------------------------------------------------------------ data
    def add_pending_file(self, path: str) -> QTreeWidgetItem:
        """Show a source immediately; parsing happens in a worker."""
        source_path = str(Path(path))
        existing = self._source_items.get(source_path)
        if existing is not None:
            return existing

        self._remove_placeholders(self._sources)
        item = QTreeWidgetItem(self._sources, [Path(source_path).name])
        item.setData(0, _ROLE_PATH, source_path)
        item.setData(0, _ROLE_KIND, _KIND_SOURCE)
        item.setIcon(0, make_icon("file-plus", ACCENT, 16))
        size_hint = ""
        file_path = Path(source_path)
        if file_path.exists():
            size_hint = f"\n{_format_size(file_path.stat().st_size)} · 待解析"
        self._set_item_tooltip(item, f"{source_path}{size_hint}")
        self._source_items[source_path] = item
        self._source_curve_items.setdefault(source_path, {})
        self._sources.setExpanded(True)
        self._update_counts()
        return item

    def finalize_source(
        self, summary: ImportSummary, curves: list[Curve]
    ) -> None:
        """Attach imported curves and metadata to a source tree item."""
        source_path = str(summary.source.path)
        item = self.add_pending_file(source_path)
        item.setIcon(0, make_icon("database", ACCENT, 16))
        item.setText(0, summary.source.name)

        tooltip = [
            source_path,
            summary.source.format_label,
            f"{summary.n_rows:,} 行 · {summary.source.n_cols} 列",
            f"X: {summary.x_column} · Y: {', '.join(summary.y_columns)}",
        ]
        if summary.x_min is not None and summary.x_max is not None:
            tooltip.append(f"X 范围: {summary.x_min:.6g} – {summary.x_max:.6g}")
        if summary.cache_path is not None:
            tooltip.append("Parquet 缓存已写入" if not summary.from_cache else "缓存命中")
        self._set_item_tooltip(item, "\n".join(tooltip))

        for curve in curves:
            self._upsert_curve(item, curve)

        item.setExpanded(True)
        self._sources.setExpanded(True)
        self._curves.setExpanded(True)
        self._update_counts()

    def _upsert_curve(self, source_item: QTreeWidgetItem, curve: Curve) -> None:
        source_path = curve.source_path or ""
        source_children = self._source_curve_items.setdefault(source_path, {})
        tooltip = self._curve_tooltip(curve)
        label = curve.y_column or curve.name
        suffix = Path(source_path).suffix.lower()
        if curve.sheet_name and suffix in {".xlsx", ".xls"}:
            label = f"{curve.sheet_name} · {label}"

        child = source_children.get(curve.id)
        if child is None:
            child = QTreeWidgetItem(source_item, [label])
            child.setData(0, _ROLE_PATH, source_path)
            child.setData(0, _ROLE_KIND, _KIND_CURVE)
            child.setData(0, _ROLE_CURVE_ID, curve.id)
            source_children[curve.id] = child
        else:
            child.setText(0, label)
        child.setIcon(0, make_icon("chart-line", curve.color, 16))
        self._set_item_tooltip(child, tooltip)
        self._apply_visibility(child, curve.visible)

        global_label = curve.name
        if curve.sheet_name and suffix in {".xlsx", ".xls"}:
            global_label = f"{curve.name} · {curve.sheet_name}"
        global_item = self._curve_items.get(curve.id)
        if global_item is None:
            self._remove_placeholders(self._curves)
            global_item = QTreeWidgetItem(self._curves, [global_label])
            global_item.setData(0, _ROLE_PATH, source_path)
            global_item.setData(0, _ROLE_KIND, _KIND_CURVE)
            global_item.setData(0, _ROLE_CURVE_ID, curve.id)
            self._curve_items[curve.id] = global_item
        else:
            global_item.setText(0, global_label)
        global_item.setIcon(0, make_icon("chart-line", curve.color, 16))
        self._set_item_tooltip(global_item, tooltip)
        self._apply_visibility(global_item, curve.visible)

    def _apply_visibility(
        self, item: QTreeWidgetItem, visible: bool
    ) -> None:
        self._check_guard = True
        try:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setData(0, _ROLE_VISIBLE, bool(visible))
            item.setCheckState(
                0,
                Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked,
            )
        finally:
            self._check_guard = False

    @staticmethod
    def _set_item_tooltip(item: QTreeWidgetItem, raw: str) -> None:
        """Store the source text and show its localized form."""
        item.setData(0, _ROLE_RAW_TOOLTIP, raw)
        item.setToolTip(0, trf(raw))

    def add_derived_curve(self, curve: Curve) -> None:
        """Insert a processed/analysis curve under its own tree group."""
        item = self._derived_items.get(curve.id)
        if item is None:
            self._remove_placeholders(self._derived)
            item = QTreeWidgetItem(self._derived, [trf(curve.name)])
            item.setData(0, _ROLE_PATH, curve.source_path or "")
            item.setData(0, _ROLE_KIND, _KIND_CURVE)
            item.setData(0, _ROLE_CURVE_ID, curve.id)
            self._derived_items[curve.id] = item
        item.setData(0, _ROLE_RAW_NAME, curve.name)
        item.setText(0, trf(curve.name))
        item.setIcon(0, make_icon("activity", curve.color, 16))
        self._set_item_tooltip(item, self._curve_tooltip(curve))
        self._apply_visibility(item, curve.visible)
        self._derived.setExpanded(True)
        self._update_counts()

    def remove_derived_curve(self, curve_id: str) -> None:
        item = self._derived_items.pop(curve_id, None)
        if item is not None and item.parent() is not None:
            item.parent().removeChild(item)
        if not self._derived_items:
            self._remove_placeholders(self._derived)
            self._add_placeholder(
                self._derived, "整条曲线处理或分析后在此显示结果"
            )
        self._update_counts()

    def set_curve_visible(self, curve_id: str, visible: bool) -> None:
        """Sync all tree entries for a curve without emitting a loop."""
        targets = [
            self._curve_items.get(curve_id),
            self._derived_items.get(curve_id),
        ]
        targets.extend(
            group.get(curve_id)
            for group in self._source_curve_items.values()
        )
        for target in targets:
            if target is not None:
                self._apply_visibility(target, visible)

    def _on_item_changed(
        self, item: QTreeWidgetItem, column: int
    ) -> None:
        if self._check_guard or column != 0:
            return
        if item.data(0, _ROLE_KIND) != _KIND_CURVE:
            return
        curve_id = item.data(0, _ROLE_CURVE_ID)
        if not curve_id:
            return
        visible = item.checkState(0) == Qt.CheckState.Checked
        previous = item.data(0, _ROLE_VISIBLE)
        if not isinstance(previous, bool):
            item.setData(0, _ROLE_VISIBLE, visible)
            return
        if previous == visible:
            return
        item.setData(0, _ROLE_VISIBLE, visible)
        self.curveVisibilityChanged.emit(str(curve_id), visible)

    def update_curve_style(self, curve: Curve) -> None:
        items = (
            self._source_curve_items.get(curve.source_path or "", {}).get(curve.id),
            self._curve_items.get(curve.id),
            self._derived_items.get(curve.id),
        )
        icon_name = "activity" if curve.is_derived else "chart-line"
        for item in items:
            if item is not None:
                item.setIcon(0, make_icon(icon_name, curve.color, 16))
                self._set_item_tooltip(item, self._curve_tooltip(curve))

    @staticmethod
    def _curve_tooltip(curve: Curve) -> str:
        lines = [
            curve.name,
            f"X: {curve.x_column or '—'} · Y: {curve.y_column or '—'}",
            f"{curve.n_points:,} 个采样点",
            f"显示状态：{'可见' if curve.visible else '隐藏'}（勾选切换）",
            f"绘制：{curve.plot_kind} · {curve.mode} · {curve.y_axis_label}",
        ]
        if curve.is_derived:
            lines.append("类型: 派生曲线（原始数据未被修改）")
            if curve.operation:
                lines.append(f"操作: {curve.operation}")
            if curve.operation_params:
                lines.append(f"参数: {curve.operation_params}")
        if curve.sheet_name:
            lines.append(f"工作表: {curve.sheet_name}")
        x_range = curve.x_range
        if x_range is not None:
            lines.append(f"X 范围: {x_range[0]:.6g} – {x_range[1]:.6g}")
        if curve.source_path:
            lines.append(f"来源: {curve.source_path}")
        return "\n".join(lines)

    def set_metrics(
        self, points: int, curves: int, memory_mb: float | None
    ) -> None:
        self._stat_points.setText(_compact_count(points))
        self._stat_curves.setText(str(curves))
        self._stat_memory.setText(
            f"{memory_mb:.1f}" if memory_mb is not None else "—"
        )

    def has_source(self, path: str) -> bool:
        return str(Path(path)) in self._source_items

    def remove_source_if_empty(self, path: str) -> None:
        source_path = str(Path(path))
        item = self._source_items.get(source_path)
        if item is None:
            return
        if not self._source_curve_items.get(source_path):
            self.remove_source(source_path)

    def remove_source(self, path: str) -> None:
        source_path = str(Path(path))
        item = self._source_items.pop(source_path, None)
        if item is None:
            return

        for curve_id in list(self._source_curve_items.pop(source_path, {})):
            global_item = self._curve_items.pop(curve_id, None)
            if global_item is not None and global_item.parent() is not None:
                global_item.parent().removeChild(global_item)
        for curve_id, derived_item in list(self._derived_items.items()):
            if derived_item.data(0, _ROLE_PATH) == source_path:
                self.remove_derived_curve(curve_id)

        parent = item.parent()
        if parent is not None:
            parent.removeChild(item)
        if not self._source_items:
            self._remove_placeholders(self._sources)
            self._add_placeholder(self._sources, "拖入或导入 CSV / Excel 文件")
        if not self._curve_items:
            self._remove_placeholders(self._curves)
            self._add_placeholder(self._curves, "导入数据后在此创建曲线")
        self._remove_icon.setEnabled(False)
        self._update_counts()

    def clear_all_sources(self) -> None:
        """Reset the tree before another project is loaded."""
        self._source_items.clear()
        self._source_curve_items.clear()
        self._curve_items.clear()
        self._derived_items.clear()
        for group in (self._sources, self._curves, self._derived):
            while group.childCount():
                group.removeChild(group.child(0))
        self._add_placeholder(self._sources, "拖入或导入 CSV / Excel 文件")
        self._add_placeholder(self._curves, "导入数据后在此创建曲线")
        self._add_placeholder(self._derived, "整条曲线处理或分析后在此显示结果")
        self._remove_icon.setEnabled(False)
        self.tree.clearSelection()
        self.tree.setCurrentItem(None)
        self._update_counts()
        self.set_metrics(0, 0, None)

    def select_curve(self, curve_id: str) -> None:
        item = self._curve_items.get(curve_id) or self._derived_items.get(
            curve_id
        )
        if item is not None:
            self.tree.setCurrentItem(item)

    def _build_stats_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("StatCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)
        self._stat_points = self._add_stat(layout, "0", "采样点")
        self._stat_curves = self._add_stat(layout, "0", "曲线")
        self._stat_memory = self._add_stat(layout, "—", "内存 MB")
        return card

    @staticmethod
    def _add_stat(layout: QHBoxLayout, value: str, caption: str) -> QLabel:
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        value_label = QLabel(value)
        value_label.setObjectName("StatValue")
        caption_label = QLabel(caption)
        caption_label.setObjectName("StatCaption")
        column.addWidget(value_label)
        column.addWidget(caption_label)
        wrapper = QWidget()
        wrapper.setLayout(column)
        layout.addWidget(wrapper, 1)
        return value_label

    # ----------------------------------------------------------------- items
    def _add_placeholder(self, group: QTreeWidgetItem, text: str) -> None:
        item = QTreeWidgetItem(group, [trf(text)])
        item.setData(0, _ROLE_KIND, _KIND_PLACEHOLDER)
        item.setForeground(0, QColor(TEXT_DIM))
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)

    def retranslate(self) -> None:
        self._update_counts()
        placeholders = (
            (self._sources, "拖入或导入 CSV / Excel 文件"),
            (self._curves, "导入数据后在此创建曲线"),
            (self._derived, "整条曲线处理或分析后在此显示结果"),
        )
        for group, text in placeholders:
            for index in range(group.childCount()):
                child = group.child(index)
                if child.data(0, _ROLE_KIND) == _KIND_PLACEHOLDER:
                    child.setText(0, trf(text))
        for group in (self._sources, self._curves, self._derived):
            stack = [group.child(i) for i in range(group.childCount())]
            while stack:
                item = stack.pop()
                raw_name = item.data(0, _ROLE_RAW_NAME)
                if raw_name:
                    item.setText(0, trf(str(raw_name)))
                raw_tooltip = item.data(0, _ROLE_RAW_TOOLTIP)
                if raw_tooltip:
                    item.setToolTip(0, trf(str(raw_tooltip)))
                stack.extend(item.child(i) for i in range(item.childCount()))

    @staticmethod
    def _remove_placeholders(group: QTreeWidgetItem) -> None:
        for index in reversed(range(group.childCount())):
            child = group.child(index)
            if child.data(0, _ROLE_KIND) == _KIND_PLACEHOLDER:
                group.removeChild(child)

    def _update_counts(self) -> None:
        self._sources.setText(
            0, f"{tr('数据源')}  ·  {len(self._source_items)}"
        )
        curve_label = "曲线" if current_language() == "zh" else "Curves"
        self._curves.setText(
            0, f"{curve_label}  ·  {len(self._curve_items)}"
        )
        self._derived.setText(
            0, f"{tr('派生曲线')}  ·  {len(self._derived_items)}"
        )

    def _on_selection_changed(
        self, current: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None
    ) -> None:
        kind = current.data(0, _ROLE_KIND) if current is not None else None
        self._remove_icon.setEnabled(kind == _KIND_SOURCE)
        if kind == _KIND_CURVE and current is not None:
            curve_id = current.data(0, _ROLE_CURVE_ID)
            if curve_id:
                self.curveSelected.emit(str(curve_id))

    def _remove_current_source(self) -> None:
        item = self.tree.currentItem()
        if item is None or item.data(0, _ROLE_KIND) != _KIND_SOURCE:
            return
        path = item.data(0, _ROLE_PATH) or item.text(0)
        name = Path(str(path)).name
        self.remove_source(str(path))
        self.sourceRemoved.emit(str(path))
        self.statusMessage.emit(f"已移除数据源及其曲线：{name}")

    def _apply_filter(self, text: str) -> None:
        query = text.strip().lower()
        for group in (self._sources, self._curves, self._derived):
            visible = 0
            for index in range(group.childCount()):
                child = group.child(index)
                if group is self._sources and child.data(0, _ROLE_KIND) == _KIND_SOURCE:
                    child_match = bool(query) and query in child.text(0).lower()
                    for child_index in range(child.childCount()):
                        grandchild = child.child(child_index)
                        grand_match = not query or query in grandchild.text(0).lower()
                        grandchild.setHidden(bool(query) and not grand_match)
                        child_match = child_match or (bool(query) and grand_match)
                    match = not query or child_match
                else:
                    match = not query or query in child.text(0).lower()
                child.setHidden(not match)
                visible += int(match)
            group.setHidden(bool(query) and visible == 0)
            if query:
                group.setExpanded(True)
        if not query:
            self.tree.expandAll()


class InspectorPanel(QFrame):
    """Right column: style, axes and the stage-4 interval operation surface."""

    statusMessage = Signal(str)
    curveAppearanceChanged = Signal(str, str, str, float)
    curvePlotChanged = Signal(
        str, str, str, str, bool, float, int, float
    )
    axisScaleChanged = Signal(bool, bool)
    axisTitlesChanged = Signal(str, str)
    axisRangeRequested = Signal(float, float, float, float)
    axisAutoRangeRequested = Signal()
    axisStyleChanged = Signal(bool, bool, str, str)
    legendToggled = Signal(bool)
    presetChanged = Signal(str)
    intervalSelected = Signal(str)
    intervalDeleteRequested = Signal(str)
    findPeaksRequested = Signal()
    filterRequested = Signal()
    smoothRequested = Signal()
    analysisRequested = Signal(str)
    annotationRequested = Signal(str)
    editPeakAnnotationsRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SidePanel")
        self.setMinimumWidth(286)
        self.setMaximumWidth(430)
        self._current_curve_id: str | None = None
        self._current_curve: Curve | None = None
        self._processing_enabled = True

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        header = PanelHeader("属性与处理", "外观 · 坐标轴 · 区间操作", "settings-2")
        root.addWidget(header)

        tabs = QTabWidget()
        tabs.setObjectName("InspectorTabs")
        tabs.setDocumentMode(True)
        tabs.addTab(self._build_style_tab(), "样式")
        tabs.addTab(self._build_axis_tab(), "坐标轴")
        tabs.addTab(self._build_processing_tab(), "处理")
        tabs.addTab(self._build_analysis_tab(), "分析")
        root.addWidget(tabs, 1)

        footer = QLabel("逐曲线区间处理已启用 · 原始数据始终只读")
        footer.setObjectName("PanelFooter")
        root.addWidget(footer)

    # ----------------------------------------------------------------- style
    def _build_style_tab(self) -> QWidget:
        scroll, layout = self._scroll_page()

        hint = QLabel("未选择曲线 · 以下为默认样式")
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._style_hint = hint

        self._add_section(layout, "外观预设")
        self._preset = QComboBox()
        for name in (
            "SCIENCE 期刊",
            "Nature 经典",
            "色盲友好",
            "高对比度",
            "自定义",
        ):
            self._preset.addItem(name, name)
        layout.addWidget(self._preset)
        preset_hint = QLabel("切换后立即应用到画布、曲线配色与导出")
        preset_hint.setObjectName("HintLabel")
        preset_hint.setWordWrap(True)
        layout.addWidget(preset_hint)

        self._add_section(layout, "曲线样式")
        self._curve_color = "#58A6FF"
        self._color_button = QPushButton("  #58A6FF")
        self._color_button.setObjectName("ColorField")
        self._color_button.setIcon(color_swatch(self._curve_color))
        self._color_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._color_button.clicked.connect(self._pick_color)
        layout.addWidget(self._form_row("颜色", self._color_button))

        self._line_style = QComboBox()
        self._line_style.addItems(["实线", "虚线", "点线", "点划线"])
        self._line_style.currentIndexChanged.connect(self._emit_curve_appearance)
        layout.addWidget(self._form_row("线型", self._line_style))

        self._line_width = QDoubleSpinBox()
        self._line_width.setRange(0.5, 4.0)
        self._line_width.setSingleStep(0.1)
        self._line_width.setDecimals(1)
        self._line_width.setValue(1.0)
        self._line_width.setSuffix(" pt")
        self._line_width.valueChanged.connect(self._emit_curve_appearance)
        layout.addWidget(self._form_row("线宽", self._line_width))

        self._plot_kind = QComboBox()
        self._plot_kind.addItem("曲线", "curve")
        self._plot_kind.addItem("柱状图", "bar")
        self._plot_kind.addItem("直方图", "histogram")
        self._plot_kind.currentIndexChanged.connect(self._emit_curve_plot)
        layout.addWidget(self._form_row("绘制", self._plot_kind))

        self._draw_mode = QComboBox()
        self._draw_mode.addItem("线", "line")
        self._draw_mode.addItem("散点", "scatter")
        self._draw_mode.addItem("线 + 散点", "both")
        self._draw_mode.currentIndexChanged.connect(self._emit_curve_plot)
        layout.addWidget(self._form_row("线 / 点", self._draw_mode))

        self._marker_size = QDoubleSpinBox()
        self._marker_size.setRange(1.0, 24.0)
        self._marker_size.setSingleStep(0.5)
        self._marker_size.setDecimals(1)
        self._marker_size.setValue(6.0)
        self._marker_size.setSuffix(" pt")
        self._marker_size.valueChanged.connect(self._emit_curve_plot)
        layout.addWidget(self._form_row("标记大小", self._marker_size))

        self._fill_check = QCheckBox("填充曲线下方区域")
        self._fill_check.toggled.connect(self._emit_curve_plot)
        layout.addWidget(self._fill_check)

        self._hist_bins = QSpinBox()
        self._hist_bins.setRange(0, 2000)
        self._hist_bins.setValue(0)
        self._hist_bins.setSpecialValueText("自动")
        self._hist_bins.setSuffix(" 箱")
        self._hist_bins.setToolTip("直方图分箱数；0 表示按数据量自动选择")
        self._hist_bins.valueChanged.connect(self._emit_curve_plot)
        layout.addWidget(self._form_row("直方图分箱", self._hist_bins))

        self._error_pct = QDoubleSpinBox()
        self._error_pct.setRange(0.0, 100.0)
        self._error_pct.setDecimals(1)
        self._error_pct.setSingleStep(0.5)
        self._error_pct.setValue(0.0)
        self._error_pct.setSpecialValueText("不显示")
        self._error_pct.setSuffix(" %")
        self._error_pct.setToolTip(
            "按 Y 值的百分比生成对称误差棒；0 表示关闭。"
            "也可在代码中为曲线设置 xerr / yerr 数组（支持非对称）。"
        )
        self._error_pct.valueChanged.connect(self._emit_curve_plot)
        layout.addWidget(self._form_row("误差棒 ±Y", self._error_pct))

        self._y_axis_combo = QComboBox()
        self._y_axis_combo.addItem("左轴", "left")
        self._y_axis_combo.addItem("右轴（次坐标轴）", "right")
        self._y_axis_combo.currentIndexChanged.connect(self._emit_curve_plot)
        layout.addWidget(self._form_row("Y 轴", self._y_axis_combo))

        self._add_section(layout, "图例")
        self._legend_check = QCheckBox("显示图例")
        self._legend_check.setChecked(True)
        self._legend_check.toggled.connect(self.legendToggled.emit)
        layout.addWidget(self._legend_check)
        legend_position = QComboBox()
        legend_position.addItems(["右上", "左上", "右下", "左下", "图外右侧"])
        layout.addWidget(self._form_row("位置", legend_position))

        layout.addStretch(1)

        self._preset.currentIndexChanged.connect(self._on_preset_changed)
        return scroll

    def _on_preset_changed(self, _index: int = -1) -> None:
        name = self.current_preset()
        self.statusMessage.emit(
            f"排版预设：{self._preset.currentText()} · 已应用到画布与导出"
        )
        self.presetChanged.emit(name)

    def current_preset(self) -> str:
        return str(self._preset.currentData() or self._preset.currentText())

    def set_preset(self, name: str) -> None:
        """Select a layout preset without emitting status messages."""
        index = self._preset.findData(name)
        if index < 0:
            index = self._preset.findText(name)
        if index < 0:
            index = 0
        blocker = QSignalBlocker(self._preset)
        try:
            self._preset.setCurrentIndex(index)
        finally:
            del blocker

    def apply_axis_state(self, state: dict) -> None:
        """Restore axis/legend widgets silently from a saved project."""
        if not isinstance(state, dict):
            return
        blockers = [
            QSignalBlocker(widget)
            for widget in (
                self._x_title,
                self._y_title,
                self._x_scale,
                self._y_scale,
                self._axis_direction,
                self._density,
                self._grid_check,
                self._minor_check,
                self._legend_check,
            )
        ]
        try:
            self._x_title.setText(str(state.get("x_title") or "X"))
            self._y_title.setText(str(state.get("y_title") or "Y"))
            self._x_scale.setCurrentIndex(1 if state.get("x_log") else 0)
            self._y_scale.setCurrentIndex(1 if state.get("y_log") else 0)
            direction = str(state.get("tick_direction") or "in")
            density = str(state.get("tick_density") or "standard")
            self._axis_direction.setCurrentIndex(
                _TICK_DIRECTIONS.index(direction)
                if direction in _TICK_DIRECTIONS
                else 0
            )
            self._density.setCurrentIndex(
                _TICK_DENSITIES.index(density)
                if density in _TICK_DENSITIES
                else 1
            )
            self._grid_check.setChecked(bool(state.get("grid", True)))
            self._minor_check.setChecked(bool(state.get("minor", True)))
            self._legend_check.setChecked(bool(state.get("legend", True)))
        finally:
            del blockers

    def load_curve(self, curve: Curve) -> None:
        """Show the selected curve's appearance without emitting changes."""
        self._current_curve_id = curve.id
        self._current_curve = curve
        self._style_hint.setText(trf(f"当前曲线 · {curve.name}"))
        self._curve_color = curve.color
        self._color_button.setText("  " + curve.color.upper())
        self._color_button.setIcon(color_swatch(curve.color))

        blockers = [
            QSignalBlocker(widget)
            for widget in (
                self._line_style,
                self._line_width,
                self._plot_kind,
                self._draw_mode,
                self._marker_size,
                self._fill_check,
                self._hist_bins,
                self._error_pct,
                self._y_axis_combo,
            )
        ]
        try:
            index = (
                _LINE_STYLE_ORDER.index(curve.line_style)
                if curve.line_style in _LINE_STYLE_ORDER
                else 0
            )
            self._line_style.setCurrentIndex(index)
            self._line_width.setValue(float(curve.line_width))
            kind_index = self._plot_kind.findData(curve.plot_kind)
            self._plot_kind.setCurrentIndex(kind_index if kind_index >= 0 else 0)
            mode_index = self._draw_mode.findData(curve.mode)
            self._draw_mode.setCurrentIndex(mode_index if mode_index >= 0 else 0)
            self._marker_size.setValue(float(curve.marker_size))
            self._fill_check.setChecked(bool(curve.fill))
            self._hist_bins.setValue(int(curve.histogram_bins))
            self._error_pct.setValue(float(curve.error_pct))
            axis_index = self._y_axis_combo.findData(curve.y_axis)
            self._y_axis_combo.setCurrentIndex(
                axis_index if axis_index >= 0 else 0
            )
        finally:
            del blockers

    def clear_curve(self) -> None:
        self._current_curve_id = None
        self._current_curve = None
        self._style_hint.setText(trf("未选择曲线 · 以下为默认样式"))
        for button in getattr(self, "_analysis_buttons", {}).values():
            button.setEnabled(False)
        self.set_intervals(None, None)

    def _pick_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._curve_color), self, "选择曲线颜色")
        if not chosen.isValid():
            return
        self._curve_color = chosen.name()
        self._color_button.setText("  " + chosen.name().upper())
        self._color_button.setIcon(color_swatch(self._curve_color))
        self._emit_curve_appearance()

    def _emit_curve_appearance(self, *_args) -> None:
        if self._current_curve_id is None:
            return
        style = _LINE_STYLE_ORDER[self._line_style.currentIndex()]
        self.curveAppearanceChanged.emit(
            self._current_curve_id,
            self._curve_color,
            style,
            float(self._line_width.value()),
        )

    def _emit_curve_plot(self, *_args) -> None:
        if self._current_curve_id is None:
            return
        self.curvePlotChanged.emit(
            self._current_curve_id,
            str(self._plot_kind.currentData()),
            str(self._draw_mode.currentData()),
            str(self._y_axis_combo.currentData()),
            bool(self._fill_check.isChecked()),
            float(self._marker_size.value()),
            int(self._hist_bins.value()),
            float(self._error_pct.value()),
        )

    # ------------------------------------------------------------------ axes
    def _build_axis_tab(self) -> QWidget:
        scroll, layout = self._scroll_page()

        hint = QLabel("坐标轴设置作用于当前视图，多条曲线共享坐标范围。")
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._add_section(layout, "标题与单位")
        self._x_title = QLineEdit("X")
        self._y_title = QLineEdit("Y")
        self._x_title.editingFinished.connect(self._emit_axis_titles)
        self._y_title.editingFinished.connect(self._emit_axis_titles)
        layout.addWidget(self._form_row("X 轴", self._x_title))
        layout.addWidget(self._form_row("Y 轴", self._y_title))

        self._add_section(layout, "显示区间")
        self._x_min, self._x_max = self._range_spins()
        self._y_min, self._y_max = self._range_spins()
        layout.addWidget(
            self._form_row(
                "X 范围", self._pair_row(self._x_min, self._x_max)
            )
        )
        layout.addWidget(
            self._form_row(
                "Y 范围", self._pair_row(self._y_min, self._y_max)
            )
        )
        range_buttons = QWidget()
        range_layout = QHBoxLayout(range_buttons)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(8)
        apply_button = QPushButton("应用区间")
        apply_button.setObjectName("PrimaryButton")
        apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_button.clicked.connect(self._emit_axis_range)
        auto_button = QPushButton("自动范围")
        auto_button.setCursor(Qt.CursorShape.PointingHandCursor)
        auto_button.clicked.connect(self._emit_axis_auto_range)
        range_layout.addWidget(apply_button)
        range_layout.addWidget(auto_button)
        layout.addWidget(range_buttons)
        range_hint = QLabel(
            "输入 X / Y 最小值和最大值后应用；对数轴要求区间为正值。"
        )
        range_hint.setObjectName("DialogHint")
        range_hint.setWordWrap(True)
        layout.addWidget(range_hint)

        self._add_section(layout, "刻度与网格")
        self._x_scale = QComboBox()
        self._x_scale.addItems(["线性", "对数 log₁₀"])
        self._y_scale = QComboBox()
        self._y_scale.addItems(["线性", "对数 log₁₀"])
        self._x_scale.currentIndexChanged.connect(self._emit_axis_scale)
        self._y_scale.currentIndexChanged.connect(self._emit_axis_scale)
        layout.addWidget(self._form_row("X 刻度", self._x_scale))
        layout.addWidget(self._form_row("Y 刻度", self._y_scale))

        self._axis_direction = QComboBox()
        self._axis_direction.addItems(["朝内（期刊）", "朝外", "无刻度"])
        self._axis_direction.currentIndexChanged.connect(self._emit_axis_style)
        layout.addWidget(self._form_row("刻度方向", self._axis_direction))

        self._density = QComboBox()
        self._density.addItems(["稀疏", "标准", "密集"])
        self._density.setCurrentIndex(1)
        self._density.currentIndexChanged.connect(self._emit_axis_style)
        layout.addWidget(self._form_row("刻度密度", self._density))

        self._grid_check = QCheckBox("显示主网格")
        self._grid_check.setChecked(True)
        self._grid_check.toggled.connect(self._emit_axis_style)
        self._minor_check = QCheckBox("显示次刻度")
        self._minor_check.setChecked(True)
        self._minor_check.toggled.connect(self._emit_axis_style)
        layout.addWidget(self._grid_check)
        layout.addWidget(self._minor_check)

        self._add_section(layout, "注释对象")
        for key, label in (
            ("text", "文本"),
            ("arrow", "箭头"),
            ("hline", "水平参考线"),
            ("vline", "垂直参考线"),
            ("rect", "矩形"),
            ("ellipse", "椭圆"),
        ):
            button = QPushButton(label)
            button.setObjectName("ProcessButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, k=key: self.annotationRequested.emit(k)
            )
            layout.addWidget(button)
        edit_peak_button = QPushButton("编辑峰标注文字")
        edit_peak_button.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_peak_button.clicked.connect(
            self.editPeakAnnotationsRequested.emit
        )
        layout.addWidget(edit_peak_button)

        layout.addStretch(1)
        return scroll

    def set_axis_titles(self, x_title: str, y_title: str) -> None:
        x_block = QSignalBlocker(self._x_title)
        y_block = QSignalBlocker(self._y_title)
        try:
            self._x_title.setText(x_title)
            self._y_title.setText(y_title)
        finally:
            del x_block, y_block

    def _emit_axis_titles(self) -> None:
        self.axisTitlesChanged.emit(
            self._x_title.text().strip() or "X",
            self._y_title.text().strip() or "Y",
        )

    @staticmethod
    def _range_spins() -> tuple[QDoubleSpinBox, QDoubleSpinBox]:
        spins = []
        for _ in range(2):
            spin = QDoubleSpinBox()
            spin.setRange(-1e12, 1e12)
            spin.setDecimals(6)
            spin.setSingleStep(1.0)
            spin.setKeyboardTracking(False)
            spin.setMinimumWidth(96)
            spins.append(spin)
        return spins[0], spins[1]

    @staticmethod
    def _pair_row(low: QWidget, high: QWidget) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(low, 1)
        separator = QLabel("–")
        separator.setObjectName("FieldLabel")
        separator.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(separator)
        layout.addWidget(high, 1)
        return row

    def set_axis_range(self, xlim, ylim) -> None:
        """Reflect the current viewport in the four range editors."""
        try:
            x_low, x_high = float(xlim[0]), float(xlim[1])
            y_low, y_high = float(ylim[0]), float(ylim[1])
        except (TypeError, ValueError, IndexError):
            return
        blockers = [
            QSignalBlocker(spin)
            for spin in (self._x_min, self._x_max, self._y_min, self._y_max)
        ]
        try:
            self._x_min.setValue(x_low)
            self._x_max.setValue(x_high)
            self._y_min.setValue(y_low)
            self._y_max.setValue(y_high)
        finally:
            del blockers

    def _emit_axis_range(self) -> None:
        x_low = float(self._x_min.value())
        x_high = float(self._x_max.value())
        y_low = float(self._y_min.value())
        y_high = float(self._y_max.value())
        if x_high <= x_low or y_high <= y_low:
            self.statusMessage.emit(
                "显示区间无效 · 最大值必须大于最小值"
            )
            return
        self.axisRangeRequested.emit(x_low, x_high, y_low, y_high)

    def _emit_axis_auto_range(self) -> None:
        self.axisAutoRangeRequested.emit()

    def _emit_axis_scale(self, *_args) -> None:
        self.axisScaleChanged.emit(
            self._x_scale.currentIndex() == 1,
            self._y_scale.currentIndex() == 1,
        )

    def _emit_axis_style(self, *_args) -> None:
        self.axisStyleChanged.emit(
            self._grid_check.isChecked(),
            self._minor_check.isChecked(),
            _TICK_DIRECTIONS[self._axis_direction.currentIndex()],
            _TICK_DENSITIES[self._density.currentIndex()],
        )

    # ------------------------------------------------------------- processing
    def _build_processing_tab(self) -> QWidget:
        scroll, layout = self._scroll_page()

        info = QFrame()
        info.setObjectName("InfoCard")
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(12, 10, 12, 10)
        info_layout.setSpacing(4)
        title = QLabel("整条曲线 / 区间处理")
        title.setObjectName("InfoTitle")
        text = QLabel(
            "未选择区间时处理整条曲线，结果会生成可单独显示、隐藏和导出的派生曲线；"
            "选择区间时结果只写入该区间，原始数据始终只读。"
        )
        text.setObjectName("InfoText")
        text.setWordWrap(True)
        info_layout.addWidget(title)
        info_layout.addWidget(text)
        layout.addWidget(info)

        self._add_section(layout, "当前曲线")
        self._processing_curve_label = QLabel("未选择曲线 · 请先在左侧选择一条曲线")
        self._processing_curve_label.setObjectName("HintLabel")
        self._processing_curve_label.setWordWrap(True)
        layout.addWidget(self._processing_curve_label)

        interval_row = QWidget()
        interval_layout = QHBoxLayout(interval_row)
        interval_layout.setContentsMargins(0, 0, 0, 0)
        interval_layout.setSpacing(6)
        self._interval_combo = QComboBox()
        self._interval_combo.setMinimumWidth(150)
        self._interval_combo.currentIndexChanged.connect(
            self._on_interval_combo_changed
        )
        self._delete_interval_button = _icon_tool_button(
            "trash-2", "删除所选区间", enabled=False
        )
        self._delete_interval_button.clicked.connect(
            self._delete_selected_interval
        )
        interval_layout.addWidget(self._interval_combo, 1)
        interval_layout.addWidget(self._delete_interval_button)
        layout.addWidget(interval_row)

        self._interval_info = QLabel("尚无区间 · 在绘图区沿目标曲线拖拽创建。")
        self._interval_info.setObjectName("HintLabel")
        self._interval_info.setWordWrap(True)
        layout.addWidget(self._interval_info)

        self._add_section(layout, "区间操作")
        self._peaks_button = self._process_button(
            "activity",
            "寻峰分析",
            "find_peaks：高度 / 间距 / 突出度 / 峰宽",
            self.findPeaksRequested,
        )
        self._filter_button = self._process_button(
            "settings-2",
            "滤波",
            "Butterworth / Chebyshev / FIR · SOS 零相位",
            self.filterRequested,
        )
        self._smooth_button = self._process_button(
            "waves",
            "平滑",
            "Savitzky-Golay / 移动平均",
            self.smoothRequested,
        )
        layout.addWidget(self._peaks_button)
        layout.addWidget(self._filter_button)
        layout.addWidget(self._smooth_button)

        layout.addStretch(1)
        return scroll

    def _build_analysis_tab(self) -> QWidget:
        scroll, layout = self._scroll_page()

        hint = QLabel(
            "分析作用于当前选中曲线的整条数据，结果生成独立的派生曲线或统计报告。"
        )
        hint.setObjectName("HintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._add_section(layout, "拟合")
        self._analysis_buttons: dict[str, QPushButton] = {}
        for key, label, icon, detail in (
            ("linear_fit", "线性拟合", "chart-line", "最小二乘直线 · 方程与 R²"),
            ("poly_fit", "多项式拟合", "activity", "1–15 阶 · 方程与 R²"),
            ("peak_fit", "峰拟合（Gaussian / Lorentzian）", "waves", "峰中心 / FWHM / 面积"),
        ):
            button = self._process_button(icon, label, detail, Signal())
            button.setEnabled(False)
            button.clicked.connect(
                lambda _checked=False, k=key: self.analysisRequested.emit(k)
            )
            self._analysis_buttons[key] = button
            layout.addWidget(button)

        self._add_section(layout, "变换与统计")
        for key, label, icon, detail in (
            ("fft", "FFT 功率谱", "activity", "单边幅度谱 · 自动频率轴"),
            ("integral", "累积积分", "waves", "梯形积分 ∫y dx"),
            ("derivative", "数值微分", "activity", "中心差分 dy/dx"),
            ("baseline", "基线校正", "settings-2", "多项式 / 线性 / 常量基线"),
            ("describe", "描述统计", "database", "均值 / 标准差 / 极值 / 积分"),
            ("correlation", "曲线相关性", "crosshair", "前两条可见曲线的 Pearson r"),
        ):
            button = self._process_button(icon, label, detail, Signal())
            button.setEnabled(False)
            button.clicked.connect(
                lambda _checked=False, k=key: self.analysisRequested.emit(k)
            )
            self._analysis_buttons[key] = button
            layout.addWidget(button)

        layout.addStretch(1)
        return scroll

    def _process_button(
        self,
        icon_name: str,
        label: str,
        detail: str,
        signal: Signal,
    ) -> QPushButton:
        button = QPushButton(label)
        button.setObjectName("ProcessButton")
        button.setIcon(make_icon(icon_name, ACCENT, 18))
        button.setIconSize(QSize(18, 18))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(36)
        button.setToolTip(
            f"{detail}\n未选择区间时作用于整条曲线并生成派生曲线"
        )
        button.setEnabled(False)
        button.clicked.connect(lambda _checked=False: signal.emit())
        return button

    # ------------------------------------------------------------- intervals
    @staticmethod
    def _find_interval(
        curve: Curve | None, interval_id: str | None
    ):
        if curve is None or not interval_id:
            return None
        for interval in curve.intervals:
            if interval.id == interval_id:
                return interval
        return None

    def set_intervals(
        self, curve: Curve | None, selected_id: str | None
    ) -> None:
        """Synchronise the interval selector with the selected curve."""
        self._current_curve = curve
        if curve is not None:
            self._current_curve_id = curve.id
            self._processing_curve_label.setText(
                trf(f"当前曲线 · {curve.name}")
            )
        else:
            self._processing_curve_label.setText(
                trf("未选择曲线 · 请先在左侧选择一条曲线")
            )

        intervals = curve.intervals if curve is not None else []
        combo_block = QSignalBlocker(self._interval_combo)
        try:
            self._interval_combo.clear()
            current_index = -1
            for index, interval in enumerate(intervals, start=1):
                low, high = interval.bounds
                state = ""
                if interval.markers is not None:
                    state = trf(f" · {interval.peak_count} 峰")
                elif interval.processed_data is not None:
                    state = trf(" · 已处理")
                self._interval_combo.addItem(
                    trf(
                        f"区间 {index} · {low:.4g} – {high:.4g}{state}"
                    ),
                    interval.id,
                )
                if interval.id == selected_id:
                    current_index = index - 1
            self._interval_combo.setCurrentIndex(current_index)
        finally:
            del combo_block

        selected = self._find_interval(curve, selected_id)
        has_interval = selected is not None
        enabled = self._processing_enabled and curve is not None
        for button in (
            self._peaks_button,
            self._filter_button,
            self._smooth_button,
        ):
            button.setEnabled(enabled)
        self._delete_interval_button.setEnabled(
            self._processing_enabled and has_interval
        )
        for button in getattr(self, "_analysis_buttons", {}).values():
            button.setEnabled(enabled)

        if selected is None:
            if intervals:
                self._interval_info.setText(
                    trf("未选择区间 · 将处理整条曲线；也可在上方选择区间。")
                )
            elif curve is not None:
                self._interval_info.setText(
                    trf("未创建区间 · 将处理整条曲线并生成派生曲线。")
                )
            else:
                self._interval_info.setText(
                    trf("尚未选择曲线 · 请在左侧选择一条曲线。")
                )
            return

        low, high = selected.bounds
        parts = [f"X {low:.6g} – {high:.6g}"]
        if selected.processed_data is not None:
            parts.append(
                trf(
                    f"{selected.processed_data[0].size:,} 点处理结果"
                )
            )
        if selected.markers is not None:
            parts.append(trf(f"{selected.peak_count} 个峰标记"))
        parts.append(trf(f"{len(selected.operation_history)} 步操作"))
        self._interval_info.setText(" · ".join(parts))

    def _on_interval_combo_changed(self, index: int) -> None:
        if index < 0:
            return
        interval_id = self._interval_combo.itemData(index)
        if interval_id:
            self.intervalSelected.emit(str(interval_id))

    def _delete_selected_interval(self) -> None:
        interval_id = self._interval_combo.currentData()
        if interval_id:
            self.intervalDeleteRequested.emit(str(interval_id))

    def set_processing_enabled(self, enabled: bool) -> None:
        """Disable interval actions while a background calculation runs."""
        self._processing_enabled = bool(enabled)
        selected = self._find_interval(
            self._current_curve, self._interval_combo.currentData()
        )
        self._delete_interval_button.setEnabled(bool(enabled and selected))
        for button in (
            self._peaks_button,
            self._filter_button,
            self._smooth_button,
        ):
            button.setEnabled(bool(enabled and self._current_curve is not None))
        for button in getattr(self, "_analysis_buttons", {}).values():
            button.setEnabled(bool(enabled and self._current_curve is not None))

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _scroll_page() -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setObjectName("InspectorScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 10, 2, 10)
        layout.setSpacing(9)
        scroll.setWidget(content)
        return scroll, layout

    @staticmethod
    def _add_section(layout: QVBoxLayout, title: str) -> None:
        layout.addSpacing(3)
        label = QLabel(title)
        label.setObjectName("SectionLabel")
        layout.addWidget(label)

    @staticmethod
    def _form_row(label_text: str, widget: QWidget) -> QWidget:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(10)
        label = QLabel(label_text)
        label.setObjectName("FieldLabel")
        label.setFixedWidth(52)
        row_layout.addWidget(label)
        row_layout.addWidget(widget, 1)
        return row


class HistoryPanel(QFrame):
    """Bottom strip: every curve's interval steps and whole-curve operations."""

    undoRequested = Signal()
    redoRequested = Signal()
    clearRequested = Signal()
    historyActivated = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("BottomPanel")
        self.setMinimumHeight(128)
        self.setMaximumHeight(280)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(6)

        header = PanelHeader(
            "操作历史", "全部曲线 · 区间处理与整曲线分析", "activity"
        )
        self._badge = QLabel("0 条")
        self._badge.setObjectName("CountBadge")
        header.actions.addWidget(self._badge)
        self._undo = _icon_tool_button("undo-2", "撤销（Ctrl+Z）", enabled=False)
        self._redo = _icon_tool_button("redo-2", "重做（Ctrl+Shift+Z）", enabled=False)
        self._clear = _icon_tool_button(
            "trash-2", "清空全部区间操作记录（派生曲线保留）", enabled=False
        )
        self._undo.clicked.connect(self.undoRequested.emit)
        self._redo.clicked.connect(self.redoRequested.emit)
        self._clear.clicked.connect(self.clearRequested.emit)
        header.add_action(self._undo)
        header.add_action(self._redo)
        header.add_action(self._clear)
        root.addWidget(header)

        self._empty = QWidget()
        empty_layout = QHBoxLayout(self._empty)
        empty_layout.setContentsMargins(0, 2, 0, 2)
        empty_layout.setSpacing(12)
        icon_label = QLabel()
        icon_label.setObjectName("EmptyIconSmall")
        icon_label.setFixedSize(40, 40)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(icon_pixmap("activity", TEXT_DIM, 20))
        empty_layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        self._empty_title = QLabel("暂无操作记录")
        self._empty_title.setObjectName("PlaceholderTitle")
        self._empty_text = QLabel(
            "导入数据后，区间寻峰、滤波、平滑与整曲线分析的操作都会汇总在这里。"
        )
        self._empty_text.setObjectName("PlaceholderText")
        self._empty_text.setWordWrap(True)
        text_layout.addWidget(self._empty_title)
        text_layout.addWidget(self._empty_text)
        empty_layout.addLayout(text_layout, 1)
        root.addWidget(self._empty, 1)
        self._empty.setVisible(True)

        self._tree = QTreeWidget()
        self._tree.setObjectName("HistoryTree")
        self._tree.setColumnCount(4)
        self._tree.setHeaderLabels(
            [tr("操作"), tr("对象"), tr("参数"), tr("结果")]
        )
        self._tree.setRootIsDecorated(False)
        self._tree.setUniformRowHeights(True)
        self._tree.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self._tree.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._tree.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self._tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tree_header = self._tree.header()
        tree_header.setStretchLastSection(True)
        tree_header.setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        tree_header.setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        tree_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tree_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._tree.itemClicked.connect(self._on_entry_clicked)
        self._tree.setVisible(False)
        root.addWidget(self._tree, 1)

    # ------------------------------------------------------------------- data
    def set_curves(self, curves: list[Curve]) -> None:
        self._tree.setHeaderLabels(
            [tr("操作"), tr("对象"), tr("参数"), tr("结果")]
        )
        self._tree.clear()
        by_id = {curve.id: curve for curve in curves}
        entries: list[dict] = []

        for curve in curves:
            if curve.is_derived:
                continue
            for index, interval in enumerate(curve.intervals, start=1):
                low, high = interval.bounds
                scope = trf(f"区间 {index} · {low:.4g}–{high:.4g}")
                for record in reversed(interval.operation_history):
                    entries.append(
                        {
                            "curve_id": curve.id,
                            "interval_id": interval.id,
                            "label": str(record.get("label", "操作")),
                            "object": trf(f"{curve.name} · {scope}"),
                            "params": trf(str(record.get("params", ""))),
                            "summary": trf(str(record.get("summary", ""))),
                            "time": str(record.get("time", "")),
                        }
                    )

        for curve in curves:
            if not curve.is_derived:
                continue
            if curve.source_range is not None:
                # 区间派生结果已由来源曲线的区间步骤覆盖，避免重复列出。
                continue
            base = by_id.get(curve.source_curve_id or "")
            base_name = base.name if base is not None else curve.name
            label = DERIVE_LABELS.get(
                str(curve.operation or ""), str(curve.operation or "派生")
            )
            entries.append(
                {
                    "curve_id": curve.id,
                    "interval_id": "",
                    "label": label,
                    "object": trf(f"{base_name} · 整条曲线"),
                    "params": trf(_format_params(curve.operation_params)),
                    "summary": trf(curve.operation_summary or label),
                    "time": curve.operation_time,
                }
            )

        for entry in entries:
            self._append_entry(entry)

        self._badge.setText(trf(f"{len(entries)} 条"))
        has_entries = bool(entries)
        self._tree.setVisible(has_entries)
        self._empty.setVisible(not has_entries)
        if has_entries:
            self._tree.scrollToTop()
        else:
            self._set_empty_message(curves)

    def _append_entry(self, entry: dict) -> None:
        item = QTreeWidgetItem(self._tree)
        label = entry["label"]
        item.setText(0, trf(label))
        item.setText(1, entry["object"])
        item.setText(2, entry["params"])
        item.setText(3, entry["summary"])
        item.setData(0, Qt.ItemDataRole.UserRole, entry["curve_id"])
        item.setData(
            0, Qt.ItemDataRole.UserRole + 1, entry["interval_id"]
        )
        icon_name = {
            "寻峰": "activity",
            "滤波": "settings-2",
            "平滑": "waves",
            "线性拟合": "chart-line",
            "多项式拟合": "activity",
            "FFT 功率谱": "activity",
            "累积积分": "waves",
            "数值微分": "activity",
            "基线校正": "settings-2",
            "峰拟合": "waves",
        }.get(label, "activity")
        item.setIcon(0, make_icon(icon_name, ACCENT, 14))
        tooltip = [f"{trf(label)} · {entry['object']}"]
        if entry["params"]:
            tooltip.append(trf(f"参数：{entry['params']}"))
        if entry["summary"]:
            tooltip.append(trf(f"结果：{entry['summary']}"))
        if entry["time"]:
            tooltip.append(trf(f"时间：{entry['time']}"))
        item.setToolTip(0, "\n".join(tooltip))

    def _set_empty_message(self, curves: list[Curve]) -> None:
        if not curves:
            title = trf("暂无操作记录")
            text = trf(
                "导入数据后，区间处理与整曲线分析的操作会汇总显示在这里。"
            )
        else:
            title = trf("全部曲线暂无操作记录")
            text = trf(
                "在绘图区创建区间并执行寻峰、滤波或平滑，或对整条曲线执行"
                "拟合、FFT 等分析后，记录会显示在这里。"
            )
        self._empty_title.setText(title)
        self._empty_text.setText(text)

    def set_state(self, can_undo: bool, can_redo: bool, can_clear: bool) -> None:
        self._undo.setEnabled(can_undo)
        self._redo.setEnabled(can_redo)
        self._clear.setEnabled(can_clear)

    def _on_entry_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        curve_id = item.data(0, Qt.ItemDataRole.UserRole)
        if not curve_id:
            return
        interval_id = item.data(0, Qt.ItemDataRole.UserRole + 1)
        self.historyActivated.emit(
            str(curve_id), str(interval_id or "")
        )

