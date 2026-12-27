"""多轮会话只改本次明确说明的内容，歧义时保持原表单。"""
import pytest

import local_llm
from demo import PROMPT
from dialogue import Dialogue, Frame, MAX_HISTORY, blank
from intake import DENSITY, FORCE, HEIGHTS, LABELS, LENGTH, LIMIT, MODULUS, WIDTH, manual_value


@pytest.fixture
def chat():
    return Dialogue(Frame(dict(zip(LABELS, ["600", "20", "20, 30, 40", "50", "200000", "7850", "0.5"],
                                    strict=True)), dict.fromkeys(LABELS, "示例")))


def test_step_by_step_starts_empty_and_keeps_conditions():
    chat = Dialogue(blank())
    for phrase, key in zip(["60 cm", "20 mm", "20、30 或 40 mm", "50 N", "200 GPa", "7850 kg/m³", "0.5 mm"],
                           LABELS, strict=True):
        assert chat.current.missing[0] == key
        chat.send(phrase)
        assert chat.current.fields[key] and not chat.current.paused
    assert chat.current.questions
    chat.send("左端固定，右端竖直向下集中力，实心矩形悬臂梁")
    assert not chat.current.questions and not chat.current.missing
    chat.undo()
    assert chat.current.questions


def test_target_then_unit_then_undo(chat):
    initial = chat.current
    assert "哪一项" in chat.send("改为 25")
    assert "单位" in chat.send("宽度")
    assert chat.current.paused and chat.current.fields == initial.fields
    assert "25.0 mm" in chat.send("毫米")
    assert not chat.current.paused and chat.current.sources[WIDTH].startswith("对话第 3 轮")
    chat.undo()
    assert chat.current.paused and chat.current.need.key == WIDTH
    chat.send("cm")
    assert chat.current.fields[WIDTH] == "250.0"


def test_followup_only_after_single_edit(chat):
    chat.send("把梁长调到 70cm，其余保持不变")
    chat.send("再改成 0.65 m")
    assert chat.current.fields[LENGTH] == "650.0"
    chat.send("宽改成25mm，载荷增加10N")
    assert chat.current.fields[WIDTH] == "25.0" and chat.current.fields[FORCE] == "60.0"
    assert "没有唯一" in chat.send("再改成30 mm")
    assert chat.current.paused
    chat.send("撤回")
    chat.send("撤销上一步")
    assert chat.current.fields[LENGTH] == "650.0" and chat.current.fields[FORCE] == "50"


@pytest.mark.parametrize("message,key,expected", [
    ("把上限收紧到 200 μm", LIMIT, .2), ("挠度上限减少 0.2 mm", LIMIT, .3),
    ("把长度加长 10 cm", LENGTH, 700), ("宽度加 0.2 cm", WIDTH, 22),
    ("载荷改成0.12 kN", FORCE, 120), ("载荷改为 1e2 N", FORCE, 100),
    ("弹性模量换成70GPa", MODULUS, 70000), ("密度改为2.7 g/cm³", DENSITY, 2700),
    ("候选高度换成 2cm、25mm、0.04m", HEIGHTS, (20, 25, 40)),
    ("增加到 90 N", FORCE, 90), ("高度改为 20, 30, 50 mm", HEIGHTS, (20, 30, 50)),
    ("新增候选高度 35 mm", HEIGHTS, (20, 30, 40, 35)),
    ("去掉候选高度 3 cm", HEIGHTS, (20, 40)),
])
def test_exact_changes(chat, message, key, expected):
    before = chat.current
    answer = chat.send(message)
    assert not chat.current.paused, answer
    assert manual_value(key, chat.current.fields[key]) == expected
    for other in LABELS.keys() - {key}:
        assert chat.current.fields[other] == before.fields[other]
        assert chat.current.sources[other] == before.sources[other]


@pytest.mark.parametrize("message", [
    "把宽改成 25 mm，力改成 80 kg", "把宽改成 25 mm，力改成 80 mm",
    "宽 25 mm，换个材料", "改成 12 mm", "载荷加倍", "长度改成 60 cm 的一半",
    "另加一个集中力20 N", "载荷改成80 N，另外还有均布载荷", "右端也要固定",
    "宽度减 20mm", "挠度上限减少 0.6 mm", "宽度25mm，宽度26mm",
    "不要把高度改成20mm", "长度改为-50 cm", "梁长 60 cm，载荷改为 10",
    "新增候选高度 30mm", "删除高度 50mm", "去掉高度20、30、40 mm",
    "截面宽度改成2 cm可以吗", "梁长改为 25 mm？", "挠度小于0.2mm",
    "梁长改为 30+50mm", "上一组的宽改为 30mm", "孔的宽度改成2mm", "改为 1e4096 mm",
    "改单个尺寸" * 150, "宽度改为3²mm", "5 公斤", "载荷改为 50 牛米",
])
def test_reject_or_ask_without_partial_update(chat, message):
    before = chat.current
    reply = chat.send(message)
    assert chat.current.paused and chat.current.fields == before.fields, reply
    assert chat.current.sources == before.sources
    chat.undo()
    assert chat.current == before


