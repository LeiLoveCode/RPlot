"""Lightweight bilingual UI support.

The source strings stay in Chinese; when English is active the UI is
translated through a curated dictionary.  Static widgets are retranslated in
place (original Chinese text is cached on each object), while dynamic labels
call :func:`tr` / :func:`trf` when they are built.
"""

from __future__ import annotations

import re

from PySide6.QtCore import (
    QEvent,
    QLibraryInfo,
    QObject,
    QSignalBlocker,
    QTranslator,
)
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QTabWidget,
    QTableWidget,
    QTreeWidget,
    QWidget,
)

DEFAULT_LANGUAGE = "en"
LANGUAGES = {"en": "English", "zh": "中文"}

_current = DEFAULT_LANGUAGE
_CJK = re.compile(r"[\u4e00-\u9fff]")

# Exact labels and common fragments.  Longer phrases win during replacement.
_EN: dict[str, str] = {
    # window / menus / actions
    "RPlot — Scientific Plot Studio": "RPlot — Scientific Plot Studio",
    "文件(&F)": "File(&F)",
    "编辑(&E)": "Edit(&E)",
    "视图(&V)": "View(&V)",
    "处理(&P)": "Process(&P)",
    "分析(&A)": "Analyze(&A)",
    "帮助(&H)": "Help(&H)",
    "主题": "Theme",
    "语言": "Language",
    "深色主题": "Dark theme",
    "浅色主题": "Light theme",
    "导入数据": "Import data",
    "导入数据文件": "Import data file",
    "继续导入数据": "Import more data",
    "打开工程": "Open project",
    "保存工程": "Save project",
    "工程另存为": "Save project as",
    "导出图形": "Export figure",
    "退出": "Exit",
    "退出 RPlot": "Exit RPlot",
    "撤销": "Undo",
    "重做": "Redo",
    "撤销（Ctrl+Z）": "Undo (Ctrl+Z)",
    "重做（Ctrl+Shift+Z）": "Redo (Ctrl+Shift+Z)",
    "删除区间": "Delete interval",
    "删除派生曲线": "Delete derived curve",
    "清除注释": "Clear annotations",
    "编辑峰标注": "Edit peak labels",
    "平移": "Pan",
    "框选放大": "Box zoom",
    "十字光标": "Crosshair",
    "区间选择": "Interval select",
    "区间统计": "Interval statistics",
    "移动标注": "Move annotations",
    "放大": "Zoom in",
    "缩小": "Zoom out",
    "适应窗口": "Fit view",
    "寻峰": "Find peaks",
    "滤波": "Filter",
    "平滑": "Smooth",
    "线性拟合": "Linear fit",
    "多项式拟合": "Polynomial fit",
    "FFT 功率谱": "FFT power spectrum",
    "累积积分": "Cumulative integral",
    "数值微分": "Numerical derivative",
    "基线校正": "Baseline correction",
    "描述统计": "Descriptive statistics",
    "曲线相关性": "Curve correlation",
    "峰拟合": "Peak fit",
    "峰拟合（Gaussian / Lorentzian）": "Peak fit (Gaussian / Lorentzian)",
    "关于 RPlot": "About RPlot",
    "导入科学数据": "Import scientific data",
    "选择导出文件路径…": "Choose export path…",
    "保存 RPlot 工程": "Save RPlot project",
    "打开 RPlot 工程": "Open RPlot project",
    "版本与组件信息": "Version and components",
    "主工具栏": "Main toolbar",
    "导入 CSV / TSV / Excel 文件（Ctrl+O）": (
        "Import CSV / TSV / Excel files (Ctrl+O)"
    ),
    "打开 .rplot 工程（Ctrl+Shift+O）": "Open a .rplot project (Ctrl+Shift+O)",
    "保存工程（Ctrl+S）": "Save project (Ctrl+S)",
    "将当前工程另存为新的 .rplot 文件（Ctrl+Shift+S）": (
        "Save the project as a new .rplot file (Ctrl+Shift+S)"
    ),
    "出版级导出：PDF / SVG / PNG / TIFF / EPS（Ctrl+E）": (
        "Publication export: PDF / SVG / PNG / TIFF / EPS (Ctrl+E)"
    ),
    "退出 RPlot": "Exit RPlot",
    "撤销当前曲线的区间操作（Ctrl+Z）": (
        "Undo the current curve's interval operation (Ctrl+Z)"
    ),
    "重做当前曲线的区间操作（Ctrl+Shift+Z）": (
        "Redo the current curve's interval operation (Ctrl+Shift+Z)"
    ),
    "删除所选区间（Delete）": "Delete the selected interval (Delete)",
    "删除当前选中的派生曲线（原始曲线不受影响）": (
        "Delete the selected derived curve (the source is kept)"
    ),
    "清除绘图区中的所有注释对象": "Clear every annotation object",
    "修改寻峰后各峰旁的标注文字": "Edit the label text next to each peak",
    "放大视图": "Zoom in",
    "缩小视图": "Zoom out",
    "双击画布或 Ctrl+0 重置视图": (
        "Double-click the canvas or press Ctrl+0 to reset the view"
    ),
    "区间内寻峰：高度 / 间距 / 突出度 / 峰宽": (
        "Find peaks in the interval: height / distance / prominence / width"
    ),
    "find_peaks：高度 / 间距 / 突出度 / 峰宽": (
        "find_peaks: height / distance / prominence / width"
    ),
    "Butterworth / Chebyshev / FIR，SOS 零相位": (
        "Butterworth / Chebyshev / FIR, zero-phase SOS"
    ),
    "Butterworth / Chebyshev / FIR · SOS 零相位": (
        "Butterworth / Chebyshev / FIR · zero-phase SOS"
    ),
    "Savitzky-Golay / 移动平均": "Savitzky–Golay / moving average",
    "· 作用于当前曲线的整条数据": " · applies to the whole current curve",
    "排版预设：": "Layout preset: ",
    "已应用到画布与导出": "applied to the canvas and export",
    "画布与导出同步": "canvas and export updated",
    "已应用": "applied",
    "已冻结": "frozen",

    # panels / headers
    "数据与曲线": "Data & curves",
    "数据源 · 曲线 · 区间": "Sources · curves · intervals",
    "属性与处理": "Properties & processing",
    "外观 · 坐标轴 · 区间操作": "Appearance · axes · intervals",
    "操作历史": "Operation history",
    "全部曲线 · 区间处理与整曲线分析": "All curves · interval and whole-curve operations",
    "数据源  ·  0": "Sources · 0",
    "曲线  ·  0": "Curves · 0",
    "派生曲线  ·  0": "Derived curves · 0",
    "数据源  ·  ": "Sources ·  ",
    "曲线  ·  ": "Curves ·  ",
    "派生曲线  ·  ": "Derived curves ·  ",
    "曲线 ": "Curves ",
    "仅显示最新选择框": "only the newest selection box is shown",
    "最新": "newest ",
    "框": "box",
    "数据源": "Sources",
    "派生曲线": "Derived curves",
    "拖入或导入 CSV / Excel 文件": "Drop or import CSV / Excel files",
    "导入数据后在此创建曲线": "Import data to create curves",
    "整条曲线处理或分析后在此显示结果": "Whole-curve results appear here",
    "搜索数据源或曲线…": "Search sources or curves…",
    "导入数据后，区间寻峰、滤波、平滑与整曲线分析的操作都会汇总在这里。": (
        "Interval and whole-curve operations from every curve are collected here."
    ),
    "在绘图区创建区间并执行寻峰、滤波或平滑，或对整条曲线执行拟合、FFT 等分析后，记录会显示在这里。": (
        "Create an interval and run peaks/filter/smooth, or analyze a whole curve."
    ),
    "全部曲线暂无操作记录": "No operations for any curve yet",
    "暂无操作记录": "No operations yet",
    "清空全部区间操作记录（派生曲线保留）": (
        "Clear all interval records (derived curves are kept)"
    ),
    "操作": "Operation",
    "对象": "Target",
    "参数": "Parameters",
    "结果": "Result",
    "显示状态（勾选切换）": "Visibility (check to toggle)",
    "可见": "Visible",
    "隐藏": "Hidden",

    # style inspector
    "外观预设": "Appearance preset",
    "切换后立即应用到画布、曲线配色与导出": (
        "Applied immediately to the canvas, curve colors and export"
    ),
    "曲线样式": "Curve style",
    "颜色": "Color",
    "线型": "Line style",
    "线宽": "Line width",
    "绘制": "Plot type",
    "曲线": "Curve",
    "柱状图": "Bar",
    "直方图": "Histogram",
    "线 / 点": "Line / markers",
    "线": "Line",
    "散点": "Scatter",
    "线 + 散点": "Line + markers",
    "标记大小": "Marker size",
    "填充曲线下方区域": "Fill area under curve",
    "直方图分箱": "Histogram bins",
    "直方图分箱数；0 表示按数据量自动选择": (
        "Number of histogram bins; 0 selects automatically"
    ),
    "误差棒 ±Y": "Error bars ±Y",
    "按 Y 值的百分比生成对称误差棒；0 表示关闭。也可在代码中为曲线设置 xerr / yerr 数组（支持非对称）。": (
        "Symmetric Y error bars as a percentage of Y; 0 disables them."
    ),
    "Y 轴": "Y axis",
    "左轴": "Left axis",
    "右轴（次坐标轴）": "Right axis (secondary)",
    "图例": "Legend",
    "显示图例": "Show legend",
    "位置": "Position",
    "右上": "Top right",
    "左上": "Top left",
    "右下": "Bottom right",
    "左下": "Bottom left",
    "图外右侧": "Outside right",
    "实线": "Solid",
    "虚线": "Dashed",
    "点线": "Dotted",
    "点划线": "Dash-dot",
    "自动": "Auto",
    "不显示": "Off",
    "箱": "bins",
    "当前曲线 ·": "Current curve ·",
    "未选择曲线 · 以下为默认样式": "No curve selected · default style",
    "CSV · 逗号分隔": "CSV · comma-separated",
    "表头已识别": "Header detected",
    "表头未识别": "No header detected",
    " 行": " rows",
    " 列": " columns",
    "清空": "Clear",
    "FIR 线性相位": "FIR linear phase",
    "处理结果只写入当前区间，原始 X / Y 数据保持只读。": (
        "The result is written into the current interval only; "
        "raw X/Y stay read-only."
    ),
    "处理结果会生成一条独立派生曲线，可在左侧单独显示、隐藏、配色与导出；原始 X / Y 数据保持只读。": (
        "The result becomes a standalone derived curve that can be shown, "
        "hidden, colored and exported; raw X/Y stay read-only."
    ),
    "原始 X / Y 数据保持只读": "raw X/Y stay read-only",
    "当前曲线": "Current curve",
    "选择曲线颜色": "Choose curve color",

    # axes
    "坐标轴": "Axes",
    "坐标轴设置作用于当前视图，多条曲线共享坐标范围。": (
        "Axis settings apply to the current view; curves share the ranges."
    ),
    "标题与单位": "Titles & units",
    "X 轴": "X axis",
    "Y 轴": "Y axis",
    "X 轴（单列）": "X axis (single column)",
    "Y 轴（可多选）": "Y axis (multi-select)",
    "线性": "Linear",
    "对数 log₁₀": "Log₁₀",
    "对数轴": "Log axis",
    "刻度与网格": "Ticks & grid",
    "刻度方向": "Tick direction",
    "朝内（期刊）": "Inward (journals)",
    "朝外": "Outward",
    "无刻度": "No ticks",
    "刻度密度": "Tick density",
    "稀疏": "Sparse",
    "标准": "Standard",
    "密集": "Dense",
    "显示主网格": "Show major grid",
    "显示次刻度": "Show minor ticks",
    "显示区间": "Display range",
    "应用区间": "Apply range",
    "自动范围": "Auto range",
    "应用范围": "Apply range",
    "输入 X / Y 最小值和最大值后应用；对数轴要求区间为正值。": (
        "Enter X/Y minimum and maximum; log axes require positive values."
    ),
    "显示区间无效 · 最大值必须大于最小值": (
        "Invalid display range · maximum must exceed minimum"
    ),
    "X 轴为对数刻度 · 显示区间必须为正值": (
        "X axis is logarithmic · display range must be positive"
    ),
    "Y 轴为对数刻度 · 显示区间必须为正值": (
        "Y axis is logarithmic · display range must be positive"
    ),

    # interval / processing
    "区间操作": "Interval operations",
    "整条曲线 / 区间处理": "Whole curve / interval processing",
    "未选择区间时处理整条曲线，结果会生成可单独显示、隐藏和导出的派生曲线；选择区间时结果只写入该区间，原始数据始终只读。": (
        "Without an interval the whole curve is processed into a derived curve; "
        "with an interval only that range is updated."
    ),
    "尚无区间 · 在绘图区沿目标曲线拖拽创建。": (
        "No interval yet · drag along the target curve to create one."
    ),
    "未选择区间 · 将处理整条曲线；也可在上方选择区间。": (
        "No interval selected · the whole curve will be processed."
    ),
    "未创建区间 · 将处理整条曲线并生成派生曲线。": (
        "No interval · the whole curve will produce a derived curve."
    ),
    "删除所选区间": "Delete selected interval",
    "删除所选区间（Delete）": "Delete selected interval (Delete)",
    "峰值数量": "Peak count",
    "寻峰目标": "Peak target",
    "限制条件（可选）": "Optional constraints",
    "高度下限": "Minimum height",
    "突出度下限": "Minimum prominence",
    "最小峰间距": "Minimum peak distance",
    "最小峰宽": "Minimum peak width",
    "高度": "Height",
    "突出度": "Prominence",
    "间距": "Distance",
    "峰宽": "Peak width",
    "峰数": "Peak count",
    "滤波器": "Filter type",
    "截止频率": "Cutoff frequency",
    "截止": "Cutoff",
    "阶数": "Order",
    "波纹 / 衰减": "Ripple / attenuation",
    "波纹": "Ripple",
    "衰减": "Attenuation",
    "方法": "Method",
    "窗口长度": "Window length",
    "窗口": "Window",
    "多项式阶数": "Polynomial order",
    "多项式阶": "Polynomial order",
    "Savitzky–Golay": "Savitzky–Golay",
    "移动平均": "Moving average",
    "应用": "Apply",
    "取消": "Cancel",
    "关闭": "Close",
    "参数无效": "Invalid parameters",
    "无法处理": "Cannot process",
    "可修改每条峰旁的标注文字": "edit the label next to each peak",
    "默认文字为「X：坐标值；Y：坐标值」。绘图区会用虚线标出峰的 X / Y 位置。": (
        "Default text is “X: value; Y: value”. Dashed lines mark the peak position."
    ),
    "恢复默认文字": "Restore defaults",
    "添加标注": "Add labels",
    "跳过": "Skip",
    "峰标注": "Peak labels",
    "标注文字": "Label text",
    "检测到": "Detected",
    "无法处理区间": "Cannot process interval",
    "处理失败": "Processing failed",
    "处理": "Processing",
    "操作:": "Operations:",
    "区间": "Interval",
    "整条曲线": "Whole curve",
    "区间处理": "Interval processing",
    "整条曲线处理": "Whole-curve processing",
    "区间滤波": "Interval filter",
    "整条曲线滤波": "Whole-curve filter",
    "区间平滑": "Interval smooth",
    "整条曲线平滑": "Whole-curve smooth",
    "整条曲线寻峰": "Whole-curve peak search",
    "寻峰分析": "Peak analysis",
    "单边幅度谱 · 自动频率轴": "Single-sided spectrum · automatic frequency axis",
    "中心差分 dy/dx": "Central difference dy/dx",
    "梯形积分 ∫y dx": "Trapezoidal integral ∫y dx",
    "最小二乘直线 · 方程与 R²": "Least-squares line · equation and R²",
    "1–15 阶 · 方程与 R²": "Order 1–15 · equation and R²",
    "峰中心 / FWHM / 面积": "Peak center / FWHM / area",
    "均值 / 标准差 / 极值 / 积分": "Mean / std / extremes / integral",
    "前两条可见曲线的 Pearson r": "Pearson r of the first two visible curves",
    "多项式 / 线性 / 常量基线": "Polynomial / linear / constant baseline",
    "多项式（3 阶）": "Polynomial (order 3)",
    "线性": "Linear",
    "常量偏移": "Constant offset",
    "峰中心": "Peak center",
    "峰型": "Peak shape",
    "Gaussian": "Gaussian",
    "Lorentzian": "Lorentzian",
    "多项式阶数必须小于窗口长度": (
        "Polynomial order must be smaller than the window length"
    ),
    "窗口长度必须为奇数": "Window length must be odd",
    "无法确定采样间隔，不能设计滤波器": (
        "Cannot determine the sampling interval for the filter"
    ),
    "截止频率必须低于奈奎斯特频率": (
        "Cutoff frequency must be below the Nyquist frequency"
    ),
    "奈奎斯特频率": "Nyquist frequency",
    "默认截止为奈奎斯特频率的 25%；降低截止频率可增强滤波效果。": (
        "The default cutoff is 25% of Nyquist; lower it for stronger filtering."
    ),
    "低通 IIR，SOS 零相位（正向 + 反向）": (
        "Low-pass IIR, zero-phase SOS (forward + reverse)"
    ),
    "仅 Chebyshev 需要设置波纹 / 衰减": (
        "Ripple/attenuation applies to Chebyshev filters only"
    ),
    "Savitzky–Golay 在窗口内拟合低阶多项式，保留峰形与峰高。": (
        "Savitzky–Golay fits a low-order polynomial inside the window."
    ),
    "移动平均对窗口内样本等权平均，边缘使用端点值填充。": (
        "Moving average weights all samples in the window equally."
    ),

    # canvas / empty state
    "OPENGL · 视口降采样": "OPENGL · viewport decimation",
    "CPU · 视口降采样": "CPU · viewport decimation",
    "OpenGL 渲染": "OpenGL rendering",
    "CPU 渲染": "CPU rendering",
    "PLOT CANVAS · 交互视图": "PLOT CANVAS · interactive view",
    "拖入数据文件，开始绘制": "Drop a data file to begin",
    "支持 CSV · TSV · Excel · 百万级采样点": "CSV · TSV · Excel · millions of samples",
    "也可以将文件直接拖入窗口 · 滚轮缩放 · 拖拽平移": (
        "You can also drag files into the window"
    ),
    "数据已就绪": "Data ready",
    "交互渲染已启用 · 曲线可在左侧查看": (
        "Interactive rendering enabled · curves are listed on the left"
    ),
    "拖入或导入 CSV / Excel 文件": "Drop or import CSV / Excel files",
    "视口感知 min-max 降采样已启用": "Viewport-aware min-max decimation enabled",
    "采样点 0": "Samples 0",
    "曲线 0": "Curves 0",
    "采样点": "Samples",
    "曲线": "Curve",
    "内存 MB": "Memory MB",
    "就绪 · 导入数据后开始": "Ready · import data to begin",

    # import dialog
    "选择绘图列 —": "Select plot columns —",
    "数据范围": "Data range",
    "数据预览": "Data preview",
    "工作表": "Worksheet",
    "工作表:": "Worksheet:",
    "首行作为列名": "First row as header",
    "自动识别表头": "Auto-detect header",
    "无表头": "No header",
    "注释前缀": "Comment prefix",
    "开始导入": "Start import",
    "取消导入": "Cancel import",
    "取消打开": "Cancel open",
    "文件格式": "File format",
    "列": "Column",
    "行": "Row",
    "类型：": "Type: ",
    "来源:": "Source: ",
    "全选": "Select all",
    "请选择 X 列与至少一个 Y 列": "Select an X column and at least one Y column",
    "当前文件/工作表只有表头，没有数据行，无法绘图。": (
        "The file/worksheet has only a header and no data rows."
    ),
    "单个字符；留空表示不忽略注释行": (
        "Single character; leave empty to keep comment lines"
    ),
    "从第几行开始读取，忽略之前的标题/说明": (
        "First row to read, skipping leading titles/notes"
    ),
    "从第几列开始读取，忽略左侧的序号/说明列": (
        "First column to read, skipping leading index/notes"
    ),
    "指定起始行是否为列名；无表头时自动生成列名": (
        "Treat the first row as column names"
    ),
    "忽略起始行之前、起始列之前的内容": (
        "Ignore content before the start row and column"
    ),
    "所选列会写入 Parquet 缓存，重复导入同一组列可秒级加载": (
        "Selected columns are cached in Parquet for fast reload"
    ),
    "非数值列将在导入时强制转换": "Non-numeric columns will be converted",
    "已加入": "Added",
    "正在读取并缓存数据": "Reading and caching data",
    "正在分析文件": "Analyzing file",
    "正在读取工作表": "Reading worksheet",
    "正在导入": "Importing",
    "导入完成": "Import complete",
    "导入失败": "Import failed",
    "导入已取消": "Import cancelled",
    "数据已就绪": "Data ready",

    # export dialog
    "出版级导出": "Publication export",
    "排版预设": "Layout preset",
    "输出文件": "Output file",
    "浏览…": "Browse…",
    "文件格式": "Format",
    "输出内容": "Content",
    "画布尺寸": "Canvas size",
    "宽 × 高": "W × H",
    "位图分辨率": "Raster DPI",
    "基准字号": "Base font size",
    "画布与排版": "Canvas & layout",
    "显示网格": "Show grid",
    "显示图例": "Show legend",
    "显示峰标记": "Show peak markers",
    "叠加处理曲线": "Overlay processed curves",
    "显示区间阴影": "Show interval shading",
    "仅导出当前视图范围": "Export current view only",
    "透明背景": "Transparent background",
    "大数据自动简化（min-max，保留峰形）": (
        "Automatic min-max simplification (keeps peaks)"
    ),
    "SVG 文字": "SVG text",
    "可编辑文本（推荐）": "Editable text (recommended)",
    "转为轮廓": "Convert to outlines",
    "文字保留为可编辑 <text> 元素，目标机器需具备相应字体": (
        "Text stays editable; target machines need the font"
    ),
    "文字转为路径，显示一致但不可在矢量软件中编辑": (
        "Text becomes paths; visual fidelity without editing"
    ),
    "矢量格式与 DPI 无关，缩放不失真": "Vector formats are resolution-independent",
    "矢量格式嵌入字体；PNG / TIFF 按所选 DPI 输出。": (
        "Vector formats embed fonts; PNG/TIFF use the selected DPI."
    ),
    "PDF（矢量）": "PDF (vector)",
    "SVG（矢量）": "SVG (vector)",
    "PNG（位图）": "PNG (raster)",
    "TIFF（位图）": "TIFF (raster)",
    "EPS（矢量）": "EPS (vector)",
    "单栏 3.5 × 2.6 in": "Single column 3.5 × 2.6 in",
    "1.5 栏 5.25 × 2.8 in": "1.5 column 5.25 × 2.8 in",
    "双栏 7.2 × 3.6 in": "Double column 7.2 × 3.6 in",
    "方形 4 × 4 in": "Square 4 × 4 in",
    "自定义": "Custom",
    "预览": "Preview",
    "导出预览": "Export preview",
    "正在生成…": "Generating…",
    "正在后台渲染预览…": "Rendering preview…",
    "预览失败": "Preview failed",
    "导出完成": "Export complete",
    "导出失败": "Export failed",
    "无法预览": "Cannot preview",
    "预览图像无法读取": "Cannot read preview image",
    "请选择导出文件路径": "Choose an export path",

    # presets
    "SCIENCE 期刊": "SCIENCE journal",
    "Nature 经典": "Nature classic",
    "色盲友好": "Colorblind-friendly",
    "高对比度": "High contrast",
    "细线条 · 刻度朝内 · 无边框图例，适合多数期刊。": (
        "Fine lines, inward ticks and frame-less legend."
    ),
    "更小字号与更细边框，适合窄栏排版。": (
        "Smaller type with thicker curves and a compact grid."
    ),
    "更小字号、略加粗曲线与紧凑网格，适合窄栏排版。": (
        "Smaller type with thicker curves and a compact grid."
    ),
    "略加粗线条，配合色盲友好配色更清晰。": (
        "Slightly bolder lines with a colorblind-safe palette."
    ),
    "加粗线条与坐标轴，适合投影或灰度印刷。": (
        "Bold lines and axes for projection or grayscale print."
    ),

    # about / common dialogs
    "关于": "About",
    "版本": "Version",
    "组件": "Components",
    "开源组件与许可证": "Open-source components and licenses",
    "本软件自身以 MIT 许可证发布。": "This application is released under the MIT License.",
    "Qt / PySide6 以 LGPLv3 动态链接使用；RPlot 不修改 Qt 源码。": (
        "Qt/PySide6 is used via dynamic linking under LGPLv3; RPlot does not modify Qt."
    ),
    "所有第三方商标归其各自所有者。": (
        "All third-party trademarks belong to their respective owners."
    ),

    # status / errors / common fragments
    "已选择曲线": "Curve selected",
    "已选择区间": "Interval selected",
    "已创建区间": "Interval created",
    "已更新区间": "Interval updated",
    "已删除区间": "Interval deleted",
    "已删除派生曲线": "Derived curve deleted",
    "已撤销派生曲线": "Derived curve undone",
    "已重做派生曲线": "Derived curve redone",
    "已撤销": "Undone",
    "已重做": "Redone",
    "已添加": "Added",
    "已更新": "Updated",
    "已移除": "Removed",
    "已清空": "Cleared",
    "已定位到": "Located",
    "切换到": "Switch to ",
    "已切换到": "Switched to",
    "已保存": "Saved",
    "已打开": "Opened",
    "已取消": "Cancelled",
    "正在导入": "Importing",
    "正在导出": "Exporting",
    "正在打开工程": "Opening project",
    "正在保存工程": "Saving project",
    "正在处理": "Processing",
    "正在读取": "Reading",
    "后台计算中": "computing in background",
    "后台渲染中": "rendering in background",
    "完成": "done",
    "失败": "failed",
    "无法": "Cannot ",
    "请先选择一条曲线": "Select a curve first",
    "请先选择一条派生曲线": "Select a derived curve first",
    "请先选择一个区间": "Select an interval first",
    "请先": "Please ",
    "原始数据未修改": "raw data unchanged",
    "原始数据只读": "raw data is read-only",
    "原始数据始终只读": "raw data is always read-only",
    "逐曲线区间处理已启用 · 原始数据始终只读": (
        "Per-curve interval processing enabled · raw data is read-only"
    ),
    "位置已更新 · 将随工程保存并出现在导出图形中": (
        "Position updated · saved with the project and used in export"
    ),
    "标注位置已更新": "Annotation position updated",
    "将随工程保存并出现在导出图形中": (
        "saved with the project and used in export"
    ),
    "已处理曲线": "processed curve",
    "已处理": "processed",
    "点处理结果": "processed points",
    "参数：": "Parameters: ",
    "结果：": "Result: ",
    "时间：": "Time: ",
    "条": "items",
    "峰": " peaks",
    "导入数据后，区间处理与整曲线分析的操作会汇总显示在这里。": (
        "Interval and whole-curve operations from every curve are collected here."
    ),
    "在绘图区创建区间并执行寻峰、滤波或平滑，或对整条曲线执行拟合、FFT 等分析后，记录会显示在这里。": (
        "Create an interval and run peaks/filter/smooth, or analyze a whole curve."
    ),
    "尚未选择曲线 · 请在左侧选择一条曲线。": (
        "No curve selected · choose one on the left."
    ),
    "未选择曲线 · 请先在左侧选择一条曲线": (
        "No curve selected · choose one on the left"
    ),
    "个峰标记": "peak markers",
    "个峰": "peaks",
    "个采样点": "samples",
    "条曲线": "curves",
    "条峰标注": "peak labels",
    "步操作": "operations",
    "个文件": "files",
    "个警告": "warnings",
    "个结果数组": "result arrays",
    "个工作表": "worksheets",
    "当前没有": "No ",
    "当前没有可清空的操作记录": "No operation records to clear",
    "当前没有峰标注": "No peak labels",
    "当前没有注释对象": "No annotation objects",
    "暂无可导出曲线": "No curves to export",
    "暂无可导出的可见曲线 · 请先导入数据": (
        "No visible curves to export · import data first"
    ),
    "暂无曲线": "No curves",
    "暂无操作记录": "No operation records",
    "区间过窄": "Interval too narrow",
    "区间统计": "Interval statistics",
    "区间统计完成": "Interval statistics complete",
    "曲线样式已更新": "Curve style updated",
    "绘制方式已更新": "Plot type updated",
    "已恢复自动显示范围": "Automatic display range restored",
    "显示区间已更新": "Display range updated",
    "视图已放大": "View zoomed in",
    "视图已缩小": "View zoomed out",
    "视图已适应全部曲线": "View fitted to all curves",
    "请等待区间处理完成后再导出": "Wait for interval processing before export",
    "请等待区间处理完成后再保存工程": "Wait for interval processing before saving",
    "已有区间处理任务正在运行 · 请稍候": (
        "Interval processing is already running · please wait"
    ),
    "已有导出或预览任务正在运行 · 请稍候": (
        "An export or preview task is already running · please wait"
    ),
    "已有工程保存任务正在运行 · 请稍候": (
        "A project save task is already running · please wait"
    ),
    "无可用曲线": "no usable curves",
    "区间模式 · 请先在左侧选择一条曲线，再沿曲线拖拽创建区间": (
        "Interval mode · select a curve on the left, then drag along it"
    ),
    "移动标注 · 拖拽文本、峰标注线或图形标注调整位置": (
        "Move annotations · drag text labels or shapes"
    ),
    "移动标注 · 请拖拽已有标注（文本、峰标注线或图形）": (
        "Move annotations · drag an existing text label or shape"
    ),
    "区间统计 · 在绘图区拖拽 X 范围，统计所有可见曲线": (
        "Interval statistics · drag an X range to summarize visible curves"
    ),
    "请先在左侧选择一条曲线，再拖拽创建区间": (
        "Select a curve on the left, then drag to create an interval"
    ),
    "区间过窄 · 请拖拽更长的 X 范围": (
        "Interval too narrow · drag a wider X range"
    ),
    "请先选择一条曲线 · 再拖拽创建区间": (
        "Select a curve first, then drag to create an interval"
    ),
    "请先选择一条曲线 · 再执行处理": "Select a curve before processing",
    "请先选择一条曲线 · 再执行分析": "Select a curve before analysis",
    "请先选择一条曲线 · 再删除区间": "Select a curve before deleting an interval",
    "请先选择一个区间 · 再删除": "Select an interval before deleting",
    "请先选择一条派生曲线 · 再删除": "Select a derived curve before deleting",
    "排版预设已应用": "Layout preset applied",
    "文字已错层排布": "labels are staggered",
    "已错层排布": "staggered",
    "可在「视图 → 编辑峰标注」修改": "edit via View → Edit peak labels",
    "已清空全部区间操作记录": "Cleared all interval operation records",
    "派生曲线保留": "derived curves kept",
    "已定位到区间操作": "Located interval operation",
    "已定位到整曲线操作": "Located whole-curve operation",
    "已添加注释": "Added annotation",
    "已清除全部注释对象": "Cleared every annotation object",
    "已更新峰标注文字": "Updated peak label text",
    "已更新显示区间": "Display range updated",
    "视图已适应全部曲线 · 按 X 范围自动缩放 Y": (
        "View fitted to all curves · Y scaled from the X range"
    ),
    "视图已放大 · 双击画布或 Ctrl+0 适应窗口": (
        "View zoomed in · double-click or Ctrl+0 to fit"
    ),
    "视图已缩小 · 双击画布或 Ctrl+0 适应窗口": (
        "View zoomed out · double-click or Ctrl+0 to fit"
    ),
    "数据范围已更新": "Data range updated",
    "注释前缀已更新": "Comment prefix updated",
    "已切换到工作表": "Switched worksheet",
    "工程已部分恢复": "Project partially restored",
    "工程已保存": "Project saved",
    "工程已打开": "Project opened",
    "文件已在导入队列或正在处理中": (
        "The file is already queued or being processed"
    ),
    "未识别到受支持的文件 · 请选择 CSV / TSV / Excel": (
        "No supported files found · choose CSV / TSV / Excel"
    ),
    "请等待数据导入完成后再保存工程": (
        "Wait for the import to finish before saving"
    ),
    "请等待当前任务完成后再打开工程": (
        "Wait for the current task before opening a project"
    ),
    "当前没有可撤销的区间操作": (
        "There is no interval operation to undo"
    ),
    "当前没有可重做的区间操作": (
        "There is no interval operation to redo"
    ),
    "该操作的曲线已不存在": "The curve for this operation no longer exists",
    "处理结果已丢弃 · 目标曲线已被移除": (
        "Result discarded · target curve was removed"
    ),
    "处理结果已丢弃 · 目标区间已被移除": (
        "Result discarded · target interval was removed"
    ),
    "请等待区间处理完成后再导出": (
        "Wait for interval processing before exporting"
    ),
    "请等待区间处理完成后再保存工程": (
        "Wait for interval processing before saving"
    ),
    "已有区间处理任务正在运行 · 请稍候": (
        "Interval processing is already running · please wait"
    ),
    "已有处理任务正在运行 · 请稍候": (
        "Processing is already running · please wait"
    ),
    "已有导出或预览任务正在运行 · 请稍候": (
        "An export or preview task is already running · please wait"
    ),
    "已有工程保存任务正在运行 · 请稍候": (
        "A project save task is already running · please wait"
    ),
    "正在准备导入": "Preparing to import",
    "正在准备读取": "Preparing to read",
    "已识别": "Detected",
    "检测到": "Detected",
    "已读取": "Read",
    "已写入": "Wrote",
    "缓存命中": "cache hit",
    "已有 Parquet 缓存": "Existing Parquet cache",
    "Parquet 缓存已写入": "Parquet cache written",
    "交互模式：": "Interaction mode: ",
    "滚轮缩放 · 拖拽平移": "wheel to zoom · drag to pan",
    "正在创建画布…": "Creating the canvas…",
    "正在渲染出版级图形": "Rendering publication figure",
    "正在准备 Matplotlib 渲染器…": "Preparing the Matplotlib renderer…",
    "正在完成…": "Finishing…",
    "无法加载 Matplotlib ·": "Cannot load Matplotlib ·",
    "导出文件为空 · 请检查目标路径": "The export file is empty · check the path",
    "当前坐标轴设置下没有可导出的数据": (
        "No data can be exported with the current axis settings"
    ),
    "正在渲染曲线": "Rendering curve",
    "正在后台渲染导出预览…": "Rendering export preview…",
    "数据文件 (*.csv *.tsv *.txt *.xlsx *.xls);;CSV / TSV (*.csv *.tsv *.txt);;Excel (*.xlsx *.xls);;所有文件 (*.*)": (
        "Data files (*.csv *.tsv *.txt *.xlsx *.xls);;CSV / TSV (*.csv *.tsv *.txt);;Excel (*.xlsx *.xls);;All files (*.*)"
    ),
    "RPlot 工程 (*.rplot);;所有文件 (*.*)": (
        "RPlot project (*.rplot);;All files (*.*)"
    ),
    "所有文件 (*.*)": "All files (*.*)",
    "列 · 重新探测…": "columns · re-probing…",
    "行 · 列类型自动推断": "rows · column types inferred automatically",
    "个文件 · 正在准备导入…": "files · preparing import…",
    "个绘制点 ·": "plot points ·",
    "个采样点，至少需要": "samples, at least",
    "已添加 ": "Added ",
    "已更新 ": "Updated ",
    "已移除 ": "Removed ",
    "正在 ": "Processing ",
    " · ": " · ",
    "，": ", ",
    "。": ".",
    "（": " (",
    "）": ") ",
    "：": ": ",
    "、": ", ",
    "「": "\"",
    "」": "\"",

    # mode tooltips / windows
    "模式（拖拽 / 框选 / 光标读数 / 创建区间）": (
        " mode (drag / box select / cursor readout / create interval)"
    ),
    "未命名工程": "Untitled project",
    "未保存的更改": "Unsaved changes",
    "有尚未保存的更改": "has unsaved changes",
    "保存后再继续，或放弃这些更改。": (
        "Save your work before continuing, or discard the changes."
    ),
    "保存": "Save",
    "放弃更改": "Discard changes",

    # panels / tabs / labels
    "样式": "Style",
    "分析": "Analysis",
    "拟合": "Fitting",
    "变换与统计": "Transform & statistics",
    "X 范围": "X range",
    "Y 范围": "Y range",
    "X 刻度": "X scale",
    "Y 刻度": "Y scale",
    "文本": "Text",
    "箭头": "Arrow",
    "椭圆": "Ellipse",
    "矩形": "Rectangle",
    "水平参考线": "Horizontal reference line",
    "垂直参考线": "Vertical reference line",
    "注释目标": "Annotation target",
    "注释对象": "Annotation target",
    "编辑峰标注文字": "Edit peak label text",
    "移除所选数据源": "Remove selected sources",
    "运行时版本": "runtime version",
    "默认参数": "Default parameters",
    "总积分": "Total integral",
    "个频点": "frequency bins",
    "最高峰": "highest peak",
    "采样点": "Samples",
    "内存 MB": "Memory MB",

    # analysis / processing hints
    "分析作用于当前选中曲线的整条数据，结果生成独立的派生曲线或统计报告。": (
        "Analysis runs on the whole selected curve and produces derived curves "
        "or a statistics report."
    ),
    "未选择区间时作用于整条曲线并生成派生曲线": (
        "Applies to the whole curve and creates derived curves when no interval "
        "is selected"
    ),

    # tree tooltips
    "显示状态：": "Visibility: ",
    "（勾选切换）": " (toggle with the checkbox)",
    "绘制：": "Plot: ",
    "类型: 派生曲线（原始数据未被修改）": (
        "Type: derived curve (raw data unchanged)"
    ),
    "操作: ": "Operation: ",
    "参数: ": "Parameters: ",
    "工作表: ": "Worksheet: ",
    "来源: ": "Source: ",
    " 个采样点": " samples",
    "可见": "Visible",
    "隐藏": "Hidden",
    "待解析": "pending",
    "切换界面语言为": "Switch UI language to ",
    "选择绘图列": "Select plot columns",
    "PySide6 / Qt 运行时版本": "PySide6 / Qt runtime version",
    "统计": "Statistics",
    "PLOT CANVAS · 交互视图": "PLOT CANVAS · interactive view",

    # empty state
    "数据已就绪": "Data ready",
    "支持 CSV · TSV · Excel · 百万级采样点": (
        "CSV · TSV · Excel · millions of samples"
    ),
    "拖入数据文件，开始绘制": "Drop a data file to start plotting",
    "也可以将文件直接拖入窗口 · 滚轮缩放 · 拖拽平移": (
        "You can also drop files onto the window · wheel to zoom · drag to pan"
    ),
    "交互渲染已启用 · 曲线可在左侧查看": (
        "Interactive rendering enabled · curves are listed on the left"
    ),
    "继续导入数据": "Import more data",
    "导入数据文件": "Import data file",
    "拖入或导入 CSV / Excel 文件": "Drop or import a CSV / Excel file",
    "导入数据后在此创建曲线": "Imported curves appear here",
    "整条曲线处理或分析后在此显示结果": (
        "Whole-curve processing and analysis results appear here"
    ),

    # actions / tooltips that embed a translated label
    "切换到浅色主题": "Switch to light theme",
    "切换到深色主题": "Switch to dark theme",
    "作用于当前曲线的整条数据": "applies to the whole current curve",
    "平移模式（拖拽 / 框选 / 光标读数 / 创建区间）": (
        "Pan mode (drag / box select / cursor readout / create interval)"
    ),
    "框选放大模式（拖拽 / 框选 / 光标读数 / 创建区间）": (
        "Box zoom mode (drag / box select / cursor readout / create interval)"
    ),
    "十字光标模式（拖拽 / 框选 / 光标读数 / 创建区间）": (
        "Crosshair mode (drag / box select / cursor readout / create interval)"
    ),
    "区间选择模式（拖拽 / 框选 / 光标读数 / 创建区间）": (
        "Interval select mode (drag / box select / cursor readout / "
        "create interval)"
    ),
    "区间统计模式（拖拽 / 框选 / 光标读数 / 创建区间）": (
        "Interval statistics mode (drag / box select / cursor readout / "
        "create interval)"
    ),
    "移动标注模式（拖拽 / 框选 / 光标读数 / 创建区间）": (
        "Move annotations mode (drag / box select / cursor readout / "
        "create interval)"
    ),
    "显示状态：可见（勾选切换）": "Visibility: visible (check to toggle)",
    "显示状态：隐藏（勾选切换）": "Visibility: hidden (check to toggle)",
    "类型: 派生曲线（原始数据未被修改）": (
        "Type: derived curve (raw data unchanged)"
    ),
    "类型: 原始曲线": "Type: raw curve",
    "名称:": "Name:",
    "来源:": "Source:",
    "操作:": "Operation:",
    "参数:": "Parameters:",
    "结果:": "Result:",
    "时间:": "Time:",
    "绘制:": "Plot:",
    "显示状态:": "Visibility:",
    "X 范围:": "X range:",
    "Y 范围:": "Y range:",
    "名称": "Name",
    "来源": "Source",
    "操作": "Operation",
    "参数": "Parameters",
    "结果": "Result",
    "时间": "Time",
    "绘制": "Plot",
    "显示状态": "Visibility",
    "类型": "Type",
    "状态": "Status",
    "选择绘图列": "Select plot columns",
    "导入科学数据": "Import scientific data",
    "保存 RPlot 工程": "Save RPlot project",
    "打开 RPlot 工程": "Open RPlot project",
    "PNG 位图 (*.png)": "PNG image (*.png)",
    "TIFF 位图 (*.tif *.tiff)": "TIFF image (*.tif *.tiff)",
    "PDF 矢量图 (*.pdf)": "PDF vector (*.pdf)",
    "SVG 矢量图 (*.svg)": "SVG vector (*.svg)",
    "EPS 矢量图 (*.eps)": "EPS vector (*.eps)",
    "如 #": "e.g. #",
    "检测到已有缓存；选择相同列时将直接读取缓存": (
        "A cache already exists · choosing the same columns loads it directly"
    ),
    "列类型自动推断": "column types inferred automatically",
    "数值": "Numeric",
    "日期": "Date",
    "Matplotlib 渲染 · 期刊尺寸 · 矢量 / 位图输出": (
        "Matplotlib rendering · journal sizes · vector / raster output"
    ),
    "嵌入字体": "Embedded fonts",
    "导出": "Export",
    "正在准备读取…": "Preparing to read…",
    "正在取消，请稍候…": "Cancelling, please wait…",
    "正在分析文件": "Analyzing file",
    "正在分析": "Analyzing",
    "检测分隔符、表头与数值列…": (
        "Detecting delimiter, header and numeric columns…"
    ),
    "检测列与预览…": "Detecting columns and preview…",
    "重新探测列与行数…": "Re-probing columns and rows…",
    "重新探测…": "Re-probing…",
    "恢复数据源、区间与视图…": "Restoring sources, intervals and view…",
    "正在恢复数据源、区间与视图…": (
        "Restoring sources, intervals and view…"
    ),
    "正在读取工程文件…": "Reading project file…",
    " 行": " rows",
    " 列": " columns",
    "以该字符开头的行会被跳过；留空表示不忽略任何行": (
        "Lines starting with this character are skipped; leave empty to keep "
        "every line"
    ),
    "奈奎斯特频率": "Nyquist frequency",
    " 阶": "",
    "无法分析": "Cannot analyze",
    "无法导出": "Cannot export",
    "无法统计": "Cannot summarize",
    "保存工程失败": "Cannot save project",
    "打开工程失败": "Cannot open project",
    "无法分析文件": "Cannot analyze file",
    "正在取消导入": "Cancelling import",
    "正在处理区间": "Processing interval",
    "正在导出图形": "Exporting figure",
    "无法计算相关性": "Cannot compute correlation",
    "无法读取工作表": "Cannot read worksheet",
    "暂无可预览曲线": "No curves to preview",
    "无法应用数据范围": "Cannot apply data range",
    "无法应用注释前缀": "Cannot apply comment prefix",
    "请先导入并显示至少一条曲线。": (
        "Import and show at least one curve first."
    ),
    "导出仍在后台进行，请稍候再关闭窗口。": (
        "An export is still running in the background; wait before closing."
    ),
    "工程仍在写入磁盘，请稍候再关闭窗口。": (
        "The project is still being written to disk; wait before closing."
    ),
    "工程仍在恢复数据，请稍候再关闭窗口。": (
        "The project is still loading data; wait before closing."
    ),
    "文件分析尚未结束，请稍候再关闭窗口。": (
        "File analysis has not finished; wait before closing."
    ),
    "工作表读取尚未结束，请稍候再关闭窗口。": (
        "Worksheet reading has not finished; wait before closing."
    ),
    "数据仍在线程中读取，请稍候再关闭窗口。": (
        "Data is still being read in the background; wait before closing."
    ),
    "区间计算仍在后台进行，请稍候再关闭窗口。": (
        "Interval processing is still running; wait before closing."
    ),
    "请先导入数据，并确保至少一条曲线处于可见状态。": (
        "Import data and keep at least one curve visible."
    ),
    "请至少显示两条曲线后再计算 Pearson 相关系数。": (
        "Show at least two curves before computing the Pearson correlation."
    ),
    "Matplotlib 渲染器加载失败": "Failed to load the Matplotlib renderer",
    "共同 X 网格": "Common X grid",
    "已写入：": "Written to:",
    "已写入": "Written",
}


