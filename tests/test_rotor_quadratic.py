"""圆柱曲面插值、截面内力、载荷与历程归档的独立对照。"""
from dataclasses import replace
from math import pi, sqrt
from pathlib import Path
from zipfile import ZipFile
import csv
import io
import json

import numpy as np
import pytest

from rotor_cycle import Schedule,encode_cycle,read_cycle
from rotor_cli import main


def test_order_format():
    old = encode_cycle(Schedule())
    assert b'"order"' not in old and read_cycle(old).order==1
    cfg = Schedule(order=2)
    assert read_cycle(encode_cycle(cfg))==cfg
    for key in (0,3,True,2.0,"2"):
        with pytest.raises(ValueError):
            Schedule(order=key)
    with pytest.raises(ValueError):
        replace(cfg,level=4)
    with pytest.raises(ValueError):
        read_cycle(old.replace(b'"steps"',b'"order"'))
    with pytest.raises(ValueError):
        read_cycle(b'{"order":1,"order":2,'+old[1:])


def test_cli_order_validation(capsys):
    assert main(["--quadratic","--machine-grid","4"])==2
    assert main(["--quadratic","--adapt-sectors","24"])==2
    assert main(["--linear","--adapt-sectors","16"])==2
    assert main(["--linear","--adapt-directions"])==2
    assert main(["--quadratic","--adapt-directions","--adapt-angle"])==0
    assert "max_sectors=16" in capsys.readouterr().out


@pytest.fixture(scope="module")
def engine():
    pytest.importorskip("scipy")
    from rotor import assess,example_settings
    from rotor_machine import Solver
    from rotor_contact import Setup
    from rotor_options import Options
    from shaft import gear_example
    s = gear_example()
    p = assess(s,example_settings(s))
    return Solver(p,p.preferred,2,Setup(),Options(),Schedule(order=2,scale=4,steps=2,cooling=0))


def test_rational_shape(engine):
    from rotor_quadratic import NODES,basis
    m = engine.model
    w = m.weights[m.grid.cells[:32]]
    for i,node in enumerate(NODES):
        N,_ = basis(node,w)
        assert np.allclose(N,np.eye(27)[i])
    q = np.array([.13,-.42,.28])
    N,dN = basis(q,w)
    assert np.allclose(N.sum(axis=1),1) and np.allclose(dN.sum(axis=1),0)
    for k,h in enumerate(np.eye(3)*1.e-6):
        numeric = (basis(q+h,w)[0]-basis(q-h,w)[0])/2.e-6
        assert np.allclose(dN[:,:,k],numeric,atol=1.e-9)
    with pytest.raises(ArithmeticError):
        basis(q,np.zeros_like(w))


def test_curves_and_volume(engine):
    from rotor_quadratic import basis,linearized
    s,m = engine.spec,engine.model
    g = m.grid
    assert engine.det.shape==(27,len(g.cells)) and g.cells.shape[1]==27
    assert np.min(engine.det)>0 and np.min(engine.capacity)>0
    exact = pi/4*((s.span-s.seat)*engine.diameter**2+2*s.seat*s.journal**2)
    assert engine.det[:,m.regions==0].sum()==pytest.approx(exact,rel=5.e-6)
    for band,r in ((0,s.journal/2),(1,engine.diameter/2)):
        ids = g.cells[(m.radial[:,0]==band)&(m.radial[:,2]==1)]
        for v in np.linspace(-1,1,21):
            shape,_ = basis([1,v,.31],m.weights[ids])
            pts = np.einsum("ei,eij->ej",shape,g.xyz[ids])
            assert np.max(abs(np.linalg.norm(pts[:,1:],axis=1)-r))<1.e-11
    visual = linearized(g)
    assert visual.cells.shape==(len(g.cells)*8,8)
    assert np.array_equal(np.unique(visual.cells),np.arange(len(g.xyz)))


