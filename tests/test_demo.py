"""从实际命令行调用，核对输入、退出状态和中文结论。"""
from pathlib import Path
import subprocess
import sys

import pytest


def run_demo(*args):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-S", str(Path(__file__).resolve().parents[1] / "demo.py"), *args],
        capture_output=True, encoding="utf-8", timeout=10
    )


UPDATE = "把上一组的挠度上限改为 0.2 mm。"
SAMPLE = Path(__file__).resolve().parents[1] / "docs" / "beam40.zip"


def test_nearest_cli(tmp_path):
    from bundle import unpack
    from report_check import verify_bundle

    text = SAMPLE.with_name("model-prompt.txt").read_text(encoding="utf-8").strip()
    args = ["--review", text, "--suggest"]
    preview = run_demo(*args)
    assert "近邻建议" in preview.stdout and "尚未计算" in preview.stdout
    assert run_demo("--suggest").returncode == 2
    assert run_demo(*args, "--model-request").returncode == 2
    output = tmp_path / "建议.zip"
    assert run_demo(*args, "--confirm", "--zip", output).returncode == 0
    assert verify_bundle(output.read_bytes())[3].height_mm == 30
    assert "近邻建议（参考「夹具到尖端的距离」）" in unpack(output.read_bytes())[0]


def test_previous_review_and_confirm(tmp_path):
    from bundle import unpack
    from intake import LIMIT
    from report_check import restore, verify_bundle

    args = ["--previous", SAMPLE, "--review", UPDATE]
    preview = run_demo(*args)
    assert preview.returncode == 0 and "从 0.5 mm 改为 0.2 mm" in preview.stdout
    assert preview.stdout.count("上一组 · 已复算 ZIP") == 6
    assert "尚未计算" in preview.stdout and "选择 40 mm" not in preview.stdout
    target = tmp_path / "新算例.zip"
    assert run_demo(*args, "--zip", target).returncode == 2 and not target.exists()
    run = run_demo(*args, "--confirm", "--zip", target, "--view", "20")
    assert run.returncode == 0 and "选择 40 mm" in run.stdout
    data = target.read_bytes()
    inputs, _, selected, best, _ = verify_bundle(data)
    assert inputs.max_deflection_mm == .2 and selected.height_mm == 20 and best.height_mm == 40
    _, _, sources = restore(unpack(data)[0])
    assert sources[LIMIT].startswith("原文") and list(sources.values()).count("上一组 · 已复算 ZIP") == 6


def test_previous_preserves_custom_inputs_even_after_no_solution(tmp_path):
    from demo import PROMPT
    from report_check import verify_bundle

    text = (PROMPT.replace("60 cm", "550 mm").replace("20 mm", "19 mm")
            .replace("20、30 或 40", "23、31 或 42").replace("50 N", "48 N")
            .replace("200 GPa", "210 GPa").replace("7850", "7900").replace("0.5 mm", "0.01 mm"))
    old, new = tmp_path / "无解 算例.zip", tmp_path / "重算.zip"
    first = run_demo("--review", text, "--confirm", "--zip", old)
    assert first.returncode == 0 and "无符合条件" in first.stdout
    data = old.read_bytes()
    second = run_demo("--previous", old, "--review", UPDATE, "--confirm", "--zip", new)
    assert second.returncode == 0 and old.read_bytes() == data
    before = verify_bundle(data)[0]
    after, _, selected, best, _ = verify_bundle(new.read_bytes())
    assert after.values() == {**before.values(), "max_deflection_mm": .2}
    assert selected == best and best.height_mm == 42


@pytest.mark.parametrize("args", [
    [], ["--limit", "0.2"], ["--review"], ["--review", "上一组宽度改为20mm"],
    ["--review", UPDATE, "--model-request"], ["--review", UPDATE, "--model-reply"],
])
def test_previous_requires_only_limit_update(args):
    run = run_demo("--previous", SAMPLE, *args)
    assert run.returncode == 2 and "上一组" in run.stderr and "Traceback" not in run.stderr


