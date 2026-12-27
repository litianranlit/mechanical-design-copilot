"""传动轴中文修改指令及结果解读。编辑先生成完整草案，确认后再重新计算。"""
from dataclasses import replace
from decimal import Decimal
from math import sqrt
import re

from advisor import num,exact
from design_query import NUM, compact_query
from design_ai import compose_evidence
from shaft import Factors, Drive, ParallelKey, SpurGears, LIGHT, STIFF, STRONG, LIMITS, _within, limits

SIGNED = rf"[+-]?{NUM}"
SET = r"(?:改为|改成|调到|设为|调整为|设成|为|=|:|不超过|≤|<=)?"
MM = r"(?:毫米|mm)"
NT = r"(?:牛|牛顿|N)"
# 上下限分开解析，不接受倒置的比较符。
SCALARS = (
    ("span","轴承跨距|跨距|支点间距",MM),("seat","轴颈长度|轴颈长",MM),
    ("journal","轴颈直径|轴颈",MM),("hub_width","轮毂宽度|轮毂宽",MM),
    ("x1","轮毂1位置|轮毂一位置",MM),("x2","轮毂2位置|轮毂二位置",MM),
    ("torque_nm","传递扭矩|扭矩|转矩",r"(?:N[·*.]?m|牛米|牛·米)"),
    ("yield_mpa","屈服强度","MPa"),("e_mpa","弹性模量","MPa"),("poisson","泊松比",""),
    ("displacement","轮毂位移上限|位移上限|位移",MM),
    ("twist_deg","相对扭角上限|扭转角上限|扭角上限|扭角","°|度"),
    ("required","安全系数|要求安全系数",""),("mass_cap","质量上限|质量","kg|千克"),
    ("bearing_cap","轴承反力上限|径向反力上限",NT),
)
MAXIMUM = ("displacement","twist_deg","mass_cap","bearing_cap")
SIMPLE = SET.replace("|不超过|≤|<=","")


def number(text):
    raw = str(text).strip()
    if len(raw)>40 or not re.fullmatch(SIGNED,raw,flags=re.ASCII):
        raise ValueError("请填写十进制数值，负向请写负号。")
    value = float(raw)
    if Decimal(raw)!=Decimal(str(value)):
        raise ValueError("有效数字过多，请核对精度。")
    return value


def numbers(text):
    return tuple(number(x) for x in re.split(r"[,，、;；]",text))


def _changes(piece):
    if m:=re.fullmatch(rf"密度{SIMPLE}({NUM})(?:kg/m3|kg/m\^3|千克/立方米)",piece,re.I):
        return "density",number(m[1])
    if m:=re.fullmatch(rf"弹性模量{SIMPLE}({NUM})GPa",piece,re.I):
        return "e_mpa",number(format(Decimal(m[1])*1000,"f"))
    if piece in ("质量优先","最轻","按质量排序"):
        return "goal",LIGHT
    if piece in ("刚度优先","位移最小","轮毂位移最小"):
        return "goal",STIFF
    if piece in ("强度优先","安全系数最大","名义安全系数最大"):
        return "goal",STRONG
    if piece in ("取消质量上限","质量不限"):
        return "mass_cap",None
    if piece in ("取消轴承反力上限","轴承反力不限"):
        return "bearing_cap",None
    if m:=re.fullmatch(rf"轮毂([12])(?:的)?(侧向力|竖向力|Y向力|Z向力|向下|向上){SIMPLE}({SIGNED}){NT}",piece,re.I):
        i,what,raw = m.groups()
        if what in ("向下","向上") and raw.startswith(("-","+")):
            raise ValueError("指定向下或向上后请写力的大小，避免符号歧义。")
        key = "fy" if what.upper() in ("侧向力","Y向力") else "fz"
        return key+i,number(raw)*(-1 if what=="向下" else 1)
    for key,labels,unit in SCALARS:
        operator = SET if key in MAXIMUM else SIMPLE
        if key=="required":
            operator = r"(?:至少|≥|>=|不低于)|"+SIMPLE
        if m:=re.fullmatch(rf"(?:{labels})(?:{operator})({SIGNED})(?:{unit})",piece,re.I):
            return key,number(m[1])
    raise ValueError("无法完整理解这条修改。请按示例写出参数和单位，表单保持不变。")


