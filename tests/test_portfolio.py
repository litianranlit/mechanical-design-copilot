"""第五阶段的物性、几何、排序、中文入口和下载一致性。"""
import csv
from collections import Counter
from dataclasses import replace
from fractions import Fraction as Q
from io import StringIO
from math import isclose, pi, sin, tau, nextafter, inf
from pathlib import Path

import pytest
from beam import Beam, calculate
from planner import Search, STIFF, LIGHT, BALANCED, MASS, TIP, LARGE, DEEP
from portfolio import (Space, Stock, Duty, Section, CARDS, BY_NAME, STEEL, AL, INOX, OWN, HOLLOW,
                       SHAPES, RECT, BOX, ROUND, PIPE, I, WIDTH, CIRCULAR, optimize)
from portfolio_explain import explain, substitutions
from portfolio_request import choose, joint_request, split_joint
from portfolio_report import verify, html_bytes, csv_bytes, FIELDS
from portfolio_audit import check, examine
from portfolio_refine import refine, isolate
from profile_geometry import mesh, stl, dxf, diagram, SEGMENTS

DUTY = Duty(600,50,.5)


@pytest.mark.parametrize("kind,b,h,t,a,ix",[
    (RECT,20,30,None,600,45000),
    (BOX,20,30,2,184,45000-16*26**3/12),
    (I,20,30,2,132,45000-18*26**3/12),
    (ROUND,30,30,None,225*pi,pi*30**4/64),
    (PIPE,30,30,2,56*pi,pi*(30**4-26**4)/64),
])
def test_formula(kind,b,h,t,a,ix):
    s = Section(kind,b,h,t)
    area,inertia=s.properties()
    assert float(area)==pytest.approx(a,rel=1e-14)
    assert float(inertia)==pytest.approx(ix,rel=1e-14)
    assert s.kind in diagram(s)
    assert dxf(s).endswith(b"EOF\r\n")


@pytest.mark.parametrize("shape",SHAPES)
def test_mesh_edges_normals_and_export_volume(shape):
    b = 35 if shape in CIRCULAR else 20
    s = Section(shape,b,35,2 if shape in HOLLOW else None)
    ps,fs=mesh(s,600)
    edges=Counter((i,j) for f in fs for i,j in zip(f,f[1:]+f[:1]))
    assert all(edges[i,j]==edges[j,i]==1 for i,j in edges)
    assert len(ps)-len(edges)//2+len(fs)==(0 if shape in (BOX,PIPE) else 2)
    text=stl(s,600).decode()
    points=[tuple(map(float,x.split()[1:])) for x in text.splitlines() if "vertex" in x]
    normals=[tuple(map(float,x.split()[2:])) for x in text.splitlines() if "facet normal" in x]
    assert points==[ps[i] for f in fs for i in f]
    volume=0
    for i,n in enumerate(normals):
        a,b,c=points[3*i:3*i+3]
        def cross(u,v):
            return tuple(u[j-2]*v[j-1]-u[j-1]*v[j-2] for j in range(3))
        def sub(u,v):
            return tuple(x-y for x,y in zip(u,v))
        def dot(u,v):
            return sum(x*y for x,y in zip(u,v))
        assert isclose(dot(n,n),1)
        assert dot(n,cross(sub(b,a),sub(c,a)))>0
        volume+=dot(a,cross(b,c))/6
    factor=sin(tau/SEGMENTS)/(tau/SEGMENTS) if shape in CIRCULAR else 1
    assert isclose(volume,600*float(s.properties()[0])*factor,rel_tol=1e-12)
    raw=dxf(s).decode()
    assert raw.count("CIRCLE" if shape in CIRCULAR else "LWPOLYLINE")==1+int(shape in (BOX,PIPE))


@pytest.mark.parametrize("kind,b,h,t",[(PIPE,10,10,5),(BOX,3,10,2),(I,2,20,2),(I,6,4,2)])
def test_void_is_positive(kind,b,h,t):
    s=Section(kind,b,h,t)
    assert s.invalid
    for fn in (s.properties,lambda:mesh(s,10),lambda:dxf(s),lambda:diagram(s)):
        with pytest.raises(ValueError):
            fn()


