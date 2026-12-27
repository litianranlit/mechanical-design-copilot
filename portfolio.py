"""等截面悬臂梁联合选型。用明确的离散尺寸域，避免不同截面在不同高度范围里竞赛。"""
from dataclasses import dataclass
from fractions import Fraction

from advisor import exact, num
from beam import Result, positive, _normal
from load_cases import Checks, Response, STRENGTH, evaluate, governing, LIMITATIONS
from planner import (Search, _rank, _height, Plan, MASS, TIP, DEEP, LARGE,
                     LIGHT, BALANCED, STIFF)

STEEL, AL, INOX, OWN = "结构钢", "6060 铝合金", "304/304L 不锈钢", "自定材料"
RECT, BOX, ROUND, PIPE, I = "实心矩形", "矩形管", "实心圆", "圆管", "工字形"
SHAPES = (RECT, BOX, ROUND, PIPE, I)
HOLLOW = (BOX, PIPE, I)  # 需要指定厚度的截面，工字形翼缘与腹板等厚
CIRCULAR = (ROUND, PIPE)
MAX_TRIALS = 6000
WIDTH = "超出净宽"
BORE = "封闭内孔净空不足"
PI = Fraction("3.14159265358979323846264338327950288419716939937510")
SOURCES = {
    STEEL: ("SSAB · 结构空心型材手册 §1.6.3",
            "https://www.ssab.com/-/media/8952369CD8E149889C9AE7D6AB8D414D.ashx#page=29"),
    AL: ("Hydro · EN AW-6060 挤压型材物性",
         "https://www.hydro.com/Document/Doc/Hydro%20EN%20AW%206060.PDF?docId=7322#page=2"),
    INOX: ("Alleima · Sanmac 304/304L",
           "https://www.alleima.com/en/technical-center/material-datasheets/billets/sanmac-304304l/"),
}
NOTE = ("仅作教学初筛。左端固支、右端向下集中力，等截面、线弹性、小挠度，忽略自重、剪切变形与圆角。"
        "固定端弯曲正应力仅供比较，未校核强度、屈曲、连接、疲劳、可制造性或供货规格。")


@dataclass(frozen=True)
class Stock:
    name: str
    e_mpa: float
    density: float

    def __post_init__(self):
        positive("弹性模量（MPa）", self.e_mpa)
        positive("密度（kg/m³）", self.density)


CARDS = (Stock(STEEL, 210000, 7850), Stock(AL, 69000, 2700), Stock(INOX, 200000, 7900))
BY_NAME = {s.name: s for s in CARDS}


@dataclass(frozen=True)
class Duty:
    length: float
    force: float
    limit: float

    def __post_init__(self):
        positive("伸出长度（mm）", self.length)
        positive("端部载荷（N）", self.force)
        positive("原题下挠上限（mm）", self.limit)


def _options(items, allowed, label):
    if (type(items) is not tuple or not items or any(x not in allowed for x in items)
            or len(items) != len(set(items))):
        raise ValueError(f"请至少选择一种{label}，不得重复或使用未定义的选项。")


