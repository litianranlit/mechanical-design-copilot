"""轴系对话。只读提问、受限证据解读和待确认修改分开处理。"""
from dataclasses import replace
from math import isfinite
import re

from advisor import num
from design_ai import compose_evidence
from design_query import compact_query, NUM
from shaft_request import SIMPLE, number, query


def fmt(value, digits=6):
    return f"{value:.{digits}g}" if value is not None and isfinite(value) else "—"


def bearing_text(side):
    selected = side.chosen
    if not selected:
        return f"{side.side} 端没有合适的轴承。" if side.trials else f"{side.side} 端无匹配孔径。"
    return (f"{side.side} 端初选 {selected.bearing.code}，等效载荷 {side.equivalent:.6g} N，"
            f"L10h 约 {selected.life_h:.7g} h。")


def damage_text(row):
    where = row.fatigue.worst
    if where.damage is None:
        return f"{where.label} 的组合 {where.controlling.number} 无法估算。{row.fatigue.issue}。"
    if not where.damage:
        return row.fatigue.issue+"。"
    b = where.controlling
    return (f"{where.label} 的累积损伤最高，D = {where.damage:.6g}。"
            f"组合 {b.number} 贡献 {100*b.damage/where.damage:.4g}%，"
            f"按该谱重复估算约 {fmt(where.life_h, 7)} h。"
            + ("含低应力端外推。" if row.fatigue.extrapolated else ""))


def summary(row):
    state = "未入围，"+"、".join(row.failures) if row.failures else "初筛入围"
    return f"Ø{num(row.diameter)} mm 毛坯 {float(row.option.mass):.6g} kg，{state}。"


def advice(study, row):
    for side in row.supports:
        if side.chosen:
            continue
        if not side.trials:
            return "内置表无该孔径。可在轴承参数中补充厂家目录值，勿套用邻近孔径。"
        common = set.intersection(*(set(r.failures) for r in side.trials))
        if "外径超限" in common:
            return f"请核对 {side.side} 端安装空间。现有同孔径候选的最小外径为 {min(t.bearing.od for t in side.trials):g} mm。"
        if "L10h 不足" in common:
            return f"请另查额定动载荷至少 {side.required_c:.7g} N 的同孔径型号，轴身加粗不会减小支承反力。"
        if "轴颈长度不足" in common:
            return "请核对轴颈长度与轴承宽度。修改后需要重算轴肩位置和位移。"
        return f"请检查 {side.side} 端各型号淘汰原因，同时核对额定载荷、限速和轴肩。"
    if row.mounting.failures:
        return "先检查轮毂外径、轴向间距与平键槽的剩余壁厚。"
    if row.fatigue.issue:
        return "请优先复查控制截面的缺口系数、S-N 曲线和高载运行时间。"
    if row.failures:
        return "请对照未入围项核实载荷、轴径和设计限值，再重新计算。"
    if row.fatigue.extrapolated:
        return "部分应力幅低于第二个曲线点，请补充材料长寿命试验数据后再判断。"
    return "请先核对实际载荷谱、轴承润滑和轴肩圆角，再考虑加工与装配。"


def explain(study, question="", *, use_ai=False):
    best = study.preferred
    row = best or min(study.candidates, key=lambda item: len(item.failures))
    lead = ("按"+study.plan.spec.goal+"推荐 "+summary(row) if best else "本轮没有联合入围项。举例核对 "+summary(row))
    count = (f"{len(study.candidates)} 档中 {len(study.plan.feasible)} 档通过原静力筛选，"
             f"加入支承、寿命与装配条件后剩 {len(study.accepted)} 档。")
    smaller = max((r for r in study.candidates if r.diameter < row.diameter),
                  key=lambda r:r.diameter, default=None)
    compare = ("相邻小一档 "+summary(smaller)) if smaller else "当前已是候选中最小直径。"
    groups = {"结论": ((lead,), (count,)),
              "寿命": (("".join(map(bearing_text, row.supports)),), (damage_text(row),)),
              "建议": ((compare,), (advice(study, row),))}
    return compose_evidence(groups, "寿命" if "寿命" in question else "结论", question, study.plan.spec.goal,
                            use_ai=use_ai)


