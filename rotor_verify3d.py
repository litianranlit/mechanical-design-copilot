"""实体网格的物理一致性检查。逐例复现，比较两档相同问题的网格，不假定与梁理论相等。"""
import argparse
from collections import Counter
from dataclasses import replace
from datetime import datetime
from math import pi, sin, isclose, isfinite
from random import Random
from time import monotonic

import numpy as np

from rotor_fem import Boundary
from rotor_solid import simulate_solid, LEVELS
from shaft import design, Spec, Factors


def problem(seed):
    r = Random(seed)
    d = r.choice((20, 25, 30))
    length = r.choice((200, 220, 240, 260, 280, 300))
    D = d+r.choice((4, 6, 8, 10))
    a, b = r.randint(40, length//2-25), r.randint(length//2+25, length-40)
    forces = [r.randint(-1600, 1600) for _ in range(4)]
    if seed % 7 == 0:
        forces = [0]*4
    torque = r.choice((-1, 1))*r.randint(10, 240) if seed % 7 != 1 else 0
    k = (None, 80000, 300000)
    return (Spec(length, d, 18, (D,), a, b, 28, *forces, torque,
                 e_mpa=r.randint(120000, 220000), poisson=r.randint(20, 34)/100,
                 combos=(Factors(),)), Boundary(4, r.choice(k), r.choice(k)))


def solve(spec, boundary, level):
    option, = design(spec).options
    field = simulate_solid(spec, option, option.results[0], boundary, level)
    angle = 2*pi/(4*level)
    target = float(option.mass)*1e9/spec.density*sin(angle)/angle
    if not isclose(field.volume, target, rel_tol=1e-11):
        raise ArithmeticError("扫掠六面体总体积与正多边形解析体积不符。")
    if not np.all(np.isfinite(field.vm)) or field.vm.min() < 0 or not isfinite(field.energy):
        raise ArithmeticError("无效的应力或能量。")
    # 通过三维应力场的中间数据交叉检查外力总功。
    c = option.results[0]
    work = np.dot(np.array(c.actions[:4], dtype=float), field.hubs.ravel())
    work += float(c.actions[4])*field.twist*pi/180
    work -= sum(float(sum(x*x for x in rr))/k for rr, k in zip(c.reactions, boundary.stiffness) if k)
    if not isclose(2*field.energy, work, rel_tol=2e-6, abs_tol=1e-9):
        raise ArithmeticError("三维截面总功复算不符。")
    return field


def check(seed, maximum):
    s, cfg = problem(seed)
    totals = Counter()
    sizes = LEVELS[:LEVELS.index(maximum)+1]
    rows = []
    for level in sizes:
        field = solve(s, cfg, level)
        totals.update(nodes=len(field.grid.xyz), cells=len(field.grid.cells), solves=1)
        rows.append((field.motion, field.twist, field.volume))
    if any(x[2] >= y[2] for x, y in zip(rows, rows[1:])):
        raise ArithmeticError("网格细化后体积没有趋近圆柱体积。")
    # 长度翻倍、力乘四、转矩乘八，径向刚度翻倍。位移翻倍，应力和转角不变。
    other = replace(s, span=2*s.span, journal=2*s.journal, seat=2*s.seat, diameters=(2*s.diameters[0],),
                    x1=2*s.x1, x2=2*s.x2, hub_width=2*s.hub_width,
                    fy1=4*s.fy1, fz1=4*s.fz1, fy2=4*s.fy2, fz2=4*s.fz2, torque_nm=8*s.torque_nm)
    flex = Boundary(4, *(None if k is None else k*2 for k in cfg.stiffness))
    transformed = solve(other, flex, maximum)
    for first, second in ((field.disp*2, transformed.disp), (field.vm, transformed.vm),
                          (8*field.energy, transformed.energy), (field.twist, transformed.twist)):
        if not np.allclose(first, second, rtol=2e-6, atol=1e-7):
            raise ArithmeticError("几何相似变换复核未通过。")
    totals.update(samples=1, solves=1, nodes=len(transformed.grid.xyz), cells=len(transformed.grid.cells))
    return totals, rows


def run(seed, cases, level):
    start = last = monotonic()
    total = Counter()
    for n in range(seed, seed+cases):
        try:
            counts, values = check(n, level)
        except Exception as exc:
            raise ArithmeticError(f"复现 --seed {n} --cases 1 --level {level}") from exc
        total.update(counts)
        if monotonic()-last > 55 or n == seed:
            print(datetime.now().isoformat(timespec="seconds"), n, dict(total), values, flush=True)
            last = monotonic()
    print(datetime.now().isoformat(timespec="seconds"), "实体核对通过", dict(total),
          round(monotonic()-start, 1), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", type=int, choices=LEVELS, default=4)
    parser.add_argument("--seed", type=int, default=132000000)
    parser.add_argument("--cases", type=int, default=1)
    opts = parser.parse_args()
    if opts.cases < 1:
        parser.error("样本数须为正数")
    run(opts.seed, opts.cases, opts.level)
