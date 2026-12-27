"""独立积分与结果对照。积分只使用输入尺寸、材料和力。"""
from dataclasses import dataclass
from fractions import Fraction
from math import isclose


def _integral(f, a, b):
    """单区间辛普森积分。这里所有被积函数至多二次，分数运算下无截断误差。"""
    mid = (a + b) / 2
    return (b - a) * (f(a) + 4 * f(mid) + f(b)) / 6


@dataclass(frozen=True)
class Reference:
    length_m: Fraction
    mass_kg: Fraction
    inertia_m4: Fraction
    root_moment_nm: Fraction
    root_curvature: Fraction
    stress_pa: Fraction

    def displacement_mm(self, x_m):
        # 在 x 处施加向上的单位虚力。左侧截面的虚弯矩为 x-s，右侧为零。
        def work(s):
            curvature = self.root_curvature * (1 - s / self.length_m)
            return curvature * (x_m - s)

        return 1000 * _integral(work, Fraction(0), x_m)


def integrate(beam, height_mm):
    length, width, height = (Fraction(str(v)) / 1000 for v in
                             (beam.length_mm, beam.width_mm, height_mm))
    modulus = Fraction(str(beam.e_mpa)) * 10**6
    density = Fraction(str(beam.density_kg_m3))
    force = Fraction(str(beam.force_n))
    lo, hi = -height / 2, height / 2
    inertia = _integral(lambda z: width * z**2, lo, hi)
    # 单位曲率下的截面恢复力矩，按各纤维正应力乘力臂积分。
    stiffness = _integral(lambda z: modulus * z * width * z, lo, hi)
    curvature = -force * length / stiffness
    # 用实际曲率形成的应力场积分，核对固定端弯矩大小。
    moment = abs(_integral(lambda z: modulus * curvature * z * width * z, lo, hi))
    stress = abs(modulus * curvature * hi)
    mass = _integral(lambda z: density * width * length, lo, hi)
    return Reference(length, mass, inertia, moment, curvature, stress)


def _check(name, actual, expected):
    if not isclose(actual, float(expected), rel_tol=1e-12, abs_tol=0):
        raise ValueError(f"积分复核失败，{name} 为 {actual}，预期约 {float(expected)}")


def check_mechanics(beam, rows, limit, best, selected, coordinates):
    """复核所有候选与推荐项，另检查查看项的全部有符号位移。"""
    if selected not in rows:
        raise ValueError("积分复核失败，查看项不在候选列表内")
    feasible = []
    cap = Fraction(str(limit))
    for row in rows:
        ref = integrate(beam, row.height_mm)
        tip = -ref.displacement_mm(ref.length_m)
        inertia, moment = beam.bending_terms(row.height_mm)
        _check("截面二次矩 (mm⁴)", inertia, ref.inertia_m4 * 10**12)
        _check("固定端弯矩 (N·mm)", moment, ref.root_moment_nm * 1000)
        _check("质量 (kg)", row.mass_kg, ref.mass_kg)
        _check("最大正应力 (MPa)", row.stress_mpa, ref.stress_pa / 10**6)
        _check("自由端下挠 (mm)", row.deflection_mm, tip)
        if (tip <= cap) != (beam.excess_mm(row.height_mm, limit) <= 0):
            raise ValueError(f"积分复核失败，高度 {row.height_mm} mm 的达标判断不符")
        if tip <= cap:
            feasible.append((ref.mass_kg, row.height_mm))
        if row == selected:
            x, z = coordinates
            if len(x) != 101 or len(z) != 101:
                raise ValueError("积分复核需要 101 个采样点")
            for i in range(101):
                position = ref.length_m * i / 100
                _check(f"第 {i} 点位置 (mm)", x[i], position * 1000)
                _check(f"第 {i} 点位移 (mm)", z[i], ref.displacement_mm(position))
    winner = min(feasible)[1] if feasible else None
    if winner != (best.height_mm if best else None):
        raise ValueError("积分复核失败，推荐项与积分结果不符")

def details(beam, height_mm, limit):
    """将查看项的独立积分结果列为可与计算书逐项对照的文本。"""
    ref = integrate(beam, height_mm)
    mid = ref.displacement_mm(ref.length_m / 2)
    end = ref.displacement_mm(ref.length_m)
    margin = Fraction(str(limit)) + end
    if margin == 0:
        decision = "恰好等于上限，达标"
    elif margin > 0:
        decision = f"距上限尚余 {margin:.12g} mm，达标"
    else:
        decision = f"超过上限 {-margin:.12g} mm，超限"
    yield f"查看项积分明细（h = {height_mm} mm，数值最多显示 12 位有效数字）"
    yield f"截面二次矩 {ref.inertia_m4 * 10**12:.12g} mm⁴，质量 {ref.mass_kg:.12g} kg"
    yield f"固定端弯矩大小 {ref.root_moment_nm * 1000:.12g} N·mm，最大正应力 {ref.stress_pa / 10**6:.12g} MPa"
    yield f"固定端曲率 {ref.root_curvature:.12g} m⁻¹，中点位移 {mid:.12g} mm，端点位移 {end:.12g} mm"
    yield f"下挠上限 {limit} mm，{decision}。"
