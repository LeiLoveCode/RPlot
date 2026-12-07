"""Publication-grade Matplotlib rendering for RPlot curves.

The renderer is intentionally independent from Qt.  It receives immutable
:class:`~rplot.export.settings.CurveSnapshot` objects, so an export can run in
a worker thread while the UI keeps editing intervals.
"""

from __future__ import annotations

import time

import matplotlib
import numpy as np

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mticker  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.patches import Ellipse, Rectangle  # noqa: E402

from ..render.decimate import CurveLod  # noqa: E402
from .settings import (  # noqa: E402
    PRESETS,
    CurveSnapshot,
    ExportResult,
    ExportSettings,
    normalize_path,
    validate_settings,
)

_LINE_STYLES = {
    "solid": "-",
    "dash": "--",
    "dot": ":",
    "dashdot": "-.",
}
_FONT_CANDIDATES = (
    "Microsoft YaHei",
    "SimHei",
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "PingFang SC",
    "Arial",
    "Helvetica",
    "DejaVu Sans",
)
_TICK_BINS = {"sparse": 4, "standard": 6, "dense": 9}
_PEAK_COLOR = "#F0883E"
_INK = "#1F2328"
_GRID = "#C9D1D9"


def _pick_font() -> str:
    try:
        available = {item.name for item in font_manager.fontManager.ttflist}
    except Exception:
        return "DejaVu Sans"
    for name in _FONT_CANDIDATES:
        if name in available:
            return name
    return "DejaVu Sans"


def _lighten(color: str, factor: float = 1.35) -> tuple[float, float, float]:
    try:
        red, green, blue = to_rgb(color)
    except ValueError:
        red, green, blue = to_rgb("#58A6FF")
    return (
        min(1.0, red * factor),
        min(1.0, green * factor),
        min(1.0, blue * factor),
    )


def _masked(
    x, y, x_log: bool, y_log: bool
) -> tuple:
    if not x_log and not y_log:
        return x, y
    mask = None
    if x_log:
        mask = x > 0
    if y_log:
        y_mask = y > 0
        mask = y_mask if mask is None else (mask & y_mask)
    return x[mask], y[mask]


def _decimated(
    x,
    y,
    settings: ExportSettings,
    x_log: bool,
    bounds: tuple[float, float] | None = None,
) -> tuple:
    if not settings.simplify or x.size <= settings.max_points:
        return x, y
    if bounds is not None:
        low, high = sorted(bounds)
        if high <= low:
            return x, y
    elif x_log:
        positive = x[x > 0]
        if positive.size == 0:
            return x[:0], y[:0]
        low = float(positive.min())
        high = float(positive.max())
    else:
        low = float(x.min())
        high = float(x.max())
    return CurveLod(x, y).decimate(low, high, settings.max_points)


def _finite_limits(limits) -> tuple[float, float] | None:
    if not limits or len(limits) != 2:
        return None
    low, high = sorted((float(limits[0]), float(limits[1])))
    if not (np.isfinite(low) and np.isfinite(high)) or high <= low:
        return None
    return low, high


def _error_pair(values):
    """Normalise symmetric/asymmetric error input to ``(low, high)`` arrays."""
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


def _histogram(curve: CurveSnapshot) -> tuple[np.ndarray, np.ndarray]:
    values = np.asarray(curve.y, dtype=np.float64)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return np.empty(0), np.empty(0)
    bins = int(curve.histogram_bins) if curve.histogram_bins > 0 else min(
        60, max(10, int(np.sqrt(values.size)))
    )
    counts, edges = np.histogram(values, bins=bins)
    centers = (edges[:-1] + edges[1:]) * 0.5
    return centers, counts.astype(np.float64)


def _bar_width(x: np.ndarray) -> float:
    if x.size < 2:
        return 0.8
    diffs = np.abs(np.diff(x))
    positive = diffs[diffs > 0]
    if positive.size == 0:
        return 0.8
    return float(np.median(positive)) * 0.8


