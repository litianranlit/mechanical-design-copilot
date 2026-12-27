"""联合选型归档。HTML 保留生成条件与分组、入围摘要，CSV 保留全部试算和排除项。"""
import argparse
import csv
from dataclasses import asdict
from html import escape, unescape
from io import StringIO
import json
from pathlib import Path
import re

from portfolio import Duty, Space, Stock, Search, SOURCES, NOTE, optimize, num
from portfolio_explain import basis, conditions, explain, substitutions, status
from profile_geometry import diagram

FIELDS = ("名次","材料","截面","外宽_mm","高度或外径_mm","厚度_mm","E_MPa","密度_kg_m3",
          "面积_mm2","水平轴二次矩_mm4","质量_kg","端部下挠_mm","弯曲正应力_MPa","结果","非支配","折中损失")
MARKER = b'<pre id="portfolio-v1">'


def _loss(value):
    if value is None:
        return ""
    try:
        approximate = float(value)
    except OverflowError:
        return format(value,".16g")
    return approximate if approximate or not value else format(value,".16g")


def records(p):
    for i,d in enumerate(p.ranked + p.rejected,1):
        k, m = d.section, d.stock
        yield (i if not d.reasons else "",m.name,k.kind,k.b,k.h,k.t or "",m.e_mpa,m.density,
               float(d.area),float(d.inertia),d.row.mass_kg,d.row.deflection_mm,d.row.stress_mpa,status(d),
               "" if d.reasons else "是" if d.efficient else "否",_loss(d.loss))
    for k in p.invalid:
        for m in p.space.stocks_for(k.kind):
            yield ("",m.name,k.kind,k.b,k.h,k.t,m.e_mpa,m.density,"","","","","",k.invalid,"","")


def csv_bytes(p):
    data = StringIO(newline="")
    out = csv.writer(data)
    out.writerow(FIELDS)
    out.writerows(records(p))
    return data.getvalue().encode("utf-8-sig")


def group_rows(p):
    for (m,k),(n,total,rank) in p.leaders().items():
        best = p.ranked[rank-1] if rank else None
        yield (m.name,k,f"{n} / {total}",str(rank) if rank else "—",best.section.size if best else "—",
               f"{best.mass:.7g}" if best else "—", f"{best.tip:.7g}" if best else "—")


def _table(head, rows):
    def line(row, tag):
        return "<tr>"+"".join(f"<{tag}>{escape(str(x))}</{tag}>" for x in row)+"</tr>"
    return ("<div><table><thead>"+line(head,"th")+"</thead><tbody>"
            +"".join(line(row,"td") for row in rows)+"</tbody></table></div>")


_STYLE = """body{font:16px/1.7 system-ui;color:#193b4b;max-width:1050px;margin:auto;padding:2rem}
h1,h2{line-height:1.35;color:#0c5452}h2{margin:1.8em 0 .6em}small,a{color:#076b64}aside{padding:.25rem 1rem;background:#ecf7f4;border-left:4px solid #158379}
article{display:grid;grid-template-columns:minmax(160px,270px) 1fr;align-items:center;gap:1.5rem}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:.42rem .65rem;text-align:right;border-bottom:1px solid #cfdfdc}td:first-child,th:first-child{text-align:left}
thead{background:#e2f0ed}div{overflow:auto}tr,article{break-inside:avoid}pre{white-space:pre-wrap}
body,pre,td{overflow-wrap:anywhere}footer{border-top:1px solid #cfdfdc;margin-top:2rem;padding-top:1rem;font-size:.88rem}
@media(max-width:620px){body{padding:1rem;font-size:15px}article{display:block}table{min-width:650px}}
@media print{@page{size:A4 landscape;margin:12mm}body{padding:0;font-size:10pt}h2{break-after:avoid}
th,td{padding:.2rem}article{grid-template-columns:180px auto}div{overflow:visible}details{display:none}}"""


