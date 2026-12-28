"""轴系联算。静力入围、支承位移、两端轴承、同截面损伤和装配条件必须同时成立。"""
from dataclasses import dataclass, replace
from math import ceil, floor

from advisor import exact
from rotor_fem import Boundary, hub_moves
from rotor_life import Schedule, Fit, Curve, Fatigue, Support, fatigue, support
from shaft import _within, Plan, Option, design, STIFF, STRONG


@dataclass(frozen=True)
class Layout:
    hub_od: float = 60
    min_wall: float = 3
    gap: float = 1

    def __post_init__(self):
        _within(self.hub_od, .1, 1e5, "轮毂外径")
        _within(self.min_wall, .001, 1e4, "轮毂最小壁厚")
        _within(self.gap, 0, 1e4, "轴向最小间距")


@dataclass(frozen=True)
class Settings:
    duty: Schedule
    curve: Curve = Curve()
    fit: Fit = Fit()
    layout: Layout = Layout()
    boundary: Boundary = Boundary()

    def __post_init__(self):
        for field, cls in ((self.duty, Schedule), (self.curve, Curve), (self.fit, Fit),
                           (self.layout, Layout), (self.boundary, Boundary)):
            if not isinstance(field, cls):
                raise ValueError("请核对轴系设置。")


def example_settings(spec):
    count = len(spec.combos)
    if count == 3:
        shares = (70, 20, 10)
    else:
        each = 100 // count
        shares = (each,) * (count-1) + (100 - (count-1)*each,)
    return Settings(Schedule(spec.drive.rpm if spec.drive else 1100, shares))


@dataclass(frozen=True)
class Mount:
    clearances: tuple[float, float, float]
    wall: float
    failures: tuple[str, ...]


def mounting(s, d, layout):
    """轴肩至轮毂、两毂之间、轮毂至轴肩。平键槽取半高，按外侧角点检查壁厚。"""
    a, b, w, edge, length = map(exact, (s.x1, s.x2, s.hub_width, s.seat, s.span))
    gaps = (a-(edge+w)/2, b-a-w, length-b-(edge+w)/2)
    failures = [name+"间距不足" for name, value in zip(("左轴肩与轮毂", "两轮毂", "右轴肩与轮毂"), gaps)
                if value < exact(layout.gap)]
    radius = exact(d)/2
    outer2 = radius**2
    if s.key:
        y, h = exact(s.key.width)/2, exact(s.key.height)/2
        # 键底两个角须在轴截面内。过宽的平键无法获得假设的嵌入深度。
        if y**2 + (radius-h)**2 >= radius**2:
            failures.append("平键底角超出轴体")
        outer2 = y**2 + (radius+h)**2
    allowed = exact(layout.hub_od)/2 - exact(layout.min_wall)
    if allowed <= 0 or outer2 > allowed**2:
        failures.append("轮毂剩余壁厚不足")
    if s.gears and layout.hub_od >= min(s.gears.pitch1, s.gears.pitch2):
        failures.append("轮毂外径达到工作节圆")
    wall = layout.hub_od/2 - float(outer2)**.5
    return Mount(tuple(map(float, gaps)), wall, tuple(failures))


@dataclass(frozen=True)
class Candidate:
    option: Option
    supports: tuple[Support, Support]
    fatigue: Fatigue
    mounting: Mount
    peak_pair: tuple[float, ...]
    failures: tuple[str, ...]

    @property
    def diameter(self):
        return self.option.diameter


@dataclass(frozen=True)
class Study:
    plan: Plan
    settings: Settings
    candidates: tuple[Candidate, ...]

    @property
    def accepted(self):
        return tuple(row for row in self.candidates if not row.failures)

    @property
    def preferred(self):
        return next(iter(self.accepted), None)

    def select(self, diameter):
        for row in self.candidates:
            if row.diameter == diameter:
                return row
        raise ValueError("请在本轮候选直径中选择。")


def _rank(spec, row):
    if spec.goal == STIFF:
        score = max(row.peak_pair)
    elif spec.goal == STRONG:
        score = -row.option.strength.factor2
    else:
        score = row.option.mass
    return bool(row.failures), score, row.option.mass


