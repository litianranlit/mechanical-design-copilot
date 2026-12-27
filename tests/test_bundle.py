from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from beam import compare
from bundle import CSV, HTML, MAX_BYTES, STEP, pack, unpack
from demo import EXAMPLE
from report import curve_csv, report
from report_check import verify
from solid import can_export, step_model


STAMP = datetime(2026, 12, 27, 1, 2, 3, tzinfo=timezone.utc)


def files(height=40, limit=.5):
    rows, best = compare(EXAMPLE, (30, height), limit)
    row = rows[-1]
    return (report(EXAMPLE, rows, limit, best, row).encode(),
            curve_csv(EXAMPLE, row),
            step_model(EXAMPLE, row, STAMP) if can_export(EXAMPLE, row) else None)


@pytest.mark.parametrize("height,limit", [(40, .5), (40, .1), (41.5, .2), (1e-7, .5)])
def test_matches_single_downloads(tmp_path, height, limit):
    original = files(height, limit)
    data = pack(*original, STAMP)
    assert pack(*original, STAMP) == data
    html, curve, step = unpack(data)
    assert (html.encode(), curve.encode(), step.encode() if step else None) == original
    row, best, _ = verify(html, curve=curve, step=step)
    assert row.height_mm == height
    assert (best.height_mm if best else None) == {.5: 30, .1: None, .2: 41.5}[limit]
    result = run_check(tmp_path, data, "--details")
    assert result.returncode == 0 and "CSV 的 101" in result.stdout
    assert ("仅含 HTML 和 CSV" if step is None else "STEP 外形") in result.stdout


def run_check(tmp_path, data, *flags):
    path = tmp_path / "查看项.ZIP"
    path.write_bytes(data)
    return subprocess.run([sys.executable, "-X", "utf8", "-S",
                           str(Path(__file__).resolve().parents[1] / "report_check.py"),
                           str(path), *flags], timeout=10, capture_output=True, encoding="utf-8")


@pytest.mark.parametrize("bad", ["html", "curve", "step", "missing", "mixed", "broken"])
def test_reject_inconsistent_bundle(tmp_path, bad):
    html, curve, step = files()
    other = files(20)
    if bad == "html":
        html = html.replace(b"beam-v1", b"beam-v2")
    if bad == "curve":
        curve = other[1]
    if bad == "step":
        step = other[2]
    if bad == "missing":
        step = None
    data = pack(html, curve, step, STAMP)
    flags = ("--csv", "ignored.csv") if bad == "mixed" else ()
    result = run_check(tmp_path, data[:-20] if bad == "broken" else data, *flags)
    assert result.returncode == 2 and "检查失败" in result.stderr and not result.stdout
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("names", [(CSV,), (CSV, HTML, "../beam.step"), (HTML, STEP), (HTML, CSV, "extra")])
def test_only_known_members(names):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name in names:
            archive.writestr(name, b"example")
    with pytest.raises(ValueError, match="列表"):
        unpack(output.getvalue())


def test_size_and_encoding():
    with pytest.raises(ValueError, match="MiB"):
        unpack(bytes(MAX_BYTES + 1))
    with pytest.raises(ValueError, match="编码"):
        unpack(pack(b"\xff", b"csv", None, STAMP))


def test_duplicate_member_and_repacked_zip():
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr(HTML, b"one")
        archive.writestr(CSV, b"curve")
        with pytest.warns(UserWarning, match="Duplicate"):
            archive.writestr(HTML, b"two")
    with pytest.raises(ValueError, match="重复"):
        unpack(output.getvalue())
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(HTML, b"report")
        archive.writestr(CSV, b"curve")
    with pytest.raises(ValueError, match="重新压缩"):
        unpack(output.getvalue())


def test_reject_damaged_csv_and_report_metadata():
    from report_check import verify_bundle

    html, curve, step = files()
    broken = pack(html, curve, step, STAMP).replace(b"x_mm,uz_mm", b"x_mm,uy_mm", 1)
    with pytest.raises(ValueError, match="损坏"):
        verify_bundle(broken)
    broken = html.replace(b'beam-v1" content="{', b'beam-v1" content="!')
    with pytest.raises(ValueError, match="计算书数据格式"):
        verify_bundle(pack(broken, curve, step, STAMP))