def answer(study, row, text, checks=()):
    t = compact_query(text).strip("。?!！")
    if m := re.fullmatch(rf"(?:如果)?组合([1-8])(?:的)?(?:运行)?占比(?:提高到|降低到|改为|改到|变为|为)?({NUM})%会怎样", t):
        from rotor_sensitivity import describe, preview
        trial = preview(study, int(m[1]), number(m[2]))
        return describe(study, row, trial)
    if t in ("三维复核结果", "三维仿真结果", "有限元结果", "实体超限了吗", "三维超限了吗"):
        from rotor_review import findings, REVIEW_NOTE
        rows = [c for c in checks if c.diameter == row.diameter]
        if not rows:
            return "当前查看直径尚无三维结果。请在「三维实体」中运行有限元后再追问。"
        top = max(rows, key=lambda v: v.solid)
        angular = max(rows, key=lambda v: abs(v.solid_angle))
        return ("".join(findings(rows))+f"已算网格中，组合 {top.number} 的轮毂轴线合位移最大，"
                f"为 {top.solid:.7g} mm。最大相对扭角幅值 {abs(angular.solid_angle):.7g}°。"+REVIEW_NOTE)
    if t in ("轴承怎么选", "为什么选这两个轴承", "轴承寿命", "哪个轴承控制", "轴承怎么选的", "轴承选型"):
        return ("".join(map(bearing_text, row.supports))+
                "各端分别按外径、宽度和代号顺序初选。L10h 按单套计算，不能直接当作系统寿命。")
    if m := re.fullmatch(r"(?:为什么不选|查看|对照)(?:轴承)?([A-Za-z0-9]{1,20})", t):
        scores = []
        for side in row.supports:
            for val in side.trials:
                if val.bearing.code.lower() == m[1].lower():
                    status = "、".join(val.failures) or ("初选" if val == side.chosen else "符合，另有排序更靠前的型号")
                    scores.append(f"{side.side} 端 {val.bearing.code} 的 L10h 约 {fmt(val.life_h)} h，{status}。")
        if scores:
            return "".join(scores)
    if t in ("疲劳寿命", "哪个组合最伤轴", "哪个截面控制疲劳", "疲劳怎么算", "寿命怎么算", "损伤怎么算"):
        return damage_text(row)+"各截面分别累加每段实际转数除以该应力幅的寿命。未计起停与换向瞬态。"
    if t in ("装配有干涉吗", "装配间距", "壁厚够吗", "轮毂壁厚"):
        fit = row.mounting
        return ("三处轴向间距分别为 "+"、".join(map(fmt, fit.clearances))+
                f" mm。最小剩余壁厚 {fmt(fit.wall)} mm。"+("、".join(fit.failures) or "名义尺寸初筛通过")+
                "。未核公差与配合，实体干涉复核需导出 STEP。")
    if t in ("有限元怎么算", "三维和梁为什么不同", "支承有什么影响", "支承刚度有什么影响"):
        return (f"刚性支点最大轮毂合位移 {float(row.option.motion.move2)**.5:.6g} mm，"
                f"按当前支承设置为 {max(row.peak_pair):.6g} mm。"
                "梁单元不计横向剪切，实体网格考虑三维弹性，截面载荷分配和离散误差也会造成差异。")
    if t in ("为什么这样选", "解释推荐理由", "优化建议", "为什么无解", "怎么减重"):
        return "".join(explain(study, t).paragraphs)
    if m := re.fullmatch(rf"(?:为什么不选|为何不选|查看)[ØΦ]?({NUM})mm", t, re.I):
        other = study.select(number(m[1]))
        return summary(other)+advice(study, other)
    if m := re.fullmatch(rf"(?:对比|比较)(?:直径|轴径)?[ØΦ]?({NUM})(?:mm)?(?:和|与|、)[ØΦ]?({NUM})mm", t, re.I):
        pair = [study.select(number(k)) for k in m.groups()]
        return "".join(summary(v)+damage_text(v) for v in pair)
    if t in ("可以生产吗", "安全吗", "可以加工吗", "能生产吗"):
        return "只能用于教学和初筛。尚需核实材料试验、实际载荷、局部应力、配合、润滑、振动及制造公差。"
    old = query(study.plan, row.diameter, text)
    return "仅按原静力条件复算。"+old if old else None


def modify(cfg, text):
    """只接受可无歧义识别的单项指令，其他指令返回给轴设计参数解析。"""
    t = compact_query(text).rstrip("。")
    if m := re.fullmatch(rf"(?:运行|时间|各组|工况)?占比{SIMPLE}([0-9.,、/%]+)", t):
        raw = re.split("[,、/]", m[1])
        if not all(re.fullmatch(NUM+"%?", v) for v in raw):
            raise ValueError("请如实填写各段百分比，例如 70%、20%、10%。")
        return replace(cfg, duty=replace(cfg.duty, shares=tuple(number(v.removesuffix("%")) for v in raw)))
    for target, key, phrase, suffix in (
            ("duty", "hours", "目标寿命|目标时间|运行时间", "小时|h"),
            ("duty", "rpm", "运行转速", "rpm|r/min|转/分"),
            ("fit", "max_od", "轴承外径上限", "mm|毫米"),
            ("fit", "static_min", "轴承静载安全系数", ""),
            ("curve", "ultimate", "抗拉强度", "MPa"),
            ("curve", "bending", "弯曲缺口系数", ""),
            ("curve", "torsion", "扭转缺口系数", ""),
            ("layout", "hub_od", "轮毂外径", "mm|毫米"),
            ("layout", "gap", "最小间距", "mm|毫米"),
            ("layout", "min_wall", "最小壁厚", "mm|毫米"),
            ("boundary", "left", "左支承刚度|A端刚度", "N/mm"),
            ("boundary", "right", "右支承刚度|B端刚度", "N/mm")):
        if m := re.fullmatch(rf"(?:{phrase}){SIMPLE}({NUM})(?:{suffix})", t, re.I):
            val = replace(getattr(cfg, target), **{key: number(m[1])})
            return replace(cfg, **{target: val})
    if t in ("两端刚性支承", "改为刚性支承"):
        return replace(cfg, boundary=replace(cfg.boundary, left=None, right=None))
    return None
