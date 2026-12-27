"""独立核对候选尺寸、各项约束、非支配集和全部排名。可按种子重放任意一组。"""
import argparse
from collections import Counter
import csv
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from io import StringIO
from fractions import Fraction
from math import inf, nextafter
from random import Random
from time import monotonic

from beam import Beam, compare
from bundle import download_files
from dialogue import Dialogue, Frame
from intake import HEIGHTS, LABELS, Inputs, manual_value, parse_requirement
from plan_request import parse, split_brief
from plan_report import plan_csv, report_html, verify_plan_report
from report_check import verify_bundle
from planner import BALANCED, DEEP, LARGE, MASS, TIP, LIGHT, STIFF, Search, generate


def q(n):
    return Fraction(str(n))


def variables(seed):
    rng = Random(seed)
    widths = tuple(rng.sample(range(5, 58), rng.randrange(1, 5)))
    beam = Beam(rng.randrange(25, 1900), widths[0], rng.randrange(1, 2000) / 10,
                rng.choice((69000, 200000, 110000, 193500)), rng.randrange(1100, 9400))
    step = rng.choice((.1, .5, 1, 2, 5))
    start = rng.randrange(1, 350) / 10
    stop = float(q(start) + q(step) * rng.randrange(38) + q(rng.randrange(10)) / 100)
    reserve = rng.choice([0, 1, 10, 25, 99, rng.randrange(1, 100)])
    h = q(start) + rng.randint(0, (q(stop) - q(start)) // q(step)) * q(step)
    mass, tip, _ = values(beam, rng.choice(widths), h)
    limit = float(tip * 100 / (100 - reserve))
    budget = float(mass)
    if rng.choice([False, True]):
        start = stop = None
    limit = rng.choice((limit, nextafter(limit, 0), nextafter(limit, inf), rng.randint(1, 200) / 100))
    budget = rng.choice((None, budget, nextafter(budget, 0), nextafter(budget, inf)))
    return beam, limit, Search(rng.choice((LIGHT, STIFF, BALANCED)), budget, reserve, widths,
                               start, stop, step, rng.randint(1, 20))


def values(beam, width, h):
    length, load, modulus, density = map(q, (beam.length_mm, beam.force_n, beam.e_mpa, beam.density_kg_m3))
    area = q(width) * h
    mass = density * length * area / 10**9
    tip = 4 * load * length**3 / (modulus * area * h**2)
    stress = 6 * load * length / (area * h)
    return mass, tip, stress


def reference(beam, limit, search):
    target, step = q(limit) * (100 - search.reserve) / 100, q(search.step)
    if search.tip_cap is not None:
        target = min(target, q(search.tip_cap))
    good, bad = [], []
    for w in sorted(search.widths or (beam.width_mm,)):
        if search.lower is None:
            # 独立估计临界值，向两侧用原不等式校正。
            k = max(1, round(float(values(beam, w, step)[1] / target)**(1/3)))
            while values(beam, w, k * step)[1] > target:
                k += 1
            while k > 1 and values(beam, w, (k-1) * step)[1] <= target:
                k -= 1
            h, top = max(1, k - 5) * step, (k + 12) * step
        else:
            h, top = q(search.lower), q(search.upper)
        while h <= top:
            mass, tip, stress = values(beam, w, h)
            failures = tuple(tag for tag, fail in (
                (TIP, tip > target),
                (MASS, search.budget is not None and mass > q(search.budget)),
                (DEEP, h >= beam.length_mm), (LARGE, tip >= beam.length_mm)
            ) if fail)
            (bad if failures else good).append((mass, tip, w, h, stress, failures))
            h += step
    if not good:
        return good, bad, set()
    light = min(good)
    stiff = min(good, key=lambda x: (x[1], x[0]))

    def order(item):
        m, d = item[:2]
        if search.priority == LIGHT:
            return m, d
        if search.priority == STIFF:
            return d, m
        if light == stiff:
            return max(m / light[0], d / light[1]), m, d
        gain = min((stiff[0]-m)/(stiff[0]-light[0]), (light[1]-d)/(light[1]-stiff[1]))
        return -gain, m, d

    # 两两比较验证是否存在另一组截面质量和下挠都不差，且至少一项更好。
    efficient = {x for x in good if not any(y != x and y[0] <= x[0] and y[1] <= x[1] for y in good)}
    return sorted(good, key=order), bad, efficient


def check(seed):
    beam, limit, search = variables(seed)
    plan = generate(beam, limit, search)
    return check_plan(seed, plan)


def check_plan(seed, plan):
    beam, limit, search = plan.beam, plan.limit, plan.search
    good, bad, efficient = reference(beam, limit, search)
    if len(good) != len(plan.ranked) or len(bad) != len(plan.rejected) or len(plan.shortlist) != min(search.count, len(good)):
        raise ValueError(f"数量异常，复测种子 {seed}")
    for actual, expected in zip(plan.ranked + plan.rejected, good + bad, strict=True):
        m, tip, w, h, stress, reasons = expected
        if ((actual.mass, actual.tip, actual.width, q(actual.row.height_mm), actual.reasons) != (m, tip, w, h, reasons)
                or actual.efficient != (expected in efficient)
                or (actual.row.mass_kg, actual.row.deflection_mm, actual.row.stress_mpa) != tuple(map(float, (m, tip, stress)))):
            raise ValueError(f"排序或计算不一致，复测种子 {seed}，{actual}，应为 {expected}")
    return plan


def scenario(seed):
    """构造六项齐全且没有给高度的整题，打乱字段和生成指令顺序。"""
    rng = Random(seed)
    b = Beam(rng.randint(200, 1500), rng.randint(10, 55), rng.randint(5, 240),
             rng.choice([68000, 72000, 105000, 200000, 210000]), rng.choice([2700, 4500, 7850]))
    limit = rng.randint(10, 2500)/1000
    length = rng.choice((f"伸出{b.length_mm}mm", f"伸出{Decimal(b.length_mm)/10}cm"))
    load = rng.choice((f"{b.force_n}N", f"{Decimal(b.force_n)/1000}kN"))
    fields = [length, f"宽度{b.width_mm}mm", f"弹性模量{b.e_mpa//1000}GPa",
              f"密度{b.density_kg_m3}kg/m³", f"挠度上限{limit}mm", f"自由端竖直向下集中力{load}"]
    rng.shuffle(fields)
    widths = tuple(rng.sample(range(10, 60), rng.randrange(5)))
    low = rng.randint(5, 26)
    step = rng.choice([.1, .5, 1, 2, 5])
    top = float(q(low) + rng.randint(3, 48)*q(step))
    if rng.choice([True, False]):
        low = top = None
    budget = rng.choice([None, rng.randint(15, 2000)/100])
    reserve = rng.choice([0, 0, 10, 20, 25, 33, 50])
    cap = rng.choice((None, None, float(q(limit) / 2)))
    s = Search(rng.choice((LIGHT, STIFF, BALANCED)), budget, reserve, widths,
               low, top, step, rng.randint(1, 20), cap)
    opts = [s.priority, f"步长{step}mm"]
    if reserve:
        opts.append(f"预留{reserve}%挠度余量")
    if budget:
        opts.append(rng.choice((f"质量不超过{budget}kg", f"重量在{budget}公斤以内")))
    if cap:
        opts.append(f"下挠不超过{cap}mm")
    if low:
        opts.append(f"高度{low}到{top}mm")
    if widths:
        opts.append("宽度可选"+"、".join(map(str, widths))+"mm")
    rng.shuffle(opts)
    text = ("实心矩形悬臂梁，左端固定，" + "，".join(fields)
            + f"。请生成{s.count}个方案，" + "，".join(opts) + "。")
    return text, b, limit, s


def pipeline(seed):
    """从中文输入到自动生成、决策单、随机选用、正式下载复算、撤回。"""
    text, beam, limit, expected = scenario(seed)
    base, instruction = split_brief(text)
    draft = parse_requirement(base)
    if (draft.blocked or draft.questions or set(draft.issues) != {HEIGHTS}
            or draft.values != {**vars(beam), "max_deflection_mm": limit}):
        raise ValueError(f"输入识别不一致，种子 {seed}，{draft}")
    search = parse(instruction).search
    if search != expected:
        raise ValueError(f"生成约束不一致，种子 {seed}，{search}，应为 {expected}")
    plan = check_plan(seed, generate(beam, limit, search))
    if verify_plan_report(report_html(plan).encode()) != plan:
        raise ValueError(f"决策单复算不一致，种子 {seed}")
    table = list(csv.reader(StringIO(plan_csv(plan).decode("utf-8-sig"))))[1:]
    for i, (row, d) in enumerate(zip(table, plan.ranked + plan.rejected, strict=True), 1):
        if (row[0] != (str(i) if not d.reasons else "") or
                tuple(map(float, row[1:6])) != (d.width, d.row.height_mm, d.row.mass_kg, d.row.deflection_mm, d.row.stress_mpa)
                or (d.reasons and row[6] != "、".join(d.reasons))):
            raise ValueError(f"全量 CSV 数据有误，种子 {seed}")
    if not plan.winner:
        return plan
    fields = {key: str(draft.values.get(key, "")) for key in LABELS}
    initial = Frame(fields, {k: draft.origin(k) for k in draft.sources}, issues=draft.issues)
    dialog = Dialogue(initial)
    index = Random(seed).randrange(len(plan.ranked))
    selected = plan.ranked[index]
    dialog.adopt(plan, index)
    inputs = Inputs.from_values({k: manual_value(k, v) for k, v in dialog.current.fields.items()})
    if inputs != Inputs(replace(beam, width_mm=selected.width), (selected.row.height_mm,), limit):
        raise ValueError(f"采用的尺寸或参数不一致，种子 {seed}")
    rows, best = compare(inputs.beam, inputs.heights_mm, limit)
    if best != selected.row:
        raise ValueError(f"正式计算与入围结果不同，种子 {seed}")
    stamp = datetime(2026, 12, 27, tzinfo=timezone.utc)
    archive = download_files(inputs, rows, best, best, dialog.current.sources, stamp)[-1]
    restored, view, current, winner, _ = verify_bundle(archive)
    dialog.undo()
    if (restored, view, current, winner, dialog.current) != (inputs, 0, best, best, initial):
        raise ValueError(f"还原参数、ZIP 或撤回不一致，种子 {seed}")
    return plan


def audit(seed, cases, seconds=None, *, full=False):
    start = monotonic()
    report = start + 60
    counts = Counter()
    for offset in range(cases):
        try:
            p = (pipeline if full else check)(seed + offset)
        except Exception as exc:
            raise ValueError(f"复测种子 {seed+offset}") from exc
        counts["组合"] += 1
        counts["截面"] += p.total
        counts["通过筛选"] += len(p.ranked)
        counts["无解组"] += int(not p.ranked)
        counts[p.search.priority] += 1
        if full:
            counts["决策单与CSV"] += 1
            counts["采用与ZIP"] += int(bool(p.ranked))
        now = monotonic()
        if now >= report:
            print(datetime.now().isoformat(timespec="seconds"), dict(counts), flush=True)
            report = now + 60
        if seconds is not None and now - start >= seconds:
            break
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=12270400)
    parser.add_argument("--cases", type=int, default=240)
    parser.add_argument("--seconds", type=int)
    parser.add_argument("--full", action="store_true", help="追加中文输入、全量文件、采用和撤回")
    args = parser.parse_args()
    if args.cases < 1 or (args.seconds is not None and args.seconds < 1):
        parser.error("测试组数和时长须为正整数")
    print(datetime.now().isoformat(timespec="seconds"), "开始核对", args, flush=True)
    results = audit(args.seed, args.cases, args.seconds, full=args.full)
    print(datetime.now().isoformat(timespec="seconds"), "核对通过", dict(results), flush=True)
