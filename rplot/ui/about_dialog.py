"""About dialog with the third-party component and license inventory."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..app.i18n import current_language, tr
from .icons import logo_pixmap

_COMPONENTS = (
    ("Python", "3.15", "PSF-2.0", "https://www.python.org/"),
    ("Qt / PySide6", "6.12", "LGPL-3.0 / GPL-3.0", "https://www.qt.io/"),
    ("pyqtgraph", "0.14", "MIT", "https://www.pyqtgraph.org/"),
    ("NumPy", "2.x", "BSD-3-Clause", "https://numpy.org/"),
    ("SciPy", "1.x", "BSD-3-Clause", "https://scipy.org/"),
    ("pandas", "3.x", "BSD-3-Clause", "https://pandas.pydata.org/"),
    ("PyArrow", "26.x", "Apache-2.0", "https://arrow.apache.org/"),
    ("openpyxl", "3.x", "MIT", "https://openpyxl.readthedocs.io/"),
    ("xlrd", "2.x", "BSD-3-Clause", "https://xlrd.readthedocs.io/"),
    ("Matplotlib", "3.x", "PSF / BSD-compatible", "https://matplotlib.org/"),
    ("Pillow", "13.x", "MIT-CMU / HPND", "https://python-pillow.org/"),
    ("PyOpenGL", "3.x", "BSD-3-Clause", "https://pyopengl.sourceforge.net/"),
    ("lxml (optional)", "6.x", "BSD-3-Clause", "https://lxml.de/"),
    ("DejaVu Fonts", "2.x", "Bitstream Vera license", "https://dejavu-fonts.github.io/"),
)


class AboutDialog(QDialog):
    """Scrollable about box listing runtime components and license notices."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AboutDialog")
        self.setWindowTitle(tr("关于 RPlot"))
        self.setMinimumSize(620, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        logo = QLabel()
        logo.setObjectName("AboutLogo")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setPixmap(logo_pixmap(72))
        layout.addWidget(logo)

        self._browser = QTextBrowser()
        self._browser.setObjectName("AboutBrowser")
        self._browser.setOpenExternalLinks(True)
        self._browser.setHtml(self._html())
        layout.addWidget(self._browser, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        close_button.setText(tr("关闭"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def showEvent(self, event) -> None:
        """Rebuild the HTML so it always follows the active language."""
        self.setWindowTitle(tr("关于 RPlot"))
        self._browser.setHtml(self._html())
        super().showEvent(event)

    def _html(self) -> str:
        zh = current_language() == "zh"
        intro = (
            "RPlot 是一个面向顶级期刊投稿的 2D 科学绘图与数据处理工作台。"
            if zh
            else "RPlot is a 2D scientific plotting and data-processing studio "
            "designed for publication-quality figures."
        )
        components_title = (
            "开源组件与许可证" if zh else "Open-source components and licenses"
        )
        own_license = (
            "RPlot 自身以 GNU General Public License v3.0（GPL-3.0-only）发布。"
            if zh
            else "RPlot itself is released under the GNU General Public License "
            "v3.0 only (GPL-3.0-only)."
        )
        qt_notice = (
            "Qt / PySide6 通过动态链接以 LGPLv3 使用；RPlot 未修改 Qt 源码。"
            if zh
            else "Qt / PySide6 is used through dynamic linking under LGPLv3; "
            "RPlot does not modify the Qt source code."
        )
        trademark = (
            "所有第三方名称与商标归其各自所有者。"
            if zh
            else "All third-party names and trademarks belong to their owners."
        )
        columns = (
            ("组件", "版本", "许可证", "项目")
            if zh
            else ("Component", "Version", "License", "Project")
        )
        notices_title = "许可证声明" if zh else "License notices"
        rows = "".join(
            f"<tr><td>{name}</td><td>{version}</td>"
            f"<td>{license_name}</td>"
            f"<td><a href='{url}'>{url}</a></td></tr>"
            for name, version, license_name, url in _COMPONENTS
        )
        return f"""
        <html><body style="font-family: 'Segoe UI', 'Microsoft YaHei UI', sans-serif;">
          <h2 style="margin-bottom:4px;">RPlot {__version__}</h2>
          <p style="margin-top:0;">{intro}</p>
          <h3>{components_title}</h3>
          <table cellpadding="5" cellspacing="0" border="0" width="100%">
            <thead><tr style="text-align:left;">
              <th>{columns[0]}</th><th>{columns[1]}</th>
              <th>{columns[2]}</th><th>{columns[3]}</th>
            </tr></thead>
            <tbody>{rows}</tbody>
          </table>
          <h3>{notices_title}</h3>
          <p>{own_license}</p>
          <p>{qt_notice}</p>
          <p>{trademark}</p>
        </body></html>
        """


def show_about(parent: QWidget | None = None) -> None:
    dialog = AboutDialog(parent)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()
