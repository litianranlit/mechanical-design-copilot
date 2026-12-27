"""离线复现输入范围与浮点临界点检查。无需第三方包。"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
from math import inf, isclose, nextafter
from random import Random
from sys import float_info

from beam import Beam, compare
from bundle import download_files
from intake import Inputs, parse_requirement
from mechanics_check import integrate
from report import centerline, unit_check
from report_check import verify_bundle


def range_issue(beam, height):
    """独立用十进制消元公式预测应被拒绝的首个量。"""
    with localcontext() as ctx:
        ctx.prec = 80
        length, width, force, modulus, density, h = map(
            lambda x: Decimal(str(x)),
            (beam.length_mm, beam.width_mm, beam.force_n, beam.e_mpa, beam.density_kg_m3, height),
        )
        checks = (
            ("轴线采样间距", length / 100),
            ("截面半宽", width / 2),
            ("截面半高", h / 2),
            ("截面二次矩", width * h**3 / 12),
            ("固定端弯矩", force * length),
            ("质量", density * length * width * h / 10**9),
            ("最大正应力", 6 * force * length / (width * h**2)),
            ("自由端下挠", 4 * force * (length / h)**3 / (modulus * width)),
        )
        return next((name for name, value in checks
                     if not float_info.min <= float(value) <= float_info.max), None)


def audit(seed=122705, cases=6000, *, bundles=False):
    rng = Random(seed)
    counts = Counter()
    worst = Decimal(0)
    stamp = datetime(2026, 12, 27, tzinfo=timezone.utc)
    for case in range(cases):
        span = 12 if case < cases // 2 else 307
        values = [10**rng.uniform(-span, span) for _ in range(6)]
        beam, h = Beam(*values[:5]), values[5]
        reason = range_issue(beam, h)
        context = f"种子 {seed}，第 {case + 1} 组，{beam}，h={h}"
        try:
            row = compare(beam, [h], 1)[0][0]
        except ValueError as exc:
            if not reason or not str(exc).startswith(reason):
                raise ValueError(f"{context}，意外拒绝，预期原因 {reason}") from exc
            counts["拒绝 · " + reason] += 1
            continue
        if reason:
            raise ValueError(f"{context}，未拒绝超范围的{reason}")
        counts["通过范围检查"] += 1
        ref = integrate(beam, h)
        true = -ref.displacement_mm(ref.length_m)
        if float(true) != row.deflection_mm:
            raise ValueError(f"{context}，下挠与积分结果不同")
        worst = max(worst, unit_check(beam, row)[-1])
        if worst > Decimal("1e-12"):
            raise ValueError(f"{context}，十进制复算相对差超过容限")
        for limit in (nextafter(row.deflection_mm, 0), row.deflection_mm, nextafter(row.deflection_mm, inf)):
            if limit == inf:
                continue
            rows, best = compare(beam, [h], limit)
            passed = best is not None
            if passed != (true <= Decimal(str(limit))):
                raise ValueError(f"{context}，上限 {limit} mm 时与积分结论不同")
            counts["临界判定"] += 1
            if passed != (row.deflection_mm <= limit):
                counts["改用显示值会误判"] += 1
            if bundles and limit == row.deflection_mm:
                inputs = Inputs(beam, (h,), limit)
                _, _, step, archive = download_files(inputs, rows, best, row, {}, stamp)
                try:
                    restored, view, selected, winner, _ = verify_bundle(archive)
                except ValueError as exc:
                    raise ValueError(f"{context}，ZIP 无法复算，{exc}") from exc
                if (restored, view, selected, winner) != (inputs, 0, row, best):
                    raise ValueError(f"{context}，ZIP 复算后参数、查看项或推荐不一致")
                counts["ZIP 含 STEP" if step is not None else "ZIP 仅含 HTML 和 CSV"] += 1
        if case % 10 == 0:
            x, z = centerline(beam, row)
            for i in range(101):
                position = ref.length_m * i / 100
                if not (isclose(x[i], float(position * 1000), rel_tol=1e-12)
                        and isclose(z[i], float(ref.displacement_mm(position)), rel_tol=1e-12)
                        and (not i or (x[i] > x[i-1] and z[i] < z[i-1]))):
                    raise ValueError(f"{context}，第 {i} 点位置或位移有误")
                counts["抽检曲线点"] += 1
    return counts, worst


def _mixed_case(rng, alternate):
    """先生成整数基准，再生成中文题。上限以微米记录，便于直接交叉相乘。"""
    length, width, force = rng.randint(200, 1600), rng.randint(5, 80), rng.randint(5, 200)
    modulus = rng.choice([68000, 72000, 105000, 200000, 210000])
    density = rng.choice([2700, 4500, 7850])
    heights = tuple(rng.sample(range(10, 121), rng.randint(1, 50)))
    limit_um = rng.randint(1, 5000)
    dimensions = [f"宽度 {width} mm", "高度 " + "、".join(map(str, heights)) + " mm"]
    if alternate:
        fields = [f"伸出 {Decimal(length)/10} cm", *dimensions, f"密度 {Decimal(density)/1000} g/cm³",
                  f"弹性模量 {Decimal(modulus)/1000} GPa", f"自由端竖直向下集中力 {Decimal(force)/1000} kN",
                  f"挠度上限 {limit_um} μm"]
    else:
        fields = [f"伸出 {length} mm", *dimensions, f"密度 {density} kg/m³", f"弹性模量 {modulus} MPa",
                  f"自由端竖直向下集中力 {force} N", f"挠度上限 {Decimal(limit_um)/1000} mm"]
    rng.shuffle(fields)
    prompt = "实心矩形悬臂梁，左端固定，" + "，".join(fields) + "。"
    expected = Inputs(Beam(length, width, force, modulus, density), heights, limit_um / 1000)
    return prompt, expected, limit_um, rng.randrange(len(heights))


def mixed_audit(seed=122707, cases=2400):
    """多候选、乱序中文、随机查看项。用消元公式独立核对每行及推荐结果。"""
    rng = Random(seed)
    stamp = datetime(2026, 12, 27, tzinfo=timezone.utc)
    counts = Counter()
    for case in range(cases):
        prompt, expected, limit_um, index = _mixed_case(rng, case % 2)
        context = f"种子 {seed}，第 {case + 1} 组，查看索引 {index}，{prompt}"
        draft = parse_requirement(prompt)
        try:
            inputs = draft.complete()
            if inputs != expected:
                raise ValueError("七项参数或候选顺序不同")
            rows, best = compare(inputs.beam, inputs.heights_mm, inputs.max_deflection_mm)
            beam = expected.beam
            length, width, force = beam.length_mm, beam.width_mm, beam.force_n
            numerator = 4 * force * length**3
            eligible = []
            for row, h in zip(rows, expected.heights_mm, strict=True):
                denominator = beam.e_mpa * width * h**3
                if 1000 * numerator <= limit_um * denominator:
                    eligible.append(h)
                mass = Fraction(beam.density_kg_m3 * length * width * h, 10**9)
                stress = Fraction(6 * force * length, width * h**2)
                tip = Fraction(numerator, denominator)
                if (row.height_mm, row.mass_kg, row.stress_mpa, row.deflection_mm) != (
                        h, float(mass), float(stress), float(tip)):
                    raise ValueError(f"高度 {h} mm 的结果或顺序不符")
            if (best.height_mm if best else None) != min(eligible, default=None):
                raise ValueError("推荐项不同")
            origins = {key: draft.origin(key) for key in draft.sources}
            archive = download_files(inputs, rows, best, rows[index], origins, stamp)[-1]
            restored, view, selected, winner, _ = verify_bundle(archive)
            if (restored, view, selected, winner) != (expected, index, rows[index], best):
                raise ValueError("恢复后的参数、查看项或推荐不一致")
        except ValueError as exc:
            raise ValueError(f"{context}，{exc}") from exc
        counts["截面"] += len(rows)
        counts["ZIP"] += 1
        if best is None:
            counts["无解"] += 1
        else:
            counts["查看推荐项" if selected == best else "查看其他项"] += 1
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="核对数值范围、相邻上限和曲线，或回放多候选中文算例")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--bundles", action="store_true", help="对可计算样本用显示下挠作上限，在内存中打包并复算")
    mode.add_argument("--mixed", action="store_true", help="从乱序中文需求到多候选 ZIP 恢复")
    args = parser.parse_args()
    if args.mixed:
        results = mixed_audit()
        print("多候选中文算例与 ZIP 回放通过，固定种子 122707，共 2400 组。")
    else:
        results, error = audit(bundles=args.bundles)
        print("范围预测与积分对照通过，固定种子 122705，共 6000 组。")
        print(f"质量、最大正应力和下挠的最大相对差 {error:.6E}")
    for label, count in results.items():
        print(label, count)
