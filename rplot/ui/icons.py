"""SVG icon loading with runtime recolouring.

Icons are read through :mod:`importlib.resources`, so the same code works from
a source checkout, a wheel, and a PyInstaller bundle.  Every SVG uses the
literal ``{color}`` token for its stroke, which lets the UI tint icons per
context (toolbar, accent action, disabled state) without shipping duplicates.
"""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

DEFAULT_ICON_COLOR = "#C9D1D9"


@lru_cache(maxsize=128)
def _svg_text(name: str) -> str:
    resource = files("rplot.resources").joinpath("icons", f"{name}.svg")
    return resource.read_text(encoding="utf-8")


def _render_svg(
    name: str, width: int, height: int, color: str | None = None
) -> QPixmap:
    svg = _svg_text(name)
    if color is not None:
        svg = svg.replace("{color}", color)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    if renderer.isValid():
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        renderer.render(painter, QRectF(0.0, 0.0, float(width), float(height)))
        painter.end()
    return QPixmap.fromImage(image)


def _render_pixmap(name: str, color: str, pixel_size: int) -> QPixmap:
    return _render_svg(name, pixel_size, pixel_size, color)


@lru_cache(maxsize=512)
def make_icon(name: str, color: str = DEFAULT_ICON_COLOR, size: int = 18) -> QIcon:
    """Return a crisp 1x/2x QIcon for ``name`` tinted with ``color``."""
    icon = QIcon()
    for scale in (1.0, 2.0):
        pixmap = _render_pixmap(name, color, max(1, int(round(size * scale))))
        pixmap.setDevicePixelRatio(scale)
        icon.addPixmap(pixmap)
    return icon


@lru_cache(maxsize=512)
def icon_pixmap(name: str, color: str = DEFAULT_ICON_COLOR, size: int = 18) -> QPixmap:
    """Return a high-DPI pixmap for use in QLabel headers / empty states."""
    pixmap = _render_pixmap(name, color, size * 2)
    pixmap.setDevicePixelRatio(2.0)
    return pixmap


@lru_cache(maxsize=8)
def logo_pixmap(size: int = 64) -> QPixmap:
    """Full-colour RPlot logo for the About dialog and headers."""
    pixmap = _render_svg("logo", size * 2, size * 2)
    pixmap.setDevicePixelRatio(2.0)
    return pixmap


@lru_cache(maxsize=8)
def illustration_pixmap(name: str, width: int = 320, height: int = 180) -> QPixmap:
    """Full-colour illustration (e.g. the empty state) at high DPI."""
    pixmap = _render_svg(name, width * 2, height * 2)
    pixmap.setDevicePixelRatio(2.0)
    return pixmap


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    """Multi-resolution application / window icon."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_render_pixmap("app", "#58A6FF", size))
    return icon


def color_swatch(color: str | QColor, size: int = 16) -> QIcon:
    """Small rounded colour chip used by the inspector."""
    qcolor = QColor(color)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(QColor("#484F58"), 1))
    painter.setBrush(qcolor)
    painter.drawRoundedRect(0.5, 0.5, size - 1.0, size - 1.0, 4, 4)
    painter.end()
    return QIcon(pixmap)
