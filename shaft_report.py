"""传动轴核算单。离线 HTML 保存输入与查看项，导入时从头复算并逐字节核对。"""
from dataclasses import asdict
from html import escape,unescape
import csv
from io import StringIO
import json
from math import sqrt
from pathlib import Path
import re

from advisor import num
from shaft import Spec, Factors, Drive, ParallelKey, SpurGears, NOTE, KEY_NOTE, GEAR_NOTE, design, squared
from shaft_request import status,control,explain
from shaft_diagram import layout

MARKER = b'<pre id="shaft-v1">'
FIELDS = ("轴身直径_mm","质量_kg","候选结论","组合","轮毂1系数","轮毂2系数","扭矩系数",
          "轮毂1_Fy_N","轮毂1_Fz_N","轮毂2_Fy_N","轮毂2_Fz_N","传递扭矩_Nm",
          "A_Ry_N","A_Rz_N","B_Ry_N","B_Rz_N","A_径向反力_N","B_径向反力_N",
          "轮毂1_y_mm","轮毂1_z_mm","轮毂2_y_mm","轮毂2_z_mm",
          "轮毂1_合位移_mm","轮毂2_合位移_mm","相对扭角_deg","强度控制位置",
          "等效应力_MPa","安全系数","组合判定")
HEADINGS = ("直径 mm","质量 kg","最大轮毂位移 mm","最大扭角幅值 °","最低安全系数","结论")
CASE_HEAD = ("组合","轮毂 1 位移 mm","轮毂 2 位移 mm","扭角 °","控制位置","等效应力 MPa","安全系数","组合判定")
STATION_HEAD = ("截面","x mm","直径 mm","合弯矩 N·m","扭矩 N·m","弯曲 MPa","扭剪 MPa","等效 MPa")
REACTION_HEAD = ("支点","侧向反力 N","竖向反力 N","径向合力 N")
KEY_HEAD = ("组合","切向力 N","剪应力 MPa","挤压应力 MPa","所需有效长度 mm","平键判定")


def key_rows(s,o):
    from advisor import exact
    for r in o.results:
        key = r.key
        yield (str(r.number),f"{key.force:.7g}",f"{key.shear:.7g}",f"{key.pressure:.7g}",
               f"{key.length_needed:.8g}","满足" if key.length_needed<=exact(s.key.length) else "超限")


def option_rows(p):
    for o in p.options:
        yield (num(o.diameter),f"{o.mass:.7g}",f"{sqrt(o.motion.move2):.7g}",f"{abs(o.rotation.twist):.7g}",
               f"{o.factor:.7g}",status(o))


def results(o):
    for r in o.results:
        yield (str(r.number),*(f"{sqrt(squared(v)):.7g}" for v in r.moves),f"{r.twist:.7g}",
               r.critical.label,f"{sqrt(r.equivalent2):.7g}",f"{sqrt(r.factor2):.7g}",
               "、".join(r.failures) or "满足")


def stations(r):
    for t in r.stations:
        yield (t.label,f"{t.x:.8g}",f"{t.diameter:.8g}",f"{sqrt(squared(t.bending))/1000:.7g}",
               f"{t.torque/1000:.7g}",f"{sqrt(t.sigma2):.7g}",f"{t.tau:.7g}",f"{sqrt(t.equivalent2):.7g}")


def reactions(r):
    for label,(y,z) in zip(("A","B"),r.reactions):
        yield (label,f"{y:.7g}",f"{z:.7g}",f"{sqrt(y*y+z*z):.7g}")


GEAR_HEAD=("轮毂","节圆直径 mm","配对轮方向","切向力 N","分离力 N","Fy N","Fz N")


def gear_rows(g,case):
    for i,((ft,fr,fy,fz),d,side) in enumerate(zip(g.components(case.actions[4]),(g.pitch1,g.pitch2),
                                               (g.side1,g.side2),strict=True),1):
        yield (str(i),num(d),side,*(f"{v:.7g}" for v in (ft,fr,fy,fz)))


def csv_bytes(p):
    data = StringIO(newline="")
    writer = csv.writer(data)
    g=p.spec.gears
    gear_head=("节圆直径1_mm","节圆直径2_mm","工作压力角_deg","配对轮1","配对轮2",
               "轮1切向力_N","轮1分离力_N","轮2切向力_N","轮2分离力_N") if g else ()
    writer.writerow(FIELDS+(("切向力_N","平键剪应力_MPa","平键挤压应力_MPa","平键所需长度_mm") if p.spec.key else ())+gear_head)
    for o in p.options:
        for r,k in zip(o.results,p.spec.combos,strict=True):
            quantities = (*r.actions[:4],r.actions[4]/1000,*r.reactions[0],*r.reactions[1],
                          *(sqrt(squared(v)) for v in r.reactions),*r.moves[0],*r.moves[1],
                          *(sqrt(squared(v)) for v in r.moves),r.twist)
            key_values = () if not r.key else (r.key.force,r.key.shear,r.key.pressure,r.key.length_needed)
            gear_data=() if not g else (g.pitch1,g.pitch2,g.pressure_deg,"方向 "+g.side1,"方向 "+g.side2,
                                        *(f"{v:.17g}" for row in g.components(r.actions[4]) for v in row[:2]))
            writer.writerow([o.diameter,f"{o.mass:.17g}",status(o),r.number,
                             "" if g else k.first,"" if g else k.second,k.torque,
                             *(f"{v:.17g}" for v in quantities),r.critical.label,
                             sqrt(r.equivalent2),sqrt(r.factor2),"、".join(r.failures) or "满足",
                             *(f"{v:.17g}" for v in key_values),*gear_data])
    return data.getvalue().encode("utf-8-sig")


