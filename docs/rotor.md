# 从轴承寿命到带键槽轴的有限元对照

先看[一页对照](shaft-case.pdf)，或下载 [HTML 演示](shaft-case.html) 后用浏览器打开。切换组合 2 的 Ø28.4、28.7、28.8 mm，观察两档带槽网格在限值附近怎样改变判断。演示直接读取内嵌的 60 条记录，不需要安装 Python。

[项目首页](../README.md) · [静力与齿轮输入](shaft.md) · [完整联算包](rotor-study.zip) · [九实体 STEP](rotor-30.step) · [60 条实体复核记录](rotor-review.csv)

两只齿轮装在一根轴上。让高载工况只运行 20% 的时间，为什么它仍然消耗了约 96% 的疲劳寿命？把轴径从 30 mm 减到 28.4 mm，哪些检查会首先改变结论？下面沿用直齿轮正反转算例，一步步核对。

> 所有参数均为教学示例，适用于理解方法与比较初步方案。未验证材料批次、实测载荷谱、缺口、装配公差、临界转速和工况可靠性，不能据此采购、制造或判定运行安全。

## 第一次运行

直接查看[示例 ZIP](rotor-study.zip) 时，解压后用浏览器打开 `report.html`。保留原始 ZIP 用于复算。`shaft.html` 是原静力核算单，单独列出刚性支点结果。

在项目目录打开 PowerShell。以下命令只使用 Python 3.12 标准库。第一条预览输入。核对运行占比、材料和单位后才加 `--confirm`。

```powershell
py -3.12 -X utf8 -S launcher.py rotor
py -3.12 -X utf8 -S launcher.py rotor --confirm --fine --ask "为什么不选6004" --ask "哪个组合最伤轴"
py -3.12 -X utf8 -S launcher.py rotor --previous docs/rotor-study.zip --confirm --edit "目标寿命改为18000小时" --zip longer.zip
py -3.12 -X utf8 -S launcher.py rotor --shaft docs/gear-kit.zip --confirm --shares 80,15,5
```

按[安装说明](windows.md)建好网页环境，运行 `.\run.cmd web`，点击页首的“轴系联算与三维有限元”。也可在启动器给出的本机地址后加 `?part=rotor`，或在阶梯轴页打开轴系联算。默认示例已填好，确认后从“联合选型”开始。参数改变时，旧下载会清除。查询“为什么不选6004”“哪个组合最伤轴”“支承刚度有什么影响”保留当前结果。可选本机模型负责组织已有证据，公式和筛选由程序执行。

