# 整机轴系摩擦接触、瞬态热力与弹塑性

[项目首页](../README.md) · [轴系装配](rotor.md) · [预紧与配合](dynamics.md) · [局部热分析](advanced.md) · [四倍载荷教学示例](machine.zip)

整根阶梯轴、两个轮毂和两端等效内圈在同一个三维系统中求解。示例还包含两个隔圈实体区域。每处配合面独立判定压紧、开缝、黏着和滑移，温度随时间改变，卸载后保留塑性历史。

> 仅用于教学和设计比较。整机范围是项目中的传动轴系。未建机架、齿面、滚动体、键槽和紧固件细节。采用小变形、小滑移和准静态机械平衡，未求解高速转动、碰撞、磨损、疲劳裂纹或断裂。四倍载荷只用于数值演示，严禁据此超载试车。

## 从界面开始

按 [Windows 安装说明](windows.md) 创建环境。安装过完整三维仿真依赖的环境可直接使用。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-simulation.txt
.\run.cmd web
```

进入“轴系联算与三维有限元”，确认联算。选择 Ø30 mm、组合 2，进入“整机瞬态”。检查摩擦系数、过盈、预紧、热参数和材料，点“计算整机瞬态”。时间滑块可回看初装、加热加载和卸载散热。选择“四处摩擦界面”查看平键与摩擦的传矩分担，选择“温度与塑性历程”核对每步能量。可追问“哪里滑移”“瞬态温度”“有没有屈服”。

默认网格 2。将机械载荷倍率从 1 改为 4，重新计算。示例外圆功率为 48 和 32 W，初温 25 °C，加热 60 s 共六步，随后停止外热源并卸载散热 30 s。载荷倍率只放大当前组合的两处径向力和一对反向扭矩。初装夹紧与过盈保持，原始选型不会被改写。

| 默认教学示例 | 一倍载荷 | 四倍载荷 |
|---|---:|---:|
| 最高温度 °C | 34.997 | 35.298 |
| 末步最高温度 °C | 32.422 | 32.529 |
| 等效应力峰值 MPa | 60.48 | 200.38 |
| 最大累积等效塑性应变 % | 0 | 0.02502 |
| 累计摩擦热 J | 0.0201 | 0.2586 |
| 累计塑性转热 J | 0 | 0.2821 |

卸载至零外力后，装配过盈、约束、温度与塑性均可能留下变形。累积塑性应变反映不可逆材料历史，不等于轴端永久偏移。网格 4 计算可能需要数分钟。本机开发时四倍载荷加密得到约 0.01386% 最大累积塑性应变，明显低于粗网格。**局部塑性量尚未证明网格收敛**，应继续细化空间和时间离散并标定材料。

## 复算和导出

```powershell
.\run.cmd rotor --machine
.\run.cmd rotor --confirm --machine-zip baseline.zip
.\run.cmd rotor --confirm --load-scale 4 --ask "有没有屈服" --machine-zip overload.zip
.\run.cmd rotor --confirm --machine-grid 4 --steps 6 --duration 60 --cooling 30 --machine-zip fine.zip
```

下载 [示例 ZIP](machine.zip)，解压到项目目录下的 case 文件夹。先读 machine.html。history.csv 包含历程，joints.csv 汇总各界面，contact.csv 列出接触节点，reactions.csv 列出支承反力。peak.vtk 对应整段历程等效应力最大的时刻，last.vtk 对应末步。VTK 的 part_id 从 0 到 6 分别对应轴、A 内圈、B 内圈、轮毂 1、轮毂 2、A 隔圈、B 隔圈。界面量只在接触节点有意义。复算只使用输入，不读取旧结论。

```powershell
.\run.cmd rotor --previous case/input.json --motion-json case/motion.json --advanced-json case/advanced.json --cycle-json case/cycle.json --confirm --machine-zip repeat.zip
```

网页先在侧栏载入 input.json 并确认联算，再在“整机瞬态”中分别载入 motion.json、advanced.json 和 cycle.json。输出请使用新名称。网格等级与时间步数使用 cycle.json 中的值，进阶页的优化阈值和局部网格不参与整机求解。

## 模型说明

- **结构与约束**　扫掠八节点六面体，每单元八个积分点。内圈外径取轴承目录挡肩最小直径作为估算。隔圈与内圈共节点，初装压力由预紧模型的剩余夹紧力分布到环体两端，未模拟螺纹和预紧力的热松弛。两端内圈中心按已有轴承及机座刚度约束，留空为刚性。轮毂相对轴向平移受限，平键用剪切等效扭簧传矩。外力和扭矩施加在轮毂中面。无平键时需由接触传扭，游离或传扭不足可能无法静力平衡。
- **接触与耗散**　四个界面共用法向刚度密度和摩擦系数。轴承配合单独指定。法向压力取闭合量的正部乘以法向刚度，切向试应力由上步切应力和相对增量构成，超过 μp 则投影回库仑圆。只计受压时的不可逆滑移，摩擦热按耗散功在两面等分。滑移是加载增量引起的微滑，不含滚动摩擦功率。参考 [Abaqus 摩擦模型](https://docs.software.vt.edu/abaqusv2026/English/SIMACAEITNRefMap/simaitn-c-friction.htm)。
- **瞬态热力**　采用集中热容与后向欧拉积分。界面热导从开缝时的 5% 到 5 MPa 时的 100% 线性变化，超过后保持。内圈外侧按等效热导向环境散热，轮毂外圆和裸露轴身采用对流。外热源、摩擦热和指定比例的塑性功加热结构，温度通过热应变反馈力学。步内交替迭代，检查接触、平衡和热量收支。初装状态为时间零点，初装功未计入后续热量。参考 [接触传热与热生成](https://docs.software.vt.edu/abaqusv2026/English/SIMACAEITNRefMap/simaitn-c-thermalinteraction.htm)。
- **弹塑性**　全部实体采用同一组常数材料属性。小应变 J2 屈服、关联流动、线性等向硬化与径向返回。塑性增量为超出当前屈服面的试等效应力除以 3G + H。零硬化对应理想塑性。历史只在步内平衡后提交，未收敛即停止。参考 [FEniCS 塑性返回映射示例](https://comet-fenics.readthedocs.io/en/latest/demo/2D_plasticity/vonMises_plasticity.py.html)。

可用 `.\.venv\Scripts\python.exe -m pytest -q tests/test_rotor_machine.py` 复核材料切线、接触开闭、摩擦锥、热量、反力、扭矩分配和复算包。
