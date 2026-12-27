"""按截面纤维、单位虚力和能量关系复核主求解器。"""
from dataclasses import replace
from fractions import Fraction
from itertools import count
from math import inf, nextafter
from random import Random

import pytest

from beam import Beam, calculate, compare
from demo import EXAMPLE, HEIGHTS_MM
from mechanics_check import check_mechanics, integrate
from report import centerline, curve_csv, report
from report_check import verify


def test_exact_reference_and_energy():
    ref = integrate(EXAMPLE, 30)
    assert ref.inertia_m4 * 10**12 == 45000
    assert ref.root_curvature == Fraction(-1, 300)
    assert ref.mass_kg == Fraction(2826, 1000)
    assert ref.stress_pa == 10000000
    assert ref.displacement_mm(0) == 0
    assert ref.displacement_mm(ref.length_m / 2) == Fraction(-1, 8)
    assert ref.displacement_mm(ref.length_m) == Fraction(-2, 5)
    # 弯曲应变能 ∫ EI κ²/2 dx 与逐渐施加集中力所做的功相等。
    rigidity = ref.inertia_m4 * EXAMPLE.e_mpa * 10**6
    energy = rigidity * ref.root_curvature**2 * ref.length_m / 6
    assert energy == -EXAMPLE.force_n * ref.displacement_mm(ref.length_m) / 2000


@pytest.mark.parametrize("force,limit", [(4.9, .0392), (50, .4), (.125, .001)])
def test_decimal_equal_and_adjacent_limits(force, limit):
    beam = replace(EXAMPLE, force_n=force)
    for cap, height in [(nextafter(limit, 0), 40), (limit, 30), (nextafter(limit, inf), 30)]:
        rows, best = compare(beam, HEIGHTS_MM, cap)
        assert rows[1].deflection_mm == limit
        assert best.height_mm == height
        check_mechanics(beam, rows, cap, best, rows[1], centerline(beam, rows[1]))


@pytest.mark.parametrize("height,ok", [(17, False), (22, True)])
def test_rounded_equality_is_not_exact(height, ok):
    cap = calculate(EXAMPLE, height).deflection_mm
    rows, best = compare(EXAMPLE, [height], cap)
    assert bool(best) == ok
    html = report(EXAMPLE, rows, cap, best, rows[0])
    assert ("低于上限" if ok else "高于上限") in html
    assert verify(html)[1] == best


@pytest.mark.parametrize("field", ["mass_kg", "stress_mpa", "deflection_mm", "winner", "position", "offset"])
def test_integral_detects_corruption(field):
    rows, best = compare(EXAMPLE, HEIGHTS_MM, .4)
    selected = rows[-1]
    x, z = centerline(EXAMPLE, selected)
    if field == "winner":
        best = selected
    elif field == "position":
        x[37] += .01
    elif field == "offset":
        z[37] *= -1
    else:
        rows[0] = replace(rows[0], **{field: getattr(rows[0], field) * 1.000001})
    with pytest.raises(ValueError, match="积分复核失败"):
        check_mechanics(EXAMPLE, rows, .4, best, selected, (x, z))


def test_balanced_products_do_not_overflow_or_underflow():
    # 中间量 L³ 可能超过双精度或舍入为零，即使各输出仍可表示。
    for length, force, modulus, expected in [
        (1e110, 1e-100, 1e130, 4e100), (1e-110, 1e100, 1e-130, 4e-100)
    ]:
        beam = Beam(length, 1, force, modulus, 1)
        rows, best = compare(beam, [1], expected)
        assert best.deflection_mm == expected
        check_mechanics(beam, rows, expected, best, best, centerline(beam, best))


@pytest.mark.parametrize("heights", [None, 3, [1, 1.], range(1, 52), count(1)])
def test_reject_invalid_candidate_sequence(heights):
    with pytest.raises(ValueError, match="候选高度"):
        compare(EXAMPLE, heights, 1)


def test_accept_50_unsorted_heights():
    rows, best = compare(EXAMPLE, reversed(range(1, 51)), .4)
    assert best.height_mm == 30
    assert [r.height_mm for r in rows] == list(range(50, 0, -1))


def test_csv_does_not_merge_decimals_or_allow_nonfinite():
    rows, best = compare(EXAMPLE, [30], .4)
    html = report(EXAMPLE, rows, .4, best, best)
    curve = curve_csv(EXAMPLE, best).decode()
    for bad in ("-0.400000000000000001", "sNaN", "Infinity", "1e-9999"):
        with pytest.raises(ValueError, match="CSV"):
            verify(html, curve=curve.replace("600.0,-0.4", "600.0," + bad))


