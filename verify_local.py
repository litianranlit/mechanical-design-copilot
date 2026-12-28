"""在当前解释器下做离线验证。可只复制项目源码和测试到临时目录后运行。"""
import argparse
from functools import partial
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from source_pack import copy_sources


ROOT = Path(__file__).resolve().parent


def check(folder, title, timeout, *args, python=sys.executable):
    print(f"\n{title}（限时 {timeout} 秒）", flush=True)
    start = monotonic()
    try:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTEST_", "PYTHON"))}
        env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONUTF8="1", PYTHONNOUSERSITE="1",
                   PIP_CONFIG_FILE=os.devnull)
        subprocess.run([python, "-E", "-s", "-X", "utf8", *args], cwd=folder,
                       timeout=timeout, check=True, env=env)
    except subprocess.TimeoutExpired as exc:
        hint = "网页测试需要本机回环连接，可用 run.cmd core 单测非网页部分。" if title == "自动化测试" else ""
        raise RuntimeError(f"{title}超时。{hint}") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"{title}失败，退出码 {exc.returncode}") from exc
    print(f"{title}通过，用时 {monotonic() - start:.2f} 秒", flush=True)


def fresh_environment(folder, wheels):
    check(folder, "创建空虚拟环境", 45, "-m", "venv", "--without-pip", ".venv")
    python = folder / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run = partial(check, folder, python=python)
    run("空环境确认原题并导出", 15, "launcher.py", "demo", "--review", "--confirm",
        "--zip", "核对 40.zip", "--view", "40")
    run("空环境独立复算", 15, "report_check.py", "核对 40.zip", "--details")
    run("空环境沿用算例并修改上限", 15, "launcher.py", "demo", "--previous", "核对 40.zip",
        "--review", "把上一组的挠度上限改为 0.2 mm。", "--confirm", "--zip", "收紧上限.zip")
    run("空环境复算更新后的算例", 15, "report_check.py", "收紧上限.zip")
    run("空环境复算联合选型单", 20, "-S", "portfolio_report.py", "docs/joint693.html")
    run("空环境复算三工况选型单", 20, "-S", "portfolio_report.py", "docs/cases231.html")
    run("空环境复算组合、传动轴和平键示例", 20, "-S", "design_examples.py")
    run("空环境复算传动轴核算单", 20, "-S", "shaft_report.py", "docs/drive32.html")
    run("空环境逐项梁单元复核", 20, "-S", "shaft_elements.py", "docs/drive32.html")
    run("直齿轮正反转逐项梁单元复核", 20, "-S", "shaft_elements.py", "docs/gears30.html")
    run("空环境整包核对传动轴与齿轮数据", 20, "-S", "shaft_bundle.py", "docs/gear-kit.zip")
    run("空环境传动轴预览",15,"-S","launcher.py","shaft","--example","gears")
    run("空环境复算轴系联算包", 30, "-S", "launcher.py", "rotor", "--previous", "docs/rotor-study.zip",
        "--confirm", "--fine", "--ask", "为什么不选6004")
    run("空环境迁移静力整包与调整寿命", 30, "-S", "launcher.py", "rotor", "--shaft", "docs/gear-kit.zip",
        "--confirm", "--hours", "18000", "--zip", "联算核对.zip")
    run("空环境齿轮换向、追问和整包导出",20,"-S","launcher.py","shaft","--example","gears",
        "--confirm","--case","3","--view","30","--ask","组合3怎么算的","--fine","--zip","直齿轮核对.zip")
    run("空环境从上一轮恢复并改参",20,"-S","launcher.py","shaft","--previous","直齿轮核对.zip",
        "--edit","组合2改为1.2倍","--confirm","--ask","哪项最接近上限")
    run("空环境复算同时加载选型单", 20, "-S", "portfolio_report.py", "docs/combined231.html")
    run("空环境核对联合选型与几何文件", 30, "-S", "portfolio_audit.py", "--full", "--cases", "30")
    if wheels:
        # 借用调用方的 pip 安装到全新的环境，避免下载 pip 或依赖系统安装。
        pip = ("-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir",
               "--python", str(python))
        check(folder, "从本地 wheel 安装锁定依赖", 180, *pip, "install", "--no-index",
              "--only-binary=:all:", "--find-links", str(wheels), "-r", "requirements-win312.lock",
              "-r", "requirements-dev.txt")
        check(folder, "依赖关系检查", 45, *pip, "check")
        run("开发环境版本核对", 15, "launcher.py", "doctor")
    return python


