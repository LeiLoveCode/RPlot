"""Background workers for probing and importing data."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..data.model import SourceInfo
from ..data.readers import (
    DataImportError,
    ImportCancelled,
    import_selected_columns,
    probe_source,
)
from ..project import load_project, read_project, save_project

logger = logging.getLogger(__name__)


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, DataImportError):
        return str(exc)
    if isinstance(exc, ImportCancelled):
        return "导入已取消"
    if isinstance(exc, MemoryError):
        return "内存不足：请关闭其他应用，或先在列选择中减少 Y 列数量。"
    if isinstance(exc, PermissionError):
        return f"没有文件访问权限：{exc}"
    return f"{type(exc).__name__}: {exc}"


class ProbeWorker(QThread):
    """Inspect a file (delimiter/header/columns/preview) off the UI thread."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        path: str,
        sheet_name: str | None = None,
        comment_prefix: str = "#",
        start_row: int = 1,
        start_col: int = 1,
        header_mode: str = "auto",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._path = path
        self._sheet_name = sheet_name
        self._comment_prefix = comment_prefix
        self._start_row = start_row
        self._start_col = start_col
        self._header_mode = header_mode

    def run(self) -> None:  # noqa: D401 - Qt entry point
        try:
            info = probe_source(
                self._path,
                self._sheet_name,
                self._comment_prefix,
                self._start_row,
                self._start_col,
                self._header_mode,
            )
        except Exception as exc:
            logger.exception("分析文件失败：%s", self._path)
            self.failed.emit(friendly_error(exc))
        else:
            self.succeeded.emit(info)


class ImportWorker(QThread):
    """Read selected columns, write the Parquet cache and build curves."""
    progress = Signal(int, int)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        info: SourceInfo,
        x_column: str,
        y_columns: list[str],
        color_offset: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._info = info
        self._x_column = x_column
        self._y_columns = y_columns
        self._color_offset = color_offset
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    @property
    def is_cancelling(self) -> bool:
        return self._cancel_event.is_set()

    def run(self) -> None:  # noqa: D401 - Qt entry point
        try:
            result = import_selected_columns(
                self._info,
                self._x_column,
                self._y_columns,
                color_offset=self._color_offset,
                progress=self._emit_progress,
                cancelled=self._cancel_event.is_set,
            )
        except ImportCancelled:
            self.cancelled.emit()
        except Exception as exc:
            logger.exception("导入失败：%s", self._info.path)
            self.failed.emit(friendly_error(exc))
        else:
            self.succeeded.emit(result)

    def _emit_progress(self, done: int, total: int) -> None:
        self.progress.emit(done, total)


class ProcessingWorker(QThread):
    """Run one interval operation off the UI thread.

    SciPy filtering can take seconds on a large interval, so the calculation
    happens here while the window stays interactive.
    """

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, job, parent=None) -> None:
        super().__init__(parent)
        self._job = job

    def run(self) -> None:  # noqa: D401 - Qt entry point
        try:
            result = self._job()
        except Exception as exc:
            logger.exception("区间处理失败")
            if isinstance(exc, ValueError):
                self.failed.emit(str(exc))
            else:
                self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.succeeded.emit(result)


class ProjectSaveWorker(QThread):
    """Write a prepared project manifest and result arrays to disk."""

    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        path: str,
        manifest: dict,
        arrays: dict,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._path = path
        self._manifest = manifest
        self._arrays = arrays

    def run(self) -> None:  # noqa: D401 - Qt entry point
        try:
            result = save_project(self._path, self._manifest, self._arrays)
        except Exception as exc:
            logger.exception("保存工程失败：%s", self._path)
            if isinstance(exc, (ValueError, OSError)):
                self.failed.emit(str(exc))
            else:
                self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.succeeded.emit(result)


class ProjectLoadWorker(QThread):
    """Read a project archive and re-import its data sources."""

    stage = Signal(str)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, path: str, color_offset: int = 0, parent=None) -> None:
        super().__init__(parent)
        self._path = path
        self._color_offset = color_offset
        self._cancel_event = threading.Event()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: D401 - Qt entry point
        try:
            document = read_project(self._path)
            result = load_project(
                document,
                color_offset=self._color_offset,
                progress=lambda message, _percent: self.stage.emit(message),
                cancelled=self._cancel_event.is_set,
            )
        except ImportCancelled:
            self.cancelled.emit()
        except Exception as exc:
            logger.exception("打开工程失败：%s", self._path)
            if isinstance(exc, (ValueError, FileNotFoundError)):
                self.failed.emit(str(exc))
            else:
                self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            result.path = Path(self._path)
            self.succeeded.emit(result)


class ExportWorker(QThread):
    """Render a publication figure off the UI thread."""

    progress = Signal(str, int, int)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, job, parent=None, *, with_progress: bool = False) -> None:
        super().__init__(parent)
        self._job = job
        self._with_progress = with_progress

    def run(self) -> None:  # noqa: D401 - Qt entry point
        try:
            result = (
                self._job(self._emit_progress)
                if self._with_progress
                else self._job()
            )
        except Exception as exc:
            logger.exception("导出图形失败")
            if isinstance(exc, ValueError):
                self.failed.emit(str(exc))
            else:
                self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.succeeded.emit(result)

    def _emit_progress(self, message: str, done: int, total: int) -> None:
        self.progress.emit(message, done, total)


