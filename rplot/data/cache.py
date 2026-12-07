"""Parquet cache location and validation helpers.

Cache layout::

    <cache_root>/<source-fingerprint>/<selected-columns>.parquet
    <cache_root>/<source-fingerprint>/<selected-columns>.json

The environment variable ``RPLOT_CACHE_DIR`` overrides the platform cache
directory (used by tests and portable installs).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

CACHE_SCHEMA_VERSION = 1


def cache_root() -> Path:
    override = os.environ.get("RPLOT_CACHE_DIR")
    if override:
        return Path(override).expanduser()

    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "RPlot" / "cache"


def source_fingerprint(source: Path) -> str:
    stat = source.stat()
    raw = f"{source.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:16]


def cache_paths(
    source: Path,
    x_column: str,
    y_columns: list[str],
    sheet_name: str | None = None,
    comment_prefix: str = "",
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> tuple[Path, Path]:
    """Return cache file paths; sheet, comment prefix and range get own keys."""
    directory = cache_root() / source_fingerprint(source)
    parts = [x_column, *y_columns]
    if sheet_name:
        parts.insert(0, sheet_name)
    parts.append(f"comment={comment_prefix}")
    parts.append(f"start={start_row}:{start_col}:{header_mode}")
    key = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:12]
    return directory / f"{key}.parquet", directory / f"{key}.json"


def has_any_cache(
    source: Path,
    sheet_name: str | None = None,
    comment_prefix: str = "",
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> bool:
    try:
        directory = cache_root() / source_fingerprint(source)
    except OSError:
        return False
    if not directory.is_dir():
        return False
    for meta_path in directory.glob("*.json"):
        meta = read_meta(meta_path)
        if (
            meta is not None
            and meta.get("schema_version") == CACHE_SCHEMA_VERSION
            and meta.get("sheet_name") == sheet_name
            and meta.get("comment_prefix", "") == comment_prefix
            and int(meta.get("start_row", 1)) == start_row
            and int(meta.get("start_col", 1)) == start_col
            and meta.get("header_mode", "auto") == header_mode
        ):
            return True
    return False


def read_meta(meta_path: Path) -> dict[str, Any] | None:
    try:
        with meta_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def meta_matches(
    meta: dict[str, Any] | None,
    source: Path,
    x_column: str,
    y_columns: list[str],
    sheet_name: str | None = None,
    comment_prefix: str = "",
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> bool:
    if not meta:
        return False
    if meta.get("schema_version") != CACHE_SCHEMA_VERSION:
        return False
    if meta.get("sheet_name") != sheet_name:
        return False
    if meta.get("comment_prefix", "") != comment_prefix:
        return False
    if int(meta.get("start_row", 1)) != start_row:
        return False
    if int(meta.get("start_col", 1)) != start_col:
        return False
    if meta.get("header_mode", "auto") != header_mode:
        return False
    if meta.get("x_column") != x_column or meta.get("y_columns") != y_columns:
        return False
    try:
        return meta.get("fingerprint") == source_fingerprint(source)
    except OSError:
        return False


def cache_is_valid(
    source: Path,
    parquet_path: Path,
    meta_path: Path,
    x_column: str,
    y_columns: list[str],
    sheet_name: str | None = None,
    comment_prefix: str = "",
    start_row: int = 1,
    start_col: int = 1,
    header_mode: str = "auto",
) -> bool:
    if not parquet_path.is_file() or parquet_path.stat().st_size == 0:
        return False
    return meta_matches(
        read_meta(meta_path),
        source,
        x_column,
        y_columns,
        sheet_name,
        comment_prefix,
        start_row,
        start_col,
        header_mode,
    )