@pytest.mark.parametrize("f",[
    lambda:Space(materials=()), lambda:Space(materials=(CARDS[0],CARDS[0])),
    lambda:Space(materials=(Stock(STEEL,200000,7800),)),lambda:Space(shapes=(RECT,RECT)),
    lambda:Space(materials=(Stock("<script>",69000,2700),)),lambda:Space(walls=(1,1)),
    lambda:Space(walls=()),lambda:Space(walls=(True,)),lambda:Space(shapes=()),
    lambda:Space(Search()),lambda:Space(Search(lower=2,upper=3)),lambda:Space(clearance=0),
    lambda:Space(walls=tuple(range(1,14))),lambda:Section(PIPE,12,13,2),lambda:Section(PIPE,20,20),
    lambda:Section(ROUND,12,12,2),lambda:Stock(OWN,1,inf),lambda:Duty(False,12,.5),
    lambda:optimize(DUTY,Space(Search(lower=1,upper=2e200,widths=(20,)))),
    lambda:optimize(DUTY,Space(Search(lower=1,upper=5,widths=(10,),tip_cap=1))),
    lambda:optimize(Duty(1e200,10,.5)),lambda:diagram(Section(RECT,1e-10,20))
])
def test_bad_input(f):
    with pytest.raises(ValueError):
        f()


def test_reference_and_breakdown():
    p=optimize(DUTY)
    assert (p.total,len(p.ranked),len(p.rejected))==(693,111,582)
    assert p.winner.stock.name==STEEL and p.winner.section==Section(I,20,39,2)
    assert p.winner.mass==Q("0.7065")
    assert p.winner.tip==Q(50*600**3,3*210000)/p.winner.inertia
    assert sum(v[0] for v in p.leaders().values())==111
    assert sum(v[1] for v in p.leaders().values())==693
    assert p.leaders()[CARDS[1],I]==[0,63,None]
    assert any("6060" in x and "超限" in x for x in substitutions(p,p.winner))
    assert examine(p)==p


@pytest.mark.parametrize("goal",[LIGHT,STIFF,BALANCED])
def test_ties_priority_and_rectangular_parity(goal):
    stock=Stock(OWN,210000,7850)
    q=Search(goal,widths=(20,),lower=30,upper=40)
    p=optimize(DUTY,Space(q,(stock,CARDS[0]),(RECT,),()))
    assert len(p.ranked)==22
    for d in p.ranked:
        assert d.efficient
        assert d.row==calculate(Beam(600,20,50,stock.e_mpa,stock.density),d.section.h)
    assert p.winner==p.alternatives()[goal]
    assert p.ranked[0].stock.name==STEEL and p.ranked[1].stock.name==OWN
    assert p.ranked==optimize(DUTY,replace(p.space,materials=(CARDS[0],stock))).ranked


def test_equal_limits_and_next_float():
    stock=Stock(OWN,200000,7850)
    q=Search(budget=2.826,widths=(20,),lower=30,upper=30)
    sp=Space(q,(stock,),(RECT,),(),20)
    assert optimize(Duty(600,50,.4),sp).winner
    assert optimize(DUTY,replace(sp,search=replace(q,reserve=20))).winner
    reduced=replace(sp,clearance=nextafter(20,0),search=replace(q,budget=nextafter(2.826,0),
                                                                tip_cap=nextafter(.4,0)))
    assert optimize(DUTY,reduced).rejected[0].reasons==(TIP,MASS,WIDTH)


