"""Qt-free signal operations for per-interval processing.

Every function receives plain NumPy arrays and returns fresh arrays; the
original curve data is never modified.  Parameter problems raise
:class:`OperationError` with a message that can be shown directly in the UI.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import signal

FILTER_KINDS = ("butter", "cheby1", "cheby2", "fir")
SMOOTH_METHODS = ("savgol", "moving")

FILTER_LABELS = {
    "butter": "Butterworth",
    "cheby1": "Chebyshev I",
    "cheby2": "Chebyshev II",
    "fir": "FIR 线性相位",
}

MIN_SAMPLES = 8


class OperationError(ValueError):
    """Raised when the selected interval or parameters cannot be processed."""


@dataclass(frozen=True)
class PeakResult:
    """Peak positions relative to the processed interval."""

    indices: np.ndarray
    x: np.ndarray
    y: np.ndarray
    properties: dict = field(default_factory=dict)

    @property
    def count(self) -> int:
        return int(self.x.size)


@dataclass(frozen=True)
class ProcessedSegment:
    """A filtered or smoothed copy of one interval."""

    x: np.ndarray
    y: np.ndarray
    meta: dict = field(default_factory=dict)


def _validated(x, y) -> tuple[np.ndarray, np.ndarray]:
    xs = np.asarray(x, dtype=np.float64)
    ys = np.asarray(y, dtype=np.float64)
    if xs.ndim != 1 or ys.ndim != 1 or xs.size != ys.size:
        raise OperationError("区间的 X / Y 维度不一致")
    if xs.size < MIN_SAMPLES:
        raise OperationError(
            f"区间采样点过少（{xs.size} 点），至少需要 {MIN_SAMPLES} 个点"
        )
    if not np.all(np.isfinite(xs)) or not np.all(np.isfinite(ys)):
        raise OperationError("区间包含 NaN 或 Inf，无法处理")
    return xs, ys


def sample_step(x) -> float:
    """Return the median positive X spacing of an interval."""
    xs = np.asarray(x, dtype=np.float64)
    if xs.size < 2:
        raise OperationError("采样点不足，无法确定采样间隔")
    diffs = np.abs(np.diff(xs))
    positive = diffs[diffs > 0]
    if positive.size == 0:
        raise OperationError("区间 X 值没有变化，无法确定采样间隔")
    return float(np.median(positive))


# --------------------------------------------------------------------- peaks
def find_peaks(
    x,
    y,
    *,
    height: float | None = None,
    distance: int | None = None,
    prominence: float | None = None,
    width: float | None = None,
    max_peaks: int | None = None,
) -> PeakResult:
    """Detect local maxima with ``scipy.signal.find_peaks``.

    ``max_peaks=1`` returns the global maximum (including endpoints);
    larger values keep the highest peaks.  ``distance`` and ``width`` are
    expressed in samples, matching SciPy.
    """
    xs, ys = _validated(x, y)

    kwargs: dict[str, float | int] = {}
    if height is not None:
        value = float(height)
        if not np.isfinite(value):
            raise OperationError("高度下限必须是有限数值")
        kwargs["height"] = value
    if prominence is not None:
        value = float(prominence)
        if not np.isfinite(value) or value < 0:
            raise OperationError("突出度必须是不小于 0 的数值")
        kwargs["prominence"] = value
    if distance is not None:
        value = int(distance)
        if value < 1:
            raise OperationError("最小峰间距至少为 1 个采样点")
        kwargs["distance"] = value
    if width is not None:
        value = float(width)
        if not np.isfinite(value) or value <= 0:
            raise OperationError("最小峰宽必须大于 0 个采样点")
        kwargs["width"] = value
    if max_peaks is not None:
        max_peaks = int(max_peaks)
        if max_peaks < 1:
            raise OperationError("峰值数量至少为 1")

    if max_peaks == 1 and not kwargs:
        index = int(np.argmax(ys))
        indices = np.asarray([index], dtype=np.intp)
        return PeakResult(
            indices=indices,
            x=xs[indices],
            y=ys[indices],
            properties={"peak_heights": ys[indices]},
        )

    try:
        indices, properties = signal.find_peaks(ys, **kwargs)
    except Exception as exc:  # pragma: no cover - scipy guard
        raise OperationError(f"寻峰失败：{exc}") from exc

    indices = np.asarray(indices, dtype=np.intp)
    normalized = {
        key: np.asarray(value) for key, value in properties.items()
    }
    if max_peaks is not None and indices.size > max_peaks:
        selected = np.argsort(ys[indices])[::-1][:max_peaks]
        selected = selected[np.argsort(indices[selected])]
        normalized = {
            key: np.asarray(value)[selected]
            for key, value in properties.items()
        }
        indices = indices[selected]
    return PeakResult(
        indices=indices,
        x=xs[indices],
        y=ys[indices],
        properties=normalized,
    )


# -------------------------------------------------------------------- filter
def filter_signal(
    x,
    y,
    *,
    kind: str = "butter",
    cutoff: float,
    order: int = 4,
    ripple: float = 0.5,
) -> ProcessedSegment:
    """Low-pass filter an interval with zero-phase SOS filtering."""
    xs, ys = _validated(x, y)
    if kind not in FILTER_KINDS:
        raise OperationError(f"未知滤波器类型：{kind}")

    step = sample_step(xs)
    sample_rate = 1.0 / step
    nyquist = sample_rate / 2.0

    cutoff = float(cutoff)
    if not np.isfinite(cutoff) or cutoff <= 0:
        raise OperationError("截止频率必须大于 0")
    if cutoff >= nyquist:
        raise OperationError(
            f"截止频率必须低于奈奎斯特频率 {nyquist:.6g}"
        )

    order = int(order)
    if not 1 <= order <= 10:
        raise OperationError("滤波器阶数需在 1–10 之间")

    needed = 4 * order + 9
    if ys.size < needed:
        raise OperationError(
            f"当前区间只有 {ys.size} 个点，{order} 阶滤波至少需要 {needed} 个点"
        )

    try:
        if kind == "butter":
            sos = signal.butter(
                order, cutoff, btype="lowpass", fs=sample_rate, output="sos"
            )
        elif kind == "cheby1":
            rp = float(ripple)
            if not 0 < rp < 40:
                raise OperationError("Chebyshev I 通带波纹需在 0–40 dB 之间")
            sos = signal.cheby1(
                order,
                rp,
                cutoff,
                btype="lowpass",
                fs=sample_rate,
                output="sos",
            )
        elif kind == "cheby2":
            rs = float(ripple)
            if not 0 < rs < 160:
                raise OperationError("Chebyshev II 阻带衰减需在 0–160 dB 之间")
            sos = signal.cheby2(
                order,
                rs,
                cutoff,
                btype="lowpass",
                fs=sample_rate,
                output="sos",
            )
        else:
            numtaps = max(3, order * 2 + 1)
            taps = signal.firwin(numtaps, cutoff, fs=sample_rate)
            sos = signal.tf2sos(taps, [1.0])
    except OperationError:
        raise
    except Exception as exc:  # pragma: no cover - scipy guard
        raise OperationError(f"滤波器设计失败：{exc}") from exc

    default_padlen = 3 * (2 * sos.shape[0] + 1)
    padlen = max(0, min(default_padlen, ys.size - 1))
    try:
        filtered = signal.sosfiltfilt(sos, ys, padlen=padlen)
    except Exception as exc:  # pragma: no cover - scipy guard
        raise OperationError(f"零相位滤波失败：{exc}") from exc

    return ProcessedSegment(
        x=xs.copy(),
        y=np.asarray(filtered, dtype=np.float64),
        meta={
            "kind": kind,
            "cutoff": cutoff,
            "order": order,
            "ripple": float(ripple),
            "sample_rate": sample_rate,
        },
    )


# -------------------------------------------------------------------- smooth
def smooth_signal(
    x,
    y,
    *,
    method: str = "savgol",
    window: int = 31,
    polyorder: int = 3,
) -> ProcessedSegment:
    """Smooth an interval with Savitzky–Golay or a moving average."""
    xs, ys = _validated(x, y)
    if method not in SMOOTH_METHODS:
        raise OperationError(f"未知平滑方法：{method}")

    window = int(window)
    if window < 3:
        raise OperationError("窗口长度至少为 3 个采样点")
    if window % 2 == 0:
        raise OperationError("窗口长度必须为奇数")
    if window > ys.size:
        raise OperationError(
            f"窗口长度 ({window}) 不能超过区间采样点数 ({ys.size})"
        )

    if method == "savgol":
        polyorder = int(polyorder)
        if polyorder < 0 or polyorder >= window:
            raise OperationError("多项式阶数必须小于窗口长度")
        try:
            smoothed = signal.savgol_filter(
                ys, window, polyorder, mode="interp"
            )
        except Exception as exc:  # pragma: no cover - scipy guard
            raise OperationError(f"Savitzky–Golay 平滑失败：{exc}") from exc
        meta = {
            "method": method,
            "window": window,
            "polyorder": polyorder,
        }
    else:
        kernel = np.ones(window, dtype=np.float64) / float(window)
        pad = window // 2
        padded = np.pad(ys, pad, mode="edge")
        smoothed = np.convolve(padded, kernel, mode="valid")
        meta = {"method": method, "window": window}

    return ProcessedSegment(
        x=xs.copy(),
        y=np.asarray(smoothed, dtype=np.float64),
        meta=meta,
    )
