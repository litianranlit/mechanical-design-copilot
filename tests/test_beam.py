from dataclasses import replace
from math import inf, nan, nextafter

import pytest

from beam import Beam, calculate, compare

BEAM = Beam(length_mm=600, width_mm=20, force_n=50, e_mpa=200000, density_kg_m3=7850)
HEIGHTS = [20, 30, 40]
INVALID = [0, -1, nan, inf, -inf, True, "20", None]


@pytest.mark.parametrize("height,mass,stress,deflection", [
    (20, 1.884, 22.5, 1.35),
    (30, 2.826, 10, 0.4),
    (40, 3.768, 5.625, 0.16875),
])
def test_reference(height, mass, stress, deflection):
    row = calculate(BEAM, height)
    assert row.height_mm == height
    assert (row.mass_kg, row.stress_mpa, row.deflection_mm) == pytest.approx(
        (mass, stress, deflection), rel=1e-12
    )


@pytest.mark.parametrize("limit,expected", [
    (1.35, 20), (0.5, 30), (0.4, 30), (nextafter(0.4, 0), 40),
    (0.2, 40), (0.16875, 40), (0.1, None),
])
def test_lightest_eligible(limit, expected):
    rows, best = compare(BEAM, HEIGHTS[::-1], limit)
    assert [row.height_mm for row in rows] == HEIGHTS[::-1]
    assert (best.height_mm if best else None) == expected


def test_double_height():
    small, large = [calculate(BEAM, h) for h in (20, 40)]
    assert large.mass_kg == pytest.approx(2 * small.mass_kg)
    assert large.stress_mpa == pytest.approx(small.stress_mpa / 4)
    assert large.deflection_mm == pytest.approx(small.deflection_mm / 8)


@pytest.mark.parametrize("bad", INVALID)
@pytest.mark.parametrize("field", vars(BEAM))
def test_invalid_beam(field, bad):
    with pytest.raises(ValueError, match=field):
        replace(BEAM, **{field: bad})


@pytest.mark.parametrize("bad", INVALID)
def test_invalid_height(bad):
    with pytest.raises(ValueError, match="height_mm"):
        compare(BEAM, [30, bad], 0.5)


@pytest.mark.parametrize("bad", INVALID)
def test_invalid_limit(bad):
    with pytest.raises(ValueError, match="max_deflection_mm"):
        compare(BEAM, HEIGHTS, bad)


def test_no_candidates():
    with pytest.raises(ValueError, match="候选"):
        compare(BEAM, [], 0.5)


@pytest.mark.parametrize("height", [1e-300, 1e300])
def test_arithmetic_range(height):
    with pytest.raises(ValueError):
        calculate(BEAM, height)
