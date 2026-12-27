"""多方案的边界、筛选、取舍和回放。"""
import csv
from dataclasses import replace
from fractions import Fraction
from io import StringIO
from math import inf, nan, nextafter
from pathlib import Path

import pytest

from demo import EXAMPLE, PROMPT
import local_llm
from planner import Search, generate, BALANCED, LIGHT, STIFF, MASS, TIP, LARGE, DEEP
from planner_audit import audit
from plan_explain import explain_plan
from plan_report import plan_csv, report_html, verify_plan_report
from plan_request import parse, requested, split_brief
from advisor import Goal
from design_query import answer_query
from intake import parse_requirement


@pytest.mark.parametrize("priority,wanted", [(LIGHT, 28), (STIFF, 31), (BALANCED, 29)])
def test_auto_grid(priority, wanted):
    p = generate(EXAMPLE, .5, Search(priority, 3))
    assert p.total == 18 and len(p.shortlist) == len(p.ranked) == 4
    assert p.ranges == ((20, 23, 40),)
    assert p.winner.row.height_mm == wanted
    assert p.counts() == {TIP: 5, MASS: 9, DEEP: 0, LARGE: 0}
    assert p.winner.efficient and all(not x.reasons for x in p.ranked)
    assert all(x.reasons for x in p.rejected)


@pytest.mark.parametrize("priority,expected", [(LIGHT, 29), (STIFF, 35), (BALANCED, 32)])
def test_cross_section_ranks(priority, expected):
    search = Search(priority, 3, widths=(22, 20, 18), lower=20, upper=40)
    p = generate(EXAMPLE, .5, search)
    assert p.total == 63 and len(p.ranked) == 13 and len(p.rejected) == 50
    assert p.winner.size == f"18 × {expected} mm"
    assert len(p.shortlist) == 5
    assert p == generate(EXAMPLE, .5, search)
    assert p.ranked == generate(EXAMPLE, .5, replace(search, widths=(18, 20, 22))).ranked
    assert p.winner in p.shortlist and p.winner.efficient


def test_critical_input_keeps_equality_and_does_not_round_mass_or_tip():
    s = Search(budget=2.826, lower=30, upper=30)
    ok = generate(EXAMPLE, .4, s)
    assert ok.winner.mass == Fraction(1413, 500) and ok.winner.tip == Fraction(2, 5)
    assert ok.winner.loss == 0
    assert "恰好" in "".join(explain_plan(ok).paragraphs)
    assert not generate(EXAMPLE, nextafter(.4, 0), s).winner
    assert not generate(EXAMPLE, .4, replace(s, budget=nextafter(2.826, 0))).winner
    both = generate(EXAMPLE, .39, replace(s, budget=2.8))
    assert both.rejected[0].reasons == (TIP, MASS)
    assert "同时超出质量和下挠" in both.next_steps()[0]


def test_all_goals_and_reference():
    from beam import compare
    from plan_explain import baseline
    s = Search(STIFF, 3, widths=(18,20,22), lower=20, upper=40)
    p = generate(EXAMPLE, .5, s)
    for mode, row in p.alternatives().items():
        assert row == generate(EXAMPLE, .5, replace(s, priority=mode)).winner
    orig = compare(EXAMPLE, (20,30,40), .5)[1]
    text = baseline(p, orig)
    assert "也通过" in text and "0.1413" in text and "0.1201166" in text
    unlisted = generate(EXAMPLE, .5, replace(s, widths=(18,22)))
    assert "不在本次生成" in baseline(unlisted, orig)
    assert "均未" in baseline(p, None)


def test_model_sees_whole_phrase(monkeypatch):
    def fake(instruction, msg, grammar):
        assert msg == {"设计偏好": "希望搬运起来更轻松"}
        return "减轻质量"
    monkeypatch.setattr(local_llm, "compose", fake)
    intent = parse("生成3个方案，质量不超过3kg，希望搬运起来更轻松", use_ai=True)
    assert intent.inferred and intent.search == Search(LIGHT, 3, count=3)


def test_ties_are_resolved_by_physics():
    # 同质量 18×30 和 20×27，前者下挠更小。
    s = Search(widths=(20, 18), lower=27, upper=30)
    p = generate(EXAMPLE, 1, s)
    tied = [d for d in p.ranked if d.mass == Fraction("2.5434")]
    assert [x.width for x in tied] == [18, 20] and not tied[1].efficient
    # 同惯性矩 2.5×40 和 20×20，前者更轻。
    p = generate(EXAMPLE, 2, Search(STIFF, widths=(2.5,20), lower=20, upper=40, step=5))
    tied = [d for d in p.ranked if d.tip == Fraction("1.35")]
    assert [x.width for x in tied] == [2.5, 20] and not tied[1].efficient


def test_infeasible_does_not_make_a_fake_candidate():
    p = generate(EXAMPLE, .5, Search(budget=2.6))
    assert not p.winner and not p.shortlist and not p.ranked
    assert len(p.next_steps()) == 2
    text = "".join(explain_plan(p).paragraphs)
    assert "不推荐" in text and "2.6376" in text and "0.0376" in text and "20 × 27 mm" in text