如需 STEP、三维求解和下列命令，另装[仿真依赖](../requirements-simulation.txt)。首次安装会从包源下载软件。运行示例无需模型和付费接口。输出路径须为新文件。

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-simulation.txt
.\run.cmd rotor --confirm --step assembly.step --zip design.zip
.\run.cmd rotor --confirm --case 2 --solid 4 --vtk blank.vtk --comparison blank.csv
.\run.cmd rotor --confirm --case 2 --tetra 2 --vtk with-keyways.vtk --ask "三维复核结果"
.\run.cmd rotor --confirm --scan-assembly --comparison review.csv
```

`--solid` 选毛坯网格 2、4、6。`--tetra` 选装配轴单体网格 1、2。每次求解全部载荷组合，`--case` 选择显示和 VTK 对应的一组。`--view 32` 切换到已有候选，`--fine` 不改变查看项。`--scan` 检查联算细化前三档的中、细毛坯网格。`--scan-assembly` 最多取前六个入围轴径，各算两档毛坯与两档装配轴网格，止于各组均未超出两项限值的首个轴径。运行可能需要几分钟。结果只覆盖实际检查的直径。

## 先核对输入

- 轴承中心在 X = 0 和 300 mm，两段轴颈各长 18 mm、直径 20 mm，轮毂中心 X = 80 和 220 mm。轴功率 7.5 kW，转速 1100 r/min。载荷换算见[直齿轮受力图](gear-forward.svg)和[反向图](gear-reverse.svg)。
- 三组扭矩倍率为 1、1.6、−1.6，按顺序分配 70%、20%、10% 的运行时间。假设各段转速相同、空间载荷方向固定、每转一个弯曲循环。运行 12000 h 合计 792000000 转。正在评估的各组都要有正占比，总和为 100%。删除或新增组合时需同步修改占比。
- 静力门槛依旧有效。再检查支承柔度、两个轴承、同截面的累积损伤、轴向间距与轮毂壁厚。默认 9 档轴身直径中 5 档入围，按轴毛坯质量排序，首项 Ø30 mm。另可按轮毂位移或名义安全系数排序。没有联合入围项时仍可检查失败原因和梁结果。
- 原静力上限是两个轮毂测点的 **合位移** 0.15 mm 及两轮毂间 **相对扭角幅值** 0.25°。默认组合 2 的梁轮毂位移为 0.11681 mm，而梁节点最大值在 X = 150 mm，约 0.15062 mm。若真实要求针对整根轴，应另核沿轴最大值。

## 轴承为什么会分两种型号

按左右两支承的横向反力分别计算。第 i 组的纯径向载荷为 Pᵢ = √(Rᵧ² + R𝓏²)。wᵢ 是时间百分比除以 100。定速时 P = (ΣwᵢPᵢ³)^(1/3)，单套基本额定寿命 L₁₀h = 10⁶(C/P)³/(60n)。C、P 用 N，n 用 r/min。最不利静载比为 C₀ / max Pᵢ。内圈旋转，按开式深沟球轴承、脂润滑、无轴向力初选。

| 支点 | 等效载荷 N | 12000 h 初选 | 预计 L₁₀h | 改为 18000 h |
|---|---:|---|---:|---|
| A | 1198.75 | 6204 | 24656 h | 仍选 6204 |
| B | 1011.96 | 6004 | 15976 h | 改选 6204 |

A 端尝试 6004 时只有约 9611 h。增大轴身直径不会改变本模型里的支点反力。先核对转速、运行谱、安装空间及厂家额定值。孔径相同的合格型号依次按外径、宽度、代号排序。同时检查轴颈长度、挡肩、限速、外径和静载比。隔圈位于轴承内侧，厚度取轴颈与轴承宽度差的一半，教学最小值为 0.5 mm。直接贴肩时检查挡肩直径上下限。零反力段会提示另核最小载荷。

[NSK 滚动轴承手册](https://www.nsk.com/content/dam/nsk/am/en_us/documents/bearings-americas/Rolling-Bearings-for-Industrial-Machinery.pdf#page=28)及 [NTN 变载荷与寿命](https://www.ntnglobal.com/en/products/catalog/pdf/2203E_a04.pdf#page=4)可用于复核基本额定寿命。未计污染、润滑膜、温升、游隙、组合可靠度及冲击。目录仅包含下列 NSK 开式型号。请按实际后缀、润滑方式与最新版目录核对。表单另可录入一条自定义目录数据。

- 17 mm　[6003](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6003-apn.html) · [6203](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6203-apn.html)
- 20 mm　[6004](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6004-apn.html) · [6204](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6204-apn.html) · [6304](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6304-apn.html)
- 25 mm　[6205](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6205-apn.html) · [6305](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6305-apn.html)
- 30 mm　[6206](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6206-apn.html) · [6306](https://www.nsk.com/engineering/products/bearings/ball-bearings/deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/6306-apn.html)

## 重载时间加倍会怎样

查看 Ø30 mm、组合 2，打开“轴承与疲劳”。把预演占比设为 40%，点击“预演寿命与选型”。也可以问“组合2占比改为40%会怎样”。其余工况按原比例分配到 52.5% 和 7.5%。在总时长 12000 h 不变时，B 端保留原 6004 的 L₁₀h 约为 11482 h，重新初选变为 6204。轴的最大损伤 D 从约 0.15969 变为 0.31163。

图中的两条轴承曲线始终跟踪原型号，纵轴为目标时长除以基本额定寿命。第三条是轴的最大累积损伤。逐个检查 1% 到 99% 的整点，原 Ø30 mm 与两端原型号在本例中最多通过到 36%。该值仅适用于示例运行谱与筛选规则。只有点“将预演占比填回表单”并重新联算后，下载内容才更新。要维持某个工况的时间不变，请直接填写各组占比。

## 哪个工况最伤轴

对左右轴肩和两个轮毂截面分别计算。弯曲应力幅 σₐ 取旋转弯曲名义值乘弯曲缺口系数。每个稳态段内扭矩不变，等效均值 σₘ 取 √3 倍名义扭转剪应力幅值乘扭转系数。用 σₐ/(1−σₘ/Sᵤ) 做 Goodman 修正。对数坐标下连接 10³ 和 10⁶ 次两个 S–N 点，各段损伤为实际转数除以曲线寿命。先在同一个截面逐段相加，再比较四个截面的 D。采用 D ≤ 1 的教学门槛，按同一谱重复估算的小时数为目标小时数除以 D。

本例假定抗拉强度 520 MPa，两点为 320、160 MPa，缺口系数 1.5、1.25。Ø30 mm 的轮毂 1 最不利，三段损伤约为 0.00358、0.15349、0.00262，合计 0.15969。组合 2 占约 96.12%。**本例涉及低应力端外推**，对材料曲线十分敏感。需要实测长寿命数据。局部屈服、高应力端越界、纯稳定扭转无弯曲循环等情况会停止推荐。起停、换向过渡、扭矩脉动和载荷次序均未纳入。

可对照 [Iowa State 轴设计与 Goodman](https://www.engineering.iastate.edu/~gkstarns/me325/shafts_DET.pdf#page=1)、[Purdue 旋转弯曲与稳定扭矩示例](https://engineering.purdue.edu/ME352/files/final.reviewsol1b.pdf#page=11) 和 [USNA 累积损伤讲义](https://usna.edu/NAOE/_files/documents/Courses/EN380/Course_Notes/Ch12_Fatigue.pdf#page=6)。示例的曲线和系数是教学假设。

## 装配和有限元各检查什么

![示例装配爆炸视图与零件清单](rotor.png)

“装配设计”显示阶梯轴、两个轴承外包络、两个隔圈、两个轮毂、两根平键。模型使用名义尺寸和半键高，轴开两处键槽，轮毂开贯通槽。生成 STEP 时，用 [Gmsh / OpenCASCADE](https://gmsh.info/doc/texinfo/) 布尔切除，导出前后检查闭合与各实体净体积，再分割接触面核对重叠体积。仅检查名义几何。轴承没有内部滚动体，轮毂没有轮齿，未设计锁紧件、装拆顺序、配合、公差、圆角与预紧。STEP 保存多实体几何，零件名称和尺寸另见 `parts.csv`。

| 模型 | 网格与边界 | 主要用途 |
|---|---|---|
| 梁 | 双平面 Euler–Bernoulli 梁和扭转单元，每段 1、2、4 或 8 个单元 | 与独立柔度积分核对反力、变形、扭角、名义应力及能量 |
| 毛坯 | 扫掠 Hex8，2 × 2 × 2 高斯积分，未开槽 | 对比实体与梁的轮毂运动，观察网格细化 |
| 装配轴 | 从同一套轴几何剖分，直边 Tet10，四点积分，保留已设置的键槽 | 观察固定角位置下开槽轴的变形和应力分布 |

支承径向刚度留空时刚性支承，填入时两个横向方向均采用该刚度，单位 N/mm。两端可以不同。三维载荷与约束通过截面拟合的轴线平动和扭转传递，左端另约束平均轴向位移和绕轴转动以去掉刚体自由度。各组合共用一次刚度矩阵分解。检查残差、支承反力、应变能与外力功。位移单位 mm，角度为度，单元中心 von Mises 应力单位 MPa。变形倍率只影响显示。

两类实体均只求解单根轴，不求解接触、齿轮啮合、轴承内部或整机动态响应。槽端与直角轴肩处的局部应力依赖网格。四面体的圆面直边近似会造成体积偏差，偏差超过 5% 时停止。这是本程序的网格检查，不代表位移或应力误差小于 5%。毛坯限制 19000 节点、16500 单元，装配轴限制 15000 节点、9800 单元，超过时选较粗网格。若内存紧张先运行梁模型并关闭其他大型程序。

[梁单元推导](https://teachbooks.tudelft.nl/computational-modelling/structural_linear/euler_bernouilli.html) · [六面体插值与积分](https://docs.software.vt.edu/abaqusv2026/English/SIMACAETHERefMap/simathe-c-solidisoquadhex.htm) · [四面体形函数与积分](https://docs.software.vt.edu/abaqusv2026/English/SIMACAETHERefMap/simathe-c-tritetwedge.htm) · [VTK 二次四面体节点顺序](https://vtk.org/doc/nightly/html/classvtkQuadraticTetra.html)

![毛坯与带键槽轴有限元结果对照](rotor-solid.png)

## 复核细化后的直径

点击“按 0.1 mm 逐档联算”。22 到 40 mm 范围共有 181 档，117 档入围。仅按原静力条件，28.2 mm 通过，但疲劳损伤约 1.217。加入轴承、疲劳与装配条件后，最轻档为 28.4 mm，D 约 0.963。继续点“同时复核毛坯与装配轴”。下表取[原始 CSV](rotor-review.csv)的组合 2，单位 mm。三组载荷和扭角均在表内。

| 轴径 | 梁 | 毛坯中 | 毛坯细 | 装配轴标准 | 装配轴加密 |
|---:|---:|---:|---:|---:|---:|
| 28.4 | 0.14539 | 0.15337 | 0.15080 | 0.15870 | 0.15574 |
| 28.5 | 0.14336 | 0.15128 | 0.14874 | 0.15648 | 0.15365 |
| 28.6 | 0.14137 | 0.14922 | 0.14671 | 0.15419 | 0.15160 |
| 28.7 | 0.13941 | 0.14719 | 0.14472 | 0.15205 | 0.14955 |
| 28.8 | 0.13749 | 0.14520 | 0.14276 | 0.14987 | 0.14733 |

Ø28.6 在两档毛坯上都未超限，但带槽轴两档都超过 0.15 mm。Ø28.7 的两档装配轴网格给出不同判定。Ø28.8 是本次扫描中四档均未超限的首项，最小余量只有约 0.00013 mm。此时先检查边界条件和网格收敛，不能把最后几位当作制造余量。两种模型还有载荷分布和离散差别，不能将全部差值归因于键槽。不同软件版本的网格也可能略有变化。

如需继续比较，点击加入候选，核对后再次确认。原始 Ø30 mm 仍可查看。“下载与复算”的 ZIP 包含输入、联合报告、原静力报告、各组合梁节点、当前组合梁 VTK、轴承和损伤明细，入围项另有装配剖面和清单。**三维报告数据、实体 VTK 和 STEP 分别下载**。ZIP 重载会重新计算并比对，若想改数值请单独编辑和导入 `input.json`。这项检查只能判断文件能否复现，不能证明文件来源。

## 自己重跑交叉验证

```powershell
.\.venv\Scripts\python.exe -X utf8 -S rotor_audit.py frames --seed 128000000 --cases 20
.\.venv\Scripts\python.exe -X utf8 -S rotor_audit.py life --seed 130000000 --cases 20
.\.venv\Scripts\python.exe -X utf8 -S rotor_regression.py grid --cases 5
.\.venv\Scripts\python.exe -X utf8 -S rotor_regression.py package --cases 5
.\.venv\Scripts\python.exe -X utf8 rotor_regression.py assembly --cases 3
.\.venv\Scripts\python.exe -X utf8 rotor_regression.py solid --cases 4
.\.venv\Scripts\python.exe -X utf8 rotor_regression.py tetra --cases 3
.\.venv\Scripts\python.exe -X utf8 rotor_verify3d.py --level 6 --cases 1
.\.venv\Scripts\python.exe -X utf8 browser_check.py --rotor --simulation
```

最后五条需要仿真依赖，浏览器联测另需本机 Chrome 和网页环境。随机测试遇到差异会打印可单独重跑的种子。覆盖分段累积、组合逆序、尺寸逐档对照、报告重建、STEP 回读、互等功、叠加和几何相似变换。验证记录见[复核说明](validation.md)。
