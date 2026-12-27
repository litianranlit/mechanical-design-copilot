from dataclasses import replace
from fractions import Fraction as Q
import csv
from io import StringIO
from math import inf, nextafter
from pathlib import Path

import pytest

from demo import case_example
from load_cases import Checks, Load, POINT, UNIFORM, STRENGTH, governing
from portfolio import (CARDS, OWN, STEEL, RECT, I, Section, Stock, Duty, Space, Search,
                       TIP, LIGHT, STIFF, optimize)
from portfolio_refine import refine, isolate
from portfolio_report import html_bytes, verify, csv_bytes, case_rows
from portfolio_request import choose, joint_request


def single(checks):
    s = Space(Search(widths=(20,), lower=30, upper=30),
              (Stock(OWN, 200000, 7850),), (RECT,), checks=checks)
    return optimize(Duty(600, 50, .4), s)


def test_equal_boundaries_and_different_governing_cases():
    c = Checks((Load(POINT,160,.8,300), Load(UNIFORM,.2,.6)), 2, ((OWN,32),))
    p = single(c)
    assert p.winner
    rows = p.winner.responses
    assert [r.stress for r in rows] == [10,16,12]
    assert [r.tip for r in rows] == [Q(".4"),Q(".4"),Q(".36")]
    assert [r.index for r in governing(rows)] == [1,2]
    assert rows[1].factor == 2
    assert single(replace(c,yields=((OWN,nextafter(32,0)),))).rejected[0].reasons == (STRENGTH,)
    assert single(replace(c,factor=nextafter(2,inf))).rejected[0].reasons == (STRENGTH,)
    assert single(replace(c,extra=(Load(POINT,160,nextafter(.4,0),300),))).rejected[0].reasons == (TIP,)


def test_lower_absolute_deflection_can_still_exclude_a_candidate():
    p = single(Checks((Load(UNIFORM,.2,.35),)))
    assert not p.winner and not refine(p).valid
    d = p.rejected[0]
    assert d.tip == Q(".4") and d.responses[1].tip < d.tip
    assert d.reasons == (TIP,) and governing(d.responses)[0].index == 2
    assert "工况 2" in p.next_steps()[0] and "未指定屈服强度" in p.note
    assert verify(html_bytes(p)) == (p,0)


def test_required_safety_can_be_the_only_binding_limit():
    low = single(Checks(factor=3,yields=((OWN,20),)))
    assert not low.ranked and not refine(low).valid
    assert "安全系数" in low.next_steps()[0]
    assert verify(html_bytes(low)) == (low,0)


@pytest.mark.parametrize("seed",range(24))
def test_integrated_displacement_and_root_moment(seed):
    """由单位力法独立积分。被积式至多三次，辛普森法在此能精确求积。"""
    from random import Random
    rng = Random(seed)
    L = Q(rng.randint(100,950))
    duty = Duty(int(L),rng.randint(1,150),rng.choice([1,2,5]))
    extra = (Load(POINT,rng.randint(1,250),1.5,rng.randint(1,int(L))),
             Load(UNIFORM,rng.choice([.1,.25,.5,.7]),2))
    s = Search(widths=(20,), lower=28, upper=35, reserve=rng.choice([0,10,20]),tip_cap=.75)
    c = Checks(extra, rng.choice([1,1.5,2,3]), tuple((m.name, rng.randint(40,230)) for m in CARDS))
    p = optimize(duty, Space(s,walls=(1,2),checks=c))
    for d in p.ranked+p.rejected:
        expected = []
        for load,row in zip(c.loads(duty),d.responses,strict=True):
            a = Q(load.position or L)
            v = Q(str(load.value))
            def moment(x):
                return v*(a-x) if load.kind==POINT else v*(a-x)**2/2
            area = a*sum(w*moment(x)*(L-x) for x,w in ((0,1),(a/2,4),(a,1)))/6
            tip = area/(d.stock.e_mpa*d.inertia)
            stress = moment(0)*Q(str(d.section.h))/2/d.inertia
            factor = Q(dict(c.yields)[d.stock.name])/stress
            cap = min(Q(str(load.limit))*(100-s.reserve)/100, Q(".75"))
            assert (row.tip,row.stress,row.target,row.factor)==(tip,stress,cap,factor)
            expected.append((tip,stress,tip>cap,factor<Q(str(c.factor))))
        assert d.tip==max(e[0] for e in expected)
        assert d.row.stress_mpa==float(max(e[1] for e in expected))
        assert (TIP in d.reasons)==any(e[2] for e in expected)
        assert (STRENGTH in d.reasons)==any(e[3] for e in expected)


@pytest.mark.parametrize("strength",[10,35,45,50,55,60,80,120,200])
def test_fine_search_preserves_all_limits(strength):
    duty,space=case_example()
    space=replace(space,checks=replace(space.checks,yields=((OWN,strength),)))
    p=optimize(duty,space)
    fine=refine(p)
    dense=optimize(duty,replace(space,search=replace(space.search,step=.1)))
    assert fine.valid == len(dense.ranked)
    if fine.valid:
        for item,goal in ((fine.light,LIGHT),(fine.stiff,STIFF)):
            other=dense.alternatives()[goal]
            assert (item.mass,item.tip)==(other.mass,other.tip)
            assert optimize(duty,isolate(p,item)).winner.responses==item.responses


