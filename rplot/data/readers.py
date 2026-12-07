"""File probing and chunked import with a Parquet cache.

The functions in this module are Qt-free and fully unit-testable.  They accept
progress/cancel callbacks so the GUI layer can run them on a QThread without
freezing the main window.
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import logging
import math
import os
import time
import warnings
from pathlib import Path
from typing import Callable, Sequence

import numpy as np
import pandas as pd

from .cache import (
    CACHE_SCHEMA_VERSION,
    cache_is_valid,
    cache_paths,
    has_any_cache,
    read_meta,
    source_fingerprint,
)
from .curve import make_curve
from .model import (
    CSV_SUFFIXES,
    EXCEL_SUFFIXES,
    ColumnInfo,
    ImportResult,
    ImportSummary,
    SourceInfo,
)

logger = logging.getLogger(__name__)

SAMPLE_BYTES = 512 * 1024
PROBE_SAMPLE_ROWS = 300
PREVIEW_ROWS = 8
CSV_CHUNK_ROWS = 250_000
EXCEL_CHUNK_ROWS = 50_000
EXCEL_MAX_ROWS = 1_048_576
NUMERIC_RATIO = 0.8

ProgressCallback = Callable[[int, int], None]
CancelCallback = Callable[[], bool]


class DataImportError(RuntimeError):
    """A user-readable probe/import failure."""


class ImportCancelled(RuntimeError):
    """Raised when the user cancels an import."""


def _noop_progress(_done: int, _total: int) -> None:
    return


def _never_cancelled() -> bool:
    return False


# --------------------------------------------------------------------- utils
def _is_blank(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return False


def _is_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float, np.integer, np.floating)):
        return math.isfinite(float(value))
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        if not text:
            return False
        try:
            return math.isfinite(float(text))
        except ValueError:
            return False
    return False


def _format_cell(value: object) -> str:
    if _is_blank(value):
        return "—"
    if isinstance(value, (float, np.floating)):
        return f"{float(value):.6g}"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (_dt.datetime, _dt.date)):
        if isinstance(value, _dt.datetime):
            return value.strftime("%Y-%m-%d %H:%M")
        return value.strftime("%Y-%m-%d")
    if isinstance(value, str):
        text = value.strip()
        if text and _is_number(text):
            if text.isdigit():
                if len(text) > 15 or (len(text) > 1 and text.startswith("0")):
                    return text
                return str(int(text))
            return f"{float(text):.6g}"
        text = text.replace("\n", " ")
        return text if len(text) <= 48 else text[:47] + "…"
    text = str(value).replace("\n", " ").strip()
    return text if len(text) <= 48 else text[:47] + "…"


def _detect_encoding(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        raw.decode("gb18030")
        return "gb18030"
    except UnicodeDecodeError:
        return "latin-1"


def _detect_delimiter(text: str) -> str:
    sample = text[:65536]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        pass

    lines = [line for line in sample.splitlines() if line.strip()][:20]
    best = (",", 0.0)
    for delimiter in (",", ";", "\t", "|"):
        counts = [line.count(delimiter) for line in lines]
        positive = sum(count > 0 for count in counts)
        if not positive:
            continue
        consistency = positive / len(counts)
        median = sorted(counts)[len(counts) // 2]
        score = consistency * median
        if score > best[1]:
            best = (delimiter, score)
    return best[0]


def _parse_rows(text: str, delimiter: str, limit: int) -> list[list[str]]:
    rows: list[list[str]] = []
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    for row in reader:
        if any(str(cell).strip() for cell in row):
            rows.append([str(cell) for cell in row])
        if len(rows) >= limit:
            break
    return rows


def _filter_comment_lines(text: str, prefix: str) -> str:
    """Drop lines that start with the user-configured comment prefix."""
    if not prefix:
        return text
    kept = [
        line for line in text.splitlines() if not line.lstrip().startswith(prefix)
    ]
    return "\n".join(kept) + ("\n" if kept else "")


def _detect_header(first_row: Sequence[object], second_row: Sequence[object]) -> bool:
    if not first_row:
        return True
    first_numeric = sum(_is_number(value) for value in first_row)
    if not second_row:
        # A single all-text row is a header; a numeric row is one data point.
        return first_numeric == 0
    second_numeric = sum(_is_number(value) for value in second_row)
    return first_numeric == 0 and second_numeric > 0


def _resolve_header(
    mode: str,
    first_row: Sequence[object],
    second_row: Sequence[object],
) -> bool:
    if mode == "yes":
        return True
    if mode == "no":
        return False
    return _detect_header(first_row, second_row)


def _clean_names(columns: Sequence[object], width: int) -> list[str]:
    names: list[str] = []
    for index in range(width):
        raw = columns[index] if index < len(columns) else None
        name = str(raw).strip() if raw is not None else ""
        if not name or name.lower().startswith("unnamed:"):
            name = f"列 {index + 1}"
        names.append(name)

    seen: dict[str, int] = {}
    for index, name in enumerate(names):
        if name in seen:
            seen[name] += 1
            names[index] = f"{name} ({seen[name]})"
        else:
            seen[name] = 0
    return names


def _generated_names(width: int) -> list[str]:
    return [f"列 {index + 1}" for index in range(width)]


def _row_width(values: Sequence[object]) -> int:
    width = 0
    for index, value in enumerate(values):
        if not _is_blank(value):
            width = index + 1
    return width


def _frame_from_rows(rows: Sequence[Sequence[object]], names: list[str]) -> pd.DataFrame:
    width = len(names)
    padded = [
        list(row[:width]) + [None] * max(0, width - len(row))
        for row in rows
    ]
    return pd.DataFrame(padded, columns=names, dtype=object)


def _classify_column(values: Sequence[object]) -> tuple[str, bool]:
    non_empty = [value for value in values if not _is_blank(value)]
    if not non_empty:
        return "空", False

    numeric_count = sum(_is_number(value) for value in non_empty)
    if numeric_count / len(non_empty) >= NUMERIC_RATIO:
        return "数值", True

    sample = non_empty[:200]
    looks_like_date = any(
        isinstance(value, (_dt.datetime, _dt.date))
        or any(token in str(value) for token in ("-", "/", ":", "年"))
        for value in sample
    )
    if looks_like_date:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                parsed = pd.to_datetime(
                    pd.Series(sample), errors="coerce", format="mixed"
                )
            if float(parsed.notna().mean()) >= NUMERIC_RATIO:
                return "时间", False
        except (TypeError, ValueError, OverflowError):
            pass
    return "文本", False


def _columns_from_frame(frame: pd.DataFrame) -> list[ColumnInfo]:
    columns: list[ColumnInfo] = []
    for index, name in enumerate(frame.columns):
        dtype, numeric = _classify_column(frame.iloc[:, index].tolist())
        columns.append(
            ColumnInfo(index=index, name=str(name), dtype=dtype, numeric=numeric)
        )
    return columns


def _preview_from_frame(frame: pd.DataFrame) -> list[list[str]]:
    return [
        [_format_cell(value) for value in row]
        for row in frame.head(PREVIEW_ROWS).itertuples(index=False, name=None)
    ]


# --------------------------------------------------------------------- probe
def probe_source(
    path: str | Path,
    sheet_name: str | None = None,
    comment_prefix: str = "#",
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> SourceInfo:
    """Inspect a CSV/Excel file without loading the whole dataset.

    ``start_row`` / ``start_col`` are 1-based coordinates of the data region;
    ``header_mode`` is ``auto`` / ``yes`` / ``no``.
    """
    source = Path(path).expanduser()
    if not source.exists():
        raise DataImportError(f"文件不存在：{source}")
    if not source.is_file():
        raise DataImportError(f"不是文件：{source}")
    if header_mode not in {"auto", "yes", "no"}:
        raise DataImportError(f"未知表头模式：{header_mode}")
    start_row = max(1, int(start_row))
    start_col = max(1, int(start_col))

    suffix = source.suffix.lower()
    if suffix in CSV_SUFFIXES:
        return _probe_csv(
            source,
            delimiter="\t" if suffix == ".tsv" else None,
            comment_prefix=comment_prefix,
            start_row=start_row,
            start_col=start_col,
            header_mode=header_mode,
        )
    if suffix in EXCEL_SUFFIXES:
        return _probe_excel(
            source, sheet_name, start_row, start_col, header_mode
        )
    raise DataImportError(f"不支持的文件类型：{suffix or '未知'}")


def _probe_csv(
    source: Path,
    delimiter: str | None,
    comment_prefix: str = "#",
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> SourceInfo:
    size = source.stat().st_size
    if size == 0:
        raise DataImportError("文件为空，没有可读取的数据。")

    try:
        with source.open("rb") as handle:
            raw = handle.read(SAMPLE_BYTES)
    except OSError as exc:
        raise DataImportError(f"无法读取文件：{exc}") from exc

    encoding = _detect_encoding(raw)
    text = raw.decode(encoding, errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    if "\n" in text:
        text = text[: text.rfind("\n") + 1]
    lines = text.splitlines()
    if start_row > len(lines):
        raise DataImportError(
            f"起始行 {start_row} 超出可探测范围（约 {len(lines)} 行）"
        )
    lines = lines[start_row - 1:]
    offset = next(
        (index for index, line in enumerate(lines) if line.strip()), None
    )
    if offset is None:
        raise DataImportError("起始行之后没有可读取的数据。")
    first_row = start_row + offset
    lines = lines[offset:]
    if comment_prefix:
        lines = [
            line
            for line in lines
            if not line.lstrip().startswith(comment_prefix)
        ]
    if not lines:
        raise DataImportError("起始行之后没有可读取的数据。")
    text = "\n".join(lines) + "\n"

    delimiter = delimiter or _detect_delimiter(text)
    raw_rows = [
        row[start_col - 1:]
        for row in _parse_rows(text, delimiter, 3)
        if len(row) >= start_col
    ]
    if not raw_rows:
        raise DataImportError(f"起始列 {start_col} 超出文件列数。")
    has_header = _resolve_header(
        header_mode,
        raw_rows[0],
        raw_rows[1] if len(raw_rows) > 1 else [],
    )

    try:
        sample = pd.read_csv(
            io.StringIO(text),
            sep=delimiter,
            header=0 if has_header else None,
            nrows=PROBE_SAMPLE_ROWS,
            dtype=object,
            on_bad_lines="skip",
        )
    except Exception as exc:
        raise DataImportError(f"无法解析 CSV：{exc}") from exc

    if sample.shape[1] < start_col:
        raise DataImportError(f"起始列 {start_col} 超出文件列数。")
    sample = sample.iloc[:, start_col - 1:].copy()
    if sample.shape[1] == 0:
        raise DataImportError("未能识别出任何数据列。")

    width = int(sample.shape[1])
    if has_header:
        names = _clean_names(list(sample.columns), width)
    else:
        names = _generated_names(width)
    sample.columns = names

    lines = text.count("\n")
    if size <= len(raw):
        n_rows = max(0, lines - (1 if has_header else 0))
        rows_estimated = False
    else:
        estimated = int(lines * size / max(1, len(raw)))
        n_rows = max(0, estimated - (1 if has_header else 0))
        rows_estimated = True
    n_rows = max(n_rows, 0 if has_header else int(sample.shape[0]))

    return SourceInfo(
        path=source,
        kind="csv",
        columns=_columns_from_frame(sample),
        preview_rows=_preview_from_frame(sample),
        n_rows=n_rows,
        n_cols=width,
        file_size=size,
        rows_estimated=rows_estimated,
        delimiter=delimiter,
        encoding=encoding,
        has_header=has_header,
        data_start_row=first_row + (1 if has_header else 0),
        header_row=first_row if has_header else 0,
        cached=has_any_cache(
            source,
            comment_prefix=comment_prefix,
            start_row=start_row,
            start_col=start_col,
            header_mode=header_mode,
        ),
        comment_prefix=comment_prefix,
        start_row=start_row,
        start_col=start_col,
        header_mode=header_mode,
    )


def _probe_excel(
    source: Path,
    sheet_name: str | None = None,
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> SourceInfo:
    if source.suffix.lower() == ".xls":
        return _probe_xls(source, sheet_name, start_row, start_col, header_mode)
    return _probe_xlsx(source, sheet_name, start_row, start_col, header_mode)


def _reset_degenerate_dimension(worksheet) -> bool:
    """Handle sheets whose ``<dimension>`` tag lies (e.g. ``ref="A1"``).

    Read-only openpyxl trusts that tag and would expose a single cell even
    though the sheet contains millions of rows.  Resetting forces a real scan.
    """
    if (worksheet.max_row or 0) <= 1 and (worksheet.max_column or 0) <= 1:
        worksheet.reset_dimensions()
        return True
    return False


def _probe_xlsx(
    source: Path,
    sheet_name: str | None = None,
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> SourceInfo:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise DataImportError("读取 .xlsx 需要 openpyxl：pip install openpyxl") from exc

    try:
        workbook = load_workbook(filename=str(source), read_only=True, data_only=True)
    except Exception as exc:
        raise DataImportError(f"无法打开 Excel 文件：{exc}") from exc

    try:
        if (
            sheet_name
            and sheet_name in workbook.sheetnames
        ):
            worksheet = workbook[sheet_name]
        else:
            worksheet = workbook.active
        if worksheet is None or not hasattr(worksheet, "iter_rows"):
            worksheet = workbook.worksheets[0]
        sheet_names = list(workbook.sheetnames)
        degenerate = _reset_degenerate_dimension(worksheet)
        sample: list[list[object]] = []
        width = 0
        first_row: int | None = None
        for row_number, row in enumerate(
            worksheet.iter_rows(
                min_row=start_row,
                min_col=start_col,
                values_only=True,
            ),
            start=start_row,
        ):
            values = list(row)
            if all(_is_blank(value) for value in values):
                if first_row is None:
                    continue
                break
            if first_row is None:
                first_row = row_number
            sample.append(values)
            width = max(width, _row_width(values))
            if len(sample) >= PROBE_SAMPLE_ROWS:
                break

        if first_row is None or not sample:
            raise DataImportError("Excel 工作表为空。")

        has_header = _resolve_header(
            header_mode,
            sample[0],
            sample[1] if len(sample) > 1 else [],
        )
        data_start = first_row + (1 if has_header else 0)
        data_rows = sample[1:] if has_header else sample
        if not data_rows:
            raise DataImportError("Excel 工作表只有表头，没有数据行。")

        width = max(width, 1)
        names = (
            _clean_names(sample[0], width)
            if has_header
            else _generated_names(width)
        )
        frame = _frame_from_rows(data_rows, names)

        max_row = worksheet.max_row
        if not max_row:
            max_row = (
                EXCEL_MAX_ROWS
                if degenerate
                else first_row + len(sample) - 1
            )
        n_rows = max(0, max_row - data_start + 1)
        if n_rows == 0:
            n_rows = len(data_rows)

        return SourceInfo(
            path=source,
            kind="excel",
            columns=_columns_from_frame(frame),
            preview_rows=_preview_from_frame(frame),
            n_rows=n_rows,
            n_cols=width,
            file_size=source.stat().st_size,
            rows_estimated=True,
            sheet_name=worksheet.title,
            sheet_names=sheet_names,
            has_header=has_header,
            data_start_row=data_start,
            header_row=first_row,
            cached=has_any_cache(
                source,
                worksheet.title,
                start_row=start_row,
                start_col=start_col,
                header_mode=header_mode,
            ),
            start_row=start_row,
            start_col=start_col,
            header_mode=header_mode,
        )
    finally:
        workbook.close()


def _probe_xls(
    source: Path,
    sheet_name: str | None = None,
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> SourceInfo:
    try:
        import xlrd
    except ImportError as exc:
        raise DataImportError("读取 .xls 需要 xlrd：pip install xlrd") from exc

    try:
        workbook = xlrd.open_workbook(str(source), on_demand=True)
    except Exception as exc:
        raise DataImportError(f"无法打开 Excel 文件：{exc}") from exc

    try:
        sheet = (
            workbook.sheet_by_name(sheet_name)
            if sheet_name and sheet_name in workbook.sheet_names()
            else workbook.sheet_by_index(0)
        )
        sample: list[list[object]] = []
        width = 0
        first_row: int | None = None
        end_row = min(sheet.nrows, start_row - 1 + PROBE_SAMPLE_ROWS)
        for row_index in range(start_row - 1, end_row):
            values = list(sheet.row_values(row_index))[start_col - 1:]
            if all(_is_blank(value) for value in values):
                if first_row is None:
                    continue
                break
            if first_row is None:
                first_row = row_index + 1
            sample.append(values)
            width = max(width, _row_width(values))

        if first_row is None or not sample:
            raise DataImportError("Excel 工作表为空。")

        has_header = _resolve_header(
            header_mode,
            sample[0],
            sample[1] if len(sample) > 1 else [],
        )
        data_start = first_row + (1 if has_header else 0)
        data_rows = sample[1:] if has_header else sample
        if not data_rows:
            raise DataImportError("Excel 工作表只有表头，没有数据行。")

        width = max(width, 1)
        names = (
            _clean_names(sample[0], width)
            if has_header
            else _generated_names(width)
        )
        frame = _frame_from_rows(data_rows, names)

        return SourceInfo(
            path=source,
            kind="excel",
            columns=_columns_from_frame(frame),
            preview_rows=_preview_from_frame(frame),
            n_rows=max(0, sheet.nrows - (data_start - 1)),
            n_cols=width,
            file_size=source.stat().st_size,
            rows_estimated=False,
            sheet_name=sheet.name,
            sheet_names=list(workbook.sheet_names()),
            has_header=has_header,
            data_start_row=data_start,
            header_row=first_row,
            cached=has_any_cache(
                source,
                sheet.name,
                start_row=start_row,
                start_col=start_col,
                header_mode=header_mode,
            ),
            start_row=start_row,
            start_col=start_col,
            header_mode=header_mode,
        )
    finally:
        workbook.release_resources()


# -------------------------------------------------------------------- import
def import_selected_columns(
    source: str | Path | SourceInfo,
    x_column: str,
    y_columns: list[str],
    *,
    color_offset: int = 0,
    progress: ProgressCallback | None = None,
    cancelled: CancelCallback | None = None,
    chunk_rows: int = CSV_CHUNK_ROWS,
) -> ImportResult:
    """Read selected columns in chunks, cache them, and build immutable curves."""
    started = time.perf_counter()
    report = progress or _noop_progress
    is_cancelled = cancelled or _never_cancelled

    info = source if isinstance(source, SourceInfo) else probe_source(source)
    all_names = {column.name for column in info.columns}
    for name in [x_column, *y_columns]:
        if name not in all_names:
            raise DataImportError(f"未找到列「{name}」。")

    ordered_y: list[str] = []
    for name in y_columns:
        if name == x_column:
            continue
        if name not in ordered_y:
            ordered_y.append(name)
    if not ordered_y:
        raise DataImportError("请至少选择一个 Y 列。")

    parquet_path, meta_path = cache_paths(
        info.path,
        x_column,
        ordered_y,
        info.sheet_name,
        info.comment_prefix,
        info.start_row,
        info.start_col,
        info.header_mode,
    )
    if cache_is_valid(
        info.path,
        parquet_path,
        meta_path,
        x_column,
        ordered_y,
        info.sheet_name,
        info.comment_prefix,
        info.start_row,
        info.start_col,
        info.header_mode,
    ):
        try:
            return _load_cached(
                info,
                x_column,
                ordered_y,
                parquet_path,
                meta_path,
                color_offset,
                report,
                started,
            )
        except Exception as exc:
            logger.warning("缓存不可用，改为重新读取：%s", exc)

    if info.kind == "csv":
        return _import_csv(
            info,
            x_column,
            ordered_y,
            color_offset,
            report,
            is_cancelled,
            chunk_rows,
            started,
        )
    if info.path.suffix.lower() == ".xls":
        return _import_xls(
            info, x_column, ordered_y, color_offset, report, is_cancelled, started
        )
    return _import_xlsx(
        info, x_column, ordered_y, color_offset, report, is_cancelled, started
    )


class _ParquetCacheWriter:
    """Streaming Parquet writer; failure downgrades to a cache-less import."""

    def __init__(self, parquet_path: Path, meta_path: Path, y_columns: list[str]):
        self._parquet_path = parquet_path
        self._meta_path = meta_path
        self._tmp_path: Path | None = None
        self._writer = None
        self._schema = None
        self._pa = None
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq

            parquet_path.parent.mkdir(parents=True, exist_ok=True)
            self._tmp_path = parquet_path.with_name(parquet_path.name + ".tmp")
            self._schema = pa.schema(
                [("x", pa.float64())]
                + [(f"y{index}", pa.float64()) for index in range(len(y_columns))]
            )
            self._writer = pq.ParquetWriter(
                self._tmp_path, self._schema, compression="snappy"
            )
            self._pa = pa
        except Exception as exc:
            logger.warning("Parquet 缓存已禁用：%s", exc)
            self._writer = None
            self._cleanup_tmp()

    def __bool__(self) -> bool:
        return self._writer is not None

    def write(self, columns: dict[str, np.ndarray]) -> None:
        if self._writer is None:
            return
        arrays = []
        for name in ["x", *[f"y{index}" for index in range(len(self._schema) - 1)]]:
            array = np.ascontiguousarray(columns[name], dtype=np.float64)
            arrays.append(self._pa.array(array, type=self._pa.float64()))
        table = self._pa.Table.from_arrays(arrays, schema=self._schema)
        self._writer.write_table(table)

    def close(self, meta: dict) -> Path | None:
        if self._writer is None or self._tmp_path is None:
            return None
        try:
            self._writer.close()
            os.replace(self._tmp_path, self._parquet_path)
            meta_tmp = self._meta_path.with_name(self._meta_path.name + ".tmp")
            meta_tmp.write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(meta_tmp, self._meta_path)
            return self._parquet_path
        except Exception as exc:
            logger.warning("写入 Parquet 缓存失败：%s", exc)
            self._cleanup_tmp()
            return None

    def abort(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:
                pass
        self._cleanup_tmp()

    def _cleanup_tmp(self) -> None:
        if self._tmp_path is None:
            return
        try:
            self._tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


class _ImportSink:
    def __init__(
        self,
        info: SourceInfo,
        x_column: str,
        y_columns: list[str],
        parquet_path: Path,
        meta_path: Path,
        *,
        total_rows: int,
        progress: ProgressCallback,
        cancelled: CancelCallback,
        color_offset: int,
    ) -> None:
        self.info = info
        self.x_column = x_column
        self.y_columns = y_columns
        self._total_rows = total_rows
        self._progress = progress
        self._cancelled = cancelled
        self._color_offset = color_offset
        self._x_parts: dict[str, list[np.ndarray]] = {name: [] for name in y_columns}
        self._y_parts: dict[str, list[np.ndarray]] = {name: [] for name in y_columns}
        self._rows_seen = 0
        self._rows_kept = 0
        self._x_min = math.inf
        self._x_max = -math.inf
        self._cache = _ParquetCacheWriter(parquet_path, meta_path, y_columns)

    def add_frame(self, frame: pd.DataFrame) -> None:
        if self._cancelled():
            raise ImportCancelled()

        missing = [
            name
            for name in [self.x_column, *self.y_columns]
            if name not in frame.columns
        ]
        if missing:
            raise DataImportError(f"读取时缺少列：{', '.join(missing)}")

        x = pd.to_numeric(frame[self.x_column], errors="coerce").to_numpy(
            dtype=np.float64
        )
        valid_x = np.isfinite(x)
        y_arrays = {
            name: pd.to_numeric(frame[name], errors="coerce").to_numpy(
                dtype=np.float64
            )
            for name in self.y_columns
        }

        x_kept = x[valid_x]
        if x_kept.size:
            self._x_min = min(self._x_min, float(np.min(x_kept)))
            self._x_max = max(self._x_max, float(np.max(x_kept)))

        if self._cache:
            payload = {"x": x_kept}
            for index, name in enumerate(self.y_columns):
                payload[f"y{index}"] = y_arrays[name][valid_x]
            self._cache.write(payload)

        for name in self.y_columns:
            mask = valid_x & np.isfinite(y_arrays[name])
            if np.any(mask):
                self._x_parts[name].append(x[mask])
                self._y_parts[name].append(y_arrays[name][mask])

        self._rows_seen += int(len(frame))
        self._rows_kept += int(valid_x.sum())
        self._progress(self._rows_seen, self._total_rows or 0)

    def abort(self) -> None:
        self._cache.abort()

    def finish(self, started: float) -> ImportResult:
        curves = []
        warnings: list[str] = []
        for y_name in self.y_columns:
            x_parts = self._x_parts[y_name]
            y_parts = self._y_parts[y_name]
            if not x_parts:
                warnings.append(f"{y_name}：没有有效数值，已跳过")
                continue
            x = np.concatenate(x_parts)
            y = np.concatenate(y_parts)
            curves.append(
                make_curve(
                    x,
                    y,
                    source_path=self.info.path,
                    x_column=self.x_column,
                    y_column=y_name,
                    color_index=self._color_offset + len(curves),
                    sheet_name=self.info.sheet_name,
                    comment_prefix=self.info.comment_prefix,
                    start_row=self.info.start_row,
                    start_col=self.info.start_col,
                    header_mode=self.info.header_mode,
                )
            )

        if not curves:
            self._cache.abort()
            raise DataImportError(
                "所选列没有可绘制的数值数据，请检查 X / Y 列或文件内容。"
            )

        meta = {
            "schema_version": CACHE_SCHEMA_VERSION,
            "fingerprint": source_fingerprint(self.info.path),
            "source_path": str(self.info.path.resolve()),
            "sheet_name": self.info.sheet_name,
            "comment_prefix": self.info.comment_prefix,
            "start_row": self.info.start_row,
            "start_col": self.info.start_col,
            "header_mode": self.info.header_mode,
            "x_column": self.x_column,
            "y_columns": self.y_columns,
            "rows": self._rows_kept,
            "rows_seen": self._rows_seen,
            "n_skipped": max(0, self._rows_seen - self._rows_kept),
            "x_min": None if self._x_min is math.inf else self._x_min,
            "x_max": None if self._x_max is -math.inf else self._x_max,
            "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        }
        cache_path = self._cache.close(meta) if self._cache else None

        memory_bytes = sum(curve.memory_bytes for curve in curves)
        summary = ImportSummary(
            source=self.info,
            x_column=self.x_column,
            y_columns=[curve.y_column or "" for curve in curves],
            n_rows=self._rows_kept,
            n_skipped=max(0, self._rows_seen - self._rows_kept),
            n_points=sum(curve.n_points for curve in curves),
            memory_bytes=memory_bytes,
            elapsed_s=time.perf_counter() - started,
            cache_path=cache_path,
            from_cache=False,
            x_min=None if self._x_min is math.inf else self._x_min,
            x_max=None if self._x_max is -math.inf else self._x_max,
            warnings=warnings,
        )
        self._progress(
            max(self._rows_seen, 1), max(self._rows_seen, self._total_rows, 1)
        )
        return ImportResult(curves=curves, summary=summary)


def _import_csv(
    info: SourceInfo,
    x_column: str,
    y_columns: list[str],
    color_offset: int,
    progress: ProgressCallback,
    cancelled: CancelCallback,
    chunk_rows: int,
    started: float,
) -> ImportResult:
    by_name = {column.name: column for column in info.columns}
    selected_names = [x_column, *y_columns]
    indices = sorted(
        {
            info.start_col - 1 + by_name[name].index
            for name in selected_names
        }
    )
    name_by_absolute = {
        info.start_col - 1 + column.index: column.name
        for column in info.columns
    }
    names_in_order = [name_by_absolute[index] for index in indices]

    sink = _ImportSink(
        info,
        x_column,
        y_columns,
        *cache_paths(
            info.path,
            x_column,
            y_columns,
            info.sheet_name,
            info.comment_prefix,
            info.start_row,
            info.start_col,
            info.header_mode,
        ),
        total_rows=info.n_rows,
        progress=progress,
        cancelled=cancelled,
        color_offset=color_offset,
    )
    header_row = info.header_row or max(
        1, info.data_start_row - (1 if info.has_header else 0)
    )
    try:
        chunks = pd.read_csv(
            info.path,
            sep=info.delimiter,
            encoding=info.encoding,
            header=0 if info.has_header else None,
            skiprows=(
                max(0, header_row - 1)
                if info.has_header
                else max(0, info.data_start_row - 1)
            ),
            usecols=indices,
            comment=info.comment_prefix or None,
            chunksize=chunk_rows,
            low_memory=False,
            on_bad_lines="skip",
        )
        for chunk in chunks:
            if chunk.shape[1] != len(names_in_order):
                raise DataImportError(
                    "CSV 列数与表头不一致，请检查分隔符或文件内容。"
                )
            chunk.columns = names_in_order
            sink.add_frame(chunk)
    except ImportCancelled:
        sink.abort()
        raise
    except DataImportError:
        sink.abort()
        raise
    except Exception as exc:
        sink.abort()
        raise DataImportError(f"读取 CSV 失败：{exc}") from exc

    return sink.finish(started)


def _excel_frame(
    rows: Sequence[Sequence[object]], names: list[str]
) -> pd.DataFrame:
    return _frame_from_rows(rows, names)


def _import_xlsx(
    info: SourceInfo,
    x_column: str,
    y_columns: list[str],
    color_offset: int,
    progress: ProgressCallback,
    cancelled: CancelCallback,
    started: float,
) -> ImportResult:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise DataImportError("读取 .xlsx 需要 openpyxl：pip install openpyxl") from exc

    names = [column.name for column in info.columns]
    sink = _ImportSink(
        info,
        x_column,
        y_columns,
        *cache_paths(
            info.path,
            x_column,
            y_columns,
            info.sheet_name,
            info.comment_prefix,
            info.start_row,
            info.start_col,
            info.header_mode,
        ),
        total_rows=info.n_rows,
        progress=progress,
        cancelled=cancelled,
        color_offset=color_offset,
    )

    workbook = None
    try:
        workbook = load_workbook(
            filename=str(info.path), read_only=True, data_only=True
        )
        worksheet = (
            workbook[info.sheet_name]
            if info.sheet_name and info.sheet_name in workbook.sheetnames
            else workbook.worksheets[0]
        )
        _reset_degenerate_dimension(worksheet)
        rows: list[Sequence[object]] = []
        width = info.n_cols
        for row in worksheet.iter_rows(
            min_row=max(1, info.data_start_row),
            min_col=max(1, info.start_col),
            max_col=max(1, info.start_col) + width - 1,
            values_only=True,
        ):
            if cancelled():
                raise ImportCancelled()
            values = list(row[:width])
            if len(values) < width:
                values.extend([None] * (width - len(values)))
            rows.append(values)
            if len(rows) >= EXCEL_CHUNK_ROWS:
                sink.add_frame(_excel_frame(rows, names))
                rows.clear()
        if rows:
            sink.add_frame(_excel_frame(rows, names))
    except ImportCancelled:
        sink.abort()
        raise
    except DataImportError:
        sink.abort()
        raise
    except Exception as exc:
        sink.abort()
        raise DataImportError(f"读取 Excel 失败：{exc}") from exc
    finally:
        if workbook is not None:
            workbook.close()

    return sink.finish(started)


def _import_xls(
    info: SourceInfo,
    x_column: str,
    y_columns: list[str],
    color_offset: int,
    progress: ProgressCallback,
    cancelled: CancelCallback,
    started: float,
) -> ImportResult:
    try:
        import xlrd
    except ImportError as exc:
        raise DataImportError("读取 .xls 需要 xlrd：pip install xlrd") from exc

    names = [column.name for column in info.columns]
    sink = _ImportSink(
        info,
        x_column,
        y_columns,
        *cache_paths(
            info.path,
            x_column,
            y_columns,
            info.sheet_name,
            info.comment_prefix,
            info.start_row,
            info.start_col,
            info.header_mode,
        ),
        total_rows=info.n_rows,
        progress=progress,
        cancelled=cancelled,
        color_offset=color_offset,
    )

    workbook = None
    try:
        workbook = xlrd.open_workbook(str(info.path), on_demand=True)
        sheet = (
            workbook.sheet_by_name(info.sheet_name)
            if info.sheet_name
            else workbook.sheet_by_index(0)
        )
        start_index = max(0, info.data_start_row - 1)
        rows: list[Sequence[object]] = []
        width = info.n_cols
        for row_index in range(start_index, sheet.nrows):
            if cancelled():
                raise ImportCancelled()
            values = list(
                sheet.row_values(row_index)[
                    info.start_col - 1:info.start_col - 1 + width
                ]
            )
            if len(values) < width:
                values.extend([None] * (width - len(values)))
            rows.append(values)
            if len(rows) >= EXCEL_CHUNK_ROWS:
                sink.add_frame(_excel_frame(rows, names))
                rows.clear()
        if rows:
            sink.add_frame(_excel_frame(rows, names))
    except ImportCancelled:
        sink.abort()
        raise
    except DataImportError:
        sink.abort()
        raise
    except Exception as exc:
        sink.abort()
        raise DataImportError(f"读取 Excel 失败：{exc}") from exc
    finally:
        if workbook is not None:
            workbook.release_resources()

    return sink.finish(started)


def _load_cached(
    info: SourceInfo,
    x_column: str,
    y_columns: list[str],
    parquet_path: Path,
    meta_path: Path,
    color_offset: int,
    progress: ProgressCallback,
    started: float,
) -> ImportResult:
    meta = read_meta(meta_path)
    if not meta:
        raise DataImportError("缓存元数据缺失。")

    total = int(meta.get("rows", 0) or 0)
    progress(0, total)
    try:
        frame = pd.read_parquet(
            parquet_path,
            columns=["x", *[f"y{index}" for index in range(len(y_columns))]],
        )
    except Exception as exc:
        raise DataImportError(f"缓存读取失败：{exc}") from exc

    x_all = frame["x"].to_numpy(dtype=np.float64)
    valid_x = np.isfinite(x_all)
    curves = []
    warnings: list[str] = []
    for index, y_name in enumerate(y_columns):
        y_all = frame[f"y{index}"].to_numpy(dtype=np.float64)
        mask = valid_x & np.isfinite(y_all)
        x = x_all[mask]
        y = y_all[mask]
        if x.size == 0:
            warnings.append(f"{y_name}：没有有效数值，已跳过")
            continue
        curves.append(
            make_curve(
                x,
                y,
                source_path=info.path,
                x_column=x_column,
                y_column=y_name,
                color_index=color_offset + len(curves),
                sheet_name=info.sheet_name,
                comment_prefix=info.comment_prefix,
                start_row=info.start_row,
                start_col=info.start_col,
                header_mode=info.header_mode,
            )
        )

    if not curves:
        raise DataImportError("缓存中没有可绘制的数值数据。")

    x_kept = x_all[valid_x]
    x_min = float(np.min(x_kept)) if x_kept.size else None
    x_max = float(np.max(x_kept)) if x_kept.size else None
    memory_bytes = sum(curve.memory_bytes for curve in curves)
    n_rows = int(valid_x.sum())
    summary = ImportSummary(
        source=info,
        x_column=x_column,
        y_columns=[curve.y_column or "" for curve in curves],
        n_rows=n_rows,
        n_skipped=max(0, int(meta.get("n_skipped", 0) or 0)),
        n_points=sum(curve.n_points for curve in curves),
        memory_bytes=memory_bytes,
        elapsed_s=time.perf_counter() - started,
        cache_path=parquet_path,
        from_cache=True,
        x_min=x_min,
        x_max=x_max,
        warnings=warnings,
    )
    progress(max(n_rows, 1), max(n_rows, 1))
    return ImportResult(curves=curves, summary=summary)
