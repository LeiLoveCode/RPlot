"""Data-layer value objects shared by readers and the UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .curve import Curve

CSV_SUFFIXES = {".csv", ".tsv", ".txt"}
EXCEL_SUFFIXES = {".xlsx", ".xls"}
SUPPORTED_SUFFIXES = CSV_SUFFIXES | EXCEL_SUFFIXES

FileKind = Literal["csv", "excel"]

_DELIMITER_NAMES = {
    ",": "逗号",
    "\t": "制表符",
    ";": "分号",
    "|": "竖线",
    " ": "空格",
}


@dataclass(frozen=True)
class ColumnInfo:
    index: int
    name: str
    dtype: str
    numeric: bool

    @property
    def type_hint(self) -> str:
        return self.dtype


@dataclass
class SourceInfo:
    path: Path
    kind: FileKind
    columns: list[ColumnInfo]
    preview_rows: list[list[str]]
    n_rows: int
    n_cols: int
    file_size: int
    rows_estimated: bool = True
    delimiter: str | None = None
    encoding: str | None = None
    sheet_name: str | None = None
    sheet_names: list[str] = field(default_factory=list)
    has_header: bool = True
    data_start_row: int = 0
    header_row: int = 0
    cached: bool = False
    comment_prefix: str = ""
    start_row: int = 1
    start_col: int = 1
    header_mode: str = "auto"

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def numeric_columns(self) -> list[ColumnInfo]:
        return [column for column in self.columns if column.numeric]

    @property
    def format_label(self) -> str:
        if self.kind == "excel":
            return f"Excel · {self.sheet_name or 'Sheet1'}"
        delimiter = self.delimiter or ","
        return f"{self.path.suffix.lstrip('.').upper()} · {_DELIMITER_NAMES.get(delimiter, repr(delimiter))}分隔"

    @property
    def rows_label(self) -> str:
        prefix = "约 " if self.rows_estimated else ""
        return f"{prefix}{self.n_rows:,} 行"

    @property
    def size_label(self) -> str:
        value = float(self.file_size)
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024.0 or unit == "GB":
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
            value /= 1024.0
        return f"{value:.1f} GB"


@dataclass
class ImportSummary:
    source: SourceInfo
    x_column: str
    y_columns: list[str]
    n_rows: int
    n_skipped: int
    n_points: int
    memory_bytes: int
    elapsed_s: float
    cache_path: Path | None = None
    from_cache: bool = False
    x_min: float | None = None
    x_max: float | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def memory_mb(self) -> float:
        return self.memory_bytes / (1024.0 * 1024.0)


@dataclass
class ImportResult:
    curves: list[Curve]
    summary: ImportSummary
