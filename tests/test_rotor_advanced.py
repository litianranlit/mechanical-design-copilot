"""局部非线性接触、热应变、陀螺分裂和受限选点的可复算检查。"""
from dataclasses import replace
from io import BytesIO
from math import pi
from zipfile import ZipFile

import pytest
import numpy as np

from rotor import assess, example_settings
from rotor_advanced import package, question, review
from rotor_cli import main
from rotor_contact import Setup, contacts
from rotor_critical import build_rotor, crossings, critical, frequencies, forced
from rotor_input import decode
from rotor_motion import read_setup
from rotor_options import Options, GOALS, read_options, save_options
from shaft import gear_example


@pytest.fixture(scope="module")
def problem():
    s = gear_example()
    p = assess(s,example_settings(s))
    return p,p.preferred


@pytest.fixture(scope="module")
def local(problem):
    pytest.importorskip("scipy")
    from rotor_thermal import LocalModel
    p,r = problem
    return LocalModel(p.plan.spec,r.diameter,60,Options(),Setup().radial)


@pytest.mark.parametrize("kwargs",[
    dict(level=True),dict(watts1=-2),dict(watts2=float("nan")),dict(transfer=0),
    dict(film=-1),dict(expansion=-12),dict(rounds=13),dict(goal="忽略检查"),dict(margin=100),
    dict(ambient=1e100),dict(minimum=-1),dict(pressure=0)])
def test_parameters(kwargs):
    with pytest.raises(ValueError):
        Options(**kwargs)


def test_strict_input():
    cfg = Options(goal=GOALS[1],watts2=1.25)
    data = save_options(cfg)
    assert read_options(data)==cfg
    for raw in (b"{}",b"{}"*5000,b"null",b'{"film":23,'+data[1:],b'{" extra":0,'+data[1:],
                data.replace(b"1.25",b"NaN")):
        with pytest.raises(ValueError):
            read_options(raw)
    assert "请在" in question(None,"临界转速")
    assert question(None,"轴承寿命") is None
    assert main(["--advanced"])==0


@pytest.mark.parametrize("fit",[-45,-2,0,5,25])
def test_thermal_equilibrium_and_opening(local,fit):
    f = local.solve((1200,-340),fit,35)
    p = f.pair
    assert f.ends+f.convection==pytest.approx(35,abs=1e-8)
    assert p.area.sum()==pytest.approx(pi*30*32)
    assert np.allclose(p.normals.T@(f.pressure*p.area),[-1200,340],atol=1e-6)
    delta = f.displacement[p.inside,1:]-f.displacement[p.outside,1:]
    closure = np.sum(delta*p.normals,axis=1)+fit/2000
    assert np.allclose(f.pressure,2200*np.maximum(0,closure))
    assert np.max(f.pressure*f.opening)<1e-8 and f.residual<1e-8
    assert np.allclose(f.opening,np.maximum(-closure,0))
    if fit<0:
        assert 0<f.fraction<.5 and f.steps>1
    if fit>20:
        assert f.fraction==pytest.approx(1)
    assert f.vtk().count(b"LOOKUP_TABLE default")==5


def test_uniform_expansion_and_open_gap(local):
    z = local.solve((0,0),-20,0)
    assert z.pressure.max()==0 and z.stress.max()<1e-7
    assert np.allclose(z.opening,.01)
    assert np.allclose(z.temperature,25)
    assert np.allclose(z.displacement,z.pair.grid.xyz*5*12e-6,atol=1e-10)
    cold = local.solve((0,0),16,0)
    hot = local.solve((0,0),16,80)
    assert hot.pressure.mean()<cold.pressure.mean()
    assert hot.temperature.max()>cold.temperature.max()


def test_heat_linear_and_no_expansion(problem):
    pytest.importorskip("scipy")
    from rotor_thermal import LocalModel
    p,r = problem
    sys = LocalModel(p.plan.spec,r.diameter,60,Options(expansion=0),2200)
    a,b = (sys.solve((250,470),15,w) for w in (20,40))
    assert np.allclose(2*(a.temperature-25),b.temperature-25)
    assert np.allclose(a.pressure,b.pressure)
    assert np.allclose(a.stress,b.stress)
    with pytest.raises(ValueError):
        LocalModel(p.plan.spec,30,200,Options(),2200)


def test_symmetry_and_independent_formulations():
    pytest.importorskip("scipy")
    from rotor_advanced_audit import check_heat,check_spin
    assert check_heat(172000000,4)["fields"]==3
    assert check_spin(173000000,4)["roots"]==8


