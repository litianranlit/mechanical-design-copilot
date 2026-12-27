"""仅核对本项目的独立 HTML 及配套文件。读取文本，不运行网页。"""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from html import unescape
from io import StringIO
import json
from math import isclose
from pathlib import Path
import re

from beam import compare
from bundle import MAX_BYTES, unpack
from solid import can_export
from intake import LABELS, Inputs, read_number
from semantic import unique_object
from report import centerline, model_notes, precision_notes, report
from step_check import check_step
from mechanics_check import check_mechanics, details


def restore(html):
    """从计算书恢复已换算的七项输入、查看索引和来源标签。"""
    meta = re.findall(r'<meta name="beam-v1" content="([^"]+)">', html)
    if len(meta) != 1:
        raise ValueError("缺少或重复 beam-v1 数据，请用当前版本重新导出计算书")
    try:
        snapshot = json.loads(unescape(meta[0]), object_pairs_hook=unique_object, parse_float=read_number)
    except (RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("计算书数据格式错误") from exc
    if type(snapshot) is not dict or snapshot.keys() != {"inputs", "view"}:
        raise ValueError("计算书数据字段不完整或含未知字段")
    inputs = Inputs.from_values(snapshot["inputs"])
    view = snapshot["view"]
    if type(view) is not int or not 0 <= view < len(inputs.heights_mm):
        raise ValueError("查看项索引或候选列表无效")
    sources = {}
    for key, value in re.findall(r'<li data-field="(\w+)">([^<]*)</li>', html):
        if key not in LABELS or key in sources:
            raise ValueError("来源字段重复或未知")
        sources[key] = unescape(value).removeprefix(LABELS[key] + " · ")
    if sources and sources.keys() != LABELS.keys():
        raise ValueError("来源记录不完整")
    return inputs, view, sources


def check_curve(data, beam, selected):
    reader = csv.reader(StringIO(data))
    if next(reader, None) != ["height_mm", "x_mm", "uz_mm"]:
        raise ValueError("CSV 表头或单位不匹配")
    for line, (x, z) in enumerate(zip(*centerline(beam, selected)), start=2):
        try:
            sample = tuple(map(Decimal, next(reader, [])))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"CSV 第 {line} 行缺少有效数字") from exc
        expected = tuple(Decimal(str(v)) for v in (selected.height_mm, x, z))
        if not all(v.is_finite() for v in sample) or sample != expected:
            raise ValueError(f"CSV 第 {line} 行与查看项的高度、位置或位移不符")
    if next(reader, None) is not None:
        raise ValueError("CSV 存在多余采样点")


def verify(html, *, curve=None, step=None):
    inputs, view, sources = restore(html)
    beam, limit = inputs.beam, inputs.max_deflection_mm
    rows, best = compare(beam, inputs.heights_mm, limit)
    selected = rows[view]
    expected = report(beam, rows, limit, best, selected, sources)
    if html != expected:
        raise ValueError("计算书内容与当前版本重新生成的结果不同，请核对文件与版本")
    check_mechanics(beam, rows, limit, best, selected, centerline(beam, selected))
    if curve is not None:
        check_curve(curve, beam, selected)
    if step is not None:
        try:
            volume = check_step(step, beam.length_mm, beam.width_mm, selected.height_mm)
        except (ValueError, AssertionError, IndexError, KeyError, ArithmeticError) as exc:
            raise ValueError("STEP 的单位、实体或尺寸与查看项不符") from exc
        mass = Decimal(str(volume)) * Decimal(str(beam.density_kg_m3)) / 10**9
        if not isclose(float(mass), selected.mass_kg, rel_tol=1e-12):
            raise ValueError("STEP 体积换算质量与查看项不符")
    return selected, best, [*precision_notes(beam, rows, limit), *model_notes(beam, rows)]


def verify_bundle(data):
    """网页恢复和命令行检查共用同一套复算。只返回参数和查看信息。"""
    try:
        html, curve, step = unpack(data)
        selected, best, notes = verify(html, curve=curve, step=step)
        inputs, view, _ = restore(html)
        if can_export(inputs.beam, selected) != (step is not None):
            raise ValueError("ZIP 中的 STEP 文件与查看项的可导出状态不符")
    except (csv.Error, ArithmeticError, RuntimeError, OSError) as exc:
        raise ValueError("不能复算下载包，请检查数据和运行环境") from exc
    return inputs, view, selected, best, notes


def main():
    parser = argparse.ArgumentParser(description="离线复算本项目 ZIP 或 HTML，并核对查看项 CSV 与 STEP")
    parser.add_argument("document", type=Path)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--step", type=Path)
    parser.add_argument("--details", action="store_true", help="列出查看项的独立积分结果与上限差值")
    args = parser.parse_args()
    try:
        bundled = args.document.suffix.lower() == ".zip"
        if bundled:
            if args.csv or args.step:
                raise ValueError("检查 ZIP 时请勿另指定 CSV 或 STEP")
            with args.document.open("rb") as file:
                inputs, _, selected, best, notes = verify_bundle(file.read(MAX_BYTES + 1))
            checked_step = can_export(inputs.beam, selected)
        else:
            html = args.document.read_text(encoding="utf-8")
            curve = args.csv.read_text(encoding="utf-8") if args.csv else None
            step = args.step.read_text(encoding="ascii") if args.step else None
            selected, best, notes = verify(html, curve=curve, step=step)
            inputs, _, _ = restore(html)
            checked_step = step is not None
    except (OSError, ValueError, RuntimeError, csv.Error) as exc:
        parser.error(f"检查失败，{exc}")
    outcome = f"推荐 {best.height_mm} mm" if best else "无符合条件的方案"
    print(f"HTML 复算一致，{outcome}，查看 {selected.height_mm} mm。")
    print("独立积分通过，已核对全部候选、推荐结论和查看项的 101 个位移点。")
    if args.details:
        for line in details(inputs.beam, selected.height_mm, inputs.max_deflection_mm):
            print(line)
    if bundled or args.csv:
        print("CSV 的 101 个采样点与查看项一致。")
    if checked_step:
        print(f"STEP 外形与查看项一致，按体积换算质量约 {selected.mass_kg} kg。")
    elif bundled:
        print("查看项超出 STEP 导出范围，下载包仅含 HTML 和 CSV。")
    for note in notes:
        print(note)


if __name__ == "__main__":
    main()
