# 轴毂热接触、转子临界转速与自动迭代

[项目首页](../README.md) · [基础轴系](rotor.md) · [配合与预紧参数](dynamics.md) · [示例 ZIP](advanced.zip) · [验证记录](validation.md)

在同一设计上看三个问题。发热后哪些位置仍在传递压力？旋转会让横向模态如何分裂？为了降低工作振幅，需要接受多少质量增加？

> 教学与方案比较工具。每处配合独立建模，热分析单向传给局部结构，旋转系统采用冷态接触切线。计算无法确定整机允许转速、疲劳寿命修正、装配公差或安全工作范围。实际设计需要材料、接触、支承、阻尼和热边界的试验数据。

## 在网页中试一次

先按 [Windows 安装说明](windows.md) 创建项目环境，在项目根目录运行以下命令。三维热接触使用 NumPy 和 SciPy，已有三维仿真环境可直接使用。示例无需联网推理。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-simulation.txt
.\run.cmd web
```

1. 打开“轴系联算与三维有限元”，保留直齿轮示例。确认联算后，选择 Ø30 mm 和组合 2，进入“热接触与优化”。
2. 点“计算热接触与临界转速”。切换轮毂与场量，可旋转剖开的温度场或单元中心等效应力图。周向展开图显示界面压力。
3. 将直径过盈量从 16 μm 改为 −20 μm 并重算。此时局部接触面张开，查看开缝与受压范围。把过盈恢复为 16 μm。将轮毂 1 发热量改为 0 W，比较热点与压力变化，再恢复为 48 W。
4. 打开“坎贝尔图与临界转速”，放大首个交点。点线标记工作转速，斜虚线表示每转一次的同步激励，橙色底纹标出超过轴承目录限速的理论区间。
5. 将目标设为“减振优先”，接触网格为 4，预算为 5 轮。点“自动迭代优化”。查看每轮的选点方式、控制振幅的组合、淘汰原因、相邻网格复核。点击“将推荐项带入当前设计”后还需重新计算。输入发生改变会撤下旧结果。
6. 可追问“热平衡”“临界转速是多少”“自动优化结果”。若预紧设置导致端面不再夹紧，保留局部热接触结果，暂停旋转分析及优化。先恢复夹紧，再继续复算。

## 读懂默认示例

![局部温度、沿周向展开的界面压力和热平衡](thermal.png)

两处局部模型的外圆分别发热 48 和 32 W，环境与两端轴截面为 25 °C。第一处局部最高约 38.21 °C，轴端导走约 45.22 W，外圆对流散去约 2.78 W。第二处最高约 33.80 °C。若发热量、导热系数和边界条件未经标定，这些数值只能用于比较模型。

![坎贝尔图、同步交点与目录限速](campbell.png)

计入等效盘倾转惯量后，静止时的一对低阶频率约为 396.63 Hz。转动时，反向、正向涡动的两个同步交点约为 23449 和 24156 r/min。基础振动页采用另一套无陀螺的横向模型，扫频样本峰值约为 24030 r/min。交点是频率关系，真实响应还受激励方向、大小和阻尼影响。**上述三个位置均高于示例轴承 17000 r/min 的目录限速，不可据此试车。**

随附 [五轮减振算例](advanced.zip) 采用高斯过程选点，未启用可选语言模型。以下数据取各载荷组合中的最不利结果。

| 已核对项 | 原查看项 | 本轮推荐 |
|---|---:|---:|
| 轴径 mm | 30 | 40 |
| 直径过盈 μm | 16 | 40 |
| 轴毛坯质量 kg | 1.654 | 2.871 |
| 工作转速下最大振幅 μm | 0.007545 | 0.002418 |
| 局部峰压 MPa | 11.64 | 24.03 |

本次降低工作振幅的代价是轴毛坯增加约 1.217 kg，配合面压强上升。推荐项的接触网格从 4 加密至 6 后，峰压由 24.033 变为 24.027 MPa，单元中心应力峰值由 63.20 变为 67.49 MPa。两档均满足示例阈值，仍需进一步检查网格收敛，尤其是边缘应力。改用“轻量优先”时，可以保留更轻的原方案。

## 命令行与复算

先预览并确认。输出文件须使用新名称。参数 `--watts1`、`--watts2` 是外圆总发热功率，`--ambient` 为环境及轴段两端温度。运行迭代需要 `--optimize`。

```powershell
.\run.cmd rotor --advanced
.\run.cmd rotor --confirm --advanced --ask "临界转速是多少" --advanced-zip baseline.zip
.\run.cmd rotor --confirm --fit-um -20 --watts1 60 --contact-grid 6 --advanced-zip hot.zip
.\run.cmd rotor --confirm --optimize --goal 减振优先 --rounds 5 --advanced-zip search.zip
```

可加 `--ai` 让本机 Qwen 从第二轮的三个候选中选一个。没有模型时仍可以运行。模型选点或数值库差异可能改变迭代路径。

将 [示例](advanced.zip) 解压到项目下的 `case` 文件夹。先打开 `advanced.html`。两份 VTK 包含原查看项的位移、温度、界面压力、开缝以及单元中心等效应力。界面量只在接触节点有意义，其他节点填零。可用 ParaView 按 part_id 区分轴段和轮毂。CSV 分别给出界面节点、热平衡、坎贝尔曲线、同步交点、试算轮次与相邻网格复核。

```powershell
.\run.cmd rotor --previous case/input.json --motion-json case/motion.json --advanced-json case/advanced.json --confirm --optimize --advanced-zip repeat.zip
.\run.cmd rotor --previous case/winner/input.json --motion-json case/winner/motion.json --advanced-json case/advanced.json --confirm --advanced-zip winner.zip
```

首条命令从原查看项重新搜索。第二条复算推荐项当前组合。只有存在推荐项时才会写入 winner 文件夹。网页复算时，先在轴系侧栏导入 input.json 并确认联算，再在“热接触与优化”页分别导入 motion.json 和 advanced.json。

## 求解方法与适用范围

**三维网格和热边界**　每处轮毂和等宽轴段使用两套独立的八节点六面体网格，完整圆周，2 × 2 × 2 高斯积分。等级 n 取 2、4、6，周向为 4n 段，轴向 n 层。界面按圆柱名义面积分摊，端点取半权。轮毂外圆均匀发热并对流，轴段两端恒温，其他外表面绝热。界面热导包含等效传热路径，保持常数。先求稳态节点温度，再积分各向同性热应变 α(T − T₀) 引起的等效节点力。未考虑开缝对热导的反馈、瞬态升温及不同材料。方法参考 [Abaqus 顺序热应力分析](https://docs.software.vt.edu/abaqusv2026/English/SIMACAEANLRefMap/simaanl-c-thermstressanal.htm)。

**接触非线性**　两物体小应变线弹性、光滑圆柱面、小滑移、法向只压不拉。局部轴段两端的平均横向平动受约束，轮毂两端截面平分径向外力。约束轮毂整体倾斜并消除自由轴向平移和扭转，轮毂整体横移由接触平衡确定。以配合半径方向的初始闭合量和两实体相对位移求当前闭合量，压力等于法向刚度密度乘以其正部。消去实体弹性自由度后，对界面法向力作活动集迭代，核对压力非负、开缝非负、开闭互补、合力及平衡残差。未计算切向摩擦、键槽、实际轮齿及完整装配变形。参考 [法向压力与闭合量](https://docs.software.vt.edu/abaqusv2026/English/SIMACAEITNRefMap/simaitn-c-normalinteraction.htm)。

**陀螺临界速度**　前一阶段的双平面梁和两处轮毂平移自由度加上等效盘的倾转惯量、反对称陀螺矩阵 G。盘的倾角跟随轴斜率，平键和附加质量按同一环形盘分布。扫速下求解无阻尼涡动频率并按大小排序，交叉时不跟踪模态身份。同步交点直接解 Kq = Ω²(M − iG)q，检查原坐标残差，按轮毂有向轨迹面积标注方向。工作点振幅另用含模态阻尼的复数动力刚度计算。临界间隔为前八个交点中最近者与工作转速的绝对差除以工作转速。支承与配合切线取冷态定值，未计轴体分布陀螺、非线性碰摩或高速材料变化。参考 [ROSS 盘单元](https://ross.readthedocs.io/en/stable/references/generated/elements/ross.DiskElement.html) 和 [坎贝尔图](https://ross.readthedocs.io/en/latest/user_guide/tutorial_analyses_part_1.html)。

**自动迭代**　以通过原轴系联算的轴径和离散过盈量构成候选池。过盈量包括当前值、上下各 8 μm 及 0、4、8、12、16、24、32、40 μm，裁剪至输入范围并去重。首轮计算当前项，高斯过程采用归一化坐标、平方指数核及后验均值减 1.25 倍标准差的选点规则，平衡目标与探索机会。可选语言模型只返回候选编号，无法修改力学计算或阈值。目标依次可选质量最小、最坏工作振幅最小或最小临界间隔最大。同分时优先降低接触峰压。全部载荷组合都检查温度、压力、受压比例、单元中心等效应力与工作点临界间隔。按目标排序，另用相邻网格复核，失败则继续下一项。网格 6 用 4 交叉核对。限于试算预算，不能保证全局最优。尚未把带槽整轴三维对照、温度修正疲劳、制造和公差设为本轮筛选条件。选点思路参考 [Srinivas 等关于高斯过程优化的论文](https://infoscience.epfl.ch/entities/publication/477e2f6e-908f-4770-b799-0f0b26436dec)。

## 本机验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_rotor_advanced.py
.\.venv\Scripts\python.exe rotor_advanced_audit.py heat --level 4 --cases 10
.\.venv\Scripts\python.exe rotor_advanced_audit.py spin --level 4 --cases 10
.\.venv\Scripts\python.exe browser_check.py --rotor --simulation
```