# Dynamic messages are matched by replacing every number with ``#``.  This
# keeps the catalogue small and, unlike substring replacement, can never
# produce a half-translated sentence.
_EN_TEMPLATES: dict[str, str] = {
    "已创建区间 #": "Created interval #",
    "前 # 行 · 列类型自动推断": (
        "First # rows · column types inferred automatically"
    ),
    "# / 约 # 行": "# / ~# rows",
    "已读取 # 行": "Read # rows",
    "将创建 # 条曲线": "Will create # curves",
    "奈奎斯特频率 #": "Nyquist frequency #",
    "# × # px（按目标尺寸等比缩放显示）": "# × # px (scaled to fit)",
    "采样点 #": "Samples #",
    "曲线 #": "Curves #",
    "区间 #": "Interval #",
    "区间 X #–#": "Interval X #–#",
    "区间统计 · X #–#": "Interval statistics · X #–#",
    "区间统计完成 · X #–#": "Interval statistics complete · X #–#",
    "已添加 # 条峰标注 · 文字已错层排布 · 可在「视图 → 编辑峰标注」修改": (
        "Added # peak labels · labels are staggered · edit via "
        "View → Edit peak labels"
    ),
    "检测到 # 个峰 · 可修改每条峰旁的标注文字": (
        "Detected # peaks · edit the label next to each peak"
    ),
    "已更新 # 条峰标注文字": "Updated # peak labels",
    "已清空全部区间操作记录 · # 条曲线 · 派生曲线保留": (
        "Cleared every interval record · # curves · derived curves kept"
    ),
    "# 阶拟合至少需要 # 个点": "An order-# fit needs at least # points",
    "# 阶滤波至少需要 # 个点": "An order-# filter needs at least # points",
    "采样点过少（# 点），至少需要 # 个": (
        "Too few samples (#) · at least # required"
    ),
    "区间采样点过少（# 点），至少需要 # 个": (
        "Too few interval samples (#) · at least # required"
    ),
    "当前区间只有 # 个点": "The current interval has only # samples",
    "区间内只有 # 个采样点，至少需要 # 个": (
        "The interval has only # samples · at least # required"
    ),
    "窗口长度 (#) 不能超过区间采样点数 (#)": (
        "Window length (#) cannot exceed the interval sample count (#)"
    ),
    "FIR 抽头数自动取 2×阶数+1 = #": "FIR taps are 2 × order + 1 = #",
    "已创建 # 个峰标注": "Created # peak labels",
    "共 # 条曲线 · 其中 # 条可见": "# curves · # visible",
    "# 条曲线 · # 区间": "# curves · # intervals",
    "第 # 行 / 第 # 列": "row # / column #",
    "数据范围已更新 · 第 # 行 / 第 # 列": (
        "Data range updated · row # / column #"
    ),
    "正在应用数据范围 · 第 # 行 / 第 # 列": (
        "Applying data range · row # / column #"
    ),
    "已切换到工作表 · #": "Switched worksheet · #",
    "已移除数据源及其曲线： #": "Removed source and its curves: #",
    "已移除数据源及其曲线 · #": "Removed source and its curves · #",
    "已取消列选择 · #": "Column selection cancelled · #",
    "已定位到区间操作 · #": "Located interval operation · #",
    "已定位到整曲线操作 · #": "Located whole-curve operation · #",
    "已添加注释 · #": "Added annotation · #",
    "已选择区间 · # · X #–# · # 步操作": (
        "Interval selected · # · X #–# · # operations"
    ),
    "已选择曲线 · # · # 点": "Curve selected · # · # points",
    "正在 # · # · 后台计算中，窗口仍可交互…": (
        "Running # · # · computing in background, the window stays responsive…"
    ),
    "正在保存工程 · # · # 条曲线 · # 个结果数组…": (
        "Saving project · # · # curves · # result arrays…"
    ),
    "工程已保存 · # · # 曲线 · # 区间 · # KB · # s": (
        "Project saved · # · # curves · # intervals · # KB · # s"
    ),
    "工程已打开 · # · # 条曲线 · # 区间": "Project opened · # · # curves · # intervals",
    "导入完成 · # 行 × # 列 · # 条曲线 · # s": (
        "Import complete · # rows × # columns · # curves · # s"
    ),
    "已取消导入 · #": "Import cancelled · #",
    "正在打开工程 · #": "Opening project · #",
    "正在读取工作表 · #": "Reading worksheet · #",
    "正在应用注释前缀 · #": "Applying comment prefix · #",
    "注释前缀已更新 · #": "Comment prefix updated · #",
    "数据格式损坏，已跳过 # 条记录": "Corrupt data · skipped # records",
    "跳过 # 条无法识别的曲线记录": "Skipped # unrecognised curve records",
}

