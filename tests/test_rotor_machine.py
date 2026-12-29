"""接触、塑性、热平衡、界面扭矩和装配历程的回归试验。"""
from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import numpy as np
import pytest

from rotor import assess,example_settings
from rotor_cycle import Schedule,encode_cycle,read_cycle
from rotor_cycle_report import package,joints,question,compare
from rotor_contact import Setup
from rotor_options import Options
from rotor_cli import main
from shaft import gear_example


@pytest.fixture(scope="module")
def engine():
    pytest.importorskip("scipy")
    from rotor_machine import solve
    s = gear_example()
    p = assess(s,example_settings(s))
    def run(c=Schedule(),m=Setup(),o=Options()):
        return solve(p,p.preferred,2,m,o,c)
    return run


@pytest.mark.parametrize("changes",[dict(steps=True),dict(steps=1),dict(level=3),dict(specific=0),
    dict(duration=0),dict(scale=-1),dict(conversion=2),dict(hardening=float("inf")),dict(tangent=0)])
def test_bounds(changes):
    with pytest.raises(ValueError):
        Schedule(**changes)


def test_cycle_settings():
    cfg = Schedule(scale=4)
    data = encode_cycle(cfg)
    assert read_cycle(data)==cfg
    for bad in [b'{}',b'{"scale":1,'+data[1:],b' '*8200,b'null']:
        with pytest.raises(ValueError):
            read_cycle(bad)
    times = list(cfg.timeline())
    assert len(times)==9 and times[-1][1]==0 and sum(x[0] for x in times)==90
    assert main(["--machine","--steps","3"])==0


@pytest.mark.parametrize("c",[Schedule(),Schedule(steps=5,cooling=19),Schedule(steps=3,cooling=0),
                              Schedule(duration=.01,cooling=86400,steps=80,scale=0)])
def test_half_step_preserves_load_path(c):
    refined = list(c.timeline(half_step=True))
    base = list(c.timeline())
    assert len(refined)==2*len(base)
    last = 0.
    for (dt,factor,hot),left,right in zip(base,refined[::2],refined[1::2],strict=True):
        assert left==(dt/2,(last+factor)/2,hot)
        assert right==(dt/2,factor,hot)
        last = factor
    assert sum(dt for dt,_,hot in refined if hot)==pytest.approx(c.duration)


def test_radial_return(engine):
    from rotor_laws import metal
    from rotor_solid import elasticity,equivalent
    z = np.zeros((1,6))
    # 单轴试应力 380 MPa，独立检查塑性增量、体积不变和一致切线。
    E,nu,H = 200000,.3,1500
    strain = np.array([[1.,-nu,-nu,0,0,0]])*380/E
    def force(x):
        return metal(x,z,np.zeros(1),E,nu,200,H)
    sig,eps,a,idx,dc = force(strain)
    assert a[0]==pytest.approx(180/(3*E/(2*(1+nu))+H))
    assert equivalent(sig)[0]==pytest.approx(200+H*a[0])
    assert abs(eps[0,:3].sum())<1e-14
    C = elasticity(E,nu)
    for i in range(6):
        h = np.eye(6)[i]*1e-8
        tangent = (force(strain+h)[0]-force(strain-h)[0])/2e-8
        assert np.allclose(tangent[0],(C+dc[0])[:,i],rtol=1e-6,atol=1e-5)
    unloaded = metal(eps,eps,a,E,nu,200,H)
    assert not unloaded[0].any() and np.array_equal(unloaded[2],a)


def test_stick_slide_and_open(engine):
    from rotor_laws import coulomb
    loc = np.array([[.01,.001,0],[.01,.006,.008],[-.01,.02,0]])
    def law(x):
        return coulomb(x,np.zeros(3),np.zeros((3,2)),np.zeros((3,2)),1000,500,.2)
    t,D,s,w = law(loc)
    assert np.allclose(t,[[10,.5,0],[10,1.2,1.6],[0,0,0]])
    assert np.allclose(s,[0,.006,0]) and np.allclose(w,[0,.012,0])
    for i in range(3):
        h = np.eye(3)[i]*1e-8
        assert np.allclose((law(loc+h)[0]-law(loc-h)[0])/2e-8,D[:,:,i],atol=1e-6)


@pytest.mark.parametrize("query,canonical",[
    ("请问，哪里应力最集中？","应力集中在哪"),("这根轴发生屈服了吗？","轴有没有屈服"),
    ("最高温度是多少？","最高温度"),("最大塑性应变在哪里？","塑性峰值在哪"),
    ("哪个地方发生了滑移？","哪里滑移"),
])
def test_readonly_machine_queries(query,canonical):
    assert question(None,query)==question(None,canonical) and question(None,query)
    assert question(None,query+"顺便把转速改为900") is None


