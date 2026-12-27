import pytest

from beam import compare
from demo import EXAMPLE, HEIGHTS_MM, PROMPT
from intake import (
    DENSITY, FORCE, HEIGHTS, LABELS, LENGTH, LIMIT, MODULUS, WIDTH,
    Inputs, parse_requirement,
)

EXAMPLE_INPUTS = Inputs(EXAMPLE, HEIGHTS_MM, 0.5)
UPDATE = "把上一组的挠度上限改为 0.2 mm。"


def test_structured_input_preserves_numeric_types_and_freezes_heights():
    data = EXAMPLE_INPUTS.values()
    assert Inputs.from_values(data) == EXAMPLE_INPUTS
    data[HEIGHTS] = list(HEIGHTS_MM)
    restored = Inputs.from_values(data)
    data[HEIGHTS].append(50)
    assert restored == EXAMPLE_INPUTS and data.keys() == LABELS.keys()


@pytest.mark.parametrize("change", [
    {HEIGHTS: "20,30,40"}, {HEIGHTS: []}, {HEIGHTS: [True]}, {HEIGHTS: [20, 20]},
    {HEIGHTS: [[30]]}, {HEIGHTS: [1] * 51}, {FORCE: "50"}, {MODULUS: float("inf")},
    {DENSITY: False}, {LIMIT: 0}, {LENGTH: None}, {"formula": "ignored"}, {"confirm": True},
])
def test_invalid_structured_values(change):
    with pytest.raises(ValueError):
        Inputs.from_values({**EXAMPLE_INPUTS.values(), **change})


@pytest.mark.parametrize("data", [None, [], {}, {LENGTH: 100}])
def test_structured_input_requires_all_fields(data):
    with pytest.raises(ValueError):
        Inputs.from_values(data)


@pytest.mark.parametrize("text", [
    PROMPT,
    "实心矩形悬臂梁，长0.6米，宽2厘米，高2厘米、30毫米或.04m，"
    "自由端向下集中力0.05千牛，杨氏模量200000兆帕，密度7.85克/立方厘米，挠度≤500微米。",
    "左端固定的实心矩形梁 L=６００ｍｍ, b=20mm, h=2,3,4cm, "
    "右端向下 F=5e1N, E=2e11Pa, ρ=7.85g/cm^3, δ<=0.05cm",
    PROMPT.replace("60 cm", "60 cm，也就是 600 mm").replace("200 GPa", "200000 N/mm²"),
])
def test_equivalent(text):
    draft = parse_requirement(text)
    assert not draft.blocked and not draft.questions and not draft.issues
    assert draft.sources.keys() == LABELS.keys()
    assert draft.complete() == EXAMPLE_INPUTS


@pytest.mark.parametrize("mass", ["5 公斤", "5kg", "５千克", "5000 g"])
def test_mass_is_not_force(mass):
    draft = parse_requirement(f"我想做个能扛 {mass} 的支架。")
    assert "悬挂质量还是指定力值" in draft.questions[0]
    assert "支承方式" in draft.questions[1] and "受力位置" in draft.questions[2]
    assert FORCE not in draft.values
    assert {FORCE, LENGTH, WIDTH, HEIGHTS} <= draft.issues.keys()
    with pytest.raises(ValueError):
        draft.complete()


def test_conflicting_length():
    draft = parse_requirement("长 60 cm，也就是 60 mm。")
    assert LENGTH not in draft.values
    assert all(s in draft.issues[LENGTH] for s in ("冲突", "60 cm", "60 mm"))
    assert LENGTH not in parse_requirement(PROMPT + "长60mm，长600mm").values


@pytest.mark.parametrize("case", [
    "两端简支，中间加载。", "两端固定", "右端固定", "受均布载荷", "作用在跨中", "空心矩形",
    "水平集中力", "向上集中力", "有扭矩", "承受 10 N/m", "考虑自重",
])
def test_outside_model(case):
    draft = parse_requirement(PROMPT + case, EXAMPLE_INPUTS)
    assert "不支持" in draft.blocked and not draft.values
    with pytest.raises(ValueError):
        draft.complete()


