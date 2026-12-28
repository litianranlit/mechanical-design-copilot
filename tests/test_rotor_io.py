"""联算输入、复算、旧包迁移和对话。全套核心功能无需仿真依赖。"""
import csv
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from rotor import assess, example_settings
from rotor_input import encode, decode, MAX_INPUT
from rotor_report import build, restore, MAX_BUNDLE
from rotor_assist import answer, explain, modify
from rotor_cli import main
from rotor_life import Fit, Bearing
from shaft import gear_example, Spec


@pytest.fixture(scope="module")
def sample():
    s = gear_example()
    p = assess(s, example_settings(s))
    files, data = build(p, p.preferred, 2)
    return p, files, data


def test_canonical_package(sample):
    p, files, data = sample
    assert len(files) == 11
    assert restore(data) == (p, 30, 2)
    with ZipFile(BytesIO(data)) as z:
        assert z.namelist() == list(files) and z.testzip() is None
        assert all(z.read(k) == v for k, v in files.items())
    assert build(p, p.preferred, 2)[1] == data
    for key, n in (("nodes", 63), ("fatigue", 12), ("parts", 9), ("candidates", 9), ("bearings", 6)):
        table = list(csv.reader(files[key+".csv"].decode("utf-8-sig").splitlines()))
        assert len(table) == n+1 and all(len(row) == len(table[0]) for row in table)
    assert b"POINTS 21 double" in files["beam.vtk"]
    assert "单元" in files["report.html"].decode() and b"<script" not in files["report.html"]
    assert decode(files["input.json"]) == (p.plan.spec, p.settings, 30, 2)


def test_rejected_still_recalculable(sample):
    p, _, _ = sample
    files, data = build(p, p.select(28), 3)
    assert len(files) == 9
    assert "parts.csv" not in files and "layout.svg" not in files
    assert "不生成装配清单" in files["report.html"].decode()
    assert restore(data) == (p, 28, 3)
    with pytest.raises(ValueError):
        build(p, replace(p.select(28), failures=()), 3)


def test_input_round_trip_custom(sample):
    p, _, _ = sample
    cfg = replace(p.settings, fit=Fit(custom=Bearing("Test", 20, 46, 13, 12500, 6000, 14000, 25, 28)))
    raw = encode(p.plan.spec, cfg, 30, 1)
    assert decode(raw) == (p.plan.spec, cfg, 30, 1)
    for d, i in ((True, 1), (31, 1), (30, True), (30, 1.0), (30, 4)):
        with pytest.raises(ValueError):
            encode(p.plan.spec, cfg, d, i)


@pytest.mark.parametrize("path,value", [
    ("diameter", 29), ("format", "wrong"), ("case", True), ("case", 0), ("recommend", 30),
    ("shaft.diameters", [30]*61), ("shaft.span", float("inf")), ("shaft.seat", float("nan")),
    ("settings.duty.shares", [70, 20, 0]), ("shaft.combos", []),
    ("settings.fit.custom", {"code": "<script>"}), ("settings.boundary.divisions", 64),
    ("shaft.key.width", "8"), ("shaft.gears.side1", "+X"), ("settings", None)])
def test_refuse_unknown_or_invalid_parameters(sample, path, value):
    data = json.loads(sample[1]["input.json"])
    target = data
    *fields, key = path.split(".")
    for name in fields:
        target = target[name]
    target[key] = value
    with pytest.raises(ValueError):
        decode(json.dumps(data).encode())


def test_missing_duplicate_and_excess(sample):
    raw = sample[1]["input.json"]
    doc = json.loads(raw)
    del doc["settings"]["layout"]["gap"]
    for data in (json.dumps(doc).encode(), b'{"case":2,'+raw[1:], b" "*MAX_INPUT+b"1", b"\xff", b"[]"):
        with pytest.raises(ValueError):
            decode(data)


def test_modified_and_repacked_files(sample):
    _, files, data = sample
    altered = BytesIO()
    with ZipFile(altered, "w") as z:
        for name, content in files.items():
            z.writestr(name, b"override" if name == "bearings.csv" else content)
    for raw in (b"", data[:-15], data+b"tail", b"a"*(MAX_BUNDLE+1), altered.getvalue(),
                data.replace(b"beam.vtk", b"beam.exe"), data.replace(b"input.json", b"other.json")):
        with pytest.raises(ValueError):
            restore(raw)


@pytest.mark.parametrize("request_text,want", [
    ("为什么不选6004", "L10h 不足"), ("哪个组合最伤轴", "组合 2 贡献"),
    ("为什么不选28mm", "位移超限"), ("比较28和30mm", "低应力端外推"),
    ("轴承选型", "不能直接当作系统寿命"), ("装配有干涉吗", "未核公差"),
    ("支承刚度有什么影响", "刚性支点"), ("优化建议", "材料长寿命"), ("能生产吗", "初筛")])
