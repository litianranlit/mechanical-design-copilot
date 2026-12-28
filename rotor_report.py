"""联算核算单、轴系剖面和可复算设计包。重载时只读输入，逐文件重建核对。"""
import csv
from html import escape
from io import BytesIO, StringIO
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_STORED

from rotor import assess, parts
from rotor_assist import fmt, summary, advice, damage_text, bearing_text
from rotor_cad import ASSEMBLY_NOTE, volumes
from rotor_fem import simulate, beam_vtk
from rotor_input import decode, encode, MAX_INPUT
from rotor_life import DUTY_NOTE, BEARING_NOTE, FATIGUE_NOTE
from shaft_report import html_bytes

MAX_BUNDLE = 4*1024*1024
NOTICE = "仅供静力与稳态寿命教学初筛，不能作为实际制造、采购或安全运行的依据。"


def _csv(columns, rows):
    text = StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(columns)
    writer.writerows(rows)
    return text.getvalue().encode("utf-8-sig")


def _table(columns, rows):
    head = "".join(f"<th>{escape(str(label))}</th>" for label in columns)
    body = "".join("<tr>"+"".join(f"<td>{escape(str(x))}</td>" for x in row)+"</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


RANK_HEAD = ("轴径 mm", "轴毛坯 kg", "轮毂位移 mm", "轴承 A", "轴承 B", "最大 D", "结论")
SUPPORT_HEAD = ("支点", "代号", "外径 × 宽 mm", "C / C₀ N", "脂润滑限速", "L10h 小时", "静载系数", "判定")
DAMAGE_HEAD = ("截面", "组合", "循环数", "弯曲幅 MPa", "等效均值 MPa", "修正幅 MPa", "寿命 周次", "损伤份额", "提示")
PART_HEAD = ("零件", "起点 X", "长度", "内径", "外径", "净体积 mm³", "说明")


def ranks(study):
    for r in study.candidates:
        a, b = (s.chosen.bearing.code if s.chosen else "—" for s in r.supports)
        yield (fmt(r.diameter, 15), fmt(r.option.mass), fmt(max(r.peak_pair)), a, b,
               fmt(r.fatigue.worst.damage), "、".join(r.failures) or "入围")


def bearings(row):
    for side in row.supports:
        for rating in side.trials:
            b = rating.bearing
            yield (side.side, b.code, f"{b.od:g} × {b.width:g}", f"{b.dynamic:g} / {b.static:g}", fmt(b.grease_rpm),
                   fmt(rating.life_h, 8), fmt(rating.static_factor),
                   "、".join(rating.failures) or ("初选" if rating == side.chosen else "可选"))


def blocks(row):
    for station in row.fatigue.stations:
        for b in station.blocks:
            note = b.issue or ("无弯曲循环" if not b.alternating else
                               "低应力外推" if b.cycles > 1e6 else "标定区间")
            yield (station.label, b.number, fmt(b.turns, 9), fmt(b.alternating), fmt(b.mean),
                   fmt(b.corrected), fmt(b.cycles, 8), fmt(b.damage, 9), note)


def bom(study, row):
    net = volumes(study, row)
    for p in parts(study, row):
        yield (p.label, fmt(p.start, 12), fmt(p.length, 12), fmt(p.bore) if p.bore else "—",
               fmt(p.od) if p.od else "—", fmt(net[p.tag], 9), p.note)


def section_svg(study, row):
    """半剖布置图，轴承以整体环形包络显示，正 Z 上方为键。"""
    s, d = study.plan.spec, row.diameter
    items = parts(study, row)
    scale = min(848/float(s.length), 194/max(p.od for p in items))
    def x(value):
        return 460 + (value-s.span/2)*scale

    def rect(start, end, bottom, top, color):
        return (f'<rect x="{x(start):.4f}" y="{143-scale*top:.4f}" width="{(end-start)*scale:.4f}" '
                f'height="{(top-bottom)*scale:.4f}" fill="{color}" stroke="#143547" stroke-width=".65"/>')

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 300" role="img">',
           '<title>阶梯轴、轴承、隔圈与轮毂的轴向剖面</title>',
           '<rect width="920" height="300" rx="14" fill="#f1f6f8"/>',
           '<g font-family="Segoe UI,Microsoft YaHei,sans-serif" text-anchor="middle" fill="#153849" font-size="16">']
    edge, length, radius = s.seat/2, s.span, s.journal/2
    for left, right, r in ((-edge, edge, radius), (edge, length-edge, d/2), (length-edge, length+edge, radius)):
        svg.append(rect(left, right, -r, r, "#a9c0cc"))
    for p in items[1:]:
        if p.tag.startswith("key"):
            lo, hi = (d-s.key.height)/2, (d+s.key.height)/2
            center = (p.start+p.end)/2
            svg.append(rect(center-s.hub_width/2, center+s.hub_width/2, d/2, hi, "#f1f6f8"))
            svg.append(rect(p.start, p.end, lo, hi, "#f2a745"))
            continue
        color = "#137a79" if p.tag.startswith("hub") else "#355892" if p.tag.startswith("bearing") else "#cf8053"
        for a, b in ((p.bore/2, p.od/2), (-p.od/2, -p.bore/2)):
            svg.append(rect(p.start, p.end, a, b, color))
    svg.append('<path d="M20 143H900" stroke="#143547" stroke-dasharray="12 5 2 5"/>')
    for u, v in ((0, "A"), (s.x1, "1"), (s.x2, "2"), (s.span, "B")):
        svg.append(f'<path d="M{x(u):.3f} 38V247" stroke="#456371" stroke-dasharray="3 5"/>')
        svg.append(f'<text x="{x(u):.3f}" y="27" font-weight="bold">{v}</text>')
    svg.append(f'<text x="460" y="276">支承 A — B　{fmt(s.span)} mm　 /　轴身 Ø{fmt(d)} mm　 /　轮毂 1、2</text></g></svg>')
    return "".join(svg)


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f2f6f7;color:#193344;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1060px;padding:24px;margin:auto}section,header{background:white;border:1px solid #d3e1e6;border-radius:12px;padding:20px;margin-bottom:16px}
header{border-top:5px solid #117673}h1,h2{line-height:1.35;margin:8px 0 14px}h1{font-size:clamp(24px,4vw,34px)}h2{font-size:21px}
b{color:#116c69}.warn{color:#943b20}p{margin:8px 0 12px}small{color:#455c6e}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:8px;text-align:right;border-bottom:1px solid #dce6e9;white-space:nowrap}th{background:#173b4c;color:white}td:first-child,th:first-child,td:last-child{text-align:left}
td:last-child{min-width:86px;white-space:normal}tr:nth-child(even){background:#f2f7f9}svg{display:block;width:100%;margin:12px 0}
@media(max-width:620px){main{padding:8px}section,header{padding:14px}}
@media print{@page{size:A4 landscape;margin:10mm}main{max-width:none;padding:0}body{font-size:10pt;background:white}section,header{border:0;margin:0;padding:6px}table{font-size:9pt}td,th{padding:4px}th{color:#173b4c}.scroll{overflow:visible}tr,svg{break-inside:avoid}h2{break-after:avoid}svg{max-height:200px}}
"""


def html(study, row, field):
    cfg, s = study.settings, study.plan.spec
    duty, curve = cfg.duty, cfg.curve
    best = study.preferred
    verdict = "推荐 "+summary(best) if best else "本轮没有满足全部条件的轴径。"
    warn = "warn" if row.failures else ""
    pages = [f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
             f'<title>轴系联算 · Ø{fmt(row.diameter)} mm</title><style>{STYLE}</style><main><header>',
             f'<b>机械设计助手　 /　 轴系联算　 /　 {s.goal}</b><h1>{escape(verdict)}</h1>',
             f'<p class="{warn}">当前查看 {escape(summary(row))}组合 {field.number}。</p>',
             f'<p>{len(study.plan.feasible)} 档通过原静力条件，{len(study.accepted)} / {len(study.candidates)} 档通过联算。'
             f'{escape(advice(study,row))}</p><small>{NOTICE}</small></header>',
             '<section><h2>候选对照</h2>', _table(RANK_HEAD, ranks(study)),
             '<p>位移取所有组合、两个轮毂中心的最大合位移。质量按未开槽轴毛坯，轴系附件另计。详细基础输入见 shaft.html 和 input.json。</p></section>',
             f'<section><h2>运行谱与支承反力</h2><p>{duty.rpm:g} r/min，目标 {duty.hours:g} h。{DUTY_NOTE}</p>',
             _table(("组合", "运行占比 %", "扭矩 N·m", "A 端径向 N", "B 端径向 N", "轮毂位移 mm"),
                    ((i+1, fmt(w), fmt(row.option.results[i].actions[4]/1000),
                      *(fmt(side.loads[i]) for side in row.supports), fmt(row.peak_pair[i]))
                     for i,w in enumerate(duty.shares))),
             f'<h2>轴承初选</h2><p>轴颈 Ø{fmt(s.journal)} × {fmt(s.seat)} mm，外径上限 {fmt(cfg.fit.max_od)} mm，'
             f'静载系数至少 {fmt(cfg.fit.static_min)}。P = (Σ wᵢ Fᵢ³)^(1/3)，L10h = 10⁶ (C/P)³ / (60 n)。</p>']
    for side in row.supports:
        pages.append(f'<p>{bearing_text(side)}所需 C ≥ {side.required_c:.7g} N，C₀ ≥ {side.required_c0:.7g} N。</p>')
    pages.extend([_table(SUPPORT_HEAD, bearings(row)), f'<p>{BEARING_NOTE}</p></section>',
                  f'<section><h2>疲劳损伤</h2><p>{damage_text(row)}</p>',
                  f'<p>抗拉强度 {curve.ultimate:g} MPa。10³ / 10⁶ 周次应力幅 {curve.at_1k:g} / {curve.at_1m:g} MPa，'
                  f'弯曲、扭转系数 {curve.bending:g} / {curve.torsion:g}。修正幅 = 弯曲幅 / (1 − 等效均值 / 抗拉强度)，'
                  f'每个截面 D = Σ nᵢ / Nᵢ。{FATIGUE_NOTE}</p>',
                  _table(DAMAGE_HEAD, blocks(row)),
                  _table(("截面", "位置 mm", "累积损伤 D", "估算小时"),
                         ((st.label, fmt(st.x), fmt(st.damage), fmt(st.life_h)) for st in row.fatigue.stations)),
                  '<p>横线表示超出模型范围或没有可计算的弯曲循环。单个截面不可计算时禁止联合推荐。</p></section>',
                  f'<section><h2>组合 {field.number} · 梁有限元</h2>',
                  f'<p>{len(field.elements)} 个梁单元，节点最大合位移 {field.peak.displacement:.7g} mm，'
                  f'位于 X = {fmt(field.peak.x)} mm。该组合轮毂最大合位移 {fmt(row.peak_pair[field.number-1])} mm，'
                  f'限值 {fmt(s.displacement)} mm 仅适用于轮毂测点。</p>',
                  '<p>A、B 径向刚度分别为 '+"、".join("刚性" if k is None else f"{k:g} N/mm" for k in cfg.boundary.stiffness)+
                  f'。最大名义等效应力 {fmt(field.stress)} MPa，梁应变能 {fmt(field.strain_energy)} N·mm，'
                  f'支承储能 {fmt(field.support_energy)} N·mm，外力功 {fmt(field.external_half_work)} N·mm。</p>'
                  '<p>采用双平面小挠度梁和扭转单元。未计横向剪切。独立三维实体结果不参与本报告的筛选。</p></section>',
                  '<section><h2>布置与物料清单</h2>',
                  f'<p>轮毂剩余壁厚 {fmt(row.mounting.wall)} mm，三处轴向间距 '+
                  " / ".join(map(fmt, row.mounting.clearances))+' mm。</p>'])
    if row.failures:
        pages.append('<p class="warn">当前直径未入围，不生成装配清单。</p>')
    else:
        pages.extend([section_svg(study, row), _table(PART_HEAD, bom(study, row))])
    pages.append(f'<p>长度单位 mm。{ASSEMBLY_NOTE}</p></section></main></html>')
    return "".join(pages).encode("utf8")


def build(study, row, case):
    raw = encode(study.plan.spec, study.settings, row.diameter, case)
    if row != study.select(row.diameter):
        raise ValueError("请选择本轮查看项。")
    oi = study.plan.options.index(row.option)
    fields = [simulate(study.plan.spec, row.option, r, study.settings.boundary) for r in row.option.results]
    current = fields[case-1]
    files = {"input.json": raw, "report.html": html(study, row, current),
             "shaft.html": html_bytes(study.plan, oi, case-1),
             "candidates.csv": _csv(RANK_HEAD, ranks(study)), "bearings.csv": _csv(SUPPORT_HEAD, bearings(row)),
             "fatigue.csv": _csv(DAMAGE_HEAD, blocks(row)), "beam.vtk": beam_vtk(current)}
    files["nodes.csv"] = _csv(("组合","X_mm","Uy_mm","Uz_mm","合位移_mm","绕轴转角_deg"),
                              ((field.number, n.x, n.y, n.z, n.displacement, n.twist_deg)
                               for field in fields for n in field.nodes))
    if not row.failures:
        files["parts.csv"] = _csv(PART_HEAD, bom(study, row))
        files["layout.svg"] = section_svg(study, row).encode("utf8")
    notes = ("请先打开 report.html。shaft.html 只复算原来的静力条件，联合筛选以 report.html 为准。\n"
             "上传完整 ZIP 可重新计算并重建文件。input.json 可编辑，修改后请单独载入。\n"
             "beam.vtk 只记录当前组合；nodes.csv 包含所有组合。三维实体结果和 STEP 另行导出。\n"
             "轴承额定值请对照项目文档与厂商最新目录。"+NOTICE+"\n")
    files["readme.txt"] = notes.encode("utf-8-sig")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as z:
        for name, data in files.items():
            info = ZipInfo(name)
            info.create_system = 0
            z.writestr(info, data)
    if buffer.tell() > MAX_BUNDLE:
        raise ValueError("联算文件超过 4 MiB，请减少候选。")
    return files, buffer.getvalue()


def restore(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BUNDLE:
        raise ValueError("请选择最大 4 MiB 的原始联算 ZIP。")
    try:
        with ZipFile(BytesIO(raw)) as z:
            entries = z.infolist()
            if len(entries) not in (9, 11):
                raise ValueError
            first = entries[0]
            if (first.orig_filename != "input.json" or first.file_size > MAX_INPUT or first.flag_bits
                    or first.compress_type != ZIP_STORED or first.compress_size != first.file_size):
                raise ValueError
            s, cfg, d, case = decode(z.read(first))
        study = assess(s, cfg)
        _, expected = build(study, study.select(d), case)
    except (BadZipFile, TypeError, KeyError, ValueError, ArithmeticError, RuntimeError, OSError, EOFError):
        raise ValueError("无法复算，请使用本程序导出的原始联算 ZIP。") from None
    if raw != expected:
        raise ValueError("联算 ZIP 与复算结果不一致，请核对原件。")
    return study, d, case