# Unit suffixes used by dynamic segments such as ``3 区间`` or ``2 条曲线``.
_NUMBER_UNITS: tuple[tuple[str, str], ...] = (
    ("个采样点", "samples"),
    ("个结果数组", "result arrays"),
    ("个频点", "frequency bins"),
    ("条可见曲线", "visible curves"),
    ("条峰标注", "peak labels"),
    ("个工作表", "worksheets"),
    ("个峰标记", "peak markers"),
    ("个绘制点", "plot points"),
    ("个点", "points"),
    ("点", "points"),
    ("条曲线", "curves"),
    ("步操作", "operations"),
    ("个峰", "peaks"),
    ("个文件", "files"),
    ("个警告", "warnings"),
    ("区间", "intervals"),
    ("行", "rows"),
    ("列", "columns"),
    ("条", "items"),
)

_NUMBER_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?")
_UNIT_RE = re.compile(
    r"^([-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(\S+)$"
)
_LABEL_RE = re.compile(r"^([^:：]{1,16})[:：]\s*(.*)$")
_LINE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("选择绘图列 — ", "Select plot columns — "),
    ("选择绘图列 - ", "Select plot columns - "),
    ("正在分析 ", "Analyzing "),
)
_PLURALS = {
    "curves": "curve",
    "peaks": "peak",
    "points": "point",
    "samples": "sample",
    "rows": "row",
    "columns": "column",
    "intervals": "interval",
    "operations": "operation",
    "items": "item",
    "files": "file",
    "warnings": "warning",
    "worksheets": "worksheet",
    "peak labels": "peak label",
    "peak markers": "peak marker",
    "frequency bins": "frequency bin",
    "result arrays": "result array",
    "visible curves": "visible curve",
    "plot points": "plot point",
}
_qt_translator: QTranslator | None = None


