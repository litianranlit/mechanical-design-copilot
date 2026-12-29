"""自适应扫掠、守恒量、阈值和原始结果留存。"""
import csv
from dataclasses import replace
from io import BytesIO,StringIO
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

from rotor_cycle import AdaptOptions,Schedule
from rotor_cycle_report import package,question
from rotor_cli import main


@pytest.mark.parametrize("kw",[dict(rounds=0),dict(rounds=6),dict(rounds=True),
    dict(tolerance=0),dict(tolerance=float("nan")),dict(tolerance=21),dict(cross=1),dict(max_sectors=48)])
def test_input(kw):
    with pytest.raises(ValueError):
        AdaptOptions(**kw)


@pytest.fixture(scope="module")
def inputs():
    pytest.importorskip("scipy")
    from rotor import assess,example_settings
    from rotor_contact import Setup
    from rotor_options import Options
    from shaft import gear_example
    s = gear_example()
    study = assess(s,example_settings(s))
    return study,study.preferred,2,Setup(),Options(),Schedule(scale=4)


@pytest.fixture(scope="module")
def base(inputs):
    from rotor_machine import solve
    return solve(*inputs)


def test_cli_preview_and_invalid(capsys):
    assert main(["--adapt","--adapt-rounds","2","--adapt-tol","3"])==0
    assert "仅预览" in capsys.readouterr().out
    assert main(["--adapt-tol","nan"])==2
    assert main(["--adapt-rounds","0"])==2
    assert main(["--adapt-sectors","32"])==0
    assert "max_sectors=32" in capsys.readouterr().out
    assert "--adapt" in question(None,"塑性收敛了吗")


@pytest.mark.parametrize("extra",[0,2,4])
def test_conforming_mesh_and_conservation(inputs,extra):
    from rotor_machine import Solver
    from rotor_machine_mesh import Refinement
    original = Solver(*inputs)
    x = np.unique(original.model.grid.xyz[:,0])
    plan = Refinement(tuple((x[:-1]+x[1:])/2),tuple((k,.5) for k in range(6)),extra)
    # 只细分每个配合带的一侧，检验非均匀面积权重和中截面位置。
    plan = replace(plan,planes=plan.planes[::2])
    new = Solver(*inputs,refinement=plan)
    m,old = new.model,original.model
    assert np.all(new.det>0) and len(m.radial)==len(m.grid.cells)
    if extra==0:
        assert new.det.sum()==pytest.approx(original.det.sum(),rel=1.e-12)
        assert new.capacity.sum()==pytest.approx(original.capacity.sum(),rel=1.e-12)
    assert m.watts.sum()==pytest.approx(old.watts.sum())
    assert m.convection.sum()==pytest.approx(old.convection.sum())
    assert abs(m.preload).sum()==pytest.approx(abs(old.preload).sum())
    for field in ("preload","load"):
        def resultants(model):
            f = getattr(model,field).reshape(-1,3)
            return np.r_[f.sum(axis=0),np.cross(model.grid.xyz,f).sum(axis=0)]
        assert np.allclose(resultants(m),resultants(old),atol=1.e-7)
    for a,b in zip(old.joints,m.joints,strict=True):
        assert np.allclose(m.grid.xyz[b.inner],m.grid.xyz[b.outer])
        assert np.all(b.area>0)
        assert b.area.sum()==pytest.approx(a.area.sum())
        assert m.grid.xyz[b.inner,0]@b.area==pytest.approx(old.grid.xyz[a.inner,0]@a.area,abs=1.e-8)
        assert np.linalg.norm(b.area@b.normal)<1.e-8


