"""开发者手动运行的本机模型验收。复用已有中文样本，不在 pytest 中启动推理。"""
from collections import Counter
from pathlib import Path

from beam import compare
from demo import PROMPT
from intake import HEIGHTS, LENGTH, parse_requirement
from local_llm import LocalModel, installed
from tests.test_language_review import FIELDS


def classify(raw):
    model = LocalModel()
    draft = parse_requirement(raw, model=model)
    if model.problem or "超时" in draft.blocked:
        raise RuntimeError(model.problem or draft.blocked)
    return draft, model.elapsed


def check_phrases():
    counts = Counter()
    for key, phrases in FIELDS.items():
        for phrase in phrases:
            draft, _ = classify(phrase + "1.2 cm")
            expected = {key: (12,) if key == HEIGHTS else 12}
            if draft.blocked or not draft.values:
                status = "拒绝无关尺寸" if key is None else "未识别"
            elif key is not None and draft.values == expected:
                status = "正确"
            else:
                status = "误填"
            print(status, phrase, flush=True)
            counts[status] += 1
    print(dict(counts), flush=True)
    return counts["误填"] == 0


def check_examples():
    alternate = PROMPT.replace("伸出", "露在夹具外面的那一段是")
    mixed = ("左端固定的实心矩形悬臂梁，从夹持口量到最右端的距离为0.6m，右端竖直向下集中力50N，"
             "截面在水平方向量得2cm，截面在竖直方向量得20、30、40mm，E=200GPa，"
             "密度7850kg/m³，末端下移至多为500μm")
    reordered = ("实心矩形悬臂梁，左端固定，密度7850kg/m³，弹性模量200GPa。竖直高度20、30或40mm，"
                 "截面宽20mm，右端竖直向下集中力50N，露在夹具外面的那一段是600mm，允许下挠0.5mm。")
    sample = Path(__file__).with_name("docs").joinpath("model-prompt.txt").read_text(encoding="utf-8")
    for name, text, height in [
        ("口语", alternate, 30), ("收紧上限", alternate.replace("0.5 mm", "0.2 mm"), 40),
        ("混合单位", mixed, 30), ("变换顺序", reordered, 30), ("夹具到尖端", sample, 30),
    ]:
        draft, seconds = classify(text)
        standard = PROMPT.replace("0.5 mm", "0.2 mm") if height == 40 else PROMPT
        values = draft.complete()
        _, best = compare(values.beam, values.heights_mm, values.max_deflection_mm)
        if (seconds is None or LENGTH not in draft.assisted or not best or best.height_mm != height
                or values != parse_requirement(standard).complete()):
            raise ValueError(f"{name} 未通过，请核对七项输入和推荐高度")
        print(f"{name} 通过，{seconds:.2f} 秒，推荐 {height} mm", flush=True)
    mass, _ = classify("我想做个能扛 5 公斤的支架。")
    unsupported, elapsed = classify(alternate + "再加均布载荷。")
    if mass.values or not mass.questions or not unsupported.blocked or elapsed is not None:
        raise ValueError("质量追问或工况拦截失败")
    print("质量追问和均布载荷拦截通过。")


if __name__ == "__main__":
    if not installed():
        raise SystemExit("本机模型未就绪，请查看 docs/local-model.md。")
    check_examples()
    if not check_phrases():
        raise SystemExit("发现误填，请核对输出。")
