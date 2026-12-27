"""从导出的 STEP 引用关系重建六个面，独立核对方向、拓扑、体积。"""
from datetime import datetime, timezone
import re

import pytest

from beam import Beam, calculate
from demo import EXAMPLE
from solid import step_model
from step_check import check_step


@pytest.mark.parametrize("beam, height", [
    (EXAMPLE, 20), (EXAMPLE, 30), (EXAMPLE, 40),
    (Beam(123.456, 21.3, 55, 110000, 4500), 37.7),
    (Beam(1e-5, 2e-6, 1, 1000, 5000), 5e-6),
])
def test_exported_solid(beam, height):
    row = calculate(beam, height)
    data = step_model(beam, row, datetime(2026, 1, 1, tzinfo=timezone.utc)).decode("ascii")
    volume = check_step(data, beam.length_mm, beam.width_mm, height)
    assert volume * beam.density_kg_m3 * 1e-9 == pytest.approx(row.mass_kg, rel=1e-12, abs=0)


@pytest.mark.parametrize("pattern,replacement", [
    (r"SI_UNIT\(\.MILLI\.,\.METRE\.\)", "SI_UNIT($,.METRE.)"),
    (r"(ADVANCED_FACE\(.*?),\.T\.", r"\1,.F."),
    (r"(EDGE_CURVE\(.*?),\.T\.", r"\1,.F."),
    (r"(FACE_OUTER_BOUND\(.*?),\.T\.", r"\1,.F."),
    (r"(SHAPE_DEFINITION_REPRESENTATION\(#\d+,)#\d+", r"\g<1>#1"),
])
def test_reject_damaged_step(pattern, replacement):
    data = step_model(EXAMPLE, calculate(EXAMPLE, 30), datetime.now(timezone.utc)).decode("ascii")
    damaged, count = re.subn(pattern, replacement, data, count=1)
    assert count == 1
    with pytest.raises(AssertionError):
        check_step(damaged, 600, 20, 30)


def test_reject_silent_coordinate_rounding():
    data = step_model(EXAMPLE, calculate(EXAMPLE, 30), datetime.now(timezone.utc)).decode()
    assert "600.0" in data
    with pytest.raises(AssertionError):
        check_step(data.replace("600.0", "600.000000000000001"), 600, 20, 30)


@pytest.mark.parametrize("old,new", [
    ("HEADER;", "HEADER;\nEXTRA;"),
    ("2026-01-01", "2026-99-99"), ("+00:00", "+08:00"),
    ("2000,#1", "2000,#6"), ("APPLICATION_PROTOCOL_DEFINITION", "OTHER_DEFINITION"),
    ("GEOMETRIC_REPRESENTATION_CONTEXT(3)", "GEOMETRIC_REPRESENTATION_CONTEXT(2)"),
    ("GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT", "GLOBAL_OTHER_CONTEXT"),
    ("LENGTH_UNIT()", "AREA_UNIT()"),
    ("ENDSEC;\nEND-ISO", "#999=PLANE($,#17);\nENDSEC;\nEND-ISO"),
    ("ENDSEC;\nEND-ISO", "#999=PLANE($,#999);\nENDSEC;\nEND-ISO"),
    ("ENDSEC;\nEND-ISO", "#1=PLANE($,#17);\nENDSEC;\nEND-ISO"),
    ("ENDSEC;\nEND-ISO", "ENDSEC;\nEXTRA;\nEND-ISO"),
    ("#1=APPLICATION_CONTEXT", "#1=OTHER();APPLICATION_CONTEXT"),
])
def test_reject_unrelated_or_inconsistent_records(old, new):
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    data = step_model(EXAMPLE, calculate(EXAMPLE, 40), stamp).decode("ascii")
    assert old in data
    with pytest.raises((ValueError, AssertionError)):
        check_step(data.replace(old, new, 1), 600, 20, 40)
