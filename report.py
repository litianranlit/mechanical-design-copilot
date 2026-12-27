"""可独立保存和打印的计算书及其采样数据。仅使用标准库。"""
import csv
import json
from decimal import Decimal, localcontext
from html import escape
from io import StringIO

from beam import Beam, Result, compare
from intake import Inputs, LABELS


def centerline(beam: Beam, row: Result):
    """未变形轴线上的位置与真实位移，向上为正。"""
    t = [i / 100 for i in range(101)]
    return ([u * beam.length_mm for u in t],
            [-row.deflection_mm * (u**2 * (3 - u) / 2) for u in t])


def curve_csv(beam: Beam, row: Result) -> bytes:
    """导出同一组采样点。竖向值带符号，不应用三维显示倍率。"""
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["height_mm", "x_mm", "uz_mm"])
    for x, z in zip(*centerline(beam, row)):
        writer.writerow([row.height_mm, x, z])
    return output.getvalue().encode("ascii")


def tradeoff(beam: Beam, row: Result, best: Result):
    """推荐与另一合格项比较。即使质量的显示数字相同也能给出差值。"""
    delta = beam.mass_kg_exact(row.height_mm) - beam.mass_kg_exact(best.height_mm)
    tie = "浮点质量相同。" if row.mass_kg == best.mass_kg else ""
    return f"{tie}下挠更小，质量增加约 {delta:.8g} kg。"


def comparison_text(beam, row, limit):
    excess = beam.excess_mm(row.height_mm, limit)
    if row.deflection_mm == limit and excess:
        relation = "高于" if excess > 0 else "低于"
        return f"下挠显示为 {row.deflection_mm} mm，精确值{relation}上限约 {abs(excess):.8g} mm"
    sign = ">" if excess > 0 else "≤"
    return f"下挠 {row.deflection_mm} mm {sign} {limit} mm"


def shortfall(beam, rows, limit):
    # 同一工况下 δ 与 h 的三次方成反比，即使显示值相同也能找出最小下挠。
    closest = max(rows, key=lambda row: row.height_mm)
    if closest.deflection_mm == limit:
        return (f"高度 {closest.height_mm} mm 的下挠最小，"
                f"按精确值仍超出 {limit} mm 上限约 {beam.excess_mm(closest.height_mm, limit):.8g} mm。")
    return (f"高度 {closest.height_mm} mm 的下挠最小，为 {closest.deflection_mm} mm，"
            f"仍比上限 {limit} mm 多 {beam.excess_mm(closest.height_mm, limit):.6g} mm。")


def loading_diagram(beam: Beam, height_mm: float, *, standalone=False):
    """侧视为示意。截面统一缩放，数值标注放在固定区域。"""
    b, h = beam.width_mm, height_mm
    span = max(b, h)
    w, d = 92 * (b / span), 92 * (h / span)
    wall = " ".join(f"M44 {y}l-12 10" for y in range(48, 122, 9))
    # 只有作为独立图片时需要 XML 命名空间。保持原计算书逐字节兼容，旧 ZIP 才能复算。
    namespace = ' xmlns="http://www.w3.org/2000/svg"' if standalone else ""
    return f"""<svg viewBox="0 0 660 184"{namespace} role="img" aria-label="左端固定，右端集中力向下，右图为自由端截面">
<g fill="none" stroke="#203749" stroke-width="1.6">
<path d="{wall} M44 46V131"/>
<rect x="44" y="73" width="348" height="28" fill="#d7efec"/>
<path d="M44 87H392" stroke-dasharray="8 4"/>
<path d="M44 111V136 M392 111V136 M44 130H392 M52 126L44 130L52 134 M384 126L392 130L384 134"/>
<path d="M392 18V70" stroke="#ab4916" stroke-width="3"/>
<path d="M386 59L392 72L398 59Z" fill="#ab4916" stroke="none"/>
<rect id="section" x="{538-w/2}" y="{85-d/2}" width="{w}" height="{d}" fill="#d7efec"/>
<path d="M479 85H597 M538 26V144" stroke-dasharray="6 4"/>
</g>
<g font-size="14" fill="#203749">
<text x="16" y="28">固定端</text><text x="374" y="34" text-anchor="end" fill="#923e12">F = {beam.force_n} N</text>
<text x="400" y="56">−Z</text><text x="400" y="99">+X</text>
<text x="218" y="155" text-anchor="middle">L = {beam.length_mm} mm</text>
<text x="546" y="24">+Z</text><text x="602" y="90">+Y</text>
<text x="538" y="158" text-anchor="middle">b = {b} mm</text>
<text x="538" y="178" text-anchor="middle">h = {h} mm</text>
</g></svg>"""


