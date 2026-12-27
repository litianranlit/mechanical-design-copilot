"""回归样本。先固定输入和预期，再与现有解析器对照。"""
import pytest

from intake import LABELS, parse_requirement, parse_supplement, model_request
from demo import PROMPT

FIELDS = {
    "length_mm": ["从夹持口量到最右端的距离为", "悬出去的那一段为", "根部至加载点的水平间距是", "外伸的有效长度为", "固定面距力的作用点有", "自由段沿轴向量得"],
    "width_mm": ["横向的截面尺寸为", "与弯曲平面垂直的尺寸是", "截面在水平方向量得", "截面左右两侧之间的距离", "截面沿横向的总宽为", "截面从左到右量为"],
    "heights_mm": ["受弯方向的截面尺寸取", "上下两表面相距", "截面在竖直方向量得", "上下缘之间的净距取", "截面顺着载荷方向为", "截面顶面到底面量得"],
    "max_deflection_mm": ["末端最多能往下走", "梁尖的竖向位移上限为", "端头向下最多移动", "自由端的下沉量不得大于", "下垂的容许值为", "末端下移至多为"],
    None: ["支座本身的高度为", "加载头的宽度取", "梁下方的剩余空间为", "夹持段插入长度为", "支架的水平宽度为", "端部的装配间隙为", "竖直方向的测量误差是", "固定端与地面的距离为", "梁尖最大上翘量为", "底座截面宽度为", "自由端下方预留净空", "末端的初始下沉量为"]
}
REJECT = [
    "另外还有一个力作用在距夹持端三分之一处。",
    "还得考虑端部吊具的重量。",
    "同一端再施加一对力偶。",
    "同时受侧向风压。",
    "不过这根梁的另一头也被夹死了。",
    "但右边有滚轮托着。",
    "截面中间沿轴向贯穿一个圆孔。",
    "截面沿梁轴逐渐变小。",
    "材料沿长度分成钢铝两段。",
    "须将梁自身的重力算进去。",
    "不允许忽略梁自重。",
    "同时要算上剪切产生的位移。",
    "在力的作用下会发生塑性变形。",
    "此力随时间周期性反向。",
    "只比较应力，不检查下挠。",
    "实际受力点不在端头。",
    "该力并非朝下。",
    "改成右端固支左端受力。",
    "外力其实沿梁轴线方向。",
    "已知横截面是空心的。",
]
KEEP = [
    "忽略梁自重。", "不计剪切变形。", "右端没有额外支承。",
    "这里没有均布载荷。", "只考虑上述端部力。", "无需考虑其他外力。",
    "请比较三种方案的质量。", "请将应力一并列出。", "只考虑弹性范围内的弯曲。",
    "采用小挠度假设。", "把计算步骤写清楚。", "忽略局部连接处的影响。",
]


