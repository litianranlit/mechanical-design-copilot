"""圆弧积分、夹紧协调、模态解析解和谐响应直接方程。"""
from dataclasses import replace
from io import BytesIO
from math import cos, sin, pi
from pathlib import Path
from zipfile import ZipFile

import pytest

from rotor import assess,example_settings
from rotor_contact import Setup,interface,contacts
from rotor_motion import package,parameters,read_setup,question
from rotor_input import decode
from rotor_cli import main
from shaft import gear_example

np = pytest.importorskip("numpy")
from rotor_dynamics import analyze,amplitude,solve_modes,beam_matrices,excitation


@pytest.fixture(scope="module")
def pair():
    s = gear_example()
    p = assess(s,example_settings(s))
    return p,p.preferred


@pytest.mark.parametrize("fit",[-80,-20,-.01,0,.1,1,16,40])
def test_normal_force(fit):
    cfg=Setup(fit_um=fit)
    f=interface(30,32,-1234,675,75000,cfg)
    t,w=np.polynomial.legendre.leggauss(24)
    theta=t*f.half_arc+f.angle+pi
    loads=np.array([f.pressure(v,cfg) for v in theta])*w*f.half_arc*15*32
    assert sum(loads) == pytest.approx(f.normal)
    assert loads @ np.cos(theta) == pytest.approx(1234)
    assert loads @ np.sin(theta) == pytest.approx(-675)
    assert 0 <= f.p_min <= f.p_max
    assert f.friction_nm == pytest.approx(f.normal*15*.12/1000)
    h=1e-4
    limits=[interface(30,32,f.load+x,0,0,cfg).offset for x in (-h,h)]
    assert 2*h/(limits[1]-limits[0]) == pytest.approx(f.parallel,rel=1e-5)
    assert f.transverse*f.offset == pytest.approx(f.load)


def test_empty_and_full():
    assert interface(30,30,0,0,0,Setup(fit_um=-10)).transverse==0
    assert interface(30,30,0,0,0,Setup()).p_min==pytest.approx(17.6)
    assert interface(30,30,900,0,0,Setup(fit_um=0)).arc==pytest.approx(180)


@pytest.mark.parametrize("pull",[0,1800,3199,3200,4000,9000])
def test_preload(pair,pull):
    cfg=Setup(separate_a=pull)
    a=contacts(*pair,2,cfg)[1][0]
    assert a.threshold==pytest.approx(3199.01228)
    assert a.bolt_force-a.compression==pytest.approx(pull)
    assert a.gap*a.compression==0
    assert a.bolt_force/cfg.bolt+a.compression/a.stiffness-a.gap==pytest.approx(
        cfg.preload*(1/cfg.bolt+1/a.stiffness)-cfg.settlement_um/1000)
    assert (a.compression>0)==(pull<a.threshold)


def test_lift_blocks_dynamics(pair):
    p,row=pair
    cfg=Setup(separate_a=4000)
    result=analyze(p,row,2,cfg)
    assert result.blocked and result.spectrum is None
    with ZipFile(BytesIO(package(p,row,result))) as z:
        assert "sweep.csv" not in z.namelist() and "已分离" in z.read("motion.html").decode()
    with pytest.raises(ValueError):
        analyze(p,p.select(28),2,cfg)


def test_pinned_reference():
    # 均匀简支梁一阶角频率 π²√(EI/ρA)/L²，使用 N、mm、s。
    n=12
    k,m=beam_matrices(300/n,30,200000,7850)
    K=np.zeros((2*n+2,2*n+2))
    M=np.zeros_like(K)
    for i in range(n):
        K[2*i:2*i+4,2*i:2*i+4]+=k
        M[2*i:2*i+4,2*i:2*i+4]+=m
    ix=np.delete(np.arange(2*n+2),[0,2*n])
    omega,_,_=solve_modes(K[np.ix_(ix,ix)],M[np.ix_(ix,ix)])
    expected=pi**2/300**2*(200000*30**2*1e12/(16*7850))**.5
    assert omega[0]==pytest.approx(expected,rel=5e-6)