def test_update_only_valid_history():
    for prior in (None, {}, parse_requirement(PROMPT)):
        assert "没有已确认" in parse_requirement(UPDATE, prior).blocked
    draft = parse_requirement(UPDATE, EXAMPLE_INPUTS)
    current = draft.complete()
    assert current == Inputs(EXAMPLE, HEIGHTS_MM, 0.2)
    assert EXAMPLE_INPUTS.max_deflection_mm == 0.5
    assert all(draft.sources[k] == "上一组" for k in LABELS if k != LIMIT)
    assert compare(current.beam, current.heights_mm, current.max_deflection_mm)[1].height_mm == 40
    assert parse_requirement("宽20mm", current).values == {WIDTH: 20}


@pytest.mark.parametrize("edit", [
    UPDATE + "宽改为22 mm", UPDATE.replace("0.2", "0"), UPDATE.replace("mm", "kg"),
    UPDATE.replace("mm", ""), "将上组的力改为30 N", "上一组挠度上限=1e999mm",
])
def test_invalid_update(edit):
    assert parse_requirement(edit, EXAMPLE_INPUTS).blocked


@pytest.mark.parametrize("value, key", [
    ("长60", LENGTH), ("宽-2mm", WIDTH), ("力值0N", FORCE), ("高度20、2cm、30mm", HEIGHTS),
    ("载荷50mm", FORCE), ("挠度不超过-1mm", LIMIT), ("高1、2、3", HEIGHTS),
    ("密度1e999 kg/m3", DENSITY), ("弹性模量2e-900Pa", MODULUS),
    ("长60mmHg", LENGTH), ("宽20m/s", WIDTH), ("长NaN mm", LENGTH),
    ("宽1e99999999999999999999999999999mm", WIDTH), ("高" + "、".join(map(str, range(1, 52))) + "mm", HEIGHTS),
])
def test_missing_invalid_or_wrong_unit(value, key):
    draft = parse_requirement(value)
    assert key in draft.issues and key not in draft.values
    with pytest.raises(ValueError):
        draft.complete()


@pytest.mark.parametrize("value", ["挠度<0.5mm", "挠度大于0.2mm", "挠度严格小于0.5 mm"])
def test_wrong_inequality(value):
    assert parse_requirement(value).blocked


def test_missing_conditions_and_limit_precision():
    draft = parse_requirement(PROMPT.replace("竖直向下", ""))
    assert "方向" in draft.questions[0]
    with pytest.raises(ValueError):
        draft.complete()
    params = parse_requirement(PROMPT.replace("0.5 mm", "0.0004 m")).complete()
    assert params.max_deflection_mm == 0.4
    assert compare(params.beam, params.heights_mm, params.max_deflection_mm)[1].height_mm == 30


@pytest.mark.parametrize("heights", [[], (), (2, 2), (True,), (0,), (float("nan"),), tuple(range(1, 52))])
def test_invalid_snapshot(heights):
    with pytest.raises(ValueError):
        Inputs(EXAMPLE, heights, 0.2)


@pytest.mark.parametrize("text", [
    "挠度不小于0.5mm", "挠度下限0.5mm", "挠度超过0.5mm", "挠度高于1mm",
    "集中力50N·m", "力值20N * mm", "距固定端300mm处施加50N", "长 - 20cm",
])
def test_unsupported_meaning(text):
    assert parse_requirement(text).blocked


@pytest.mark.parametrize("word", ["小于等于", "小于或等于", "不高于", "不大于", "不超过", "≤", "<="])
def test_inclusive_cap(word):
    draft = parse_requirement("最大挠度" + word + "500 μm")
    assert not draft.blocked and draft.values == {LIMIT: 0.5}


def test_preserve_source_and_split_force():
    draft = parse_requirement("高度2、3、4cm，50 N，E=200 GPa，密度7.85g / cm³")
    assert draft.values == {HEIGHTS: HEIGHTS_MM, FORCE: 50, MODULUS: 200000, DENSITY: 7850}
    assert draft.sources[MODULUS] == "200 GPa"
    assert not parse_requirement("弹性模量200 mPa").values
    assert not parse_requirement("力值20mN").values
    assert parse_requirement("上一组挠度上限=0.2 5mm", EXAMPLE_INPUTS).blocked


@pytest.mark.parametrize("text", ["高20mm，30，4cm", "高度 20、3cm、40mm"])
def test_ambiguous_shared_unit(text):
    draft = parse_requirement(text)
    assert HEIGHTS not in draft.values and "每个高度" in draft.issues[HEIGHTS]


