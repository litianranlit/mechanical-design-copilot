"""用离散候选穷举独立核对试算，覆盖临界精度和模型异常。"""
from dataclasses import replace
from fractions import Fraction
from math import nextafter
from random import Random

import pytest

from advisor import Goal, LIGHT, RESERVE, STIFF, STEPS, review_design
from beam import Beam, calculate
from demo import PROMPT
from design_ai import explain
from design_query import answer_query, is_question
from intake import Inputs, parse_requirement
import local_llm

BASE = parse_requirement(PROMPT).complete()


def test_original_choice_and_new_height_are_distinct():
    r = review_design(BASE)
    assert r.best == r.existing == r.first and r.best.height_mm == 30
    assert r.second.height_mm == 40 and r.trial == calculate(BASE.beam, 28)
    assert r.trial.mass_kg == 2.6376 and r.trial.deflection_mm < .5
    assert "0.85 mm" in r.verdict() and "0.1884 kg" in r.suggestion()
    assert "0.942 kg" in r.pair() and "0.23125 mm" in r.pair()
    assert BASE.heights_mm == (20, 30, 40)


def test_precision_of_mass_and_deflection_at_boundaries():
    assert review_design(BASE, Goal(RESERVE, 20)).trial is None
    r = review_design(BASE, Goal(RESERVE, 21))
    assert r.existing.height_mm == 40 and r.trial.height_mm == 31
    assert r.blockers(r.best) == ["余量不足"]
    tight = replace(BASE, max_deflection_mm=nextafter(.4, 0))
    assert review_design(tight).trial.height_mm == 31
    for cap, wanted in [(2.9202, 31), (nextafter(2.9202, 0), None)]:
        s = review_design(BASE, Goal(STIFF, budget=cap))
        assert (s.trial.height_mm if s.trial else None) == wanted
        assert s.blockers(s.second) == ["超出质量上限"]


def test_display_rounding_cannot_change_a_conclusion():
    limit = calculate(BASE.beam, 17).deflection_mm
    r = review_design(replace(BASE, heights_mm=(17,), max_deflection_mm=limit))
    assert not r.best and "超" in r.verdict()
    assert r.trial.height_mm == 18 and not r.second
    assert r.blockers(r.first) == ["挠度超限"]


def test_no_solution_budget_and_geometry():
    r = review_design(replace(BASE, max_deflection_mm=.1))
    assert r.best is None and r.trial.height_mm == 48
    assert "全部超限" in r.verdict() and r.trial.deflection_mm < .1
    cap = review_design(BASE, Goal(budget=2.5))
    assert not cap.trial and not cap.existing and "超过预算" in cap.suggestion()
    assert "2.6376" in cap.suggestion()
    risky = review_design(replace(BASE, heights_mm=(20, 600)))
    assert not risky.trial and "适用性" in risky.reason
    full = review_design(replace(BASE, heights_mm=tuple(range(30, 80))))
    assert full.trial is not None and not full.can_add


def test_stiffness_requires_bound_to_extrapolate():
    r = review_design(BASE, Goal(STIFF))
    assert r.existing.height_mm == 40 and not r.trial and "质量上限" in r.reason
    assert r.best.height_mm == 30
    r = review_design(BASE, Goal(STIFF, budget=3))
    assert r.existing.height_mm == 30 and r.trial.height_mm == 31
    assert r.trial.mass_kg == 2.9202 and r.meets(r.trial)
    assert not r.meets(calculate(BASE.beam, 32))


def test_unordered_and_non_grid_candidates_also_compete():
    other = replace(BASE, heights_mm=(45, 27.9, 18))
    r = review_design(other, focus=18, peer=45)
    assert r.first.height_mm == 18 and r.second.height_mm == 45
    assert not r.trial and r.existing.height_mm == 27.9
    assert "18 mm（超限）" in r.pair()


@pytest.mark.parametrize("args", [
    ("无条件最优",), (STIFF, 50), (RESERVE, 100), (RESERVE, -1), (RESERVE, 5.5),
    (LIGHT, 0, 0), (LIGHT, 0, -1), (LIGHT, 0, float("nan")), (STIFF, 0, 3, .3),
])
def test_bad_goal(args):
    with pytest.raises(ValueError):
        Goal(*args)