def _draw_annotations(ax, annotations, x_log: bool, y_log: bool) -> None:
    if not isinstance(annotations, list):
        return
    for item in annotations:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        color = str(item.get("color") or "#F0883E")
        try:
            if kind == "text":
                ax.text(
                    float(item.get("x", 0.0)),
                    float(item.get("y", 0.0)),
                    str(item.get("text") or ""),
                    color=color,
                    fontsize=8.0,
                    ha=str(item.get("ha") or "left"),
                    va=str(item.get("va") or "center"),
                    clip_on=False,
                    zorder=8,
                )
            elif kind == "peak":
                x = float(item.get("x", 0.0))
                y = float(item.get("y", 0.0))
                text_dx = float(item.get("text_dx", 0.0) or 0.0)
                text_dy = float(item.get("text_dy", 0.0) or 0.0)
                ax.axvline(
                    x,
                    color=color,
                    linewidth=0.9,
                    linestyle="--",
                    alpha=0.85,
                    zorder=6,
                )
                ax.axhline(
                    y,
                    color=color,
                    linewidth=0.9,
                    linestyle="--",
                    alpha=0.85,
                    zorder=6,
                )
                if text_dx or text_dy:
                    ax.text(
                        x + text_dx,
                        y + text_dy,
                        str(item.get("text") or ""),
                        color=color,
                        fontsize=7.0,
                        ha="left" if text_dx >= 0 else "right",
                        va="bottom",
                        clip_on=False,
                        zorder=8,
                    )
                else:
                    ax.annotate(
                        str(item.get("text") or ""),
                        xy=(x, y),
                        xytext=(4, 6),
                        textcoords="offset points",
                        color=color,
                        fontsize=7.0,
                        ha="left",
                        va="bottom",
                        zorder=8,
                    )
            elif kind == "hline":
                ax.axhline(
                    float(item.get("y", 0.0)),
                    color=color,
                    linewidth=1.0,
                    linestyle="--",
                    zorder=6,
                )
            elif kind == "vline":
                ax.axvline(
                    float(item.get("x", 0.0)),
                    color=color,
                    linewidth=1.0,
                    linestyle="--",
                    zorder=6,
                )
            elif kind == "arrow":
                ax.annotate(
                    "",
                    xy=(float(item.get("x2", 0.0)), float(item.get("y2", 0.0))),
                    xytext=(float(item.get("x1", 0.0)), float(item.get("y1", 0.0))),
                    arrowprops={"arrowstyle": "->", "color": color, "lw": 1.2},
                    zorder=8,
                )
            elif kind in {"rect", "ellipse"}:
                x = float(item.get("x", 0.0))
                y = float(item.get("y", 0.0))
                width = float(item.get("width", 1.0))
                height = float(item.get("height", 1.0))
                if width == 0 or height == 0:
                    continue
                if kind == "rect":
                    patch = Rectangle(
                        (x, y), width, height, fill=False, edgecolor=color,
                        linewidth=1.0, zorder=7,
                    )
                else:
                    patch = Ellipse(
                        (x + width / 2.0, y + height / 2.0), width, height,
                        fill=False, edgecolor=color, linewidth=1.0, zorder=7,
                    )
                ax.add_patch(patch)
        except (TypeError, ValueError):
            continue


