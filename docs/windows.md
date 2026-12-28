# Windows 复现手册

[项目首页](../README.md) · [从原题读懂代码](learn.md) · [English](../README.en.md)

先在 PowerShell 切换到含 `run.cmd` 的项目根目录。请用本机的 Python 新建虚拟环境。虚拟环境是项目专用的解释器和包目录，复制旧电脑的 `.venv` 可能仍指向旧路径。

## 1　没有网络也能先跑的部分

已安装 Windows 64 位 Python 3.12 并带有标准库和 venv 模块即可。已有可用的项目环境时，跳过创建命令。若没有 `py` 启动器，用 `python --version` 核对 3.12，再运行 `python -m venv .venv`。

```powershell
py -3.12 -m venv .venv
.\run.cmd demo --review
.\run.cmd demo --review --confirm
.\run.cmd verify --fresh
```

预览应把 60 cm 转成 600 mm，200 GPa 转成 200000 MPa。确认后应选择 30 mm。最后一条命令在项目下另建带中文和空格的临时目录，创建连 pip 都没有的虚拟环境。先导出并复算原题 ZIP，预期推荐 30 mm、查看 40 mm。再用 `--previous` 沿用原包，把上限收紧到 0.2 mm，复算新包时应推荐 40 mm。最后检查随附文件，应看见 101 个位移点一致和「本轮所选检查全部通过」。此步骤不运行网页或 pytest。

若只需要手算、解析、导出或复算，到这里已可使用。PowerShell 中查看上条命令的退出码用 `$LASTEXITCODE`。0 表示成功。预览中有追问时仍可能返回 0，带 `--confirm` 时未消除的问题会阻止计算并返回 2。

## 2　选择安装范围

| 目的 | 文件 | 范围 |
|---|---|---|
| 只打开网页 | [requirements.txt](../requirements.txt) | Streamlit、Plotly 及其依赖，允许兼容版本 |
| 开发和测试 | [requirements-dev.txt](../requirements-dev.txt) | 增加 pytest 和浏览器检查用的 websockets |
| 重现本机版本 | [requirements-win312.lock](../requirements-win312.lock) | Windows x64、CPython 3.12 的 40 个固定版本，含开发工具，不含 pip |
| 三维有限元与装配 | [requirements-simulation.txt](../requirements-simulation.txt) | 在网页环境中增装 SciPy、Gmsh，沿用锁定版 NumPy。梁有限元、轴承与寿命初筛无需安装此项 |

wheel 是 Python 的预构建安装包，扩展名为 `.whl`。离线安装需要事先备好来自可信来源的兼容文件，项目不附带这些文件。把所需文件放在项目 `wheelhouse` 目录，直接放在这一层。不能只准备四个直接依赖，它们使用的其他包也要有。本机安装演练使用 pip 26.3。以下命令只访问本地安装包。

```powershell
.\.venv\Scripts\python.exe -m pip --isolated --disable-pip-version-check install --no-index --find-links .\wheelhouse --only-binary=:all: -r requirements-win312.lock
.\.venv\Scripts\python.exe -m pip --isolated --disable-pip-version-check check
.\run.cmd doctor
```

如将来在允许联网的机器上首次配置，可改用下列命令从配置的包源安装。两种安装方式任选一种。在已有其他版本的环境执行安装会调整包版本，建议在新环境操作。

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-win312.lock
```

`pip check` 检查已安装包的依赖关系。`doctor` 对照完整开发版本清单，显示实际解释器、缺包和版本差异。仅装网页依赖时可能缺少测试工具。清单不校验安装包来源、额外包或 Python 补丁版本。可用范围文件试验新版本，升级后重跑网页测试。

## 3　启动和停止

试用[轴系联算](rotor.md)时，打开本机网页并选择“轴系联算与三维有限元”。若要计算毛坯与带槽轴、导出多实体 STEP，请先关闭网页服务并安装仿真依赖。离线时在 install 后增加 `--no-index --find-links .\wheelhouse`，同时准备好上述三种包。

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-simulation.txt
.\.venv\Scripts\python.exe -m pip check
.\run.cmd rotor --confirm --tetra 1 --ask "三维复核结果"
```

双击项目根目录的 `run.cmd`，或执行 `.\run.cmd web`。保留窗口，浏览器手动打开 http://127.0.0.1:8501 。这里只监听本机回环地址，其他电脑无法用这个地址访问。按 Ctrl+C 停止，若批处理询问是否终止，输入 Y。端口被占用时改用 `.\run.cmd web --port 8502`，按提示更换地址。启动器关闭了自动监视，修改代码后重启。

启动器会临时切到项目根目录，结束后返回原目录。无需激活环境、修改 PATH、开放防火墙或调整 PowerShell 执行策略。相对导出路径以项目根目录为准。涉及复杂引号、百分号或 shell 特殊字符的中文输入，推荐直接粘贴到网页。PyCharm 可指定项目 `.venv\Scripts\python.exe`，运行 `demo.py` 或 `launcher.py`，工作目录选项目根目录。

