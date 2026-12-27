"""联合选型差分测试。用分块面积和平行轴定理、独立枚举和排序来复核。"""
import argparse
import csv
from collections import Counter
from dataclasses import replace
from datetime import datetime
from fractions import Fraction as Q
from itertools import product
from io import StringIO
from math import isclose, tau, sin
from random import Random
from time import monotonic

from portfolio import (CARDS, OWN, SHAPES, RECT, ROUND, BOX, PIPE, I, WIDTH, BORE, Space, Stock,
                       Duty, Search, optimize, LIGHT, STIFF, BALANCED, MASS, TIP, DEEP, LARGE)


def q(v):
    return Q(str(v))


def reference(shape, b, h, t):
    """沿高度切分矩形构件。圆环改用平均半径公式。"""
    b, h, t = map(q, (b, h, t or 0))
    if t and (h <= 2*t or shape == BOX and b <= 2*t or shape == I and b <= t):
        return None
    if shape in (ROUND, PIPE):
        pi = Q(314159265358979323846264338327950288419716939937510, 10**50)
        radius = h / 2
        if shape == ROUND:
            area = pi * radius**2
            return area, area * radius**2 / 4
        mean = radius - t/2
        area = 2*pi*mean*t
        return area, area*(mean**2 + t**2/4)/2
    if shape == RECT:
        pieces = [(b, h, 0)]
    else:
        pieces = [(b, t, (h-t)/2), (b, t, -(h-t)/2), (t, h-2*t, 0)]
        if shape == BOX:
            pieces.append((t, h-2*t, 0))
    return (sum(x*y for x,y,z in pieces), sum(x*y*(y*y/12 + z*z) for x,y,z in pieces))


def scenario(seed):
    rng = Random(seed)
    duty = Duty(rng.choice((50, 250, 400, 600, 650.5, 900)), rng.randint(1, 155),
                rng.choice((.1, .25, .5, 1, 3, 5)))
    shapes = tuple(rng.sample(SHAPES, rng.randint(1, 5)))
    pool = (*CARDS, rng.choice((Stock(OWN, 210000, 7850), Stock(OWN, 123000, 4540))))
    stocks = tuple(rng.sample(pool, rng.randint(1, 4)))
    walls = tuple(rng.sample((.4, .5, .8, 1, 1.5, 2, 3, 4.5, 5, 10), rng.randint(1, 3)))
    widths = tuple(rng.sample((2, 5, 10, 14.5, 20, 25, 32, 45, 60), rng.randint(1, 3)))
    lo, step = rng.randint(1, 50), rng.choice((.1, .5, 1, 2, 5))
    hi = float(lo + rng.randint(0, 7)*q(step))
    budget = rng.choice((None, None, .3, .5, 1, 2, 4, 10))
    search = Search(rng.choice((LIGHT, STIFF, BALANCED)), budget, rng.choice((0, 0, 10, 30, 50)),
                    widths, lo, hi, step, rng.randint(1, 20), rng.choice((None, None, duty.limit/2)))
    return duty, Space(search, stocks, shapes, walls, rng.choice((None, None, 10, 20, 40, 60)))


def demand(ok, msg):
    if not ok:
        raise ValueError(msg)


def examine(p):
    space, s = p.space, p.search
    L, F, cap = map(q, (p.duty.length, p.duty.force, p.duty.limit))
    limit = min(cap - cap*q(s.reserve)/100, q(s.tip_cap or cap))
    actual = {(d.stock, d.section.kind, d.section.b, d.section.h, d.section.t): d
              for d in p.ranked + p.rejected}
    invalid = set()
    metrics = []
    total = 0
    h = q(s.lower)
    while h <= q(s.upper):
        for kind in space.shapes:
            stocks = [m for m in space.materials if not space.pairs or (m.name,kind) in space.pairs]
            if not stocks:
                continue
            widths = (float(h),) if kind in (ROUND, PIPE) else s.widths
            for b, t in product(widths, (None,) if kind in (RECT, ROUND) else space.walls):
                total += len(stocks)
                props = reference(kind, b, h, t)
                key = (kind, b, float(h), t)
                if not props:
                    invalid.add(key)
                    continue
                a, ix = props
                for stock in stocks:
                    d = actual.pop((stock, *key))
                    m = a * L * q(stock.density) / (1000**3)
                    y = F * L**3 / (3*ix*q(stock.e_mpa))
                    stress = F*L/(ix/(h/2))
                    demand((a, ix, m, y) == (d.area, d.inertia, d.mass, d.tip), f"截面或物性有误 {key}")
                    demand((d.row.mass_kg, d.row.deflection_mm, d.row.stress_mpa)
                           == tuple(map(float, (m, y, stress))), f"计算有误 {key}")
                    no_bore = space.bore and (kind not in (PIPE,BOX) or
                              q(space.bore) + 2*q(t) > min(q(b),h))
                    reasons = tuple(name for name, failed in (
                        (TIP, y > limit), (MASS, s.budget and m > q(s.budget)),
                        (WIDTH, space.clearance and q(b) > q(space.clearance)),
                        (BORE, no_bore),
                        (DEEP, h >= L), (LARGE, y >= L)) if failed)
                    demand(reasons == d.reasons, f"筛选有误 {key}")
                    if not reasons:
                        metrics.append((m, y))
        h += q(s.step)
    demand(total == p.total == len(p.ranked)+len(p.rejected)+p.invalid_count
           and not actual and invalid == {(x.kind,x.b,x.h,x.t) for x in p.invalid}, "枚举数量不符")
    demand(len(metrics) == len(p.ranked) and all(d.reasons for d in p.rejected), "分组不符")
    if not metrics:
        demand(not p.winner, "无解时仍有推荐")
        return p
    a, b = min(metrics)
    c, e = min(metrics, key=lambda pair: pair[::-1])

    def regret(m, y):
        if c == a:
            return max((m-a)/a, (y-e)/e)
        return max((m-a)/(c-a), (y-e)/(b-e))

    if s.priority == STIFF:
        metrics.sort(key=lambda v: v[::-1])
    elif s.priority == BALANCED:
        metrics.sort(key=lambda v: (regret(*v), *v))
    else:
        metrics.sort()
    distinct = set(metrics)
    for d, (m, y) in zip(p.ranked, metrics, strict=True):
        demand((d.mass, d.tip, d.loss) == (m, y, regret(m, y)), "排序或折中值不符")
        dominated = any(other != (m,y) and other[0] <= m and other[1] <= y for other in distinct)
        demand(d.efficient != dominated, "非支配标记不符")
    return p