@pytest.mark.parametrize("bad", [None, b"broken", b"x" * (1024 * 1024 + 1)], ids=["missing", "broken", "large"])
def test_previous_never_falls_back_to_default(tmp_path, bad):
    old, new = tmp_path / "旧.zip", tmp_path / "新.zip"
    if bad is not None:
        old.write_bytes(bad)
    run = run_demo("--previous", old, "--review", UPDATE, "--confirm", "--zip", new)
    assert run.returncode == 2 and "复算失败" in run.stderr and not new.exists()


@pytest.mark.parametrize("args,view,winner", [
    (["--review", "--confirm", "--view", "４０"], 40, 30),
    (["--limit", ".1"], 20, None),
    (["--limit", ".2", "--view", "30"], 30, 40),
])
def test_cli_zip_replay(tmp_path, args, view, winner):
    from report_check import verify_bundle

    path = tmp_path / "可恢复算例.zip"
    run = run_demo(*args, "--zip", path)
    assert run.returncode == 0 and "ZIP 下载包" in run.stdout
    raw = path.read_bytes()
    inputs, index, selected, best, _ = verify_bundle(raw)
    assert inputs.heights_mm[index] == selected.height_mm == view
    assert (best.height_mm if best else None) == winner
    assert run_demo("--zip", path).returncode == 2
    assert raw == path.read_bytes()


@pytest.mark.parametrize("args,suffix", [
    (["--review"], ".zip"), (["--view", "31"], ".zip"), ([], ".html"),
    (["--review", "简支梁", "--confirm"], ".zip"),
])
def test_cli_zip_rejects_invalid_export(tmp_path, args, suffix):
    target = tmp_path / ("拒绝写入" + suffix)
    assert run_demo(*args, "--zip", target).returncode == 2
    assert not target.exists()


@pytest.mark.parametrize("limit,answer", [
    ("0.5", "选择 30 mm"),
    ("0.4", "选择 30 mm"),
    ("0.2", "选择 40 mm"),
    ("0.1", "无符合条件的方案"),
])
def test_command(limit, answer):
    result = run_demo("--limit", limit)
    assert result.returncode == 0, result.stderr
    assert answer in result.stdout
    assert result.stdout.count("是") + result.stdout.count("否") == 3


@pytest.mark.parametrize("limit", ["nan", "inf", "-1", "0", "abc"])
def test_invalid_limit(limit):
    result = run_demo("--limit", limit)
    assert result.returncode == 2
    assert "--limit" in result.stderr
    assert not result.stdout


def test_offline_review():
    result = run_demo("--review")
    assert result.returncode == 0 and "尚未计算" in result.stdout
    assert "600.0" in result.stdout and "200 GPa" in result.stdout
    assert "选择 30 mm" not in result.stdout
    result = run_demo("--review", "--confirm")
    assert result.returncode == 0 and "选择 30 mm" in result.stdout


@pytest.mark.parametrize("text,expected", [
    ("我想做个能扛 5 公斤的支架。", "悬挂质量"),
    ("长 60 cm，也就是 60 mm。", "冲突"),
    ("两端简支，中间加载。", "不支持"),
    ("把上一组的挠度上限改为 0.2 mm。", "没有已确认"),
])
def test_confirm_cannot_bypass_questions(text, expected):
    result = run_demo("--review", text, "--confirm")
    assert result.returncode == 2 and expected in result.stdout
    assert "高度(mm)" not in result.stdout


def test_no_implicit_override():
    assert run_demo("--confirm").returncode == 2
    assert run_demo("--review", "--limit", "0.1").returncode == 2


@pytest.mark.parametrize("phrase,reason", [
    ("固定端在右边", "支承方式"), ("沿水平方向施力", "方向"),
    ("宽度20mm，另加扭矩", "载荷类型"), ("高度20、30、40mm以上", "范围"),
    ("选下挠最小的", "选择目标"), ("必须通过强度验算", "附加约束"),
])
def test_contradictory_prompt_cannot_be_confirmed(phrase, reason):
    from demo import PROMPT
    result = run_demo("--review", PROMPT + phrase, "--confirm")
    assert result.returncode == 2 and reason in result.stdout
    assert "高度(mm)" not in result.stdout


