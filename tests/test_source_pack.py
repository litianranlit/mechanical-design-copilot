"""源码副本要能重现教程、样例与测试，不携带本机工作文件。"""
import csv
import doctest
from io import BytesIO
import re
import sys
from zipfile import ZipFile

import pytest

import source_pack
from source_pack import ROOT, SOURCES


def test_source_archive_is_complete_and_repeatable(tmp_path, monkeypatch):
    # 保存同一份输入再比较，开发期间编辑原文档不应干扰两轮打包。
    source_pack.copy_sources(tmp_path)
    monkeypatch.setattr(source_pack, "ROOT", tmp_path)
    data = source_pack.source_zip()
    assert source_pack.source_zip() == data
    with ZipFile(BytesIO(data)) as archive:
        assert archive.namelist() == sorted(set(SOURCES))
        assert archive.testzip() is None
        for name in archive.namelist():
            path = ROOT / name
            assert path.resolve().is_relative_to(ROOT)
            assert archive.read(name) == (tmp_path / name).read_bytes()
            assert path.parent in {ROOT, ROOT / ".streamlit", ROOT / "docs", ROOT / "tests"}
            assert path.name not in {"PROGRESS.md", ".env", "secrets.toml"}
    tests = {file.relative_to(ROOT).as_posix() for file in (ROOT / "tests").glob("test_*.py")}
    assert tests == {name for name in SOURCES if name.startswith("tests/")}


@pytest.mark.parametrize("name", ["README.md", "README.en.md", "docs/windows.md", "docs/learn.md", "docs/rotor.md", "docs/dynamics.md",
                                  "docs/local-model.md", "docs/planner.md", "docs/portfolio.md", "docs/advanced.md","docs/machine.md",
                                  "docs/load-cases.md","docs/shaft.md","docs/beam-guide.md","docs/validation.md"])
def test_local_markdown_links_are_in_source_archive(name):
    document = ROOT / name
    links = re.findall(r"\]\(([^)]+)\)", document.read_text(encoding="utf-8"))
    assert links
    for link in links:
        if link.startswith(("https://", "http://", "#")):
            continue
        target = (document.parent / link.split("#")[0]).resolve()
        assert target.relative_to(ROOT).as_posix() in SOURCES, link


def test_offline_shaft_example_matches_published_scan():
    docs = ROOT / "docs"
    page = (docs / "shaft-case.html").read_text(encoding="utf-8")
    source = (docs / "rotor-review.csv").read_text(encoding="utf-8-sig")
    payload = page.split('<script type="text/csv" id="results">',1)[1].split("</script>",1)[0]
    assert payload.strip()==source.strip()
    assert (docs / "shaft-layout.svg").read_text(encoding="utf-8").strip() in page
    assert (docs / "shaft-case.pdf").read_bytes().startswith(b"%PDF-")
    # The replay's fixed bar scale, model labels and controls describe this specific scan.
    rows = list(csv.reader(source.splitlines()))[1:]
    assert len(rows)==60
    assert all(float(r[5])==.15 and max(float(r[3]),float(r[4]))<.17 for r in rows)
    for diameter in ("28.4","28.5","28.6","28.7","28.8"):
        for n in "123":
            group = [r for r in rows if r[0]==diameter and r[2]==n]
            assert [r[1] for r in group]==["毛坯中","毛坯细","装配轴标准","装配轴加密"]
            assert len({r[3] for r in group})==1


def test_walkthrough(monkeypatch):
    monkeypatch.chdir(ROOT)
    result = doctest.testfile(str(ROOT / "docs/learn.md"), module_relative=False, encoding="utf-8")
    assert result.attempted >= 34 and result.failed == 0


def test_only_explicit_sources_and_no_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(source_pack, "ROOT", tmp_path)
    monkeypatch.setattr(source_pack, "SOURCES", ("example.py",))
    (tmp_path / "example.py").write_bytes(b"print(1)")
    (tmp_path / "unlisted.py").write_bytes(b"print(2)")
    monkeypatch.setattr(sys, "argv", ["source_pack.py"])
    source_pack.main()
    output = tmp_path / "copilot-source.zip"
    with ZipFile(output) as archive:
        assert archive.namelist() == ["example.py"]
    before = output.read_bytes()
    (tmp_path / "example.py").write_bytes(b"print(3)")
    with pytest.raises(SystemExit, match="2"):
        source_pack.main()
    assert output.read_bytes() == before


@pytest.mark.parametrize("bad", ["../outside.zip", "file.txt", "sub/archive.zip", "foo:bar.zip"])
def test_reject_bad_filename(monkeypatch, bad):
    monkeypatch.setattr(sys, "argv", ["source_pack.py", bad])
    with pytest.raises(SystemExit, match="2"):
        source_pack.main()


def test_fail_on_missing_source(tmp_path, monkeypatch):
    monkeypatch.setattr(source_pack, "ROOT", tmp_path)
    monkeypatch.setattr(source_pack, "SOURCES", ("missing.py",))
    with pytest.raises(ValueError, match="missing.py"):
        source_pack.source_zip()