def check(seed):
    return examine(optimize(*scenario(seed)))


def _brief(seed):
    duty, space = scenario(seed)
    rng = Random(seed+599)
    s = space.search
    duty_text = (f"悬臂梁，左端固定，伸出{duty.length}mm，"
                 f"自由端竖直向下集中力{duty.force}N，下挠上限{duty.limit}mm。")
    parts = ["、".join(m.name for m in space.materials),"、".join(space.shapes),
             f"高{s.lower}到{s.upper}mm",f"步长{s.step}mm",s.priority,f"生成{s.count}个方案"]
    if seed%3==0 and len(space.materials)>1 and len(space.shapes)>1:
        ms,ks = space.materials,space.shapes
        pairs = tuple((ms[i%len(ms)].name,ks[i%len(ks)]) for i in range(max(len(ms),len(ks))))
        space = replace(space,pairs=pairs)
        parts[:2] = ["、".join(m+"配"+k for m,k in pairs)]
    if s.reserve:
        parts.append(f"预留{s.reserve}%余量")
    if s.tip_cap:
        parts.append(f"下挠不超过{s.tip_cap}mm")
    if s.budget:
        parts.append(f"质量不超过{int(s.budget*1000)}克")
    if space.clearance:
        parts.append(f"净宽{space.clearance}mm")
    if seed%5==0:
        space = replace(space,bore=rng.choice([1,3,6,8.5,10,18,23,28]))
        parts.append(f"梁内要穿过直径{space.bore}mm的线束")
    if any(x not in (PIPE,ROUND) for x in space.shapes):
        parts.append("外宽"+"、".join(map(str,s.widths))+"mm")
    else:
        space = replace(space,search=replace(s,widths=(20,)))
    if any(x in (PIPE,BOX,I) for x in space.shapes):
        parts.append("壁厚"+"、".join(map(str,space.walls))+"mm")
    else:
        space = replace(space,walls=(1,2,3))
    rng.shuffle(parts)
    return duty_text+"联合选型，"+"，".join(parts),duty,space


def check_file_geometry(s,length,area):
    """从导出的文件重新读轮廓和三角形，验证闭合、方向、体积与孔。"""
    from profile_geometry import dxf,stl,SEGMENTS
    data = dxf(s).decode("ascii").splitlines()
    fields = list(zip(data[::2],data[1::2],strict=True))
    radii = [float(v) for k,v in fields if k=="40"]
    factor = 1
    if s.kind in (ROUND,PIPE):
        demand(radii == ([s.h/2,s.h/2-s.t] if s.t else [s.h/2]),"圆轮廓错误")
        factor = sin(tau/SEGMENTS)/(tau/SEGMENTS)
    else:
        xs = [float(v) for k,v in fields if k=="10"]
        zs = [float(v) for k,v in fields if k=="20"]
        size = [int(v) for k,v in fields if k=="90"]
        pts = list(zip(xs,zs,strict=True))
        computed = 0
        for n in size:
            ring,pts = pts[:n],pts[n:]
            computed += sum(x*v-u*z for (x,z),(u,v) in zip(ring,ring[1:]+ring[:1]))/2
        demand(not pts and isclose(computed,float(area),rel_tol=1e-12),"DXF 面积不符")
    vertices = [tuple(map(float,line.split()[1:])) for line in stl(s,length).splitlines()
                if line.lstrip().startswith(b"vertex ")]
    edges = Counter()
    volume = 0
    for i in range(0,len(vertices),3):
        (x,y,z),(a,b,c),(u,v,w) = vertices[i:i+3]
        volume += x*(b*w-c*v) - y*(a*w-c*u) + z*(a*v-b*u)
        first,second,third = vertices[i:i+3]
        edges.update(((first,second),(second,third),(third,first)))
    demand(all(edges[j,i]==edges[i,j]==1 for i,j in edges),"STL 边未闭合")
    demand(isclose(volume/6,length*float(area)*factor,rel_tol=1e-10),"STL 体积不符")


