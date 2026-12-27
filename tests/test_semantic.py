"""模拟本地模型与命令行回放。无外部服务、无需可选依赖。"""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from beam import compare
from demo import PROMPT, review
from intake import (
    DENSITY, FORCE, HEIGHTS, LABELS, LENGTH, LIMIT, MODULUS, WIDTH,
    model_request, parse_requirement,
)
from report_check import verify_bundle
from semantic import MAX_ITEMS, MAX_REPLY, VERSION


ALTERNATE = PROMPT.replace("伸出", "从夹具到尖端的距离为")
TAGS = [LENGTH, FORCE, WIDTH, HEIGHTS, HEIGHTS, HEIGHTS, MODULUS, DENSITY, LIMIT]
REFERENCE = parse_requirement(PROMPT).complete()


@pytest.mark.parametrize("grouped", [False, True])
def test_nearest_holdout(grouped):
    from local_tags import EXAMPLES, TRAINING, evaluate, nearest
    correct, abstained, rejected, mistakes = evaluate(grouped=grouped)
    assert not mistakes and rejected == len(EXAMPLES[None])
    assert correct > 0 and correct + abstained + rejected == len(TRAINING)
    for key, phrase, _ in TRAINING:
        prediction = nearest(phrase)
        assert (prediction[0] if prediction else None) == key


def test_nearest_four_dimensions_in_combination():
    from itertools import product
    from local_tags import EXAMPLES

    variants = {
        LENGTH: ("从夹具到尖端的距离为", "从夹持面至末端的距离", "从固定面到自由端的距离为", "根部到末端的距离取"),
        WIDTH: ("截面水平尺寸为", "矩形横向尺寸", "截面左右两侧的间距", "横截面水平边尺寸取"),
        HEIGHTS: ("截面竖直尺寸可选为", "矩形竖向尺寸", "截面上下两侧的间距", "横截面竖直边尺寸取"),
        LIMIT: ("自由端的下沉不得超过", "末端下沉最多为", "尖端允许下沉量为", "末端允许下沉量为"),
    }
    for key, phrases in variants.items():
        assert set(phrases).isdisjoint(EXAMPLES[key])
    for length, width, heights, limit in product(*variants.values()):
        text = (f"左端固定的实心矩形悬臂梁，{length}0.6米，右端向下集中力50N，{width}2cm，"
                f"{heights}20、30、40mm，E=200GPa，密度7850kg/m³，{limit}500μm")
        assert parse_requirement(text).blocked
        draft = parse_requirement(text, suggest=True)
        assert draft.complete() == REFERENCE, text
        assert draft.assisted == variants.keys() == draft.examples.keys()
        for key in variants:
            assert draft.examples[key] in EXAMPLES[key] and "近邻建议" in draft.origin(key)


@pytest.mark.parametrize("phrase", [
    "夹具自身的尺寸", "截面尺寸", "夹具到尖端的距离偏差", "孔的水平尺寸", "截面水平尺寸范围",
    "截面水平尺寸不是", "截面竖直尺寸误差", "截面水平和竖直尺寸", "截面左侧的尺寸",
    "末端实际下沉量", "自由端下沉量", "尖端不允许下沉量", "末端下沉最少", "根部到末端的距离偏大",
])
def test_nearest_can_abstain(phrase):
    from local_tags import nearest
    assert nearest(phrase) is None
    with pytest.raises(ValueError):
        parse_requirement(PROMPT.replace("伸出", phrase), suggest=True).complete()


def test_nearest_preserves_rules_and_review():
    assert not parse_requirement(PROMPT, suggest=True).assisted
    assert parse_requirement(ALTERNATE + "两端简支", suggest=True).blocked
    assert parse_requirement(ALTERNATE + "长度600 mm", suggest=True).blocked
    assert parse_requirement(ALTERNATE.replace("60 cm", "60"), suggest=True).issues[LENGTH]
    assert parse_requirement(ALTERNATE.replace("50 N", "5 公斤"), suggest=True).questions
    assert parse_requirement(ALTERNATE.replace("竖直向下", ""), suggest=True).questions
    with pytest.raises(ValueError, match="只能选择一种"):
        parse_requirement(ALTERNATE, suggest=True, model=lambda _: "")


