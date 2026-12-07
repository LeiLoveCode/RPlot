# RPlot

**Import millions of points. Process any interval. Export publication-ready figures.**

![RPlot banner](docs/images/banner.png)

[![License: GPL-3.0-only](https://img.shields.io/badge/License-GPL--3.0--only-blue.svg)](LICENSE)
![Platform: Windows x64](https://img.shields.io/badge/Platform-Windows%20x64-lightgrey.svg)
![Version 0.7.2](https://img.shields.io/badge/Version-0.7.2-green.svg)

RPlot is a desktop application for importing experimental data, inspecting and
cleaning signals, running whole-curve or interval-based processing, and
exporting journal-ready figures. The interface is available in **English
(default)** and **Chinese**, with light and dark themes that are remembered
between sessions.

RPlot is also built around two problems that generic plotting tools handle
poorly: **opening very large measurement files without freezing the UI**, and
**processing a selected interval of a curve without destroying the original
data**. Everything else — publication presets, analysis tools, annotations and
600 DPI export — is designed to carry that workflow through to a submittable
figure.

[中文说明](#中文说明) · [Download](https://github.com/LeiLoveCode/RPlot/releases/latest)

## What's New in 0.7.2

- **Unsaved-changes prompt rebuilt** — the close prompt now uses a
  content-sized dialog, so the full "Discard changes" caption stays visible
  at 100–200% display scaling. Message-box buttons across the application
  also reserve room for their own captions.

## What's New in 0.7.1

- **Complete bilingual coverage** — dynamic curve names, history parameters,
  tooltips, dialogs and painted canvas labels now follow the selected language;
  switching languages no longer leaves mixed Chinese/English text.
- **Reliable window close** — choosing "Discard changes" now closes the
  application; save-then-close, discard and cancel paths are covered by
  regression tests.
- **New visual identity** — a new application logo and executable icon, a
  full-colour empty-state illustration and a logo in the About dialog.
- **Refreshed documentation** — every screenshot was regenerated for 0.7.1,
  with a new README banner and welcome-screen image.

## Screenshots

| Welcome / empty state |
| --- |
| ![Welcome screen](docs/images/welcome-empty.png) |

| Light theme / main window | Peak annotations | High-contrast preset |
| --- | --- | --- |
| ![Main window, light theme](docs/images/main-light.png) | ![Peak annotations](docs/images/peak-annotations.png) | ![High-contrast preset](docs/images/preset-high-contrast.png) |

## Highlights

- **Data import** — CSV / TSV / TXT / XLSX / XLS / Parquet with encoding,
  delimiter, comment-prefix, start row/column and header detection; manual X/Y
  column selection; large-file background import with progress.
- **Interactive canvas** — pan, box zoom, crosshair, multi-curve cursor readout,
  interval selection and statistics, 5M+ point view with downsampling.
- **Publication styling** — SCIENCE, Nature, color-blind-friendly (Okabe–Ito)
  and high-contrast presets applied to line widths, axes, ticks, grid and curve
  colors; editable axis titles, ranges, log scales, legend, annotations.
- **Processing** — Butterworth / Chebyshev / FIR filtering, moving-average and
  Savitzky–Golay smoothing, peak finding, on any interval or the whole curve.
  Results become derived curves while the raw data stays read-only.
- **Analysis** — linear / polynomial fitting, FFT power spectrum, cumulative
  integral, numerical derivative, baseline correction, descriptive statistics,
  Pearson correlation and Gaussian / Lorentzian peak fitting.
- **2D plot modes** — line, scatter, line + markers, fill, bars, histogram,
  symmetric/asymmetric error bars and a secondary Y axis.
- **Annotations** — text, arrows, horizontal/vertical lines, rectangles and
  ellipses; peak labels are staggered and can be moved independently of their
  X/Y guide lines.
- **Publication export** — PNG, PDF, SVG, TIFF and EPS at 600 DPI with size and
  font control; SVG text stays searchable by default.
- **Projects and history** — save/restore sessions, undo/redo, and a global
  operation-history panel covering every curve.
- **Bilingual UI** — English by default, Chinese available from the View menu;
  language and theme choices persist.

## What Sets RPlot Apart

| Strength | What it means in practice |
| --- | --- |
| **Large-data import** | CSV / TSV / TXT / XLSX / XLS / Parquet parsed in a background worker, with progress and cancel; multi-million-point curves stay interactive through viewport-aware decimation. |
| **Interval-first processing** | Drag an interval directly on the canvas, read its statistics, then filter, smooth or find peaks only inside it. Results become derived curves; the raw curve never changes. |
| **Publication output** | SCIENCE, Nature, color-blind-friendly and high-contrast presets drive line widths, axes, ticks, grid and palette; export PNG, PDF, SVG, TIFF or EPS at up to 600 DPI. |
| **Reproducible workflow** | Read-only source data, derived curves with recorded parameters, per-curve undo/redo, a global operation history and saveable `.rplot` projects. |

## 1. Large-Data Import

- **Formats** — CSV, TSV, TXT, XLSX, XLS and Parquet.
- **Real lab files** — configurable encoding, delimiter, single-character
  comment prefix, start row, start column and header mode; automatic header
  detection; manual X/Y column selection.
- **Excel workbooks** — switch between worksheets and skip preamble rows that
  precede the real table.
- **Background loading** — parsing runs in a worker thread with progress and
  cancellation, so the window remains responsive while a file is read.
- **Parquet cache** — repeated imports reuse a cache keyed by the source file,
  selected columns, worksheet, comment prefix and row/column range.
- **Smooth rendering at scale** — viewport-aware min/max decimation keeps pan
  and zoom responsive on curves with millions of samples.
- **Validated scale** — development tests cover an Excel sheet with 1,048,571
  rows, imports of up to 10 million points, and interaction on 5-million-point
  curves.

### Measured Results

Development measurements on Windows 11 (build 10.0.26300), 24 logical cores,
Python 3.15.1, PySide6 6.12.1, software rendering (`RPLOT_OPENGL=0`). Results
depend on hardware and data shape and are not a guaranteed performance target.

| Scenario | Data size | Measured result |
| --- | --- | --- |
| CSV read, 5M rows × 2 curves | 10,000,000 points | 1.79 s; RSS +200.0 MB |
| CSV read, 10M rows × 1 curve | 9,999,900 points | 2.71 s; RSS +197.5 MB |
| UI import, 5M rows | — | 1.87 s; 28 main-thread heartbeats (UI never froze) |
| Viewport switch, 5M points | — | max 64.0 ms; other switches about 2.2 ms |
| Excel worksheet import | 1,048,571 points × 2 | 28.66 s |
| Real datasets processed | test3.csv 200k points; test2.xlsx 1.049M points | smoothing, peak finding, FFT and statistics completed |
| 20 consecutive exports | — | all succeeded; RSS +17.9 MB |
| Import cancellation | — | no residual curves and no background UI writes |

## 2. Interval-First Processing

Most scientific plots are not processed as a whole. RPlot treats an interval as
a first-class object:

1. **Select** — switch to interval mode and drag on the canvas. A curve can
   hold multiple intervals, each kept separately; the active selection box is
   the one currently shown.
2. **Measure** — read mean, median, standard deviation, RMS, integral (∫y dx)
   and absolute area (∫|y| dx) for the selected interval.
3. **Process** — apply Butterworth, Chebyshev or FIR filtering, moving-average
   or Savitzky–Golay smoothing, and peak detection with height, distance,
   prominence and top-N controls.
4. **Keep the result** — every operation produces a **derived curve** with its
   own color, visibility and export state, while the original curve stays
   read-only.
5. **Trace and undo** — per-curve undo/redo plus a global operation history that
   records the operation, target, parameters and result; click a record to jump
   back to the curve or interval.

The same processing tools also work on a **whole curve** when no interval is
selected, producing derived curves in exactly the same way.

### Case: Butterworth Filtering on a 249-Sample Interval

Data: `small.csv`, curve `signal_a`, interval **X 1.0–2.0 s**.

| Interval measurement | Value |
| --- | --- |
| Samples | 249 |
| Mean | 0.1928 |
| Standard deviation | 0.2936 |
| Min / max | −0.1624 / 0.8447 |
| Integral ∫y dx | 0.1934 |
| Absolute area ∫&#124;y&#124; dx | 0.2442 |

Workflow: drag the interval → read its statistics → apply **Butterworth
low-pass, 5 Hz, 2nd order** → a 249-point derived curve is created while the
source curve stays unchanged. The raw-signal RMS drops from **0.3513 to
0.3338**, and the operation history reports a residual RMS Δ of **0.07783**.

![Interval processing case](docs/images/interval-processing-en.png)

## 3. Publication Styling and Export

- **Presets** — SCIENCE, Nature, color-blind-friendly (Okabe–Ito) and
  high-contrast styles applied to line widths, axis and tick widths, grid and
  curve colors in one click.
- **Axis control** — editable titles, explicit X/Y display ranges with
  auto-range restore, logarithmic scales, tick density and grid/minor-grid
  toggles, plus a secondary Y axis.
- **Plot modes** — line, scatter, line + markers, filled curves, bars,
  histograms, symmetric and asymmetric error bars.
- **Export formats** — PNG, PDF, SVG, TIFF and EPS at up to 600 DPI, with
  physical size and font settings; PDF fonts are embedded and SVG text stays
  searchable by default.
- **Preview** — a background 150 DPI preview before committing an export.

### Case: SCIENCE Styling and 600 DPI Export

`small.csv` with two curves, axis titles **Time / s** and **Normalized
intensity**, styled with the **SCIENCE** preset.

- Canvas: preset applied to line widths, spines and ticks; axis titles and the
  legend are set before export.
- PNG: 3.2 × 2.4 in at 600 DPI → **1920 × 1440 px**, verified with Pillow.
- SVG: the same figure contains **16 searchable `<text>` nodes**.
- Repeated export: 20 consecutive exports succeeded (RSS +17.9 MB in the test
  run).

| In-app styling | Exported figure |
| --- | --- |
| ![Publication styling](docs/images/publication-style.png) | ![Exported figure](docs/images/publication-export.png) |

## 4. Analysis Toolchain

Linear and polynomial fitting with equations and R², FFT power spectrum,
cumulative integral, numerical derivative, linear/polynomial baseline
correction, descriptive statistics, Pearson correlation, and Gaussian /
Lorentzian peak fitting with center, FWHM and area. Every analysis result is
stored as a derived curve and can be exported on its own.

## 5. Annotations and Interaction

- Text, arrows, horizontal/vertical lines, rectangles and ellipses, all saved
  with the project and included in exports.
- Peak labels combine X/Y guide lines with editable text; multiple labels are
  staggered automatically, and dragging a label moves only the text — the guide
  lines stay anchored to the peak.
- Pan, box zoom, crosshair, multi-curve cursor readout and interval statistics
  share one canvas.

## 6. Bilingual, Themes and Projects

- English by default, Chinese available from **View → Language**; the choice is
  saved.
- Light theme by default, dark theme available from **View → Theme**; the choice
  is saved.
- `.rplot` projects preserve curves, intervals, derived operations, styling,
  annotations and plot options, and recompute derived curves on load.

## Download and Run

1. Open the [latest release](https://github.com/LeiLoveCode/RPlot/releases/latest).
2. Download `RPlot-0.7.2-windows-x64.zip` and verify it with the published
   `SHA256` value if desired.
3. Extract the archive and run `RPlot.exe`. No Python installation is required.
4. Windows SmartScreen may warn about unsigned executables; after verifying the
   checksum, choose "More info → Run anyway".

Requirements: Windows 10/11 x64, about 400 MB of disk space after extraction.

## Run from Source

```bash
python -m pip install -r requirements.txt
python -m rplot
```

Python 3.10 or newer is required.

## Build a Standalone Bundle

```bash
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean RPlot.spec
```

The application directory is written to `dist/RPlot`.

## Project Layout

```
rplot/            application source (UI, data, processing, export)
packaging/        PyInstaller launcher
docs/images/      screenshots used by this README
RPlot.spec        PyInstaller build recipe
pyproject.toml    package metadata and dependencies
requirements.txt  runtime dependencies
```

## License

RPlot is licensed under the **GNU General Public License v3.0 only
(GPL-3.0-only)**. See [LICENSE](LICENSE).

Third-party components and their licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Qt / PySide6 is used through
dynamic linking under LGPLv3 and is not modified.

---

# 中文说明

**百万级数据导入，任意区间处理，直接导出可投稿图形。**

[![许可证：GPL-3.0-only](https://img.shields.io/badge/License-GPL--3.0--only-blue.svg)](LICENSE)
![平台：Windows x64](https://img.shields.io/badge/Platform-Windows%20x64-lightgrey.svg)
![版本 0.7.2](https://img.shields.io/badge/Version-0.7.2-green.svg)

RPlot 用于导入实验数据、检查与清理信号、按整条曲线或区间处理数据，并导出
可直接投稿的图形。界面支持 **英文（默认）** 与 **中文**，提供浅色/深色主题，
语言与主题设置会被记住。

RPlot 同时重点解决通用绘图工具处理不好的两个问题：**打开超大测量文件时界面
不卡死**，以及**只处理曲线上选中的区间而不破坏原始数据**。出版样式、分析工具、
图形标注与 600 DPI 导出都围绕这条工作流设计，直到产出可直接投稿的图形。

[English](#rplot) · [下载最新版本](https://github.com/LeiLoveCode/RPlot/releases/latest)

## 0.7.2 更新内容

- **未保存提示重做**：关闭提示改为按内容自适应的对话框，100–200% 缩放下
  “Discard changes / 放弃更改”按钮文字完整显示；应用中所有消息框按钮同步
  留足文字宽度。

## 0.7.1 更新内容

- **中英文全覆盖**：动态派生曲线名、历史参数、工具提示、对话框与画布绘制标签
  均随当前语言切换，切换后不再残留中英混排。
- **窗口关闭修复**：选择“放弃更改”后可以正常退出；保存后关闭、放弃与取消
  三条路径均有回归测试覆盖。
- **全新视觉形象**：新增应用 Logo 与可执行文件图标、全彩空状态插画，
  关于对话框加入 Logo。
- **文档图片整体更新**：全部截图按 0.7.1 重新生成，并新增 README 横幅与欢迎页图片。

## 界面截图

| 欢迎页 / 空状态 |
| --- |
| ![欢迎页](docs/images/welcome-empty.png) |

| 浅色主题主界面 | 多峰标注 | 高对比度预设 |
| --- | --- | --- |
| ![浅色主题主界面](docs/images/main-light.png) | ![多峰标注](docs/images/peak-annotations.png) | ![高对比度预设](docs/images/preset-high-contrast.png) |

## 功能特性

- **数据导入**：CSV / TSV / TXT / XLSX / XLS / Parquet，支持编码、分隔符、
  注释前缀、起始行/列与表头识别；可手动选择 X/Y 列；大文件后台导入并显示进度。
- **交互画布**：平移、框选放大、十字光标、多曲线游标读数、区间选择与统计，
  500 万点以上数据通过降采样保持流畅。
- **出版样式**：SCIENCE、Nature、色盲友好（Okabe–Ito）与高对比度预设，
  联动线宽、坐标轴、刻度、网格与曲线配色；可编辑轴标题、显示区间、对数轴、
  图例与注释。
- **数据处理**：Butterworth / Chebyshev / FIR 滤波，移动平均与 Savitzky–Golay
  平滑，寻峰；可作用于任意区间或整条曲线。结果自动生成派生曲线，原始数据只读。
- **分析工具**：线性/多项式拟合、FFT 功率谱、累积积分、数值微分、基线校正、
  描述统计、Pearson 相关性与 Gaussian / Lorentzian 峰拟合。
- **2D 绘图模式**：线、散点、线+点、填充、柱状图、直方图、对称/非对称误差棒
  以及双 Y 轴。
- **图形标注**：文本、箭头、水平/垂直线、矩形与椭圆；峰标注自动错层排布，
  拖动文字不会移动 X/Y 参考线。
- **出版导出**：PNG、PDF、SVG、TIFF、EPS，600 DPI，可设置尺寸与字体；
  默认 SVG 文字可检索。
- **工程与历史**：保存/恢复工程，撤销/重做，以及覆盖全部曲线的全局操作历史。
- **双语界面**：默认英文，可在“视图 → 语言”切换中文；语言与主题设置持久保存。

## 核心特色

| 特色 | 实际能力 |
| --- | --- |
| **大数据导入** | CSV / TSV / TXT / XLSX / XLS / Parquet 在后台线程解析，带进度与取消；视口感知降采样让百万级曲线保持流畅交互。 |
| **区间优先处理** | 直接在画布上框选区间，读取区间统计，再仅对区间内数据做滤波、平滑或寻峰。结果生成派生曲线，原始曲线保持不变。 |
| **出版级输出** | SCIENCE、Nature、色盲友好、高对比度预设联动线宽、坐标轴、刻度、网格与配色；支持 PNG / PDF / SVG / TIFF / EPS，最高 600 DPI。 |
| **可复现工作流** | 原始数据只读，派生曲线记录参数，按曲线撤销/重做，全局操作历史可追溯，工程文件 `.rplot` 可保存与恢复。 |

## 1. 大数据导入

- **支持格式**：CSV、TSV、TXT、XLSX、XLS、Parquet。
- **适配真实实验文件**：可设置编码、分隔符、单字符注释前缀、起始行、
  起始列与表头模式；自动识别表头；可手动选择 X/Y 列。
- **Excel 工作簿**：可切换工作表，并跳过表格之前的说明行。
- **后台加载**：解析在工作线程中执行，带进度显示与取消操作，读取大文件时
  窗口仍可交互。
- **Parquet 缓存**：重复导入时复用缓存，缓存键包含源文件、所选列、工作表、
  注释前缀与行列范围。
- **大规模流畅渲染**：视口感知的最大/最小值降采样，让百万采样点的曲线
  平移、缩放依然流畅。
- **已验证规模**：开发测试覆盖 1,048,571 行的 Excel 工作表、最高 1000 万点
  的导入，以及 500 万点曲线的交互操作。

### 实测结果

在 Windows 11（10.0.26300）、24 逻辑核、Python 3.15.1、PySide6 6.12.1、
软件渲染（`RPLOT_OPENGL=0`）环境下测得。实际结果取决于硬件与数据形态，
不构成性能承诺。

| 场景 | 数据规模 | 实测结果 |
| --- | --- | --- |
| CSV 读取，500 万行 × 2 条曲线 | 10,000,000 点 | 1.79 s；RSS +200.0 MB |
| CSV 读取，1000 万行 × 1 条曲线 | 9,999,900 点 | 2.71 s；RSS +197.5 MB |
| UI 导入，500 万行 | — | 1.87 s；主线程心跳 28 次（未冻结） |
| 视图切换，500 万点 | — | 最大 64.0 ms；其余约 2.2 ms |
| Excel 工作表导入 | 1,048,571 点 × 2 | 28.66 s |
| 真实数据集处理 | test3.csv 20 万点；test2.xlsx 104.9 万点 | 平滑、寻峰、FFT 与统计均完成 |
| 连续导出 20 次 | — | 全部成功；RSS +17.9 MB |
| 取消导入 | — | 无残留曲线、无后台线程写 UI |

## 2. 区间优先处理

科学数据通常不是整条曲线一起处理。RPlot 把“区间”作为一等对象：

1. **选择**：切换到区间模式，在画布上拖动框选。一条曲线可保存多个区间，
   各自独立维护，画布仅显示当前选中的区间框。
2. **测量**：读取所选区间的均值、中位数、标准差、RMS、积分（∫y dx）与
   绝对面积（∫|y| dx）。
3. **处理**：应用 Butterworth、Chebyshev 或 FIR 滤波，移动平均或
   Savitzky–Golay 平滑，以及支持高度、间距、突出度与前 N 峰限制的寻峰。
4. **保留结果**：每次操作生成**派生曲线**，可独立设置颜色、显隐与导出；
   原始曲线保持只读，不被修改。
5. **追溯与撤销**：按曲线撤销/重做，并通过全局操作历史记录操作、对象、
   参数与结果；点击记录可定位到对应曲线或区间。

未选择区间时，同一套处理工具会作用于**整条曲线**，同样生成派生曲线。

### 案例：对 249 个采样点的区间做 Butterworth 滤波

数据：`small.csv`，曲线 `signal_a`，区间 **X 1.0–2.0 s**。

| 区间测量项 | 数值 |
| --- | --- |
| 采样点数 | 249 |
| 均值 | 0.1928 |
| 标准差 | 0.2936 |
| 最小值 / 最大值 | −0.1624 / 0.8447 |
| 积分 ∫y dx | 0.1934 |
| 绝对面积 ∫&#124;y&#124; dx | 0.2442 |

流程：拖拽区间 → 读取区间统计 → 应用 **Butterworth 低通，5 Hz，2 阶** →
生成 249 点派生曲线，源曲线保持不变。原始信号 RMS 从 **0.3513 降至 0.3338**，
操作历史显示残差 RMS Δ 为 **0.07783**。

![区间处理案例](docs/images/interval-processing.png)

## 3. 出版级样式与导出

- **样式预设**：SCIENCE、Nature、色盲友好（Okabe–Ito）与高对比度，
  一键联动线宽、坐标轴与刻度宽度、网格和曲线配色。
- **坐标轴控制**：可编辑轴标题，显式设置 X/Y 显示区间并一键恢复自动范围，
  支持对数轴、刻度密度与主/次网格开关，以及次坐标轴（双 Y 轴）。
- **绘图模式**：线、散点、线 + 点、填充曲线、柱状图、直方图、对称与
  非对称误差棒。
- **导出格式**：PNG、PDF、SVG、TIFF、EPS，最高 600 DPI，可设置物理尺寸与
  字体；PDF 嵌入字体，SVG 默认保留可检索文字。
- **导出预览**：正式导出前可查看后台渲染的 150 DPI 预览。

### 案例：SCIENCE 样式与 600 DPI 导出

`small.csv` 两条曲线，轴标题 **Time / s** 与 **Normalized intensity**，
使用 **SCIENCE** 预设。

- 画布：预设作用于线宽、坐标轴与刻度；导出前设置轴标题与图例。
- PNG：3.2 × 2.4 in、600 DPI → **1920 × 1440 px**，已用 Pillow 校验。
- SVG：同一图形包含 **16 个可检索 `<text>` 节点**。
- 连续导出：20 次全部成功（测试中 RSS +17.9 MB）。

| 应用内样式 | 导出图形 |
| --- | --- |
| ![出版级样式](docs/images/publication-style.png) | ![导出图形](docs/images/publication-export.png) |

## 4. 分析工具链

线性与多项式拟合（给出方程与 R²）、FFT 功率谱、累积积分、数值微分、
线性/多项式基线校正、描述统计、Pearson 相关性，以及 Gaussian /
Lorentzian 峰拟合（峰中心、FWHM、面积）。所有分析结果都会生成派生曲线，
可单独导出。

## 5. 标注与交互

- 文本、箭头、水平/垂直线、矩形与椭圆标注，随工程保存并包含在导出中。
- 峰标注由 X/Y 参考线与可编辑文字组成；多个峰标注自动错层排布，拖动时
  只移动文字，参考线始终锚定在峰位置。
- 平移、框选放大、十字光标、多曲线游标读数与区间统计共用同一画布。

## 6. 双语、主题与工程

- 默认英文，可在“视图 → 语言”切换中文，选择会被保存。
- 默认浅色主题，可在“视图 → 主题”切换深色，选择会被保存。
- `.rplot` 工程保存曲线、区间、派生操作、样式、标注与绘图选项，加载时
  自动重算派生曲线。

## 下载与运行

1. 打开 [最新发布页](https://github.com/LeiLoveCode/RPlot/releases/latest)。
2. 下载 `RPlot-0.7.2-windows-x64.zip`，如有需要可用发布页提供的 `SHA256`
   校验文件完整性。
3. 解压后运行 `RPlot.exe`，无需安装 Python。
4. 未签名程序可能触发 Windows SmartScreen 提示；校验哈希后可选择
   “更多信息 → 仍要运行”。

系统要求：Windows 10/11 x64，解压后约需 400 MB 磁盘空间。

## 从源码运行

```bash
python -m pip install -r requirements.txt
python -m rplot
```

需要 Python 3.10 或更高版本。

## 构建独立可执行文件

```bash
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean RPlot.spec
```

生成的应用目录位于 `dist/RPlot`。

## 项目结构

```
rplot/            应用源码（界面、数据、处理、导出）
packaging/        PyInstaller 启动入口
docs/images/      README 使用的截图
RPlot.spec        PyInstaller 构建配置
pyproject.toml    包元数据与依赖
requirements.txt  运行时依赖
```

## 许可证

RPlot 以 **GNU General Public License v3.0（GPL-3.0-only）** 发布，
详见 [LICENSE](LICENSE)。

第三方组件及其许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
Qt / PySide6 通过动态链接以 LGPLv3 使用，未做修改。
