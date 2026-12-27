"""只读复算与目标试算。目标用于探索，始终保留原题的筛选规则。"""
from dataclasses import dataclass, replace
from fractions import Fraction
from math import isfinite

from beam import Result, calculate, compare, positive
from intake import Inputs
from report import comparison_text, model_notes, shortfall

LIGHT, STIFF, RESERVE = "减轻质量", "减小下挠", "预留挠度余量"
MODES = (LIGHT, STIFF, RESERVE)
STEPS = (0.1, 0.5, 1.0, 2.0, 5.0)


def exact(value):
    return Fraction(str(value))


def num(value):
    return str(value).removesuffix(".0")


def height(row):
    return f"{num(row.height_mm)} mm"


@dataclass(frozen=True)
class Goal:
    mode: str = LIGHT
    reserve: int = 0
    budget: float | None = None
    step: float = 1.0

    def __post_init__(self):
        if self.mode not in MODES or self.step not in STEPS or isinstance(self.step, bool):
            raise ValueError("请检查设计目标和高度步长。")
        if type(self.reserve) is not int or not 0 <= self.reserve < 100:
            raise ValueError("挠度余量须为 0 至 99 的整数百分比。")
        if self.mode != RESERVE and self.reserve:
            raise ValueError("请在「预留挠度余量」模式下设置百分比。")
        if self.budget is not None:
            positive("质量上限（kg）", self.budget)

    def label(self):
        s = self.mode if self.mode != RESERVE else f"预留 {self.reserve}% 挠度余量后尽量轻"
        if self.budget is not None:
            s += f"，质量 ≤ {num(self.budget)} kg"
        return s


@dataclass(frozen=True)
class Review:
    inputs: Inputs
    goal: Goal
    rows: tuple[Result, ...]
    best: Result | None              # 原题推荐
    first: Result                    # 对照起点
    second: Result | None
    existing: Result | None          # 仅在原候选中按探索目标选择
    trial: Result | None             # 新高度，已复算且优于现有选择
    reason: str

    @property
    def target(self):
        return exact(self.inputs.max_deflection_mm) * (100 - self.goal.reserve) / 100

    @property
    def can_add(self):
        return self.trial is not None and len(self.rows) < 50

    def blockers(self, row):
        beam, limit = self.inputs.beam, self.inputs.max_deflection_mm
        reasons = []
        if beam.excess_mm(row.height_mm, limit) > self.target - exact(limit):
            reasons.append("挠度超限" if beam.excess_mm(row.height_mm, limit) > 0 else "余量不足")
        cap = self.goal.budget
        if cap is not None and beam.mass_kg_exact(row.height_mm) > exact(cap):
            reasons.append("超出质量上限")
        return reasons

    def meets(self, row):
        return not self.blockers(row)

    def verdict(self):
        beam, limit = self.inputs.beam, self.inputs.max_deflection_mm
        if not self.best:
            return "原候选全部超限。" + shortfall(beam, self.rows, limit)
        best = self.best
        gap = -beam.excess_mm(best.height_mm, limit)
        spare = f"距上限约 {gap:.6g} mm" if gap else "恰好达到上限，余量为零"
        lighter = [r for r in self.rows if r.height_mm < best.height_mm]
        if lighter:
            other = max(lighter, key=lambda r: r.height_mm)
            why = (f"更轻的候选中，最接近达标的 {height(other)} 仍超出约 "
                   f"{beam.excess_mm(other.height_mm, limit):.6g} mm。")
        else:
            why = "它是原候选中最轻的一项。" if len(self.rows) > 1 else "原题只有这一项。"
        return (f"原题选 {height(best)}，质量 {num(best.mass_kg)} kg。"
                f"{comparison_text(beam, best, limit)}，{spare}。{why}")

    def pair(self):
        if not self.second:
            return "原题仅有一个高度。可先加入试算高度，再比较两项。"
        beam, limit = self.inputs.beam, self.inputs.max_deflection_mm
        lo, hi = sorted((self.first, self.second), key=lambda r: r.height_mm)
        def ok(row):
            return "达标" if beam.excess_mm(row.height_mm, limit) <= 0 else "超限"
        dm = beam.mass_kg_exact(hi.height_mm) - beam.mass_kg_exact(lo.height_mm)
        dd = beam.excess_mm(lo.height_mm, limit) - beam.excess_mm(hi.height_mm, limit)
        ratio = exact(lo.height_mm) / exact(hi.height_mm)
        return (f"按原题挠度上限，从 {height(lo)}（{ok(lo)}）换到 {height(hi)}（{ok(hi)}），质量增加约 {dm:.6g} kg，"
                f"下挠减少约 {dd:.6g} mm（{100*(1-ratio**3):.5g}%），"
                f"最大弯曲正应力下降约 {100*(1-ratio**2):.5g}%。")

    def suggestion(self):
        base = (f"现有候选中优先考虑 {height(self.existing)}。" if self.existing
                else "现有候选没有一项满足这个目标。")
        if not self.trial:
            return base + self.reason
        r = self.trial
        ref = self.existing or self.best or max(self.rows, key=lambda row: row.height_mm)
        beam, limit = self.inputs.beam, self.inputs.max_deflection_mm
        dm = beam.mass_kg_exact(r.height_mm) - beam.mass_kg_exact(ref.height_mm)
        dd = beam.excess_mm(r.height_mm, limit) - beam.excess_mm(ref.height_mm, limit)
        cost = "增加" if dm > 0 else "减少"
        movement = "增加" if dd > 0 else "减少"
        return (base + f"可试 {height(r)}。与 {height(ref)} 相比，质量{cost}约 {abs(dm):.6g} kg，"
                f"下挠{movement}约 {abs(dd):.6g} mm。" + self.reason)