def response(request, tags=TAGS):
    data = json.loads(request)
    return {
        "version": VERSION,
        "request_id": data["schema"]["properties"]["request_id"]["const"],
        "items": [{"source": value, "field": tag}
                  for value, tag in zip(data["quantities"], tags, strict=True)],
    }


def mock_model(tags):
    return lambda request: json.dumps(response(request, tags))


@pytest.mark.parametrize("raw, expected", [
    ("自由段沿轴向量得1.2 cm", LENGTH),
    ("截面顺着载荷方向为1.2 cm", HEIGHTS),
])
def test_direction_measurements_require_model_agreement(raw, expected):
    assert parse_requirement(raw, model=mock_model([expected])).values == parse_requirement(raw).values
    for tag in (WIDTH, FORCE, None):
        draft = parse_requirement(raw, model=mock_model([tag]))
        assert draft.blocked and not draft.values


def test_request_matches_adapter_and_does_not_include_history():
    model = Mock(side_effect=mock_model(TAGS))
    draft = parse_requirement(ALTERNATE, REFERENCE, model=model)
    model.assert_called_once_with(model_request(ALTERNATE))
    data = json.loads(model.call_args.args[0])
    assert set(data) == {"instruction", "text", "quantities", "labels", "schema"}
    assert data["quantities"] == ["60 cm", "50 N", "20 mm", "20", "30", "40 mm",
                                  "200 GPa", "7850 kg/m3", "0.5 mm"]
    schema = data["schema"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["version"]["const"] == VERSION
    items = schema["properties"]["items"]
    assert items["minItems"] == items["maxItems"] == len(TAGS)
    assert items["items"]["additionalProperties"] is False
    assert items["items"]["properties"]["field"]["enum"] == [*LABELS, None]
    assert draft.complete() == REFERENCE
    assert draft.assisted == {LENGTH}
    assert draft.origin(LENGTH) == "模型标注 · 原文 · 60 cm"
    assert draft.origin(WIDTH) == "原文 · 20 mm"
    assert parse_requirement(ALTERNATE).blocked


@pytest.mark.parametrize("old,new,winner", [
    ("60 cm", "０．６米", 30), ("50 N", "0.05 kN", 30),
    ("200 GPa", "2e11 Pa", 30), ("7850 kg/m³", "7.85 g/cm³", 30),
    ("20、30 或 40 mm", "2cm、30mm 或 0.04m", 30),
    ("0.5 mm", "400 μm", 30), ("0.5 mm", "0.2 mm", 40), ("0.5 mm", "0.1 mm", None),
])
def test_conversion_and_decisions_stay_local(old, new, winner):
    draft = parse_requirement(ALTERNATE.replace(old, new), model=mock_model(TAGS))
    values = draft.complete()
    assert values.beam == REFERENCE.beam and values.heights_mm == REFERENCE.heights_mm
    _, best = compare(values.beam, values.heights_mm, values.max_deflection_mm)
    assert (best.height_mm if best else None) == winner


@pytest.mark.parametrize("reply", [
    None, b"{}", {}, 1, True, "", "null", "[]", "{}", "not json",
    '{"items":[],"items":[]}', '{"items":[{"field":"length_mm","field":"width_mm"}]}',
    '{"items":NaN}', '{"items":Infinity}', '{"items":1e999}', '{"items":12}',
    "[" * 2000 + "]" * 2000, " " * (MAX_REPLY + 1),
])
def test_invalid_json_or_wrong_transport(reply):
    draft = parse_requirement(PROMPT, model=lambda _: reply)
    assert draft.blocked and not draft.values and not draft.sources
    with pytest.raises(ValueError):
        draft.complete()


@pytest.mark.parametrize("change", [
    lambda d: d.update(version="beam-tags-v2"),
    lambda d: d.update(request_id="other"),
    lambda d: d.pop("request_id"),
    lambda d: d.update(confirm=True),
    lambda d: d.update(recommendation="40 mm"),
    lambda d: d.update(items={}),
    lambda d: d["items"].pop(),
    lambda d: d["items"].append(d["items"][0]),
    lambda d: d["items"].reverse(),
    lambda d: d["items"].__setitem__(0, None),
    lambda d: d["items"][0].pop("source"),
    lambda d: d["items"][0].update(source="600 mm"),
    lambda d: d["items"][0].update(source="60 CM"),
    lambda d: d["items"][0].update(code="print('example')"),
    lambda d: d["items"][0].update(field=[]),
    lambda d: d["items"][0].update(field=False),
    lambda d: d["items"][0].update(field="length"),
    lambda d: d["items"][0].update(field=None),
    lambda d: d["items"][0].update(field=WIDTH),
    lambda d: d["items"][4].update(field=LIMIT),
    lambda d: d["items"][8].update(field=HEIGHTS),
])
def test_malformed_or_contradictory_response_cannot_replace_rules(change):
    data = response(model_request(PROMPT))
    change(data)
    draft = parse_requirement(PROMPT, model=lambda _: json.dumps(data))
    assert draft.blocked and not draft.values
    with pytest.raises(ValueError):
        draft.complete()


def test_same_quantities_different_context():
    stale = json.dumps(response(model_request(PROMPT)))
    assert "不匹配" in parse_requirement(ALTERNATE, model=lambda _: stale).blocked


@pytest.mark.parametrize("key", ["version", "request_id", "items", "field", "source"])
def test_duplicate_even_when_last_value_would_pass(key):
    valid = json.dumps(response(model_request(PROMPT)))
    bad = valid.replace(f'"{key}":', f'"{key}": null, "{key}":', 1)
    assert json.loads(bad) == json.loads(valid)
    assert "重复键" in parse_requirement(PROMPT, model=lambda _: bad).blocked


def test_every_single_label_error_and_pair_swap_is_rejected():
    from itertools import combinations

    data = response(model_request(PROMPT))
    items = data["items"]

    def rejected():
        draft = parse_requirement(PROMPT, model=lambda _: json.dumps(data))
        assert draft.blocked and not draft.values, items

    for i, item in enumerate(items):
        for key in [*LABELS, None]:
            if key != TAGS[i]:
                item["field"] = key
                rejected()
        item["field"] = TAGS[i]
    for i, j in combinations(range(len(items)), 2):
        items[i], items[j] = items[j], items[i]
        rejected()
        items[i], items[j] = items[j], items[i]


@pytest.mark.parametrize("size", [1, 50, 51])
def test_assisted_heights_obey_candidate_limits(size):
    choices = "、".join(map(str, range(1, size + 1)))
    text = PROMPT.replace("竖直高度可以选 20、30 或 40 mm", f"竖向尺寸可选{choices}mm")
    draft = parse_requirement(text, model=mock_model(TAGS[:3] + [HEIGHTS] * size + TAGS[-3:]))
    if size <= 50:
        assert draft.complete().heights_mm == tuple(range(1, size + 1))
    else:
        assert HEIGHTS in draft.issues and HEIGHTS not in draft.values


def test_documented_replay_with_terminal_newline():
    docs = Path(__file__).resolve().parents[1] / "docs"
    text = (docs / "model-prompt.txt").read_text(encoding="utf-8")
    reply = (docs / "model-reply.json").read_text(encoding="utf-8")
    assert text.strip() == ALTERNATE
    assert parse_requirement(text, model=lambda _: reply).complete() == REFERENCE


@pytest.mark.parametrize("error,phrase", [(TimeoutError("details"), "超时"), (RuntimeError("details"), "失败")])
def test_no_implicit_retry_or_error_leak(error, phrase):
    model = Mock(side_effect=error)
    draft = parse_requirement(PROMPT, model=model)
    model.assert_called_once()
    assert phrase in draft.blocked and "details" not in draft.blocked and not draft.values
    assert parse_requirement(PROMPT).complete() == REFERENCE


@pytest.mark.parametrize("raw", [
    "两端简支，中间加载50N", PROMPT + "再加一个集中力", PROMPT + "\x00",
    "长60cm" + "\ud800", "长" * 3001, "长1mm，" * (MAX_ITEMS + 1), None,
])
def test_preflight_rejects_before_callback(raw):
    model = Mock()
    assert parse_requirement(raw, model=model).blocked
    with pytest.raises(ValueError):
        model_request(raw)
    model.assert_not_called()


def test_history_and_empty_input_do_not_call_model():
    model = Mock()
    command = "把上一组的挠度上限改为0.2 mm"
    assert parse_requirement(command, model=model).blocked
    assert parse_requirement(command, REFERENCE, model=model).complete().max_deflection_mm == .2
    assert parse_requirement("", model=model).issues.keys() == LABELS.keys()
    model.assert_not_called()
    with pytest.raises(ValueError):
        model_request(command)


@pytest.mark.parametrize("raw,tags", [
    ("能扛5公斤", [None]), ("能扛5公斤", [FORCE]), ("净距60", [LENGTH]),
    ("净距不取60cm", [LENGTH]), ("净距超过60cm", [LENGTH]),
    ("净距0cm", [LENGTH]), ("净距60cm，又说长60mm", [LENGTH, LENGTH]),
    ("可沉降量<0.5mm", [LIMIT]), ("净距60cm", [FORCE]),
    ("净距60cm", [None]), ("20mm", [WIDTH]), ("净距约60cm", [LENGTH]),
    ("高20、2cm", [HEIGHTS, HEIGHTS]), ("高20、30mm或4cm", [HEIGHTS] * 3),
    ("下挠0.399999999999999999mm", [LIMIT]),
    (ALTERNATE.replace("竖直向下", ""), TAGS),
    (ALTERNATE.replace("60 cm", "60 cm，也就是60mm"), [LENGTH, *TAGS]),
    (ALTERNATE + "另有50N", [*TAGS, FORCE]),
])
def test_missing_units_ambiguity_and_conflict_remain_unconfirmed(raw, tags):
    draft = parse_requirement(raw, model=mock_model(tags))
    assert draft.blocked or draft.issues or draft.questions
    with pytest.raises(ValueError):
        draft.complete()


def test_review_before_compute(capsys):
    origins = {}
    assert review(ALTERNATE, False, origins, model=mock_model(TAGS)) is None
    assert not origins and "尚未计算" in capsys.readouterr().out
    assert review(ALTERNATE, True, origins, model=mock_model(TAGS)) == REFERENCE
    assert "模型标注" in origins[LENGTH]


@pytest.mark.parametrize("load", ["右端竖直向下受50N的集中力", "50N集中力竖直向下作用于自由端"])
def test_postfix_force_does_not_override_next_quantity(load):
    text = (f"实心矩形悬臂梁，净距60cm，{load}，横向尺寸20mm，竖向备选尺寸2cm、30mm、0.04m，"
            "E为200GPa，ρ为7850kg/m³，下沉量不超过500μm")
    draft = parse_requirement(text, model=mock_model(TAGS))
    assert draft.complete() == REFERENCE
    assert draft.assisted == {LENGTH, WIDTH, HEIGHTS, LIMIT}
    assert parse_requirement(text.replace("横向尺寸", "长度"), model=mock_model(TAGS)).blocked
    assert parse_requirement(text.replace("横向尺寸", ""), model=mock_model(TAGS)).blocked


@pytest.mark.parametrize("heights", ["20、30 或 40 mm", "2、3、4厘米", "20/30/40mm"])
def test_assisted_heights_with_one_unit(heights):
    raw = ALTERNATE.replace("竖直高度可以选 20、30 或 40 mm", "竖向备选尺寸为" + heights)
    draft = parse_requirement(raw, model=mock_model(TAGS))
    assert draft.complete() == REFERENCE
    assert draft.assisted == {LENGTH, HEIGHTS}
    assert draft.sources[HEIGHTS] == heights


@pytest.mark.parametrize("heights", ["20、30、40", "20、30mm、4cm", "20、30、40N"])
def test_assisted_heights_need_unambiguous_unit(heights):
    raw = ALTERNATE.replace("竖直高度可以选 20、30 或 40 mm", "竖向备选尺寸为" + heights)
    with pytest.raises(ValueError):
        parse_requirement(raw, model=mock_model(TAGS)).complete()


def test_extra_quantity_is_not_a_duplicate_field_even_if_identical():
    for raw, tags in [
        (PROMPT + "另有净距600mm", [*TAGS, LENGTH]),
        ("净距600mm。" + PROMPT, [LENGTH, *TAGS]),
        (ALTERNATE + "净距600mm", [*TAGS, LENGTH]),
    ]:
        draft = parse_requirement(raw, model=mock_model(tags))
        assert draft.blocked and not draft.values
    # 明确的单位换算仍由本地检查两处数值是否一致。
    raw = ALTERNATE.replace("60 cm", "60 cm，也就是 600 mm")
    assert parse_requirement(raw, model=mock_model([LENGTH, *TAGS])).complete() == REFERENCE


def test_permutations_of_seven_tagged_fields():
    from itertools import permutations

    clauses = [
        ("从夹具到尖端的距离为0.6m", (LENGTH,)), ("横向尺寸2cm", (WIDTH,)),
        ("竖向备选尺寸20毫米、3cm、0.04m", (HEIGHTS,) * 3),
        ("0.05kN集中力竖直向下作用于自由端", (FORCE,)), ("杨氏模量2e11Pa", (MODULUS,)),
        ("ρ为7.85g/cm³", (DENSITY,)), ("下沉量不超过500μm", (LIMIT,)),
    ]
    for order in permutations(clauses):
        raw = "实心矩形悬臂梁，" + "；".join(part for part, _ in order)
        tags = [key for _, keys in order for key in keys]
        draft = parse_requirement(raw, model=mock_model(tags))
        assert not (draft.blocked or draft.questions or draft.issues), (raw, draft)
        assert draft.assisted == {LENGTH, WIDTH, HEIGHTS, LIMIT}
        assert draft.complete() == REFERENCE, raw


def cli(*args, reply=""):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-S", str(Path(__file__).resolve().parents[1] / "demo.py"), *args],
        input=reply, capture_output=True, encoding="utf-8", timeout=10,
    )