def current_language() -> str:
    return _current


def set_language(language: str) -> None:
    global _current
    _current = "zh" if str(language).lower().startswith("zh") else "en"


def has_cjk(text: str) -> bool:
    return bool(text and _CJK.search(text))


def _translate_template(text: str) -> str | None:
    """Translate a sentence whose only variables are numbers."""
    tokens: list[str] = []

    def capture(match: re.Match) -> str:
        tokens.append(match.group(0))
        return "#"

    skeleton = _NUMBER_RE.sub(capture, text)
    template = _EN_TEMPLATES.get(skeleton)
    if template is None:
        return None
    parts = template.split("#")
    if len(parts) - 1 != len(tokens):
        return None
    result = parts[0]
    for token, tail in zip(tokens, parts[1:]):
        result += token + tail
    return result


def _translate_number_unit(text: str) -> str | None:
    """Translate a segment like ``2 条曲线`` into ``2 curves``."""
    match = _UNIT_RE.match(text)
    if match is None:
        return None
    number, unit = match.groups()
    for source, target in _NUMBER_UNITS:
        if unit == source:
            if number in {"1", "1.0"} and target in _PLURALS:
                target = _PLURALS[target]
            return f"{number} {target}"
    return None


def translate_segment(text: str) -> str:
    """Translate one `` · ``-separated segment without partial rewrites."""
    if not text or _current == "zh" or not has_cjk(text):
        return text
    exact = _EN.get(text)
    if exact is not None:
        return exact
    templated = _translate_template(text)
    if templated is not None:
        return templated
    unit = _translate_number_unit(text)
    if unit is not None:
        return unit
    if text.endswith("完成"):
        label = text[:-2].strip()
        translated = _EN.get(label)
        if translated is not None:
            return f"{translated} complete"
    return text


