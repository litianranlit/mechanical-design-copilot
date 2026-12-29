"""按轴向高斯截面积分恢复内力，在同一截面、同一时刻比较局部应力。"""
from math import pi
from typing import NamedTuple

import numpy as np

from rotor_quadratic import RULE
from rotor_solid import equivalent


HEAD = ("时间 s","载荷倍率","位置","X mm","峰值 Y mm","峰值 Z mm","直径 mm","轴力 N",
        "弯矩 N·m","扭矩 N·m","名义等效 MPa","局部等效 MPa","峰值/名义","截面累积塑性峰值 %")
NOTE = ("按实心圆截面轴力、弯矩和扭矩恢复名义应力。比值包含接触、初装、温度和塑性影响，"
        "不能作为材料常数或手册弹性应力集中系数。直角轴肩和配合边缘需另做圆角与网格复核。")


class Cut(NamedTuple):
    zone: str
    x: float
    y: float
    z: float
    diameter: float
    force: float
    bending: float
    torque: float
    nominal: float
    peak: float
    ratio: float | None
    plastic: float


def zone(s,x):
    # 轴肩两侧各取四分之一轴颈直径作显示区，配合带单独标注。
    for i,center in enumerate((s.x1,s.x2),1):
        if abs(x-center)<=s.hub_width/2:
            return f"轮毂 {i} 配合段"
    edge = s.seat/2
    if abs(x-edge)<=s.journal/4:
        return "A 轴肩附近"
    if abs(x-s.span+edge)<=s.journal/4:
        return "B 轴肩附近"
    if x<edge:
        return "A 轴颈"
    if x>s.span-edge:
        return "B 轴颈"
    if x<s.x1:
        return "A 侧轴身"
    if x>s.x2:
        return "B 侧轴身"
    return "两轮毂之间"


def sections(model,s,diameter,stress,alpha,*,loaded=True):
    mask = model.regions==0
    cells = model.grid.cells[mask]
    lo,hi = model.grid.xyz[cells[:,0],0],model.grid.xyz[cells[:,4],0]
    xi = np.array([q[2] for q,_ in RULE])[:,None]
    wz = np.where(xi==0,8/9,5/9)
    # 轴向映射为仿射。除去轴向积分权重与半层厚度，保留有理截面雅可比。
    area = (model.volumes[:,mask]/((hi-lo)*wz/2)).ravel()
    x,ids = np.unique(((lo+hi+(hi-lo)*xi)/2).ravel(),return_inverse=True)
    y,z = model.gauss_xyz[:,mask,1:].reshape(-1,2).T
    field = stress.reshape(*model.volumes.shape,6)[:,mask].reshape(-1,6)
    plastic = alpha.reshape(model.volumes.shape)[:,mask].ravel()
    vm = equivalent(field)
    def integral(a):
        return np.bincount(ids,weights=a*area)
    sx = field[:,0]
    force = integral(sx)
    bending = np.hypot(integral(sx*y),integral(sx*z))
    torque = integral(y*field[:,5]-z*field[:,3])
    d = np.where((x<s.seat/2)|(x>s.span-s.seat/2),s.journal,diameter)
    normal = 4*np.abs(force)/(pi*d**2)+32*bending/(pi*d**3)
    shear = 16*torque/(pi*d**3)
    nominal = np.sqrt(normal**2+3*shear**2)
    maximum,peeq = np.zeros(len(x)),np.zeros(len(x))
    np.maximum.at(maximum,ids,vm)
    np.maximum.at(peeq,ids,plastic)
    hot = np.full(len(x),len(ids))
    np.minimum.at(hot,ids,np.where(vm==maximum[ids],np.arange(len(ids)),len(ids)))
    # 初装和卸载后的接触自平衡应力不能与几乎为零的截面合力相除。
    return tuple(Cut(zone(s,pos),pos,y[j],z[j],d[i],force[i],bending[i]/1000,torque[i]/1000,
                     nominal[i],vm[j],vm[j]/nominal[i] if loaded and nominal[i]>1.e-6 else None,100*peeq[i])
                 for i,(pos,j) in enumerate(zip(x,hot,strict=True)))


def rows(run):
    for f in run.frames:
        for cut in f.sections:
            yield f.time,f.factor,*cut


def critical(run):
    """按峰值等效应力选热点，避免小分母导致的虚高比值。"""
    loaded = [f for f in run.frames if f.factor>0]
    by_zone = {}
    for f in loaded or run.frames:
        for cut in f.sections:
            if cut.zone not in by_zone or cut.peak>by_zone[cut.zone][2].peak:
                by_zone[cut.zone] = f.time,f.factor,cut
    return sorted(by_zone.values(),key=lambda r:r[2].peak,reverse=True)


def explain(run):
    time,factor,cut = critical(run)[0]
    ratio = (f"峰值与名义值之比为 {cut.ratio:.5g}。" if cut.ratio is not None
             else "零外载或名义应力接近零，省略比值。")
    status = "该截面已检出塑性累积。" if cut.plastic>1.e-10 else "该截面此时未检出塑性累积。"
    return (f"{'加载期间' if factor else '零外载历程'}轴上等效应力峰值出现在{cut.zone}，"
            f"时间 {time:.6g} s，X 为 {cut.x:.6g} mm。局部峰值 {cut.peak:.6g} MPa，"
            f"同截面名义值 {cut.nominal:.6g} MPa。"+ratio+status+NOTE)


ANGLE_HEAD = ("周向段数","单元","节点","峰值应变 %","峰值变化 %","积分 mm³","积分变化 %",
              "应力峰值 MPa","应力变化 %","塑性峰值零件","塑性峰值 X mm","本档")


def angle_study(run,progress=None):
    """固定轴向和径向，分别独立复算 12 与 16 段。保留未完成时的最后一档。"""
    from rotor_adaptive import measure,changes,acceptable
    from rotor_cycle import AdaptOptions
    from rotor_machine import solve
    from rotor_machine_mesh import Refinement
    row = run.study.select(run.diameter)
    results = [run]
    failure = ""
    for extra in (1,2):
        def update(message):
            if progress:
                progress(f"二次圆弧 {8+4*extra} 段 · "+message)
        update("生成整机网格")
        try:
            other = solve(run.study,row,run.case,run.motion,run.thermal,run.cycle,
                          progress=update,refinement=Refinement(extra=extra))
        except (ValueError,ArithmeticError) as exc:
            if len(results)==1:
                raise
            failure = f"16 段复核未完成。{exc}"
            break
        results.append(other)
    table = []
    previous = None
    passes = []
    for i,value in enumerate(map(measure,results)):
        dp,di,ds = changes(previous,value)
        status = "基准"
        if previous:
            passes.append(acceptable(previous,value,AdaptOptions()))
            status = "达标" if passes[-1] else "未达标"
        table.append((8+4*i,value.cells,value.nodes,100*value.strain,dp,value.integral,di,
                      value.stress,ds,value.part,value.location[0],status))
        previous = value
    if failure:
        note = failure
    elif all(passes):
        note = ("周向应变峰值、体积积分和应力峰值连续两档变化在 5% 以内。" if previous.strain>1.e-12
                else "各档均未检出塑性，周向应力峰值连续两档变化在 5% 以内。")
    else:
        note = "周向复核未连续两档达到 5% 阈值。"
    return (tuple(table),results[-1].frames,results[1].frames if len(results)==3 else (),
            note+"此处固定轴向和径向，仍需单独检查局部加密和峰值位置。")