def test_machine_and_power_balance(engine):
    a = engine()
    m = a.model
    assert len(m.grid.cells)==576 and set(m.regions)==set(range(7))
    assert len(a.frames)==10 and len(m.joints)==4
    assert max(f.temp.max() for f in a.frames)==pytest.approx(34.9967,abs=.001)
    assert a.frames[-1].temp.max()<a.frames[6].temp.max()
    assert not a.frames[-1].alpha.any()
    loads = a.study.preferred.option.results[1]
    for f in a.frames:
        assert np.allclose(f.reactions,np.asarray(loads.reactions,float)*f.factor,atol=.001)
        assert np.min(f.traction[:,0])>=0 and np.max(f.opening*f.traction[:,0])<1e-9
        assert np.all(np.linalg.norm(f.traction[:,1:],axis=1)<=.12*f.traction[:,0]+1e-8)
        assert f.residual<1e-7
        for sign,values in zip((1,-1),list(joints(a,f))[2:]):
            assert values[-1]+values[-2]==pytest.approx(sign*float(loads.actions[-1])*f.factor/1000,abs=1.e-4)
    total = sum(f.external_j+f.plastic_j+f.friction_j-f.rejected_j for f in a.frames)
    assert total==pytest.approx(a.frames[-1].storage_j,abs=1.e-5)
    assert "摩擦热" in question(a,"瞬态温度？")
    # 只在轮毂引入塑性累积，轴本体应继续报告弹性结果。
    hub = a.model.regions==3
    last = replace(a.frames[-1],alpha=hub.astype(float)*.001,
                   vm=np.where(hub,201.5,a.frames[-1].vm))
    sample = replace(a,frames=(*a.frames[:-1],last))
    assert "发生塑性变形" in question(sample,"有没有屈服")
    shaft = question(sample,"这根轴发生屈服了吗？")
    assert "仅统计阶梯轴" in shaft and "未检出塑性" in shaft and "201.5" not in shaft


def test_overload_and_archive(engine):
    a = engine(Schedule(scale=4))
    assert a.frames[-1].alpha.max()==pytest.approx(.000250191,rel=.0001)
    assert sum(f.plastic_j for f in a.frames)>0
    assert "发生塑性变形" in question(a,"有没有屈服")
    for f,g in zip(a.frames,a.frames[1:]):
        assert np.all(g.alpha>=f.alpha)
    with ZipFile(BytesIO(package(a))) as z:
        assert z.testzip() is None and len(z.namelist())==11
        assert len(z.read("history.csv").splitlines())==11
        assert len(z.read("joints.csv").splitlines())==41
        assert read_cycle(z.read("cycle.json"))==a.cycle
        assert b"gauss_max_PEEQ" in z.read("last.vtk")


def test_time_check_preserves_results(engine):
    a = engine(Schedule(scale=4))
    original = package(a)
    assert "--machine-check time" in question(a,"时间步对照")
    check = compare(a,"time")
    assert compare(a,"time") is check
    assert "不能证明收敛" in question(a,"整机收敛了吗？")
    assert "--machine-check mesh" in question(a,"网格对照")
    assert not check.changed_yield
    assert check.rows[0][-1] is None
    assert check.rows[0][3]==pytest.approx(.10185,abs=.0001)
    assert check.rows[4][4]==pytest.approx(.04623,abs=.0001)
    assert len(check.history)==19
    assert sum(x[10] for x in check.history)==pytest.approx(4800)
    for f,row in zip(a.frames,check.history[::2],strict=True):
        assert (f.time,f.phase,f.factor)==row[:3]
    with ZipFile(BytesIO(original)) as before,ZipFile(BytesIO(package(a))) as after:
        assert set(after.namelist())-set(before.namelist())=={"checks.csv","time-history.csv"}
        for name in before.namelist():
            if name!="machine.html":
                assert before.read(name)==after.read(name)
        assert check.message in after.read("machine.html").decode()
        assert len(after.read("checks.csv").splitlines())==8


def test_mesh_check_direction_and_failure(engine,monkeypatch):
    import rotor_machine
    a = engine(Schedule(steps=2,cooling=0))
    with pytest.raises(ValueError):
        compare(a,"unknown")
    assert not a.checks
    # 从网格 4 发起对照时也始终从粗到细列出，并检查跨越屈服时的警告。
    b = replace(a,checks={},cycle=replace(a.cycle,level=4),frames=(*a.frames[:-1],
                replace(a.frames[-1],alpha=np.array([.001]))))
    monkeypatch.setattr(rotor_machine,"rerun",lambda *_:a.frames)
    check = compare(b,"mesh")
    assert check.changed_yield and "屈服判断不同" in check.message
    assert check.rows[4][1:]==(0,.1,.1,None)
    assert check.rows[-1][-1] is None
    assert not a.checks


@pytest.mark.parametrize("fit",[-20,0])
def test_clearance_unload(engine,fit):
    a = engine(m=Setup(fit_um=fit))
    assert a.frames[-1].factor==0 and a.frames[4].opening.max()>0


def test_zero_friction_and_guard(engine):
    a = engine(m=Setup(friction=0))
    assert all(f.friction_j==0 for f in a.frames)
    with pytest.raises(ValueError,match="夹紧"):
        engine(m=Setup(preload=0))


def test_cli(engine,tmp_path):
    dest = tmp_path/"整机.zip"
    args = ["--machine-zip",str(dest),"--steps","2","--cooling","0"]
    assert main(args)==2 and not dest.exists()
    assert main([*args,"--confirm","--motion-zip",str(dest)])==2
    assert main([*args,"--confirm","--ask","哪里滑移"])==0
    assert main([*args,"--confirm"])==2
    checked = tmp_path/"时间.zip"
    assert main(["--machine-check","time","--steps","2","--cooling","0","--confirm",
                 "--ask","时间步对照","--machine-zip",str(checked)])==0
    with ZipFile(checked) as z:
        assert len(z.read("time-history.csv").splitlines())==6