def test_plan_only_deflection_cap_and_reserve_cannot_relax_original():
    s = parse("生成多个方案，下挠不超过0.3mm，预留25%余量").search
    p = generate(EXAMPLE, .5, s)
    assert p.limit == .5 and p.target == Fraction(3,10) and p.winner.row.height_mm == 34
    assert verify_plan_report(report_html(p).encode()) == p
    assert generate(EXAMPLE, .5, replace(s, reserve=50)).target == Fraction(1,4)
    assert parse("重新排名，沿用原题下挠上限", s).search.tip_cap is None
    with pytest.raises(ValueError, match="不能放宽"):
        generate(EXAMPLE, .2, s)
    with pytest.raises(ValueError):
        parse("生成方案，下挠不超过0.3mm，挠度≤0.4mm")


def test_pipeline_cross_checks_chinese_and_files():
    counts = audit(12270450, 12, full=True)
    assert counts["决策单与CSV"] == 12
    assert counts["采用与ZIP"] + counts["无解组"] == 12


def test_model_exclusions_and_noninteger_grid():
    p = generate(EXAMPLE, 1e8, Search(lower=599, upper=601))
    assert p.winner.row.height_mm == 599 and p.counts()[DEEP] == 2
    p = generate(EXAMPLE, 1e9, Search(lower=.1, upper=.51, step=.1))
    assert p.total == 5 and not p.winner and p.counts()[LARGE] == 5
    assert "梁长" in p.next_steps()[0]
    p = generate(EXAMPLE, .5, Search(lower=27.55, upper=27.88, step=.1))
    assert p.ranges == ((20,27.55,27.85),) and p.total == 4
    assert p.winner.row.height_mm == 27.85


@pytest.mark.parametrize("params", [
    dict(priority="成本"), dict(budget=0), dict(budget=nan), dict(budget=True),
    dict(reserve=-1), dict(reserve=100), dict(reserve=0.5), dict(reserve=True), dict(count=False),
    dict(count=0), dict(count=21), dict(step=True), dict(step=.25), dict(widths=(20,20)),
    dict(widths=(20,0)), dict(widths=(inf,)), dict(widths=[20,25]), dict(widths=tuple(range(1,14))),
    dict(upper=5), dict(lower=1), dict(upper=3,lower=6), dict(upper=nan,lower=1)])
def test_invalid(params):
    with pytest.raises(ValueError):
        Search(**params)


def test_bounded_work_and_precision():
    with pytest.raises(ValueError, match="最多计算"):
        generate(EXAMPLE, .5, Search(lower=.1, upper=1e120, step=.1))
    with pytest.raises(ValueError, match="精度"):
        generate(EXAMPLE, .5, Search(lower=1e15, upper=1e15+1, step=.1))
    with pytest.raises(ValueError, match="未进行部分排名"):
        generate(EXAMPLE, .5, Search(lower=1e-210, upper=1e-210))


def test_independent_random_enumeration():
    counts = audit(45177, 32)
    assert counts["组合"] == 32 and counts["截面"] > 500
    assert all(counts[mode] for mode in (LIGHT, STIFF, BALANCED))


def test_natural_request_and_preserving_scope():
    msg = "请帮我生成三套方案，宽18、20、22 mm，高20到40 mm，步长1 mm，质量不超过3 kg，兼顾质量和刚度"
    assert requested(msg)
    assert parse(msg).search == Search(BALANCED, 3, 0, (18,20,22),20,40,1,3)
    assert split_brief(PROMPT) == (PROMPT, "")
    assert split_brief(PROMPT + msg) == (PROMPT, msg)
    old = parse("再生成方案，预留25%的挠度余量，刚度优先", parse(msg).search).search
    assert old == Search(STIFF, 3,25,(18,20,22),20,40,1,3)
    assert parse("重新排名，预算不限，质量优先", old).search == replace(old, budget=None, priority=LIGHT)


@pytest.mark.parametrize("msg", [
    "生成5个方案，3kg", "生成方案，高度不超过35mm", "生成方案，成本最低", "生成方案，改成30mm",
    "生成3个方案，宽度20mm，宽度25mm", "生成5个方案，预算3kg，质量4kg",
    "生成3个方案，刚度优先，质量优先", "生成方案，质量小于3kg", "生成方案，质量不超过-3kg",
    "生成方案，厚度-4mm", "生成5个方案，最大应力20MPa", "生成方案，换材料",
    "生成③个方案", "生成2个方案，预留100%余量", "生成三个方案，步长0.3mm", "生成30个方案",
    "生成方案，宽20mm，高0到60mm", "生成方案，宽12、12mm", "生成方案，质量不超过2.99999999999999999kg"
])
def test_do_not_drop_ambiguous_conditions(msg):
    with pytest.raises(ValueError):
        parse(msg)