def test_affine_patch(engine):
    # 刚体转动、平移和常应变叠加。将自然坐标下的应变矩阵与物理场直接对照。
    xyz = engine.model.grid.xyz
    u = xyz@np.array([[1.,-2.,0.],[2.,3.,0.],[0.,0.,4.]])+[1.,5.,7.]
    strain = (engine.B@u.ravel()[engine.dofs][None,:,:,None])[...,0]
    assert np.max(abs(strain-[1.,3.,4.,0.,0.,0.]))<1.e-10


def test_interface_and_loading(engine):
    m,s = engine.model,engine.spec
    xyz = m.grid.xyz
    assert np.allclose(m.map@xyz.ravel(),0)
    assert m.watts.sum()==pytest.approx(engine.thermal.watts1+engine.thermal.watts2)
    assert np.allclose(m.preload.reshape(-1,3).sum(axis=0),0)
    for j in m.joints:
        assert not np.intersect1d(j.inner,j.outer).size and np.min(j.area)>0
        assert np.allclose(xyz[j.inner],xyz[j.outer])
        assert j.area.sum()==pytest.approx(2*pi*j.radius*np.ptp(xyz[j.inner,0]),rel=1.e-10)
    from rotor import assess,example_settings
    row = assess(s,example_settings(s)).preferred
    fy,fz,gy,gz,t = row.option.results[1].actions
    for part,action in [(3,(fy,fz,t)),(4,(gy,gz,-t))]:
        ids = np.unique(m.grid.cells[m.regions==part])
        force = m.load.reshape(-1,3)[ids]
        expected_y,expected_z,expected_t = map(float,action)
        assert np.allclose(force.sum(axis=0),[0,expected_y,expected_z])
        assert np.cross(xyz[ids],force).sum(axis=0)[0]==pytest.approx(expected_t)


@pytest.mark.parametrize("mode",["zero","tension","bending","torsion"])
def test_section_integrals(engine,mode):
    from rotor_hotspots import sections
    m = engine.model
    stress = np.zeros((*m.volumes.shape,6))
    y,z = m.gauss_xyz[:,:,1],m.gauss_xyz[:,:,2]
    if mode=="tension":
        stress[:,:,0] = 90
    elif mode=="bending":
        stress[:,:,0] = 3*y
    elif mode=="torsion":
        stress[:,:,3],stress[:,:,5] = -4*z,4*y
    cuts = sections(m,engine.spec,engine.diameter,stress,np.zeros_like(y))
    assert len(cuts)>20 and len({c.diameter for c in cuts})==2
    for c in cuts:
        exact = {"zero":0,"tension":90,"bending":1.5*c.diameter,"torsion":sqrt(3)*2*c.diameter}[mode]
        assert c.nominal==pytest.approx(exact,rel=1.e-4)
        if mode=="zero":
            assert c.ratio is None
        if mode=="tension":
            assert c.ratio==pytest.approx(1,rel=1.e-5)


def test_short_quadratic_cli(tmp_path,capsys):
    pytest.importorskip("scipy")
    archive = tmp_path/"run.zip"
    assert main(["--confirm","--quadratic","--steps","2","--cooling","0","--load-scale","4",
                 "--ask","应力集中在哪","--machine-zip",str(archive)])==0
    assert "同截面名义值" in capsys.readouterr().out
    with ZipFile(archive) as z:
        assert z.testzip() is None and read_cycle(z.read("cycle.json")).order==2
        geo = json.loads(z.read("geometry.json"))
        assert len(geo["cells"][0])==27
        assert b"quadratic_parent" in z.read("last.vtk")
        assert b"CELLS 4608 " in z.read("last.vtk")
        assert len(z.read("sections.csv").splitlines())>len(z.read("hotspots.csv").splitlines())>2
        cuts = list(csv.reader(io.StringIO(z.read("sections.csv").decode("utf-8-sig"))))[1:]
        assert all(not row[12] for row in cuts if float(row[1])==0)
        assert any(row[12] for row in cuts if float(row[1])>0)