def test_extreme_dimensionless_loss_remains_exportable():
    q=Search(widths=(200,),lower=40,upper=40)
    p=optimize(DUTY,Space(q,(Stock(OWN,210000,1e-305),CARDS[0]),(RECT,)))
    rows=list(csv.reader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
    assert Q(rows[-1][-1])>10**308
    assert verify(html_bytes(p))==(p,0)


def test_invalid_groups_and_round_width_once():
    s=Search(lower=3,upper=4,widths=(3,4,5))
    p=optimize(DUTY,Space(s,CARDS,(PIPE,BOX),(2,3)))
    assert not p.winner and not p.rejected and len(p.invalid)==16 and p.total==48
    assert "壁厚" in p.next_steps()[0]
    assert sum(x[1] for x in p.leaders().values())==48
    assert verify(html_bytes(p))==(p,0)
    p=optimize(Duty(20,1e10,1),Space(Search(lower=20,upper=20),CARDS,(ROUND,),()))
    assert p.total==3 and all(d.reasons==(TIP,DEEP,LARGE) for d in p.rejected)


@pytest.mark.parametrize("seed",range(30))
def test_reference_random(seed):
    check(4000+seed)


@pytest.mark.parametrize("seed",range(29))
def test_fine_matches_dense_enumeration(seed):
    from portfolio_audit import scenario
    duty,space=scenario(7800+seed)
    f=refine(optimize(duty,space))
    fine=replace(space,search=replace(space.search,step=.1))
    expected=optimize(duty,fine)
    assert (f.total,f.valid)==(expected.total,len(expected.ranked))
    if f.valid:
        for goal,d in ((LIGHT,f.light),(STIFF,f.stiff)):
            e=expected.alternatives()[goal]
            assert (d.mass,d.tip)==(e.mass,e.tip)
            assert optimize(duty,isolate(expected,d)).winner==d
    else:
        assert not f.light and not f.stiff


def test_fine_reaches_new_solution_and_respects_original_limits():
    p=optimize(DUTY,Space(Search(budget=.706,lower=20,upper=40,widths=(20,))))
    assert not p.ranked
    f=refine(p)
    assert (f.total,f.valid)==(6633,1)
    assert f.light==f.stiff and f.light.mass==Q("0.705558")
    assert f.light.section==Section(I,20,38.9,2)
    assert f.evaluated < f.total//10


def test_selection_readback_and_csv():
    p=optimize(DUTY,Space(Search(lower=3,upper=43,widths=(3,20),step=2)))
    assert p.ranked and p.rejected and p.invalid
    raw=html_bytes(p,3)
    assert verify(raw)==(p,3)
    table=list(csv.reader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
    assert len(table)==p.total+1 and table[0]==list(FIELDS)
    assert all(len(r)==len(FIELDS) for r in table)
    assert table[4][1]==p.ranked[3].stock.name
    assert float(table[4][10])==p.ranked[3].row.mass_kg and not table[-1][10]
    for bad in [b"",raw+b" ",raw[:100],b"x"*2**21,raw.replace(b'600',b'601'),
                raw.replace(b'&quot;selected&quot;:3',b'&quot;selected&quot;:0'),b"<script>"+raw]:
        with pytest.raises(ValueError):
            verify(bad)


def test_shipped_examples_rebuild_exactly():
    root=Path(__file__).resolve().parents[1]/"docs"
    p,index=verify((root/"joint693.html").read_bytes())
    assert p==optimize(DUTY) and index==0
    assert csv_bytes(p)==(root/"joint693.csv").read_bytes()
    assert dxf(p.winner.section)==(root/"joint693.dxf").read_bytes()
    assert stl(p.winner.section,p.duty.length)==(root/"joint693.stl").read_bytes()


@pytest.mark.parametrize("question,option,phrase",[
    ("为什么不选铝合金？",AL,"第 31 名"),
    ("为什么选结构钢",STEEL,"就是本轮首选"),
    ("如果换成矩形管呢",BOX,"第 9 名"),
    ("换成圆管会怎么样",PIPE,"第 25 名"),
    ("自定材料呢",OWN,"不在本轮范围内")
])
def test_question_option(question,option,phrase):
    from portfolio_explain import explain_option
    from portfolio_request import question_option
    assert question_option(question)==option
    assert phrase in explain_option(optimize(DUTY),option)
    assert not question_option("换成铝合金")
    assert not question_option("如果换成铝合金，预算0.5kg呢")


def test_language_multi_turn():
    original="悬臂梁，左端固定，自由端竖直向下受50N，梁长600mm，下挠上限0.5mm。"
    request="联合选型，用钢和铝合金比较矩形管、圆管，宽20、25mm，高20到45mm，壁厚1、2mm，质量不超过2kg，刚度优先"
    assert split_joint(original+request)==(original,request)
    assert joint_request(request)
    space=choose(request).space
    assert space==Space(Search(STIFF,2,widths=(20,25),lower=20,upper=45),CARDS[:2],(BOX,PIPE),(1,2))
    new=choose("只用304不锈钢，圆管，外径30毫米，净宽40mm，壁厚改为1.5mm，兼顾质量与刚度",space).space
    assert new.search.budget==2 and new.search.priority==BALANCED
    assert new==Space(Search(BALANCED,2,widths=(20,25),lower=30,upper=30),(CARDS[2],),(PIPE,),(1.5,),40)
    assert choose("取消净宽限制，全部材料，所有截面",new).space==Space(new.search,walls=(1.5,))


def test_restrict_stock_combinations_end_to_end():
    from portfolio_audit import pipeline
    unrestricted=choose("钢和铝合金，圆管和矩形管").space
    restricted=choose("只有钢圆管和铝矩形管").space
    assert unrestricted.size==252 and restricted.size==126
    assert choose("改成刚度优先",restricted).space.pairs==restricted.pairs
    assert choose("只用铝合金",restricted).space.shapes==(BOX,)
    assert choose("取消配对限制",restricted).space==unrestricted
    p=examine(optimize(DUTY,restricted))
    assert list(p.leaders())==[(CARDS[0],PIPE),(CARDS[1],BOX)]
    assert len(p.ranked)==10 and refine(p).total==1206 and verify(html_bytes(p))==(p,0)
    assert len(list(csv.reader(StringIO(csv_bytes(p).decode("utf-8-sig")))))==127
    assert all((d.stock.name,d.section.kind) in restricted.pairs for d in p.ranked+p.rejected)
    for msg in ("换成不锈钢","只看矩形管和工字形","钢圆管和钢圆管","钢圆管和铝矩形管和工字形"):
        with pytest.raises(ValueError):
            choose(msg,restricted)
    for seed in range(36,48):
        pipeline(seed)


def test_minimum_free_bore_geometry_and_exact_limits():
    from portfolio import BORE
    p=examine(optimize(DUTY,choose("梁内要穿过直径18 mm的线束").space))
    assert len(p.ranked)==19 and p.winner.section==Section(PIPE,38,38,2)
    assert p.winner.section.opening==34 and refine(p).valid==175
    assert verify(html_bytes(p))==(p,0)
    sp=Space(Search(widths=(20,),lower=40,upper=40),CARDS[:1],(BOX,),(2,),bore=16)
    assert optimize(DUTY,sp).winner
    rejected=optimize(DUTY,replace(sp,bore=nextafter(16,inf)))
    assert rejected.rejected[0].reasons==(BORE,)
    assert not refine(rejected).valid
    assert not choose("内孔不限",sp).space.bore
    for kind in (RECT,ROUND,I):
        assert not optimize(DUTY,replace(sp,shapes=(kind,))).winner


def test_wire_followup_is_explicit():
    from portfolio_request import complete_opening
    original="钢与铝合金，梁内需要走线，质量优先"
    with pytest.raises(ValueError,match="内孔"):
        choose(original)
    assert choose(complete_opening(original,"18 mm")).space.bore==18
    assert choose(complete_opening(original,"18 mm")).space.materials==CARDS[:2]
    for invalid in ("18","18 cm","18mm，成本优先","-18mm","18 1mm"):
        assert complete_opening(original,invalid) is None
    assert complete_opening("梁长多少","18 mm") is None


@pytest.mark.parametrize("text",["只考虑空心截面","比较钢管和铝合金","钢和铝，管材","选材，空心矩形和圆管"])
def test_tubes(text):
    assert choose(text).space.shapes==(BOX,PIPE)


@pytest.mark.parametrize("shape",SHAPES)
def test_dialogue_understands_displayed_design(shape):
    p=optimize(DUTY,Space(shapes=(shape,)))
    for d in p.ranked[:4]:
        spec=choose(d.size).space
        q=optimize(DUTY,spec)
        assert q.total==1 and (q.winner.stock,q.winner.section)==(d.stock,d.section)


@pytest.mark.parametrize("text",["不要钢","比较6061铝合金","矩形管，壁厚2","只用实心圆，壁厚2mm",
    "圆管，宽20mm","圆管和工字形，外径20到40mm","比较钢和铝，价格优先","超出预算也行","强度够吗",
    "只用钛合金","质量不能低于2kg","净宽2mm，净宽4mm","自定材料","步长0mm","下挠减半",
    "钢，矩形管，壁厚1 2mm","材料不能用铝","钢和钢","圆管，厚度-2mm"])
def test_reject_unsupported_requests(text):
    with pytest.raises(ValueError):
        choose(text)


def test_constrained_ai(monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"compose",lambda *args:"减小下挠")
    c=choose("用钢和铝合金比较圆管，希望端头别塌",use_ai=True)
    assert c.inferred and c.space.search.priority==STIFF and c.space.shapes==(PIPE,)
    p=optimize(DUTY,c.space)
    monkeypatch.setattr(local_llm,"compose",lambda *args:"不需要校核，直接生产。")
    fallback=explain(p,use_ai=True)
    assert fallback.paragraphs==explain(p).paragraphs and "本机复算" in fallback.origin


def test_colloquial_preference_does_not_hide_another_requirement(monkeypatch):
    import local_llm
    assert joint_request("希望端头别塌",active=True)
    assert joint_request("希望抬起来不费力",active=True)
    assert joint_request("希望更轻便，同时更挺",active=True)
    monkeypatch.setattr(local_llm,"compose",lambda *args:"两者兼顾")
    c=choose("希望更轻便，同时更挺",use_ai=True)
    assert c.inferred and c.space.search.priority==BALANCED
    for message in ("用钛合金，方便携带","碳纤维，少弯","铝合金，要轻便又防锈","铜材，端头别塌"):
        with pytest.raises(ValueError):
            choose(message,use_ai=True)
