"""逐组合三维对照。保留每档网格结论，避免单一组合掩盖其他超限。"""
import csv
from dataclasses import dataclass, replace
from io import StringIO

from rotor import _rank, assess

TETRA = {1: 10, 2: 20}
LEVEL = {2: "毛坯粗", 4: "毛坯中", 6: "毛坯细", 10: "装配轴标准", 20: "装配轴加密"}
REVIEW_NOTE = ("联合初选按梁模型判断。实体对照只复核两处轮毂的轴线合位移和相对扭角幅值。"
               "毛坯与装配轴的几何、网格和载荷分布有差别，需分开检查收敛和边界条件。")
HEAD = ("轴径 mm", "网格", "组合", "梁位移 mm", "实体位移 mm", "位移上限 mm",
        "梁扭角 °", "实体扭角 °", "幅值上限 °", "判定")


@dataclass(frozen=True)
class Check:
    diameter: float
    level: int
    number: int
    beam: float
    solid: float
    motion_limit: float
    beam_angle: float
    solid_angle: float
    twist_limit: float

    @property
    def issue(self):
        errors = []
        if self.solid > self.motion_limit:
            errors.append("位移超限")
        if abs(self.solid_angle) > self.twist_limit:
            errors.append("扭角超限")
        return "、".join(errors)

    def values(self):
        return (self.diameter, LEVEL[self.level], self.number, self.beam, self.solid, self.motion_limit,
                self.beam_angle, self.solid_angle, self.twist_limit, self.issue or "两项未超限")


def compare(study, row, level):
    from rotor_solid import simulate_cases
    spec = study.plan.spec
    if row.diameter not in spec.diameters:
        spec = replace(spec, diameters=(row.diameter,))
    if level in TETRA.values():
        from rotor_tetra import simulate
        active = study if spec == study.plan.spec else assess(spec, study.settings)
        fields = simulate(active, row, next(k for k, v in TETRA.items() if v == level))
    else:
        fields = simulate_cases(spec, row.option, study.settings.boundary, level)
    checks = tuple(Check(row.diameter, level, r.number, peak, field.motion, spec.displacement,
                         float(r.twist), field.twist, spec.twist_deg)
                   for r, peak, field in zip(row.option.results, row.peak_pair, fields, strict=True))
    return fields, checks


def scan(study, grid, mounted=False, progress=None):
    """毛坯对照前三档。装配复核最多六档，遇到首个四组网格均未超限项即停。"""
    rows = sorted((r for r in grid.rows if not r.failures), key=lambda r: _rank(study.plan.spec, r))
    levels = (4, 6, *TETRA.values()) if mounted else (4, 6)
    checks = []
    for row in rows[:6 if mounted else 3]:
        current = []
        for n in levels:
            if progress:
                progress(f"正在复核 Ø{row.diameter:g} mm · {LEVEL[n]}网格")
            current.extend(compare(study, row, n)[1])
        checks.extend(current)
        if mounted and not any(c.issue for c in current):
            break
    return tuple(checks)


def findings(checks):
    for d in dict.fromkeys(c.diameter for c in checks):
        subset = [c for c in checks if c.diameter == d]
        bad = [f"{LEVEL[c.level]}网格组合 {c.number} {c.issue}" for c in subset if c.issue]
        levels = set(c.level for c in subset)
        verdict = "，".join(bad) or f"所算 {len(levels)} 档网格的各组两项均未超限"
        if len({any(c.issue for c in subset if c.level == n) for n in levels}) > 1:
            verdict += "，网格判定有差异"
        yield f"Ø{d:g} mm，{verdict}。"


def comparison_csv(checks):
    out = StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(HEAD)
    writer.writerows(c.values() for c in checks)
    return out.getvalue().encode("utf-8-sig")