def updates(text,combos=(),*,geared=False):
    """解析一轮完整输入，缺项由表单追问，未出现的字段不赋默认值。"""
    if len(text)>300:
        raise ValueError("单条修改限 300 字。")
    raw = re.sub(r"(?i)(kg/m)³",r"\g<1>3",text)
    t = re.sub(r"^(?:帮我|请|把|将|再)+","",compact_query(raw).rstrip("。"))
    combos = list(combos)
    if geared:
        if m:=re.fullmatch(rf"齿轮1节圆直径({NUM})mm[,、;]齿轮2节圆直径({NUM})mm[,、;]"
                           rf"(?:工作)?压力角({NUM})(?:°|度)[,、;]方向([+-][YZ])[,、;]([+-][YZ])",t,re.I):
            return dict(gears=SpurGears(*map(number,m.groups()[:3]),m[4].upper(),m[5].upper()))
        if m:=re.fullmatch(rf"(新增组合|添加组合|组合[1-8](?:改为|改成|设为))({SIGNED})倍",t):
            t=m[1]+"0、0、"+m[2]
        elif re.match(r"(新增组合|添加组合|组合[1-8])",t):
            raise ValueError("直齿轮组合请写成「新增组合-1.5倍」或「组合2改为1.2倍」。")
    if m:=re.fullmatch(rf"(?:轴上|传递)?功率{SIMPLE}({NUM})kW[,、;]转速{SIMPLE}({NUM})(?:rpm|r/min|转/分)",t,re.I):
        return dict(torque_nm=None,drive=Drive(number(m[1]),number(m[2])))
    if t=="关闭平键校核":
        return dict(key=None)
    if m:=re.fullmatch(rf"平键({NUM})[×x*]({NUM})[×x*]({NUM})mm[,、;]许用剪应力({NUM})MPa[,、;]许用挤压应力({NUM})MPa",t,re.I):
        return dict(key=ParallelKey(*map(number,m.groups())))
    if m:=re.fullmatch(r"(删除|只保留)组合([1-8])",t):
        i = int(m[2])-1
        if i>=len(combos):
            raise ValueError("请核对组合编号。")
        if m[1]=="删除":
            combos.pop(i)
        else:
            combos = [combos[i]]
        if not combos:
            raise ValueError("至少保留一个载荷组合。")
        return dict(combos=tuple(combos))
    if m:=re.fullmatch(r"(?:新增组合|添加组合|组合([1-8])(?:改为|改成|设为))[:,]?(.+)",t):
        fields = numbers(m[2])
        if len(fields)!=3:
            raise ValueError("请按轮毂 1、轮毂 2、扭矩的顺序给出三个组合系数。")
        new = Factors(*fields)
        if m[1]:
            i = int(m[1])-1
            if i>=len(combos):
                raise ValueError("请核对组合编号。")
            combos[i] = new
        else:
            combos.append(new)
        if len(combos)>8 or len(set(combos))!=len(combos):
            raise ValueError("只可设置 1 至 8 个不重复的载荷组合。")
        return dict(combos=tuple(combos))
    if m:=re.fullmatch(rf"(?:轴身直径|轴径|候选直径){SIMPLE}(.+){MM}",t,re.I):
        ds=numbers(m[1])
        if len(set(ds))!=len(ds) or len(ds)>60:
            raise ValueError("请指定 1 至 60 个不重复的直径。")
        for d in ds:
            _within(d,.01,1e5,"轴身直径（mm）")
        return dict(diameters=ds)
    changes = {}
    for piece in re.split("[,;、]",t):
        key,value = _changes(piece)
        if geared and key in ("fy1","fz1","fy2","fz2"):
            raise ValueError("当前按直齿轮换算载荷。请先关闭齿轮换算再独立修改轮毂力。")
        if key in changes:
            raise ValueError("同一参数出现多次，请保留一个明确值。")
        changes[key] = value
    if "torque_nm" in changes:
        changes["drive"] = None
    for key,value in changes.items():
        if value is None or key=="goal":
            continue
        if key in ("span","journal","seat","x1","x2","hub_width"):
            _within(value,.01,1e5,"尺寸（mm）")
        elif key in ("fy1","fy2","fz1","fz2","torque_nm"):
            _within(value,-1e8,1e8,"力或扭矩")
        elif key=="poisson":
            _within(value,0,.49999,"泊松比")
        elif key=="required":
            _within(value,1,1e5,"安全系数")
        elif key in ("mass_cap","bearing_cap"):
            _within(value,1e-9,1e12,"上限")
        else:
            _within(value,1e-9,1e9,"材料物性或变形限值")
    return changes


def edit(spec,text):
    return replace(spec,**updates(text,spec.combos,geared=bool(spec.gears)))


def status(o):
    return "、".join(o.failures) or "满足本轮条件"