def test_answer(sample, request_text, want):
    p = sample[0]
    assert want in answer(p, p.preferred, request_text)
    assert answer(p, p.preferred, "目标寿命改为18000小时") is None


@pytest.mark.parametrize("request_text,group,field,value", [
    ("目标寿命改为18000小时", "duty", "hours", 18000), ("运行占比80%、15%、5%", "duty", "shares", (80,15,5)),
    ("轴承外径上限改为50mm", "fit", "max_od", 50), ("轮毂外径改为58mm", "layout", "hub_od", 58),
    ("左支承刚度120000 N/mm", "boundary", "left", 120000), ("弯曲缺口系数1.6", "curve", "bending", 1.6)])
def test_modify(sample, request_text, group, field, value):
    cfg = sample[0].settings
    expected = replace(cfg, **{group: replace(getattr(cfg, group), **{field:value})})
    assert modify(cfg, request_text) == expected
    assert modify(cfg, request_text+"并把材料改为钢") is None


def test_sensitivity_holds_original_bearings(sample):
    from rotor_sensitivity import preview, sweep, describe
    p, row = sample[0], sample[0].preferred
    alt = preview(p, 2, 40)
    assert alt.settings.duty.shares == (52.5,40,7.5)
    assert p.settings.duty.shares == (70,20,10)
    assert alt.preferred.supports[1].chosen.bearing.code == "6204"
    forecast = answer(p, row, "如果组合2的占比改为40%会怎样？")
    assert forecast == describe(p, row, alt) and "11482" in forecast and "L10h 不足" in forecast
    points = sweep(p, row, 2)
    assert len(points) == 99 and max(pt.percent for pt in points if pt.passed) == 36
    assert points[39].damage == pytest.approx(alt.preferred.fatigue.worst.damage)
    assert points[39].right == pytest.approx(12000/11482.47, rel=1e-6)
    with pytest.raises(ValueError):
        sweep(p, p.select(28), 1)


def test_redistribute_precision(sample):
    from rotor_sensitivity import redistribute
    from rotor_life import Schedule
    from math import fsum
    duty = Schedule(2200, (30,20,20,20,10))
    assert redistribute(duty, 4, 20) is duty
    shares = redistribute(duty, 5, 3).shares
    assert shares == (32.333333,21.555556,21.555556,21.555555,3)
    assert fsum(shares) == 100
    for case, value in ((0,10), (6,1), (1,0), (1,100), (1,99.999999), (1,1.00000001), (True,10)):
        with pytest.raises(ValueError):
            redistribute(duty, case, value)
    with pytest.raises(ValueError):
        redistribute(Schedule(800,(100,)), 1, 50)


def test_no_selection(sample):
    p = sample[0]
    other = assess(p.plan.spec, replace(p.settings, fit=Fit(30)))
    assert other.preferred is None
    text = "".join(explain(other).paragraphs)
    assert "没有联合入围项" in text and "最小外径" in text
    with pytest.raises(ValueError):
        modify(p.settings, "运行占比20、10、5")


def test_cli_restore_and_migration(tmp_path, capsys):
    path = tmp_path/"联算.zip"
    base = Path(__file__).resolve().parents[1]/"docs"/"gear-kit.zip"
    assert main([]) == 0 and "仅预览" in capsys.readouterr().out
    assert main(["--zip", str(path)]) == 2 and not path.exists()
    assert main(["--shaft", str(base), "--confirm", "--zip", str(path)]) == 0
    assert "复算一致" in capsys.readouterr().out
    old = path.read_bytes()
    p, d, case = restore(old)
    assert (d, case) == (30, 2)
    assert main(["--confirm", "--zip", str(path)]) == 2 and old == path.read_bytes()
    assert main(["--previous", str(path), "--confirm", "--edit", "目标寿命改为18000小时",
                 "--ask", "为什么不选6004"]) == 0
    assert "B 端初选 6204" in capsys.readouterr().out
    cfg = tmp_path/"input.json"
    cfg.write_bytes(encode(p.plan.spec, p.settings, 28, 1))
    assert main(["--previous", str(cfg), "--confirm"]) == 0
    assert "查看组合 1，Ø28" in capsys.readouterr().out


@pytest.mark.parametrize("args", [("--view","31"), ("--case","0"), ("--hours","0"), ("--shares","60,40"),
                                  ("--shares","100,0,0"), ("--ask","未知"), ("--comparison","t.csv"),
                                  ("--vtk","t.vtk"), ("--zip","t.txt"), ("--step","t.obj")])
def test_cli_bad_input(args):
    assert main(["--confirm", *args]) == 2
