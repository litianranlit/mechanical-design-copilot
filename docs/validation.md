# 设计结果怎样复核

[项目首页](../README.md) · [传动轴与齿轮](shaft.md) · [悬臂梁载荷组合](load-cases.md) · [安装与排错](windows.md)

## 先复现一个固定算例

在项目根目录用 Python 3.12 运行。以下步骤使用标准库，无需网络、网页依赖或模型文件。

```powershell
py -3.12 -X utf8 -S design_examples.py
py -3.12 -X utf8 -S shaft_bundle.py docs/gear-kit.zip
py -3.12 -X utf8 -S shaft_elements.py docs/gears30.html
py -3.12 -X utf8 -S launcher.py shaft --previous docs/gear-kit.zip --confirm --ask "组合2怎么算的" --fine
```

第一条命令从固定输入重新生成并逐字节检查 16 个示例文件。第二条应恢复组合 2、Ø30 mm 轴身。第三条对 9 个轴径、3 组载荷各检查 10 项，共 270 个值。最后一条显示载荷和筛选结果，0.1 mm 网格的最轻入围尺寸为 Ø28.2 mm。命令行的细化建议不会改写输入文件。

## 哪些结果可以互相对照

| 检查对象 | 对照方法 | 可以发现的差异 |
| --- | --- | --- |
| 轴受力与位移 | [单位力法](../shaft.py)、[分段曲率积分](../shaft_audit.py)、[梁单元刚度法](../shaft_elements.py) | 支点与轮毂编号、弯曲方向、分段刚度、扭角换算和峰值名义等效应力 |
| 直齿轮受力 | 用节圆接触点和实际力的叉积回算转矩，用径向与切向分量反求工作压力角 | 正反转、四种配对轮方向和力矩单位 |
| 悬臂梁同时加载 | [重建各段弯矩并分段数值积分](../combined_audit.py) | 各载荷贡献、总下挠、应力和组合筛选 |
| 加密尺寸网格 | [对全部档位直接枚举](../design_invariants.py) | 可行区间端点、无解、最轻和刚度优先等目标 |
| 文件一致性 | 从原始核算单重新计算、重建 ZIP 内容，按字节比较 | 查看项和推荐项混淆、混入其他输入的文件、漏项 |
| 三维几何 | [STEP 文件回读](../shaft_cad_check.py)、STL 边配对与体积复核 | 尺寸偏差、体积偏差、实体未闭合 |

用不同求解方法对照时，输入和物理假设仍然相同。结果一致只能说明相关算法在受测范围内相符。计算不含实体接触、键槽与圆角局部应力、疲劳、振动和制造误差，不能用于工程放行。示例用的力、材料和许用值均为教学假设。

## 在自己的电脑复跑

已按[安装手册](windows.md)创建虚拟环境后，可按需要选择检查。浏览器检查需要 Windows 上安装 Chrome，独立 CAD 回读使用另装有 Gmsh Python 模块的解释器。正常运行网页不需要 Gmsh。

```powershell
.\run.cmd verify --fresh
.\run.cmd test
.\run.cmd verify --clean --browser --mixed
.\.venv\Scripts\python.exe -X utf8 -S design_invariants.py all --cases 2
.\.venv\Scripts\python.exe -X utf8 -S design_invariants.py gears --seed 96432000 --cases 16
.\.venv\Scripts\python.exe -X utf8 -S design_invariants.py fine_gears --seed 125000000 --cases 48
.\.venv\Scripts\python.exe -X utf8 -S design_invariants.py bundle --seed 111200000 --cases 4
```

`fine_gears` 从一个已知轴径的响应出发，将若干约束调到临界值附近。每个样本都有 3 组载荷和 40 个待查轴径。程序逐一计算 120 行，再核对快速筛选给出的首选、入围档数和可行区间。上面的 48 组覆盖 3 种目标和 16 种配对轮方向组合。输出中的 `feasible` 是至少有一档入围的样本数，`rows` 是逐档计算的载荷组合总行数。

如需追查差异，使用报出的模式与种子，设 `--cases 1` 单独运行。每次只变一个输入有助于定位原因。随机检查以合成数据覆盖边界、无解和反向载荷，不能推断现实零件的失效率。

## 已做过的复验

以下为同一台 Windows x64 电脑上的本机记录。环境版本见[锁定清单](../requirements-win312.lock)。不同批次使用不同快照，数量分开列出。

- 2026-12-28，匿名下载[公开版 9a86072](https://github.com/litianranlit/mechanical-design-copilot/commit/9a86072981f9fd53beeb713dc91de3e74dc1c51f)的 GitHub 源码归档，核对 154 个文件和内层齿轮设计包。重新安装后 1,886 项 pytest、6,000 组数值检查、2,400 组中文回放、浏览器和打印检查通过。同一提交另做 24,576 组齿轮轴临界值检查，共 2,949,120 行，6,654 组有解。可用上面的 `fine_gears` 命令将样本数改成 24576 复跑。
- 2026-12-28，[整包版 31a9c06](https://github.com/litianranlit/mechanical-design-copilot/commit/31a9c069b5f0dad1fabc931198d1971a1887f212)的 150 个文件从源码 ZIP 解压，在空环境中从本地安装 40 个 PyPI wheel。1,871 项 pytest、6,000 组数值检查、2,400 组中文算例回放、Chrome 下载与恢复、窄屏和打印检查通过。GitHub 归档另做了无第三方依赖的复算。
- 直齿轮检查用种子 96432000 起的 20,480 组输入，共 246,129 行。另用种子 111200000 起的 32,768 组设计回放整包，覆盖 262,144 个文件。
- 使用 Gmsh 4.13.1 的 OpenCASCADE 接口检查 350 个轴 STEP，核对闭合性、体积、表面积、形心与包围盒。另从[齿轮整包](gear-kit.zip)读回 Ø30 mm 轴和平键，两者均可生成体网格。早期 [30 mm 梁](beam30.step)与 [40 mm 梁](beam40.step)也通过实体、尺寸和体网格回读，体积为 360,000 和 480,000 mm³。其他 CAD 软件、制造公差与装配需另验。
