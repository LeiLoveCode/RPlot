"""Qt-free 2D analysis helpers: fitting, FFT, integration and statistics.

All functions take plain NumPy arrays and return fresh arrays or small result
objects.  Invalid input raises :class:`ValueError` with a message that can be
shown directly in the UI.
"""

from __future__ import annotations


def _zh() -> bool:
    """Return True when the UI language is Chinese (lazy Qt import)."""
    from ..app.i18n import current_language

    return current_language() == "zh"

from dataclasses import dataclass, field

import numpy as np
from scipy import optimize

MIN_ANALYSIS_SAMPLES = 3


class AnalysisError(ValueError):
    """Raised when an analysis request cannot be evaluated."""


def _arrays(x, y, minimum: int = MIN_ANALYSIS_SAMPLES) -> tuple:
    xs = np.asarray(x, dtype=np.float64)
    ys = np.asarray(y, dtype=np.float64)
    if xs.ndim != 1 or ys.ndim != 1 or xs.size != ys.size:
        raise AnalysisError("X / Y 维度不一致")
    if xs.size < minimum:
        raise AnalysisError(f"采样点过少（{xs.size} 点），至少需要 {minimum} 个")
    if not np.all(np.isfinite(xs)) or not np.all(np.isfinite(ys)):
        raise AnalysisError("数据包含 NaN 或 Inf，无法分析")
    return xs, ys


def _r2(observed, predicted) -> float:
    observed = np.asarray(observed, dtype=np.float64)
    predicted = np.asarray(predicted, dtype=np.float64)
    residual = float(np.sum((observed - predicted) ** 2))
    total = float(np.sum((observed - np.mean(observed)) ** 2))
    if total <= 0:
        return 1.0 if residual <= 1e-18 else 0.0
    return max(0.0, min(1.0, 1.0 - residual / total))


@dataclass(frozen=True)
class FitResult:
    x: np.ndarray
    y: np.ndarray
    coefficients: np.ndarray
    r2: float
    equation: str
    kind: str
    degree: int = 1


@dataclass(frozen=True)
class PeakFitResult:
    x: np.ndarray
    y: np.ndarray
    center: float
    amplitude: float
    fwhm: float
    area: float
    r2: float
    kind: str
    summary: str


@dataclass(frozen=True)
class Statistics:
    n: int
    x_min: float
    x_max: float
    y_min: float
    y_max: float
    mean: float
    median: float
    std: float
    integral: float
    abs_area: float
    rms: float
    fields: dict = field(default_factory=dict)

    def as_text(self, name: str = "") -> str:
        title = f"{name}\n" if name else ""
        if not _zh():
            return (
                f"{title}"
                f"Samples: {self.n:,}\n"
                f"X range: {self.x_min:.6g} – {self.x_max:.6g}\n"
                f"Y range: {self.y_min:.6g} – {self.y_max:.6g}\n"
                f"Mean: {self.mean:.6g}\n"
                f"Median: {self.median:.6g}\n"
                f"Standard deviation: {self.std:.6g}\n"
                f"RMS: {self.rms:.6g}\n"
                f"Integral ∫y dx: {self.integral:.6g}\n"
                f"Area ∫|y| dx: {self.abs_area:.6g}"
            )
        return (
            f"{title}"
            f"采样点: {self.n:,}\n"
            f"X 范围: {self.x_min:.6g} – {self.x_max:.6g}\n"
            f"Y 范围: {self.y_min:.6g} – {self.y_max:.6g}\n"
            f"均值: {self.mean:.6g}\n"
            f"中位数: {self.median:.6g}\n"
            f"标准差: {self.std:.6g}\n"
            f"RMS: {self.rms:.6g}\n"
            f"积分 ∫y dx: {self.integral:.6g}\n"
            f"面积 ∫|y| dx: {self.abs_area:.6g}"
        )


def linear_fit(x, y) -> FitResult:
    xs, ys = _arrays(x, y, 2)
    try:
        slope, intercept = np.polyfit(xs, ys, 1)
    except Exception as exc:  # pragma: no cover - numpy guard
        raise AnalysisError(f"线性拟合失败：{exc}") from exc
    predicted = slope * xs + intercept
    sign = "+" if intercept >= 0 else "−"
    equation = f"y = {slope:.6g} x {sign} {abs(intercept):.6g}"
    return FitResult(
        x=xs.copy(),
        y=np.asarray(predicted, dtype=np.float64),
        coefficients=np.asarray([slope, intercept], dtype=np.float64),
        r2=_r2(ys, predicted),
        equation=equation,
        kind="linear",
        degree=1,
    )


