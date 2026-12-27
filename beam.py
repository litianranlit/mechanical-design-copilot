"""实心矩形悬臂梁，自由端竖直向下集中力。"""
from dataclasses import dataclass
from fractions import Fraction
from itertools import islice
from math import inf, isfinite, nextafter
from sys import float_info


def positive(name: str, value: float) -> None:
    try:
        valid = type(value) in (float, int) and isfinite(value) and value > 0
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(f"{name} 必须为有限正数")
    if type(value) is int and (float(value) != value or _exact(float(value)) != value):
        raise ValueError(f"{name} 整数超出可保留精度，请核对输入")


def validate_heights(heights):
    if not isinstance(heights, tuple) or not 1 <= len(heights) <= 50:
        raise ValueError("至少需要一个候选高度，最多 50 个")
    for height in heights:
        positive("候选高度 height_mm", height)
    if len(set(heights)) != len(heights):
        raise ValueError("候选高度不能重复")


def _exact(value):
    """沿用表单确认的十进制值，避免引入二进制表示的尾差。"""
    return Fraction(str(value))


def _normal(name, value):
    """仅在送往图表、CSV 或报告时转为双精度，防止下溢悄悄损失有效位。"""
    try:
        result = float(value)
    except OverflowError:
        result = float("inf")
    if not float_info.min <= result <= float_info.max:
        raise ValueError(f"{name}超出计算范围，请检查输入和单位")
    return result


@dataclass(frozen=True)
class Beam:
    length_mm: float
    width_mm: float
    force_n: float
    e_mpa: float
    density_kg_m3: float

    def __post_init__(self):
        for name, value in vars(self).items():
            positive(name, value)

    def _terms(self, height_mm):
        positive("height_mm", height_mm)
        inertia = _exact(self.width_mm) * _exact(height_mm)**3 / 12
        moment = _exact(self.force_n) * _exact(self.length_mm)
        return inertia, moment

    def bending_terms(self, height_mm: float) -> tuple[float, float]:
        """截面二次矩 I（mm⁴）与固定端弯矩 M（N·mm）。"""
        inertia, moment = self._terms(height_mm)
        return _normal("截面二次矩", inertia), _normal("固定端弯矩", moment)

    def _tip(self, inertia):
        return _exact(self.force_n) * _exact(self.length_mm)**3 / (3 * _exact(self.e_mpa) * inertia)

    def mass_kg_exact(self, height_mm) -> Fraction:
        """相邻高度先求精确质量差，避免对两个接近的浮点数做减法。"""
        positive("height_mm", height_mm)
        volume_mm3 = _exact(self.length_mm) * _exact(self.width_mm) * _exact(height_mm)
        return _exact(self.density_kg_m3) * volume_mm3 / 10**9

    def excess_mm(self, height_mm, limit) -> Fraction:
        """正数表示超限，零表示恰好达标。差值在转浮点数前求出。"""
        positive("max_deflection_mm", limit)
        inertia, _ = self._terms(height_mm)
        return self._tip(inertia) - _exact(limit)


@dataclass(frozen=True)
class Result:
    height_mm: float
    mass_kg: float
    stress_mpa: float
    deflection_mm: float


def calculate(beam: Beam, height_mm: float) -> Result:
    if not isinstance(beam, Beam):
        raise ValueError("缺少梁参数")
    inertia, moment = beam._terms(height_mm)
    # 输出还需要等分 100 个区间及绘制截面半宽、半高。
    _normal("轴线采样间距", _exact(beam.length_mm) / 100)
    _normal("截面半宽", _exact(beam.width_mm) / 2)
    _normal("截面半高", _exact(height_mm) / 2)
    _normal("截面二次矩", inertia)
    _normal("固定端弯矩", moment)
    h = _exact(height_mm)
    stress = moment * h / (2 * inertia)
    tip = beam._tip(inertia)
    mass = beam.mass_kg_exact(height_mm)
    return Result(height_mm, _normal("质量", mass), _normal("最大正应力", stress),
                  _normal("自由端下挠", tip))


def compare(beam: Beam, heights_mm, max_deflection_mm: float):
    """保留输入顺序。按十进制输入精确判定，等号入选，无解时返回 None。"""
    positive("max_deflection_mm", max_deflection_mm)
    try:
        heights = tuple(islice(heights_mm, 51))
    except TypeError as exc:
        raise ValueError("请提供候选高度序列") from exc
    validate_heights(heights)
    rows = [calculate(beam, h) for h in heights]
    eligible = (r for r in rows if beam.excess_mm(r.height_mm, max_deflection_mm) <= 0)
    # ρ、L、b 全部相同且为正，质量严格正比于高度。
    return rows, min(eligible, key=lambda row: row.height_mm, default=None)


def limit_steps(beam: Beam, rows: list[Result]) -> list[tuple[float, Result]]:
    """固定本轮的梁和候选，按上限从严到宽，列出推荐发生变化的首个可填值。

    表单把最短十进制表示作为输入。显示下挠若略小于精确值，直接回填
    会仍然超限，所以要向上移动一个浮点数。相同入口只保留较轻的候选。
    """
    steps = {}
    for row in sorted(rows, key=lambda r: r.height_mm):
        start = row.deflection_mm
        if beam.excess_mm(row.height_mm, start) > 0:
            start = nextafter(start, inf)
        if isfinite(start):
            steps.setdefault(start, row)
    return sorted(steps.items())