@dataclass(frozen=True)
class Space:
    search: Search = Search(widths=(20,), lower=20, upper=40)
    materials: tuple[Stock, ...] = CARDS
    shapes: tuple[str, ...] = SHAPES
    walls: tuple[float, ...] = (1, 2, 3)
    clearance: float | None = None
    pairs: tuple[tuple[str,str], ...] = ()
    bore: float | None = None
    checks: Checks = Checks()

    def __post_init__(self):
        if not isinstance(self.search, Search) or self.search.lower is None:
            raise ValueError("联合选型需要明确高度或外径的上下界。")
        _options(self.shapes, SHAPES, "截面")
        if not self.search.widths and any(s not in CIRCULAR for s in self.shapes):
            raise ValueError("请给出矩形或工字形的外宽。")
        if (type(self.materials) is not tuple or
                not all(isinstance(m, Stock) and type(m.name) is str for m in self.materials)):
            raise ValueError("请核对材料参数。")
        _options(tuple(m.name for m in self.materials), (*BY_NAME, OWN), "材料")
        if any(m.name != OWN and BY_NAME[m.name] != m for m in self.materials):
            raise ValueError("内置卡的物性不可替换，请选择自定材料。")
        if type(self.walls) is not tuple or len(self.walls) > 12:
            raise ValueError("壁厚最多可选 12 种。")
        for wall in self.walls:
            positive("壁厚（mm）", wall)
        if len(set(self.walls)) != len(self.walls):
            raise ValueError("壁厚不能重复。")
        if not self.walls and any(s in HOLLOW for s in self.shapes):
            raise ValueError("管材与工字形需要指定壁厚。")
        if self.clearance is not None:
            positive("安装净宽（mm）", self.clearance)
        if self.bore is not None:
            positive("穿过内孔的圆形外径（mm）", self.bore)
        if not isinstance(self.checks, Checks):
            raise ValueError("请核对校核设置。")
        self.checks.validate(m.name for m in self.materials)
        domain = {(m.name,k) for m in self.materials for k in self.shapes}
        if (type(self.pairs) is not tuple or len(self.pairs)>len(domain)
                or any(type(pair) is not tuple or len(pair)!=2 or not all(type(x) is str for x in pair)
                       or pair not in domain for pair in self.pairs)
                or len(set(self.pairs))!=len(self.pairs)):
            raise ValueError("请只指定当前范围内的材料与截面配对，且不要重复。")

    def allows(self, material, kind):
        return not self.pairs or (material.name,kind) in self.pairs

    def stocks_for(self, kind):
        return tuple(m for m in self.materials if self.allows(m,kind))

    @property
    def ticks(self):
        s = self.search
        return (exact(s.upper) - exact(s.lower)) // exact(s.step) + 1

    @property
    def size(self):
        per_tick = sum(len(self.stocks_for(k)) * (1 if k in CIRCULAR else len(self.search.widths)) *
                       (len(self.walls) if k in HOLLOW else 1) for k in self.shapes)
        return self.ticks * per_tick


@dataclass(frozen=True)
class Section:
    kind: str
    b: float
    h: float
    t: float | None = None

    def __post_init__(self):
        if self.kind not in SHAPES:
            raise ValueError("未知截面形式。")
        positive("外宽（mm）", self.b)
        positive("外高或直径（mm）", self.h)
        if self.kind in CIRCULAR and self.b != self.h:
            raise ValueError("圆形截面外宽须等于直径。")
        if self.kind in HOLLOW:
            positive("壁厚（mm）", self.t)
        elif self.t is not None:
            raise ValueError("实心截面不能附带壁厚。")

    @property
    def size(self):
        base = f"Ø{num(self.h)}" if self.kind in CIRCULAR else f"{num(self.b)} × {num(self.h)}"
        return base + (f" × t{num(self.t)}" if self.t else "") + " mm"

    @property
    def invalid(self):
        if self.t is None:
            return ""
        if 2 * exact(self.t) >= exact(self.h):
            return "2t 不小于高度或外径"
        if self.kind == BOX and 2 * exact(self.t) >= exact(self.b):
            return "2t 不小于外宽"
        if self.kind == I and self.t >= self.b:
            return "腹板不窄于翼缘"
        return ""

    @property
    def opening(self):
        """理想直管可容纳的最大内切圆直径。开口型材没有封闭通道。"""
        if self.kind not in (BOX,PIPE) or self.invalid:
            return Fraction(0)
        return exact(min(self.b,self.h)) - 2*exact(self.t)

    def properties(self):
        """返回面积 mm² 和过形心的水平轴二次矩 mm⁴。"""
        if error := self.invalid:
            raise ValueError(error)
        b, h, t = map(exact, (self.b, self.h, self.t or 0))
        u = h - 2*t
        if self.kind in CIRCULAR:
            d = u if t else 0
            return PI * (h*h - d*d) / 4, PI * (h**4 - d**4) / 64
        cut = {RECT: 0, BOX: b - 2*t, I: b - t}[self.kind]
        return b*h - cut*u, (b * h**3 - cut * u**3) / 12