def polynomial_fit(x, y, degree: int = 2) -> FitResult:
    xs, ys = _arrays(x, y, 2)
    degree = int(degree)
    if not 1 <= degree <= 15:
        raise AnalysisError("多项式阶数需在 1–15 之间")
    if xs.size <= degree:
        raise AnalysisError(
            f"{degree} 阶拟合至少需要 {degree + 1} 个采样点"
        )
    try:
        coefficients = np.polyfit(xs, ys, degree)
        predicted = np.polyval(coefficients, xs)
    except Exception as exc:  # pragma: no cover - numpy guard
        raise AnalysisError(f"多项式拟合失败：{exc}") from exc
    terms: list[str] = []
    for power, value in enumerate(coefficients):
        exponent = degree - power
        if abs(value) < 1e-15 and exponent > 0:
            continue
        if exponent == 0:
            terms.append(f"{value:.4g}")
        elif exponent == 1:
            terms.append(f"{value:.4g} x")
        else:
            terms.append(f"{value:.4g} x^{exponent}")
    equation = "y = " + " + ".join(terms) if terms else "y = 0"
    return FitResult(
        x=xs.copy(),
        y=np.asarray(predicted, dtype=np.float64),
        coefficients=np.asarray(coefficients, dtype=np.float64),
        r2=_r2(ys, predicted),
        equation=equation,
        kind="poly",
        degree=degree,
    )


def fft_spectrum(x, y) -> tuple[np.ndarray, np.ndarray]:
    """Return one-sided frequency and amplitude arrays for uniform data."""
    xs, ys = _arrays(x, y, 4)
    diffs = np.abs(np.diff(xs))
    positive = diffs[diffs > 0]
    if positive.size == 0:
        raise AnalysisError("X 值没有变化，无法计算频谱")
    step = float(np.median(positive))
    if not np.isfinite(step) or step <= 0:
        raise AnalysisError("无法确定采样间隔")
    centered = ys - float(np.mean(ys))
    spectrum = np.fft.rfft(centered)
    freq = np.fft.rfftfreq(ys.size, d=step)
    amplitude = np.abs(spectrum) * 2.0 / ys.size
    if amplitude.size:
        amplitude[0] *= 0.5
        if ys.size % 2 == 0 and amplitude.size > 1:
            amplitude[-1] *= 0.5
    return freq, amplitude


def cumulative_integral(x, y) -> tuple[np.ndarray, np.ndarray]:
    xs, ys = _arrays(x, y, 2)
    if xs.size < 2:
        raise AnalysisError("积分至少需要 2 个采样点")
    values = np.concatenate(
        ([0.0], np.cumsum((ys[1:] + ys[:-1]) * 0.5 * np.diff(xs)))
    )
    return xs.copy(), values


def derivative(x, y) -> tuple[np.ndarray, np.ndarray]:
    xs, ys = _arrays(x, y, 3)
    values = np.gradient(ys, xs)
    return xs.copy(), np.asarray(values, dtype=np.float64)