def pipeline(seed):
    from intake import parse_requirement
    from portfolio_request import split_joint,choose
    from portfolio_report import verify,html_bytes,csv_bytes
    text,duty,space = _brief(seed)
    base,instruction = split_joint(text)
    draft = parse_requirement(base)
    demand(not draft.blocked and draft.values==dict(length_mm=duty.length,force_n=duty.force,
                                                   max_deflection_mm=duty.limit),"中文工况错误")
    own = next((m for m in space.materials if m.name==OWN),None)
    choice = choose(instruction,own=own)
    demand(choice.space==space,f"中文约束错误 {text} {choice.space} {space}")
    p = examine(optimize(duty,choice.space))
    i = Random(seed+1).randrange(max(1,len(p.ranked)))
    demand(verify(html_bytes(p,i))==(p,i),"联合选型单或查看名次错误")
    rows = list(csv.reader(StringIO(csv_bytes(p).decode("utf-8-sig"))))[1:]
    demand(len(rows)==p.total,"CSV 数量不符")
    for j,d in enumerate(p.ranked+p.rejected):
        r=rows[j]
        demand(r[:3]==["" if d.reasons else str(j+1),d.stock.name,d.section.kind]
               and tuple(map(float,r[3:5]))==(d.section.b,d.section.h)
               and (float(r[5]) if r[5] else None)==d.section.t
               and tuple(map(float,r[6:13]))==(d.stock.e_mpa,d.stock.density,float(d.area),float(d.inertia),
                                               d.row.mass_kg,d.row.deflection_mm,d.row.stress_mpa)
               and r[13]==("、".join(d.reasons) or "通过筛选"),"CSV 内容错误")
    skipped = [(x.kind,m.name,x.invalid) for x in p.invalid for m in space.materials
               if not space.pairs or (m.name,x.kind) in space.pairs]
    demand(skipped==[(r[2],r[1],r[13]) for r in rows[len(p.ranked)+len(p.rejected):]
                     if not any(r[8:13])],"无效尺寸 CSV 错误")
    if p.ranked:
        d = p.ranked[i]
        check_file_geometry(d.section,duty.length,d.area)
    if seed%20==0:
        from portfolio_refine import refine
        f = refine(p)
        dense = replace(space,search=replace(space.search,step=.1))
        if dense.size<=6000:
            e = optimize(duty,dense)
            demand((f.total,f.valid)==(e.total,len(e.ranked)),"精细入围数错误")
            if e.ranked:
                for mode,d in ((LIGHT,f.light),(STIFF,f.stiff)):
                    best = e.alternatives()[mode]
                    demand((d.mass,d.tip)==(best.mass,best.tip),"精细搜索最优值错误")
    return p


def audit(seed, cases, seconds=None, full=False):
    start = monotonic()
    report = start + 60
    counts = Counter()
    for offset in range(cases):
        try:
            p = (pipeline if full else check)(seed + offset)
        except Exception as exc:
            raise ValueError(f"复测种子 {seed+offset}") from exc
        counts["组合"] += 1
        counts["方案"] += p.total
        counts["入围"] += len(p.ranked)
        counts["无效尺寸项"] += p.invalid_count
        counts["无解组"] += int(not p.ranked)
        counts[p.search.priority] += 1
        if full:
            counts["中文与HTML及CSV"] += 1
            counts["DXF与STL"] += int(bool(p.ranked))
            counts["限制配对"] += int(bool(p.space.pairs))
            counts["内孔约束"] += int(bool(p.space.bore))
            counts["精细搜索"] += int((seed+offset)%20==0)
        now = monotonic()
        if now >= report:
            print(datetime.now().isoformat(timespec="seconds"), dict(counts), flush=True)
            report = now + 60
        if seconds is not None and now - start >= seconds:
            break
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=12270500)
    parser.add_argument("--cases", type=int, default=150)
    parser.add_argument("--seconds", type=int)
    parser.add_argument("--full",action="store_true",help="逐组核对中文要求、选型单、CSV 和入围几何文件")
    args = parser.parse_args()
    if args.cases < 1 or (args.seconds is not None and args.seconds < 1):
        parser.error("测试组数和时长须为正整数")
    print(datetime.now().isoformat(timespec="seconds"), "开始核对", args, flush=True)
    results = audit(**vars(args))
    print(datetime.now().isoformat(timespec="seconds"), "核对通过", dict(results), flush=True)
