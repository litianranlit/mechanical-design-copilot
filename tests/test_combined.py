from dataclasses import replace
from fractions import Fraction as Q
import csv
from io import StringIO
from math import nextafter,inf

import pytest

from combined_audit import check
from demo import case_example,combined_example
from load_cases import Load,Checks,Combination,POINT,UNIFORM,STRENGTH,explain_combination
from portfolio import Duty,Space,Search,Stock,RECT,OWN,TIP,optimize
from portfolio_report import csv_bytes,html_bytes,verify
from portfolio_request import choose,joint_request
from portfolio_refine import refine


def basic(limit=.76,required=2):
    loads=Checks((Load(UNIFORM,.2,.6),),required,((OWN,44),),(Combination((1,1),limit),))
    s=Space(Search(widths=(20,),lower=30,upper=30),(Stock(OWN,200000,7850),),(RECT,),checks=loads)
    return optimize(Duty(600,50,.4),s)


def test_add_displacements_and_moments_before_screening():
    p=basic()
    r1,r2,both=p.winner.responses
    assert both.title=="组合 1" and both.target==Q(".76")
    assert r1.tip+r2.tip==both.tip==Q(".76")
    assert r1.stress+r2.stress==both.stress==22
    assert both.factor==2
    assert basic(nextafter(.76,0)).rejected[0].reasons==(TIP,)
    assert basic(required=nextafter(2,inf)).rejected[0].reasons==(STRENGTH,)
    assert not refine(basic(required=2.01)).valid
    assert "组合 1" in basic(required=2.01).next_steps()[0]


def test_combined_demo_and_earlier_report_bytes():
    p=optimize(*combined_example())
    assert p.total==231 and len(p.ranked)==17 and p.winner.section.kind==RECT
    assert p.winner.section.h==32 and p.winner.row.mass_kg==3.0144
    assert refine(p).light.section.h==31.2
    rows=p.winner.responses
    assert len(rows)==5 and rows[-1].stress==rows[1].stress*Q("1.1")+rows[2].stress*Q(".6")
    assert rows[-1].tip<rows[-2].tip and rows[-1].tip/rows[-1].target>rows[-2].tip/rows[-2].target
    assert "乘 1.1" in explain_combination(p.space.checks,rows,2)
    assert verify(html_bytes(p,2))==(p,2)
    for before,after in ((b"1.1",b"1.2"),(b"&quot;weights&quot;",b"&quot;weights1&quot;")):
        bad=html_bytes(p).replace(before,after)
        with pytest.raises(ValueError):
            verify(bad)
    data=list(csv.DictReader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
    assert len(data)==231 and all(None not in d for d in data)
    assert float(data[0]["组合2_应力_MPa"])==float(rows[-1].stress)
    old=optimize(*case_example())
    assert b"combinations" not in html_bytes(old)
    assert "组合1_" not in csv_bytes(old).decode("utf-8-sig")


@pytest.mark.parametrize("bad",[(0,0),(-1,1),(1,inf),(1,21),(),(True,1),(1,)*7,(1,float("nan"))])
def test_no_negative_or_unbounded_coefficients(bad):
    with pytest.raises(ValueError):
        Combination(bad,1)


@pytest.mark.parametrize("cmd",["新增组合1、1，下挠上限1mm","删除组合3","组合2改成1、1、1",
                                "新增组合，系数1 2、0、1，下挠上限0.7mm","删除工况2","清空附加工况",
                                "新增组合1、1、1，下挠上限1mm，价格最低","新增组合-1、0、1，下挠上限1mm",
                                "新增组合1、0、1，下挠上限0.7mm","新增组合1、2、3，下挠上限0mm"])
def test_no_silent_reindex_or_invalid_edit(cmd):
    _,s=combined_example()
    with pytest.raises(ValueError):
        choose(cmd,s)


def test_changing_strength_does_not_drop_combinations():
    _,s=combined_example()
    early=choose("关闭强度校核",s).space
    assert early.checks.combinations==s.checks.combinations and not early.checks.yields
    assert choose("安全系数2，自定材料屈服强度50 MPa",early).space==s
    changed=choose("组合2改成1、1、0，下挠上限0.5mm",s).space
    assert changed.checks.combinations[1]==Combination((1,1,0),.5)
    assert choose("清空组合",s).space==case_example()[1]
    added="新增组合，系数0、1.1、0.6，下挠上限0.65mm"
    assert joint_request(added) and choose(added,choose("删除组合2",s).space).space==s


def test_four_combos_and_six_independent_loads():
    duty,s=case_example()
    check=replace(s.checks,extra=s.checks.extra+(Load(POINT,10,5),)*3,
                  combinations=tuple(Combination((1,1,1,i,0,1),2) for i in range(4)))
    p=optimize(duty,replace(s,checks=check))
    assert verify(html_bytes(p))==(p,0)
    assert len((p.ranked+p.rejected)[0].responses)==10
    with pytest.raises(ValueError):
        replace(check,combinations=check.combinations+(Combination((1,)*6,2),))


@pytest.mark.parametrize("seed",range(24))
def test_numerical_integration_and_reload(seed):
    check(7421380+seed,full=True)
