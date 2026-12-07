"""Curve and interval data model.

Original arrays are made read-only at construction time; interval processing
(stage 4) must write into interval-local copies, never into ``Curve.x/y``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

CURVE_MODES = ("line", "scatter", "both")
PLOT_KINDS = ("curve", "bar", "histogram")
Y_AXES = ("left", "right")

CURVE_PALETTE = (
    "#58A6FF",
    "#7EE787",
    "#F0883E",
    "#FF7B72",
    "#D2A8FF",
    "#79C0FF",
    "#56D4DD",
    "#F2CC60",
)


def curve_id(
    source_path: str | Path,
    y_column: str,
    sheet_name: str | None = None,
) -> str:
    if sheet_name:
        raw = f"{Path(source_path)}::[{sheet_name}]::{y_column}"
    else:
        raw = f"{Path(source_path)}::{y_column}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
    return f"curve-{digest}"


def curve_color(index: int) -> str:
    return CURVE_PALETTE[index % len(CURVE_PALETTE)]


@dataclass
class Interval:
    """A user-selected X range that owns its processed data and history."""

    id: str
    x_start: float
    x_end: float
    processed_data: tuple[np.ndarray, np.ndarray] | None = None
    markers: tuple[np.ndarray, np.ndarray] | None = None
    operation_history: list[dict] = field(default_factory=list)

    @property
    def width(self) -> float:
        return abs(self.x_end - self.x_start)

    @property
    def bounds(self) -> tuple[float, float]:
        return tuple(sorted((self.x_start, self.x_end)))

    @property
    def peak_count(self) -> int:
        return int(self.markers[0].size) if self.markers is not None else 0

    def contains(self, x: float) -> bool:
        low, high = self.bounds
        return low <= float(x) <= high


@dataclass
class Curve:
    """One plotted Y column; its original data is immutable."""

    id: str
    name: str
    x: np.ndarray
    y: np.ndarray
    color: str = CURVE_PALETTE[0]
    source_path: str | None = None
    x_column: str | None = None
    y_column: str | None = None
    sheet_name: str | None = None
    comment_prefix: str = ""
    start_row: int = 1
    start_col: int = 1
    header_mode: str = "auto"
    visible: bool = True
    line_width: float = 1.0
    line_style: str = "solid"
    intervals: list[Interval] = field(default_factory=list)
    # 2D plotting options (package A)
    mode: str = "line"
    fill: bool = False
    plot_kind: str = "curve"
    y_axis: str = "left"
    marker_size: float = 6.0
    histogram_bins: int = 0
    xerr: np.ndarray | tuple[np.ndarray, np.ndarray] | None = None
    yerr: np.ndarray | tuple[np.ndarray, np.ndarray] | None = None
    error_pct: float = 0.0
    # Derived curves are produced by whole-curve processing / analysis.
    derived: bool = False
    source_curve_id: str | None = None
    source_range: tuple[float, float] | None = None
    operation: str | None = None
    operation_params: dict = field(default_factory=dict)
    operation_summary: str = ""
    operation_time: str = ""

    def __post_init__(self) -> None:
        x = np.ascontiguousarray(self.x, dtype=np.float64)
        y = np.ascontiguousarray(self.y, dtype=np.float64)
        if x.ndim != 1 or y.ndim != 1 or x.size != y.size:
            raise ValueError("Curve 的 X / Y 必须是一维且长度一致")
        x.flags.writeable = False
        y.flags.writeable = False
        self.x = x
        self.y = y
        if self.mode not in CURVE_MODES:
            self.mode = "line"
        if self.plot_kind not in PLOT_KINDS:
            self.plot_kind = "curve"
        if self.y_axis not in Y_AXES:
            self.y_axis = "left"
        self.marker_size = max(1.0, float(self.marker_size))
        self.histogram_bins = max(0, int(self.histogram_bins))
        self.error_pct = max(0.0, float(self.error_pct))

    @property
    def n_points(self) -> int:
        return int(self.x.size)

    @property
    def memory_bytes(self) -> int:
        return int(self.x.nbytes + self.y.nbytes)

    @property
    def x_range(self) -> tuple[float, float] | None:
        if self.x.size == 0:
            return None
        return float(np.min(self.x)), float(np.max(self.x))

    @property
    def source_name(self) -> str:
        return Path(self.source_path).name if self.source_path else ""

    @property
    def is_derived(self) -> bool:
        return bool(self.derived)

    @property
    def y_axis_label(self) -> str:
        return "右轴" if self.y_axis == "right" else "左轴"


def make_curve(
    x: np.ndarray,
    y: np.ndarray,
    *,
    source_path: str | Path,
    x_column: str,
    y_column: str,
    color_index: int,
    sheet_name: str | None = None,
    comment_prefix: str = "",
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> Curve:
    source_text = str(source_path)
    return Curve(
        id=curve_id(source_text, y_column, sheet_name),
        name=f"{Path(source_text).stem} · {y_column}",
        x=x,
        y=y,
        color=curve_color(color_index),
        source_path=source_text,
        x_column=x_column,
        y_column=y_column,
        sheet_name=sheet_name,
        comment_prefix=comment_prefix,
        start_row=start_row,
        start_col=start_col,
        header_mode=header_mode,
    )
