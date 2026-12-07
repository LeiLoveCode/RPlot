"""Whole-curve operations that produce derived curves.

Both the interactive UI and project loading use this module, so a derived curve
saved in a ``.rplot`` project can be rebuilt from its operation name and
parameters without serialising result arrays.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import analysis, operations


def _zh() -> bool:
    """Return True when the UI language is Chinese (lazy Qt import)."""
    from ..app.i18n import current_language

    return current_language() == "zh"

DERIVE_LABELS = {
    "filter": "滤波",
    "smooth": "平滑",
    "peaks": "寻峰",
    "linear_fit": "线性拟合",
    "poly_fit": "多项式拟合",
    "fft": "FFT 功率谱",
    "integral": "累积积分",
    "derivative": "数值微分",
    "baseline": "基线校正",
    "peak_fit": "峰拟合",
}


@dataclass(frozen=True)
class DerivedResult:
    x: np.ndarray
    y: np.ndarray
    operation: str
    label: str
    mode: str = "line"
    plot_kind: str = "curve"
    summary: str = ""
    meta: dict = field(default_factory=dict)


def derive_from_arrays(x, y, operation: str, params: dict | None = None) -> DerivedResult:
    """Apply one whole-curve operation and return display-ready arrays."""
    values = dict(params or {})
    operation = str(operation)
    xs = np.asarray(x, dtype=np.float64)
    ys = np.asarray(y, dtype=np.float64)

    if operation == "filter":
        segment = operations.filter_signal(xs, ys, **values)
        summary = _filter_summary(values)
        return DerivedResult(segment.x, segment.y, operation, "滤波", summary=summary)
    if operation == "smooth":
        segment = operations.smooth_signal(xs, ys, **values)
        return DerivedResult(
            segment.x, segment.y, operation, "平滑", summary=_smooth_summary(values)
        )
    if operation == "peaks":
        peak_params = dict(values)
        peak_params.setdefault("max_peaks", 1)
        peaks = operations.find_peaks(xs, ys, **peak_params)
        summary = (
            f"检测到 {peaks.count} 个峰"
            if _zh()
            else f"Detected {peaks.count} peaks"
        )
        return DerivedResult(
            np.asarray(peaks.x, dtype=np.float64),
            np.asarray(peaks.y, dtype=np.float64),
            operation,
            "寻峰",
            mode="scatter",
            summary=summary,
            meta={"count": peaks.count},
        )
    if operation in {"linear_fit", "poly_fit"}:
        degree = int(values.get("degree", 1 if operation == "linear_fit" else 2))
        fit = (
            analysis.linear_fit(xs, ys)
            if operation == "linear_fit"
            else analysis.polynomial_fit(xs, ys, degree=degree)
        )
        return DerivedResult(
            fit.x,
            fit.y,
            operation,
            DERIVE_LABELS[operation],
            summary=f"{fit.equation} · R² = {fit.r2:.5f}",
            meta={
                "r2": fit.r2,
                "equation": fit.equation,
                "degree": fit.degree,
            },
        )
    if operation == "fft":
        freq, amplitude = analysis.fft_spectrum(xs, ys)
        return DerivedResult(
            freq,
            amplitude,
            operation,
            "FFT 功率谱",
            summary=(
                f"{freq.size} 个频点 · 最高峰 "
                f"{freq[int(np.argmax(amplitude))]:.6g} Hz"
                if amplitude.size and _zh()
                else (
                    f"{freq.size} frequency bins · peak "
                    f"{freq[int(np.argmax(amplitude))]:.6g} Hz"
                    if amplitude.size
                    else ("无频点" if _zh() else "No frequency bins")
                )
            ),
            mode="line",
        )
    if operation == "integral":
        ix, iy = analysis.cumulative_integral(xs, ys)
        total = float(iy[-1]) if iy.size else 0.0
        return DerivedResult(
            ix,
            iy,
            operation,
            "累积积分",
            summary=(
                f"总积分 {total:.6g}"
                if _zh()
                else f"Total integral {total:.6g}"
            ),
        )
    if operation == "derivative":
        dx, dy = analysis.derivative(xs, ys)
        return DerivedResult(
            dx,
            dy,
            operation,
            "数值微分",
            summary="中心差分" if _zh() else "Central difference",
        )
    if operation == "baseline":
        bx, corrected, baseline = analysis.baseline_correct(
            xs,
            ys,
            method=str(values.get("method", "poly")),
            degree=int(values.get("degree", 3)),
        )
        return DerivedResult(
            bx,
            corrected,
            operation,
            "基线校正",
            summary=(
                f"{values.get('method', 'poly')} 基线已扣除"
                if _zh()
                else f"{values.get('method', 'poly')} baseline removed"
            ),
            meta={"baseline_range": (float(np.min(baseline)), float(np.max(baseline)))},
        )
    if operation == "peak_fit":
        fit = analysis.fit_peak(
            xs,
            ys,
            kind=str(values.get("kind", "gaussian")),
            center=values.get("center"),
        )
        return DerivedResult(
            fit.x,
            fit.y,
            operation,
            "峰拟合",
            summary=fit.summary,
            meta={
                "center": fit.center,
                "fwhm": fit.fwhm,
                "area": fit.area,
                "r2": fit.r2,
            },
        )
    raise analysis.AnalysisError(f"未知整曲线操作：{operation}")


def _filter_summary(params: dict) -> str:
    kind = str(params.get("kind", "butter"))
    label = operations.FILTER_LABELS.get(kind, kind)
    cutoff = float(params.get("cutoff", 0.0))
    order = int(params.get("order", 4))
    if _zh():
        return f"{label} · 截止 {cutoff:.6g} · {order} 阶"
    return f"{label} · cutoff {cutoff:.6g} · order {order}"


def _smooth_summary(params: dict) -> str:
    window = int(params.get("window", 31))
    if params.get("method") == "moving":
        return (
            f"移动平均 · 窗口 {window} 点"
            if _zh()
            else f"Moving average · window {window} points"
        )
    order = int(params.get("polyorder", 3))
    if _zh():
        return f"Savitzky–Golay · 窗口 {window} 点 · {order} 阶"
    return f"Savitzky–Golay · window {window} points · order {order}"