def assess(spec, settings):
    settings.duty.check(spec)
    plan = design(spec)
    choices = []
    for option in plan.options:
        pair = tuple(support(spec, option, settings.duty, settings.fit, i) for i in (0, 1))
        life = fatigue(spec, option, settings.duty, settings.curve)
        fit = mounting(spec, option.diameter, settings.layout)
        moves = [hub_moves(spec, case, settings.boundary) for case in option.results]
        peaks2 = [max(y*y+z*z for y, z in points) for points in moves]
        errors = list(option.failures)
        if any(settings.boundary.stiffness) and max(peaks2) > exact(spec.displacement)**2:
            errors.append("计入支承柔度后轮毂位移超限")
        for side in pair:
            if not side.chosen:
                errors.append(side.side + (" 端无匹配孔径" if not side.trials else " 端无合适轴承"))
        if life.issue:
            errors.append(life.issue)
        choices.append(Candidate(option, pair, life, fit, tuple(float(v)**.5 for v in peaks2),
                                 tuple(errors) + fit.failures))

    return Study(plan, settings, tuple(sorted(choices, key=lambda row: _rank(spec, row))))


@dataclass(frozen=True)
class Grid:
    rows: tuple[Candidate, ...]
    preferred: Candidate | None

    @property
    def count(self):
        return sum(not row.failures for row in self.rows)


def refine(study):
    """完整枚举，保留位移、疲劳、挡肩和壁厚等条件产生的不连续区间。"""
    spec = study.plan.spec
    lo = ceil(10*exact(min(spec.diameters)))
    hi = floor(10*exact(max(spec.diameters)))
    if hi-lo+1 > 1200:
        raise ValueError("联算逐档复算最多 1,200 档，请收窄候选范围。")
    values = []
    for begin in range(lo, hi+1, 60):
        ds = tuple(i/10 for i in range(begin, min(begin+60, hi+1)))
        batch = assess(replace(spec, diameters=ds), study.settings)
        values.extend(batch.candidates)
    best = min((r for r in values if not r.failures), key=lambda row: _rank(spec, row), default=None)
    return Grid(tuple(sorted(values, key=lambda row: row.diameter)), best)


@dataclass(frozen=True)
class Part:
    tag: str
    label: str
    start: float
    length: float
    bore: float
    od: float
    note: str

    @property
    def end(self):
        return self.start + self.length


def parts(study, row):
    """统一装配坐标。轴肩、隔圈、轴承内圈按端面相切处理，不自动生成锁紧装置。"""
    if row.failures or study.select(row.diameter) != row:
        raise ValueError("请先选择本轮通过全部初筛的轴径。")
    s, d = study.plan.spec, row.diameter
    result = [Part("shaft", "阶梯轴", -s.seat/2, s.span+s.seat, 0, d,
                   f"轴颈 Ø{s.journal:g} × {s.seat:g} mm" + ("，两处键槽" if s.key else ""))]
    for side, center in zip(row.supports, (0, s.span)):
        item = side.chosen.bearing
        result.append(Part("bearing"+side.side, "轴承 "+side.side, center-item.width/2,
                           item.width, item.bore, item.od, item.code+" 外包络"))
        thickness = float((exact(s.seat)-exact(item.width))/2)
        if thickness:
            start = item.width/2 if side.side == "A" else s.span-s.seat/2
            result.append(Part("spacer"+side.side, "隔圈 "+side.side, start, thickness,
                               item.bore, item.shoulder_min, "内圈定位，须另核圆角"))
    for i, center in enumerate((s.x1, s.x2), 1):
        result.append(Part("hub"+str(i), "轮毂 "+str(i), center-s.hub_width/2, s.hub_width,
                           d, study.settings.layout.hub_od, "含贯通键槽" if s.key else "光孔，联接另定"))
        if s.key:
            key = s.key
            result.append(Part("key"+str(i), "平键 "+str(i), center-key.length/2, key.length,
                               0, 0, f"宽 {key.width:g} × 高 {key.height:g} mm，中心 Z={d/2:g} mm"))
    return tuple(result)