def loading_svg(beam: Beam, row: Result):
    return f"""<figure>
{loading_diagram(beam, row.height_mm)}
<figcaption>图 1　侧视示意（不按比例）。右侧从自由端沿 −X 看，水平宽 b、竖直高 h 等比例绘制。</figcaption>
</figure>"""


def curve_svg(beam: Beam, row: Result, best: Result | None = None):
    """两条曲线共用坐标系。极近的曲线可能重合，保留端点数字。"""
    other = best if best != row else None
    scale = max(row.deflection_mm, other.deflection_mm if other else 0)

    def line(candidate, style):
        x, z = centerline(beam, candidate)
        points = " ".join(f"{60+490*(u/beam.length_mm):.2f},{30-120*(v/scale):.2f}"
                          for u, v in zip(x, z))
        return f'<polyline points="{points}" fill="none" {style}/>'

    selected = line(row, 'stroke="#087970" stroke-width="3"')
    reference = legend = ""
    if other:
        reference = line(other, 'stroke="#37455c" stroke-dasharray="7 5" stroke-width="2"')
        legend = f"虚线为推荐项 h = {other.height_mm} mm，端点 −{other.deflection_mm} mm。"
    return f"""<figure>
<svg viewBox="0 0 610 196" role="img" aria-label="从固定端到自由端的竖向位移曲线">
<path d="M60 150V30H550V150Z M305 30V150 M60 90H550" fill="none" stroke="#96a8b5" stroke-dasharray="4 4"/>
<path d="M60 150V30H550" fill="none" stroke="#203749"/>
{selected}{reference}
<circle cx="550" cy="{30+120*(row.deflection_mm/scale):.2f}" r="4" fill="#087970"/>
<g fill="#203749" font-size="14">
<text x="48" y="34" text-anchor="end">0</text>
<text x="60" y="18">竖向位移 / mm</text>
<text x="550" y="18" text-anchor="end">底线 −{scale} mm</text>
<text x="60" y="176">固定端</text>
<text x="305" y="176" text-anchor="middle">L / 2</text>
<text x="550" y="176" text-anchor="end">L</text>
</g></svg>
<figcaption>图 2　实线为查看项 h = {row.height_mm} mm，端点 −{row.deflection_mm} mm。{legend}
向上为正，横纵轴独立缩放。两端之间等分 100 段。</figcaption>
</figure>"""


def unit_check(beam: Beam, row: Result):
    """按输入的十进制表示，改用 m、Pa 及消去 I 的公式独立复算。"""
    with localcontext() as ctx:
        ctx.prec = 40
        length, width, height = (Decimal(str(n)) / 1000
                                 for n in (beam.length_mm, beam.width_mm, row.height_mm))
        force = Decimal(str(beam.force_n))
        modulus = Decimal(str(beam.e_mpa)) * 10**6
        volume = length * width * height
        mass = Decimal(str(beam.density_kg_m3)) * volume
        stress = 6 * force * length / (width * height**2) / 10**6
        tip = 4 * force * length**3 / (modulus * width * height**3) * 1000
        errors = [abs(Decimal(str(value)) - ref) / ref for value, ref in (
            (row.mass_kg, mass), (row.stress_mpa, stress), (row.deflection_mm, tip))]
        return volume, mass, stress, tip, max(errors)


def model_notes(beam, rows):
    """只指出明显违反几何假设的情况。不给出适用性或强度合格界限。"""
    length = beam.length_mm
    deep = [r for r in rows if r.height_mm >= length]
    large = [r for r in rows if beam.excess_mm(r.height_mm, length) >= 0]
    if deep:
        yield (f"模型提示　{len(deep)} 项的截面高度不小于梁长，"
               "请核对宽高方向和单位，并复核忽略剪切变形的假设。")
    if large:
        yield (f"模型提示　{len(large)} 项的计算下挠不小于梁长，已超出小挠度假设。"
               "请核对单位与工况，达标列仅表示公式值满足上限。")


def precision_notes(beam: Beam, rows: list[Result], limit: float):
    """即使查看其他项也要看得到可能影响结论的精度问题。"""
    feasible = [row.mass_kg for row in rows if beam.excess_mm(row.height_mm, limit) <= 0]
    if feasible and feasible.count(min(feasible)) > 1:
        yield "精度提示　最轻的合格项浮点质量相同，按质量与高度成正比的关系选较低截面。"
    for row in rows:
        _, _, _, _, error = unit_check(beam, row)
        if row.deflection_mm == limit and beam.excess_mm(row.height_mm, limit):
            yield (f"临界提示　h = {row.height_mm} mm，{comparison_text(beam, row, limit)}。"
                   "按十进制输入精确比较，显示舍入不影响筛选。")
        if error > Decimal("1e-12"):
            yield (f"精度提示　h = {row.height_mm} mm，质量、应力和下挠的最大相对差"
                   f"约为 {error:.2E}，超过 10⁻¹²，请检查数值范围。")


