from dataclasses import replace
from math import inf,pi,sqrt
from io import StringIO
import csv
import re

import pytest

from shaft import Spec,Factors,Drive,ParallelKey,drive_example,design,compliance,LIMITS,GOALS,STIFF,STRONG,limits
from shaft import gear_example,SpurGears,LIGHT
from shaft_audit import check,check_refinement,sample
from shaft_diagram import curves
from shaft_elements import verify_rows,solve
from shaft_geometry import profile,step
from shaft_refine import refine
from shaft_report import html_bytes,csv_bytes,verify
from shaft_request import edit,query,explain,updates


@pytest.mark.parametrize("mode",("capacity","symmetry","superposition","fine_shaft","dialogue","fine_beam"))
def test_equivalent_designs_and_dense_reference(mode):
    import design_invariants
    stats=design_invariants.run(mode,81110001,1)
    assert stats["rows"]>0


@pytest.mark.parametrize("seed",range(16))
def test_directions_gear_torque_balance_and_files(seed):
    from design_invariants import gears
    assert gears(94260000+seed)["element_values"]>=20


@pytest.mark.parametrize("offset, goal, feasible", [
    (0, STRONG, False), (7, STRONG, True),
    (16, LIGHT, False), (18, LIGHT, True),
    (32, STIFF, False), (34, STIFF, True),
])
def test_gear_refinement_at_limiting_values(offset, goal, feasible):
    from design_invariants import fine_gears
    stats = fine_gears(125000000 + offset)
    assert stats[goal] == 1 and stats["feasible"] == int(feasible)
    assert stats["element_values"] == 10 and stats["rows"] == 40 * 3
    assert stats["archives"] == int(offset == 0)


def test_reversing_gear_flips_only_tangential_forces():
    s=gear_example()
    p=design(s)
    assert len(p.feasible)==5 and p.best.diameter==30 and refine(s).first.diameter==28.2
    a,b,c=p.best.results
    assert a.actions[0]==pytest.approx(-1085.147339)
    y,z,u,v,t=b.actions
    assert c.actions==(-y,z,u,-v,-t)
    assert b.twist==-c.twist and b.key==c.key
    assert sqrt(b.move2)==pytest.approx(.1168108043)
    assert sqrt(c.move2)==pytest.approx(.061471758)
    assert "反向" in query(p,30,"齿轮力怎么算的")
    assert "齿轮" in query(p,30,"组合3怎么算的") or "压力角" in query(p,30,"组合3怎么算的")
    changed=edit(s,"齿轮1节圆直径120mm，齿轮2节圆直径175mm，压力角20°，方向+Z、-Y")
    assert changed.gears==SpurGears(120,175,20,"+Z","-Y")
    assert edit(s,"组合3改为-2倍").combos[-1]==Factors(0,0,-2)
    assert edit(s,"新增组合-3倍").combos[-1]==Factors(0,0,-3)
    raw=html_bytes(p,2,2)
    assert verify(raw)==(p,2,2)
    with pytest.raises(ValueError):
        verify(raw.replace(b"+Z",b"-Z"))


@pytest.mark.parametrize("cmd",["轮毂1向下100N","新增组合0倍","扭矩0Nm","组合2改为1、1、2","轴身直径30、120mm"])
def test_mixed_inputs_cannot_overwrite_gear_forces(cmd):
    with pytest.raises(ValueError):
        edit(gear_example(),cmd)


@pytest.mark.parametrize("change",[dict(pitch1=0),dict(pressure_deg=60),dict(side2="X"),dict(side1=None)])
def test_invalid_gear_geometry(change):
    with pytest.raises(ValueError):
        replace(gear_example().gears,**change)
    with pytest.raises(ValueError):
        replace(gear_example(),fy2=0)
    with pytest.raises(ValueError):
        replace(gear_example(),combos=(Factors(),))


def test_partial_input_has_no_implicit_defaults():
    assert updates("轴承跨距300mm")=={"span":300}
    assert updates("密度7850kg/m³，弹性模量200 GPa")=={"density":7850,"e_mpa":200000}
    assert updates("新增组合1、1、1")=={"combos":(Factors(),)}
    for text in ("轮毂1向下-100N","扭矩1.0 N","轴颈直径0mm","轮毂宽32mm，轮毂宽34mm",
                 "安全系数不超过2","密度7850kg/m²","弹性模量20²GPa"):
        with pytest.raises(ValueError):
            updates(text)


