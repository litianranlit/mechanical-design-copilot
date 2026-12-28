"""可复现的联算交叉验证。每个种子独立，遇到不一致时打印首个可复现命令。"""
from argparse import ArgumentParser
from collections import Counter
from dataclasses import replace
from datetime import datetime
from math import radians
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import monotonic

from rotor import assess, example_settings, refine, parts
from rotor_assist import answer, modify
from rotor_audit import scenario
from rotor_cad import volumes
from rotor_fem import Boundary
from rotor_input import decode
from rotor_life import Fit
from rotor_report import restore, build
from shaft import GOALS, STIFF, STRONG, Spec, Factors, ParallelKey


def require(value, message):
    if not value:
        raise ArithmeticError(message)


def grid(seed):
    """不同首尾余量的 0.1 mm 网格与逐个独立设计比对。"""
    s, cfg = scenario(seed)
    r = Random(seed+50000)
    base = 10*s.journal+r.randint(3, 110)
    last = base+r.randint(2, 33)
    lo, hi = (base-r.randint(0, 9)*.1)/10, (last+r.randint(0, 9)*.1)/10
    s = replace(s, diameters=(round(hi, 2), round(lo, 2)), goal=r.choice(GOALS))
    result = refine(assess(s, cfg))
    expected = []
    for j in range(base, last+1):
        expected.append(assess(replace(s, diameters=(j/10,)), cfg).candidates[0])
    require(tuple(expected) == result.rows, "分组枚举与独立复算不一致")
    def rank(row):
        value = row.option.mass
        if s.goal == STIFF:
            value = max(row.peak_pair)
        elif s.goal == STRONG:
            value = -row.option.strength.factor2
        return value, row.option.mass
    accepted = [item for item in expected if not item.failures]
    want = min(accepted, key=rank, default=None)
    require(result.preferred == want and result.count == len(accepted), "细化排序或计数不一致")
    return Counter(rows=len(expected), accepted=len(accepted), feasible=int(bool(accepted)))