def test_model_cannot_pick_dimensions_or_change_budget(monkeypatch):
    monkeypatch.setattr(local_llm, "compose", lambda *args: "减小下挠 [end of text]\r\n")
    msg = "生成3个方案，质量不超过3kg，末端别往下沉太多"
    parsed = parse(msg, use_ai=True)
    assert parsed.inferred and parsed.search == Search(STIFF,3,count=3)
    monkeypatch.setattr(local_llm, "compose", lambda *args: "S 35 mm")
    with pytest.raises(ValueError):
        parse(msg, use_ai=True)
    p = generate(EXAMPLE, .5, Search(STIFF, 3))
    fallback = explain_plan(p, use_ai=True)
    assert fallback.paragraphs == explain_plan(p).paragraphs and "本机复算" in fallback.origin


@pytest.mark.parametrize("text", [
    "质量上限 1 2kg", "质量上限 2 .7kg", "预算 3. 2 kg", "质量上限 1²kg",
    "质量上限 ①kg", "质量上限 3₁kg", "质量上限 １ ２ kg", "预算 2\u200b5 kg"
])
def test_keep_numeric_boundaries_in_each_workflow(text):
    with pytest.raises(ValueError):
        parse("生成三套方案，" + text)
    with pytest.raises(ValueError):
        answer_query(text, parse_requirement(PROMPT).complete(), Goal(), 30)


@pytest.mark.parametrize("mass", ("3000g", "３０００克", "3kg", "3 kg", "3公斤", "3千克"))
def test_mass_units_and_repeated_width_units(mass):
    s = parse(f"生成3套方案，宽18毫米、20 mm 和22毫米，质量不超过{mass}，刚度越大越好").search
    assert s == Search(STIFF, 3, widths=(18,20,22), count=3)
    goal = answer_query(f"质量不超过{mass}，如何减小下挠？", parse_requirement(PROMPT).complete(), Goal(), 30)
    assert goal.goal.budget == 3 and goal.trial.height_mm == 31


@pytest.mark.parametrize("word,value", [("一",1), ("两",2), ("十",10), ("十一",11), ("十九",19),
                                         ("二十",20), ("１２",12)])
def test_whole_count(word, value):
    question = f"生成{word}套方案，按刚度排序"
    assert requested(question)
    assert parse(question).search == Search(STIFF, count=value)


@pytest.mark.parametrize("word", ["零", "二十一", "一二", "一十七", "三四", "四五", "三到五", "1二", "3.5"])
def test_bad_count(word):
    with pytest.raises(ValueError):
        parse(f"生成{word}套方案")


def test_automatic_grid_replaces_only_height_range():
    s = Search(STIFF, 3, 10, (18,20),20,40,.5,12)
    assert parse("高度自动，轻量化和刚度同等重要", s).search == replace(s, priority=BALANCED, lower=None, upper=None)
    with pytest.raises(ValueError):
        parse("生成方案，高度自动，高度20到40mm")


def test_followup_changes_only_requested_search_fields():
    s = Search(STIFF, 2.8, 10, (18,20,22), 20, 40, 1, 3)
    changed = parse("再来3套方案，宽度不变，步长改为0.5mm", s).search
    assert changed == replace(s, step=.5, widths=())
    assert requested("步长改为0.5mm", active=True)
    assert requested("给3套方案，比一比优缺点")
    assert parse("重新排名，预留25%余量，质量在2800克以内", changed).search == replace(changed, reserve=25)
    with pytest.raises(ValueError):
        parse("生成方案，宽18mm、20cm、22mm")


@pytest.mark.parametrize("settings", [Search(), Search(BALANCED,3), Search(STIFF,2),
                                      Search(widths=(22,20,18), lower=20, upper=40)])
def test_offline_files(settings):
    p = generate(EXAMPLE, .5, settings)
    raw = report_html(p).encode()
    assert verify_plan_report(raw) == p
    assert b"<script" not in raw and b"http" not in raw
    data = list(csv.reader(StringIO(plan_csv(p).decode("utf-8-sig"))))
    assert len(data) == p.total + 1 and all(len(row)==8 for row in data)
    assert [x[0] for x in data[1:]] == list(map(str, range(1,len(p.ranked)+1))) + [""] * len(p.rejected)
    with pytest.raises(ValueError):
        verify_plan_report(raw.replace("入围".encode(), "合格".encode(), 1))


@pytest.mark.parametrize("raw", [b"", b"\xff", b"x"*1048577, b'<pre id="search-v1">null</pre>',
                                 b'<pre id="search-v1">{"search":{"widths":"30"}}</pre>'])
def test_bad_reports(raw):
    with pytest.raises(ValueError):
        verify_plan_report(raw)


def test_saved_decision_matches_every_csv_row():
    root = Path(__file__).resolve().parent.parent / "docs"
    p = verify_plan_report((root / "selection63.html").read_bytes())
    assert (p.total, len(p.ranked), p.winner.size) == (63, 13, "18 × 35 mm")
    assert plan_csv(p) == (root / "selection63.csv").read_bytes()
