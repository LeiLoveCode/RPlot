"""Export settings shared by the dialog and the Matplotlib renderer.

This module intentionally avoids importing Matplotlib or Qt so the application
can open the export dialog without paying Matplotlib's import cost at startup.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FORMATS = ("pdf", "svg", "png", "tiff", "eps")
FORMAT_LABELS = {
    "pdf": "PDF（矢量）",
    "svg": "SVG（矢量）",
    "png": "PNG（位图）",
    "tiff": "TIFF（位图）",
    "eps": "EPS（矢量）",
}
FORMAT_SUFFIX = {
    "pdf": ".pdf",
    "svg": ".svg",
    "png": ".png",
    "tiff": ".tiff",
    "eps": ".eps",
}
FORMAT_FILTERS = {
    "pdf": "PDF 矢量图 (*.pdf)",
    "svg": "SVG 矢量图 (*.svg)",
    "png": "PNG 位图 (*.png)",
    "tiff": "TIFF 位图 (*.tif *.tiff)",
    "eps": "EPS 矢量图 (*.eps)",
}
RASTER_FORMATS = {"png", "tiff"}
VECTOR_FORMATS = {"pdf", "svg", "eps"}

SIZE_PRESETS = {
    "单栏 3.5 × 2.6 in": (3.5, 2.6),
    "1.5 栏 5.25 × 2.8 in": (5.25, 2.8),
    "双栏 7.2 × 3.6 in": (7.2, 3.6),
    "方形 4 × 4 in": (4.0, 4.0),
    "自定义": None,
}
DEFAULT_SIZE = "单栏 3.5 × 2.6 in"


@dataclass(frozen=True)
class PresetSpec:
    """Typography and stroke tuning applied to the canvas and the exporter."""

    line_scale: float = 1.0
    spine_width: float = 0.8
    tick_length: float = 3.5
    font_offset: float = 0.0
    palette: tuple[str, ...] | None = None
    grid_scale: float = 1.0


OKABE_ITO = (
    "#0072B2",
    "#E69F00",
    "#009E73",
    "#D55E00",
    "#CC79A7",
    "#56B4E9",
    "#F0E442",
    "#000000",
)

HIGH_CONTRAST = (
    "#000000",
    "#C00000",
    "#0055AA",
    "#006400",
    "#7A0000",
    "#4B0082",
    "#8B4513",
    "#333333",
)

PRESETS = {
    "SCIENCE 期刊": PresetSpec(1.0, 0.75, 3.6, 0.0),
    "Nature 经典": PresetSpec(1.25, 0.9, 4.0, -1.0, None, 0.65),
    "色盲友好": PresetSpec(1.05, 0.8, 3.6, 0.0, OKABE_ITO, 1.0),
    "高对比度": PresetSpec(1.5, 1.3, 4.4, 0.5, HIGH_CONTRAST, 1.8),
    "自定义": PresetSpec(1.0, 0.8, 3.5, 0.0),
}
PRESET_NAMES = tuple(PRESETS)

DEFAULT_MAX_POINTS = 8_000


@dataclass(frozen=True)
class ExportSettings:
    path: Path
    preset: str = "SCIENCE 期刊"
    width_in: float = 3.5
    height_in: float = 2.6
    format: str = "pdf"
    dpi: int = 600
    font_size: float = 8.0
    grid: bool = True
    legend: bool = True
    processed: bool = True
    peaks: bool = True
    interval_shading: bool = False
    transparent: bool = False
    view_only: bool = True
    simplify: bool = True
    max_points: int = DEFAULT_MAX_POINTS
    svg_text_mode: str = "editable"


@dataclass(frozen=True)
class ExportResult:
    path: Path
    n_bytes: int
    n_points: int
    elapsed_s: float


@dataclass(frozen=True)
class IntervalSnapshot:
    """Immutable view of one processed interval for the export thread."""

    x_start: float
    x_end: float
    processed_data: tuple[np.ndarray, np.ndarray] | None = None
    markers: tuple[np.ndarray, np.ndarray] | None = None

    @property
    def bounds(self) -> tuple[float, float]:
        return tuple(sorted((self.x_start, self.x_end)))


@dataclass(frozen=True)
class CurveSnapshot:
    """Immutable curve data shared with the export thread.

    Arrays are the original read-only buffers; processed arrays are replaced,
    never mutated, so sharing them is safe.
    """

    name: str
    color: str
    x: np.ndarray
    y: np.ndarray
    line_width: float
    line_style: str
    intervals: tuple[IntervalSnapshot, ...] = field(default_factory=tuple)
    mode: str = "line"
    fill: bool = False
    plot_kind: str = "curve"
    y_axis: str = "left"
    marker_size: float = 6.0
    histogram_bins: int = 0
    xerr: object | None = None
    yerr: object | None = None
    error_pct: float = 0.0
    derived: bool = False

    @classmethod
    def from_curve(cls, curve) -> "CurveSnapshot":
        # Import lazily so this module stays Qt-free at startup.
        from ..app.i18n import trf

        return cls(
            name=trf(curve.name),
            color=curve.color,
            x=curve.x,
            y=curve.y,
            line_width=float(curve.line_width),
            line_style=curve.line_style,
            intervals=tuple(
                IntervalSnapshot(
                    x_start=interval.x_start,
                    x_end=interval.x_end,
                    processed_data=interval.processed_data,
                    markers=interval.markers,
                )
                for interval in curve.intervals
            ),
            mode=str(getattr(curve, "mode", "line")),
            fill=bool(getattr(curve, "fill", False)),
            plot_kind=str(getattr(curve, "plot_kind", "curve")),
            y_axis=str(getattr(curve, "y_axis", "left")),
            marker_size=float(getattr(curve, "marker_size", 6.0)),
            histogram_bins=int(getattr(curve, "histogram_bins", 0)),
            xerr=getattr(curve, "xerr", None),
            yerr=getattr(curve, "yerr", None),
            error_pct=float(getattr(curve, "error_pct", 0.0)),
            derived=bool(getattr(curve, "derived", False)),
        )

    @property
    def n_points(self) -> int:
        return int(self.x.size)


def normalize_path(path: str | Path, fmt: str) -> Path:
    """Force the output suffix to match the selected format."""
    result = Path(path).expanduser()
    if not result.name:
        raise ValueError("请选择有效的导出文件名")
    if result.exists() and result.is_dir():
        raise ValueError("导出路径指向文件夹 · 请填写完整文件名")
    suffix = FORMAT_SUFFIX[fmt]
    lower = result.suffix.lower()
    if lower == suffix or (fmt == "tiff" and lower == ".tif"):
        return result
    if result.suffix:
        return result.with_suffix(suffix)
    return result.with_name(result.name + suffix)


def validate_settings(settings: ExportSettings) -> None:
    """Raise a readable error when the export request is incomplete."""
    if settings.format not in FORMATS:
        raise ValueError(f"不支持的导出格式：{settings.format}")
    if not 1.0 <= float(settings.width_in) <= 24.0:
        raise ValueError("画布宽度需在 1–24 英寸之间")
    if not 1.0 <= float(settings.height_in) <= 24.0:
        raise ValueError("画布高度需在 1–24 英寸之间")
    if not 72 <= int(settings.dpi) <= 1200:
        raise ValueError("DPI 需在 72–1200 之间")
    if not 4.0 <= float(settings.font_size) <= 24.0:
        raise ValueError("字号需在 4–24 pt 之间")
    if settings.preset not in PRESETS:
        raise ValueError(f"未知排版预设：{settings.preset}")
    if settings.svg_text_mode not in {"editable", "outline"}:
        raise ValueError(f"未知 SVG 文字模式：{settings.svg_text_mode}")
    if int(settings.max_points) < 100:
        raise ValueError("简化采样点数不能少于 100")
    if not str(settings.path).strip():
        raise ValueError("请选择导出文件路径")
    if settings.path.exists() and settings.path.is_dir():
        raise ValueError("导出路径指向文件夹 · 请填写完整文件名")