@pytest.mark.parametrize("spec",[
    Spec(),drive_example(),Spec(fy1=0,fz1=0,fy2=0,fz2=0,torque_nm=-110),
    Spec(fy1=350,fy2=-350,fz1=-1000,fz2=1000,torque_nm=0),
    Spec(journal=8,seat=60,x1=50,x2=250,hub_width=40,diameters=(20,50,85)),
])
def test_element_model_every_diameter_and_combination(spec):
    for option in design(spec).options:
        for r in option.results:
            assert len(verify_rows(spec,option,r))==10
            with pytest.raises(ValueError,match="扭角"):
                verify_rows(spec,option,replace(r,twist=r.twist+1))
    with pytest.raises(ValueError):
        solve(spec,spec.diameters[0],0)


def test_drive_and_parallel_key_demo():
    s=edit(Spec(),"轴上功率7.5 kW，转速1100 rpm")
    s=edit(s,"平键8×7×24 mm，许用剪应力50 MPa，许用挤压应力90 MPa")
    assert s==drive_example()
    p=design(s)
    assert len(p.feasible)==4 and p.best.diameter==32
    assert edit(s,"扭矩80Nm").drive is None
    assert edit(s,"关闭平键校核").drive==s.drive
    assert float(s.base_torque)==pytest.approx(7500/(1100/60*2*pi))
    assert "23.253" in query(p,32,"平键需要多长")
    assert "未满足" in query(p,30,"平键够长吗")
    assert "65.108" in query(p,32,"扭矩怎么算的")
    assert p.best.rotation.key.length_needed==pytest.approx(23.253157)
    assert refine(s).first.diameter==31.1
    assert verify(html_bytes(p,3,2))==(p,3,2)
    rows=list(csv.DictReader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
    assert float(rows[1]["平键挤压应力_MPa"])==pytest.approx(87.19934)
    assert float(rows[1]["切向力_N"])==pytest.approx(7324.74454)
    assert all(None not in row for row in rows)


def test_exact_shear_and_contact_boundary():
    s=Spec(torque_nm=-60,diameters=(30,),combos=(Factors(0,0,1),),
           key=ParallelKey(8,8,20,25,50))
    r=design(s).best.results[0]
    assert (r.key.force,r.key.shear,r.key.pressure,r.key.length_needed)==(4000,25,50,20)
    small=replace(s,key=replace(s.key,length=19.999))
    assert design(small).options[0].failures==LIMITS[5:]
    assert not refine(small).count


@pytest.mark.parametrize("bad",[
    lambda:Drive(5,0),lambda:Drive(-3,1200),lambda:Drive(1e6,.000001),
    lambda:ParallelKey(8,0,20,50,90),lambda:ParallelKey(8,8,20,50,0),
    lambda:Spec(key=ParallelKey(25,7,20,50,90)),lambda:Spec(key=ParallelKey(8,7,35,50,90)),
    lambda:Spec(drive=Drive(5,1000)),lambda:Spec(torque_nm=None),lambda:Spec(key=True),
    lambda:edit(Spec(),"功率1kW，扭矩1Nm"),lambda:edit(Spec(),"功率10kW，转速1000rad/s"),
    lambda:edit(Spec(),"平键8×7×24mm")])
def test_incomplete_drive_inputs(bad):
    with pytest.raises(ValueError):
        bad()


def test_default_and_single_case():
    s = Spec()
    p = design(s)
    assert len(p.feasible)==6 and p.best.diameter==28
    assert p.best.strength.number==2
    assert p.best.strength.critical.label=="轮毂 1"
    assert float(p.best.mass)==pytest.approx(1.451872,abs=1e-6)
    assert p.best.factor==pytest.approx(3.194835766)
    assert design(edit(s,"只保留组合1")).best.diameter==24
    assert design(replace(s,diameters=(25,))).options[0].failures==LIMITS[:2]
    assert design(replace(s,goal=STIFF)).best.diameter==40
    assert design(replace(s,goal=STRONG)).best.diameter==40
    f=refine(s)
    assert (f.total,f.count,f.first.diameter,f.last.diameter)==(181,135,26.6,40)
    assert f.probes<30 and f.preferred==f.first
    assert design(replace(s,diameters=(26.5,))).options[0].failures==(LIMITS[1],)


def test_pure_torque_reversal_and_exact_shoulder_free_length():
    s=Spec(fy1=0,fz1=0,fy2=0,fz2=0,torque_nm=60,diameters=(25,),
           combos=(Factors(0,0,1),Factors(0,0,-1)))
    pos,neg=design(s).options[0].results
    assert pos.reactions==neg.reactions==((0,0),(0,0))
    assert pos.move2==neg.move2==0 and pos.twist==-neg.twist
    assert pos.factor2==neg.factor2
    assert sqrt(pos.equivalent2)==pytest.approx(sqrt(3)*16*60000/(pi*25**3))
    assert float(pos.twist)==pytest.approx(60000*140*32*180/(pi*pi*25**4*(200000/2.6)))
    assert [t.torque for t in neg.stations]==[0,-60000,-60000,0]


def test_central_load_and_compliance_reciprocity():
    s=Spec(x1=150,fy1=0,fz1=-800,fy2=0,fz2=0,torque_nm=0,diameters=(32,),combos=(Factors(),))
    r=design(s).options[0].results[0]
    assert r.reactions==((0,400),(0,400))
    assert abs(r.stations[1].bending[1])==60000
    # 半跨上的单位力弯矩为 x/2，两段按各自惯性矩独立积分。
    I=lambda d: pi*d**4/64
    deflection=800/(6*s.e_mpa)*(9**3/I(20)+(150**3-9**3)/I(32))
    assert float(r.moves[0][1])==pytest.approx(-deflection)
    assert compliance(s,32,s.x1,s.x2)==compliance(s,32,s.x2,s.x1)
    assert compliance(s,32,0,55)==compliance(s,32,99,s.span)==0
    with pytest.raises(ValueError):
        compliance(s,32,-1,2)


def test_equal_force_limit_passes_and_lower_limit_fails():
    s=Spec(x1=150,fy1=0,fz1=-800,fy2=0,fz2=0,torque_nm=0,diameters=(32,),
           displacement=5,bearing_cap=400,combos=(Factors(),))
    assert design(s).best
    p=design(replace(s,bearing_cap=399.999999999))
    assert not p.best and p.options[0].failures==(LIMITS[3],)
    assert "单纯增大轴径无效" in "".join(explain(p).paragraphs)


def test_shoulder_limits_high_diameters_and_operator_does_not_drop_constraints():
    s=Spec(span=300,seat=60,journal=10,diameters=(42,60,80),goal=STRONG,required=1,
           yield_mpa=1000,displacement=5,twist_deg=10)
    p=design(s)
    assert p.best.diameter==42 and p.best.strength.critical.label=="左轴肩"
    assert len({d.factor for d in p.options})==1
    assert refine(s).preferred==p.best
    assert not refine(replace(s,yield_mpa=10)).count
    assert not refine(replace(s,mass_cap=.01)).count


@pytest.mark.parametrize("seed",range(24))
def test_independent_reference(seed):
    check(772211+seed,full=seed%6==0)
    check_refinement(sample(772211+seed))


@pytest.mark.parametrize("goal",GOALS)
def test_fine_search_and_both_limits(goal):
    s=Spec(diameters=(25,29),mass_cap=1.47,goal=goal)
    f=refine(s)
    dense=design(replace(s,diameters=tuple(k/10 for k in range(250,291))))
    assert f.preferred==dense.best and f.count==len(dense.feasible)
    assert f.first.diameter==26.6 and f.last.diameter<29
    assert not refine(replace(s,diameters=(28.01,28.02))).count


def test_signed_components_can_cancel():
    s=Spec(fy1=0,fy2=0,fz1=-500,fz2=500,torque_nm=0,combos=(Factors(),))
    o=design(s).options[0]
    r=o.results[0]
    assert r.reactions[0][1]+r.reactions[1][1]==0
    assert r.moves[0][1]==-r.moves[1][1]
    x,y,z,h,m=curves(s,o,r)
    assert all(v==0 for v in y) and m[0]==m[-1]==0
    assert z[x.index(150)]==0 and h[x.index(80)]==pytest.approx(sqrt(r.move2))


@pytest.mark.parametrize("change",[
    dict(span=50),dict(journal=22),dict(seat=150),dict(hub_width=142),dict(x1=24),dict(x2=299),
    dict(x2=75),dict(torque_nm=inf),dict(fy1=True),dict(poisson=.5),dict(required=.98),
    dict(diameters=(22,22)),dict(diameters=()),dict(diameters=(22,)*61),
    dict(combos=()),dict(combos=(Factors(),)*2),dict(combos=(Factors(),)*9),
    dict(torque_nm=0,combos=(Factors(0,0,1),)),dict(e_mpa=0),dict(density=-1),
    dict(displacement=0),dict(bearing_cap=0),dict(mass_cap=-1),dict(goal="便宜")
])
def test_invalid_specs(change):
    with pytest.raises(ValueError):
        Spec(**change)


@pytest.mark.parametrize("text",["扭矩改为60N","新增组合1、2","组合2改成0、0、0","组合2改为1、1、1",
    "组合2改为1、1、22","删除组合4","位移上限-1mm","扭矩2 3Nm","扭矩80Nm，另加键槽",
    "扭矩30Nm，扭矩60Nm","轮毂2向下-20N","轴承跨距不超过400mm","轮毂1向下200N，制造成本最低",
    "轴径25mm、28","轴颈长度0mm","轴身直径19、21mm","安全系数≤1.5","质量上限至少3kg"])
def test_atomic_edits_reject_partial_intent(text):
    s=Spec()
    with pytest.raises(ValueError):
        edit(s,text)
    assert s==Spec()


def test_chat_and_units():
    s=edit(Spec(),"请把扭矩改为80 N·m，安全系数至少2.5，位移上限0.12 mm")
    assert (s.torque_nm,s.required,s.displacement)==(80,2.5,.12)
    s=edit(s,"轮毂1向下950N，轮毂2侧向力改成-250 N")
    assert (s.fz1,s.fy2)==(-950,-250)
    assert edit(s,"扭角不超过0.2°").twist_deg==.2
    assert edit(s,"轴身直径25、28、32mm").diameters==(25,28,32)
    t=edit(s,"新增组合1、1、-2")
    assert edit(t,"删除组合4")==s and edit(t,"组合1改为1，2，3").combos[0]==Factors(1,2,3)
    p=design(Spec())
    assert "质量相差" in query(p,28,"比较24和28 mm")
    assert "超限" in query(p,28,"为什么不选25mm？")
    assert "轮毂 1" in query(p,28,"哪个组合控制设计")
    with pytest.raises(ValueError):
        query(p,28,"为什么不选26mm")
    assert query(p,28,"扭矩80Nm") is None


def test_explain_each_combination_and_controlling_limit():
    p=design(Spec())
    answer=query(p,28,"组合2怎么算的？")
    for value in ("(450, -1275)","(-480, -600)","117 N·m","(-202, 1095)","(232, 780)","62.601"):
        assert value in answer
    assert "-65 N·m" in query(p,28,"组合3的载荷")
    assert "80.8738%" in query(p,28,"哪项最接近上限")
    assert "超限" in query(p,25,"查看利用率")
    with pytest.raises(ValueError,match="编号"):
        query(p,28,"组合4怎么算的")
    key=design(drive_example())
    assert "平键挤压应力" in query(key,32,"哪个限制最紧")
    assert "平键挤压超限" in query(key,30,"组合2的载荷")


def test_utilization_at_exact_threshold_and_with_mass():
    s=Spec(fy1=0,fy2=0,fz1=-500,fz2=-500,bearing_cap=500,mass_cap=.5,
           combos=(Factors(1,1,0),Factors(0,0,-1)))
    o=design(s).options[0]
    motion,twist,stress,reaction,mass=limits(s,o)
    assert (motion.number,twist.number,reaction.number,mass.number)==(1,2,1,None)
    assert reaction.usage2==1 and reaction.verdict=="恰达上限"
    assert stress.cap==100 and mass.verdict=="超限"
    assert LIMITS[3] not in o.failures and LIMITS[4] in o.failures


def test_different_signed_actions_and_different_peaks():
    s=Spec(combos=(Factors(1,1,0),Factors(0,0,2)))
    r1,r2=design(s).options[0].results
    assert r1.move2>0 and r1.twist==0 and r2.move2==0 and r2.twist>0
    assert r1.critical.tau==r2.critical.sigma2==0


def test_report_csv_and_restore_all_selected_cases():
    p=design(Spec())
    rows=list(csv.DictReader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
    assert len(rows)==27 and all(None not in r and None not in r.values() for r in rows)
    assert float(rows[1]["轮毂1_Fz_N"])==-1275
    assert float(rows[1]["传递扭矩_Nm"])==117
    assert rows[1]["强度控制位置"]=="轮毂 1"
    raw=html_bytes(p,7,2)
    assert verify(raw)==(p,7,2)
    for bad in [b"x"*1048577,raw[:-1],raw.replace(b"1.45187",b"1.45186"),raw.replace(b"300",b"100"),
                raw.replace(b"&quot;combo&quot;:2",b"&quot;combo&quot;:15"),b"\xff"]:
        assert bad!=raw
        with pytest.raises(ValueError):
            verify(bad)
    with pytest.raises(ValueError):
        html_bytes(p,True)


def test_cad_edges_are_reused_with_opposite_sense():
    s=Spec()
    raw=step(s,28).decode()
    assert raw.count("CYLINDRICAL_SURFACE(")==3 and raw.count("ADVANCED_FACE(")==10
    edges=re.findall(r"(#\d+)=EDGE_CURVE",raw)
    assert len(edges)==18
    for e in edges:
        assert sorted(re.findall(r"ORIENTED_EDGE\('',\*,\*,"+e+r",\.(.)\.\)",raw))==["F","T"]
    assert profile(s,28)==((-9,10),(9,10),(9,14),(291,14),(291,10),(309,10))
    with pytest.raises(ValueError):
        step(s,29)