def control(o):
    r,m,t = o.strength,o.motion,o.rotation
    return (f"组合 {r.number} 的{r.critical.label}处名义等效应力最高，约 {sqrt(r.equivalent2):.6g} MPa，"
            f"最低安全系数约 {o.factor:.6g}。组合 {m.number} 的轮毂合位移最大，约 {sqrt(m.move2):.6g} mm。"
            f"最大相对扭角幅值约 {abs(t.twist):.6g}°，来自组合 {t.number}。")


def summary(o):
    return f"Ø{num(o.diameter)} mm，质量 {o.mass:.6g} kg，{status(o)}。"


def explain(plan,question="",*,use_ai=False):
    best = plan.best
    if not best:
        best = min(plan.options,key=lambda o:(len(o.failures),-o.factor))
        lead = "全部候选未入围。查看失败原因较少的一项，"+summary(best)
    else:
        lead = f"按{plan.spec.goal}，推荐轴身 "+summary(best)
    reason = f"本轮共有 {len(plan.options)} 个直径，{len(plan.feasible)} 个满足全部 {len(plan.spec.combos)} 组载荷和限制。"
    if plan.spec.key:
        r = best.rotation
        reason += f"组合 {r.number} 传递扭矩幅值最大，平键所需有效长度约 {r.key.length_needed:.6g} mm。"
    others = [o for o in plan.options if o!=best]
    smaller = [o for o in others if o.mass<best.mass]
    other = max(smaller,key=lambda o:o.mass) if smaller else min(others,key=lambda o:o.mass,default=None)
    compare = ("对照轴身 "+summary(other)) if other else "本轮只给了一个候选直径。"
    advice = "可收窄直径步长继续比较，重新确认轮毂与轴颈的装配尺寸。"
    if not plan.best:
        if LIMITS[3] in best.failures:
            advice = "支承反力由力和位置决定，单纯增大轴径无效。请复核受力位置和轴承允许反力。"
        elif LIMITS[2] in best.failures and "肩" in best.strength.critical.label:
            advice = "轴肩小径侧控制强度。先核对轴颈直径及轴承接口，再检查应力集中。"
        elif any(k in best.failures for k in LIMITS[5:]):
            advice = "请核对平键长度与轮毂宽度。可调整连接尺寸或轴径，再单独核对开槽后的轴强度。"
        elif LIMITS[4] in best.failures:
            advice = "请复核质量限制与可用直径，并检查轻量候选的位移和强度。"
        else:
            advice = "可尝试增大轴身直径或缩短承载跨距，再校核载荷、刚度与安装空间。"
    elif other and other.mass<best.mass and other.failures:
        advice = f"小一档能减重 {best.mass-other.mass:.5g} kg。可在这两个直径之间细化搜索，复核临界尺寸。"
    elif other and not other.failures:
        advice = f"该对照项的最大轮毂位移为 {sqrt(other.motion.move2):.6g} mm，最低安全系数为 {other.factor:.5g}。"
    groups = {"结论":((lead,),(reason,)),"控制":((control(best),),("各组合独立校核，同组力与扭矩同时作用。",)),
              "建议":((compare,),(advice,))}
    first = "控制" if "工况" in question or "组合" in question else "建议" if "建议" in question else "结论"
    return compose_evidence(groups,first,question,plan.spec.goal,use_ai=use_ai)


def explain_combo(spec,option,number):
    if not 1<=number<=len(option.results):
        raise ValueError(f"本轮只有 {len(option.results)} 个组合，请核对编号。")
    k = spec.combos[number-1]
    r = option.results[number-1]
    y,z,u,v,t = r.actions
    (ay,az),(by,bz) = r.reactions
    if spec.gears:
        g=spec.gears
        forces=(f"两个工作节圆直径为 {num(g.pitch1)} 和 {num(g.pitch2)} mm，工作压力角 {num(g.pressure_deg)}°。"
                f"换算出的 (Fy, Fz) 分别为 ({y:.7g}, {z:.7g}) N 和 ({u:.7g}, {v:.7g}) N。"
                "反向时切向力反向，径向分离力仍指向远离配对轮的一侧。")
    else:
        forces=(f"轮毂 1 的 (Fy, Fz) 为 ({num(spec.fy1)}, {num(spec.fz1)}) × {num(k.first)} ≈ ({y:.7g}, {z:.7g}) N，"
                f"轮毂 2 为 ({num(spec.fy2)}, {num(spec.fz2)}) × {num(k.second)} ≈ ({u:.7g}, {v:.7g}) N。")
    return (f"Ø{num(option.diameter)} mm 的组合 {number} 同时加载。{forces}"
            f"扭矩为 {spec.base_torque:.7g} × {num(k.torque)} ≈ {t/1000:.7g} N·m。"
            f"按力和力矩平衡，A、B 反力分别为 ({ay:.7g}, {az:.7g}) N、({by:.7g}, {bz:.7g}) N。"
            f"{r.critical.label}处名义等效应力最高，约 {sqrt(r.equivalent2):.7g} MPa。"
            f"本组载荷校核结果为{'、'.join(r.failures) or '满足'}。质量与其他组合另核。")


