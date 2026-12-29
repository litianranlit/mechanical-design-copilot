# Mechanical Design Copilot · 机械设计助手

用中文描述悬臂梁或传动轴需求，确认参数后比较尺寸、检查约束，并导出三维模型与计算报告。项目在本机运行，Python 负责计算，可选的本地 Qwen3-4B 辅助理解输入和解释结果。

**[一页项目介绍 PDF](docs/shaft-case.pdf)** · [离线交互演示](docs/shaft-case.html) · [原始数据](docs/rotor-review.csv) · [安装](docs/windows.md) · [English](README.en.md)

![直齿轮传动轴示意图，支承跨距 300 mm，两个轮毂的中心距左支承 80 和 220 mm](docs/shaft-layout.svg)

## 梁模型通过的轴径，三维复核也能通过吗？

在 7.5 kW、1,100 r/min 的直齿轮教学算例中，按 0.1 mm 步长检查 **181 档轴径**。结合轮毂位移、轴承寿命、疲劳损伤及装配约束，117 档入围。按轴毛坯质量排序，最轻的 Ø28.4 mm 在三维复核中超出了 **0.15 mm** 的轮毂合位移限值。

| 轴径 | 梁模型 | 带槽轴标准网格 | 带槽轴加密网格 | 组合 2 的判断 |
| --- | ---: | ---: | ---: | --- |
| Ø28.4 mm | 0.14539 | 0.15870 | 0.15574 | 两档带槽轴都超限 |
| Ø28.7 mm | 0.13941 | 0.15205 | 0.14955 | 两档网格判定不同 |
| Ø28.8 mm | 0.13749 | 0.14987 | 0.14733 | 两档均未超限，余量很小 |

表内位移单位为 mm。扫描 5 档轴径、3 组载荷和 4 档实体网格，共 [60 条复核记录](docs/rotor-review.csv)。Ø28.8 mm 是本次扫描中四档网格下位移和相对扭角均未超限的首项。最小位移余量仅约 0.00013 mm，仍需检查网格和边界条件。几何、载荷分配和离散方式均有差异，无法把偏差全部归因于键槽。

**免安装演示**　打开 [HTML 文件](docs/shaft-case.html)，在 GitHub 上点 **Download raw file**，用浏览器打开下载的文件。保持组合 2，依次切换 28.4、28.7、28.8 mm。页面回放内嵌数据，可断网使用。选择“打印当前页”可保存所选组合。

[复算步骤与假设](docs/rotor.md) · [九实体装配 STEP](docs/rotor-30.step) · [爆炸图](docs/rotor.png) · [三维有限元结果](docs/rotor-solid.png) · [示例输入与报告](docs/rotor-study.zip)

## 怎么复算

在 Windows PowerShell 中进入[源码](https://github.com/litianranlit/mechanical-design-copilot/archive/refs/heads/main.zip)所在目录。以下两步只用 Python 3.12 标准库，先预览，再确认并细化。输出的初选结果与三维复核分开给出。

```powershell
py -3.12 -X utf8 -S launcher.py rotor
py -3.12 -X utf8 -S launcher.py rotor --confirm --fine --ask "哪个组合最伤轴"
```

**使用本机网页**　在 Windows x64 上安装 Python 3.12 后，在含 `run.cmd` 的文件夹运行以下命令。第二步从包源安装依赖。已有项目环境时只需执行最后一条。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-win312.lock
.\run.cmd web
```

在“轴系联算与三维有限元”确认联算，先看原始 9 档中的首选 Ø30 mm，再点“按 0.1 mm 逐档联算”。试问“组合2占比改为40%会怎样”，观察轴承重新选型和疲劳损伤变化。预演不会改写原始工况。

<details>
<summary>安装可选的仿真依赖，重新计算上面的 60 条对照数据</summary>

在已建好网页环境的目录运行下列命令。请使用新的 CSV 文件名，以免覆盖已有结果。复算可能需要数分钟。不同网格库版本的结果可能略有差异。

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-simulation.txt
.\run.cmd rotor --confirm --scan-assembly --comparison review.csv
```

[试算与停止条件](rotor_review.py) · [Hex8 毛坯求解器](rotor_solid.py) · [Tet10 带槽轴求解器](rotor_tetra.py) · [验证记录](docs/validation.md)

</details>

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

## 进一步分析

| 想解决的问题 | 方法与算例 |
| --- | --- |
| 正反转时弯曲为什么不同？ | [齿轮受力](docs/shaft.md) · [正转](docs/gear-forward.svg) · [反转](docs/gear-reverse.svg) · [算例](docs/gear-kit.zip) |
| 预紧和配合如何影响振动？ | [接触、预紧和振动](docs/dynamics.md) · [降阶模型示例](docs/motion.zip) |
| 怎样在减振和质量之间取舍？ | [局部热接触与迭代选点](docs/advanced.md) · [坎贝尔图](docs/campbell.png) · [温度剖面](docs/thermal.png) · [迭代记录](docs/advanced.zip) |
| 卸载后是否仍有塑性累积？ | [整机轴系摩擦与瞬态热力](docs/machine.md) · [四倍载荷示例](docs/machine.zip) |
| 塑性峰值是否收敛？ | [一次网格](docs/adaptive.md) · [24 段](docs/adaptive.zip) · [32 段](docs/adaptive32.zip) · [二次曲面](docs/quadratic.md) · [时间与周向](docs/quadratic.zip) · [分方向](docs/quadratic-adaptive.zip) · [五轮记录](docs/quadratic-five.zip) |

**一个尚未解决的问题**　单独的四倍载荷算例中，二次网格第五轮相对第四轮的塑性应变体积积分只变化约 0.008%，局部峰值仍变化约 14.88%。局部峰值尚未收敛。

## 对话和计算如何配合

明确的参数修改由规则解析。遇到不完整或冲突的需求，先核对并补充输入。可选的[本机 Qwen3-4B](docs/local-model.md)帮助标注悬臂梁需求和组织已复算的推荐依据。传动轴页面支持分轮填写、改参和追问。模型权重与推理程序不随源码分发。

计算模块独立执行单位换算、约束筛选和几何导出。传动轴使用分段单位力法求位移，另用梁单元复核反力、位移、扭角和名义等效应力。查看未入围尺寸时，模型和下载文件跟随查看项，请先读核算单的结论。

> 仅用于教学和方案初筛。示例载荷谱、材料曲线与缺口系数为教学假设。轴承按单套纯径向载荷初选，疲劳估算包含外推。单轴实体分析只求解轴本体，整机瞬态另含轮毂和等效支承。接触、振动与配合模型仍需实测校核，未核算齿面、齿根强度及制造公差，不能据此判断生产或运行安全。

## 复现与学习

- [从原题读懂代码](docs/learn.md)包含可运行的 Python 示例。[悬臂梁手册](docs/beam-guide.md)收录中文输入、模型回放、误差边界和报告恢复的完整操作。
- 运行 `.\run.cmd verify --fresh` 可在无第三方包的临时环境中验证离线流程。安装开发依赖后，运行 `.\run.cmd test` 检查代码，或按[验证记录](docs/validation.md)复现浏览器和 CAD 检查。
- 载荷系数、材料参数和许用应力均需自行核实。不同教学示例使用的载荷和筛选条件不同，请在相同条件下比较结果。