def html_bytes(p, selected=0):
    """selected 为查看项的零基下标，保留首选与查看项的区别。"""
    if type(selected) is not int or not 0 <= selected < max(1,len(p.ranked)):
        raise ValueError("查看名次不在入围范围内。")
    data = {"duty":asdict(p.duty),"space":asdict(p.space),"selected":selected}
    if not p.space.pairs:
        data["space"].pop("pairs")
    if p.space.bore is None:
        data["space"].pop("bore")
    spec = json.dumps(data,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    body = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            f'<title>悬臂梁联合选型单</title><style>{_STYLE}</style><body>',
            '<small>MECHANICAL DESIGN COPILOT　 /　 材料 · 截面 · 尺寸</small><h1>悬臂梁联合选型单</h1>',
            f'<p>梁长 {num(p.duty.length)} mm，端力 {num(p.duty.force)} N，原下挠上限 {num(p.duty.limit)} mm。'
            f'{escape(conditions(p))}</p><aside>']
    body.extend(f"<p>{escape(line)}</p>" for line in explain(p).paragraphs)
    body.append("</aside>")
    if p.ranked:
        d = p.ranked[selected]
        try:
            chart = diagram(d.section)
        except ValueError:
            chart = "<p>该尺寸超出图形显示范围。</p>"
        body.append(f"<article>{chart}<section><h2>查看第 {selected+1} 名 · {escape(d.size)}</h2>"
                    f"<p>面积 {d.area:.9g} mm²，水平轴二次矩 {d.inertia:.9g} mm⁴，"
                    f"质量 {d.mass:.9g} kg，下挠 {d.tip:.9g} mm，固定端弯曲正应力 {d.row.stress_mpa:.9g} MPa。</p>")
        if p.space.bore:
            body.append(f"<p>查看项的封闭内孔可通过直径 {d.section.opening:.9g} mm 的圆。</p>")
        body.extend(f"<p>{escape(line)}</p>" for line in substitutions(p,d))
        body.append("</section></article>")
        body.append("<h2>入围前列</h2>")
        body.append(_table(("名次","材料与截面","质量 kg","下挠 mm","弯曲正应力 MPa","非支配","折中损失"),
                           [(i,x.size,f"{x.mass:.8g}",f"{x.tip:.8g}",f"{x.row.stress_mpa:.8g}",
                             "是" if x.efficient else "否",f"{x.loss:.7g}") for i,x in enumerate(p.shortlist,1)]))
    body.append("<h2>各组表现</h2>")
    body.append(_table(("材料","截面","入围 / 枚举","组内首选的总名次","外尺寸 mm","质量 kg","下挠 mm"), group_rows(p)))
    body.append("<h2>材料参数与来源</h2>")
    for m in p.space.materials:
        label,url = SOURCES.get(m.name,("由用户指定",""))
        ref = f'<a href="{escape(url)}">{escape(label)}</a>' if url else label
        body.append(f"<p>{escape(m.name)} · E = {num(m.e_mpa)} MPa · ρ = {num(m.density)} kg/m³　{ref}</p>")
    body.append("<h2>复算方法</h2><p>"+escape(basis(p))+"</p>"
                "<p>截面关于水平轴对称。以 mm、N、MPa 和 kg/m³ 计，质量 m = ρAL / 10⁹，"
                "下挠 δ = FL³ / (3EI)，固定端弯曲正应力 σ = FLh / (2I)。"
                "矩形用 bh 和 bh³/12，圆用 πD²/4 和 πD⁴/64。管材扣同心内孔，工字形扣两侧等高空区。</p>"
                "<p>仅在本次离散范围内比较。非支配指没有另一入围项能在质量、下挠上均不更差而至少有一项更好。"
                "表格按显示精度舍入，判断依据为十进制输入，圆周率取小数点后 50 位。下载全部方案 CSV 可逐项核对。</p>"
                f'<details><summary>复算输入</summary><pre id="portfolio-v1">{escape(spec)}</pre></details>'
                f"<footer>{NOTE}</footer></body></html>")
    return "".join(body).encode("utf-8")


def verify(raw):
    """仅解析有限的输入字段，独立重建整页核对。不执行上传内容。"""
    if type(raw) is not bytes or len(raw) > 2**20:
        raise ValueError("联合选型单须为不超过 1 MiB 的 HTML。")
    try:
        data = re.search(r'<pre id="portfolio-v1">([^<]{1,8192})</pre>', raw.decode("utf-8"))
        if not data:
            raise ValueError
        doc = json.loads(unescape(data[1]))
        spec = doc["space"]
        s = spec["search"]
        for obj,key in ((spec,"materials"),(spec,"walls"),(spec,"shapes"),(s,"widths")):
            if type(obj[key]) is not list:
                raise ValueError
            obj[key] = tuple(obj[key])
        spec["materials"] = tuple(Stock(**m) for m in spec["materials"])
        if "pairs" in spec:
            if not isinstance(spec["pairs"],list):
                raise ValueError
            spec["pairs"] = tuple(tuple(row) for row in spec["pairs"])
        spec["search"] = Search(**s)
        p = optimize(Duty(**doc["duty"]),Space(**spec))
        selected = doc["selected"]
        expected = html_bytes(p,selected)
    except (TypeError,ValueError,KeyError,ArithmeticError,RecursionError):
        raise ValueError("联合选型单的输入无法复算。") from None
    if expected != raw:
        raise ValueError("联合选型单与复算结果不一致。")
    return p,selected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="复算本版联合选型单")
    parser.add_argument("html",type=Path)
    args = parser.parse_args()
    try:
        with args.html.open("rb") as file:
            p,index = verify(file.read(2**20+1))
        print(f"复算通过，共 {p.total} 项，{len(p.ranked)} 项入围。")
        if p.ranked:
            print("首选",p.winner.size,"查看",p.ranked[index].size)
    except (OSError,ValueError) as exc:
        parser.error(str(exc))