def query(plan,diameter,text):
    t = re.sub(r"^(?:请|帮我)+","",compact_query(text).rstrip("。?!"))
    def find(d):
        for option in plan.options:
            if option.diameter==d:
                return option
        raise ValueError("未找到该轴身直径，请先把它加入候选。")
    if m:=re.fullmatch(r"(?:第)?(?:组合|工况)([0-9]{1,2})(?:怎么算的|怎么来的|如何计算|的载荷)",t):
        return explain_combo(plan.spec,find(diameter),int(m[1]))
    if t in ("哪项最接近上限","哪个限制最紧","哪项最不利","查看利用率","限制利用率"):
        row=max(limits(plan.spec,find(diameter)),key=lambda item:item.usage2)
        return (f"Ø{num(diameter)} mm 利用率最高的是{row.label}（{row.source}），"
                f"实际约 {sqrt(row.value2):.7g} {row.unit}，上限 {row.cap:.7g} {row.unit}，"
                f"利用率约 {100*sqrt(row.usage2):.6g}%，按未舍入值判定为{row.verdict}。")
    if m:=re.fullmatch(rf"(?:对比|比较)(?:直径|轴径)?[ØΦ]?({NUM})(?:mm)?(?:和|与|、)[ØΦ]?({NUM})mm",t,re.I):
        a,b = find(number(m[1])),find(number(m[2]))
        return (summary(a)+summary(b)+f"两者质量相差 {abs(a.mass-b.mass):.6g} kg。"
                f"最大轮毂位移分别为 {sqrt(a.motion.move2):.6g} 和 {sqrt(b.motion.move2):.6g} mm，"
                f"最低安全系数分别为 {a.factor:.6g} 和 {b.factor:.6g}。")
    if m:=re.fullmatch(rf"(?:为什么不选|为何不选|查看)[ØΦ]?({NUM})mm",t,re.I):
        o = find(number(m[1]))
        suffix = f"本轮按{plan.spec.goal}排序。" if not o.failures else ""
        return summary(o)+control(o)+suffix
    if t in ("哪个组合控制设计","哪个工况控制设计","控制组合","哪个组合最不利","安全系数是多少","强度够吗"):
        o = find(diameter)
        return summary(o)+control(o)
    if t in ("扭矩怎么算的","扭矩怎么来的"):
        s = plan.spec
        if s.drive:
            return (f"用轴上机械功率 {num(s.drive.power_kw)} kW 和转速 {num(s.drive.rpm)} r/min，"
                    f"按 30000P/(πn) 得到基础扭矩 {s.base_torque:.8g} N·m。各组合再乘对应扭矩系数。")
        return f"本轮直接输入基础扭矩 {s.base_torque:.8g} N·m。各组合再乘对应扭矩系数。"
    if t in ("齿轮力怎么算的","齿轮载荷怎么算的","为什么反向结果不同"):
        g=plan.spec.gears
        if not g:
            return "当前由表单直接输入轮毂力。请在侧栏启用直齿轮载荷换算并填写参数。"
        return (f"按每组的传递扭矩和工作节圆半径求切向力，径向分离力为切向力幅值乘 tan({num(g.pressure_deg)}°)。"
                f"配对轮中心分别位于 {g.side1}、{g.side2}。反向时只有切向力换向，"
                "所以各支点反力和轮毂合位移可能改变。问「组合1怎么算的」可核对具体数值。")
    if t in ("平键够长吗","平键需要多长","平键怎么算的"):
        r = find(diameter).rotation
        if not r.key:
            return "请先在侧栏启用平键校核，并输入平键尺寸及两项许用应力。"
        verdict = "满足" if r.key.length_needed<=exact(plan.spec.key.length) else "未满足"
        return (f"组合 {r.number} 中每根平键传递的切向力为 {r.key.force:.6g} N，所需有效长度约 "
                f"{r.key.length_needed:.7g} mm。输入长度 {num(plan.spec.key.length)} mm，{verdict}平键名义应力要求。")
    if t in ("为什么这样选","解释推荐理由","优化建议","怎么减重","为什么无解"):
        return "".join(explain(plan,t).paragraphs)
    return None
