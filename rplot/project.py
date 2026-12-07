"""Project persistence for RPlot.

A ``.rplot`` file is a ZIP archive that keeps the editable session state:

* ``manifest.json`` — curve styles, per-curve intervals, processing history,
  axis/view settings, layout preset and the current selection.
* ``arrays.npz`` — compressed interval result arrays (processed curves and peak
  markers), stored outside JSON so millions of samples stay compact.

Original curve data is not duplicated: each curve records its source file and
the X/Y columns, and is re-imported (usually through the Parquet cache) when the
project is opened.  Missing sources or columns are reported as warnings instead
of failing the whole project.
"""

from __future__ import annotations

import io
import json
import os
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import numpy as np

from . import __version__
from .data.curve import Curve, Interval
from .data.model import ImportSummary
from .data.readers import (
    ImportCancelled,
    import_selected_columns,
    probe_source,
)
from .processing.derive import derive_from_arrays

PROJECT_SUFFIX = ".rplot"
SCHEMA_VERSION = 1
MANIFEST_NAME = "manifest.json"
ARRAYS_NAME = "arrays.npz"

_LINE_STYLES = {"solid", "dash", "dot", "dashdot"}


@dataclass(frozen=True)
class ProjectSaveResult:
    path: Path
    n_bytes: int
    n_curves: int
    n_intervals: int
    elapsed_s: float


@dataclass
class ProjectDocument:
    manifest: dict
    arrays: dict[str, np.ndarray]


@dataclass
class ProjectSource:
    summary: ImportSummary
    curves: list[Curve]


@dataclass
class ProjectLoadResult:
    sources: list[ProjectSource]
    curves: list[Curve]
    derived: list[Curve]
    view: dict
    preset: str
    selected_curve_id: str | None
    selected_interval_id: str | None
    warnings: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    path: Path | None = None


def _noop_progress(_message: str, _percent: int) -> None:
    return None


def normalize_project_path(path: str | Path) -> Path:
    """Return ``path`` with the ``.rplot`` suffix guaranteed."""
    target = Path(path).expanduser()
    if target.suffix.lower() != PROJECT_SUFFIX:
        if target.suffix:
            target = target.with_suffix(PROJECT_SUFFIX)
        else:
            target = target.with_name(target.name + PROJECT_SUFFIX)
    return target