@pytest.mark.parametrize("fit",[16,-20])
def test_crossings_match_branches(problem,fit):
    m = Setup(fit_um=fit)
    rotor = build_rotor(*problem,m,contacts(*problem,2,m)[0])
    assert np.allclose(rotor.gyro,-rotor.gyro.T)
    roots = crossings(rotor)
    assert len(roots)==8 and max(h.residual for h in roots)<1e-6
    for h in roots[:4]:
        assert min(abs(frequencies(rotor,h.rpm)*60-h.rpm))<1e-5
    if fit==16:
        assert roots[0].rpm==pytest.approx(23448.7143,rel=1e-7)
        assert roots[1].rpm==pytest.approx(24156.1449,rel=1e-7)
        assert (roots[0].whirl,roots[1].whirl)==("反向","正向")
    static = replace(rotor,gyro=0*rotor.gyro,modal_gyro=0*rotor.modal_gyro)
    assert np.allclose([q.rpm for q in crossings(static)],60*frequencies(static,0))
    assert np.allclose(frequencies(static,22000),frequencies(static,0))
    double = replace(m,unbalance1=30,unbalance2=20)
    assert np.allclose(forced(rotor,double,1500),2*np.array(forced(rotor,m,1500)))


def test_critical_scan_and_block(problem):
    c = critical(*problem,2,Setup(stop_rpm=20000))
    assert c.rpm[-1]==20000 and c.nearest.rpm>c.limit
    assert np.isclose(c.separation,100*abs(c.nearest.rpm-c.current)/c.current)
    with pytest.raises(ValueError):
        critical(*problem,2,Setup(preload=0))
    with pytest.raises(ValueError):
        critical(*problem,2,Setup(stop_rpm=600))


def test_stopped_report(problem,local):
    a = review(*problem,2,Setup(separate_a=5000),Options(),search=True)
    assert a.spin is None and a.search is None and "暂停" in a.blocked
    with ZipFile(BytesIO(package(a))) as z:
        assert "campbell.csv" not in z.namelist()
        assert "iterations.csv" not in z.namelist()
        assert "hub1.vtk" in z.namelist() and "失去夹紧" in z.read("advanced.html").decode()


@pytest.mark.parametrize("answer,ok",[("2 [end of text]\n",True),("1",True),("3.0",False),
                                       ("5",False),("2\n另加说明",False)])
def test_model_choices(local,monkeypatch,answer,ok):
    import local_llm
    from rotor_search import select_with_model
    monkeypatch.setattr(local_llm,"compose",lambda *x:answer)
    points = [(30,16),(32,4),(35,8)]
    point,origin = select_with_model(points,[],GOALS[0])
    assert point in points
    assert ("选点" in origin)==ok
    assert point==points[int(answer[0])-1 if ok else 0]


def test_optimization_trace(problem,local,monkeypatch):
    import local_llm
    from rotor_search import optimize
    monkeypatch.setattr(local_llm,"compose",lambda *args:"2")
    a = optimize(*problem,Setup(),Options(level=2,rounds=4),use_ai=True)
    assert len(a.rows)==len(set((t.diameter,t.fit) for t in a.rows))==4
    assert "选点" in a.rows[1].origin and "高斯过程" in a.rows[-1].origin
    assert a.best.passed and a.best.mass<=a.rows[0].mass
    assert a.verify_level==4 and a.checks[-1].passed
    bad = optimize(*problem,Setup(),Options(level=2,temperature=0,rounds=3))
    assert bad.best is None and all("温度超限" in t.failures for t in bad.rows)


def test_report_and_replay(problem,local,tmp_path):
    p,row = problem
    opt = Options(goal=GOALS[1],rounds=5)
    a = review(p,row,2,Setup(),opt,search=True)
    b = a.search.best
    assert b.passed and b.peak<a.search.rows[0].peak
    assert "临界" in question(a," 临界转速？") and "轴端导热" in question(a,"热平衡")
    assert "全部载荷组合" in question(a,"自动优化结果")
    with ZipFile(BytesIO(package(a))) as z:
        assert z.testzip() is None and len(z.namelist())==15 and "mesh_check.csv" in z.namelist()
        assert decode(z.read("winner/input.json"))==(p.plan.spec,p.settings,b.diameter,2)
        assert read_setup(z.read("winner/motion.json")).fit_um==b.fit
        assert len(z.read("iterations.csv").splitlines())==6
        assert len(z.read("interface1.csv").splitlines())==a.fields[0].pair.count+1
        for key in ("input.json","advanced.json","motion.json"):
            (tmp_path/key).write_bytes(z.read(key))
    target = tmp_path/"复核.zip"
    args = ["--previous",str(tmp_path/"input.json"),"--motion-json",str(tmp_path/"motion.json"),
            "--advanced-json",str(tmp_path/"advanced.json"),"--advanced-zip",str(target)]
    assert main(args)==2 and not target.exists()
    assert main([*args,"--confirm","--motion-zip",str(target)])==2 and not target.exists()
    assert main([*args,"--confirm","--optimize"])==0
    with ZipFile(target) as z:
        assert read_options(z.read("advanced.json"))==opt
        assert "减振优先" in z.read("advanced.html").decode()
    assert main([*args,"--confirm"])==2


def test_candidate_rejected_by_second_grid(problem,local):
    from rotor_search import optimize
    from rotor_advanced import trace_rows
    a = optimize(*problem,Setup(),Options(level=2,rounds=1,temperature=38))
    assert a.rows[0].passed and a.rows[0].temp<38
    assert a.best is None and a.checks[0].temp>38
    assert "温度超限" in a.checks[0].failures
    assert next(trace_rows(a))[-1]=="相邻网格未通过"