def package(seed):
    """重建全部联算文件，并对比时间改变前后的转数、损伤和轴承额定寿命。"""
    s, cfg = scenario(seed)
    p = assess(s, cfg)
    row = p.candidates[seed % len(p.candidates)]
    case = (seed//5) % len(s.combos)+1
    files, raw = build(p, row, case)
    require(decode(files["input.json"]) == (s, cfg, row.diameter, case), "输入不一致")
    require(restore(raw) == (p, row.diameter, case), "联算包不一致")
    require(("parts.csv" in files) == (not row.failures), "装配导出状态错误")
    require(answer(p, row, "疲劳寿命") and answer(p, row, "装配间距"), "未回答追问")
    other = assess(s, modify(cfg, f"目标寿命改为{2*cfg.duty.hours}小时")).select(row.diameter)
    for a, b in zip(row.fatigue.stations, other.fatigue.stations, strict=True):
        if a.damage is not None:
            require(b.damage == 2*a.damage, "目标寿命翻倍时损伤没有翻倍")
    for a, b in zip(row.supports, other.supports, strict=True):
        for x, y in zip(a.trials, b.trials, strict=True):
            require(x.life_h == y.life_h, "目标时间影响了轴承基本额定寿命")
    if seed % 4 == 0:
        damaged = bytearray(raw)
        damaged[Random(seed).randrange(0, len(raw))] ^= 1
        try:
            restore(bytes(damaged))
        except ValueError:
            pass
        else:
            raise ArithmeticError("文件已更改却未检出")
    return Counter(files=len(files), assemblies=int(not row.failures), changed=int(seed%4==0),
                   cases=len(s.combos), customs=int(cfg.fit.custom is not None))


def assembly_problem(seed):
    """构造比例受控且实际入围的装配。改变轴肩、键、间距、轴承和载荷。"""
    r = Random(seed)
    j = r.choice((17,20,25,30))
    d = j+r.randrange(60, 91)/10
    length = j*r.randint(8, 12)
    seat = r.choice((18, 20, 24))
    w = r.randint(22, 30)
    a, b = length//4+r.randint(-3, 4), 3*length//4+r.randint(-4, 3)
    key = None if seed % 5 == 0 else ParallelKey(r.randrange(4, 9), r.randrange(4, 8), w-r.randint(0, 6), 65, 110)
    loads = tuple(r.randint(10, 110)*r.choice((-1, 1)) for _ in range(4))
    s = Spec(length, j, seat, (d,), a, b, w, *loads, torque_nm=r.randint(2, 12),
             e_mpa=r.randint(160000, 215000), poisson=r.randint(19, 34)/100,
             yield_mpa=330, required=1.5, displacement=.4, twist_deg=.5, key=key,
             combos=(Factors(1,0,1), Factors(0,1,-.25), Factors(1,1,.75), Factors(-1,-1,-.75)))
    k = (None, 50000, 200000)
    cfg = example_settings(s)
    p = assess(s, replace(cfg, fit=Fit(75), boundary=Boundary(2, r.choice(k), r.choice(k))))
    require(p.preferred is not None, f"验证输入未入围 {p.candidates[0].failures}")
    return p


def assembly(seed):
    """回读临时 STEP，检查封闭、每个体积、重叠，定期为全部实体生成体网格。"""
    import gmsh
    from rotor_cad import build as export
    p = assembly_problem(seed)
    check_mesh = seed % 8 == 0
    with TemporaryDirectory() as td:
        gmsh.initialize(readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("General.NumThreads", 1)
            path = Path(td, "combined.step")
            n = export(gmsh, p, p.preferred, path, check_mesh)
            require(n == len(parts(p, p.preferred)) == path.read_bytes().count(b"MANIFOLD_SOLID_BREP"),
                    "实体数量与 STEP 数据不一致")
            elements = sum(map(len, gmsh.model.mesh.getElements(3)[1])) if check_mesh else 0
        finally:
            gmsh.finalize()
    return Counter(parts=n, meshed=int(check_mesh), elements=elements, keyed=int(bool(p.plan.spec.key)))


def reciprocal(p, fields):
    """独立检查叠加、反向、互等功及支承能量。载荷 3 等于前两组之和，载荷 4 与其反向。"""
    import numpy as np
    rows = p.preferred.option.results
    a, b, c, d = fields
    def same(x, y, label):
        require(np.allclose(x, y, rtol=3e-7, atol=3e-8), label)
    same(a.disp+b.disp, c.disp, "叠加位移不符")
    same(-c.disp, d.disp, "反向位移不符")
    same(c.vm, d.vm, "反向等效应力不符")
    same(c.energy, d.energy, "反向能量不符")
    def virtual(i, j):
        forces = np.array(rows[i].actions, float)
        return forces[:4] @ fields[j].hubs.ravel()+forces[4]*radians(fields[j].twist)
    for i in range(4):
        f = fields[i]
        for j in range(i):
            same(virtual(i, j), virtual(j, i), "互等功复核不符")
        spring = sum(load @ load/k for load, k in zip(f.reactions, p.settings.boundary.stiffness) if k)
        same(f.energy*2+spring, virtual(i, i), "内外功复核不符")
        require(f.residual <= 1e-6 and np.isfinite(f.vm).all(), "应力或残差无效")
    return Counter(solutions=4, nodes=len(c.grid.xyz), cells=len(c.grid.cells), reciprocal=6)


def solid(seed):
    from rotor_solid import simulate_cases, simulate_solid
    import numpy as np
    p = assembly_problem(seed)
    s, o = p.plan.spec, p.preferred.option
    n = (2, 4, 4, 6)[seed % 4]
    fields = simulate_cases(s, o, p.settings.boundary, n)
    counts = reciprocal(p, fields)
    i = (seed//4) % 4
    direct = simulate_solid(s, o, o.results[i], p.settings.boundary, n)
    require(np.allclose(fields[i].disp, direct.disp) and np.allclose(fields[i].vm, direct.vm),
            "逐组与批量计算不一致")
    counts.update(solutions=1, isolated=1)
    return counts


def tetra(seed):
    from rotor_tetra import simulate
    p = assembly_problem(seed)
    n = 1 if seed % 3 == 0 else 2
    fields = simulate(p, p.preferred, n)
    counts = reciprocal(p, fields)
    ratio = fields[0].volume/volumes(p, p.preferred)["shaft"]
    require(.95 <= ratio <= 1.001, "四面体总体积偏离 CAD 体积")
    counts.update(keyed=int(p.plan.spec.key is not None), dense=int(n == 2))
    return counts


MODES = {fn.__name__: fn for fn in (grid, package, assembly, solid, tetra)}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--seed", type=int, default=134000000)
    parser.add_argument("--cases", type=int, default=1)
    args = parser.parse_args()
    if args.cases < 1 or args.seed < 0:
        parser.error("种子必须非负，样本数必须为正。")
    counts = Counter()
    last = monotonic()
    for n in range(args.seed, args.seed+args.cases):
        try:
            counts.update(MODES[args.mode](n))
        except Exception as exc:
            raise ArithmeticError(f"复现 {args.mode} --seed {n} --cases 1") from exc
        counts.update(samples=1)
        if monotonic()-last > 60:
            print(datetime.now().isoformat(timespec="seconds"), args.mode, n, dict(counts), flush=True)
            last = monotonic()
    print(args.mode, "核对通过", dict(counts))


if __name__ == "__main__":
    main()