def _translate_line(text: str) -> str:
    """Translate one line, including ``Label: value`` tooltip lines."""
    exact = _EN.get(text)
    if exact is not None:
        return exact
    templated = _translate_template(text)
    if templated is not None:
        return templated
    unit = _translate_number_unit(text)
    if unit is not None:
        return unit
    match = _LABEL_RE.match(text)
    if match is not None:
        label, rest = match.groups()
        translated = _EN.get(label.strip())
        if translated is not None:
            separator = ": " if rest.strip() else ""
            return f"{translated}{separator}{translate_text(rest)}"
    for source, target in _LINE_PREFIXES:
        if text.startswith(source):
            return target + translate_text(text[len(source):])
    if " · " in text:
        return " · ".join(translate_segment(part) for part in text.split(" · "))
    return text


def translate_text(text: str) -> str:
    """Translate a whole string using exact, template and line matching."""
    if not text or _current == "zh" or not has_cjk(text):
        return text
    exact = _EN.get(text)
    if exact is not None:
        return exact
    if "\n" in text:
        return "\n".join(_translate_line(line) for line in text.split("\n"))
    return _translate_line(text)


def tr(text: str) -> str:
    return translate_text(text)


def trf(text: str) -> str:
    """Fragment translation for dynamic strings assembled with f-strings."""
    return translate_text(text)