@pytest.mark.parametrize("tail", REJECT)
def test_unsupported_qualifier_overrides_valid_prompt(tail):
    for suggest in (False, True):
        draft = parse_requirement(PROMPT + tail, suggest=suggest)
        assert draft.blocked and not draft.values
    with pytest.raises(ValueError):
        model_request(PROMPT + tail)
    with pytest.raises(ValueError):
        parse_supplement("长60cm。" + tail, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("tail", KEEP)
def test_compatible_qualifier(tail):
    assert parse_requirement(PROMPT + tail).complete() == parse_requirement(PROMPT).complete()


@pytest.mark.parametrize("tail", [
    "并非没有均布载荷。", "不能说没有均布荷载。", "没有均布载荷，但另有力偶。",
    "右端同样被夹死。", "截面沿梁长方向逐步收窄。", "要考虑剪切引起的挠度。",
    "加载点偏离自由端。", "需要计入吊钩的重量。", "不用校核自由端挠度。",
    "两头都夹住。", "右侧用虎钳夹死。", "材料沿梁长分为三段。", "梁受到的外力并不止一个。",
    "力在端面上偏心作用。", "约束改为两边焊死。", "不能不采用分布力。",
])
def test_never_remove_an_active_condition(tail):
    assert parse_requirement(PROMPT + tail).blocked


@pytest.mark.parametrize("phrase", FIELDS[None])
def test_do_not_assign_non_beam_dimensions(phrase):
    for suggest in (False, True):
        draft = parse_requirement(phrase + "12 mm", suggest=suggest)
        assert draft.blocked and not draft.values


@pytest.mark.parametrize("phrase", ["支架的高度", "压头的宽度", "夹紧段长", "底座竖直高度"])
def test_other_part_never_fills_beam_even_if_numbers_agree(phrase):
    assert "不能作为梁的尺寸" in parse_requirement(PROMPT + phrase + "20mm").blocked
    with pytest.raises(ValueError, match="不能作为梁的尺寸"):
        parse_supplement(phrase + "20mm", dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("key", [key for key in FIELDS if key])
def test_field_coverage_and_abstention(key):
    """允许将来正确覆盖更多表达，但任何填写都必须具有正确的语义和量纲。"""
    counts = []
    for suggest in (False, True):
        hits = 0
        for phrase in FIELDS[key]:
            draft = parse_requirement(phrase + "1.2 cm", suggest=suggest)
            if draft.blocked or not draft.values:
                continue
            assert draft.values == {key: (12,) if key == "heights_mm" else 12}, phrase
            hits += 1
        counts.append(hits)
    minimum = {"length_mm": (2, 4), "width_mm": (1, 4),
               "heights_mm": (1, 2), "max_deflection_mm": (3, 5)}
    assert all(n >= threshold for n, threshold in zip(counts, minimum[key]))


def test_full_measurement_phrases_with_different_units():
    raw = ("左端固定的实心矩形悬臂梁，从夹持口量到最右端的距离为0.6m，右端竖直向下集中力50N，"
           "截面在水平方向量得2cm，截面在竖直方向量得20、30、40mm，E=200GPa，"
           "密度7850kg/m³，末端下移至多为500μm")
    draft = parse_requirement(raw, suggest=True)
    assert draft.complete() == parse_requirement(PROMPT).complete()
    assert set(draft.examples) == {key for key in FIELDS if key}


def test_distance_does_not_change_the_word_between_into_spacing():
    raw = PROMPT.replace("竖直高度可以选", "截面上下两侧之间距离为") + "不采用分布力，仅考虑该集中力。"
    assert parse_requirement(raw, suggest=True).complete() == parse_requirement(PROMPT).complete()


@pytest.mark.parametrize("length, height", [
    ("自由段沿轴向量得", "截面顺着载荷方向为"),
    ("梁的自由段沿着梁轴向测得", "横截面沿荷载方向的尺寸取"),
    ("悬臂梁自由段沿轴向测量为", "梁的截面沿着集中力的方向量得"),
])
def test_measurement_directions_are_not_force_directions(length, height):
    raw = PROMPT.replace("伸出", length).replace("竖直高度可以选", height)
    for suggest in (False, True):
        draft = parse_requirement(raw, suggest=suggest)
        assert draft.complete() == parse_requirement(PROMPT).complete()
        assert draft.sources["heights_mm"] == "20、30 或 40 mm"
    updates = parse_supplement(f"{length}0.6 m，{height}2 cm", dict.fromkeys(LABELS, ""))
    assert updates == {"length_mm": (600, "0.6 m"), "heights_mm": ((20,), "2 cm")}


@pytest.mark.parametrize("tail", [
    "自由段沿轴向量得50N", "自由段沿轴向量得60cm，另受轴向力。",
    "自由段沿轴向量得60cm并承受轴向力", "夹具自由段沿轴向量得60cm",
    "自由段沿轴向受力60N", "截面顺着载荷方向为50N",
    "截面沿荷载方向的尺寸为2cm，荷载水平。",
    "夹具截面顺着载荷方向为50N", "支架横截面沿着载荷方向的尺寸取20mm",
])
def test_measurements_do_not_exempt_force_or_other_part(tail):
    assert parse_requirement(tail).blocked
    with pytest.raises(ValueError):
        parse_supplement(tail, dict.fromkeys(LABELS, ""))


def test_section_measurement_does_not_confirm_loading():
    draft = parse_requirement("截面顺着载荷方向为1.2 cm")
    assert draft.values == {"heights_mm": (12,)}
    assert any("载荷方向" in q for q in draft.questions)
    assert any("受力位置" in q for q in draft.questions)