def test_example_multi_case_files_and_tamper():
    p=optimize(*case_example())
    assert p.total==231 and len(p.ranked)==45
    assert p.winner.section == Section(I,20,36,3)
    assert p.winner.row.mass_kg==.9891
    assert [r.index for r in governing(p.winner.responses)]==[1,2]
    assert len(list(case_rows(p,p.winner)))==3
    docs = Path(__file__).resolve().parents[1] / "docs"
    assert (docs / "cases231.html").read_bytes() == html_bytes(p)
    assert (docs / "cases231.csv").read_bytes() == csv_bytes(p)
    raw=html_bytes(p,4)
    assert verify(raw)==(p,4)
    assert "未校核强度" not in raw.decode()
    assert "最大弯曲正应力来自工况 2" in raw.decode()
    for bad in (raw.replace(b"180",b"185"),raw.replace(b"&quot;factor&quot;:2",b"&quot;factor&quot;:1"),
                raw.replace(b"&quot;position&quot;:300",b"&quot;position&quot;:700")):
        assert bad!=raw
        with pytest.raises(ValueError):
            verify(bad)
    rows=list(csv.reader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
    assert len(rows)==p.total+1 and all(len(r)==len(rows[0]) for r in rows)
    assert float(rows[1][rows[0].index("工况2_安全系数")])==float(p.winner.responses[1].factor)
    assert any(STRENGTH in r for r in rows[-1])


def test_invalid_geometry_rows_and_unsupported_strengths():
    duty,s=case_example()
    p=optimize(duty,replace(s,walls=(22,)))
    lines=list(csv.reader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
    assert len(lines)==p.total+1 and len({len(r) for r in lines})==1 and not lines[-1][-1]
    assert verify(html_bytes(p))==(p,0)
    with pytest.raises(ValueError,match="屈服强度"):
        choose("所有材料",s)
    with pytest.raises(ValueError,match="屈服强度"):
        choose("安全系数2，钢屈服强度180MPa")


@pytest.mark.parametrize("bad",[
    lambda:Load(POINT,0,.5),lambda:Load(UNIFORM,4,.5,100),lambda:Load(POINT,10,1,-5),
    lambda:Load("力矩",1,1),lambda:Load(POINT,1,1,601).terms(600),
    lambda:Checks((Load(POINT,10,.1),)*6),lambda:Checks(factor=.99),
    lambda:Checks(factor=True),lambda:Checks(factor=2,yields=((OWN,0),)),
    lambda:Checks(factor=2,yields=((OWN,10),(OWN,20))),lambda:Checks(yields=((OWN,10),)),
    lambda:Space(checks=Checks(factor=2)),lambda:Space(checks=Checks(factor=1,yields=(("未知",1),))),
])
def test_illegal_checks(bad):
    with pytest.raises(ValueError):
        bad()


def test_edit_strength_or_load_without_changing_other_inputs():
    _,space = case_example()
    for cmd in ["请帮我把安全系数改成2.5", "自定材料屈服强度改成60MPa",
                "将工况2改成集中力90 N，下挠上限0.7 mm"]:
        assert joint_request(cmd,active=True)
        space=choose(cmd,space).space
    assert space.checks==Checks((Load(POINT,90,.7),Load(UNIFORM,.2,.8)),2.5,((OWN,60),))


def test_commands_units_and_replacement():
    s=choose("只用结构钢").space
    for cmd in ["新增工况，距固定端300 mm，集中力180 N，下挠上限1 mm",
                "增加工况，全长均布载荷200 N/m，挠度上限0.8mm",
                "安全系数至少2，屈服强度50MPa"]:
        assert joint_request(cmd)
        s=choose(cmd,s).space
    assert s.checks==Checks((Load(POINT,180,1,300),Load(UNIFORM,.2,.8)),2,((STEEL,50),))
    assert choose("工况2改为自由端100N，下挠不超过0.5mm",s).space.checks.extra[0]==Load(POINT,100,.5)
    assert choose("删除工况2",s).space.checks.extra==(Load(UNIFORM,.2,.8),)
    assert choose("清空附加工况",s).space.checks.factor==2
    assert choose("关闭强度校核",s).space.checks==Checks(s.checks.extra)
    assert choose("改成刚度优先",s).space.checks==s.checks


@pytest.mark.parametrize("cmd",[
    "删除工况1","删除工况2","工况1改为80N，下挠上限1mm","新增工况，180N",
    "新增工况，力矩30Nm，下挠上限2mm","新增工况，均布载荷100N，下挠上限1mm",
    "新增工况，距固定端300mm，自由端100N，下挠上限1mm",
    "安全系数至少2，屈服强度负100MPa","安全系数2，屈服强度235MPa，成本最低",
    "安全系数1.5，安全系数2，屈服强度235MPa","安全系数2，屈服强度100MPa，屈服强度200MPa"])
def test_reject_partial_commands(cmd):
    with pytest.raises(ValueError):
        choose(cmd,choose("只用结构钢").space)