def test_measures_and_marking(base):
    from rotor_adaptive import mark,measure
    from rotor_machine_mesh import Refinement
    reading = measure(base)
    assert reading.part=="阶梯轴" and reading.location[0]==pytest.approx(112.35288568)
    assert reading.strain==pytest.approx(.000250191,rel=.0001)
    assert reading.integral==pytest.approx(1.56547481,rel=.0001)
    assert 0<reading.volume<base.model.volumes.sum()
    assert reading.integral<reading.volume*reading.strain
    plan = mark(base,Refinement())
    assert 116.25 in plan.planes and (1,.5) in plan.layers
    assert 0<len(plan.planes)<=4
    # 以独立塑性功界限约束高斯点积分，防止错误地套用单元最大值。
    heat = sum(f.plastic_j for f in base.frames)
    work = heat*1000/base.cycle.conversion
    assert 200*reading.integral<=work<=(200+1500*reading.strain)*reading.integral


def test_no_false_pass(base):
    from rotor_adaptive import measure,acceptable,changes
    v = measure(base)
    opt = AdaptOptions()
    assert acceptable(v,v,opt)
    for diff in [dict(part="A 内圈"),dict(strain=v.strain*1.06),dict(integral=v.integral*.9),
                 dict(stress=v.stress*.91),dict(strain=0)]:
        assert not acceptable(v,replace(v,**diff),opt)
    z = replace(v,strain=0.,integral=0.,volume=0.,part="—")
    assert changes(z,v)[:2]==(None,None)
    assert not acceptable(z,v,opt) and acceptable(z,z,opt)


def test_adaptive_run_and_export(base):
    from rotor_adaptive import adapt
    a = replace(base,adaptive=None)
    old = package(a)
    report = adapt(a,AdaptOptions(2,5))
    assert not report.stable and len(report.readings)==3
    assert [v.cells for v in report.readings]==[576,848,1184]
    assert report.readings[-1].strain==pytest.approx(.000516026,rel=.0002)
    assert set(report.plans[1].planes)<set(report.plans[2].planes)
    assert "未连续两轮" in question(a,"塑性收敛了吗？")
    assert "阶梯轴" in question(a,"塑性峰值在哪")
    assert "加密末轮" in question(a,"有没有屈服",view="加密末轮")
    assert a.frames is base.frames and a.model is base.model
    for before,after in zip(a.frames,report.final.frames,strict=True):
        assert (before.time,before.factor,before.phase)==(after.time,after.factor,after.phase)
        assert np.allclose(before.reactions,after.reactions,atol=.001)
        assert abs(after.balance)<1.e-5 and after.residual<1.e-7
    with ZipFile(BytesIO(package(a))) as new,ZipFile(BytesIO(old)) as orig:
        assert new.testzip() is None and len(new.namelist())==15
        assert all(new.read(n)==orig.read(n) for n in orig.namelist() if n!="machine.html")
        assert json.loads(new.read("adaptive.json"))["plans"][1]["planes_mm"]==list(report.plans[1].planes)
        assert b"CELLS 1184 " in new.read("adaptive-last.vtk")
        assert report.summary() in new.read("machine.html").decode()
        rows = list(csv.reader(StringIO(new.read("convergence.csv").decode("utf-8-sig"))))
        assert len(rows)==4 and rows[1][4]=="" and rows[3][-1]=="未达标"


def test_failed_round_keeps_completed_data(base,monkeypatch):
    import rotor_adaptive as ad
    a = replace(base,adaptive=None)
    original = ad.solve
    calls = []
    def stop(*args,**kw):
        calls.append(kw["refinement"])
        if len(calls)>1:
            raise ArithmeticError("测试中止")
        return original(*args,**kw)
    monkeypatch.setattr(ad,"solve",stop)
    report = ad.adapt(a,AdaptOptions(3,5,True))
    assert not report.stable and not report.cross_ok and len(report.readings)==2
    assert "第 2 轮停止" in report.reason and "测试中止" in report.cross_error
    assert report.final and a.frames==base.frames
    assert "周向复核未完成" in report.summary()