def test_split_directions(engine,monkeypatch):
    from types import SimpleNamespace
    import rotor_adaptive as adaptive
    from rotor_cycle import AdaptOptions
    from rotor_machine_mesh import Refinement
    from rotor_cycle_report import question
    from rotor import assess,example_settings
    s = engine.spec
    study = assess(s,example_settings(s))
    window = ("阶梯轴",96.,109.5)
    base = adaptive.Reading(576,5713,.001,.2,12.,200.,"阶梯轴",(102.,1.,2.),window,140.,.00001)
    last = replace(base,cells=840,strain=.0015)
    plan = Refinement((102.75,),((1,.5),))
    report = adaptive.Report(AdaptOptions(),(base,last),(Refinement(),plan),"",False,object())
    run = SimpleNamespace(order=2,adaptive=report,study=study,diameter=engine.diameter,
                          case=2,motion=engine.motion,thermal=engine.thermal,cycle=engine.cycle)
    calls = []
    def solve(*args,refinement,progress):
        calls.append(refinement)
        return refinement
    def measure(mesh,region):
        assert region==window
        return replace(base,strain=.0012 if mesh.planes else .0013)
    monkeypatch.setattr(adaptive,"solve",solve)
    monkeypatch.setattr(adaptive,"measure",measure)
    checked = adaptive.check_directions(run)
    assert checked is adaptive.check_directions(run) and checked.readings==report.readings
    assert calls==[Refinement(planes=plan.planes),Refinement(layers=plan.layers)]
    assert [r[3] for r in list(checked.direction_rows())[1:]]==pytest.approx([20,30,50])
    assert "仅轴向" in list(checked.direction_rows())[1] and "仅加密轴向" in question(run,"哪个方向更敏感")
    assert "对径向加密更敏感" in question(run,"轴向还是径向")
    run.adaptive = replace(checked,directions=(replace(base,strain=0),last))
    assert "至少一组未检出塑性" in question(run,"哪个方向更敏感")
    run.adaptive = replace(checked,directions=(replace(base,part="轮毂 1"),last))
    assert "零件发生切换" in question(run,"分方向复核")
    run.adaptive = report
    def fail(*a,**kw):
        raise ArithmeticError
    monkeypatch.setattr(adaptive,"solve",fail)
    with pytest.raises(ArithmeticError):
        adaptive.check_directions(run)
    assert run.adaptive is report and not report.directions


def test_recorded_convergence():
    docs = Path(__file__).resolve().parents[1]/"docs"
    def rows(z,name):
        return list(csv.reader(io.StringIO(z.read(name).decode("utf-8-sig"))))[1:]
    with ZipFile(docs/"quadratic.zip") as z:
        table = rows(z,"circumference.csv")
        assert [int(r[0]) for r in table]==[8,12,16]
        assert all(abs(float(r[i]))<=5 for r in table[1:] for i in (4,6,8))
        assert len(rows(z,"time-history.csv"))==18+1
    with ZipFile(docs/"quadratic-adaptive.zip") as z:
        table = rows(z,"convergence.csv")
        fixed = rows(z,"fixed-window.csv")
        assert len(table)==len(fixed)>=4
        assert len({tuple(r[1:4]) for r in fixed})==1
        assert float(table[0][3])==pytest.approx(.014544316,rel=1.e-5)
        assert abs(float(table[3][4]))>5 and abs(float(table[3][6]))<1
        data = rows(z,"directions.csv")
        assert len(data)==4 and float(data[-1][2])==float(table[-1][3])
        assert json.loads(z.read("adaptive.json"))["direction_check"] is True
    with ZipFile(docs/"quadratic-five.zip") as z:
        five = rows(z,"convergence.csv")
        assert five[:4]==table and len(five)==6
        assert abs(float(five[-1][4]))>10 and abs(float(five[-1][6]))<.01
        assert abs(float(rows(z,"fixed-window.csv")[-1][-1]))<.2
        assert not json.loads(z.read("adaptive.json"))["sweep_stable"]