def install_qt_translator(app) -> None:
    """Load Qt's own Chinese catalogue so standard buttons are localised."""
    global _qt_translator
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    if _current != "zh":
        return
    translator = QTranslator(app)
    directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_zh_CN", directory):
        app.installTranslator(translator)
        _qt_translator = translator


def _property_key(kind: str) -> str:
    return f"_rplot_zh_{kind}"


def _source_list(obj: QObject, kind: str, current: list[str]) -> list[str]:
    """Return the cached Chinese source strings for an indexed widget.

    Both the source and the last translated output are cached.  A list that
    equals the previous output is not mistaken for a new source, and a list
    containing Chinese is always treated as a fresh source.  This keeps
    language switching reversible without ever caching a half-translated
    list.
    """
    key = _property_key(kind)
    out_key = f"{key}_out"
    cached = obj.property(key)
    cached_out = obj.property(out_key)
    current_list = [str(item) for item in current]
    if isinstance(cached, (list, tuple)) and cached:
        source = [str(item) for item in cached]
        if isinstance(cached_out, (list, tuple)) and current_list == [
            str(item) for item in cached_out
        ]:
            return source
        if any(has_cjk(item) for item in current_list):
            obj.setProperty(key, current_list)
            return current_list
        return source
    obj.setProperty(key, current_list)
    return current_list