def test_elastic_early_stop(inputs):
    from rotor_adaptive import adapt
    from rotor_machine import solve
    a = solve(*inputs[:-1],Schedule(steps=2,cooling=0))
    report = adapt(a,AdaptOptions(5,20))
    assert report.stable and len(report.readings)==3
    assert "无法判断塑性区收敛" in report.summary()
    assert all(x.strain==0 and x.volume==0 for x in report.readings)
    assert "未检出" in question(a,"塑性峰值在哪")


def test_cli_combined(inputs,tmp_path):
    dest = tmp_path/"自适应复算.zip"
    args = ["--adapt-rounds","1","--machine-check","time","--steps","2","--cooling","0","--machine-zip",str(dest)]
    assert main(args)==2 and not dest.exists()
    assert main([*args,"--confirm","--ask","收敛性分析"])==0
    with ZipFile(dest) as z:
        assert {"convergence.csv","checks.csv","adaptive-last.vtk"}.issubset(z.namelist())
    assert main([*args,"--confirm"])==2


def test_published_case():
    with ZipFile(Path(__file__).parents[1]/"docs"/"adaptive.zip") as z:
        assert z.testzip() is None
        data = json.loads(z.read("adaptive.json"))
        assert data["checked_sectors"]==[16,24] and not data["cross_within_tolerance"]
        rows = list(csv.reader(StringIO(z.read("convergence.csv").decode("utf-8-sig"))))[1:]
        assert [int(row[1]) for row in rows]==[576,848,1184,1584,3488,5712]
        for a,b in zip(rows,rows[1:]):
            for col in (3,5,8):
                assert 100*(float(b[col])/float(a[col])-1)==pytest.approx(float(b[col+1]))
        assert b"CELLS 5712 " in z.read("angular-last.vtk")
        assert b"CELLS 1584 " in z.read("adaptive-last.vtk")
        with ZipFile(Path(__file__).parents[1]/"docs"/"adaptive32.zip") as fine:
            assert fine.testzip() is None
            report = json.loads(fine.read("adaptive.json"))
            assert report["checked_sectors"]==[16,24,32] and not report["cross_within_tolerance"]
            assert z.read("convergence.csv").splitlines()==fine.read("convergence.csv").splitlines()[:-1]
            assert b"CELLS 8256 " in fine.read("angular-last.vtk")


def test_angular_stopping_and_retry(base,monkeypatch):
    import rotor_adaptive as ad
    a = replace(base,adaptive=None)
    original = ad.solve
    attempts = []
    def trial(*args,**kw):
        extra = kw["refinement"].extra
        attempts.append(extra)
        if extra==0:
            return original(*args,**kw)
        if extra==4 and attempts.count(4)==1:
            raise ValueError("超过预算")
        return base
    monkeypatch.setattr(ad,"solve",trial)
    options = AdaptOptions(1,5,True,32)
    report = ad.adapt(a,options)
    assert len(report.cross)==1 and "超过预算" in report.summary()
    assert not report.cross_ok
    report = ad.adapt(a,options)
    assert attempts==[0,2,4,4] and report.cross_ok
    assert report.angular_run is base and not report.stable
    assert len(list(report.rows()))==4
    assert "周向复核" in question(a,"有没有屈服",view="周向复核")
    with ZipFile(BytesIO(package(a))) as z:
        assert json.loads(z.read("adaptive.json"))["max_sectors"]==32
        assert "angular-history.csv" in z.namelist()
    report = ad.adapt(a,replace(options,cross=False))
    assert not report.cross and report.angular_run is None


def test_mesh_size_guard(inputs):
    from rotor_machine_mesh import Refinement,build
    with pytest.raises(ValueError,match="周向"):
        build(*inputs,refinement=Refinement(extra=8))
    with pytest.raises(ValueError,match="预算"):
        build(*inputs,refinement=Refinement(tuple(range(95,185)),(),6))
    for invalid in [Refinement((-100,)),Refinement(layers=((2,1.),)),Refinement((80.000001,))]:
        with pytest.raises(ValueError):
            build(*inputs,refinement=invalid)
