"""Windows 启动入口，命令行示例和环境检查仅用标准库。"""
import argparse
from importlib import metadata
import os
from pathlib import Path
import runpy
import sys
import sysconfig


ROOT = Path(__file__).resolve().parent
LOCK = "requirements-win312.lock"


def doctor():
    platform = sysconfig.get_platform()
    print(f"Python {sys.version.split()[0]} · {platform} · {sys.executable}")
    print(f"对照 {LOCK}（Windows x64 / Python 3.12 开发环境）")
    problems = 0
    if platform != "win-amd64" or sys.version_info[:2] != (3, 12):
        print("当前平台或 Python 版本与参考环境不同。")
        problems += 1
    try:
        pins = (ROOT / LOCK).read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        print(f"无法读取版本清单 {LOCK}，请核对源码是否完整。", file=sys.stderr)
        return 2
    checked = 0
    for line in pins:
        if not line.strip() or line.startswith("#"):
            continue
        name, _, expected = line.strip().partition("==")
        if not name or not expected or "==" in expected:
            print(f"{LOCK} 中应逐行填写 包名==版本。", file=sys.stderr)
            return 2
        checked += 1
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = "未安装"
        if actual != expected:
            print(f"{name} 需要 {expected}，当前 {actual}")
            problems += 1
    if not checked:
        print(f"{LOCK} 为空，无法核对开发环境。", file=sys.stderr)
        return 2
    print(f"核对 {checked} 个包，发现 {problems} 处环境差异。")
    return int(bool(problems))


def main():
    parser = argparse.ArgumentParser(
        prog="run.cmd", description="默认启动本机网页",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""web [--port 8501]   启动网页，只监听 127.0.0.1
demo [--review]     运行命令行示例，更多选项见 demo --help
shaft               离线预览传动轴，更多选项见 shaft --help
rotor               轴系联算、三维有限元与装配导出，详见 rotor --help
doctor              对照完整开发环境的包版本
test                全部 pytest，限时 300 秒
core                排除网页和图形测试，限时 300 秒
verify [--clean]    分阶段复测，更多选项见 verify --help""",
    )
    parser.add_argument("command", nargs="?", default="web",
                        choices=("web", "demo", "shaft", "rotor", "doctor", "test", "core", "verify"))
    parser.add_argument("options", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.command == "shaft":
        import shaft_cli
        return shaft_cli.main(args.options)
    if args.command == "rotor":
        import rotor_cli
        return rotor_cli.main(args.options)
    if args.command == "doctor":
        if args.options:
            parser.error("doctor 不接受额外参数")
        return doctor()
    if args.command == "demo":
        import demo
        sys.argv = ["demo.py", *args.options]
        return demo.main()
    if args.command == "web":
        web = argparse.ArgumentParser(prog="run.cmd web")
        web.add_argument("--port", type=int, default=8501)
        port = web.parse_args(args.options).port
        if not 1 <= port <= 65535:
            web.error("端口范围为 1 至 65535")
        for package in ("streamlit", "plotly"):
            try:
                metadata.version(package)
            except metadata.PackageNotFoundError:
                print(f"缺少 {package}。请按 README.md 安装网页依赖，或运行 run.cmd demo。", file=sys.stderr)
                return 2
        print(f"请在浏览器打开 http://127.0.0.1:{port} ，按 Ctrl+C 停止。", flush=True)
        sys.argv = ["streamlit", "run", "app.py", "--server.address=127.0.0.1",
                    f"--server.port={port}", "--server.headless=true",
                    "--browser.gatherUsageStats=false", "--server.fileWatcherType=none"]
        runpy.run_module("streamlit", run_name="__main__")
        return 0
    import verify_local
    if args.command != "verify" and args.options:
        parser.error("test 和 core 不接受额外参数。更多选项见 run.cmd verify --help")
    sys.argv = ["verify_local.py", *(args.options if args.command == "verify" else ["--" + args.command])]
    return verify_local.main()


if __name__ == "__main__":
    raise SystemExit(main())