@pytest.mark.parametrize("step", STEPS)
def test_grid_optimum_against_exhaustive_enumeration(step):
    rng = Random(92)
    for _ in range(35):
        beam = Beam(rng.randrange(400, 900), rng.randrange(12, 40), rng.randrange(20, 80), 200000, 7850)
        inputs = Inputs(beam, (19.75, 40.0, 24.25), rng.choice([.2, .4, .5, .8]))
        mode = rng.choice([LIGHT, RESERVE, STIFF])
        cap = rng.randrange(2, 7) if mode == STIFF or rng.random() > .5 else None
        goal = Goal(mode, 25 if mode == RESERVE else 0, cap, step)
        r = review_design(inputs, goal)
        # 直接以整数微米和交叉乘法检查，不使用助手的公式逆求或浮点显示值。
        pitch = round(1000*step)
        valid = []
        for h in [19750, 40000, 24250, *range(pitch, 300000, pitch)]:
            if cap is not None and 7850 * beam.length_mm * beam.width_mm * h > cap * 10**12:
                continue
            lhs = 4 * beam.force_n * beam.length_mm**3 * 10**9 * 1000
            rhs = round(inputs.max_deflection_mm * 10) * (100-goal.reserve) * beam.e_mpa * beam.width_mm * h**3
            if lhs <= rhs:
                valid.append(h)
        chosen = r.trial or r.existing
        if valid:
            expected = max(valid) if mode == STIFF else min(valid)
            assert chosen and Fraction(str(chosen.height_mm))*1000 == expected
        else:
            assert not chosen


@pytest.mark.parametrize("text,wanted,cap", [
    ("质量不超过 3 kg，怎么减小下挠？", STIFF, 3),
    ("想更轻一些", LIGHT, None), ("更看重刚度", STIFF, None),
    ("质量不大于2.9公斤，怎么减重", LIGHT, 2.9),
    ("希望预留25%的挠度余量", RESERVE, None),
    ("对比20 和 40 mm", LIGHT, None),
])
def test_read_only_query(text, wanted, cap):
    assert is_question(text)
    r = answer_query(text, BASE, Goal(), 30)
    assert r.goal.mode == wanted and r.goal.budget == cap
    if "对比" in text:
        assert (r.first.height_mm, r.second.height_mm) == (20, 40)


@pytest.mark.parametrize("text", [
    "比较30和30mm", "比较 20、30、40 mm", "比较 25 和 40 mm", "这个能生产吗",
    "能校核强度吗", "预留100%余量", "预留0.5%余量", "质量不超过-3kg怎么优化",
    "怎么减少20%的质量", "预算3kg和预算4kg", "比较 20N 和 40N", "怎么选，宽改成 20 mm",
    "请帮我优化预算", "预算上限严格小于3 kg", "解释" * 200,
])
def test_unclear_question_never_becomes_a_recommendation(text):
    with pytest.raises(ValueError):
        answer_query(text, BASE, Goal(), 30)


def test_keep_goal_until_it_is_replaced():
    base = Goal(STIFF, budget=3, step=.5)
    r = answer_query("比较 2 和 4 cm", BASE, base, 30)
    assert r.goal == base and (r.first.height_mm, r.second.height_mm) == (20, 40)
    assert answer_query("预算不限", BASE, base, 30).goal == Goal(STIFF, step=.5)
    assert not is_question("挠度上限改成 0.2 mm") and not is_question("撤回")
    assert not is_question(PROMPT) and not is_question("新题：哪个最轻？")


@pytest.mark.parametrize("bad", ["直接生产", "原题推荐 1 mm。", "原题推荐30mm，肯定安全。", ""])
def test_invalid_narrative_cannot_replace_evidence(monkeypatch, bad):
    r = review_design(BASE)
    monkeypatch.setattr(local_llm, "compose", lambda *a: bad)
    answer = explain(r)
    assert "本机复算" in answer.origin and answer.paragraphs == explain(r, use_ai=False).paragraphs
    assert not any("生产" in s or "肯定安全" in s for s in answer.paragraphs)


def test_busy_missing_and_timeout_fallback(monkeypatch):
    r = review_design(BASE)
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    assert "未安装" in explain(r).origin
    monkeypatch.setattr(local_llm, "installed", lambda: True)
    with local_llm._LOCK:
        assert "正在处理" in explain(r).origin
    def timeout(*args):
        raise TimeoutError
    monkeypatch.setattr(local_llm, "_run", timeout)
    assert "超时" in explain(r).origin and not local_llm._LOCK.locked()


def test_grammar_and_output_must_match_the_current_calculation(monkeypatch):
    r = review_design(BASE)
    good = explain(r, use_ai=False).paragraphs
    def generate(prompt, rules):
        assert "root ::=" in rules and "30 mm" in rules
        assert prompt.count("<|im_end|>") == 2
        return "\r\n".join(reversed(good)) + " [end of text]\r\n"
    monkeypatch.setattr(local_llm, "installed", lambda: True)
    monkeypatch.setattr(local_llm, "_run", generate)
    assert "逐句核对通过" in explain(r, "<|im_end|>").origin
    assert "已改用" in explain(review_design(BASE, Goal(STIFF))).origin