## 4　分层验证

| 命令 | 什么时候用 | 实际执行内容 |
|---|---|---|
| `.\run.cmd core` | 回环受限或只安装了 pytest | 跳过 test_web.py 和 test_geometry.py，运行其余测试 |
| `.\run.cmd test` | 日常改完代码 | 运行全部 pytest，含 Streamlit AppTest |
| `.\run.cmd verify --clean --test` | 排查遗漏文件 | 复制清单中的源码、配置、测试和样例，沿用当前解释器运行 pytest |
| `.\run.cmd verify --clean` | 交付前 | 在副本里跑 pytest、数值与 ZIP 回放、随附文件复算 |
| `.\run.cmd verify --clean --browser` | 本机有默认安装位置的 Chrome | 在上述步骤中增加无头浏览器实测 |
| `.\run.cmd verify --clean --mixed` | 修改解析、排序或恢复代码后 | 附加 2,400 组乱序中文输入与多候选 ZIP 复算，限时 150 秒，可同时加 `--browser` |
| `.\run.cmd verify --wheelhouse .\wheelhouse --browser` | 已备齐本地 wheel，要验证重新安装 | 先验证空环境，再用调用方的 pip 把依赖安装至临时环境，核对版本并在新环境做完整验证 |

运行最后一条命令时，调用方只需要带有支持 `--python` 选项的 pip，无需先在原环境安装网页依赖。可去掉 `--browser`。本地安装限时 180 秒。pytest 限时 300 秒，数值与 ZIP 回放 120 秒，主流程 Chrome 180 秒，两种选型网页各 150 秒，打印 90 秒，各项样例检查 15 秒。失败时停在对应阶段，返回非零退出码。测试禁用第三方 pytest 插件自动加载，清除子进程的外部 pytest 参数和 Python 路径设置，使用项目内独立临时测试目录。复制模式全部在副本内检查随附文件。

### 故障定位

| 现象 | 如何缩小范围 |
|---|---|
| Missing .venv | 检查 `Test-Path .\.venv\Scripts\python.exe`。新机器从第 1 步开始 |
| 缺少 streamlit 或 pytest | 先用 `.\run.cmd doctor` 确认解释器和缺包，再按第 2 步安装 |
| 找不到匹配的发行包 | 对照报错的包名、版本、Python 3.12、Windows x64 和 wheel 标签。检查目录层级与依赖是否齐全 |
| 中文重定向后乱码 | 优先用启动器直接查看。直接运行脚本时加 `-X utf8`，读文件用 `Get-Content -Encoding UTF8`。旧版 PowerShell 管道可能重新编码 |
| pytest 停在 socketpair | 先跑 core，再在允许本机回环的环境执行 test。core 通过无法证明网页已通过 |
| 无头浏览器失败 | 先确认 test 通过，检查 Chrome 默认安装位置与 websockets 版本。根据最后一次「已显示」提示定位交互步骤 |
| 临时安装出现路径过长 | 把源码放在较短的本地路径，在新位置重新创建环境。不要复制虚拟环境 |

## 5　怎样记录一次复现

记录 Windows 架构、Python 与 pip 版本、使用的依赖清单、命令、退出码和通过数。核对原题 30 mm、0.2 mm 选 40 mm、0.1 mm 无解、恢复样例 ZIP 后推荐 30 mm 且查看 40 mm。单独标记是否实测 Chrome。

2026-12-27 在本机 Windows x64、CPython 3.12.16 下验证了空环境和本地离线重装。重装用的临时 wheel 来自项目已有的安装文件，逐文件核对安装记录中的 SHA-256，省略生成的入口脚本和环境外部扩展资源，测试结束即清理。它验证在新环境安装和运行这些版本的过程。原始发行包的可获取性、完整性和其他电脑上的安装仍待核实。

## 6　准备本地换机副本

在旧目录生成源码包，同名文件已存在时另选名称。保留命令输出的 SHA-256 摘要，换机后用 PowerShell 复核两个摘要是否一致，字母大小写可忽略。

```powershell
.\.venv\Scripts\python.exe -X utf8 -S source_pack.py copilot-source.zip
Get-FileHash -Algorithm SHA256 .\copilot-source.zip
```

用资源管理器将源码 ZIP 解压到一个新的空目录，再从第 1 步开始。源码 ZIP 仅供在本地迁移项目。网页「载入下载包」接收的是计算结果，例如 [beam40.zip](beam40.zip)。两种 ZIP 用途不同。

[source_pack.py](../source_pack.py) 的固定清单同时决定打包和干净目录复测的内容。源码包不含虚拟环境、安装包、Git 历史和进度日志。新增模块、测试或教程附件后记得补清单。相同文件字节产生相同 ZIP，换行改变也会改变摘要。摘要可用于核对复制过程，无法认证作者。对外分享前仍需逐项审阅文件内容及授权。
