"""运行教学示例。命令行 --limit 可临时覆盖默认挠度上限。"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from beam import Beam, compare
from intake import Inputs, LABELS, LIMIT, manual_value, model_request, parse_requirement
from semantic import MAX_REPLY
from local_llm import LocalModel, NAME
from report import model_notes, precision_notes, report, tradeoff

PROMPT = "一根实心矩形悬臂梁，左端固定，伸出 60 cm，右端竖直向下受 50 N 的集中力。截面宽 20 mm，竖直高度可以选 20、30 或 40 mm。弹性模量取 200 GPa，密度取 7850 kg/m³。自由端下挠不超过 0.5 mm 时，哪种方案最轻？"

# 手工整理的输入。60 cm = 600 mm，200 GPa = 200000 MPa。
EXAMPLE = Beam(length_mm=600, width_mm=20, force_n=50,
               e_mpa=200_000, density_kg_m3=7850)
HEIGHTS_MM = (20, 30, 40)
MAX_DEFLECTION_MM = 0.5  # 练习：把这里改为 0.2，保存后重新运行。


def case_example():
    """供教学使用的假设材料。50 MPa 仅用于观察筛选边界变化。"""
    from load_cases import Checks, Load, POINT, UNIFORM
    from portfolio import Duty, OWN, Space, Stock

    duty = Duty(600, 50, .5)
    extra = (Load(POINT, 180, 1, 300), Load(UNIFORM, .2, .8))
    material = Stock(OWN, 200000, 7850)
    return duty, Space(materials=(material,), checks=Checks(extra, 2, ((OWN, 50),)))


def combined_example():
    from dataclasses import replace
    from load_cases import Combination
    duty,space = case_example()
    rows = (Combination((1,0,1),.7), Combination((0,1.1,.6),.65))
    return duty,replace(space,checks=replace(space.checks,combinations=rows))


def _display(value, places):
    """优先对齐示例小数位，舍入改变数值时保留原值。"""
    compact = f"{value:.{places}f}"
    return compact if float(compact) == value and len(compact) < 24 else str(value)


def print_results(beam, rows, best, limit):
    print(f"挠度上限 {limit} mm（含等号）")
    print("高度(mm)  质量(kg)  最大正应力(MPa)  下挠(mm)  达标")
    for row in rows:
        status = "是" if beam.excess_mm(row.height_mm, limit) <= 0 else "否"
        print(f"{row.height_mm:8}  {_display(row.mass_kg, 3):>8}  {_display(row.stress_mpa, 3):>15}"
              f"  {_display(row.deflection_mm, 5):>8}  {status}")
    if best is None:
        print("所有候选的下挠均超过上限，无符合条件的方案。")
        return
    print(f"选择 {_display(best.height_mm, 0)} mm，满足挠度要求且质量最小（{_display(best.mass_kg, 3)} kg）。")
    for row in rows:
        if beam.excess_mm(row.height_mm, limit) > 0:
            print(f"{row.height_mm} mm 的下挠超过上限。")
        elif row != best:
            print(f"改用 {row.height_mm} mm 时，" + tradeoff(beam, row, best))


def previous_inputs(path):
    """只复用复算通过的七项输入，不沿用旧包的查看项和推荐项。"""
    from bundle import MAX_BYTES
    from report_check import verify_bundle

    if path.suffix.lower() != ".zip" or path.anchor.startswith(("\\\\", "//")):
        raise ValueError("--previous 需要本机导出的 ZIP 算例")
    try:
        with path.open("rb") as file:
            return verify_bundle(file.read(MAX_BYTES + 1))[0]
    except (OSError, ValueError) as exc:
        raise ValueError(f"上一组 ZIP 复算失败，{exc}") from exc


def review(text, confirmed, sources=None, *, model=None, previous=None, suggest=False):
    draft = parse_requirement(text, previous, model=model, suggest=suggest)
    if isinstance(model, LocalModel):
        if model.problem:
            raise ValueError(model.problem)
        if model.elapsed is not None:
            print(f"{NAME} 本机推理完成，用时 {model.elapsed:.2f} 秒。")
    if draft.blocked:
        if model is not None or previous is not None:
            raise ValueError(draft.blocked)
        print(draft.blocked)
        return None
    if previous is not None:
        if "上一组" not in draft.sources.values():
            raise ValueError("--previous 仅支持单独修改上一组的挠度上限")
        print(f"上一组 ZIP 已复算，挠度上限从 {previous.max_deflection_mm} mm 改为 {draft.values[LIMIT]} mm。")
    origins = {key: "上一组 · 已复算 ZIP" if source == "上一组" else draft.origin(key)
               for key, source in draft.sources.items()}
    for question in draft.questions:
        print(question)
    if draft.examples:
        print("请逐项核对近邻建议。相似短语可能指代不同的尺寸。")
    for key, label in LABELS.items():
        if key in draft.issues:
            print(draft.issues[key])
        else:
            value = draft.values[key]
            if isinstance(value, tuple):
                value = "、".join(map(str, value))
            origin = origins[key] if key in draft.assisted or previous is not None else draft.sources[key]
            print(f"{label} = {value}　来源 {origin}")
    if draft.questions or draft.issues:
        print("请修改需求后重试，也可以在网页表单中补充。")
        return None
    print("请核对工况为实心矩形悬臂梁，左端固定，右端竖直向下集中力。")
    if not confirmed:
        if isinstance(model, LocalModel):
            print("尚未计算。请在网页中选择「本地 AI 解析」，核对此次解析的表单后再确认计算。")
        else:
            print("尚未计算。核对无误后在同一命令末尾加 --confirm。")
        return None
    if sources is not None:
        sources.update(origins)
    return draft.complete()


def _millimetres(text):
    try:
        return manual_value(LIMIT, text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def main():
    parser = argparse.ArgumentParser(description="比较矩形悬臂梁的候选截面")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--limit", type=_millimetres, default=MAX_DEFLECTION_MM,
                      help="手工示例的自由端最大允许下挠量（mm）")
    mode.add_argument("--review", nargs="?", const=PROMPT, metavar="需求",
                      help="离线解析中文需求，省略文字时使用原题")
    parser.add_argument("--confirm", action="store_true", help="已核对 --review 的参数，确认计算")
    parser.add_argument("--previous", type=Path, metavar="旧算例.zip",
                        help="复算本机 ZIP，配合 --review 单独修改上一组的挠度上限")
    semantic = parser.add_mutually_exclusive_group()
    semantic.add_argument("--local-llm", action="store_true", help="用本机 Qwen3-4B 预览参数，确认计算请用网页")
    semantic.add_argument("--suggest", action="store_true", help="用本机近邻分类器为规则未识别的尺寸提供建议")
    semantic.add_argument("--model-request", action="store_true", help="仅打印 --review 的本地标注请求 JSON")
    semantic.add_argument("--model-reply", action="store_true", help="从标准输入回放 --review 的一份标注 JSON")
    export = parser.add_mutually_exclusive_group()
    export.add_argument("--html", type=Path, metavar="文件.html",
                        help="导出独立计算书，无解时默认查看第一项")
    parser.add_argument("--view", type=_millimetres, metavar="高度",
                        help="指定计算书查看的候选高度（mm），不改变筛选")
    export.add_argument("--step", type=Path, metavar="文件.step",
                        help="实验性导出推荐项的未变形实体，不覆盖已有文件")
    export.add_argument("--zip", type=Path, metavar="文件.zip",
                        help="打包计算书、查看项位移和可导出的 STEP，可在网页恢复")
    args = parser.parse_args()
    if args.local_llm and (args.review is None or args.previous or args.confirm):
        parser.error("--local-llm 只用于 --review 预览。请在网页中核对本轮模型输出后确认。")
    if args.previous and (args.review is None or args.model_request or args.model_reply or args.suggest):
        parser.error("--previous 需要 --review 的上一组修改指令，不能配合模型标注")
    if (args.model_request or args.model_reply or args.suggest) and args.review is None:
        parser.error("模型标注只能配合 --review 使用")
    if args.model_request:
        if args.confirm or args.html or args.zip or args.step or args.view is not None:
            parser.error("--model-request 仅预览标注请求，不能确认或导出")
        try:
            print(model_request(args.review))
        except ValueError as exc:
            parser.error(str(exc))
        return 0
    if args.step and args.step.suffix.lower() not in {".stp", ".step"}:
        parser.error("--step 文件扩展名应为 .step 或 .stp")
    if args.html and args.html.suffix.lower() not in {".html", ".htm"}:
        parser.error("--html 文件扩展名应为 .html 或 .htm")
    if args.zip and args.zip.suffix.lower() != ".zip":
        parser.error("--zip 文件扩展名应为 .zip")
    if args.view is not None and not (args.html or args.zip):
        parser.error("--view 只能配合 --html 或 --zip 使用")
    if (args.step or args.html or args.zip) and args.review is not None and not args.confirm:
        parser.error("--review 导出前请先核对参数，再加 --confirm")
    if args.confirm and args.review is None:
        parser.error("--confirm 只能配合 --review 使用")
    sources = {}
    try:
        if args.review is None:
            inputs = Inputs(EXAMPLE, HEIGHTS_MM, args.limit)
        else:
            model = LocalModel() if args.local_llm else None
            if args.model_reply:
                # 与 --model-request 相同的前置检查，不能静默跳过没有数值的回放请求。
                model_request(args.review)
                if sys.stdin.isatty():
                    parser.error("--model-reply 请通过管道传入 JSON 文本")
                try:
                    reply = sys.stdin.read(MAX_REPLY + 1)
                except (UnicodeError, OSError):
                    parser.error("请通过标准输入提供 UTF-8 JSON 文本")

                def model(_):
                    return reply
            previous = previous_inputs(args.previous) if args.previous else None
            inputs = review(args.review, args.confirm, sources, model=model, previous=previous,
                            suggest=args.suggest)
            if inputs is None:
                return 2 if args.confirm else 0
        rows, best = compare(inputs.beam, inputs.heights_mm, inputs.max_deflection_mm)
    except ValueError as exc:
        parser.error(str(exc))
    print_results(inputs.beam, rows, best, inputs.max_deflection_mm)
    for note in model_notes(inputs.beam, rows):
        print(note)
    for note in precision_notes(inputs.beam, rows, inputs.max_deflection_mm):
        print(note)
    if args.html or args.zip:
        selected = best or rows[0]
        if args.view is not None:
            selected = next((r for r in rows if r.height_mm == args.view), None)
            if selected is None:
                parser.error("--view 必须是本次计算中的候选高度")
        target = args.html or args.zip
        kind = "HTML 计算书" if args.html else "ZIP 下载包"
        try:
            if args.zip:
                from bundle import download_files

                _, _, step, data = download_files(inputs, rows, best, selected, sources, datetime.now(timezone.utc))
                if step is None:
                    print("查看项超出 STEP 导出范围，下载包仅含 HTML 和 CSV。")
                with target.open("xb") as output:
                    output.write(data)
            else:
                html = report(inputs.beam, rows, inputs.max_deflection_mm, best, selected, sources)
                with target.open("x", encoding="utf-8") as output:
                    output.write(html)
        except FileExistsError:
            parser.error("目标文件已存在，请另选文件名")
        except (OSError, ValueError) as exc:
            parser.error(f"{kind}导出失败，{exc}")
        print(f"已导出{kind}，查看高度 {selected.height_mm} mm，文件 {target}")
    if args.step:
        from solid import step_model

        if best is None:
            parser.error("无推荐项，未生成 STEP")
        try:
            data = step_model(inputs.beam, best, datetime.now(timezone.utc))
            with args.step.open("xb") as output:
                output.write(data)
        except FileExistsError:
            parser.error("目标文件已存在，请另选文件名")
        except (OSError, ValueError) as exc:
            parser.error(f"STEP 导出失败，{exc}")
        print(f"已导出推荐项 {best.height_mm} mm 至 {args.step}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
