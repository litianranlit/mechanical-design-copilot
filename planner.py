"""矩形截面生成与选优。候选尺寸、力学值、判定和次序都由可复算的程序给出。"""
from dataclasses import dataclass, replace
from fractions import Fraction
from math import isfinite

from advisor import STEPS, exact, num, _first_tick
from beam import Beam, Result, calculate, positive

LIGHT, STIFF, BALANCED = "质量优先", "刚度优先", "兼顾质量与刚度"
PRIORITIES = (LIGHT, STIFF, BALANCED)
MAX_CASES = 2000
MAX_WIDTHS = 12
TIP, MASS, DEEP, LARGE = "下挠超限", "超过质量上限", "高度不小于梁长", "下挠不小于梁长"


@dataclass(frozen=True)
class Search:
    """上下界留空时围绕每种宽度对应的达标临界高度生成，手定范围从下界起步。"""
    priority: str = LIGHT
    budget: float | None = None
    reserve: int = 0
    widths: tuple[float, ...] = ()
    lower: float | None = None
    upper: float | None = None
    step: float = 1.0
    count: int = 5
    tip_cap: float | None = None

    def __post_init__(self):
        if self.priority not in PRIORITIES:
            raise ValueError("请选择质量、刚度或兼顾两者。")
        if self.budget is not None:
            positive("质量上限（kg）", self.budget)
        if self.tip_cap is not None:
            positive("本轮下挠上限（mm）", self.tip_cap)
        if type(self.reserve) is not int or not 0 <= self.reserve <= 99:
            raise ValueError("挠度余量须为 0 至 99 的整数百分比。")
        if type(self.count) is not int or not 1 <= self.count <= 20:
            raise ValueError("请指定要展示的前 1 至 20 项。")
        if type(self.step) not in (int, float) or self.step not in STEPS:
            raise ValueError("高度步长可选 0.1、0.5、1、2 或 5 mm。")
        if type(self.widths) is not tuple or len(self.widths) > MAX_WIDTHS:
            raise ValueError(f"最多提供 {MAX_WIDTHS} 种宽度。")
        for width in self.widths:
            positive("可选宽度（mm）", width)
        if len(set(self.widths)) != len(self.widths):
            raise ValueError("可选宽度不能重复。")
        if self.lower is None and self.upper is None:
            return
        if self.lower is None or self.upper is None:
            raise ValueError("请同时指定高度下界和上界，或都留空自动生成。")
        positive("高度下界（mm）", self.lower)
        positive("高度上界（mm）", self.upper)
        if self.upper < self.lower:
            raise ValueError("高度上界不能小于下界。")

    def target(self, limit):
        target = exact(limit) * (100 - self.reserve) / 100
        return min(target, exact(self.tip_cap)) if self.tip_cap is not None else target


@dataclass(frozen=True)
class Design:
    width: float
    row: Result
    mass: Fraction
    tip: Fraction
    reasons: tuple[str, ...]
    loss: Fraction | None = None
    efficient: bool = False

    @property
    def size(self):
        return f"{num(self.width)} × {num(self.row.height_mm)} mm"


@dataclass(frozen=True)
class Plan:
    beam: Beam
    limit: float
    search: Search
    ranges: tuple[tuple[float, float, float], ...]
    ranked: tuple[Design, ...]
    rejected: tuple[Design, ...]

    @property
    def target(self):
        return self.search.target(self.limit)

    @property
    def winner(self):
        return self.ranked[0] if self.ranked else None

    @property
    def total(self):
        return len(self.ranked) + len(self.rejected)

    @property
    def shortlist(self):
        return self.ranked[:self.search.count]

    def counts(self):
        return {reason: sum(reason in item.reasons for item in self.rejected)
                for reason in (TIP, MASS, DEEP, LARGE)}

    def next_steps(self):
        """无解时只描述真正算过的临界选择，不私自放宽约束。"""
        under_tip = [item for item in self.rejected if item.reasons == (MASS,)]
        under_budget = [item for item in self.rejected if item.reasons == (TIP,)]
        notes = []
        if under_tip:
            item = min(under_tip, key=lambda d: (d.mass, d.tip))
            notes.append(f"本轮满足下挠目标的截面中，最轻的 {item.size} 仍需约 {item.mass:.9g} kg，"
                         f"超出预算约 {item.mass-exact(self.search.budget):.6g} kg。")
        if under_budget:
            item = min(under_budget, key=lambda d: (d.tip, d.mass))
            notes.append(f"其余条件都满足时，{item.size} 的下挠最小，仍超出目标约 {item.tip-self.target:.6g} mm。")
        if not notes and any(d.reasons == (TIP, MASS) for d in self.rejected):
            notes.append("通过几何检查的截面同时超出质量和下挠上限，单独放宽其中一项仍无解。请核对尺寸范围。")
        elif not notes:
            notes.append("本轮没有通过梁模型几何检查的截面，请核对梁长、载荷和尺寸单位。")
        return notes

    def alternatives(self):
        """对照相同约束下的三个排序目标，不重新求解或放宽任何条件。"""
        if not self.ranked:
            return {}
        return {
            LIGHT: min(self.ranked, key=lambda d: (d.mass, d.tip)),
            BALANCED: min(self.ranked, key=lambda d: (d.loss, d.mass, d.tip)),
            STIFF: min(self.ranked, key=lambda d: (d.tip, d.mass)),
        }


