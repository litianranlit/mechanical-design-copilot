"""用独立解析式检查三维、位移图、计算书及下载数据的一致性。"""
import csv
from datetime import datetime, timezone
from itertools import product
from math import nextafter
import re
import subprocess
import sys
from pathlib import Path

import pytest

from beam import Beam, calculate, compare
from demo import EXAMPLE
from solid import can_export, step_model
from step_check import check_step
from views import curve, curve_csv, geometry, report, section


@pytest.mark.parametrize("length,width,height", [
    (600, 20, 30), (123.456, 23.75, 11.2), (45, 120, 20), (35, 20, 80),
    (12000, 1.5, 3.25), (2.1e-6, 3.7e-6, 5.5e-6),
])
def test_geometry_and_coordinates(length, width, height):
    beam = Beam(length, width, 71.5, 195000, 7800)
    row = calculate(beam, height)
    model = geometry(beam, row, overlay=True)
    mesh, edges, shaft, arrow, line = model.data
    expected = set(product((0, length), (-width/2, width/2), (-height/2, height/2)))
    assert set(zip(mesh.x, mesh.y, mesh.z)) == expected
    assert len(mesh.i) == len(mesh.j) == len(mesh.k) == 12
    pairs = list(zip(edges.x, edges.y, edges.z))
    assert len(pairs) == 36
    segments = set()
    for a, b, separator in zip(pairs[::3], pairs[1::3], pairs[2::3]):
        assert a in expected and b in expected
        assert sum(p != q for p, q in zip(a,b)) == 1
        assert separator == (None, None, None)
        segments.add(frozenset((a,b)))
    assert len(segments) == 12
    assert shaft.x == (length, length) and shaft.y == (0,0)
    assert shaft.z[1] > shaft.z[0] == height/2
    assert (arrow.x[0], arrow.y[0], arrow.z[0]) == (length, 0, height/2)
    assert all(shaft.z[1] > z > height/2 for z in arrow.z[1:])
    assert "71.5 N ↓" in model.layout.scene.annotations[-1].text
    assert not model.layout.scene.annotations[0].showarrow
    scene = model.layout.scene
    scales = []
    for axis in "xyz":
        lo, hi = scene[axis+"axis"].range
        scales.append(scene.aspectratio[axis] / (hi-lo))
        assert all(lo < value < hi for trace in model.data for value in trace[axis] if value is not None)
    assert scales == pytest.approx([scales[0]]*3, rel=1e-12, abs=0)
    assert scene.camera.projection.type == "orthographic"
    plot = curve(beam, row).data[0]
    samples = list(csv.reader(curve_csv(beam, row).decode().splitlines()))
    assert samples[0] == ["height_mm", "x_mm", "uz_mm"]
    assert len(samples) == 102
    assert plot.x == line.x and plot.y == line.customdata
    assert all(y == 0 for y in line.y)
    for i, sample in enumerate(samples[1:]):
        h, x, uz = map(float, sample)
        assert (h,x,uz) == (height, plot.x[i], plot.y[i])
        assert x == pytest.approx(i * length/100)
        inertia = width * height**3 / 12
        actual = -beam.force_n * x**2 * (3*length-x)/(6*beam.e_mpa*inertia)
        assert uz == pytest.approx(actual, rel=1e-12, abs=0)
        if i:
            assert uz < plot.y[i-1] and line.z[i] < line.z[i-1]
    html = report(beam, [row], 1, row if row.deflection_mm <= 1 else None, row)
    points = re.search(r'<polyline points="([^"]+)"', html)[1].split()
    assert len(points) == 101
    assert [points[i] for i in (0,50,100)] == ["60.00,30.00","305.00,67.50","550.00,150.00"]
    assert f"−{row.deflection_mm} mm" in html


def test_shared_view_and_scale():
    rows, best = compare(EXAMPLE, [40,20,30], .5)
    scenes, scales = [], []
    for row in rows:
        model = geometry(EXAMPLE, row, overlay=True, candidates=rows)
        scenes.append([model.layout.scene[a+"axis"].range for a in "xyz"])
        scales.append(model.data[-1].z[-1]/-row.deflection_mm)
        traces = curve(EXAMPLE, row, best).data
        assert len(traces) == (1 if row == best else 2)
        if row != best:
            assert traces[1].y[-1] == -.4 and traces[1].line.dash == "dash"
        assert len(curve(EXAMPLE, row, None).data) == 1
    assert scenes[0] == scenes[1] == scenes[2]
    assert scales == pytest.approx([90/1.35]*3)