def worked(beam: Beam, row: Result, limit: float):
    length, b, h = beam.length_mm, beam.width_mm, row.height_mm
    force, e, rho = beam.force_n, beam.e_mpa, beam.density_kg_m3
    inertia, _ = beam.bending_terms(h)
    # 直接求十进制乘积，避免代入过程因中间舍入而失真。
    with localcontext() as ctx:
        ctx.prec = sum(len(str(v)) for v in (force, length, b, h))
        moment = Decimal(str(force)) * Decimal(str(length))
        volume_mm3 = Decimal(str(length)) * Decimal(str(b)) * Decimal(str(h))
        if volume_mm3 == volume_mm3.to_integral_value() and volume_mm3.adjusted() < 15:
            volume_mm3 = format(volume_mm3, ".1f" if any(type(v) is float for v in (length, b, h)) else ".0f")
    volume, mass, stress, tip, error = unit_check(beam, row)
    difference = f"{error:.2E}" if error else "0"
    decision = "达标" if beam.excess_mm(h, limit) <= 0 else "超限"
    check = "在 10⁻¹² 以内" if error <= Decimal("1e-12") else "超过 10⁻¹²，请检查数值范围与计算精度"
    return f"""<ol>
<li>截面二次矩 I = bh³/12 = {b} × {h}³ / 12 ≈ {inertia} mm⁴</li>
<li>固定端弯矩 M = FL = {force} × {length} = {moment} N·mm</li>
<li>最大弯曲正应力 σ = Mh/(2I) = {moment} × {h} / (2 × {inertia}) ≈ {row.stress_mpa} MPa</li>
<li>自由端下挠 δ = FL³/(3EI) = {force} × {length}³ / (3 × {e} × {inertia}) ≈ {row.deflection_mm} mm</li>
<li>未变形体积 V = Lbh = {length} × {b} × {h} = {volume_mm3} mm³ ≈ {volume.normalize()} m³</li>
<li>质量 m = ρV = {rho} × {volume_mm3} × 10⁻⁹ ≈ {row.mass_kg} kg</li>
<li>令 t = x/L，位移 u<sub>z</sub> = −δ t²(3−t)/2。中点 x = {length/2} mm，u<sub>z</sub> = −5δ/16 = −{row.deflection_mm*(5/16)} mm。</li>
</ol>
<p class="result">下挠判定　{comparison_text(beam, row, limit)}，{decision}。</p>
<h2>单位与精度核对</h2>
<p>1 MPa = 1 N/mm² = 10⁶ Pa，1 mm³ = 10⁻⁹ m³。将尺寸换为 m、E 换为 Pa，用十进制 40 位有效数字复算，再换回表中单位。</p>
<p>ρLbh ≈ {mass:.12g} kg，6FL/(bh²) ≈ {stress:.12g} MPa，4FL³/(Ebh³) ≈ {tip:.12g} mm。
三项最大相对差约 {difference}，{check}。核对值最多显示 12 位有效数字，不参与筛选。</p>"""

STYLE = """
@page {size:A4 portrait;margin:14mm 15mm}
*{box-sizing:border-box}
body{margin:0;background:#edf2f4;color:#203749;font:16px/1.6 "Microsoft YaHei",sans-serif;
     font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main,article{max-width:920px;margin:24px auto;background:white;padding:4%}
h1{font-size:1.65em;line-height:1.3;margin:0 0 .6em}
h2{font-size:1.15em;margin:1em 0 .4em;color:#08675f;break-after:avoid}
header{border-top:3px solid #087970;padding:.5em 0;color:#43586d;letter-spacing:.08em}
p,figure,ol,ul{margin:.55em 0}ol,ul{padding-left:1.6em}
li{margin:.2em 0}figure,li,tr,.result{break-inside:avoid}
.result{padding:.45em .8em;border-left:4px solid #087970;background:#edf6f4}
svg{width:100%;display:block;max-width:660px;margin:auto}
figcaption,ul{font-size:.9em;color:#43586d}
section{overflow:auto}table{width:100%;border-collapse:collapse;font-size:.92em}
th,td{padding:.45em;border-bottom:1px solid #b5c4cb;text-align:right;white-space:nowrap}
th{border-top:1px solid #203749}td:last-child{font-weight:bold}
@media screen and (max-width:600px){
 main,article{margin:8px auto;padding:14px;font-size:15px}
 h1{font-size:1.35em}
}
@media print{
 body{font-size:10pt;line-height:1.45;background:white;color:black}
 main,article{margin:0;padding:0;max-width:none}
 article{break-before:page}section{overflow:visible}
 table{table-layout:fixed;font-size:9pt}
 th,td{white-space:normal;padding:.35em;overflow-wrap:anywhere}
 th:nth-child(5){width:8%}th:last-child{width:14%}
 thead{display:table-header-group}
 svg{max-width:155mm}
 p{orphans:2;widows:2}
}
"""