@pytest.mark.parametrize("args,height", [
    (["--limit","0.2"],40), (["--review","--confirm"],30),
])
def test_cli_step(tmp_path, args, height):
    from step_check import check_step

    path = tmp_path / "推荐梁.STP"
    run = run_demo(*args, "--step", path)
    assert run.returncode == 0 and "已导出推荐项" in run.stdout
    data = path.read_text(encoding="ascii")
    assert check_step(data,600,20,height) == 12000 * height
    duplicate = run_demo("--step",path)
    assert duplicate.returncode == 2 and "已存在" in duplicate.stderr
    assert path.read_text(encoding="ascii") == data


@pytest.mark.parametrize("args,name", [
    (["--review"],"beam.step"),
    (["--review","两端简支，中间加载。","--confirm"],"beam.step"),
    (["--limit","0.1"],"beam.step"),
    ([],"beam.py"),
])
def test_cli_step_refusal(tmp_path,args,name):
    path = tmp_path / name
    run = run_demo(*args, "--step",path)
    assert run.returncode == 2 and not path.exists()


@pytest.mark.parametrize("args,expected", [
    ([], ["当前查看高度 30 mm", "推荐 / 查看"]),
    (["--limit", ".1"], ["当前查看高度 20 mm", "无符合条件的方案"]),
    (["--limit", ".1", "--view", "40"], ["当前查看高度 40 mm", "无符合条件的方案"]),
    (["--review", "--confirm", "--view", "40"], ["最轻方案为 30.0 mm", "当前查看高度 40.0 mm", "原文 · 60 cm"]),
])
def test_cli_report(tmp_path, args, expected):
    output = tmp_path / "离线计算书.html"
    run = run_demo(*args, "--html", output)
    assert run.returncode == 0, run.stderr
    html = output.read_text(encoding="utf-8")
    assert all(t in html for t in expected)
    assert run_demo("--html", output).returncode == 2
    assert output.read_text(encoding="utf-8") == html


@pytest.mark.parametrize("args", [
    ["--review"], ["--view", "nan"], ["--view", "30.00000000001"],
    ["--review", "两端简支", "--confirm"],
])
def test_cli_reject_invalid_report(tmp_path, args):
    output = tmp_path / "invalid.html"
    assert run_demo(*args, "--html", output).returncode == 2
    assert not output.exists()


def test_cli_preserves_close_values():
    from demo import PROMPT
    run = run_demo("--review", PROMPT.replace("50 N", "50.00000000001 N").replace("0.5 mm", "0.4 mm"), "--confirm")
    assert run.returncode == 0
    assert "选择 40 mm" in run.stdout
    assert "0.400000000000" in run.stdout


@pytest.mark.parametrize("arg,value", [
    ("--limit", "0.399999999999999999"), ("--view", "30.0000000000000001"),
])
def test_cli_does_not_merge_different_decimals(tmp_path, arg, value):
    path = tmp_path / "decimal.html"
    run = run_demo("--html", path, arg, value)
    assert run.returncode == 2 and "精度" in run.stderr and not path.exists()


def test_confirmed_decimal_equality_and_near_miss(tmp_path):
    from demo import PROMPT

    prompt = PROMPT.replace("50 N", "4.9 N").replace("0.5 mm", "0.0392 mm")
    equal = run_demo("--review", prompt, "--confirm")
    assert equal.returncode == 0 and "选择 30 mm" in equal.stdout
    prompt = PROMPT.replace("20、30 或 40", "17").replace("0.5 mm", "2.1982495420313453 mm")
    path = tmp_path / "boundary.step"
    miss = run_demo("--review", prompt, "--confirm", "--step", path)
    assert miss.returncode == 2 and not path.exists()
    assert "无符合条件" in miss.stdout and "高于上限约 1.1013637e-16 mm" in miss.stdout
