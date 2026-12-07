"""Parameter dialogs for interval peak finding, filtering and smoothing."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..app.theme import ACCENT
from ..processing.operations import FILTER_LABELS, OperationError
from .icons import icon_pixmap

_TITLES = {
    "peaks": "寻峰分析",
    "filter": "区间滤波",
    "smooth": "区间平滑",
}
_ICONS = {"peaks": "activity", "filter": "settings-2", "smooth": "waves"}


class ProcessingDialog(QDialog):
    """Collects one operation's parameters for the current interval."""

    def __init__(
        self,
        kind: str,
        curve_name: str,
        interval_text: str,
        n_samples: int,
        sample_step: float | None,
        parent: QWidget | None = None,
        *,
        whole_curve: bool = False,
    ) -> None:
        super().__init__(parent)
        self.kind = kind
        self._whole_curve = bool(whole_curve)
        self._n_samples = int(n_samples)
        self._step = (
            float(sample_step)
            if sample_step is not None and sample_step > 0
            else None
        )
        self._nyquist = (0.5 / self._step) if self._step else None

        self.setObjectName("ProcessingDialog")
        if self._whole_curve:
            whole_titles = {
                "peaks": "整条曲线寻峰",
                "filter": "整条曲线滤波",
                "smooth": "整条曲线平滑",
            }
            self.setWindowTitle(whole_titles.get(kind, "整条曲线处理"))
        else:
            self.setWindowTitle(_TITLES.get(kind, "区间处理"))
        self.setModal(True)
        self.setMinimumWidth(440)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        root.addLayout(self._build_header(curve_name, interval_text))
        root.addLayout(self._build_chips(interval_text))

        card = QFrame()
        card.setObjectName("ProcessingCard")
        body = QVBoxLayout(card)
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(9)
        if kind == "peaks":
            self._build_peaks(body)
        elif kind == "filter":
            self._build_filter(body)
        else:
            self._build_smooth(body)
        root.addWidget(card)

        hint = QLabel(
            "处理结果会生成一条独立派生曲线，可在左侧单独显示、隐藏、配色与导出；"
            "原始 X / Y 数据保持只读。"
            if self._whole_curve
            else "处理结果只写入当前区间，原始 X / Y 数据保持只读。"
        )
        hint.setObjectName("DialogHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        cancel_button = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        ok_button.setText("应用")
        ok_button.setObjectName("PrimaryButton")
        cancel_button.setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ------------------------------------------------------------------ build
    def _build_header(self, curve_name: str, interval_text: str) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)

        icon = QLabel()
        icon.setObjectName("DialogIcon")
        icon.setFixedSize(40, 40)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(icon_pixmap(_ICONS.get(self.kind, "activity"), ACCENT, 20))
        header.addWidget(icon)

        text = QVBoxLayout()
        text.setSpacing(2)
        title_text = _TITLES.get(self.kind, "区间处理")
        if self._whole_curve:
            title_text = "整条曲线" + title_text.replace("区间", "")
        title = QLabel(title_text)
        title.setObjectName("DialogTitle")
        subtitle = QLabel(f"{curve_name} · {interval_text}")
        subtitle.setObjectName("DialogSubtitle")
        subtitle.setWordWrap(True)
        text.addWidget(title)
        text.addWidget(subtitle)
        header.addLayout(text, 1)
        return header

    def _build_chips(self, interval_text: str) -> QHBoxLayout:
        chips = QHBoxLayout()
        chips.setSpacing(8)
        chips.addWidget(self._chip(f"{self._n_samples:,} 个采样点"))
        if self._step is not None:
            chips.addWidget(self._chip(f"Δx ≈ {self._step:.6g}"))
            chips.addWidget(self._chip(f"f_s ≈ {1.0 / self._step:.6g}"))
        chips.addStretch(1)
        return chips

    @staticmethod
    def _chip(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("MetaChip")
        return label

    def _build_peaks(self, layout: QVBoxLayout) -> None:
        section = QLabel("寻峰目标")
        section.setObjectName("DialogSection")
        layout.addWidget(section)

        self._peak_count = QSpinBox()
        self._peak_count.setRange(1, 1000)
        self._peak_count.setValue(1)
        self._peak_count.setSuffix(" 个")
        self._peak_count.setToolTip(
            "1 表示寻找全局最大值；大于 1 时保留最高的若干个局部峰"
        )
        layout.addWidget(self._form_row("峰值数量", self._peak_count))
        count_hint = QLabel(
            "默认寻找最大值（含端点）。需要多峰时输入数量，"
            "再按需设置下方的可选限制条件。"
        )
        count_hint.setObjectName("DialogHint")
        count_hint.setWordWrap(True)
        layout.addWidget(count_hint)

        section = QLabel("限制条件（可选）")
        section.setObjectName("DialogSection")
        layout.addWidget(section)

        self._height_check, self._height = self._optional_spin(
            -1e12, 1e12, 4, 0.0, 1.0
        )
        layout.addWidget(self._optional_row("高度下限", self._height_check, self._height))
        self._prominence_check, self._prominence = self._optional_spin(
            0.0, 1e12, 4, 0.0, 1.0
        )
        layout.addWidget(
            self._optional_row(
                "突出度下限", self._prominence_check, self._prominence
            )
        )
        self._distance_check, self._distance = self._optional_spin(
            1, 1_000_000, 0, 1.0, 1.0, integer=True, suffix=" 点"
        )
        layout.addWidget(
            self._optional_row("最小峰间距", self._distance_check, self._distance)
        )
        self._width_check, self._width = self._optional_spin(
            0.5, 1_000_000.0, 1, 1.0, 1.0, suffix=" 点"
        )
        layout.addWidget(
            self._optional_row("最小峰宽", self._width_check, self._width)
        )

        hint = QLabel(
            "峰间距与峰宽以采样点为单位；未勾选的限制不会参与计算，"
            "全部留空时检测所有局部极大值。"
        )
        hint.setObjectName("DialogHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    @staticmethod
    def _optional_spin(
        minimum: float,
        maximum: float,
        decimals: int,
        value: float,
        step: float,
        *,
        integer: bool = False,
        suffix: str = "",
    ) -> tuple[QCheckBox, QSpinBox | QDoubleSpinBox]:
        check = QCheckBox()
        if integer:
            spin = QSpinBox()
            spin.setRange(int(minimum), int(maximum))
            spin.setSingleStep(int(step))
        else:
            spin = QDoubleSpinBox()
            spin.setRange(float(minimum), float(maximum))
            spin.setDecimals(int(decimals))
            spin.setSingleStep(float(step))
        spin.setValue(int(value) if integer else float(value))
        spin.setSuffix(suffix)
        spin.setFixedWidth(128)
        spin.setEnabled(False)
        check.toggled.connect(spin.setEnabled)
        return check, spin

    def _optional_row(
        self, title: str, check: QCheckBox, spin: QWidget
    ) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        check.setText(title)
        layout.addWidget(check, 1)
        layout.addWidget(spin)
        return row

    def _build_filter(self, layout: QVBoxLayout) -> None:
        self._filter_kind = QComboBox()
        for key, label in FILTER_LABELS.items():
            self._filter_kind.addItem(label, key)
        self._filter_kind.currentIndexChanged.connect(self._update_filter_fields)
        layout.addWidget(self._form_row("滤波器", self._filter_kind))

        nyquist = self._nyquist if self._nyquist else 1.0
        self._cutoff = QDoubleSpinBox()
        self._cutoff.setRange(max(1e-9, nyquist * 1e-6), nyquist * 0.999)
        self._cutoff.setDecimals(6)
        self._cutoff.setSingleStep(max(1e-6, nyquist / 50.0))
        self._cutoff.setValue(nyquist * 0.25)
        layout.addWidget(self._form_row("截止频率", self._cutoff))

        self._order = QSpinBox()
        self._order.setRange(1, 10)
        self._order.setValue(4)
        self._order.setSuffix(" 阶")
        self._order.valueChanged.connect(self._update_filter_fields)
        layout.addWidget(self._form_row("阶数", self._order))

        self._ripple = QDoubleSpinBox()
        self._ripple.setRange(0.1, 160.0)
        self._ripple.setDecimals(2)
        self._ripple.setValue(0.5)
        self._ripple.setSuffix(" dB")
        layout.addWidget(self._form_row("波纹 / 衰减", self._ripple))

        self._filter_hint = QLabel()
        self._filter_hint.setObjectName("DialogHint")
        self._filter_hint.setWordWrap(True)
        layout.addWidget(self._filter_hint)

        self._update_filter_fields()

    def _update_filter_fields(self, *_args) -> None:
        kind = self._filter_kind.currentData()
        self._ripple.setEnabled(kind in {"cheby1", "cheby2"})
        if kind == "cheby1":
            self._ripple.setRange(0.1, 40.0)
            if self._ripple.value() > 40.0:
                self._ripple.setValue(0.5)
            ripple_text = "Chebyshev I 通带波纹（dB）"
        elif kind == "cheby2":
            self._ripple.setRange(0.1, 160.0)
            if self._ripple.value() < 10.0:
                self._ripple.setValue(40.0)
            ripple_text = (
                "Chebyshev II 阻带衰减（dB）· 截止频率为阻带起点，"
                "衰减越高过渡带越宽"
            )
        else:
            ripple_text = "仅 Chebyshev 需要设置波纹 / 衰减"
        if kind == "fir":
            taps = max(3, self._order.value() * 2 + 1)
            order_text = f"FIR 抽头数自动取 2×阶数+1 = {taps}"
        else:
            order_text = "低通 IIR，SOS 零相位（正向 + 反向）"
        nyquist_text = (
            f"奈奎斯特频率 {self._nyquist:.6g}"
            if self._nyquist is not None
            else "无法确定采样间隔，请检查区间 X 值"
        )
        self._filter_hint.setText(
            f"{nyquist_text} · {order_text}\n{ripple_text}\n"
            "默认截止为奈奎斯特频率的 25%；降低截止频率可增强滤波效果。"
        )

    def _build_smooth(self, layout: QVBoxLayout) -> None:
        self._smooth_method = QComboBox()
        self._smooth_method.addItem("Savitzky–Golay", "savgol")
        self._smooth_method.addItem("移动平均", "moving")
        self._smooth_method.currentIndexChanged.connect(self._update_smooth_fields)
        layout.addWidget(self._form_row("方法", self._smooth_method))

        max_window = self._n_samples if self._n_samples % 2 else self._n_samples - 1
        max_window = max(3, max_window)
        default_window = min(31, max_window)
        if default_window % 2 == 0:
            default_window -= 1
        self._window = QSpinBox()
        self._window.setRange(3, max_window)
        self._window.setSingleStep(2)
        self._window.setValue(max(3, default_window))
        self._window.setSuffix(" 点")
        self._window.valueChanged.connect(self._update_smooth_fields)
        layout.addWidget(self._form_row("窗口长度", self._window))

        self._polyorder = QSpinBox()
        self._polyorder.setRange(1, 6)
        self._polyorder.setValue(3)
        self._polyorder.setSuffix(" 阶")
        layout.addWidget(self._form_row("多项式阶数", self._polyorder))

        self._smooth_hint = QLabel()
        self._smooth_hint.setObjectName("DialogHint")
        self._smooth_hint.setWordWrap(True)
        layout.addWidget(self._smooth_hint)
        self._update_smooth_fields()

    def _update_smooth_fields(self, *_args) -> None:
        method = self._smooth_method.currentData()
        savgol = method == "savgol"
        self._polyorder.setEnabled(savgol)
        if savgol:
            limit = max(1, min(6, self._window.value() - 1))
            self._polyorder.setMaximum(limit)
            if self._polyorder.value() > limit:
                self._polyorder.setValue(limit)
            self._smooth_hint.setText(
                "Savitzky–Golay 在窗口内拟合低阶多项式，保留峰形与峰高。"
            )
        else:
            self._smooth_hint.setText(
                "移动平均对窗口内样本等权平均，边缘使用端点值填充。"
            )

    @staticmethod
    def _form_row(title: str, widget: QWidget) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        label = QLabel(title)
        label.setObjectName("FieldLabel")
        label.setFixedWidth(96)
        layout.addWidget(label)
        layout.addWidget(widget, 1)
        return row

    # ----------------------------------------------------------------- params
    def params(self) -> dict:
        if self.kind == "peaks":
            return {
                "height": self._height.value() if self._height_check.isChecked() else None,
                "prominence": (
                    self._prominence.value()
                    if self._prominence_check.isChecked()
                    else None
                ),
                "distance": (
                    int(self._distance.value())
                    if self._distance_check.isChecked()
                    else None
                ),
                "width": (
                    float(self._width.value())
                    if self._width_check.isChecked()
                    else None
                ),
                "max_peaks": int(self._peak_count.value()),
            }
        if self.kind == "filter":
            return {
                "kind": self._filter_kind.currentData(),
                "cutoff": float(self._cutoff.value()),
                "order": int(self._order.value()),
                "ripple": float(self._ripple.value()),
            }
        return {
            "method": self._smooth_method.currentData(),
            "window": int(self._window.value()),
            "polyorder": int(self._polyorder.value()),
        }

    def _validate(self) -> None:
        if self.kind == "filter":
            if self._nyquist is None:
                raise OperationError("无法确定采样间隔，不能设计滤波器")
            if float(self._cutoff.value()) >= self._nyquist:
                raise OperationError(
                    f"截止频率必须低于奈奎斯特频率 {self._nyquist:.6g}"
                )
        elif self.kind == "smooth":
            window = int(self._window.value())
            if window % 2 == 0:
                raise OperationError("窗口长度必须为奇数")
            if self._smooth_method.currentData() == "savgol":
                if int(self._polyorder.value()) >= window:
                    raise OperationError("多项式阶数必须小于窗口长度")

    def accept(self) -> None:
        try:
            self._validate()
        except OperationError as exc:
            QMessageBox.warning(self, "参数无效", str(exc))
            return
        super().accept()