def test_cli_replay_review_confirm_and_restore(tmp_path):
    args = ["--review", ALTERNATE]
    request = cli(*args, "--model-request")
    assert request.returncode == 0 and json.loads(request.stdout) == json.loads(model_request(ALTERNATE))
    reply = json.dumps(response(request.stdout))
    preview = cli(*args, "--model-reply", reply=reply)
    assert preview.returncode == 0 and "尚未计算" in preview.stdout and "选择 30 mm" not in preview.stdout
    path = tmp_path / "replay.zip"
    confirmed = cli(*args, "--model-reply", "--confirm", "--zip", path, reply=reply)
    assert confirmed.returncode == 0 and "选择 30 mm" in confirmed.stdout
    inputs, _, _, best, _ = verify_bundle(path.read_bytes())
    assert inputs == REFERENCE and best.height_mm == 30


@pytest.mark.parametrize("args", [
    ["--model-request"], ["--model-reply"], ["--review", "--model-request", "--confirm"],
    ["--review", "--model-reply", "--model-request"], ["--review", "简支梁", "--model-request"],
])
def test_cli_reject_invalid_modes(args):
    run = cli(*args)
    assert run.returncode == 2 and "Traceback" not in run.stderr


@pytest.mark.parametrize("text", [PROMPT, "没有数值", "把上一组的挠度上限改为0.2 mm", "两端简支"])
def test_cli_reply_cannot_pass_when_preview_rejected(text):
    run = cli("--review", text, "--model-reply", reply="{}")
    assert run.returncode == 2 and not run.stdout and "Traceback" not in run.stderr


@pytest.mark.parametrize("reply", ["", "{}", " " * (MAX_REPLY + 1)])
def test_cli_no_export_on_bad_response(tmp_path, reply):
    path = tmp_path / "blocked.html"
    run = cli("--review", "--model-reply", "--confirm", "--html", path, reply=reply)
    assert run.returncode == 2 and "选择 30 mm" not in run.stdout and not path.exists()
