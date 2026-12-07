"""Scientific themes: dark/light palettes, typography and stylesheet loading."""

from __future__ import annotations

from importlib.resources import files
import re

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

# Core palette (also used by custom-painted widgets).
BG = "#0D1117"
BG_DEEP = "#0A0E14"
BG_BAR = "#010409"
SURFACE = "#161B22"
SURFACE_ALT = "#21262D"
BORDER = "#30363D"
BORDER_SUBTLE = "#21262D"
TEXT = "#E6EDF3"
TEXT_SECONDARY = "#C9D1D9"
TEXT_MUTED = "#8B949E"
TEXT_DIM = "#6E7681"
ACCENT = "#58A6FF"
ACCENT_STRONG = "#1F6FEB"
GREEN = "#7EE787"
GREEN_STRONG = "#3FB950"
ORANGE = "#F0883E"
RED = "#F85149"

UI_FONT_STACK = (
    "Segoe UI",
    "Microsoft YaHei UI",
    "PingFang SC",
    "Noto Sans CJK SC",
    "Inter",
    "Noto Sans",
    "DejaVu Sans",
)


def _pick_ui_font() -> str:
    available = set(QFontDatabase.families())
    for family in UI_FONT_STACK:
        if family in available:
            return family
    return QApplication.font().family()


