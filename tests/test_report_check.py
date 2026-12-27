from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import subprocess
import sys

import pytest

from beam import compare
from demo import EXAMPLE, HEIGHTS_MM
from intake import Inputs, LABELS
from report import curve_csv, report
from report_check import restore, verify
from solid import step_model


def documents(limit=.5, index=2):
    rows, best = compare(EXAMPLE, HEIGHTS_MM, limit)
    selected = rows[index]
    sources = dict.fromkeys(LABELS, '原文 · "60 cm" & <b>测试</b>')
    return (
        report(EXAMPLE, rows, limit, best, selected, sources),
        curve_csv(EXAMPLE, selected).decode(),
        step_model(EXAMPLE, selected, datetime.now(timezone.utc)).decode(),
    )


@pytest.mark.parametrize("limit,expect", [(.5, 30), (.2, 40), (.1, None)])
@pytest.mark.parametrize("index", [0, 1, 2])
def test_case_replay(index, limit, expect):
    html, curve, step = documents(limit, index)
    row, best, notes = verify(html, curve=curve, step=step)
    assert row.height_mm == HEIGHTS_MM[index]
    assert (best.height_mm if best else None) == expect
    assert notes == []


@pytest.mark.parametrize("old,new", [
    ("0.16875", "0.16876"), ("推荐", "查看"), ("kg/m³", "g/cm³"),
    ("−0.052734375", "0.052734375"), ("60.00,30.00", "60.00,31.00"),
    ("beam-v1", "other"), ("view&quot;: 2", "view&quot;: 0"),
    ("data-field=\"width_mm\"", "data-field=\"force_n\""),
])
def test_reject_mismatch(old, new):
    html, _, _ = documents()
    assert old in html
    with pytest.raises(ValueError):
        verify(html.replace(old, new, 1))


@pytest.mark.parametrize("key,value", [
    ("length_mm", True), ("force_n", -1), ("other", 20), ("heights_mm", [30, 30]),
    ("e_mpa", float("nan")), ("density_kg_m3", "7850"), ("max_deflection_mm", None),
])
def test_reject_invalid_meta(key, value):
    data = Inputs(EXAMPLE, HEIGHTS_MM, .5).values()
    data[key] = value
    meta = escape(json.dumps(dict(inputs=data, view=0)))
    with pytest.raises(ValueError):
        verify(f'<meta name="beam-v1" content="{meta}">')


@pytest.mark.parametrize("old,new", [
    ('"view": 0', '"view": 1, "view": 0'),
    ('"view": 0', '"view": 0, "confirm": true'),
    ('"view": 0', '"view": false'),
    ('"view": 0', '"view": 0.0'),
    ('"force_n": 50', '"force_n": 30, "force_n": 50'),
    ('"max_deflection_mm": 0.5', '"max_deflection_mm": 0.49999999999999999999'),
    ('"length_mm": 600', '"length_mm": 6.00000000000000001e2'),
])
def test_restore_rejects_ambiguous_metadata_before_comparison(old, new):
    body = json.dumps(dict(inputs=Inputs(EXAMPLE, HEIGHTS_MM, .5).values(), view=0))
    assert old in body
    with pytest.raises(ValueError):
        restore(f'<meta name="beam-v1" content="{escape(body.replace(old, new))}">')


def test_two_snapshots_are_ambiguous():
    html, _, _ = documents()
    with pytest.raises(ValueError, match="重复"):
        restore(html + html)


def test_reject_mixed_files():
    html, curve, _ = documents()
    _, other_curve, other_step = documents(index=1)
    for data in (other_curve, curve.replace("x_mm", "x_m"), curve.replace("300.0", "301.0"),
                 curve + "40,606,0\n", curve[:80], curve.replace("-0.16875", "0.16875")):
        with pytest.raises(ValueError, match="CSV"):
            verify(html, curve=data)
    with pytest.raises(ValueError, match="STEP"):
        verify(html, step=other_step)


def test_reject_orphan_step_record_even_when_dimensions_match():
    html, curve, step = documents()
    extra = step.replace("ENDSEC;\nEND-ISO", "#999=PLANE($,#17);\nENDSEC;\nEND-ISO")
    with pytest.raises(ValueError, match="STEP"):
        verify(html, curve=curve, step=extra)


def test_cli_without_site_packages(tmp_path):
    files = [tmp_path / name for name in ("离线.html", "curve.csv", "model.step")]
    for path, data in zip(files, documents(.1), strict=True):
        path.write_bytes(data.encode("utf-8"))
    command = [sys.executable, "-X", "utf8", "-S", str(Path(__file__).resolve().parents[1] / "report_check.py"),
               files[0], "--csv", files[1], "--step", files[2], "--details"]
    run = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=10)
    assert run.returncode == 0 and "无符合条件的方案" in run.stdout
    assert "101" in run.stdout and "3.768 kg" in run.stdout
    assert "超过上限 0.06875 mm" in run.stdout and "中点位移 -0.052734375 mm" in run.stdout
    files[2].write_text(documents(index=1)[2], encoding="ascii")
    run = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=10)
    assert run.returncode == 2 and "STEP" in run.stderr and not run.stdout


def test_random_replay_across_limit_boundaries():
    """固定种子，检查一般输入及上限相邻浮点数，避免依赖一组整尺寸示例。"""
    from decimal import Decimal
    from math import inf, nextafter
    from random import Random

    from beam import Beam
    from report import unit_check

    rng = Random(122703)
    stamp = datetime(2026, 12, 27, tzinfo=timezone.utc)
    for _ in range(1000):
        beam = Beam(rng.uniform(50, 2500), rng.uniform(1, 150), rng.uniform(1, 1500),
                    rng.uniform(1e4, 220000), rng.uniform(500, 9000))
        heights = [rng.uniform(1, 250) for _ in range(rng.randint(1, 10))]
        tip = rng.choice(compare(beam, heights, 1)[0]).deflection_mm
        limit = rng.choice([tip, nextafter(tip, 0), nextafter(tip, inf), rng.uniform(.01, 2)])
        rows, winner = compare(beam, heights, limit)
        selected = rng.choice(rows)
        actual, best, notes = verify(
            report(beam, rows, limit, winner, selected),
            curve=curve_csv(beam, selected).decode(),
            step=step_model(beam, selected, stamp).decode(),
        )
        assert actual == selected and best == winner
        checks = [unit_check(beam, r) for r in rows]
        assert best == min((r for r, c in zip(rows, checks, strict=True) if c[3] <= Decimal(str(limit))),
                           key=lambda r: r.height_mm, default=None)
        assert max(c[-1] for c in checks) <= Decimal("1e-12")
        assert not any(note.startswith("精度提示") for note in notes)
        critical = any(note.startswith("临界提示") for note in notes)
        assert critical == any(c[3] != Decimal(str(limit)) and r.deflection_mm == limit
                               for c, r in zip(checks, rows, strict=True))


def test_extreme_underflow_is_rejected_before_export():
    from beam import Beam
    beam = Beam(600., 20., 1e-321, 200000., 7850.)
    with pytest.raises(ValueError, match="计算范围"):
        compare(beam, [30.], 1)