def report(beam: Beam, rows: list[Result], limit: float, best: Result | None,
           selected: Result, sources: dict[str, str] | None = None):
    """拒绝混入上一组选择或结论。主表保留可往返的浮点表示。"""
    inputs = Inputs(beam, tuple(r.height_mm for r in rows), limit)
    expected, winner = compare(beam, inputs.heights_mm, limit)
    if list(rows) != expected or best != winner or rows.count(selected) != 1:
        raise ValueError("计算书的输入、候选、推荐与查看项不一致，请重新计算")
    # 仅保存核对后的数值和选行索引。复算时重新生成所有结果与图形。
    snapshot = escape(json.dumps({"inputs": inputs.values(), "view": rows.index(selected)}))
    if best is None:
        conclusion = "无符合条件的方案。" + shortfall(beam, rows, limit)
    else:
        conclusion = f"满足挠度要求的最轻方案为 {best.height_mm} mm，质量 {best.mass_kg} kg。"
    if (excess := beam.excess_mm(selected.height_mm, limit)) > 0:
        summary = f"下挠超限，超过上限约 {excess:.8g} mm。"
    elif selected == best:
        summary = "满足要求，已选为推荐项。"
    else:
        summary = "满足要求。与推荐项相比，" + tradeoff(beam, selected, best)
    warnings = "".join(f'<p class="result"><strong>{note}</strong></p>'
                       for note in precision_notes(beam, rows, limit))
    warnings += "".join(f'<p class="result"><strong>{note}</strong></p>'
                        for note in model_notes(beam, rows))
    provenance = ""
    if sources:
        items = "".join(f'<li data-field="{key}">{label} · {escape(sources[key])}</li>'
                        for key, label in LABELS.items())
        provenance = f"<h2>确认时的字段来源</h2><ul>{items}</ul>"
    table = []
    for row in rows:
        roles = []
        if row == best:
            roles.append("推荐")
        if row == selected:
            roles.append("查看")
        status = "是" if beam.excess_mm(row.height_mm, limit) <= 0 else "否"
        table.append(
            f"<tr><td>{row.height_mm}</td><td>{row.mass_kg}</td><td>{row.stress_mpa}</td>"
            f"<td>{row.deflection_mm}</td><td>{status}</td><td>{' / '.join(roles)}</td></tr>"
        )
    height = selected.height_mm
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="beam-v1" content="{snapshot}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>悬臂梁计算书 · h = {height} mm</title>
<style>{STYLE}</style></head><body>
<main>
<header>01　方案比较　/　自由端集中力</header>
<h1>实心矩形悬臂梁计算书</h1>
<p class="result"><strong>{conclusion}</strong><br>
当前查看高度 {height} mm，质量 {selected.mass_kg} kg。{summary}</p>
{warnings}
<h2>计算条件与查看项</h2>
<p>左端固定，右端竖直向下集中力 F = {beam.force_n} N。L = {beam.length_mm} mm，
水平宽度 b = {beam.width_mm} mm，竖直高度 h = {height} mm。E = {beam.e_mpa} MPa，ρ = {beam.density_kg_m3} kg/m³。</p>
{loading_svg(beam, selected)}
<h2>候选截面　δ ≤ {limit} mm</h2>
<p>仅以自由端下挠筛选，按质量从合格项中选最轻者。按十进制输入用分数精确比较，显示值取近似。表中应力和下挠均取绝对值。</p>
<section><table><thead><tr><th>h / mm</th><th>质量 / kg</th><th>最大弯曲正应力 / MPa</th>
<th>下挠 / mm</th><th>达标</th><th>标记</th></tr></thead><tbody>{''.join(table)}</tbody></table></section>
<p>均匀线弹性、等截面、小挠度 Euler–Bernoulli 梁，忽略自重、剪切变形与连接局部效应。未校核强度，仅供教学。</p>
{provenance}
</main>
<article>
<header>02　查看项复算　/　h = {height} mm</header>
<h1>固定端内力与自由端位移</h1>
<p>固定端中心为原点。沿 X、Y、Z 的尺寸依次为 {beam.length_mm} × {beam.width_mm} × {height} mm，集中力沿 −Z。</p>
{curve_svg(beam, selected, best)}
<h2>逐步代入　mm · N · MPa · kg/m³</h2>
{worked(beam, selected, limit)}
</article>
</body></html>"""
