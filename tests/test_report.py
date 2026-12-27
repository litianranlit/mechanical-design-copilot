"""独立计算书的结果、单位、图形及临界筛选。"""
import csv
from dataclasses import replace
from decimal import Decimal
from math import nextafter
import re
from xml.etree import ElementTree

import pytest

from beam import Beam, compare
from demo import EXAMPLE, HEIGHTS_MM
from report import curve_csv, report, unit_check


@pytest.mark.parametrize("limit,winner", [
    (0.1, None), (nextafter(.16875, 0), None), (.16875, 40),
    (nextafter(.4, 0), 40), (.4, 30), (nextafter(.4, 1), 30), (1.35, 20),
])
@pytest.mark.parametrize("height", [20, 30, 40])
def test_snapshot(limit, winner, height):
    rows, best = compare(EXAMPLE, [40, 20, 30], limit)
    selected = next(r for r in rows if r.height_mm == height)
    html = report(EXAMPLE, rows, limit, best, selected)
    assert f"当前查看高度 {height} mm" in html and f"δ ≤ {limit} mm" in html
    assert "@page" in html and "break-before:page" in html
    assert "<script" not in html and "http" not in html
    assert "1 MPa = 1 N/mm² = 10⁶ Pa" in html and "1 mm³ = 10⁻⁹ m³" in html
    if winner:
        assert f"最轻方案为 {winner} mm" in html
    else:
        assert "无符合条件的方案" in html and "推荐" not in html
    body = re.search(r"<tbody>(.*?)</tbody>", html)[1]
    for r, tr in zip(rows, ElementTree.fromstring(f"<rows>{body}</rows>"), strict=True):
        h, mass, stress, tip, ok, role = [cell.text or "" for cell in tr]
        assert tuple(map(float, [h, mass, stress, tip])) == tuple(vars(r).values())
        assert (ok == "是") == (r.deflection_mm <= limit)
        assert ("推荐" in role) == (r.height_mm == winner)
        assert ("查看" in role) == (r.height_mm == height)
    load, graph = map(ElementTree.fromstring, re.findall("<svg.*?</svg>", html, re.S))
    section = load.find(".//rect[@id='section']")
    assert float(section.get("width"))/float(section.get("height")) == pytest.approx(20/height)
    expected = [selected] + ([best] if best and selected != best else [])
    scale = max(r.deflection_mm for r in expected)
    for line, row in zip(graph.findall("polyline"), expected, strict=True):
        data = list(csv.reader(curve_csv(EXAMPLE, row).decode().splitlines()))[1:]
        for pt, (_, x, z) in zip(line.get("points").split(), data, strict=True):
            a, b = map(float, pt.split(","))
            assert a == pytest.approx(60 + 490*float(x)/600, abs=.005001)
            assert b == pytest.approx(30 - 120*float(z)/scale, abs=.005001)


def test_worked_example():
    rows, best = compare(EXAMPLE, HEIGHTS_MM, .5)
    html = report(EXAMPLE, rows, .5, best, rows[1])
    for value in ("20 × 30³ / 12", "50 × 600 = 30000 N·mm", "30000 × 30 / (2 × 45000.0)",
                  "50 × 600³ / (3 × 200000 × 45000.0)", "360000 mm³ ≈ 0.00036 m³",
                  "7850 × 360000 × 10⁻⁹", "−0.125 mm", "0.4 mm ≤ 0.5 mm"):
        assert value in html
    assert unit_check(EXAMPLE, best) == tuple(map(Decimal, ["0.00036", "2.826", "10", "0.4", "0"]))


def test_decimal_boundary_rejects_rounded_false_positive():
    limit = 2.1982495420313453
    rows, best = compare(EXAMPLE, [17], limit)
    assert best is None and rows[0].deflection_mm == limit
    html = report(EXAMPLE, rows, limit, best, rows[0])
    assert "临界提示" in html and "无符合条件" in html
    assert "高于上限约 1.1013637e-16" in html and "超过上限约 0 mm" not in html


def test_report_rejects_stale_selection_or_wrong_inputs():
    rows, best = compare(EXAMPLE, HEIGHTS_MM, .5)
    for beam, limit, selected in [
        (EXAMPLE, .1, best), (EXAMPLE, .5, replace(best, mass_kg=1)),
        (replace(EXAMPLE, force_n=100), .5, best),
    ]:
        with pytest.raises(ValueError, match="不一致"):
            report(beam, rows, limit, best, selected)


def test_decimal_dimensions():
    beam = Beam(432.5, 18.75, 71.5, 200000, 7850)
    rows, best = compare(beam, [41.5, 19, 33], .5)
    row = rows[0]
    html = report(beam, rows, .5, best, row)
    assert "41.5³" in html and f"−{row.deflection_mm} mm" in html
    assert unit_check(beam, row)[-1] < Decimal("1e-12")


@pytest.mark.parametrize("reverse", [True, False])
def test_tied_float_mass_is_independent_of_input_order(reverse):
    heights = [1.4, nextafter(1.4, 2.)]
    rows, best = compare(EXAMPLE, sorted(heights, reverse=reverse), 4000)
    assert rows[0].mass_kg == rows[1].mass_kg and best.height_mm == 1.4
    other = next(row for row in rows if row != best)
    html = report(EXAMPLE, rows, 4000, best, other)
    assert "浮点质量相同" in html and "增加约 0 kg" not in html
    assert "最轻方案为 1.4 mm" in html
