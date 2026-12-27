"""验证 Windows 启动入口和离线安装前的体验。"""
import os
from pathlib import Path
import subprocess
import sys

import pytest

import launcher
from report_check import verify_bundle
from verify_local import copy_sources


@pytest.mark.parametrize("actual,expected", [("1.0", 0), ("2.0", 1), (None, 1)])
def test_doctor_reports_difference(tmp_path, monkeypatch, capsys, actual, expected):
    (tmp_path / launcher.LOCK).write_text("# pinned\nexample==1.0\n", encoding="utf-8")
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher.sysconfig, "get_platform", lambda: "win-amd64")
    monkeypatch.setattr(sys, "version_info", (3, 12))

    def version(name):
        assert name == "example"
        if actual is None:
            raise launcher.metadata.PackageNotFoundError(name)
        return actual

    monkeypatch.setattr(launcher.metadata, "version", version)
    assert launcher.doctor() == expected
    out = capsys.readouterr().out
    assert ("example" in out) == bool(expected)
    assert ("未安装" in out) == (actual is None)


@pytest.mark.parametrize("text", [None, "", "# no packages\n", "example>=1", "example====1.0"])
def test_doctor_needs_valid_pins(tmp_path, monkeypatch, capsys, text):
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    if text is not None:
        (tmp_path / launcher.LOCK).write_text(text, encoding="utf-8")
    assert launcher.doctor() == 2
    assert launcher.LOCK in capsys.readouterr().err


@pytest.mark.parametrize("options", [[], ["web", "--port", "8765"]])
def test_web_stays_local(monkeypatch, options):
    monkeypatch.setattr(sys, "argv", ["launcher.py", *options])
    monkeypatch.setattr(launcher.metadata, "version", lambda _: "1")
    monkeypatch.chdir(launcher.ROOT)
    calls = []
    monkeypatch.setattr(launcher.runpy, "run_module", lambda name, run_name: calls.append((name, run_name)))
    assert launcher.main() == 0
    assert calls == [("streamlit", "__main__")]
    assert sys.argv[:3] == ["streamlit", "run", "app.py"]
    assert "--server.address=127.0.0.1" in sys.argv
    assert "--browser.gatherUsageStats=false" in sys.argv
    assert "--server.port=" + ("8765" if options else "8501") in sys.argv


@pytest.mark.parametrize("options", [["web", "--port", "0"], ["web", "--port", "65536"],
                                     ["web", "--server.address", "0.0.0.0"], ["core", "--browser"]])
def test_reject_extra_or_invalid_options(monkeypatch, options):
    monkeypatch.chdir(launcher.ROOT)
    monkeypatch.setattr(sys, "argv", ["launcher.py", *options])
    with pytest.raises(SystemExit, match="2"):
        launcher.main()


@pytest.mark.skipif(os.name != "nt", reason="Windows 批处理入口")
def test_batch_outside_project_without_packages(tmp_path):
    project = tmp_path / "中文 路径 (test)!"
    copy_sources(project)

    def run(*args):
        # /s /c 消耗最外层引号，保留路径、文件名和中文需求各自的引号。
        command = subprocess.list2cmdline([str(project / "run.cmd"), *args])
        return subprocess.run(f'cmd.exe /d /s /c "{command}"',
                              cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=15)

    missing = run("demo")
    assert missing.returncode == 2 and "Missing .venv" in missing.stderr
    subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", ".venv"],
                   cwd=project, timeout=25, check=True)
    web = run("web")
    assert web.returncode == 2 and "缺少 streamlit" in web.stderr
    demo = run("demo", "--review", "--confirm", "--zip", "我的 算例.zip", "--view", "40")
    assert demo.returncode == 0 and "选择 30 mm" in demo.stdout, demo.stderr
    _, _, selected, best, _ = verify_bundle((project / "我的 算例.zip").read_bytes())
    assert (selected.height_mm, best.height_mm) == (40, 30)
    conflict = run("demo", "--review", "长 60 cm，也就是 60 mm。", "--confirm")
    assert conflict.returncode == 2 and "数值冲突" in conflict.stdout