def _translate_value(obj: QObject, kind: str, value: str, setter) -> None:
    key = _property_key(kind)
    out_key = f"{key}_out"
    cached = obj.property(key)
    cached_out = obj.property(out_key)
    if not value:
        # An empty translation (for example a hidden spin-box suffix) still
        # needs to be restored when switching back to Chinese.
        if cached and cached_out == value:
            restored = translate_text(str(cached))
            if restored:
                setter(restored)
                obj.setProperty(out_key, restored)
        return
    if cached and cached_out is not None and value == str(cached_out):
        source = str(cached)
    elif has_cjk(value):
        obj.setProperty(key, value)
        source = value
    elif cached:
        source = str(cached)
    else:
        return
    target = translate_text(source)
    if target != value:
        setter(target)
    obj.setProperty(out_key, target)


def _translate_combo(combo: QComboBox) -> None:
    items = [combo.itemText(index) for index in range(combo.count())]
    if not items:
        return
    source = _source_list(combo, "items", items)
    for index, value in enumerate(source):
        target = translate_text(value)
        if index < combo.count() and combo.itemText(index) != target:
            blocker = QSignalBlocker(combo)
            try:
                combo.setItemText(index, target)
            finally:
                del blocker


def _translate_tabs(tabs: QTabWidget) -> None:
    items = [tabs.tabText(index) for index in range(tabs.count())]
    if not items:
        return
    source = _source_list(tabs, "tabs", items)
    for index, value in enumerate(source):
        if index < tabs.count():
            target = translate_text(value)
            if tabs.tabText(index) != target:
                blocker = QSignalBlocker(tabs)
                try:
                    tabs.setTabText(index, target)
                finally:
                    del blocker


