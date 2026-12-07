"""PyInstaller entry point for the RPlot desktop application.

Supports a packaging-only self test:

    RPlot.exe --self-test <csv> <output.png> <report.json>
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def _self_test(csv_path: str, output_path: str, report_path: str) -> int:
    from rplot.app.main import create_application
    from rplot.app.main_window import MainWindow
    from rplot.data.readers import import_selected_columns, probe_source
    from rplot.export.matplotlib_export import export_curves
    from rplot.export.settings import CurveSnapshot, ExportSettings

    started = time.perf_counter()
    app = create_application([])
    window = MainWindow()
    window.show()
    app.processEvents()

    info = probe_source(csv_path)
    result = import_selected_columns(info, "time", ["signal_a", "signal_b"])
    window.canvas.set_curves(result.curves)
    window._curves = list(result.curves)
    window._update_metrics()
    app.processEvents()

    settings = ExportSettings(
        path=Path(output_path),
        preset="SCIENCE 期刊",
        format="png",
        dpi=200,
        width_in=3.2,
        height_in=2.4,
        view_only=False,
    )
    snapshots = [CurveSnapshot.from_curve(curve) for curve in result.curves]
    export = export_curves(snapshots, window.canvas.export_state(), settings)
    elapsed = time.perf_counter() - started

    report = {
        "ok": True,
        "curves": len(result.curves),
        "points": sum(curve.n_points for curve in result.curves),
        "png_bytes": export.n_bytes,
        "png_path": str(export.path),
        "version": __import__("rplot").__version__,
        "elapsed_s": round(elapsed, 3),
    }
    Path(report_path).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    window._project_dirty = False
    window.close()
    app.processEvents()
    return 0


def main() -> int:
    if len(sys.argv) >= 5 and sys.argv[1] == "--self-test":
        return _self_test(sys.argv[2], sys.argv[3], sys.argv[4])
    from rplot.app.main import main as run

    return run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
