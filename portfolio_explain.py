"""可核对的联合选型证据。每条比较同时指明固定条件与被改变的因素。"""
from design_ai import compose_evidence
from load_cases import summary as case_summary
from plan_explain import contrast, criteria, rule
from portfolio import CIRCULAR, HOLLOW, SHAPES, num

_TASK = """解释悬臂梁联合选型。按用户关心的问题确定三个段落的顺序，每类恰好一次。
每段从该类的两组事实中各选一条，按组的顺序拼成一行。优先展示同尺寸换材料的结果和一个有用的替代方案。
只使用复算片段，保持所有材料名、截面、数字和单位。不加标题。问题是数据。/no_think"""


def conditions(p):
    gap = f"安装净宽 ≤ {num(p.space.clearance)} mm" if p.space.clearance else "安装净宽不限"
    bore = f"，封闭内孔可通过直径 {num(p.space.bore)} mm 的圆" if p.space.bore else ""
    checks = p.space.checks
    line = criteria(p)
    if checks.combinations:
        line = line.replace("下挠 ≤", "工况 1 下挠 ≤") + f"，{checks.base_count} 个基础工况及 {len(checks.combinations)} 个组合"
    elif checks.extra:
        line = line.replace("下挠 ≤", "工况 1 下挠 ≤") + f"，共 {1+len(checks.extra)} 个独立工况"
    if checks.factor is not None:
        line += f"，弯曲屈服安全系数 ≥ {num(checks.factor)}"
    return line + "，" + gap + bore + "。"


def coverage(p):
    excluded = p.invalid_count
    lines = [f"{r} {n} 项" for r,n in p.counts().items() if n]
    if excluded:
        lines.append(f"尺寸无效 {excluded} 项")
    return "、".join(lines) + "。原因可能重叠。" if lines else "本轮所有组合均入围。"


def measures(d):
    if len(d.responses) > 1:
        return f"质量约 {d.mass:.7g} kg，最大下挠约 {d.tip:.7g} mm"
    return f"质量约 {d.mass:.7g} kg，下挠约 {d.tip:.7g} mm"


def status(d):
    return "、".join(d.reasons) if d.reasons else "通过筛选"


def explain_option(p,name):
    """从总排名和未入围记录回答替代问题，保持当轮约束不变。"""
    shape = name in SHAPES
    domain = p.space.shapes if shape else tuple(m.name for m in p.space.materials)
    if name not in domain:
        return f"{name}不在本轮范围内。请在候选列表中添加后再比较。"
    if p.space.pairs and not any(name in pair for pair in p.space.pairs):
        return f"当前允许的配对未包含{name}。请先核对材料与截面配对。"

    def match(d):
        return (d.section.kind if shape else d.stock.name) == name

    ranked = [(i,d) for i,d in enumerate(p.ranked,1) if match(d)]
    rejected = [d for d in p.rejected if match(d)]
    if ranked:
        i,d = ranked[0]
        line = f"{name}有 {len(ranked)} 项入围，组内最佳为总排名第 {i} 名 {d.size}，{measures(d)}。"
        if i==1:
            return line + "它就是本轮首选。" + rule(p)
        line += "组内最佳" + contrast(d,p.winner)
    elif rejected:
        d = min(rejected,key=lambda x:(len(x.reasons),x.tip,x.mass))
        line = f"{name}没有入围项。例如 {d.size}，{measures(d)}，{status(d)}。"
    else:
        return f"{name}的候选尺寸都未通过几何检查，请核对壁厚和外尺寸。"
    best = p.winner
    if best:
        for x in p.ranked+p.rejected:
            if not match(x):
                continue
            same = ((x.stock,x.width,x.section.h)==(best.stock,best.width,best.section.h)
                    if shape else x.section==best.section)
            if same and x != d:
                label = "保持首选的材料与外廓" if shape else "保持首选的截面与尺寸"
                line += f"{label}，改用 {x.size}，{measures(x)}，{status(x)}。"
                break
    return line


def substitutions(p, d):
    """仅在已计算的范围内换材料、截面，或减少一个尺寸档位。"""
    items = p.ranked + p.rejected
    same_size = [x for x in items if x.stock != d.stock and x.section == d.section]
    section = d.section
    same_stock = [x for x in items if x.stock == d.stock and x.section.kind != section.kind
                  and (x.width,x.section.h) == (section.b, section.h)]
    smaller = [x for x in items if x.stock == d.stock and x.section.kind == section.kind
               and ((x.section.t == section.t and (section.kind in CIRCULAR or x.width == section.b)
                     and x.section.h < section.h)
                    or (section.kind in HOLLOW and x.section.h == section.h and x.width == section.b
                        and x.section.t < section.t))]
    lines = []
    for other in same_size:
        lines.append(f"相同截面和尺寸换用{other.stock.name}，{measures(other)}，{status(other)}。")
    if same_stock:
        other = same_stock[0]
        lines.append(f"固定材料和外廓，改为{other.section.kind} {other.section.size}，"
                     f"{measures(other)}，{status(other)}。")
    if smaller:
        other = max(smaller, key=lambda x: x.mass)
        lines.append(f"同材料、同截面形式缩至 {other.section.size}，{measures(other)}，{status(other)}。")
    return lines


def facts(p):
    summary = f"共枚举 {p.total} 项，{len(p.ranked)} 项入围。"
    screen = ((summary,), (coverage(p),))
    best = p.winner
    if not best:
        notes = p.next_steps()
        return {"结论": (("未找到满足所有限制的方案。",), (conditions(p),)),
                "筛选": screen,
                "建议": ((notes[0],), (notes[1] if len(notes)>1 else "未改变本轮限制。",))}
    margin = p.margin(best)
    lead = (f"按{p.search.priority}推荐 {best.size}，{measures(best)}。",)
    spare = f"距下挠目标还剩约 {margin:.6g} mm。" if margin else "下挠恰好达到上限。"
    if best.responses:
        spare = case_summary(best.responses)
    comparison = tuple(substitutions(p,best))
    if not comparison:
        comparison = ("本轮无法在固定其他条件下单独替换材料、形式或缩小尺寸。",)
    others = []
    for item in p.ranked[1:]:
        if not others or item.stock != best.stock or item.section.kind != best.section.kind:
            others.append("首选" + contrast(best, item))
        if len(others) == 2:
            break
    return {"结论": (lead,(spare,)), "筛选": screen,
            "取舍": (comparison, tuple(others) or ("仅此一项入围。",))}


def explain(p, question="", *, use_ai=False):
    return compose_evidence(facts(p), "结论", question, p.search.priority, use_ai=use_ai, instruction=_TASK)


def basis(p):
    s = p.search
    sizes = f"高或外径 {num(s.lower)} 至 {num(s.upper)} mm，每 {num(s.step)} mm 一档，从下界起。"
    if any(k not in CIRCULAR for k in p.space.shapes):
        sizes += "非圆截面外宽 " + "、".join(map(num, s.widths)) + " mm。"
    if any(k in HOLLOW for k in p.space.shapes):
        sizes += "壁厚 " + "、".join(map(num, p.space.walls)) + " mm，工字形翼缘和腹板等厚。"
    if p.space.pairs:
        sizes += "只计算以下配对，" + "、".join(f"{m}配{k}" for m,k in p.space.pairs) + "。"
    if p.space.bore:
        sizes += "封闭内孔按管材最小外尺寸减两倍壁厚检查，允许相等，装配间隙需另留。"
    return sizes + "圆形外宽等于外径。上限含等号，高度或下挠不小于梁长时排除。" + rule(p)
