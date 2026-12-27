"""离线方案决策单和全量筛选清单。导出仅包含本机生成的数值与解释。"""
import argparse
import csv
from dataclasses import asdict
from html import escape, unescape
from io import StringIO
import json
from pathlib import Path
import re

from advisor import num
from beam import Beam
from planner import Search, generate, BALANCED
from plan_explain import criteria, explain_plan, rule


def records(plan):
    for n, item in enumerate(plan.ranked + plan.rejected, start=1):
        r = item.row
        yield (n if not item.reasons else "", num(item.width), num(r.height_mm),
               num(r.mass_kg), num(r.deflection_mm), num(r.stress_mpa),
               "、".join(item.reasons) or ("入围 · 非支配" if item.efficient else "入围"),
               f"{100*item.loss:.7g}" if item.loss is not None else "")


FIELDS = ("排名", "宽 (mm)", "高 (mm)", "质量 (kg)", "下挠 (mm)", "最大弯曲正应力 (MPa)", "判定", "较大相对损失 (%)")


def plan_csv(plan):
    data = StringIO(newline="")
    out = csv.writer(data)
    out.writerow(FIELDS)
    out.writerows(records(plan))
    return data.getvalue().encode("utf-8-sig")


def range_text(plan):
    parts = [f"宽 {num(w)} 时高 {num(a)} 至 {num(b)}" for w, a, b in plan.ranges]
    return "，".join(parts) + f"。尺寸单位 mm，步长 {num(plan.search.step)} mm。"


def report_html(plan):
    s, b = plan.search, plan.beam
    spec = json.dumps({"beam": asdict(b), "limit": plan.limit, "search": asdict(s)}, ensure_ascii=False,
                      allow_nan=False, sort_keys=True, separators=(",", ":"))
    body = ["<!doctype html><html lang=zh-CN><meta charset=utf-8>",
            "<meta name=viewport content='width=device-width,initial-scale=1'>",
            "<title>截面选型决策单</title><style>",
            "body{font:16px/1.65 system-ui;color:#183647;max-width:1060px;margin:auto;padding:2rem}",
            "h1,h2{color:#086759}aside{border-left:4px solid #087970;background:#f0f8f7;padding:.2rem 1rem}",
            "table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}",
            "th,td{text-align:right;border-bottom:1px solid #ccd9dd;padding:.4rem;overflow-wrap:anywhere}",
            "thead{background:#e8f2f3}tr{break-inside:avoid}div{overflow:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}",
            "@media print{@page{size:A4 landscape;margin:12mm}body{padding:0;font-size:10pt}div{overflow:visible}",
            "th,td{padding:.2rem}h2{break-after:avoid}details{display:none}}</style>",
            "<body><small>MECHANICAL DESIGN COPILOT　 /　矩形悬臂梁</small><h1>截面选型决策单</h1>",
            f"<p>{escape(criteria(plan))}。尺寸按宽 × 高书写。</p><aside>"]
    body.extend(f"<p>{escape(line)}</p>" for line in explain_plan(plan).paragraphs)
    body.extend(["</aside><h2>核对依据</h2>",
                 f"<p>左端固定，右端竖直向下集中力 {b.force_n} N。梁长 {b.length_mm} mm，"
                 f"基准宽 {b.width_mm} mm。弹性模量 {b.e_mpa} MPa，密度 {b.density_kg_m3} kg/m³。"
                 f"原始挠度上限 {plan.limit} mm。</p>",
                 f"<p>{escape(range_text(plan))}{escape(rule(plan))}</p>",
                 "<p>质量 m = ρLbh / 10⁹，下挠 δ = 4FL³ / (Ebh³)，最大弯曲正应力 σ = 6FL / (bh²)。"
                 "按输入的十进制值精确判定，质量和下挠达到上限仍入围。高度或下挠不小于梁长时排除。</p>",
                 "<p>非支配表示没有其他入围截面能同时做到质量和下挠均不更差，且至少一项更好。"
                 "仅在此次离散范围内排序。忽略自重、剪切变形及连接细节，不做强度、稳定性或制造校核，仅供教学。</p>",
                 "<h2>全部候选与排除原因</h2><div><table><thead><tr>"])
    end = 8 if s.priority == BALANCED else 7
    body.extend(f"<th>{x}</th>" for x in FIELDS[:end])
    body.append("</tr></thead><tbody>")
    for row in records(plan):
        body.append("<tr>" + "".join(f"<td>{escape(str(x))}</td>" for x in row[:end]) + "</tr>")
    body.append("</tbody></table></div><details><summary>复算输入</summary>"
                f'<pre id="search-v1">{escape(spec)}</pre></details></body></html>')
    return "".join(body)


def verify_plan_report(raw):
    """只解析受限输入，完整重建并比较文本。不会打开网页或执行文件中的代码。"""
    if not isinstance(raw, bytes) or len(raw) > 2**20:
        raise ValueError("决策单应为不超过 1 MiB 的 HTML。")
    try:
        html = raw.decode("utf-8")
        data = re.search(r'<pre id="search-v1">([^<]{1,4096})</pre>', html)
        if not data:
            raise ValueError
        params = json.loads(unescape(data[1]))
        search = params["search"]
        if not isinstance(search["widths"], list):
            raise ValueError
        search["widths"] = tuple(search["widths"])
        plan = generate(Beam(**params["beam"]), params["limit"], Search(**search))
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        raise ValueError("无法读取或复算决策单的输入。") from None
    if html != report_html(plan):
        raise ValueError("决策单与复算结果不一致。")
    return plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="复算本版本导出的截面选型决策单")
    parser.add_argument("html", type=Path)
    args = parser.parse_args()
    try:
        with args.html.open("rb") as f:
            plan = verify_plan_report(f.read(2**20 + 1))
        print(f"决策单复算通过。共 {plan.total} 项，{len(plan.ranked)} 项入围。")
        print(*explain_plan(plan).paragraphs, sep="\n")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