@pytest.mark.parametrize("axis", range(3))
@pytest.mark.parametrize("dimension", [1e-8,1e-7,nextafter(1e-7,1)])
def test_precision_guard(axis, dimension):
    dims = [100, 12, 20]
    dims[axis] = dimension
    beam = Beam(*dims[:2], 50, 200000, 7850)
    row = calculate(beam, dims[2])
    stamp = datetime.now(timezone.utc)
    assert can_export(beam, row) == (dimension > 1e-7)
    if dimension <= 1e-7:
        with pytest.raises(ValueError, match="精度"):
            step_model(beam, row, stamp)
    else:
        assert check_step(step_model(beam, row, stamp).decode(), *dims) > 0


@pytest.mark.parametrize("before,after", [
    ("PRODUCT_CONTEXT(", "UNKNOWN("), ("PRODUCT_DEFINITION_FORMATION(", "UNKNOWN("),
    ("1.E-07", "1.E-03"), ("LINE(", "CIRCLE("), ("VECTOR(", "UNKNOWN("),
    ("FACE_OUTER_BOUND(", "FACE_BOUND("), ("EDGE_LOOP(", "BAD_LOOP("),
    ("ORIENTED_EDGE(", "BAD_EDGE("), ("AUTOMOTIVE_DESIGN", "UNKNOWN"),
    ("SI_UNIT($,.RADIAN.)", "SI_UNIT($,.METRE.)"),
])
def test_corrupted_geometry(before, after):
    data = step_model(EXAMPLE, calculate(EXAMPLE, 40), datetime.now(timezone.utc)).decode()
    assert before in data
    with pytest.raises(AssertionError):
        check_step(data.replace(before, after, 1), 600, 20, 40)


def test_local_step_command(tmp_path):
    path = tmp_path / "矩形梁.step"
    path.write_bytes(step_model(EXAMPLE, calculate(EXAMPLE, 30), datetime.now(timezone.utc)))
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).parents[1]/"step_check.py"), str(path), "600"]
    for dims, code, message in [(["20","30"],0,"360000 mm³"), (["30","20"],2,"检查失败")]:
        run = subprocess.run(cmd+dims, capture_output=True, encoding="utf8", timeout=5)
        assert run.returncode == code and message in run.stdout+run.stderr


@pytest.mark.parametrize("height", [5.5, 20, 34.6, 250])
def test_section_and_front(height):
    row = calculate(EXAMPLE, height)
    fig = section(EXAMPLE, row)
    boundary, = fig.data
    assert set(zip(boundary.x,boundary.y)) == set(product((-10,10),(-height/2,height/2)))
    assert boundary.x[0] == boundary.x[-1] and boundary.y[0] == boundary.y[-1]
    assert fig.layout.yaxis.scaleanchor == "x" and fig.layout.yaxis.scaleratio == 1
    arrow, = fig.layout.annotations
    assert (arrow.x, arrow.y, arrow.ax) == (0, height/2, 0) and arrow.ay < 0
    camera = geometry(EXAMPLE, row, front=True).layout.scene.camera
    assert camera.eye.x == camera.eye.z == 0 and camera.eye.y < 0


@pytest.mark.parametrize("angles,eye", [
    ((0, 0), (0, -2.5, 0)), ((90, 0), (2.5, 0, 0)),
    ((-90, 0), (-2.5, 0, 0)), ((180, 0), (0, 2.5, 0)),
    ((0, 30), (0, -2.5*3**.5/2, 1.25)),
])
def test_custom_view_uses_engineering_axes(angles, eye):
    row = calculate(EXAMPLE, 30)
    model = geometry(EXAMPLE, row, angles=angles)
    camera = model.layout.scene.camera
    assert camera.projection.type == "orthographic"
    assert (camera.eye.x, camera.eye.y, camera.eye.z) == pytest.approx(eye)
    assert model.data[0].x == geometry(EXAMPLE, row).data[0].x
