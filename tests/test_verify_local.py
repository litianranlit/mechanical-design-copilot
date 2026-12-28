import subprocess
import sys
from pathlib import Path

import pytest

import verify_local


@pytest.mark.parametrize("failure,reason", [
    (subprocess.TimeoutExpired(["pytest"], 300), "超时"),
    (subprocess.CalledProcessError(2, ["pytest"]), "退出码 2"),
])
def test_verifier_cleans_up_on_failure(tmp_path, monkeypatch, capsys, failure, reason):
    calls = []

    def fail(command, *, cwd, timeout, check, env):
        calls.append(command)
        assert command[0] == sys.executable and "pytest" in command
        assert timeout == 300 and check and cwd.parent == tmp_path
        raise failure

    monkeypatch.setattr(verify_local, "ROOT", tmp_path)
    monkeypatch.setattr(verify_local, "copy_sources", lambda _: None)
    monkeypatch.setattr(subprocess, "run", fail)
    monkeypatch.setattr(sys, "argv", ["verify_local.py", "--clean", "--browser"])
    assert verify_local.main() == 1
    assert len(calls) == 1 and reason in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode", ["--test", "--core"])
def test_isolate_pytest_and_limit_scope(tmp_path, monkeypatch, mode):
    calls = []
    monkeypatch.setenv("PYTEST_ADDOPTS", "--collect-only")
    monkeypatch.setenv("PYTEST_PLUGINS", "unrelated_plugin")
    monkeypatch.setenv("PYTHONPATH", "unrelated_path")

    def run(command, *, cwd, timeout, check, env):
        calls.append(command)
        assert timeout == 300 and check and cwd == tmp_path
        assert not {"PYTHONPATH", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"}.intersection(env)
        assert env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] == "1"
        assert "pytest.ini" in command and "--confcutdir=." in command
        assert Path(command[command.index("--basetemp") + 1]).parent.parent == cwd
        assert ("--ignore=tests/test_web.py" in command) == (mode == "--core")
        assert ("--ignore=tests/test_geometry.py" in command) == (mode == "--core")

    monkeypatch.setattr(verify_local, "ROOT", tmp_path)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(sys, "argv", ["verify_local.py", mode])
    assert verify_local.main() == 0
    assert len(calls) == 1 and not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode", ["--fresh", "--test", "--core"])
def test_incompatible_browser_option(mode, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["verify_local.py", mode, "--browser"])
    with pytest.raises(SystemExit, match="2"):
        verify_local.main()


def test_wheels_must_exist(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["verify_local.py", "--wheelhouse", str(tmp_path)])
    with pytest.raises(SystemExit, match="2"):
        verify_local.main()
    assert ".whl" in capsys.readouterr().err


@pytest.mark.parametrize("wheels", [False, True])
def test_new_interpreter_used_for_every_stage(tmp_path, monkeypatch, wheels):
    calls = []
    (tmp_path / "sample.whl").touch()

    def run(command, *, cwd, timeout, check, env):
        assert cwd.parent == tmp_path and check
        if "pytest" in command:
            assert timeout == 300
        else:
            assert 0 < timeout <= 180
        calls.append(command)
        if "venv" in command:
            assert "--without-pip" in command
        elif "pip" in command:
            assert wheels and command[0] == sys.executable
            assert env["PIP_CONFIG_FILE"] == verify_local.os.devnull
            assert Path(command[command.index("--python") + 1]).parents[1] == cwd / ".venv"
            if "install" in command:
                assert {"--no-index", "--only-binary=:all:", "--no-cache-dir",
                        "requirements-win312.lock", "requirements-dev.txt"}.issubset(command)
        else:
            assert Path(command[0]).parents[1] == cwd / ".venv"

    monkeypatch.setattr(verify_local, "ROOT", tmp_path)
    monkeypatch.setattr(verify_local, "copy_sources", lambda _: None)
    monkeypatch.setattr(subprocess, "run", run)
    options = ["--wheelhouse", str(tmp_path), "--browser", "--mixed"] if wheels else ["--fresh"]
    monkeypatch.setattr(sys, "argv", ["verify_local.py", *options])
    assert verify_local.main() == 0
    assert "venv" in calls[0] and "--confirm" in calls[1] and "report_check.py" in calls[2]
    assert any("portfolio_report.py" in c and "docs/joint693.html" in c for c in calls)
    assert any("portfolio_audit.py" in c and "--full" in c for c in calls)
    assert "docs/beam30.step" in calls[-1]
    for arg in ("install", "check", "doctor", "pytest", "browser_check.py", "--mixed"):
        assert any(arg in c for c in calls) == wheels
    assert list(tmp_path.iterdir()) == [tmp_path / "sample.whl"]
