"""完整输入中只改变一个条件，检查是否被静默忽略。"""
import pytest

from demo import EXAMPLE, HEIGHTS_MM, PROMPT
from intake import FORCE, HEIGHTS, LABELS, LENGTH, LIMIT, Inputs, parse_requirement, parse_supplement

REFERENCE = Inputs(EXAMPLE, HEIGHTS_MM, 0.5)


@pytest.mark.parametrize("old,new", [
    ("50 N", "50 N米"), ("50 N", "0.05 kN厘米"), ("50 N", "50 N秒"),
    ("50 N", "50 牛顿厘米"), ("50 N", "50 N 的两倍"),
    ("60 cm", "60 cm 的一半"), ("60 cm", "60cm对半"),
    ("60 cm", "60 cm 的三分之一"), ("60 cm", "60 cm +"),
    ("60 cm", "60cm～"), ("60 cm", "60厘米-"), ("60 cm", "60cm％"),
    ("0.5 mm", "0.4 mm（不含等于）"), ("0.5 mm", "0.4 mm以下不含"),
    ("0.5 mm", "0.4 mm以下且不含本数"), ("0.5 mm", "0.4 mm（开区间）"),
])
def test_refuse_modified_quantities_before_tagging(old, new):
    text = PROMPT.replace(old, new)
    assert text != PROMPT
    draft = parse_requirement(text, model=lambda _: pytest.fail("不能把已知歧义交给标注器"))
    assert draft.blocked and not draft.values
    with pytest.raises(ValueError):
        parse_supplement(text, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("phrase", [
    "用质量最重的那种", "选最重的", "优先选最便宜的", "成本最低", "只求最大刚度",
    "选下挠最小的", "选挠度最小的那根", "最小化应力", "优先考虑价格", "要刚度最大",
    "应力也不能超限", "应力也要达标", "应力必须小于材料屈服极限", "必须通过强度验算", "按安全系数选型",
    "密度沿梁长方向不变，力沿梁长方向", "材料沿梁长方向均匀，固定端允许转动",
    "质量不能超过原来的上限", "同时要限制质量", "按刚度和强度共同决定", "考虑挠度和强度双重约束",
    "固定端有柔度", "右端放在支架上", "自由端还要支撑", "右端用螺丝锁死", "固定端允许转动",
    "固定端还可以滑动", "材料沿长度变化", "梁的材料不均匀", "变密度", "弹性模量沿梁长方向逐渐变化",
    "截面有倒角", "截面上打孔", "有贯穿孔", "截面是实心圆", "向下的力取消", "高度不限于上面三种",
    "上限可以放宽", "竖向还有一股外力", "荷载不止一处",
])
def test_different_objective_or_model_blocks_all_entry_points(phrase):
    def unexpected(_):
        pytest.fail("工况冲突时不应向适配器发送请求")

    for model in (None, unexpected):
        draft = parse_requirement(PROMPT + phrase, model=model)
        assert draft.blocked
        with pytest.raises(ValueError):
            draft.complete()
    with pytest.raises(ValueError):
        parse_supplement("宽2cm，" + phrase, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("phrase", [
    "下挠达标后选质量最小的", "要最轻的一种", "质量越小越好", "只列出最大弯曲正应力",
    "材料沿长度均匀", "密度沿梁长方向不变", "材料沿梁长方向均匀", "固定端完全夹紧", "不考虑剪切变形",
])
def test_compatible_selection_and_uniform_material(phrase):
    assert parse_requirement(PROMPT + phrase).complete() == REFERENCE


@pytest.mark.parametrize("phrase", [
    "不得少于", "不能少于", "要比", "不应大于或等于", "不得超过或等于", "一定等于",
    "只能是", "恰为", "等于",
])
def test_reject_lower_bound_or_exact_displacement(phrase):
    assert parse_requirement(PROMPT.replace("不超过", phrase)).blocked


@pytest.mark.parametrize("phrase", [
    "不建议用", "原来是", "之前为", "增加", "再加", "要减少", "比原先多", "暂定", "估计为",
])
def test_review_deltas_and_provisional_values(phrase):
    with pytest.raises(ValueError):
        parse_requirement(PROMPT.replace("伸出", "伸出" + phrase)).complete()


@pytest.mark.parametrize("direction", ["向下或偏斜", "不一定向下", "不再向下", "未必向下"])
def test_uncertain_direction(direction):
    assert parse_requirement(PROMPT.replace("向下", direction)).blocked


@pytest.mark.parametrize("phrase", ["上限等于", "小于等于", "不得大于", "不应超过", "允许等于但不超过"])
def test_still_allow_defined_limit(phrase):
    assert parse_requirement(PROMPT.replace("不超过", phrase)).complete() == REFERENCE


@pytest.mark.parametrize("phrase", [
    "长度不要", "挠度上限取消", "不需要考虑挠度", "不限挠度", "无需考虑挠度", "没有挠度要求",
    "载荷撤销", "不考虑集中力", "载荷取零", "高度改成连续可选", "宽度待确认", "允许挠度待确认",
    "上面参数仅供参考", "力按支架重量计算", "材料换铝", "受力点待确认", "力的方向还没定",
    "右端另有弹簧", "还有水平分力", "施加大小相同的另一股力", "另有相同大小的集中载荷",
    "还要加一股同样的力", "各有一股力", "载荷沿梁长度均匀", "上限必须严格满足", "等于也不达标",
    "达到上限也算不合格", "超过上限也可以", "可以略微超过上限", "不允许出现等于上限的情况",
    "要按强度来筛选", "未要求忽略自重",
    "右端还需固定", "右侧加支撑", "右侧再设支点", "左端未夹紧", "自由端不施加力",
    "施力点在根部", "力在靠近自由端处", "作用在梁端以外", "另加同等大小的力",
    "还有同样大小的力", "实际有两支集中力", "不应当忽略自重", "需满足应力要求",
    "质量要小于上限", "低于上限才合格", "达到上限不算通过", "必须小于上限", "不得达到限制",
    "候选高度都要减去一半", "宽度增加五毫米", "挠度上限再降一点", "长度改成六百毫米",
    "宽度不是二十毫米", "不是一个实心矩形", "采用方钢管", "采用三角截面",
    "长度取一米", "再加上一个相同的力", "实际用六十毫米", "别按这个数字",
])
def test_additional_qualifiers_cannot_be_ignored(phrase):
    assert parse_requirement(PROMPT + phrase).blocked
    with pytest.raises(ValueError):
        parse_supplement("宽2cm，" + phrase, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("old,change", [
    ("60 cm", "60cm×"), ("60 cm", "60cm±"), ("60 cm", "60cm至"),
    ("60 cm", "60cm上下"), ("60 cm", "60cm多一点"), ("60 cm", "60厘米或以上"),
    ("50 N", "50N乘米"), ("50 N", "50N.m"), ("50 N", "50牛顿秒"),
    ("50 N", "50牛顿千克"), ("50 N", "50 N或更多"), ("50 N", "50 N正负"),
    ("0.5 mm", "0.5mm为最小值"), ("0.5 mm", "0.5 mm且必须更小"),
])
def test_units_and_ranges_in_otherwise_complete_input(old, change):
    draft = parse_requirement(PROMPT.replace(old, change))
    with pytest.raises(ValueError):
        draft.complete()


@pytest.mark.parametrize("old,change", [
    ("50 N", "0.05千牛顿"), ("60 cm", "0.6米"), ("0.5 mm", "500微米"),
    ("7850 kg/m³", "7850千克/立方米"), ("200 GPa", "200吉帕"),
    ("20、30 或 40 mm", "2、3、4公分"),
])
def test_chinese_units_are_not_number_words(old, change):
    assert parse_requirement(PROMPT.replace(old, change)).complete() == REFERENCE


@pytest.mark.parametrize("phrase", [
    "右端也固定", "右侧固支", "左端是自由端", "左端并不固支", "左右两头都固定",
    "左端固定，右端加滚轮支座", "在固定端施加集中力", "距自由端10厘米加载",
    "载荷施于梁中央", "作用点离左端半米", "悬臂梁腰部受力",
    "受力方向朝斜下方", "沿水平方向施力", "沿轴线拉伸", "侧向力", "斜着向下",
    "力朝正上方", "载荷方向并不是竖直向下", "力由下往上", "向下偏左", "斜向下",
    "宽度沿竖直方向", "高度是水平的", "截面旋转90度", "薄壁矩形管", "箱形截面",
    "不是实心的矩形", "圆钢", "变厚度", "叠加线荷载", "均匀分布的载荷",
    "再施加一个集中力", "两股向下的力", "还有一个向下的点载荷", "端部有扭转",
    "同时承受压力和剪力", "计入梁自身重量", "不能忽略自重", "考虑梁的自重",
    "交变载荷", "疲劳载荷", "周期性载荷", "校核强度", "应力不得超标",
    "其实左边没固定", "右端也必须固定", "自由端也需要固定", "不允许右端自由", "固定端不是左端",
    "实际载荷是在距左边三分之一处", "右端并不受力", "作用点改到根部", "加载点移到梁的根部",
    "加上另一股力", "还有一处集中力", "同时有两个集中载荷", "另外有横向力", "两处点荷载",
    "下挠不可以等于上限", "挠度不得取到上限", "上限值不能取", "等号不算", "材料改成铝",
    "宽度翻一番", "高度都加倍", "密度不要采用原值", "改用另一种材料", "竖直高度不得超过上面数值",
])
def test_incompatible_even_with_complete_prompt(phrase):
    draft = parse_requirement(PROMPT + phrase)
    assert draft.blocked and not draft.values, phrase
    with pytest.raises(ValueError):
        parse_supplement("宽2cm，" + phrase, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("old,new", [
    ("竖直向下", "垂直朝下"), ("左端固定", "左边固支"),
    ("实心矩形", "截面为矩形的实心"), ("右端竖直向下受 50 N 的集中力", "50牛的集中力竖直向下作用在自由端"),
    ("右端竖直向下受 50 N 的集中力", "自由端施加50N的竖直向下点载荷"),
    ("右端竖直向下受 50 N 的集中力", "右端受力，方向竖直向下，大小为0.05kN"),
    ("伸出", "悬臂长度为"), ("不超过", "不得大于"), ("不超过", "不能高于"),
    ("不超过", "至多为"), ("不超过", "控制在"), ("20、30 或 40", "20、30 和 40"),
    ("左端固定", "左端固定，不计梁的自重"), ("左端固定", "左端固定，无均布载荷"),
    ("左端固定", "左端固定，不考虑自重和扭矩"), ("右端", "自由端"),
    ("不超过", "可以等于但不超过"),
    ("左端固定", "左端固定，不考虑自重和剪切变形"), ("左端固定", "左端固定，不计入自重"),
])
def test_supported_paraphrase(old, new):
    assert old in PROMPT
    assert parse_requirement(PROMPT.replace(old, new)).complete() == REFERENCE


@pytest.mark.parametrize("suffix", [
    "挠度必须达到0.5mm", "挠度应等于0.5mm", "挠度不少于0.5mm", "挠度不得低于0.5mm",
    "挠度不小于等于0.5mm", "挠度0.5mm起", "挠度≥0.5mm", "挠度不超出0.5mm以上",
    "挠度不能小于0.5mm", "挠度≠0.5mm", "长度不是600mm", "宽度不要20mm",
    "高度20至40mm", "高度20~40mm", "高度20-40mm", "长600mm±1mm",
    "力值50牛米", "力值50牛·米", "力值50N mm", "力值50N / cm", "载荷50N每米",
])
def test_unsafe_number_meaning(suffix):
    draft = parse_requirement(suffix)
    assert draft.blocked or draft.issues.keys() == LABELS.keys(), draft
    with pytest.raises(ValueError):
        parse_supplement(suffix, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("phrase,key", [
    ("长60cm，换算成60mm", LENGTH), ("长度为60cm，相当于0.06米", LENGTH),
    ("集中力50N（也就是0.5千牛）", FORCE), ("高度20、30mm，高度20、40mm", HEIGHTS),
    ("下挠上限0.5mm，又说最大挠度0.2mm", LIMIT),
])
def test_conflict_is_local(phrase, key):
    draft = parse_requirement("宽2cm，" + phrase)
    assert not draft.blocked and "冲突" in draft.issues[key]
    assert key not in draft.values and key not in draft.sources
    assert draft.values == {"width_mm": 20}


@pytest.mark.parametrize("load,missing", [
    ("自由端受50N，图纸向下为正", "方向"), ("右端加载50N，屏幕向下", "方向"),
    ("右端承受50N，向下为正方向", "方向"), ("右端受力50N，向下是挠度正方向", "方向"),
    ("向下受力50N，测量位置在自由端", "位置"), ("集中力50N向下，位移位置在右端", "位置"),
    ("右端加载50N，梁的自由端向下移动", "方向"), ("自由端受50N，Z坐标向下", "方向"),
    ("向下集中力50N", "位置"), ("自由端受50N的集中力", "方向"),
    ("自由端受50N的集中力，向下挠度有限", "方向"),
    ("自由端无载荷，向下集中力50N", "位置"),
    ("右端自由，集中力50N向下", "位置"),
])
def test_cannot_infer_missing_load_condition(load, missing):
    draft = parse_requirement(PROMPT.replace("右端竖直向下受 50 N 的集中力", load))
    assert draft.blocked or any(missing in q for q in draft.questions)
    with pytest.raises(ValueError):
        draft.complete()


@pytest.mark.parametrize("phrase", [
    "两端都被固定", "固定端在右边", "悬臂梁固定在右端", "右固左自由", "左端竖直向下受力",
    "载荷作用在梁长的一半处", "自由端附近受力", "分布式载荷", "载荷沿梁长均匀分布",
    "载荷成三角分布", "还要加一个力", "两个点载荷", "另有集中荷载", "端部偶矩",
    "同时考虑重力", "不忽略梁的自重", "宽度方向竖直", "矩形空腹梁", "槽钢",
    "强度也要满足", "应力限制", "宽20毫米平方", "高度20、30、40mm以上",
    "高度20、30或40mm左右", "另有五公斤的重物", "方向待定", "长度未知", "高度改成原来的一半",
])
def test_late_qualifier_prevents_confirmation(phrase):
    with pytest.raises(ValueError):
        parse_requirement(PROMPT + phrase).complete()


@pytest.mark.parametrize("phrase", [
    "不需要考虑自重", "自重忽略不计", "不考虑均布载荷和自重", "不考虑剪力",
    "忽略梁的自重、扭矩和剪切变形", "不计入自重，不考虑均布载荷",
])
def test_exclusion_does_not_hide_next_condition(phrase):
    assert parse_requirement(PROMPT + phrase).complete() == REFERENCE
    assert parse_requirement(PROMPT + phrase + "，另加扭矩").blocked


def test_every_field_order():
    """七项的 5040 种顺序都必须与手算输入一致。"""
    from itertools import permutations

    fields = ("L=60cm", "宽20mm", "候选高度2、3、4cm", "50牛顿的集中力朝下作用在自由端",
              "E=200000N/mm²", "ρ=7.85g/cm³", "自由端下挠不得大于500μm")
    for order in permutations(fields):
        raw = "左端固支的实心矩形梁，" + "；".join(order)
        draft = parse_requirement(raw)
        assert not (draft.questions or draft.blocked or draft.issues), (raw, draft)
        assert draft.complete() == REFERENCE, raw


@pytest.mark.parametrize("load", [
    "自由端向下50N↑", "右端向下50N，另有同样的力", "右端向下50N，左端向下也受同样的力",
    "右端向下50N，且考虑梁本身的重量", "右端向下50N，集中力不作用在自由端",
    "右端向下50N，第二个力大小相同", "右端向下5²N", "右端向下50牛顿/平方米",
    "右端向下50千牛顿/平方厘米", "右端向下50牛顿每秒", "右端受50N水平向下的力",
    "右端竖直向下受50N，不受集中力",
])
def test_load_must_not_be_truncated(load):
    with pytest.raises(ValueError):
        parse_requirement(PROMPT.replace("右端竖直向下受 50 N 的集中力", load)).complete()


@pytest.mark.parametrize("load", [
    "自由端50N，竖直向下", "自由端加载50N，方向为竖直向下", "集中力50N向下，位置在右端",
    "末端垂直往下施加50牛顿", "自由端50 N↓", "受50N集中力，方向向下，位置在自由端",
])
def test_additional_load_phrasings(load):
    assert parse_requirement(PROMPT.replace("右端竖直向下受 50 N 的集中力", load)).complete() == REFERENCE


@pytest.mark.parametrize("value", ["0 .2mm", "0. 2mm", "1 e 2 mm", "1 m m", "2 0μm", "0.2mm，宽30mm"])
def test_history_requires_one_unbroken_quantity(value):
    assert parse_requirement("将上一组的下挠限值调整为 " + value, REFERENCE).blocked


def test_history_with_spaces_preserves_other_fields():
    draft = parse_requirement("请 将 上一组 的 下挠 限值 调整为 2e2 μm 。", REFERENCE)
    assert draft.complete().values() == {**REFERENCE.values(), LIMIT: 0.2}


@pytest.mark.parametrize("text", [
    "右端夹持", "两端约束", "作用点在左端", "槽形截面", "不含等号", "不允许相等", "向\u200b上",
])
def test_unsupported_qualifier(text):
    assert parse_requirement(PROMPT + text).blocked


def test_repeated_force_label_requires_explicit_equivalence():
    assert parse_requirement("集中力0.05kN，即F=50N").values[FORCE] == 50
    assert "冲突" in parse_requirement("集中力0.05kN，即集中力5N").issues[FORCE]
    assert parse_requirement("集中力50N，宽20mm，即F=50N").blocked
    assert parse_requirement("集中力50N，另一个集中力50N").blocked


def test_negated_restatement_cannot_confirm_same_value():
    from itertools import product

    fields = [("长度", "60 cm"), ("宽度", "20 mm"), ("高度", "20、30、40 mm"),
              ("密度", "7850 kg/m³"), ("弹性模量", "200 GPa"), ("挠度上限", "0.5 mm")]
    negations = ["不对", "不要", "不是", "并非", "不该是", "不应为", "不能用", "不能取",
                 "应排除", "不再是", "不能为", "绝不是", "不要用", "不要采用", "不等于", "≠"]
    for (label, value), negation in product(fields, negations):
        phrase = label + negation + value
        assert parse_requirement(PROMPT + phrase).blocked, phrase
        with pytest.raises(ValueError):
            parse_supplement(phrase, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("suffix", ["有误", "是错误的", "不对", "作废", "不采用", "不要了"])
def test_retraction_after_quantity(suffix):
    assert parse_requirement(PROMPT + "宽20mm" + suffix).blocked


@pytest.mark.parametrize("sentence,missing", [
    ("向下集中力50N自由端下挠≤0.5mm", ["位置"]),
    ("向下集中力50N\n自由端挠度≤0.5mm", ["位置"]),
    ("自由端挠度≤0.5mm 在向下50N的力下", ["位置"]),
    ("作用50N集中力时自由端向下最大位移≤0.5mm", ["位置", "方向"]),
    ("自由端施加50N，梁向下弯曲，挠度上限0.5mm", ["方向"]),
    ("自由端受50N，高度方向向下，挠度≤0.5mm", ["方向"]),
    ("自由端施加50N，方向自上而下，挠度≤0.5mm", []),
])
def test_displacement_is_not_load_evidence(sentence, missing):
    draft = parse_requirement("实心矩形悬臂梁，长60cm，宽2cm，高20、30、40mm，E=200GPa，密度7850kg/m³，" + sentence)
    assert not draft.blocked and not draft.issues
    assert len(draft.questions) == len(missing)
    for word, question in zip(missing, draft.questions):
        assert word in question
    if missing:
        with pytest.raises(ValueError):
            draft.complete()
    else:
        assert draft.complete() == REFERENCE


@pytest.mark.parametrize("phrase", [
    "不沿−Z方向", "并非沿Z轴负向", "不是沿负z轴", "沿−Z方向的反向", "沿−Z正方向",
    "沿−Z偏斜", "沿−Z偏右", "载荷方向不沿-Z", "沿z轴负向偏转30°",
    "沿+Z方向施力", "载荷方向为Z轴正向", "施力方向改为负Y轴", "沿X轴加载",
    "力沿Y轴负方向", "力沿截面宽度方向", "集中力反向", "集中力垂直纸面",
    "受力与水平面成30度", "沿梁长方向施力", "力的方向为水平", "集中力与竖直方向夹角为30度",
    "载荷方向是＋ｚ", "载荷沿−X", "Y轴方向加载", "力指向正Z轴", "沿负x方向施力",
])
def test_conflicting_axis(phrase):
    draft = parse_requirement(PROMPT + phrase)
    assert "方向" in draft.blocked and not draft.values
    with pytest.raises(ValueError, match="方向"):
        parse_supplement("宽2cm，" + phrase,dict.fromkeys(LABELS,""))


@pytest.mark.parametrize("direction", ["沿−Z方向","沿负z轴","沿Z轴负向","沿 Z 负方向","由上往下"])
def test_supported_axis(direction):
    assert parse_requirement(PROMPT.replace("竖直向下", direction)).complete() == REFERENCE


def test_axis_label_does_not_establish_direction():
    draft = parse_requirement(PROMPT.replace("竖直向下", "") + "位移沿−Z方向。")
    assert any("方向" in question for question in draft.questions)


@pytest.mark.parametrize("old,bad,key", [
    ("60 cm", "60 m m", LENGTH), ("60 cm", "60 Mm", LENGTH),
    ("60 cm", "60 m cm", LENGTH), ("50 N", "50 N kN", FORCE),
    ("200 GPa", "200 mpa", "e_mpa"), ("200 GPa", "200 mPA", "e_mpa"),
    ("200 GPa", "200 N/Mm²", "e_mpa"), ("7850 kg/m³", "7850 kg/M³", "density_kg_m3"),
    ("7850 kg/m³", "7.85 g/cM³", "density_kg_m3"), ("0.5 mm", "0.5 Mm", LIMIT),
])
def test_ambiguous_units(old, bad, key):
    text = PROMPT.replace(old, bad)
    draft = parse_requirement(text)
    assert draft.blocked or key in draft.issues
    with pytest.raises(ValueError):
        draft.complete()
    with pytest.raises(ValueError):
        parse_supplement(text, dict.fromkeys(LABELS, ""))
    if key == LIMIT:
        assert parse_requirement("上一组挠度上限=" + bad, REFERENCE).blocked


@pytest.mark.parametrize("phrase", [
    "改用上面的两倍", "力再乘两倍", "循环加载", "受扭", "再叠加推力", "力作用在自由端以内",
])
def test_unsupported_additions(phrase):
    assert parse_requirement(PROMPT + phrase).blocked
    with pytest.raises(ValueError):
        parse_supplement("宽度 2 cm，" + phrase, dict.fromkeys(LABELS, ""))


@pytest.mark.parametrize("number,unit", [
    ("0.168749999999999999", "mm"), ("0.399999999999999999", "mm"),
    ("0.000399999999999999999", "m"), ("399.999999999999999", "μm"),
    ("0.4" + "0"*38 + "1", "mm"),
])
def test_limit_preserves_decimal_intent(number, unit):
    text = f"{number} {unit}"
    draft = parse_requirement(PROMPT.replace("0.5 mm", text))
    assert LIMIT not in draft.values and "精度" in draft.issues[LIMIT]
    with pytest.raises(ValueError, match="精度"):
        parse_supplement("挠度上限" + text, dict.fromkeys(LABELS, ""))
    assert "精度" in parse_requirement("上一组挠度上限=" + text, REFERENCE).blocked


def test_distinct_width_not_silently_merged():
    draft = parse_requirement("宽20mm，宽20.0000000000000001mm")
    assert "width_mm" not in draft.values and "精度" in draft.issues["width_mm"]


@pytest.mark.parametrize("text", ["0.40000000000000000000 mm", "400.0000 μm", "4e-4 m"])
def test_exact_trailing_zeros(text):
    assert parse_requirement(PROMPT.replace("0.5 mm", text)).complete().max_deflection_mm == .4


@pytest.mark.parametrize("phrase", [
    "另一个集中力", "再加一个竖直向下的力", "另施加向下的力", "动态载荷", "脉冲载荷",
    "力随时间变化", "载荷反复变化", "力为峰值", "截面有孔", "开孔", "弹簧支承",
    "支撑在中部", "要求考虑剪切变形", "材料非线性", "大挠度", "考虑热膨胀",
    "弹性模量下降一半", "力要减少一半", "力除以二", "长度增加百分之十",
    "挠度不允许等于上限", "挠度0.5mm为下限", "挠度0.5mm或以上",
    "挠度0.5mm（不含）", "挠度0.5mm（不包含等号）", "挠度0.5mm以内，不可等于",
    "高度20、30或40mm之间", "长度60ⅿ", "宽②⓪mm",
])
def test_model_scope_and_late_constraints(phrase):
    assert parse_requirement(PROMPT + phrase).blocked
    with pytest.raises(ValueError):
        parse_supplement("宽度 2 cm，" + phrase, dict.fromkeys(LABELS, ""))


def test_excluding_shear_is_supported_but_double_negative_is_not():
    assert parse_requirement(PROMPT + "忽略剪切变形和自重").complete() == REFERENCE
    assert parse_requirement(PROMPT + "不能忽略剪切变形").blocked
