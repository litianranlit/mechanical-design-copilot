# 跟着一根悬臂梁读代码

[项目首页](../README.md) · [Windows 环境与故障排查](windows.md) · [English](../README.en.md)

**要回答的问题**　20、30、40 mm 三种现成高度，哪一种能让自由端下挠不超过 0.5 mm，同时质量最小？

先在项目根目录运行 `.\run.cmd demo --review`。检查数值与方向后运行 `.\run.cmd demo --review --confirm`。若想跟着代码走，在 PowerShell 输入 `.\.venv\Scripts\python.exe -X utf8 -S`，下面各节共用同一个 Python 会话。只输入 `>>>` 后面的部分，下一行是预期结果。最后输入 `exit()` 返回 PowerShell。

## 一　把原文变成可以核对的输入

在 [demo.py](../demo.py) 找到原题 `PROMPT`。函数 `parse_requirement` 返回草稿 Draft，草稿把数值、原文来源、问题分开保存。先读来源，再看统一单位后的数值。

```pycon
>>> from demo import PROMPT
>>> from intake import parse_requirement, LENGTH, MODULUS, HEIGHTS, LIMIT
>>> draft = parse_requirement(PROMPT)
>>> draft.sources[LENGTH], draft.values[LENGTH], draft.values[MODULUS]
('60 cm', 600.0, 200000.0)
>>> draft.values[HEIGHTS]
(20.0, 30.0, 40.0)
>>> bool(draft.blocked or draft.questions or draft.issues)
False

```

核对左端固定、右端向下集中力、实心矩形、竖直高度和七项数值。手动确认后才使用 `complete()` 构造完整输入。试试含冲突的句子。

```pycon
>>> conflict = parse_requirement("长 60 cm，也就是 60 mm。")
>>> LENGTH in conflict.issues, LENGTH in conflict.values
(True, False)
>>> inputs = draft.complete()
>>> inputs.beam.force_n, inputs.beam.width_mm, inputs.beam.density_kg_m3
(50.0, 20.0, 7850.0)

```

读 [intake.py](../intake.py) 中的 `Draft.complete`。冲突时程序不会用示例长度补空。网页可继续追问，命令行要修改需求后重新运行。输入「5 公斤」时先问质量还是力，不能直接把它填进 N 栏。

## 二　手算一行，再用函数核对

以 30 mm 为例。统一用 mm、N、MPa，因为 1 MPa 等于 1 N/mm²。宽度是 20，高度是 30。受弯方向决定哪条边取三次方。

| 量 | 代入 | 结果 |
|---|---|---|
| 截面二次矩 I | 20 × 30³ / 12 | 45000 mm⁴ |
| 固定端弯矩大小 M | 50 × 600 | 30000 N·mm |
| 最大弯曲正应力 | 30000 × 15 / 45000 | 10 MPa |
| 自由端下挠 | 50 × 600³ / (3 × 200000 × 45000) | 0.4 mm |
| 质量 | 7850 × 600 × 20 × 30 × 10⁻⁹ | 2.826 kg |

```pycon
>>> from beam import calculate, compare
>>> row = calculate(inputs.beam, 30)
>>> row.mass_kg, row.stress_mpa, row.deflection_mm
(2.826, 10.0, 0.4)
>>> rows, best = compare(inputs.beam, inputs.heights_mm, inputs.max_deflection_mm)
>>> [(r.height_mm, r.deflection_mm) for r in rows]
[(20.0, 1.35), (30.0, 0.4), (40.0, 0.16875)]
>>> best.height_mm
30.0

```

在 [beam.py](../beam.py) 的 `compare` 里找 `eligible`。先按精确下挠差筛选。同一组的长度、宽度、密度固定且为正，所以质量随高度严格递增，可以按合格高度取最小值。如果未来每个候选都有自己的材料或宽度，这个简化就要重新推导。

## 三　只改上限，观察哪些量不变

预测上限从 0.5 改到 0.2 mm 时，三行质量会不会变。这里显式传入已确认的上一组，模拟网页的一次连续修改。

```pycon
>>> update = parse_requirement("把上一组的挠度上限改为 0.2 mm。", previous=inputs)
>>> update.values[LIMIT], update.sources[LENGTH]
(0.2, '上一组')
>>> new = update.complete()
>>> again, winner = compare(new.beam, new.heights_mm, new.max_deflection_mm)
>>> again == rows, winner.height_mm, round(winner.mass_kg - best.mass_kg, 3)
(True, 40.0, 0.942)
>>> compare(inputs.beam, inputs.heights_mm, 0.1)[1] is None
True
>>> inputs.beam.excess_mm(30, 0.4) == 0
True

```