def _table(head,rows):
    def row(values,cell):
        return "<tr>"+"".join(f"<{cell}>{escape(str(v))}</{cell}>" for v in values)+"</tr>"
    return ("<div class=scroll><table><thead>"+row(head,"th")+"</thead><tbody>"+
            "".join(row(values,"td") for values in rows)+"</tbody></table></div>")


CSS = """*{box-sizing:border-box}body{margin:0 auto;padding:30px 5%;max-width:1130px;color:#173b4d;
font:16px/1.7 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
header{padding-bottom:12px;border-bottom:3px solid #14766a}
header small{letter-spacing:.12em;color:#127161}h1{font-size:1.85rem;margin:.12em 0}
h2{font-size:1.15rem;margin:1.6em 0 .4em}p{margin:.4em 0}
aside{padding:.8em 1.2em;background:#eaf6f3;border-left:4px solid #14766a;margin:1em 0}
table{width:100%;border-collapse:collapse;font-size:.9em;white-space:nowrap;text-align:right}
th,td{padding:.5em;border-bottom:1px solid #cedeeb}th{background:#eef4f7}
th:first-child,td:first-child{text-align:left}tbody tr:nth-child(even){background:#f7fafb}
.scroll{overflow:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}svg{width:100%;margin-top:1em}
footer{margin-top:2em;border-top:1px solid #ccdbe4;padding-top:.6em;color:#705127}
@page{size:A4;margin:14mm}@media print{body{padding:0;font-size:10pt}table{white-space:normal;font-size:8pt}
h2{break-after:avoid}svg,tr,aside{break-inside:avoid}details{display:none}.scroll{overflow:visible}}"""