@pytest.mark.parametrize("text", ["高度2公分/30mm/0.04m", "高2/3/4cm", "高度20、30毫米及40毫米"])
def test_height_lists(text):
    draft = parse_requirement(text)
    assert draft.values[HEIGHTS] == HEIGHTS_MM and not draft.blocked


def test_equivalent_force_vs_multiple_loads():
    draft = parse_requirement("向下集中力0.05kN（即50 N）")
    assert not draft.blocked and draft.values[FORCE] == 50
    for extra in ("和50 N", "，再加50 N", "和20 N"):
        assert parse_requirement("力值50 N" + extra).blocked


@pytest.mark.parametrize("text", ["挠度0.5mm以上", "挠度0.5 mm 或更大", "两处集中力", "非悬臂梁"])
def test_incompatible_constraint(text):
    assert parse_requirement(text).blocked


@pytest.mark.parametrize("text", ["长约60cm", "长60cm左右", "伸出大概为600mm"])
def test_approximation_requires_review(text):
    draft = parse_requirement(text)
    assert draft.values[LENGTH] == 600 and "近似值" in draft.questions[0]


def test_invalid_and_empty_input():
    assert parse_requirement("").issues.keys() == LABELS.keys()
    assert parse_requirement("宽" * 3001).blocked
    assert parse_requirement("长60cm（60mm）").issues[LENGTH].count("冲突") == 1
    assert parse_requirement("弹性模量 200 GPa,挠度不得超过0.2 mm").values[LIMIT] == 0.2


def test_unit_combinations():
    """用同一根梁的 9216 种写法检查相邻单位、列表分隔与字段识别。"""
    from itertools import product

    cases = product(
        ["0.6m", "60厘米", "600mm", "600000μm"],
        ["2公分", "20毫米", ".02米"],
        ["2、3、4cm", "20mm或30mm或40mm", "0.02m、3cm、40mm", "20,30,40毫米"],
        ["50牛", "50牛顿", "0.05 kN", "0.05千牛顿"],
        ["200 GPa", "2e5MPa", "200000 N/mm^2", "2e11Pa"],
        ["7850kg/m³", "7850千克/立方米", "7.85 g/cm^3"],
        ["500μm", "0.0005米", "0.5mm", "0.05cm"],
    )
    for length, width, heights, force, modulus, density, limit in cases:
        text = (f"实心矩形悬臂梁，长{length}，宽{width}，高度{heights}，自由端竖直向下集中力{force}，"
                f"弹性模量{modulus}，密度{density}，挠度不超过{limit}")
        draft = parse_requirement(text)
        assert not (draft.blocked or draft.questions or draft.issues), (text, draft)
        assert draft.complete() == EXAMPLE_INPUTS, text


@pytest.mark.parametrize("case", [
    "不是向下", "右端朝上", "不在自由端", "非实心矩形", "载荷为水平", "左端未固定",
    "另一端铰接", "计入梁的自重", "向 上", "不 是 竖直向下", "集中力方向为水平",
])
def test_explicit_contradiction_blocks_complete_example(case):
    draft = parse_requirement(PROMPT + case)
    assert draft.blocked and not draft.values


@pytest.mark.parametrize("case", [
    "宽度不超过20mm", "长度至少600mm", "高≤20mm", "载荷50N以上", "弹性模量大于200GPa",
    "密度小于8000kg/m³", "挠度不少于0.4mm", "挠度不小于等于0.4mm", "挠度不≤0.4mm",
])
def test_unsupported_ranges(case):
    assert parse_requirement(case).blocked


def test_explicit_supported_assumptions():
    text = PROMPT.replace("不超过", "不允许超过") + "不考虑自重。"
    assert parse_requirement(text).complete() == EXAMPLE_INPUTS


@pytest.mark.parametrize("text", ["", "5 公斤", "长约60cm", "均布载荷50N", "宽10mm，长-3cm",
                                  "长60 cm，即60 mm", "把上一组的挠度上限改为0.2mm"])
def test_rejected_supplements(text):
    from intake import parse_supplement
    with pytest.raises(ValueError):
        parse_supplement(text, dict.fromkeys(LABELS, ""))