上限没有进入质量、应力或下挠公式，因此三行结果相同。0.4 mm 恰好达标，0.2 mm 只剩 40 mm，0.1 mm 时推荐项为 `None`。不要用显示小数判断达标。[临界算例](boundary17.html) 的显示下挠与上限相同，精确下挠仍超出约 1.10 × 10⁻¹⁶ mm。这是数值边界测试，模型没有这样的实物测量精度。

## 四　看懂离线标注能做什么

用[另一种说法](model-prompt.txt)替换「伸出 60 cm」。先试近邻分类，再看手工回复。近邻分类把短语拆成相邻两个字组成的集合。例如「夹具到」拆成「夹具」和「具到」。两个集合的共同元素个数乘二，再除以两集合大小之和，得到 Dice 相似度。这个分数衡量文字重合程度，不能当作识别正确的概率。

```pycon
>>> from pathlib import Path
>>> text = Path("docs/model-prompt.txt").read_text(encoding="utf-8").strip()
>>> reply = Path("docs/model-reply.json").read_text(encoding="utf-8")
>>> LENGTH in parse_requirement(text).values
False
>>> from local_tags import nearest
>>> nearest("从夹具到尖端的距离为")
('length_mm', '夹具到尖端的距离')
>>> nearest("截面尺寸") is None
True
>>> suggested = parse_requirement(text, suggest=True)
>>> suggested.examples[LENGTH], suggested.complete() == inputs
('夹具到尖端的距离', True)

```

打开 [local_tags.py](../local_tags.py)。拆字对前，程序先把「尖端」「末端」等词统一成「自由端」。最相近类别的分数至少要达到 0.72，且要比第二类高至少 0.15。即使分数足够，含有新实义字的短语仍可能被拒绝。可以用「夹具到尖端的距离偏差」核对这一点。下面改走独立的回放接口，lambda 是只返回固定字符串的简短函数。

```pycon
>>> tagged = parse_requirement(text, model=lambda request: reply)
>>> tagged.assisted == {LENGTH}, tagged.complete() == inputs
(True, True)
>>> bool(parse_requirement(text.replace("0.5", "0.2"), model=lambda request: reply).blocked)
True

```

打开 [semantic.py](../semantic.py)，先看 `request_json`，再看 `annotate`。JSON 是传输字段和值的文本格式，Schema 列出允许的结构。程序还核对需求摘要、数量、原文片段和顺序。旧回复不能直接套到改过的题目上。一个格式正确的标签仍可能标错含义，最后要看人核对的来源。手工回复演示了接口，实际模型的准确率还需要另测。

## 五　把查看项与推荐项分开

运行 `.\run.cmd web`，解析原题并确认，点 40 mm 行。推荐仍是 30 mm。下载 ZIP，刷新网页，上传 ZIP，点「复算并载入表单」后再确认。没有网页依赖也可直接读取随附样例。

```pycon
>>> from report_check import verify_bundle
>>> restored, index, viewed, chosen, notes = verify_bundle(Path("docs/beam40.zip").read_bytes())
>>> restored == inputs, restored.heights_mm[index], viewed.height_mm, chosen.height_mm
(True, 40.0, 40.0, 30.0)
>>> viewed.deflection_mm, round(0.5 - viewed.deflection_mm, 5)
(0.16875, 0.33125)

```

表格用向下的大小，CSV 使用坐标系的带符号位移，向下为负。[独立积分](../mechanics_check.py) 在 SI 单位下用曲率和虚功核对结果。两种算法共用同一物理假设，数值相符不能验证假设适合真实结构。实验 STEP 保存未变形实体，图中的变形放大不应改变导出体积。

## 六　独立修改和排错

跟着 [tests/test_beam.py](../tests/test_beam.py) 的 `test_lightest_eligible` 看参数化测试。每对数据是一个「给定上限，预期高度」。试着追加 `(0.39, 40)`，在 PowerShell 运行 `.\run.cmd core`。预期新增一项通过。若写成 30，失败信息应指出实际高度为 40。只改变上限时，先检查筛选逻辑，无需改公式。

在 PyCharm 中可以把断点依次放在 `draft = parse_requirement(...)` 的下一行、`compare` 中的 `eligible` 和 `print_results` 的第一行。配置运行 `demo.py`，脚本参数填 `--review --confirm`。依次观察 `draft.values`、`rows` 和 `best`。若只进入预览，检查确认参数和未消除的问题。

要自动核对本页代码，退出交互解释器并从项目根目录运行下面一行。doctest 会执行示例并与预期输出逐行比较，成功时默认没有消息。

```powershell
.\.venv\Scripts\python.exe -X utf8 -S -m doctest docs/learn.md
```