@pytest.mark.parametrize("fit",[16,0,-20])
def test_direct_response(pair,fit):
    cfg=Setup(fit_um=fit)
    a=analyze(*pair,2,cfg)
    sp=a.spectrum
    sys=sp.system
    K,M=sys.stiffness,sys.mass
    omega,v,residual=solve_modes(K,M)
    assert residual<1e-6 and sp.refinement.max()<.01
    assert np.allclose(v.T@M@v,np.eye(len(v)),atol=1e-7)
    C=(M@v*(2*omega*cfg.damping))@(M@v).T
    for i in (0,sp.current,sp.peak):
        w=sp.rpm[i]*pi/30
        u=np.linalg.solve(K-w*w*M+1j*w*C,excitation(sys,cfg)*w**2)
        assert np.allclose(sp.orbit[:,:,i].ravel(),u[-4:],atol=1e-9,rtol=1e-5)
    if fit==16:
        assert sp.hz[:2]==pytest.approx([400.507734]*2,abs=1e-5)
    if fit<0:
        assert sp.hz[1]-sp.hz[0]>1
    assert sp.rpm[sp.current]==1100 and sp.speed_limit==17000


def test_orbit_and_scaling(pair):
    assert amplitude(np.array([3,4]))==pytest.approx(5)
    assert amplitude(np.array([3,3j]))==pytest.approx(3)
    base=analyze(*pair,2,Setup()).spectrum
    double=analyze(*pair,2,Setup(unbalance1=30,unbalance2=20)).spectrum
    assert np.allclose(double.amplitudes,2*base.amplitudes)
    assert analyze(*pair,2,Setup(mass1=5)).spectrum.hz[0]<base.hz[0]


def test_limit_and_questions(pair):
    a=analyze(*pair,2,Setup())
    sp=a.spectrum
    assert sp.rpm[sp.limited_peak]==sp.speed_limit==17000
    assert sp.rpm[sp.peak]>sp.speed_limit
    assert 1000*sp.amplitudes[:,sp.limited_peak].max()==pytest.approx(3.41678,rel=1e-5)
    assert "3.41678" in question(a,"限速内最大振幅？")
    assert "不可据此试车" in question(a,"哪里会共振")
    assert "前四阶" in question(a,"一 阶 频 率 ？")
    assert "受压圆弧" in question(a,"接触压力")
    assert question(a,"轴承寿命") is None
    assert "--dynamics" in question(None,"装配动力学")
    halted=analyze(*pair,2,Setup(preload=0))
    assert "暂停" in question(halted,"哪里会共振")
    short=analyze(*pair,2,Setup(stop_rpm=12000)).spectrum
    assert short.limited_peak==short.peak and short.rpm[-1]==12000


@pytest.mark.parametrize("kw",[dict(fit_um=True),dict(preload=-5),dict(face=0),dict(radial=0),
        dict(unbalance1=0,unbalance2=0),dict(damping=0),dict(stop_rpm=float("nan"))])
def test_inputs(kw):
    with pytest.raises(ValueError):
        Setup(**kw)


def test_motion_package(pair,tmp_path):
    p,row=pair
    a=analyze(*pair,2,Setup())
    archive=package(p,row,a)
    with ZipFile(BytesIO(archive)) as z:
        assert z.testzip() is None and len(z.namelist())==9
        assert decode(z.read("input.json"))==(p.plan.spec,p.settings,30,2)
        assert read_setup(z.read("motion.json"))==Setup()
        assert len(z.read("sweep.csv").splitlines())==len(a.spectrum.rpm)+1
        assert "临界值" in question(a,"预紧力够吗")
    cfg=tmp_path/"motion.json"
    cfg.write_bytes(parameters(Setup()))
    target=tmp_path/"result.zip"
    assert main(["--motion-zip",str(target)])==2 and not target.exists()
    assert main(["--confirm","--motion-json",str(cfg),"--motion-zip",str(target)])==0
    assert main(["--confirm","--motion-zip",str(target)])==2
    for raw in (b"{}",b" "*8193,b'{"bolt":2,'+cfg.read_bytes()[1:]):
        with pytest.raises(ValueError):
            read_setup(raw)