def test_vague_request_and_material_change(chat):
    assert "最终数值" in chat.send("宽度再大一点")
    chat.send("25mm")
    assert chat.current.fields[WIDTH] == "25.0"
    before = chat.current
    chat.send("把材料换成铝合金")
    assert chat.current.missing == [MODULUS, DENSITY]
    assert MODULUS not in chat.current.sources and DENSITY not in chat.current.sources
    chat.undo()
    assert chat.current == before
    chat.send("换成铝合金")
    question = chat.send("70 GPa")
    assert "密度" in question and "kg/m³" in question and "7850" not in question
    chat.send("2700 kg/m³")
    assert chat.current.fields[MODULUS] == "70000.0" and chat.current.fields[DENSITY] == "2700.0"
    assert chat.current.fields[WIDTH] == "25.0" and not chat.current.paused


def test_new_problem_is_isolated_and_undoable(chat):
    before = chat.current
    chat.send("新题：长度450mm，宽度30mm")
    assert chat.current.missing == [HEIGHTS, FORCE, MODULUS, DENSITY, LIMIT]
    assert chat.current.questions
    chat.undo()
    assert chat.current == before
    fresh = Dialogue(blank())
    fresh.send(PROMPT)
    assert not fresh.current.missing and not fresh.current.questions


def test_never_call_model_for_simple_or_unsafe_input(chat, monkeypatch):
    monkeypatch.setattr(local_llm, "installed", lambda: True)
    def fail(_):
        pytest.fail("不应进行推理")
    monkeypatch.setattr(local_llm, "infer", fail)
    for text in ["把载荷改成 90N", "改成25 mm", "夹具的宽度 2 mm", "末端追加均布载荷 20 N"]:
        chat.send(text, use_ai=True)
    assert chat.current.fields[FORCE] == "90.0"


def test_qwen_gets_context_without_transcript(chat, monkeypatch):
    chat.send("把宽度改成 28.5 mm")
    seen = []
    def infer(data):
        seen.append(data)
        return "55 cm=L"
    monkeypatch.setattr(local_llm, "installed", lambda: True)
    monkeypatch.setattr(local_llm, "infer", infer)
    text = "露在夹具外面的那一段改成 55 cm"
    chat.send(text)
    assert not seen and chat.current.paused
    chat.undo()
    chat.send(text, use_ai=True)
    assert "水平宽度" in str(seen[0]["context"]) and "28.5" not in str(seen[0])
    assert chat.current.fields[LENGTH] == "550.0" and "Qwen" in chat.current.sources[LENGTH]
    before = chat.current
    chat.send(text.replace("55", "65"), use_ai=True)
    assert chat.current.paused and chat.current.fields == before.fields


def test_history_has_a_bound(chat):
    for n in range(1, 21):
        chat.send(f"载荷改为{n} N")
    assert len(chat.turns) == MAX_HISTORY and chat.turns[-1].number == 20
    for _ in range(20):
        chat.undo()
    assert float(chat.current.fields[FORCE]) == 20 - MAX_HISTORY


@pytest.mark.parametrize("message", ["不超过80 N", "≤ 30mm", "不得大于90N", "力不超过80 N", "宽5公斤"])
def test_unqualified_bounds_cannot_set_force_or_dimension(chat, message):
    old = chat.current
    chat.send(message)
    assert chat.current.paused and not chat.current.need
    assert chat.current.fields == old.fields


@pytest.mark.parametrize("reply,expected", [("N", 60), ("10 N", 60), ("0.02 kN", 70)])
def test_unit_clarification_keeps_the_relative_operation(chat, reply, expected):
    assert "变化量" in chat.send("载荷增加 10")
    assert chat.current.paused and chat.current.fields[FORCE] == "50"
    chat.send(reply)
    assert not chat.current.paused and float(chat.current.fields[FORCE]) == expected
    chat.send("长度改小一点")
    chat.send("45 cm")
    assert float(chat.current.fields[LENGTH]) == 450
    chat.send("最大下挠改为0.3mm")
    assert float(chat.current.fields[LIMIT]) == .3
