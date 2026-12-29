# Mechanical Design Copilot

**卸载后还会留下变形吗？** 在轴系联算中进入“整机瞬态”。整根阶梯轴、双轮毂和两端支承共同求解，逐步查看四处接触面的摩擦滑移、升温与累积塑性应变。[第十一阶段教程与适用范围](docs/machine.md) · [四倍载荷教学算例](docs/machine.zip)

计算后可点“时间步减半”或“对照网格 4”，再追问“整机精度”。[四倍载荷的对照结果](docs/machine.md#时间步与网格对照)显示，局部塑性应变对网格很敏感。

[English](README.en.md) · [下载源码 ZIP](https://github.com/litianranlit/mechanical-design-copilot/archive/refs/heads/main.zip) · [Windows 安装](docs/windows.md) · [验证记录](docs/validation.md)

用中文描述悬臂梁或阶梯轴的设计要求，核对参数后比较候选尺寸。轴系工作区可选轴承、估算疲劳损伤、查看多零件装配，并用梁单元和两类三维实体单元复核。网页在本机运行，支持离线计算。语言模型可选，无需 API 密钥。

**为了减振，值得多用多少材料？** 在“轴系联算与三维有限元”中进入“热接触与优化”。查看两处局部三维接触的压力和温度场、坎贝尔图与同步交点。选择“减振优先”，让程序逐轮试算轴径和过盈量，复查全部载荷组合及相邻接触网格。本机 Qwen 可以参与选点。

[进阶操作与模型边界](docs/advanced.md) · [下载示例与迭代记录](docs/advanced.zip) · [温度剖面](docs/thermal.png) · [临界转速图](docs/campbell.png)

**轮毂配合怎样影响振动？** 进入轴系联算，选择“接触与振动”。可以调整过盈、紧固件预紧、沉降与不平衡量，观察接触压力、夹紧余量、横向振型和同步振动轨迹。查看[操作与模型边界](docs/dynamics.md)或[下载计算报告](docs/motion.zip)。采用降阶装配模型，未求解整机三维接触。

**轴径还能减小多少？** 直齿轮教学算例按原始九档初选 Ø30 mm。细化到 0.1 mm 后，梁和寿命联算给出 Ø28.4 mm。但带键槽的装配轴在加密网格下算到 0.15574 mm，已超过 0.15 mm 的轮毂位移限值。试着切换直径，比较不同模型的判断。

[轴系联算与三维仿真教程](docs/rotor.md) · [联算包](docs/rotor-study.zip) · [九实体 STEP](docs/rotor-30.step) · [装配爆炸图](docs/rotor.png) · [有限元结果](docs/rotor-solid.png) · [逐组对照 CSV](docs/rotor-review.csv)

试问「组合2占比改为40%会怎样」。程序会同时列出保留原轴承的寿命、重新选型的型号和轴的疲劳损伤。预演不会改动原设计。

**为什么同一根轴在正转和反转时会弯得不一样？** 下面的中间轴上装有两只直齿轮。扭矩换向后，橙色切向力反向，绿色分离力仍指向远离配对轮的一侧。在这组假设下，Ø30 mm 轴身的最大轮毂合位移由 0.117 mm 变为 0.061 mm。

![正向传递 104.174 N·m 时，两个轮的切向力和径向分离力](docs/gear-forward.svg)

[对照反向受力图](docs/gear-reverse.svg) · [查看网页效果](docs/gears.png) · [下载完整设计示例](docs/gear-kit.zip) · [手算步骤](docs/shaft.md)

> 仅用于教学和方案初筛。示例载荷谱、材料曲线与缺口系数为教学假设。轴承按单套纯径向载荷初选，疲劳估算包含外推。单轴实体分析只求解轴本体，整机瞬态另含轮毂和等效支承。接触、振动与配合模型仍需实测校核，未核算齿面、齿根强度及制造公差，不能据此判断生产或运行安全。

## 五分钟试用

**先试轴系联算**　在项目根目录打开 PowerShell，运行 `py -3.12 -X utf8 -S launcher.py rotor` 预览，核对后追加 `--confirm --fine`。网页中从“轴系联算与三维有限元”进入，或在本机地址后加 `?part=rotor`。基础联算和梁有限元只需标准库。三维求解与装配 STEP 的依赖另装，详见[安装与示例](docs/rotor.md)。

**先看结果**　下载[直齿轮示例 ZIP](docs/gear-kit.zip)，解压后用浏览器打开 `shaft.html`，也可保留原 ZIP 在传动轴页面恢复。包里还有全部候选的组合表、梁单元复核表、受力图和 STEP、DXF、STL 文件。

**只装了 Python**　在项目根目录打开 PowerShell，用 Python 3.12 预览示例。核对参数后执行第二条命令。两步都只使用标准库。

```powershell
py -3.12 -X utf8 -S launcher.py shaft --example gears
py -3.12 -X utf8 -S launcher.py shaft --example gears --confirm --ask "为什么反向结果不同" --fine
```

**使用本机网页**　在 Windows x64 上安装 Python 3.12 后，在含 `run.cmd` 的文件夹运行以下命令。第二步从包源安装依赖。已有项目环境时只需执行最后一条。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-win312.lock
.\run.cmd web
```

打开终端显示的本机网址，点击「打开阶梯传动轴设计」→「载入直齿轮正反转示例」→「确认并校核传动轴」。9 个候选中 5 个入围，按质量选 Ø30 mm。试试「组合2怎么算的」「哪项最接近上限」，再把「组合2改为1.2倍」发到对话框。重新确认后，首选变为 Ø28 mm。

## 选择想试的设计任务

| 任务 | 如何开始 | 可以核对的结果 |
| --- | --- | --- |
| [矩形悬臂梁](docs/beam-guide.md) | 解析默认需求并确认 | 20、30、40 mm 三档中，最轻的达标项为 30 mm，下挠 0.4 mm |
| [自动生成方案](docs/planner.md) | 在对话中指定宽高范围和偏好 | [63 个截面](docs/selection63.html)中 13 个入围，可比较质量、刚度及折中方案 |
| [材料与截面联合选型](docs/portfolio.md) | 打开联合选型并确认 | [3 种材料与 5 种截面](docs/joint693.html)共 693 个候选，111 个入围 |
| [悬臂梁载荷组合](docs/load-cases.md) | 载入同时加载示例 | 231 个候选中，按独立工况入围 45 个，再加两组同时加载限制后剩 17 个 |
| [阶梯传动轴](docs/shaft.md) | 载入阶梯轴示例 | 初始 Ø28 mm，按 0.1 mm 细化后选 Ø26.6 mm |
| [功率与平键](docs/drive32.html) | 载入功率与平键示例 | 7.5 kW、1100 r/min，平键挤压限制使初始首选变为 Ø32 mm |
| [轴系联算](docs/rotor.md) | 打开轴系联算与三维有限元并确认 | A 端 6204，B 端 6004，九件装配。复核毛坯与带槽轴的位移差异 |

[传动轴界面](docs/shaft.png) · [联合选型界面](docs/combined.png) · [悬臂梁早期演示视频](docs/demo.webm) · [轴 STEP](docs/shaft28.step) · [组合 CSV](docs/shaft28.csv)

## 对话和计算如何配合

明确的参数修改由规则解析。遇到不完整或冲突的需求，先核对并补充输入。可选的[本机 Qwen3-4B](docs/local-model.md)帮助标注悬臂梁需求和组织已复算的推荐依据。传动轴页面支持分轮填写、改参和追问。模型权重与推理程序不随源码分发。

计算模块独立执行单位换算、约束筛选和几何导出。传动轴使用分段单位力法求位移，另用梁单元复核反力、位移、扭角和名义等效应力。查看未入围尺寸时，模型和下载文件跟随查看项，请先读核算单的结论。

## 复现与学习

- [从原题读懂代码](docs/learn.md)包含可运行的 Python 示例。[悬臂梁手册](docs/beam-guide.md)收录中文输入、模型回放、误差边界和报告恢复的完整操作。
- 运行 `.\run.cmd verify --fresh` 可在无第三方包的临时环境中验证离线流程。安装开发依赖后，运行 `.\run.cmd test` 检查代码，或按[验证记录](docs/validation.md)复现浏览器和 CAD 检查。
- 载荷系数、材料参数和许用应力均需自行核实。不同教学示例使用的载荷和筛选条件不同，请在相同条件下比较结果。
