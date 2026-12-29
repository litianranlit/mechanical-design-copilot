"""本机复现用的源码清单。复制测试和创建 ZIP 共用此清单。"""
import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
SOURCES = (
    "docs/shaft-case.html","docs/shaft-case.pdf","docs/shaft-layout.svg",
    "rotor_quadratic.py","rotor_hotspots.py","tests/test_rotor_quadratic.py",
    "docs/quadratic.md","docs/quadratic.zip","docs/quadratic-adaptive.zip","docs/quadratic-five.zip",
    "rotor_adaptive.py","tests/test_rotor_adaptive.py","docs/adaptive.md","docs/adaptive.zip","docs/adaptive32.zip",
    "rotor_laws.py","rotor_cycle.py","rotor_machine_mesh.py","rotor_machine.py","rotor_cycle_report.py",
    "rotor_machine_view.py","tests/test_rotor_machine.py","docs/machine.md","docs/machine.zip",
    "rotor_thermal.py", "rotor_options.py", "rotor_critical.py", "rotor_search.py", "rotor_advanced.py",
    "rotor_advanced_view.py","rotor_advanced_audit.py","tests/test_rotor_advanced.py",
    "docs/advanced.md","docs/advanced.zip","docs/thermal.png","docs/campbell.png",
    "rotor_contact.py", "rotor_dynamics.py", "rotor_dynamic_view.py", "rotor_motion.py",
    "tests/test_rotor_dynamics.py","docs/dynamics.md","docs/motion.zip",
    "rotor.py", "rotor_fem.py", "rotor_life.py", "rotor_sensitivity.py", "rotor_cad.py", "rotor_input.py", "rotor_cli.py",
    "rotor_assist.py", "rotor_report.py", "rotor_view.py", "rotor_plots.py", "rotor_solid.py",
    "rotor_tetra.py", "rotor_review.py", "rotor_verify3d.py", "rotor_audit.py", "rotor_regression.py",
    "tests/test_rotor.py", "tests/test_rotor_io.py", "tests/test_rotor_simulation.py",
    "requirements-simulation.txt", "docs/rotor.md", "docs/rotor.png", "docs/rotor-solid.png",
    "docs/rotor-study.zip", "docs/rotor-30.step", "docs/rotor-review.csv",
    "docs/beam-guide.md","docs/validation.md",
    "docs/gears30.html","docs/gears30.csv","docs/gears.png","docs/gear-kit.zip",
    "docs/gear-forward.svg","docs/gear-reverse.svg",
    "shaft_bundle.py","tests/test_shaft_bundle.py","shaft_cli.py","tests/test_shaft_cli.py",
    "design_examples.py", "docs/shaft.md", "docs/shaft.png", "docs/drive.png", "docs/combined.png",
    "docs/shaft28.html", "docs/shaft28.csv", "docs/shaft28.step", "docs/shaft28.dxf", "docs/shaft28.stl",
    "docs/drive32.html", "docs/drive32.csv", "docs/drive32.step", "docs/key8.step",
    "docs/combined231.html", "docs/combined231.csv",
    "combined_audit.py","tests/test_combined.py","design_invariants.py",
    "shaft.py", "shaft_request.py", "shaft_view.py", "shaft_geometry.py", "shaft_report.py", "tests/test_shaft.py",
    "shaft_diagram.py", "shaft_cad_check.py", "shaft_audit.py", "shaft_refine.py", "shaft_elements.py",
    "load_cases.py", "load_request.py", "load_view.py",
    "tests/test_load_cases.py",
    "docs/cases.png", "docs/load-cases.md", "docs/cases231.html", "docs/cases231.csv",
    "portfolio.py", "portfolio_request.py", "portfolio_audit.py",
    "portfolio_refine.py",
    "portfolio_explain.py", "portfolio_report.py", "portfolio_view.py", "profile_geometry.py",
    "tests/test_portfolio.py", "docs/portfolio.png", "docs/portfolio.md",
    "docs/joint693.html", "docs/joint693.csv", "docs/joint693.dxf", "docs/joint693.stl",
    "tests/test_planner.py", "docs/planner.png", "docs/planner.md",
    "docs/selection63.html", "docs/selection63.csv",
    "planner.py", "plan_request.py", "plan_explain.py", "plan_report.py", "plan_view.py", "planner_audit.py",
    "advisor.py", "design_ai.py", "design_query.py", "design_view.py",
    ".gitattributes", ".gitignore", ".streamlit/config.toml", "README.md", "README.en.md",
    "app.py", "beam.py", "browser_check.py", "bundle.py", "camera_memory.py", "demo.py", "dialogue.py", "intake.py",
    "local_tags.py", "local_llm.py", "local_model_check.py", "mechanics_check.py", "numeric_audit.py",
    "report.py", "report_check.py", "semantic.py",
    "solid.py", "step_check.py", "views.py", "verify_local.py", "source_pack.py", "launcher.py",
    "run.cmd", "pytest.ini", "requirements.txt", "requirements-dev.txt", "requirements-win312.lock",
    "docs/model-prompt.txt", "docs/model-reply.json", "docs/learn.md", "docs/windows.md", "docs/local-model.md",
    "docs/beam40.zip", "docs/comparison40.html", "docs/curve40.csv", "docs/beam40.step",
    "docs/no-solution.html", "docs/boundary17.html", "docs/beam30.step",
    "docs/comparison.png", "docs/demo.webm", "docs/mobile-model.png", "docs/overlay.png",
    "docs/report-article.png", "docs/report-main.png", "docs/review.png", "docs/limits.png", "docs/local-model.png",
    "docs/dialogue.png", "docs/advisor.png",
    "tests/test_adversarial.py", "tests/test_beam.py", "tests/test_bundle.py", "tests/test_demo.py",
    "tests/test_geometry.py", "tests/test_intake.py", "tests/test_launcher.py", "tests/test_mechanics.py",
    "tests/test_report.py", "tests/test_report_check.py", "tests/test_semantic.py", "tests/test_solid.py",
    "tests/test_language_review.py", "tests/test_local_llm.py", "tests/test_dialogue.py", "tests/test_advisor.py",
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