def _first_tick(cube):
    """求最小正整数 k 使 k³ ≥ cube，避免在等号附近将立方根舍入到错误的台阶。"""
    n = -(-cube.numerator // cube.denominator)
    low, high = 0, 1 << ((n.bit_length() + 2) // 3)
    while low + 1 < high:
        mid = (low + high) // 2
        if mid**3 < n:
            low = mid
        else:
            high = mid
    return high


def _grid(review):
    inputs, goal = review.inputs, review.goal
    beam, limit = inputs.beam, inputs.max_deflection_mm
    step = exact(goal.step)
    # δ(h) = δ(1) / h³，质量正比于高度。用原求解器的精确值求搜索区间。
    tip1 = beam.excess_mm(1, limit) + exact(limit)
    mass1 = beam.mass_kg_exact(1)
    first = _first_tick(tip1 / (review.target * step**3))
    last = None if goal.budget is None else exact(goal.budget) // (mass1 * step)
    if last is not None and first > last:
        required = first * step * mass1
        return None, (f"按 {num(goal.step)} mm 步长，满足挠度目标至少需高 {first*step:.8g} mm，"
                      f"对应质量约 {required:.8g} kg，超过预算。可试更细步长或重新核对预算。")
    if goal.mode == STIFF and last is None and review.existing:
        return None, "未设质量上限，先比较现有候选。想探索更高截面，请指定质量上限。"
    k = last if goal.mode == STIFF and last is not None else first
    h = k * step
    if review.existing:
        old = exact(review.existing.height_mm)
        if (goal.mode == STIFF and h <= old) or (goal.mode != STIFF and h >= old):
            return None, "按这个步长没有更优的新高度。"
    if h >= exact(beam.length_mm):
        return None, "试算高度不小于梁长，请核对尺寸、质量预算和梁模型适用性。"
    try:
        value = float(h)
        if not isfinite(value) or exact(value) != h:
            raise ValueError
        row = calculate(beam, value)
    except (ValueError, OverflowError):
        return None, "试算尺寸超出可表示或可计算范围，请核对单位。"
    if not review.meets(row) or any(model_notes(beam, [row])):
        return None, "试算未通过目标或几何假设检查，请核对输入。"
    if goal.mode == STIFF and last is not None:
        why = "这是预算内该步长允许的最高截面。"
    elif goal.mode == STIFF:
        why = "先找刚好可达标的最低一档。要继续减小下挠，请指定质量上限。"
    else:
        why = "这是该步长下满足目标的最低一档。"
    return row, why


def review_design(inputs, goal=Goal(), *, focus=None, peer=None):
    """确认的输入是唯一数据来源，不接受模型提供的数值、结果或排序。"""
    rows, best = compare(inputs.beam, inputs.heights_mm, inputs.max_deflection_mm)
    rows = tuple(rows)
    by_height = {r.height_mm: r for r in rows}
    if (focus is not None and focus not in by_height) or (peer is not None and peer not in by_height):
        raise ValueError("请从已确认的候选中指定要比较的高度。")
    first = by_height[focus] if focus is not None else best or max(rows, key=lambda r: r.height_mm)
    ordered = sorted(rows, key=lambda r: r.height_mm)
    if peer is not None:
        second = by_height[peer]
        if second == first:
            raise ValueError("请选两个不同的候选高度。")
    elif best and best != first:
        second = best
    else:
        second = next((r for r in ordered if r.height_mm > first.height_mm),
                      next((r for r in reversed(ordered) if r != first), None))
    review = Review(inputs, goal, rows, best, first, second, None, None, "")
    options = [r for r in ordered if review.meets(r)]
    existing = options[-1 if goal.mode == STIFF else 0] if options else None
    review = replace(review, existing=existing)
    if any(model_notes(inputs.beam, rows)):
        return replace(review, reason="原题触发了模型适用性提示，暂停新增尺寸建议。")
    trial, reason = _grid(review)
    return replace(review, trial=trial, reason=reason)