def build_manifest(
    curves: list[Curve],
    view: dict,
    preset: str,
    selected_curve_id: str | None,
    selected_interval_id: str | None,
) -> tuple[dict, dict[str, np.ndarray]]:
    """Snapshot the session into a JSON manifest plus result arrays."""
    arrays: dict[str, np.ndarray] = {}
    counter = 0
    curve_entries: list[dict] = []
    derived_entries: list[dict] = []

    for curve in curves:
        if curve.is_derived:
            derived_entries.append(
                {
                    "id": curve.id,
                    "name": curve.name,
                    "color": curve.color,
                    "visible": bool(curve.visible),
                    "line_width": float(curve.line_width),
                    "line_style": curve.line_style,
                    "source_curve_id": curve.source_curve_id,
                    "source_range": (
                        [float(curve.source_range[0]), float(curve.source_range[1])]
                        if curve.source_range
                        else None
                    ),
                    "operation": curve.operation,
                    "params": dict(curve.operation_params),
                    "summary": curve.operation_summary,
                    "time": curve.operation_time,
                    "mode": curve.mode,
                    "plot_kind": curve.plot_kind,
                    "fill": bool(curve.fill),
                    "y_axis": curve.y_axis,
                    "marker_size": float(curve.marker_size),
                    "histogram_bins": int(curve.histogram_bins),
                    "error_pct": float(curve.error_pct),
                    "y_column": curve.y_column,
                }
            )
            continue
        interval_entries: list[dict] = []
        for interval in curve.intervals:
            record = {
                "id": interval.id,
                "x_start": float(interval.x_start),
                "x_end": float(interval.x_end),
                "history": [dict(item) for item in interval.operation_history],
                "processed": None,
                "markers": None,
            }
            if interval.processed_data is not None:
                key = f"arr_{counter}"
                counter += 1
                px, py = interval.processed_data
                arrays[key] = np.vstack(
                    [
                        np.asarray(px, dtype=np.float64),
                        np.asarray(py, dtype=np.float64),
                    ]
                )
                record["processed"] = key
            if interval.markers is not None:
                key = f"arr_{counter}"
                counter += 1
                mx, my = interval.markers
                arrays[key] = np.vstack(
                    [
                        np.asarray(mx, dtype=np.float64),
                        np.asarray(my, dtype=np.float64),
                    ]
                )
                record["markers"] = key
            interval_entries.append(record)

        curve_entries.append(
            {
                "id": curve.id,
                "name": curve.name,
                "color": curve.color,
                "visible": bool(curve.visible),
                "line_width": float(curve.line_width),
                "line_style": curve.line_style,
                "source": curve.source_path,
                "sheet": curve.sheet_name,
                "comment_prefix": curve.comment_prefix,
                "start_row": curve.start_row,
                "start_col": curve.start_col,
                "header_mode": curve.header_mode,
                "x_column": curve.x_column,
                "y_column": curve.y_column,
                "n_points": curve.n_points,
                "mode": curve.mode,
                "plot_kind": curve.plot_kind,
                "fill": bool(curve.fill),
                "y_axis": curve.y_axis,
                "marker_size": float(curve.marker_size),
                "histogram_bins": int(curve.histogram_bins),
                "error_pct": float(curve.error_pct),
                "intervals": interval_entries,
            }
        )

    manifest = {
        "app": "RPlot",
        "schema": SCHEMA_VERSION,
        "app_version": __version__,
        "created": datetime.now().isoformat(timespec="seconds"),
        "preset": preset,
        "view": dict(view),
        "selected": {
            "curve": selected_curve_id,
            "interval": selected_interval_id,
        },
        "curves": curve_entries,
        "derived": derived_entries,
    }
    return manifest, arrays


def save_project(
    path: str | Path,
    manifest: dict,
    arrays: dict[str, np.ndarray],
) -> ProjectSaveResult:
    """Write a project atomically (temp archive, then ``os.replace``)."""
    started = time.perf_counter()
    target = normalize_project_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{uuid4().hex[:8]}.tmp")

    buffer = io.BytesIO()
    np.savez_compressed(buffer, **arrays)
    payload = json.dumps(
        manifest, ensure_ascii=False, indent=2, default=str
    ).encode("utf-8")

    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST_NAME, payload)
            archive.writestr(
                ARRAYS_NAME, buffer.getvalue(), compress_type=zipfile.ZIP_STORED
            )
        os.replace(temp, target)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    entries = manifest.get("curves") or []
    n_intervals = sum(
        len(entry.get("intervals") or [])
        for entry in entries
        if isinstance(entry, dict)
    )
    return ProjectSaveResult(
        path=target,
        n_bytes=target.stat().st_size,
        n_curves=len(entries),
        n_intervals=n_intervals,
        elapsed_s=time.perf_counter() - started,
    )


