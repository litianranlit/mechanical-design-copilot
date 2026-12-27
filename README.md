# Mechanical Design Copilot

[English](README.en.md) · [下载源码 ZIP](https://github.com/litianranlit/mechanical-design-copilot/archive/refs/heads/main.zip) · [Windows 安装](docs/windows.md) · [验证记录](docs/validation.md)

用中文描述悬臂梁或阶梯轴的设计要求，核对参数后比较候选尺寸。可以追问某个方案为什么被淘汰，旋转三维模型，或下载可复算的核算单和 CAD 文件。网页在本机运行，支持离线计算。语言模型可选，无需 API 密钥。

**为什么同一根轴在正转和反转时会弯得不一样？** 下面的中间轴上装有两只直齿轮。扭矩换向后，橙色切向力反向，绿色分离力仍指向远离配对轮的一侧。在这组假设下，Ø30 mm 轴身的最大轮毂合位移由 0.117 mm 变为 0.061 mm。

![正向传递 104.174 N·m 时，两个轮的切向力和径向分离力](docs/gear-forward.svg)

[对照反向受力图](docs/gear-reverse.svg) · [查看网页效果](docs/gears.png) · [下载完整设计示例](docs/gear-kit.zip) · [手算步骤](docs/shaft.md)

> 仅用于静力教学和方案初筛。示例参数为教学假设。轴实体是未开槽毛坯，平键另行导出。未验证疲劳、应力集中、振动、齿面与齿根强度、配合及制造公差，不能据此判断生产或运行安全。

## 五分钟试用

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

[传动轴界面](docs/shaft.png) · [联合选型界面](docs/combined.png) · [悬臂梁早期演示视频](docs/demo.webm) · [轴 STEP](docs/shaft28.step) · [组合 CSV](docs/shaft28.csv)

## 对话和计算如何配合

明确的参数修改由规则解析。遇到不完整或冲突的需求，先核对并补充输入。可选的[本机 Qwen3-4B](docs/local-model.md)帮助标注悬臂梁需求和组织已复算的推荐依据。传动轴页面支持分轮填写、改参和追问。模型权重与推理程序不随源码分发。

计算模块独立执行单位换算、约束筛选和几何导出。传动轴使用分段单位力法求位移，另用梁单元复核反力、位移、扭角和名义等效应力。查看未入围尺寸时，模型和下载文件跟随查看项，请先读核算单的结论。

## 复现与学习

- [从原题读懂代码](docs/learn.md)包含可运行的 Python 示例。[悬臂梁手册](docs/beam-guide.md)收录中文输入、模型回放、误差边界和报告恢复的完整操作。
- 运行 `.\run.cmd verify --fresh` 可在无第三方包的临时环境中验证离线流程。安装开发依赖后，运行 `.\run.cmd test` 检查代码，或按[验证记录](docs/validation.md)复现浏览器和 CAD 检查。
- 载荷系数、材料参数和许用应力均需自行核实。不同教学示例使用的载荷和筛选条件不同，请在相同条件下比较结果。