def _dark_palette() -> QPalette:
    palette = QPalette()
    color = QPalette.ColorRole
    group = QPalette.ColorGroup

    palette.setColor(color.Window, QColor(BG))
    palette.setColor(color.WindowText, QColor(TEXT_SECONDARY))
    palette.setColor(color.Base, QColor(BG))
    palette.setColor(color.AlternateBase, QColor(SURFACE))
    palette.setColor(color.ToolTipBase, QColor(SURFACE))
    palette.setColor(color.ToolTipText, QColor(TEXT))
    palette.setColor(color.Text, QColor(TEXT))
    palette.setColor(color.Button, QColor(SURFACE_ALT))
    palette.setColor(color.ButtonText, QColor(TEXT_SECONDARY))
    palette.setColor(color.BrightText, QColor(RED))
    palette.setColor(color.Highlight, QColor(ACCENT_STRONG))
    palette.setColor(color.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(color.Link, QColor(ACCENT))
    palette.setColor(color.LinkVisited, QColor(ACCENT))
    palette.setColor(color.PlaceholderText, QColor(TEXT_DIM))

    palette.setColor(group.Disabled, color.WindowText, QColor("#484F58"))
    palette.setColor(group.Disabled, color.Text, QColor("#484F58"))
    palette.setColor(group.Disabled, color.ButtonText, QColor("#484F58"))
    palette.setColor(group.Disabled, color.Highlight, QColor(SURFACE_ALT))
    palette.setColor(group.Disabled, color.HighlightedText, QColor(TEXT_DIM))
    return palette


def _light_palette() -> QPalette:
    palette = QPalette()
    color = QPalette.ColorRole
    group = QPalette.ColorGroup

    palette.setColor(color.Window, QColor("#F6F8FA"))
    palette.setColor(color.WindowText, QColor("#1F2328"))
    palette.setColor(color.Base, QColor("#FFFFFF"))
    palette.setColor(color.AlternateBase, QColor("#F0F3F6"))
    palette.setColor(color.ToolTipBase, QColor("#FFFFFF"))
    palette.setColor(color.ToolTipText, QColor("#1F2328"))
    palette.setColor(color.Text, QColor("#1F2328"))
    palette.setColor(color.Button, QColor("#EAEEF2"))
    palette.setColor(color.ButtonText, QColor("#24292F"))
    palette.setColor(color.BrightText, QColor("#CF222E"))
    palette.setColor(color.Highlight, QColor("#0969DA"))
    palette.setColor(color.HighlightedText, QColor("#FFFFFF"))
    palette.setColor(color.Link, QColor("#0969DA"))
    palette.setColor(color.LinkVisited, QColor("#0969DA"))
    palette.setColor(color.PlaceholderText, QColor("#6E7781"))

    palette.setColor(group.Disabled, color.WindowText, QColor("#8C959F"))
    palette.setColor(group.Disabled, color.Text, QColor("#8C959F"))
    palette.setColor(group.Disabled, color.ButtonText, QColor("#8C959F"))
    palette.setColor(group.Disabled, color.Highlight, QColor("#D8DEE4"))
    palette.setColor(group.Disabled, color.HighlightedText, QColor("#6E7781"))
    return palette


# Dark-to-light replacements applied to the shipped QSS.  Keeping one master
# stylesheet avoids maintaining two large copies that can drift apart.
_LIGHT_QSS = {
    "#010409": "#EAEEF2",
    "#0A0E14": "#FFFFFF",
    "#0B1017": "#F6F8FA",
    "#0D1117": "#F6F8FA",
    "#1158C7": "#0550AE",
    "#161B22": "#FFFFFF",
    "#1C2430": "#F0F3F6",
    "#1F6FEB": "#0969DA",
    "#21262D": "#D8DEE4",
    "#30363D": "#D0D7DE",
    "#388BFD": "#0969DA",
    "#3D444D": "#AFB8C1",
    "#3FB950": "#1A7F37",
    "#484F58": "#8C959F",
    "#58A6FF": "#0969DA",
    "#6E7681": "#6E7781",
    "#79C0FF": "#218BFF",
    "#7EE787": "#1A7F37",
    "#8B949E": "#57606A",
    "#C9D1D9": "#24292F",
    "#E6EDF3": "#1F2328",
    "#F0883E": "#BC4C00",
    "rgba(88, 166, 255, 0.16)": "rgba(9, 105, 218, 0.10)",
    "rgba(88, 166, 255, 0.12)": "rgba(9, 105, 218, 0.08)",
    "rgba(88, 166, 255, 0.08)": "rgba(9, 105, 218, 0.06)",
}


def load_stylesheet(theme: str = "dark") -> str:
    """Load the QSS from package resources (works from source and PyInstaller).

    ``{ICONS}`` is replaced with the on-disk icon directory so QSS can use
    subcontrol images without hard-coded paths or a compiled .qrc file.
    Light theme reuses the dark sheet with a colour substitution table.
    """
    icons_dir = str(files("rplot.resources").joinpath("icons")).replace("\\", "/")
    stylesheet = files("rplot.resources").joinpath("qss", "theme.qss").read_text(
        encoding="utf-8"
    )
    stylesheet = stylesheet.replace("{ICONS}", icons_dir)
    if theme == "light":
        for dark, light in _LIGHT_QSS.items():
            stylesheet = stylesheet.replace(dark, light)
        stylesheet = re.sub(
            r"rgba\(\s*88\s*,\s*166\s*,\s*255\s*,\s*([0-9.]+)\s*\)",
            lambda match: f"rgba(9, 105, 218, {match.group(1)})",
            stylesheet,
        )
        stylesheet = re.sub(
            r"rgba\(\s*13\s*,\s*17\s*,\s*23\s*,\s*([0-9.]+)\s*\)",
            lambda match: f"rgba(246, 248, 250, {match.group(1)})",
            stylesheet,
        )
    return stylesheet


def plot_colors(theme: str = "dark") -> dict:
    """Palette used by the pyqtgraph canvas."""
    if theme == "light":
        return {
            "background": "#FFFFFF",
            "foreground": "#57606A",
            "axis": "#57606A",
            "axis_text": "#57606A",
            "border": "#D0D7DE",
            "subtle": "#EAEEF2",
            "grid_alpha": 0.22,
            "crosshair": "#0969DA",
            "readout_fill": (255, 255, 255, 230),
            "readout_text": "#1F2328",
            "region": "#0969DA",
            "icon": "#24292F",
            "label": "#57606A",
            "legend_text": "#1F2328",
            "legend_bg": (255, 255, 255, 235),
            "empty_hint": "#57606A",
            "empty_bg": "#F6F8FA",
            "empty_card": "#FFFFFF",
        }
    return {
        "background": BG_DEEP,
        "foreground": TEXT_MUTED,
        "axis": BORDER,
        "axis_text": TEXT_DIM,
        "border": BORDER,
        "subtle": BORDER_SUBTLE,
        "grid_alpha": 0.16,
        "crosshair": ACCENT,
        "readout_fill": (10, 14, 20, 200),
        "readout_text": TEXT,
        "region": ACCENT,
        "icon": "#C9D1D9",
        "label": TEXT_MUTED,
        "legend_text": TEXT_MUTED,
        "legend_bg": (13, 17, 23, 205),
        "empty_hint": TEXT_DIM,
        "empty_bg": BG_DEEP,
        "empty_card": BG,
    }


def apply_theme(app: QApplication, theme: str = "dark") -> None:
    app.setStyle("Fusion")

    font = QFont(_pick_ui_font())
    font.setPixelSize(13)
    app.setFont(font)

    app.setPalette(_dark_palette() if theme != "light" else _light_palette())
    app.setStyleSheet(load_stylesheet(theme))