def baseline_correct(
    x, y, *, method: str = "poly", degree: int = 3
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(x, corrected, baseline)`` for a polynomial/linear baseline."""
    xs, ys = _arrays(x, y, 4)
    if method == "linear":
        coefficients = np.polyfit(xs, ys, 1)
    elif method == "offset":
        coefficients = np.asarray([float(np.mean(ys))], dtype=np.float64)
    elif method == "poly":
        degree = int(degree)
        if not 1 <= degree <= 15:
            raise AnalysisError("基线多项式阶数需在 1–15 之间")
        if xs.size <= degree:
            raise AnalysisError("采样点不足以估计该阶基线")
        coefficients = np.polyfit(xs, ys, degree)
    else:
        raise AnalysisError(f"未知基线方法：{method}")
    baseline = np.polyval(coefficients, xs)
    corrected = ys - baseline
    return xs.copy(), np.asarray(corrected), np.asarray(baseline)


def describe(x, y) -> Statistics:
    xs, ys = _arrays(x, y, 1)
    if xs.size < 2:
        integral = 0.0
        abs_area = 0.0
    else:
        integral = float(np.sum((ys[1:] + ys[:-1]) * 0.5 * np.diff(xs)))
        abs_area = float(
            np.sum(
                (np.abs(ys[1:]) + np.abs(ys[:-1])) * 0.5 * np.diff(xs)
            )
        )
    return Statistics(
        n=int(xs.size),
        x_min=float(np.min(xs)),
        x_max=float(np.max(xs)),
        y_min=float(np.min(ys)),
        y_max=float(np.max(ys)),
        mean=float(np.mean(ys)),
        median=float(np.median(ys)),
        std=float(np.std(ys)),
        integral=integral,
        abs_area=abs_area,
        rms=float(np.sqrt(np.mean(ys ** 2))),
    )


def region_statistics(x, y, low: float, high: float) -> Statistics:
    xs, ys = _arrays(x, y, 2)
    bounds = tuple(sorted((float(low), float(high))))
    mask = (xs >= bounds[0]) & (xs <= bounds[1])
    if int(np.count_nonzero(mask)) < 2:
        raise AnalysisError("所选区间内采样点不足")
    return describe(xs[mask], ys[mask])


def pearson_correlation(x1, y1, x2, y2) -> tuple[float, int]:
    """Correlation of two curves, resampled onto their common X grid."""
    xs1, ys1 = _arrays(x1, y1, 2)
    xs2, ys2 = _arrays(x2, y2, 2)
    low = max(float(np.min(xs1)), float(np.min(xs2)))
    high = min(float(np.max(xs1)), float(np.max(xs2)))
    if high <= low:
        raise AnalysisError("两条曲线的 X 范围没有重叠")
    grid = np.linspace(low, high, min(4096, max(xs1.size, xs2.size)))
    a = np.interp(grid, xs1, ys1)
    b = np.interp(grid, xs2, ys2)
    if np.std(a) <= 0 or np.std(b) <= 0:
        raise AnalysisError("至少一条曲线在重叠区内为常量，无法计算相关系数")
    return float(np.corrcoef(a, b)[0, 1]), int(grid.size)


def fit_peak(
    x,
    y,
    *,
    kind: str = "gaussian",
    center: float | None = None,
) -> PeakFitResult:
    """Fit a single Gaussian or Lorentzian peak (with constant offset)."""
    xs, ys = _arrays(x, y, 5)
    kind = str(kind).lower()
    if kind not in {"gaussian", "lorentzian"}:
        raise AnalysisError(f"未知峰型：{kind}")

    if center is None:
        center = float(xs[int(np.argmax(ys))])
    else:
        center = float(center)
    span = float(np.max(xs) - np.min(xs))
    width_guess = max(span / 12.0, 1e-9)
    offset = float(np.min(ys))
    height = max(float(np.max(ys)) - offset, 1e-9)
    p0 = [height, center, width_guess, offset]

    if kind == "gaussian":
        def model(xs_in, amplitude, mu, sigma, base):
            return base + amplitude * np.exp(
                -0.5 * ((xs_in - mu) / sigma) ** 2
            )
    else:
        def model(xs_in, amplitude, mu, gamma, base):
            return base + amplitude / (1.0 + ((xs_in - mu) / gamma) ** 2)

    bounds = (
        [0.0, float(np.min(xs)), 1e-12, float(np.min(ys)) - height],
        [np.inf, float(np.max(xs)), span * 2.0, float(np.max(ys)) + height],
    )
    try:
        popt, _ = optimize.curve_fit(
            model, xs, ys, p0=p0, bounds=bounds, maxfev=20000
        )
    except Exception as exc:
        raise AnalysisError(f"{kind} 峰拟合失败：{exc}") from exc

    amplitude, mu, width, base = (float(value) for value in popt)
    fitted = model(xs, *popt)
    if kind == "gaussian":
        fwhm = 2.354820045 * width
        area = amplitude * width * np.sqrt(2.0 * np.pi)
    else:
        fwhm = 2.0 * width
        area = amplitude * np.pi * width
    label = "Gaussian" if kind == "gaussian" else "Lorentzian"
    summary = (
        (
            f"{label} · 中心 {mu:.6g} · FWHM {fwhm:.6g} · "
            f"峰面积 {area:.6g} · R² {_r2(ys, fitted):.5f}"
            if _zh()
            else (
                f"{label} · center {mu:.6g} · FWHM {fwhm:.6g} · "
                f"area {area:.6g} · R² {_r2(ys, fitted):.5f}"
            )
        )
    )
    return PeakFitResult(
        x=xs.copy(),
        y=np.asarray(fitted, dtype=np.float64),
        center=mu,
        amplitude=amplitude,
        fwhm=float(fwhm),
        area=float(area),
        r2=_r2(ys, fitted),
        kind=kind,
        summary=summary,
    )
