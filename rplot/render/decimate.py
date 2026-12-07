"""Viewport-aware min/max decimation.

Sending millions of samples to the graphics pipeline every time the viewport
changes would stall the UI.  Instead each refresh sends only the points inside
the visible X range, reduced to a bounded number of min/max pairs so narrow
spikes survive the reduction.
"""

from __future__ import annotations

import numpy as np

MIN_POINTS = 64
MAX_BUCKETS = 4096
LEVEL_BLOCKS = (64, 256, 1024, 4096, 16384, 65536, 262144)
DIRECT_LIMIT = 250_000


def _minmax_buckets(x: np.ndarray, y: np.ndarray, max_points: int) -> tuple[np.ndarray, np.ndarray]:
    """Reduce an ordered sample to at most ~``max_points`` min/max pairs."""
    count = int(x.size)
    if count <= 2 or count <= max_points:
        return x, y

    buckets = max(1, min(MAX_BUCKETS, int(max_points) // 2))
    group = count // buckets
    if group < 2:
        step = max(1, count // max(1, int(max_points)))
        return x[::step], y[::step]

    trim = buckets * group
    xb = x[:trim].reshape(buckets, group)
    yb = y[:trim].reshape(buckets, group)

    imin = np.argmin(yb, axis=1)
    imax = np.argmax(yb, axis=1)
    rows = np.arange(buckets, dtype=np.intp)

    low_first = imin <= imax
    first_x = np.where(low_first, xb[rows, imin], xb[rows, imax])
    first_y = np.where(low_first, yb[rows, imin], yb[rows, imax])
    second_x = np.where(low_first, xb[rows, imax], xb[rows, imin])
    second_y = np.where(low_first, yb[rows, imax], yb[rows, imin])

    out_x = np.empty(buckets * 2, dtype=x.dtype)
    out_y = np.empty(buckets * 2, dtype=y.dtype)
    out_x[0::2] = first_x
    out_x[1::2] = second_x
    out_y[0::2] = first_y
    out_y[1::2] = second_y

    if trim < count:
        out_x = np.concatenate((out_x, x[trim:]))
        out_y = np.concatenate((out_y, y[trim:]))
    return out_x, out_y


class CurveLod:
    """Cached X/Y pair able to return a viewport-limited display sample."""

    def __init__(self, x: np.ndarray, y: np.ndarray) -> None:
        self.x = np.asarray(x)
        self.y = np.asarray(y)
        self.ascending = self._is_ascending()
        self._levels: dict[int, tuple] = {}

    def _is_ascending(self) -> bool:
        if self.x.size < 2:
            return True
        return bool(np.all(self.x[1:] >= self.x[:-1]))

    def decimate(
        self, x_min: float, x_max: float, max_points: int
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return the visible samples reduced to roughly ``max_points`` points."""
        if self.x.size == 0:
            return self.x, self.y
        if x_max < x_min:
            x_min, x_max = x_max, x_min
        max_points = int(max(MIN_POINTS, min(MAX_BUCKETS * 2, max_points)))

        if self.ascending:
            start = int(np.searchsorted(self.x, x_min, side="left"))
            stop = int(np.searchsorted(self.x, x_max, side="right"))
            xs = self.x[start:stop]
            ys = self.y[start:stop]
        else:
            mask = (self.x >= x_min) & (self.x <= x_max)
            indices = np.flatnonzero(mask)
            xs = self.x[indices]
            ys = self.y[indices]

        if xs.size <= max_points:
            return xs, ys

        if self.ascending and xs.size > max(DIRECT_LIMIT, max_points * 8):
            level = self._level_for(xs.size, max_points)
            if level is not None:
                reduced = self._reduce_with_level(
                    level, x_min, x_max, start, stop, max_points
                )
                if reduced is not None:
                    return reduced

        return _minmax_buckets(xs, ys, max_points)

    def _reduce_with_level(
        self,
        level: tuple[int, np.ndarray, np.ndarray, np.ndarray, np.ndarray],
        x_min: float,
        x_max: float,
        start: int,
        stop: int,
        max_points: int,
    ) -> tuple[np.ndarray, np.ndarray] | None:
        block, starts, ends, level_x, level_y = level
        first = int(np.searchsorted(ends, x_min, side="left"))
        last = int(np.searchsorted(starts, x_max, side="right")) - 1
        if first > last or first >= starts.size:
            return None
        if first == last:
            return _minmax_buckets(
                self.x[start:stop], self.y[start:stop], max_points
            )

        parts_x: list[np.ndarray] = []
        parts_y: list[np.ndarray] = []

        left_stop = min(stop, (first + 1) * block)
        if left_stop - start > 2:
            part_x, part_y = _minmax_buckets(
                self.x[start:left_stop], self.y[start:left_stop], 4
            )
            parts_x.append(part_x)
            parts_y.append(part_y)

        if last > first + 1:
            parts_x.append(level_x[2 * (first + 1) : 2 * last])
            parts_y.append(level_y[2 * (first + 1) : 2 * last])

        right_start = max(start, last * block)
        if stop - right_start > 2:
            part_x, part_y = _minmax_buckets(
                self.x[right_start:stop], self.y[right_start:stop], 4
            )
            parts_x.append(part_x)
            parts_y.append(part_y)

        if not parts_x:
            return None
        out_x = np.concatenate(parts_x)
        out_y = np.concatenate(parts_y)
        if out_x.size > max_points * 5 // 4:
            return _minmax_buckets(out_x, out_y, max_points)
        return out_x, out_y

    def _level_for(self, visible: int, max_points: int) -> tuple | None:
        for block in LEVEL_BLOCKS:
            if visible / block <= max_points:
                return self._build_level(block)
        return self._build_level(LEVEL_BLOCKS[-1])

    def _build_level(self, block: int) -> tuple | None:
        cached = self._levels.get(block)
        if cached is not None:
            return cached

        count = int(self.x.size)
        blocks = count // block
        if blocks == 0:
            return None
        trim = blocks * block
        xb = self.x[:trim].reshape(blocks, block)
        yb = self.y[:trim].reshape(blocks, block)

        imin = np.argmin(yb, axis=1)
        imax = np.argmax(yb, axis=1)
        rows = np.arange(blocks, dtype=np.intp)
        low_first = imin <= imax

        out_x = np.empty(blocks * 2, dtype=self.x.dtype)
        out_y = np.empty(blocks * 2, dtype=self.y.dtype)
        out_x[0::2] = np.where(low_first, xb[rows, imin], xb[rows, imax])
        out_x[1::2] = np.where(low_first, xb[rows, imax], xb[rows, imin])
        out_y[0::2] = np.where(low_first, yb[rows, imin], yb[rows, imax])
        out_y[1::2] = np.where(low_first, yb[rows, imax], yb[rows, imin])

        starts = self.x[:trim:block].copy()
        ends = self.x[block - 1 : trim : block].copy()

        if trim < count:
            tail_x = self.x[trim:]
            tail_y = self.y[trim:]
            i_min = int(np.argmin(tail_y))
            i_max = int(np.argmax(tail_y))
            pair = (
                ((tail_x[i_min], tail_y[i_min]), (tail_x[i_max], tail_y[i_max]))
                if i_min <= i_max
                else ((tail_x[i_max], tail_y[i_max]), (tail_x[i_min], tail_y[i_min]))
            )
            out_x = np.concatenate((out_x, [pair[0][0], pair[1][0]]))
            out_y = np.concatenate((out_y, [pair[0][1], pair[1][1]]))
            starts = np.concatenate((starts, [tail_x[0]]))
            ends = np.concatenate((ends, [tail_x[-1]]))

        level = (block, starts, ends, out_x, out_y)
        self._levels[block] = level
        return level
