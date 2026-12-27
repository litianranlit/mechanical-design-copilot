"""本机复现用的源码清单。复制测试和创建 ZIP 共用此清单。"""
import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
SOURCES = (
    ".gitattributes", ".gitignore", ".streamlit/config.toml", "README.md", "README.en.md",
    "app.py", "beam.py", "browser_check.py", "bundle.py", "camera_memory.py", "demo.py", "intake.py",
    "local_tags.py", "mechanics_check.py", "numeric_audit.py", "report.py", "report_check.py", "semantic.py",
    "solid.py", "step_check.py", "views.py", "verify_local.py", "source_pack.py", "launcher.py",
    "run.cmd", "pytest.ini", "requirements.txt", "requirements-dev.txt", "requirements-win312.lock",
    "docs/model-prompt.txt", "docs/model-reply.json", "docs/learn.md", "docs/windows.md",
    "docs/beam40.zip", "docs/comparison40.html", "docs/curve40.csv", "docs/beam40.step",
    "docs/no-solution.html", "docs/boundary17.html", "docs/beam30.step",
    "docs/comparison.png", "docs/demo.webm", "docs/mobile-model.png", "docs/overlay.png",
    "docs/report-article.png", "docs/report-main.png",
    "tests/test_adversarial.py", "tests/test_beam.py", "tests/test_bundle.py", "tests/test_demo.py",
    "tests/test_geometry.py", "tests/test_intake.py", "tests/test_launcher.py", "tests/test_mechanics.py",
    "tests/test_report.py", "tests/test_report_check.py", "tests/test_semantic.py", "tests/test_solid.py",
    "tests/test_source_pack.py", "tests/test_verify_local.py", "tests/test_web.py",
)


def source_files():
    # 不递归扫描目录，不纳入环境、工作日志、临时输出或未列出的配置。
    for name in sorted(SOURCES):
        path = ROOT / name
        if path.resolve() != path or path.is_symlink() or not path.is_file():
            raise ValueError(f"复现文件缺失或为链接，停止复制。{name}")
        yield name, path.read_bytes()


def copy_sources(destination):
    for name, data in source_files():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(data)


def source_zip():
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, data in source_files():
            # 固定时间、顺序和创建平台，保留每个文件的原始字节。
            info = ZipInfo(name)
            info.create_system = 0
            archive.writestr(info, data)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description="生成本地源码 ZIP，不包含虚拟环境和安装包")
    parser.add_argument("filename", nargs="?", default="copilot-source.zip")
    name = parser.parse_args().filename
    if Path(name).name != name or ":" in name or not name.lower().endswith(".zip"):
        parser.error("请指定当前目录下的 ZIP 文件名")
    try:
        data = source_zip()
        with (ROOT / name).open("xb") as file:
            file.write(data)
    except FileExistsError:
        parser.error("文件已存在，请另选文件名")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"已写入 {name}，共 {len(SOURCES)} 个文件。")
    print("SHA256", sha256(data).hexdigest())


if __name__ == "__main__":
    main()