def _translate_table(table: QTableWidget) -> None:
    horizontal = [
        table.horizontalHeaderItem(index).text()
        if table.horizontalHeaderItem(index)
        else ""
        for index in range(table.columnCount())
    ]
    vertical = [
        table.verticalHeaderItem(index).text()
        if table.verticalHeaderItem(index)
        else ""
        for index in range(table.rowCount())
    ]
    source_h = _source_list(table, "headers", horizontal)
    source_v = _source_list(table, "vheaders", vertical)
    for index, value in enumerate(source_h):
        item = table.horizontalHeaderItem(index)
        if item is not None:
            item.setText(translate_text(value))
    for index, value in enumerate(source_v):
        item = table.verticalHeaderItem(index)
        if item is not None:
            item.setText(translate_text(value))


def _translate_widget(obj: QWidget) -> None:
    _translate_value(
        obj, "title", obj.windowTitle(), obj.setWindowTitle
    )
    _translate_value(
        obj, "tooltip", obj.toolTip(), obj.setToolTip
    )
    _translate_value(
        obj, "statustip", obj.statusTip(), obj.setStatusTip
    )
    if isinstance(obj, QLabel):
        _translate_value(obj, "text", obj.text(), obj.setText)
    elif isinstance(obj, QAbstractButton):
        _translate_value(obj, "text", obj.text(), obj.setText)
    elif isinstance(obj, QLineEdit):
        _translate_value(
            obj,
            "placeholder",
            obj.placeholderText(),
            obj.setPlaceholderText,
        )
    elif isinstance(obj, QAbstractSpinBox):
        _translate_value(
            obj,
            "special",
            obj.specialValueText(),
            obj.setSpecialValueText,
        )
        _translate_value(obj, "suffix", obj.suffix(), obj.setSuffix)
    elif isinstance(obj, QComboBox):
        _translate_combo(obj)
    elif isinstance(obj, QTabWidget):
        _translate_tabs(obj)
    elif isinstance(obj, QTableWidget):
        _translate_table(obj)
    elif isinstance(obj, QTreeWidget):
        header = obj.headerItem()
        if header is not None and header.columnCount():
            texts = [header.text(index) for index in range(header.columnCount())]
            source = _source_list(obj, "tree_headers", texts)
            for index, value in enumerate(source):
                header.setText(index, translate_text(value))
    if isinstance(obj, QGroupBox):
        _translate_value(obj, "group", obj.title(), obj.setTitle)
    if isinstance(obj, QMenu):
        _translate_value(obj, "menu", obj.title(), obj.setTitle)
    if isinstance(obj, QMessageBox):
        _translate_value(obj, "text", obj.text(), obj.setText)
        _translate_value(
            obj,
            "informative",
            obj.informativeText(),
            obj.setInformativeText,
        )
        _translate_value(
            obj, "detailed", obj.detailedText(), obj.setDetailedText
        )


def _translate_action(action: QAction) -> None:
    _translate_value(action, "text", action.text(), action.setText)
    _translate_value(
        action, "statustip", action.statusTip(), action.setStatusTip
    )
    _translate_value(action, "tooltip", action.toolTip(), action.setToolTip)


def apply_language(root: QObject) -> None:
    """Translate ``root`` and all descendant widgets/actions in place."""
    if isinstance(root, QAction):
        _translate_action(root)
    elif isinstance(root, QWidget):
        _translate_widget(root)
    for action in root.findChildren(QAction):
        _translate_action(action)
    for widget in root.findChildren(QWidget):
        _translate_widget(widget)


class LanguageEventFilter(QObject):
    """Translate dialogs and menus the first time they become visible."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget):
            apply_language(obj)
            if isinstance(obj, QMessageBox):
                # QMessageBox lays buttons out on a shared grid; long English
                # captions can be clipped at 125–200% display scaling.  Give
                # each button at least its own polished size hint.
                for button in obj.buttons():
                    button.ensurePolished()
                    hint = button.sizeHint().width()
                    if hint + 8 > button.minimumWidth():
                        button.setMinimumWidth(hint + 8)
        return False


def install_language_filter(app: QApplication) -> None:
    if getattr(app, "_rplot_language_filter", None) is None:
        filter_object = LanguageEventFilter(app)
        app.installEventFilter(filter_object)
        app._rplot_language_filter = filter_object
