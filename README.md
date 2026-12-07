# RPlot

**A 2D scientific plotting and data-processing studio for publication-quality figures.**

[![License: GPL-3.0-only](https://img.shields.io/badge/License-GPL--3.0--only-blue.svg)](LICENSE)
![Platform: Windows x64](https://img.shields.io/badge/Platform-Windows%20x64-lightgrey.svg)
![Version 0.7.0](https://img.shields.io/badge/Version-0.7.0-green.svg)

RPlot is a desktop application for importing experimental data, inspecting and
cleaning signals, running whole-curve or interval-based processing, and
exporting journal-ready figures. The interface is available in **English
(default)** and **Chinese**, with light and dark themes that are remembered
between sessions.

[中文说明](#中文说明) · [Download](https://github.com/LeiLoveCode/RPlot/releases/latest)

## Screenshots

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

## Download and Run

1. Open the [latest release](https://github.com/LeiLoveCode/RPlot/releases/latest).
2. Download `RPlot-0.7.0-windows-x64.zip` and verify it with the published
   `SHA256` value if desired.
3. Extract the archive and run `RPlot.exe`. No Python installation is required.
4. Windows SmartScreen may show a warning for unsigned executables; choose
   "More info → Run anyway" after verifying the checksum.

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

**面向顶级期刊投稿的 2D 科学绘图与数据处理工作台。**

[![许可证：GPL-3.0-only](https://img.shields.io/badge/License-GPL--3.0--only-blue.svg)](LICENSE)
![平台：Windows x64](https://img.shields.io/badge/Platform-Windows%20x64-lightgrey.svg)
![版本 0.7.0](https://img.shields.io/badge/Version-0.7.0-green.svg)

RPlot 用于导入实验数据、检查与清理信号、按整条曲线或区间处理数据，并导出
可直接投稿的图形。界面支持 **英文（默认）** 与 **中文**，提供浅色/深色主题，
语言与主题设置会被记住。

[English](#rplot) · [下载最新版本](https://github.com/LeiLoveCode/RPlot/releases/latest)

## 界面截图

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

## 下载与运行

1. 打开 [最新发布页](https://github.com/LeiLoveCode/RPlot/releases/latest)。
2. 下载 `RPlot-0.7.0-windows-x64.zip`，如有需要可用发布页提供的 `SHA256`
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