def verify(folder, args):
    python = fresh_environment(folder, args.wheelhouse) if args.fresh or args.wheelhouse else sys.executable
    run = partial(check, folder, python=python)
    if not args.fresh:
        skip = ("--ignore=tests/test_web.py", "--ignore=tests/test_geometry.py") if args.core else ()
        with TemporaryDirectory(dir=folder, prefix="test-work-") as scratch:
            run("核心测试" if args.core else "自动化测试", 300, "-m", "pytest", "-q", "tests",
                "--tb=short", "-p", "no:cacheprovider", "-c", "pytest.ini", "--confcutdir=.",
                "--basetemp", str(Path(scratch) / "cases"), *skip)
        if args.test or args.core:
            return
        run("数值范围、独立积分和下载包回放", 120, "-S", "numeric_audit.py", "--bundles")
        run("多方案筛选、非支配集与逐项排名", 60, "-S", "planner_audit.py")
        run("整题生成、选型决策单和采用后复算", 60, "-S", "planner_audit.py", "--full", "--cases", "80")
        run("多材料、多截面联合枚举与独立复算", 60, "-S", "portfolio_audit.py")
        run("联合选型中文解析与四类文件回读", 60, "-S", "portfolio_audit.py", "--full", "--cases", "100")
        run("阶梯轴曲率积分与组合核对", 60, "-S", "shaft_audit.py", "--full", "--cases", "100")
        run("轴系两平面梁与弹性支承", 45, "-S", "rotor_audit.py", "frames", "--cases", "12")
        run("分段疲劳和轴承寿命", 45, "-S", "rotor_audit.py", "life", "--cases", "24")
        run("轴系逐档筛选与单独复算", 45, "-S", "rotor_regression.py", "grid", "--cases", "6")
        run("轴系设计包恢复与改参", 45, "-S", "rotor_regression.py", "package", "--cases", "6")
        run("同时加载、分段积分及文件回读", 60, "-S", "combined_audit.py", "--full", "--cases", "100")
        if args.mixed:
            run("多候选中文需求与下载包回放", 150, "-S", "numeric_audit.py", "--mixed")
        if args.browser:
            run("Chrome 网页操作和下载", 180, "browser_check.py")
            run("多方案选择、恢复和触屏回填", 150, "browser_check.py", "--planner")
            run("联合选型、截面和实体下载、复算恢复与触屏改参", 150, "browser_check.py", "--portfolio")
            run("三工况、强度筛选与报告重载", 150, "browser_check.py", "--cases")
            run("悬臂梁同时加载、贡献解释及重载", 150, "browser_check.py", "--combined")
            run("传动轴实体、载荷组合与核算单", 150, "browser_check.py", "--shaft")
            run("功率换算、平键和整包复算", 150, "browser_check.py", "--drive")
            run("直齿轮换算、反转和核算单恢复", 150, "browser_check.py", "--gears")
            run("轴承、疲劳、装配、梁有限元和联算恢复", 150, "browser_check.py", "--rotor")
            run("决策单窄屏和最大规模打印", 90, "browser_check.py", "--plan-print")
    run("近邻建议留出检查", 15, "-S", "local_tags.py")
    run("学习教程交互示例", 15, "-S", "-m", "doctest", "docs/learn.md")
    run("随附 ZIP 复算", 15, "-S", "report_check.py", "docs/beam40.zip", "--details")
    run("随附 HTML、CSV 和 STEP 交叉核对", 15, "-S", "report_check.py",
        "docs/comparison40.html", "--csv", "docs/curve40.csv", "--step", "docs/beam40.step")
    run("无解时的查看项及文件", 15, "-S", "report_check.py",
        "docs/no-solution.html", "--csv", "docs/curve40.csv", "--step", "docs/beam40.step")
    run("临界超限样例", 15, "-S", "report_check.py", "docs/boundary17.html", "--details")
    run("推荐项实体", 15, "-S", "step_check.py", "docs/beam30.step", "600", "20", "30")


def main():
    parser = argparse.ArgumentParser(description="本地限时验证，不修改已有虚拟环境和随附样例")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--test", action="store_true", help="只运行 pytest")
    mode.add_argument("--core", action="store_true", help="只运行不依赖 Streamlit 和 Plotly 的测试")
    mode.add_argument("--fresh", action="store_true", help="在临时空虚拟环境中验证标准库流程")
    mode.add_argument("--wheelhouse", type=Path, help="从本机可信 wheel 目录离线安装至临时环境并复测")
    parser.add_argument("--clean", action="store_true", help="在项目内临时空目录复测，复用当前解释器")
    parser.add_argument("--browser", action="store_true", help="追加本机无头 Chrome 验证")
    parser.add_argument("--mixed", action="store_true", help="追加 2400 组多候选中文需求与 ZIP 回放")
    args = parser.parse_args()
    if (args.browser or args.mixed) and (args.test or args.core or args.fresh):
        parser.error("--browser 和 --mixed 需要运行完整验证")
    if args.wheelhouse:
        if args.wheelhouse.anchor.startswith(("\\\\", "//")) or not args.wheelhouse.is_dir():
            parser.error("--wheelhouse 需要本机目录")
        args.wheelhouse = args.wheelhouse.resolve()
        if not any(args.wheelhouse.glob("*.whl")):
            parser.error("目录中没有 .whl 文件")
    print(f"解释器 {sys.executable}", flush=True)
    try:
        if args.clean or args.fresh or args.wheelhouse:
            with TemporaryDirectory(dir=ROOT, prefix="复现 check-") as temp:
                folder = Path(temp)
                copy_sources(folder)
                verify(folder, args)
        else:
            verify(ROOT, args)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"验证未完成。{exc}", file=sys.stderr)
        return 1
    print("本轮所选检查全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
