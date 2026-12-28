"""轴系随机复算。只用标准库，按打印的种子单独复现。"""
import argparse
from collections import Counter
from dataclasses import replace
from datetime import datetime
from math import fsum, hypot, isclose, log, exp, sqrt
from random import Random
from time import monotonic

from rotor import assess, example_settings, parts
from rotor_fem import simulate, Boundary
from rotor_life import Curve, Fit, Schedule
from shaft import design, compliance, Factors, SpurGears, MATE_SIDES
from shaft_audit import sample


def close(a, b):
    if not isclose(a, b, rel_tol=5e-10, abs_tol=5e-10):
        raise ArithmeticError(f"复算差异 {a} / {b}")


def scenario(seed):
    r = Random(seed)
    s = sample(seed)
    d = r.choice((17, 20, 25, 30))
    sizes = tuple(d+t-s.journal for t in s.diameters)
    s = replace(s, journal=d, diameters=sizes, seat=r.randint(12, 30),
                torque_nm=None if s.drive else (s.torque_nm or 16))
    if seed % 5 < 2:
        gears = SpurGears(r.randint(85, 210), r.randint(85, 200), r.choice((15, 20, 25)),
                          r.choice(MATE_SIDES), r.choice(MATE_SIDES))
        s = replace(s, gears=gears, fy1=None, fz1=None, fy2=None, fz2=None,
                    combos=tuple(Factors(0, 0, k) for k in (1, 1.5, -1.5)))
    points = [0]+sorted(r.sample(range(1, 100), len(s.combos)-1))+[100]
    weights = tuple(b-a for a, b in zip(points, points[1:]))
    cycle = Schedule(s.drive.rpm if s.drive else r.randint(50, 3000), weights, r.randint(50, 50000))
    curve = Curve(580, 300, r.randint(120, 180), r.randint(10, 20)/10, r.randint(10, 18)/10)
    k = (None, 50000, 120000, 1e6)
    boundary = Boundary(r.choice((1, 2, 4, 8)), r.choice(k), r.choice(k))
    return s, replace(example_settings(s), duty=cycle, curve=curve, boundary=boundary, fit=Fit(75))


def frames(seed):
    s, cfg = scenario(seed)
    p = design(s)
    o = p.options[seed % len(p.options)]
    result = o.results[(seed//7) % len(o.results)]
    field = simulate(s, o, result, cfg.boundary)
    ends = []
    for k, reaction in zip(cfg.boundary.stiffness, result.reactions):
        ends.append(tuple(-float(f)/k if k else 0 for f in reaction))
    for node in field.nodes:
        w1, w2 = (float(compliance(s, o.diameter, pos, node.x)) for pos in (s.x1, s.x2))
        for j, value in enumerate((node.y, node.z)):
            reference = (w1*float(result.actions[j])+w2*float(result.actions[j+2])
                         + ends[0][j]*(1-node.x/s.span)+ends[1][j]*node.x/s.span)
            close(value, reference)
        scale = max(0, min(1, (node.x-s.x1)/(s.x2-s.x1)))
        close(node.twist_deg, -scale*float(result.twist))
    close(field.strain_energy+field.support_energy, field.external_half_work)
    return Counter(nodes=len(field.nodes), elements=len(field.elements), gears=int(bool(s.gears)))


def life(seed):
    s, cfg = scenario(seed)
    study = assess(s, cfg)
    rev = replace(cfg, duty=replace(cfg.duty, shares=cfg.duty.shares[::-1]))
    mirror = assess(replace(s, combos=s.combos[::-1]), rev)
    count = Counter(candidates=len(study.candidates), accepted=len(study.accepted))
    if [r.diameter for r in study.accepted] != [r.diameter for r in mirror.accepted]:
        raise ArithmeticError("组合顺序改变了筛选结果")
    for row in study.candidates:
        other = mirror.select(row.diameter)
        for i, side in enumerate(row.supports):
            close(side.equivalent, other.supports[i].equivalent)
            for trial in side.trials:
                if trial.life_h is None:
                    continue
                # 分段独立计算消耗的基本额定寿命份额，再反求总寿命。
                consumed = 0
                c = trial.bearing.dynamic
                for r, percent in zip(row.option.results, cfg.duty.shares, strict=True):
                    load = hypot(*r.reactions[i])
                    if load:
                        turns = 1e6*(c/load)**3
                        consumed += cfg.duty.turns * percent / 100 / turns
                close(cfg.duty.hours / consumed, trial.life_h)
                count["bearing"] += 1
        for j, position in enumerate(row.fatigue.stations):
            if position.damage is None:
                if other.fatigue.stations[j].damage is not None:
                    raise ArithmeticError("交换次序后的可计算性不一致")
                continue
            damage = []
            curve = cfg.curve
            slope = log(curve.at_1k/curve.at_1m)/log(1000)
            for r, share in zip(row.option.results, cfg.duty.shares):
                st = r.stations[j]
                alt = curve.bending * sqrt(st.sigma2)
                mean = sqrt(3) * float(st.tau) * curve.torsion
                if alt:
                    # 反求与 10³ 次标定点对应的寿命倍率。
                    factor = curve.at_1k * (1-mean/curve.ultimate) / alt
                    damage.append(cfg.duty.turns*share/1e5 * exp(-log(factor)/slope))
            close(fsum(damage), position.damage)
            close(position.damage, other.fatigue.stations[j].damage)
            count["sections"] += 1
        if not row.failures:
            if parts(study, row) != parts(mirror, other):
                raise ArithmeticError("组合顺序改变了装配")
            count["parts"] += len(parts(study, row))
    return count


MODES = {"frames": frames, "life": life}


def run(mode, seed, cases, interval=60):
    total = Counter()
    last = monotonic()
    for number in range(seed, seed+cases):
        try:
            total.update(MODES[mode](number))
        except Exception as exc:
            raise ArithmeticError(f"复现 {mode} --seed {number} --cases 1") from exc
        total["samples"] += 1
        if interval and monotonic()-last >= interval:
            print(datetime.now().isoformat(timespec="seconds"), mode, number, dict(total), flush=True)
            last = monotonic()
    return total


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=MODES)
    ap.add_argument("--seed", type=int, default=128000000)
    ap.add_argument("--cases", type=int, default=10)
    opt = ap.parse_args()
    if opt.cases < 1:
        ap.error("样本数须为正数。")
    print(datetime.now().isoformat(timespec="seconds"), opt.mode, opt.seed, opt.cases, flush=True)
    stats = run(opt.mode, opt.seed, opt.cases)
    print(datetime.now().isoformat(timespec="seconds"), opt.mode, "核对通过", dict(stats), flush=True)