def export_curves(
    curves: list[CurveSnapshot],
    state: dict,
    settings: ExportSettings,
    progress=None,
) -> ExportResult:
    """Render ``curves`` to ``settings.path`` and return file statistics.

    ``progress`` receives ``(message, done, total)`` from the worker thread.
    """
    validate_settings(settings)
    visible = [curve for curve in curves if curve.n_points > 0]
    if not visible:
        raise ValueError("没有可导出的可见曲线")
    steps = len(visible) + 2

    def report(message: str, done: int) -> None:
        if progress is not None:
            progress(message, done, steps)

    report("正在创建画布…", 0)

    preset = PRESETS.get(settings.preset, PRESETS["自定义"])
    font = _pick_font()
    x_log = bool(state.get("x_log", False))
    y_log = bool(state.get("y_log", False))
    view_xlim = (
        _finite_limits(state.get("xlim")) if settings.view_only else None
    )
    view_ylim = (
        _finite_limits(state.get("ylim")) if settings.view_only else None
    )
    started = time.perf_counter()
    output = normalize_path(settings.path, settings.format)

    rc = {
        "font.family": "sans-serif",
        "font.sans-serif": [font, "DejaVu Sans"],
        "font.size": settings.font_size,
        "axes.labelsize": max(5.0, settings.font_size + preset.font_offset),
        "axes.titlesize": max(5.0, settings.font_size + preset.font_offset),
        "axes.linewidth": preset.spine_width,
        "axes.edgecolor": _INK,
        "axes.labelcolor": _INK,
        "axes.unicode_minus": False,
        "xtick.labelsize": max(
            4.5, settings.font_size - 1.0 + preset.font_offset
        ),
        "ytick.labelsize": max(
            4.5, settings.font_size - 1.0 + preset.font_offset
        ),
        "xtick.color": _INK,
        "ytick.color": _INK,
        "text.color": _INK,
        "legend.fontsize": max(
            4.5, settings.font_size - 1.0 + preset.font_offset
        ),
        "legend.frameon": False,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": (
            "none" if settings.svg_text_mode == "editable" else "path"
        ),
        "savefig.transparent": settings.transparent,
        "savefig.facecolor": "none" if settings.transparent else "white",
        "figure.facecolor": "white",
    }

    total_points = 0
    plotted_any = False
    fig = None
    try:
        with matplotlib.rc_context(rc):
            fig, ax = plt.subplots(
                figsize=(settings.width_in, settings.height_in),
                layout="constrained",
            )
            if x_log:
                ax.set_xscale("log")
            if y_log:
                ax.set_yscale("log")

            has_right = any(curve.y_axis == "right" for curve in visible)
            ax2 = ax.twinx() if has_right else None
            if ax2 is not None and y_log:
                ax2.set_yscale("log")

            for curve_index, curve in enumerate(visible, 1):
                report(
                    f"正在渲染曲线 {curve_index}/{len(visible)} · {curve.name}",
                    curve_index,
                )
                target = ax2 if (ax2 is not None and curve.y_axis == "right") else ax
                if curve.plot_kind == "histogram":
                    centers, counts = _histogram(curve)
                    if centers.size == 0:
                        continue
                    plotted_any = True
                    total_points += int(centers.size)
                    target.bar(
                        centers,
                        counts,
                        width=_bar_width(centers),
                        color=curve.color,
                        edgecolor=curve.color,
                        alpha=0.75,
                        label=curve.name,
                        zorder=2,
                    )
                    continue
                if curve.plot_kind == "bar":
                    if curve.x.size == 0:
                        continue
                    plotted_any = True
                    total_points += int(curve.x.size)
                    target.bar(
                        curve.x,
                        curve.y,
                        width=_bar_width(np.asarray(curve.x)),
                        color=curve.color,
                        edgecolor=curve.color,
                        alpha=0.75,
                        label=curve.name,
                        zorder=2,
                    )
                    continue

                xs, ys = _masked(curve.x, curve.y, x_log, y_log)
                if xs.size == 0:
                    continue
                errors_available = (
                    not x_log
                    and not y_log
                    and view_xlim is None
                    and xs.size == curve.x.size
                )
                if view_xlim is not None:
                    low, high = view_xlim
                    mask = (xs >= low) & (xs <= high)
                    xs, ys = xs[mask], ys[mask]
                    if xs.size == 0:
                        continue
                xs, ys = _decimated(
                    xs, ys, settings, x_log, view_xlim
                )
                if xs.size == 0:
                    continue
                if xs.size != curve.x.size:
                    errors_available = False
                plotted_any = True
                total_points += int(xs.size)

                if settings.interval_shading:
                    for interval in curve.intervals:
                        low, high = interval.bounds
                        ax.axvspan(
                            low,
                            high,
                            color=curve.color,
                            alpha=0.07,
                            linewidth=0,
                            zorder=0,
                        )

                base_line_width = max(
                    0.4, curve.line_width * preset.line_scale
                )
                if curve.fill:
                    target.fill_between(
                        xs,
                        ys,
                        0.0,
                        color=curve.color,
                        alpha=0.18,
                        linewidth=0,
                        zorder=1,
                    )
                if curve.mode == "scatter":
                    target.plot(
                        xs,
                        ys,
                        linestyle="None",
                        marker="o",
                        markersize=max(2.0, curve.marker_size),
                        markerfacecolor=curve.color,
                        markeredgecolor=_INK,
                        markeredgewidth=0.3,
                        label=curve.name,
                        zorder=2,
                    )
                else:
                    target.plot(
                        xs,
                        ys,
                        color=curve.color,
                        linewidth=base_line_width,
                        linestyle=_LINE_STYLES.get(curve.line_style, "-"),
                        marker="o" if curve.mode == "both" else None,
                        markersize=max(2.0, curve.marker_size),
                        markerfacecolor=curve.color,
                        markeredgecolor=_INK,
                        markeredgewidth=0.3,
                        label=curve.name,
                        solid_capstyle="round",
                        zorder=2,
                    )
                if errors_available and (
                    curve.xerr is not None
                    or curve.yerr is not None
                    or curve.error_pct > 0
                ):
                    yerr = _error_pair(curve.yerr)
                    if yerr is None and curve.error_pct > 0:
                        spread = np.abs(ys) * (curve.error_pct / 100.0)
                        yerr = (spread, spread)
                    xerr = _error_pair(curve.xerr)
                    if (
                        (yerr is None or yerr[0].size == xs.size)
                        and (xerr is None or xerr[0].size == xs.size)
                    ):
                        target.errorbar(
                            xs,
                            ys,
                            yerr=yerr,
                            xerr=xerr,
                            fmt="none",
                            ecolor=curve.color,
                            elinewidth=max(0.4, base_line_width * 0.7),
                            capsize=1.8,
                            zorder=2.5,
                        )

                if settings.processed:
                    for interval in curve.intervals:
                        if interval.processed_data is None:
                            continue
                        px, py = interval.processed_data
                        if px.size == 0:
                            continue
                        px, py = _masked(px, py, x_log, y_log)
                        if px.size == 0:
                            continue
                        if view_xlim is not None:
                            low, high = view_xlim
                            mask = (px >= low) & (px <= high)
                            px, py = px[mask], py[mask]
                            if px.size == 0:
                                continue
                        px, py = _decimated(
                            px, py, settings, x_log, view_xlim
                        )
                        total_points += int(px.size)
                        target.plot(
                            px,
                            py,
                            color=_lighten(curve.color),
                            linewidth=max(
                                0.6,
                                curve.line_width * 1.8 * preset.line_scale,
                            ),
                            zorder=3,
                        )

                if settings.peaks:
                    for interval in curve.intervals:
                        if interval.markers is None:
                            continue
                        mx, my = interval.markers
                        if mx.size == 0:
                            continue
                        mx, my = _masked(mx, my, x_log, y_log)
                        total_points += int(mx.size)
                        target.scatter(
                            mx,
                            my,
                            s=max(8.0, 16.0 * (settings.font_size / 8.0) ** 2),
                            marker="o",
                            facecolor=_PEAK_COLOR,
                            edgecolor=_INK,
                            linewidths=0.35,
                            zorder=4,
                        )

            if not plotted_any:
                raise ValueError("当前坐标轴设置下没有可导出的数据")

            direction = state.get("tick_direction", "in")
            if direction not in {"in", "out"}:
                direction = "in"
                length = 0.0
                top_right = False
            else:
                length = preset.tick_length
                top_right = True
            ax.tick_params(
                which="major",
                direction=direction,
                length=length,
                width=preset.spine_width,
                top=top_right,
                right=top_right,
                pad=2.0,
            )
            if state.get("minor", True):
                ax.minorticks_on()
                ax.tick_params(
                    which="minor",
                    direction=direction,
                    length=length * 0.55,
                    width=preset.spine_width * 0.8,
                    top=top_right,
                    right=top_right,
                )
            else:
                ax.minorticks_off()

            density = state.get("tick_density", "standard")
            bins = _TICK_BINS.get(density, 6)
            if not x_log:
                ax.xaxis.set_major_locator(mticker.MaxNLocator(nbins=bins))
            if not y_log:
                ax.yaxis.set_major_locator(mticker.MaxNLocator(nbins=bins))

            for spine in ax.spines.values():
                spine.set_linewidth(preset.spine_width)
                spine.set_color(_INK)

            if ax2 is not None:
                if not y_log:
                    ax2.yaxis.set_major_locator(
                        mticker.MaxNLocator(nbins=bins)
                    )
                ax2.tick_params(
                    which="major",
                    direction=direction,
                    length=length,
                    width=preset.spine_width,
                    pad=2.0,
                    colors=_INK,
                )
                if state.get("minor", True):
                    ax2.minorticks_on()
                ax2.set_ylabel(
                    str(state.get("y2_title") or "Y2"), labelpad=2.0
                )
                for spine in ax2.spines.values():
                    spine.set_linewidth(preset.spine_width)
                    spine.set_color(_INK)

            if settings.grid:
                ax.grid(
                    True,
                    which="major",
                    color=_GRID,
                    linewidth=0.4,
                    alpha=0.55,
                )
                ax.set_axisbelow(True)

            ax.set_xlabel(str(state.get("x_title") or "X"), labelpad=2.0)
            ax.set_ylabel(str(state.get("y_title") or "Y"), labelpad=2.0)
            ax.margins(x=0.01, y=0.06)
            if view_xlim is not None:
                ax.set_xlim(*view_xlim)
            if view_ylim is not None:
                ax.set_ylim(*view_ylim)

            _draw_annotations(
                ax, state.get("annotations"), x_log, y_log
            )

            if settings.legend and state.get("legend", True):
                handles, labels = ax.get_legend_handles_labels()
                if ax2 is not None:
                    handles2, labels2 = ax2.get_legend_handles_labels()
                    handles = list(handles) + list(handles2)
                    labels = list(labels) + list(labels2)
                if handles:
                    ax.legend(
                        handles,
                        labels,
                        loc="best",
                        handlelength=2.1,
                        borderaxespad=0.25,
                        labelspacing=0.35,
                    )

            output.parent.mkdir(parents=True, exist_ok=True)
            report(
                f"正在写出 {settings.format.upper()} · {settings.dpi} DPI…",
                len(visible) + 1,
            )
            try:
                fig.savefig(
                    output,
                    format=settings.format,
                    dpi=settings.dpi,
                    transparent=settings.transparent,
                    facecolor="none" if settings.transparent else "white",
                )
            except ImportError as exc:
                raise ValueError(
                    f"导出 {settings.format.upper()} 需要额外的 Python 依赖：{exc}"
                ) from exc
    finally:
        if fig is not None:
            plt.close(fig)

    report("正在完成…", steps)

    elapsed = time.perf_counter() - started
    n_bytes = output.stat().st_size
    if n_bytes <= 0:
        raise ValueError("导出文件为空 · 请检查目标路径")
    return ExportResult(
        path=output,
        n_bytes=int(n_bytes),
        n_points=int(total_points),
        elapsed_s=float(elapsed),
    )