def read_project(path: str | Path) -> ProjectDocument:
    """Read and validate a project archive into memory."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"工程文件不存在：{target}")

    with zipfile.ZipFile(target, "r") as archive:
        try:
            raw = archive.read(MANIFEST_NAME)
        except KeyError as exc:
            raise ValueError(
                "不是有效的 RPlot 工程文件（缺少 manifest.json）"
            ) from exc
        try:
            manifest = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("工程清单损坏，无法解析 manifest.json") from exc
        if not isinstance(manifest, dict) or manifest.get("app") != "RPlot":
            raise ValueError("不是有效的 RPlot 工程文件")
        try:
            schema = int(manifest.get("schema") or 0)
        except (TypeError, ValueError):
            schema = 0
        if schema > SCHEMA_VERSION:
            raise ValueError(
                f"该工程由更新版本的 RPlot 创建（schema {schema}），"
                "请升级 RPlot 后再打开。"
            )

        arrays: dict[str, np.ndarray] = {}
        if ARRAYS_NAME in archive.namelist():
            blob = archive.read(ARRAYS_NAME)
            with np.load(io.BytesIO(blob), allow_pickle=False) as data:
                for key in data.files:
                    arrays[key] = data[key]
    return ProjectDocument(manifest=manifest, arrays=arrays)


def _load_pair(
    arrays: dict[str, np.ndarray],
    key,
    warnings: list[str],
    curve_name: str,
    label: str,
) -> tuple[np.ndarray, np.ndarray] | None:
    if not key:
        return None
    array = arrays.get(str(key))
    if array is None:
        warnings.append(f"曲线「{curve_name}」缺少{label}数据，已跳过该{label}")
        return None
    values = np.asarray(array, dtype=np.float64)
    if values.ndim != 2 or values.shape[0] != 2:
        warnings.append(f"曲线「{curve_name}」的{label}数据格式损坏，已跳过")
        return None
    values.setflags(write=False)
    return values[0], values[1]


def _apply_curve_entry(
    curve: Curve,
    entry: dict,
    arrays: dict[str, np.ndarray],
    warnings: list[str],
) -> None:
    saved_id = entry.get("id")
    if saved_id:
        curve.id = str(saved_id)
    saved_name = entry.get("name")
    if saved_name:
        curve.name = str(saved_name)

    color = entry.get("color")
    if isinstance(color, str) and color.startswith("#"):
        curve.color = color
    visible = entry.get("visible")
    if isinstance(visible, bool):
        curve.visible = visible
    try:
        if entry.get("line_width") is not None:
            curve.line_width = max(0.1, float(entry["line_width"]))
    except (TypeError, ValueError):
        pass
    style = entry.get("line_style")
    if style in _LINE_STYLES:
        curve.line_style = str(style)
    sheet_name = entry.get("sheet")
    if isinstance(sheet_name, str) and sheet_name:
        curve.sheet_name = sheet_name
    if entry.get("mode") in {"line", "scatter", "both"}:
        curve.mode = str(entry["mode"])
    if entry.get("plot_kind") in {"curve", "bar", "histogram"}:
        curve.plot_kind = str(entry["plot_kind"])
    if entry.get("y_axis") in {"left", "right"}:
        curve.y_axis = str(entry["y_axis"])
    curve.fill = bool(entry.get("fill", False))
    try:
        if entry.get("marker_size") is not None:
            curve.marker_size = max(1.0, float(entry["marker_size"]))
        if entry.get("histogram_bins") is not None:
            curve.histogram_bins = max(0, int(entry["histogram_bins"]))
        if entry.get("error_pct") is not None:
            curve.error_pct = max(0.0, float(entry["error_pct"]))
    except (TypeError, ValueError):
        pass

    curve.intervals = []
    records = entry.get("intervals")
    if not isinstance(records, list):
        return
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            warnings.append(f"曲线「{curve.name}」有 1 个区间记录损坏，已跳过")
            continue
        try:
            interval = Interval(
                id=str(record.get("id") or f"iv-{index}"),
                x_start=float(record["x_start"]),
                x_end=float(record["x_end"]),
            )
        except (KeyError, TypeError, ValueError):
            warnings.append(f"曲线「{curve.name}」有 1 个区间记录损坏，已跳过")
            continue
        history = record.get("history")
        if isinstance(history, list):
            interval.operation_history = [
                dict(item) for item in history if isinstance(item, dict)
            ]
        interval.processed_data = _load_pair(
            arrays, record.get("processed"), warnings, curve.name, "处理结果"
        )
        interval.markers = _load_pair(
            arrays, record.get("markers"), warnings, curve.name, "峰标记"
        )
        curve.intervals.append(interval)


def _restore_derived(
    manifest: dict,
    curves: list[Curve],
    warnings: list[str],
) -> list[Curve]:
    """Rebuild derived curves from their source, operation and parameters."""
    records = manifest.get("derived")
    if not isinstance(records, list):
        return []
    by_id = {curve.id: curve for curve in curves}
    pending = [record for record in records if isinstance(record, dict)]
    restored: list[Curve] = []
    while pending:
        progress = False
        remaining: list[dict] = []
        for record in pending:
            base = by_id.get(str(record.get("source_curve_id") or ""))
            operation = record.get("operation")
            if base is None or not operation:
                remaining.append(record)
                continue
            source_range = None
            raw_range = record.get("source_range")
            if isinstance(raw_range, (list, tuple)) and len(raw_range) == 2:
                try:
                    low, high = sorted(
                        (float(raw_range[0]), float(raw_range[1]))
                    )
                    source_range = (low, high)
                except (TypeError, ValueError):
                    source_range = None
            base_x = base.x
            base_y = base.y
            if source_range is not None:
                mask = (base_x >= source_range[0]) & (
                    base_x <= source_range[1]
                )
                base_x = base_x[mask]
                base_y = base_y[mask]
                if base_x.size < 2:
                    warnings.append(
                        f"派生曲线「{record.get('name') or record.get('id')}」"
                        "的来源区间内采样点不足，已跳过"
                    )
                    progress = True
                    continue
            try:
                result = derive_from_arrays(
                    base_x,
                    base_y,
                    str(operation),
                    record.get("params") if isinstance(record.get("params"), dict) else {},
                )
            except Exception as exc:
                warnings.append(
                    f"派生曲线「{record.get('name') or record.get('id')}」"
                    f"无法重算：{exc}"
                )
                progress = True
                continue
            curve = Curve(
                id=str(record.get("id") or f"derived-{len(restored)}"),
                name=str(record.get("name") or result.label),
                x=result.x,
                y=result.y,
                color=str(record.get("color") or base.color),
                source_path=base.source_path,
                x_column=base.x_column,
                y_column=record.get("y_column") or f"{base.y_column or 'Y'} · {result.label}",
                sheet_name=base.sheet_name,
                comment_prefix=base.comment_prefix,
                start_row=base.start_row,
                start_col=base.start_col,
                header_mode=base.header_mode,
                visible=bool(record.get("visible", True)),
                line_width=float(record.get("line_width") or base.line_width),
                line_style=str(record.get("line_style") or base.line_style),
                mode=str(record.get("mode") or result.mode),
                plot_kind=str(record.get("plot_kind") or result.plot_kind),
                fill=bool(record.get("fill", False)),
                y_axis=str(record.get("y_axis") or "left"),
                marker_size=float(record.get("marker_size") or 6.0),
                histogram_bins=int(record.get("histogram_bins") or 0),
                error_pct=float(record.get("error_pct") or 0.0),
                derived=True,
                source_curve_id=base.id,
                source_range=source_range,
                operation=str(operation),
                operation_params=(
                    dict(record.get("params"))
                    if isinstance(record.get("params"), dict)
                    else {}
                ),
                operation_summary=str(record.get("summary") or ""),
                operation_time=str(record.get("time") or ""),
            )
            curves.append(curve)
            restored.append(curve)
            by_id[curve.id] = curve
            progress = True
        if not progress:
            for record in remaining:
                warnings.append(
                    f"派生曲线「{record.get('name') or record.get('id')}」"
                    "的上游曲线缺失，已跳过"
                )
            break
        pending = remaining
    return restored


def load_project(
    document: ProjectDocument,
    *,
    color_offset: int = 0,
    progress=None,
    cancelled=None,
) -> ProjectLoadResult:
    """Re-import sources and restore styles, intervals and view state."""
    started = time.perf_counter()
    report = progress or _noop_progress
    is_cancelled = cancelled or (lambda: False)
    warnings: list[str] = []

    manifest = document.manifest
    entries = manifest.get("curves") or []
    if not isinstance(entries, list):
        raise ValueError("工程清单中的曲线列表损坏")

    groups: dict[tuple[str, str | None, str, str, int, int, str], list[dict]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            warnings.append("跳过 1 条无法识别的曲线记录")
            continue
        source = entry.get("source")
        if not source:
            name = entry.get("name") or entry.get("id") or "未命名"
            warnings.append(f"曲线「{name}」缺少数据源路径，已跳过")
            continue
        sheet = entry.get("sheet")
        sheet_name = str(sheet) if isinstance(sheet, str) and sheet else None
        prefix = entry.get("comment_prefix")
        start_row = entry.get("start_row")
        start_col = entry.get("start_col")
        header_mode = entry.get("header_mode")
        key = (
            str(source),
            sheet_name,
            str(entry.get("x_column") or "X"),
            prefix if isinstance(prefix, str) else "#",
            start_row if isinstance(start_row, int) else 1,
            start_col if isinstance(start_col, int) else 1,
            header_mode if isinstance(header_mode, str) else "auto",
        )
        groups.setdefault(key, []).append(entry)

    total = max(1, len(groups))
    sources: list[ProjectSource] = []
    curves: list[Curve] = []

    for index, (
        (
            source_path,
            sheet_name,
            x_column,
            comment_prefix,
            start_row,
            start_col,
            header_mode,
        ),
        group,
    ) in enumerate(groups.items()):
        if is_cancelled():
            raise ImportCancelled()
        name = Path(source_path).name
        display = f"{name} · {sheet_name}" if sheet_name else name
        report(
            f"正在恢复 {display} · {x_column} → {len(group)} 条曲线…",
            int(index / total * 100),
        )
        if not Path(source_path).is_file():
            warnings.append(
                f"找不到数据源文件，已跳过 {len(group)} 条曲线：{source_path}"
            )
            continue

        y_columns: list[str] = []
        for entry in group:
            y_column = entry.get("y_column")
            if y_column and str(y_column) not in y_columns:
                y_columns.append(str(y_column))
        if not y_columns:
            warnings.append(f"{display} 的曲线记录缺少 Y 列，已跳过")
            continue

        try:
            info = probe_source(
                source_path,
                sheet_name,
                comment_prefix,
                start_row,
                start_col,
                header_mode,
            )
            result = import_selected_columns(
                info,
                x_column,
                y_columns,
                color_offset=color_offset + len(curves),
                cancelled=is_cancelled,
            )
        except ImportCancelled:
            raise
        except Exception as exc:
            warnings.append(f"无法恢复 {display}：{exc}")
            continue

        imported = {curve.y_column: curve for curve in result.curves}
        restored: list[Curve] = []
        for entry in group:
            curve = imported.get(str(entry.get("y_column") or ""))
            if curve is None:
                warnings.append(
                    f"{display} 中缺少 Y 列「{entry.get('y_column')}」，"
                    "已跳过该曲线"
                )
                continue
            _apply_curve_entry(curve, entry, document.arrays, warnings)
            restored.append(curve)
        if not restored:
            continue

        sources.append(ProjectSource(summary=result.summary, curves=restored))
        curves.extend(restored)

    derived = _restore_derived(manifest, curves, warnings)

    view = manifest.get("view")
    if not isinstance(view, dict):
        view = {}
    selected = manifest.get("selected")
    if not isinstance(selected, dict):
        selected = {}
    preset = manifest.get("preset")
    if not isinstance(preset, str) or not preset:
        preset = "SCIENCE 期刊"

    report("正在恢复视图与选中状态…", 100)
    return ProjectLoadResult(
        sources=sources,
        curves=curves,
        derived=derived,
        view=view,
        preset=preset,
        selected_curve_id=(
            str(selected["curve"]) if selected.get("curve") else None
        ),
        selected_interval_id=(
            str(selected["interval"]) if selected.get("interval") else None
        ),
        warnings=warnings,
        elapsed_s=time.perf_counter() - started,
    )