@dataclass(frozen=True)
class Trial:
    stock: Stock
    section: Section
    area: Fraction
    inertia: Fraction
    mass: Fraction
    tip: Fraction
    row: Result
    reasons: tuple[str, ...]
    loss: Fraction | None = None
    efficient: bool = False
    responses: tuple[Response, ...] = ()

    @property
    def width(self):
        return self.section.b

    @property
    def size(self):
        return f"{self.stock.name} · {self.section.kind} {self.section.size}"


@dataclass(frozen=True)
class Portfolio:
    duty: Duty
    space: Space
    ranked: tuple[Trial, ...]
    rejected: tuple[Trial, ...]
    invalid: tuple[Section, ...]

    @property
    def search(self):
        return self.space.search

    @property
    def target(self):
        return self.search.target(self.duty.limit)

    @property
    def note(self):
        checks = self.space.checks
        if not checks.enabled:
            return NOTE
        scope = ("仅按所填屈服强度检查固定端名义弯曲正应力。" if checks.factor is not None
                 else "未指定屈服强度，弯曲正应力仅供对照。")
        if checks.combinations:
            return scope + LIMITATIONS.replace("各工况单独施加","按输入系数组合")
        return scope + LIMITATIONS

    def margin(self, item):
        if not item.responses:
            return self.target - item.tip
        return min(row.target-row.tip for row in item.responses)

    @property
    def winner(self):
        return self.ranked[0] if self.ranked else None

    @property
    def shortlist(self):
        return self.ranked[:self.search.count]

    @property
    def total(self):
        return self.space.size

    @property
    def invalid_count(self):
        return sum(len(self.space.stocks_for(k.kind)) for k in self.invalid)

    def counts(self):
        return {r: sum(r in d.reasons for d in self.rejected) for r in (TIP, MASS, WIDTH, BORE, DEEP, LARGE, STRENGTH)}

    def alternatives(self):
        return Plan.alternatives(self)

    def leaders(self):
        """材料 × 截面逐组统计，总名次按全局目标，包含全部落选的组合。"""
        stats = {(m,k): [0,0,None] for m in self.space.materials for k in self.space.shapes
                 if self.space.allows(m,k)}
        for i, d in enumerate(self.ranked, 1):
            group = stats[d.stock, d.section.kind]
            group[0] += 1
            group[1] += 1
            group[2] = group[2] or i
        for d in self.rejected:
            stats[d.stock, d.section.kind][1] += 1
        for p in self.invalid:
            for m in self.space.stocks_for(p.kind):
                stats[m, p.kind][1] += 1
        return stats

    def next_steps(self):
        notes = []
        if self.winner:
            return notes
        if self.space.checks.factor is not None:
            blocked = [d for d in self.rejected if STRENGTH in d.reasons]
            if blocked:
                candidate = max(blocked, key=lambda d: (d.reasons == (STRENGTH,),
                                                       min(r.factor for r in d.responses)))
                worst = governing(candidate.responses)[1]
                notes.append(f"{candidate.size} 在{worst.title} 的弯曲安全系数约 {worst.factor:.7g}，"
                             f"未达到 {num(self.space.checks.factor)}。可提高截面模量，再复核各工况。")
        for why, metric, unit in ((TIP, "tip", "mm 下挠"), (MASS, "mass", "kg 质量"),
                                  (WIDTH, "width", "mm 净宽")):
            other = min((d for d in self.rejected if d.reasons == (why,)),
                        key=lambda d: getattr(d, metric), default=None)
            if other:
                if why == TIP and other.responses:
                    worst = governing(other.responses)[0]
                    notes.append(f"{other.size} 的{worst.title} 下挠约 {worst.tip:.7g} mm，"
                                 f"超过目标 {worst.target:.7g} mm。可增大截面二次矩。")
                    continue
                notes.append(f"其余条件不变，{other.size} 需要约 {float(getattr(other, metric)):.9g} {unit}。")
        if self.invalid:
            notes.append("部分尺寸无法形成有效截面。请减小壁厚或增大外尺寸。")
        if self.space.bore and self.rejected:
            widest = max(d.section.opening for d in self.rejected)
            if widest < exact(self.space.bore):
                notes.append(f"本轮最大封闭内孔仅可容纳直径 {widest:.8g} mm 的圆。请检查是否选了管材、外尺寸或壁厚。")
            elif any(d.reasons == (BORE,) for d in self.rejected):
                notes.append("部分组合只受封闭内孔限制。可试更大的管材外尺寸，原净空要求未改变。")
        if not notes:
            notes.append("没有只放宽一项下挠、质量或净宽限制就能入围的方案。请核对梁长、单位及尺寸范围。")
        return notes