def html_bytes(plan,selected=0,combo=0):
    s = plan.spec
    if (type(selected) is not int or not 0<=selected<len(plan.options) or
        type(combo) is not int or not 0<=combo<len(s.combos)):
        raise ValueError("请核对要查看的直径与组合编号。")
    o = plan.options[selected]
    r = o.results[combo]
    data = asdict(s)
    for k in ("drive","key","gears"):
        if data[k] is None:
            data.pop(k)
    doc = json.dumps(dict(spec=data,selected=selected,combo=combo),ensure_ascii=False,separators=(",",":"))
    source = (f"<p>以轴上功率 {num(s.drive.power_kw)} kW 和转速 {num(s.drive.rpm)} r/min，"
              "按 T = 30000 P/(πn) 计算基础扭矩（N·m）。不含电机或传动效率换算。</p>" if s.drive else "")
    key_section = ""
    if s.key:
        k = s.key
        key_section = (f"<h2>两处轮毂的平头平键</h2><p>键宽 {num(k.width)} mm，键高 {num(k.height)} mm，"
                       f"有效长度 {num(k.length)} mm。许用剪应力 {num(k.shear_limit)} MPa，"
                       f"许用挤压应力 {num(k.pressure_limit)} MPa。</p>"+_table(KEY_HEAD,key_rows(s,o))+
                       "<p>切向力 F = 2|T|/D，剪切面积为键宽乘有效长度，承压面积为一半键高乘有效长度。"
                       "所需有效长度取剪切与挤压要求中的较大值。"+KEY_NOTE+"</p>")
    limit = lambda v,unit: "不限" if v is None else num(v)+" "+unit
    g=s.gears
    basis=(f'直齿轮按各组合扭矩重新计算横向力。工作压力角 {num(g.pressure_deg)}°，' if g else
           f'基础载荷（N）为 ({num(s.fy1)}, {num(s.fz1)}) 与 ({num(s.fy2)}, {num(s.fz2)})，')
    if g:
        source+=(f"<h2>组合 {combo+1} 的齿轮载荷换算</h2>"+_table(GEAR_HEAD,gear_rows(g,r))+
                 f"<p>{GEAR_NOTE}</p><p>Ft = 2T/d，T 取各轮有符号的转矩（N·mm）。切向正向绕 +X。"
                 "Fr = |Ft| tan α，方向远离配对轮。基础扭矩换向时，径向分离力方向不变。</p>")
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             '<title>阶梯轴载荷组合核算单</title><style>',CSS,'</style><body>',
             '<header><small>MECHANICAL DESIGN COPILOT　 /　 02　传动轴</small><h1>阶梯轴载荷组合核算单</h1>',
             f'{s.goal}　·　{len(plan.options)} 个候选　·　{len(plan.feasible)} 个入围　·　{len(s.combos)} 组载荷</header>',
             '<aside>',*(f'<p>{escape(line)}</p>' for line in explain(plan).paragraphs),'</aside>',
             f'<h2>查看轴身 Ø{num(o.diameter)} mm　·　{status(o)}</h2>',layout(s,o.diameter),
             '<p>沿轴线向右为 X，原点在左轴承 A 中心，Z 向上。两轮毂分别施加一组 Y、Z 向力，'
             '扭矩在两轮毂之间传递，作用与反作用等大反向。下表为组合系数乘以基础载荷后的实际输入。</p>',
             _table(("组合","扭矩倍率" if g else "系数 k₁ / k₂ / kT","F₁y N","F₁z N","F₂y N","F₂z N","T N·m"),
                    [(q.number,num(k.torque) if g else " / ".join(map(num,(k.first,k.second,k.torque))),
                      *(f"{v:.8g}" for v in q.actions[:4]),f"{q.actions[4]/1000:.8g}")
                     for q,k in zip(o.results,s.combos,strict=True)]),
             f'<p>{basis}'
             f'基础扭矩 {s.base_torque:.10g} N·m。每组内同时加载，各组分别筛选。</p>',source,
             f'<p>输入材料参数　E = {num(s.e_mpa)} MPa，ν = {num(s.poisson)}，G ≈ {s.shear:.8g} MPa，'
             f'密度 {num(s.density)} kg/m³，屈服强度 {num(s.yield_mpa)} MPa。请按实际材料核实。</p>',
             f'<p>要求轮毂中心合位移 ≤ {num(s.displacement)} mm，扭角幅值 ≤ {num(s.twist_deg)}°，'
             f'名义屈服安全系数 ≥ {num(s.required)}。单支点反力上限 {limit(s.bearing_cap,"N")}，'
             f'质量上限 {limit(s.mass_cap,"kg")}。各上限含等号。显示值经舍入。</p>',
             '<h2>当前直径的组合校核</h2>',_table(CASE_HEAD,results(o)),f'<p>{control(o)}</p>',
             f'<h2>组合 {combo+1} 的反力与关键截面</h2>',_table(REACTION_HEAD,reactions(r)),
             _table(STATION_HEAD,stations(r)),key_section,
             '<h2>全部直径</h2>',_table(HEADINGS,option_rows(plan)),
             '<h2>如何复算</h2><p>分两个平面求支承反力，合弯矩取两分量的平方和开方。'
             '逐段用 I = πd⁴/64 积分 M m/(EI)，m 为测点同方向单位力弯矩图。'
             '扭转用 J = 2I、G = E/[2(1+ν)]、φ = Tℓ/(GJ)，ℓ 为两轮毂中心间距，结果从弧度换成度。</p>',
             '<p>外缘弯曲和扭剪应力分别为 32M/(πd³) 与 16|T|/(πd³)。'
             '等效应力取 √(σ² + 3τ²)。同组、同截面组合后再取最大值，安全系数为屈服强度除以该值。'
             '轴肩取小径侧，轮毂取传扭侧。质量只计实心轴，长度单位 mm，计算时扭矩换成 N·mm。</p>',
             '<details><summary>复算输入</summary>',MARKER.decode(),escape(doc),'</pre></details>',
             f'<footer>{NOTE}</footer></body></html>']
    return "".join(parts).encode("utf-8")


def verify(raw):
    if type(raw) is not bytes or len(raw)>1024*1024:
        raise ValueError("请载入不超过 1 MiB 的原始传动轴 HTML 核算单。")
    try:
        match = re.search(r'<pre id="shaft-v1">([^<]{1,24000})</pre>',raw.decode("utf-8"))
        if not match:
            raise ValueError
        data = json.loads(unescape(match[1]))
        spec = data["spec"]
        if type(spec["diameters"]) is not list or type(spec["combos"]) is not list or len(spec["combos"])>8:
            raise ValueError
        spec["diameters"] = tuple(spec["diameters"])
        spec["combos"] = tuple(Factors(**v) for v in spec["combos"])
        if "drive" in spec:
            spec["drive"] = Drive(**spec["drive"])
        if "key" in spec:
            spec["key"] = ParallelKey(**spec["key"])
        if "gears" in spec:
            spec["gears"] = SpurGears(**spec["gears"])
        plan = design(Spec(**spec))
        i,j = data["selected"],data["combo"]
        expected = html_bytes(plan,i,j)
    except (KeyError,IndexError,ValueError,ArithmeticError,RecursionError,TypeError):
        raise ValueError("无法复算，请使用原始传动轴核算单。") from None
    if expected!=raw:
        raise ValueError("核算单与重新计算的结果不一致。")
    return plan,i,j


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("file",type=Path)
    args = parser.parse_args()
    try:
        with args.file.open("rb") as f:
            plan,i,j = verify(f.read(1024*1024+1))
        print(f"复算通过，{len(plan.feasible)} 个直径入围，查看直径 {num(plan.options[i].diameter)} mm、组合 {j+1}。")
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