def test_log_scale_integration_and_adjacent_limits():
    rng = Random(122704)
    for _ in range(150):
        beam = Beam(*(10**rng.uniform(-14, 14) for _ in range(5)))
        h = 10**rng.uniform(-14, 14)
        ref = integrate(beam, h)
        cap = float(-ref.displacement_mm(ref.length_m))
        for limit in (nextafter(cap, 0), cap, nextafter(cap, inf)):
            rows, best = compare(beam, [h, 2*h], limit)
            check_mechanics(beam, rows, limit, best, rows[0], centerline(beam, rows[0]))


@pytest.mark.parametrize("beam,height,reason", [
    (Beam(5e-324, 1e-150, 1e308, 1e-300, 1e300), 1, "采样间距"),
    (Beam(1, 5e-324, 1e-100, 1, 1e300), 1e6, "半宽"),
    (Beam(1, 1, 1, 1, 1), 1e110, "截面二次矩"),
    (Beam(10, 1, 1e308, 1, 1), 1, "固定端弯矩"),
    (Beam(1, 1, 1, 1, 1e-310), 1, "质量"),
    (Beam(1, 1, 1e308, 1, 1), 1, "最大正应力"),
    (Beam(1, 1, 1, 1e-310, 1), 1, "自由端下挠"),
])
def test_range_diagnostics(beam, height, reason):
    with pytest.raises(ValueError, match=reason):
        calculate(beam, height)


def test_model_advice_does_not_change_formula_selection():
    from report import model_notes

    beam = Beam(10, 1, 1, 400, 1000)
    rows, best = compare(beam, [1, 10], 10)
    assert best.height_mm == 1 and best.deflection_mm == beam.length_mm
    notes = list(model_notes(beam, rows))
    assert len(notes) == 2 and all("1 项" in text for text in notes)
    assert verify(report(beam, rows, 10, best, rows[1]))[2] == notes


def test_step_rejects_out_of_range_volume_but_handles_large_face():
    from datetime import datetime, timezone
    from solid import can_export, step_model

    beam = Beam(1e155, 1e155, 1e-155, 1e155, 1.)
    now = datetime.now(timezone.utc)
    rows, best = compare(beam, [1, 1e-5], 4)
    assert best == rows[0] and not can_export(beam, best)
    with pytest.raises(ValueError, match="体积"):
        step_model(beam, best, now)
    assert can_export(beam, rows[1])
    data = step_model(beam, rows[1], now).decode()
    assert verify(report(beam, rows, 4, best, rows[1]), step=data)[1] == best


@pytest.mark.parametrize("text", ["0"*64 + "1", "1"*4097])
def test_oversized_manual_field(text):
    from intake import manual_value, LIMIT

    with pytest.raises(ValueError, match="过长"):
        manual_value(LIMIT, text)


def test_mass_difference_keeps_low_bits_of_nearby_heights():
    from report import tradeoff

    rows, best = compare(EXAMPLE, [22, nextafter(22., 23.)], 2)
    assert "质量增加约 3.768e-16 kg" in tradeoff(EXAMPLE, rows[1], best)


def test_integer_api_preserves_display_and_geometry():
    with pytest.raises(ValueError, match="精度"):
        calculate(EXAMPLE, 2**53 + 1)
    with pytest.raises(ValueError, match="精度"):
        replace(EXAMPLE, length_mm=2**60)


def test_seeded_range_audit():
    from numeric_audit import audit

    counts, worst = audit(cases=40, bundles=True)
    assert counts["ZIP 含 STEP"] + counts["ZIP 仅含 HTML 和 CSV"] == counts["通过范围检查"]
    assert 20 <= counts["通过范围检查"] < 40
    assert counts["临界判定"] == 3 * counts["通过范围检查"]
    assert counts["抽检曲线点"] >= 202
    assert 0 < worst < 1e-12


def test_mixed_unit_candidate_replay():
    from numeric_audit import mixed_audit

    # 固定种子的前 80 组包含无解、查看推荐和查看其他截面三种情况。
    assert mixed_audit(cases=80) == {
        "截面": 2159, "ZIP": 80, "查看其他项": 73, "查看推荐项": 6, "无解": 1,
    }