def _height(value):
    try:
        h = float(value)
        if not isfinite(h) or exact(h) != value:
            raise ValueError
    except (ValueError, OverflowError):
        raise ValueError("生成高度超出可保留的精度，请核对单位或调整搜索范围。") from None
    return h


def _grid(beam, limit, search):
    step = exact(search.step)
    if search.lower is None:
        # δ ∝ 1/h³。向上取整到达标高度，往下探 5 档、向上探 12 档。
        tip1 = beam.excess_mm(1, limit) + exact(limit)
        first = _first_tick(tip1 / (search.target(limit) * step**3))
        lo, hi = max(1, first - 5), first + 12
        return step * lo, hi - lo + 1
    lo = exact(search.lower)
    return lo, (exact(search.upper) - lo) // step + 1


def _candidate(beam, h, limit, search):
    try:
        row = calculate(beam, h)
    except ValueError as exc:
        raise ValueError(f"宽 {num(beam.width_mm)} mm、高 {num(h)} mm 无法复算。{exc}，未进行部分排名。") from exc
    mass = beam.mass_kg_exact(h)
    tip = beam.excess_mm(h, limit) + exact(limit)
    reasons = []
    if tip > search.target(limit):
        reasons.append(TIP)
    if search.budget is not None and mass > exact(search.budget):
        reasons.append(MASS)
    if h >= beam.length_mm:
        reasons.append(DEEP)
    if tip >= exact(beam.length_mm):
        reasons.append(LARGE)
    return Design(beam.width_mm, row, mass, tip, tuple(reasons))


def _rank(passed, priority):
    if not passed:
        return ()
    # 同质量时把下挠较小的放在前面。最低下挠继续下降才是新的非支配解。
    ordered = sorted(passed, key=lambda d: (d.mass, d.tip, d.width, d.row.height_mm))
    frontier = []
    for item in ordered:
        if (not frontier or item.tip < frontier[-1].tip
                or (item.tip, item.mass) == (frontier[-1].tip, frontier[-1].mass)):
            frontier.append(item)
    light, stiff = frontier[0], frontier[-1]
    dm, dt = stiff.mass - light.mass, light.tip - stiff.tip
    marked = set(frontier)
    scored = []
    for item in ordered:
        # 以两个极端方案为基准，取两项相对损失中较大的一项，避免一项改善掩盖另一项损失。
        if dm and dt:
            loss = max((item.mass - light.mass) / dm, (item.tip - stiff.tip) / dt)
        else:
            loss = max(item.mass / light.mass, item.tip / stiff.tip) - 1
        scored.append(replace(item, loss=loss, efficient=item in marked))
    if priority == STIFF:
        scored.sort(key=lambda d: (d.tip, d.mass))
    elif priority == BALANCED:
        scored.sort(key=lambda d: (d.loss, d.mass, d.tip))
    return tuple(scored)


def generate(beam: Beam, limit: float, search=Search()):
    """完整枚举声明的离散范围，拒绝静默截断或对不可复算的子集宣布最优。"""
    if not isinstance(beam, Beam) or not isinstance(search, Search):
        raise ValueError("请核对梁参数和搜索条件。")
    positive("挠度上限（mm）", limit)
    if search.tip_cap is not None and search.tip_cap > limit:
        raise ValueError("本轮下挠上限不能放宽原题限制。若要更改原题，请在侧栏调整并重新确认。")
    step = exact(search.step)
    grids = []
    for width in sorted(search.widths or (beam.width_mm,)):
        section = replace(beam, width_mm=width)
        lo, size = _grid(section, limit, search)
        grids.append((section, lo, size))
    if sum(grid[2] for grid in grids) > MAX_CASES:
        raise ValueError(f"一次最多计算 {MAX_CASES} 项，请缩小高度范围、加大步长或减少可选宽度。")
    passed, rejected, ranges = [], [], []
    for section, lo, size in grids:
        ranges.append((section.width_mm, _height(lo), _height(lo + (size - 1) * step)))
        for tick in range(size):
            item = _candidate(section, _height(lo + tick * step), limit, search)
            (rejected if item.reasons else passed).append(item)
    return Plan(beam, limit, search, tuple(ranges), _rank(passed, search.priority), tuple(rejected))