def _sections(space):
    s = space.search
    lo, step = exact(s.lower), exact(s.step)
    heights = [_height(lo + tick*step) for tick in range(space.ticks)]
    for kind in SHAPES:
        if kind not in space.shapes or not space.stocks_for(kind):
            continue
        walls = sorted(space.walls) if kind in HOLLOW else (None,)
        for h in heights:
            for b in ((h,) if kind in CIRCULAR else sorted(s.widths)):
                for t in walls:
                    yield Section(kind, b, h, t)


def optimize(duty: Duty, space=Space()):
    if not isinstance(duty, Duty) or not isinstance(space, Space):
        raise ValueError("请先确认工况和联合选型范围。")
    s = space.search
    if s.tip_cap is not None and s.tip_cap > duty.limit:
        raise ValueError("本轮下挠上限不能放宽原题限制。")
    if space.size > MAX_TRIALS:
        raise ValueError(f"本轮有 {space.size} 项，超过 {MAX_TRIALS} 项。请增大步长或减少候选。")
    target = s.target(duty.limit)
    _normal("下挠目标", target)
    budget = exact(s.budget) if s.budget is not None else None
    length, force = exact(duty.length), exact(duty.force)
    moment, flex = force*length, force*length**3 / 3
    checks = space.checks
    terms = checks.prepare(duty, s) if checks.enabled else ()
    strengths = dict(checks.yields)
    passed, rejected, invalid = [], [], []
    materials = sorted(space.materials, key=lambda m: (*BY_NAME, OWN).index(m.name))
    for section in _sections(space):
        if section.invalid:
            invalid.append(section)
            continue
        area, inertia = section.properties()
        _normal("面积", area)
        _normal("截面二次矩", inertia)
        base_stress = _normal("最大弯曲正应力", moment * exact(section.h) / (2 * inertia))
        for m in materials:
            if not space.allows(m, section.kind):
                continue
            mass = exact(m.density) * area * length / 10**9
            responses = ()
            if terms:
                responses = evaluate(terms, section.h, inertia, m.e_mpa, strengths.get(m.name), checks.factor,
                                     checks.base_count)
                tip = max(x.tip for x in responses)
                stress = float(max(x.stress for x in responses))
                too_flexible = any(x.tip > x.target for x in responses)
            else:
                tip = flex / (exact(m.e_mpa) * inertia)
                stress, too_flexible = base_stress, tip > target
            reasons = []
            if too_flexible:
                reasons.append(TIP)
            if budget is not None and mass > budget:
                reasons.append(MASS)
            if space.clearance is not None and section.b > space.clearance:
                reasons.append(WIDTH)
            if space.bore is not None and section.opening < exact(space.bore):
                reasons.append(BORE)
            if section.h >= duty.length:
                reasons.append(DEEP)
            if tip >= length:
                reasons.append(LARGE)
            if any(x.strength_failed for x in responses):
                reasons.append(STRENGTH)
            row = Result(section.h, _normal("质量", mass), stress, _normal("下挠", tip))
            trial = Trial(m, section, area, inertia, mass, tip, row, tuple(reasons), responses=responses)
            (rejected if reasons else passed).append(trial)
    return Portfolio(duty, space, _rank(passed, s.priority), tuple(rejected), tuple(invalid))
