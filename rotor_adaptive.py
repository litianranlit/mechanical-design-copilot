"""整机轴系的扫掠网格自适应复算。按原载荷路径重做初装和每个增量。"""
from dataclasses import dataclass, replace
from math import sqrt

import numpy as np

from rotor_cycle import AdaptOptions
from rotor_machine import solve
from rotor_machine_mesh import Refinement
from rotor_solid import NATURAL


LIMITS = ("连续达标仅反映所选指标的变化，不能证明三维网格收敛。还需核对时间步和局部峰值位置。")
HEAD = ("轮次","单元","节点","峰值应变 %","峰值变化 %","应变体积积分 mm³","积分变化 %",
        "塑性区体积 mm³","应力峰值 MPa","应力变化 %","峰值零件","X mm","Y mm","Z mm","本轮")
EPS = 1.e-12
WINDOW = ("轮次","零件","起点 X mm","终点 X mm","体积 mm³","固定段平均应变 %","变化 %")
DIRECTIONS = ("网格","单元","峰值应变 %","峰值相对基准 %","积分 mm³","积分相对基准 %",
              "固定段平均应变 %","应力峰值 MPa","峰值零件","峰值 X mm")


@dataclass(frozen=True)
class Reading:
    cells: int
    nodes: int
    strain: float
    integral: float
    volume: float
    stress: float
    part: str
    location: tuple
    window: tuple | None = None
    sample_volume: float = 0.
    sample_mean: float = 0.


@dataclass(frozen=True)
class Report:
    options: AdaptOptions
    readings: tuple
    plans: tuple
    reason: str
    stable: bool
    final: object
    cross: tuple = ()
    cross_error: str = ""
    angular_run: object = None
    directions: tuple = ()

    def sectors(self,index):
        return 4*self.final.cycle.level+(4 if self.final.order==2 else 8)*index

    @property
    def cross_ok(self):
        if not self.cross or self.cross_error:
            return False
        all_values = self.readings+self.cross
        return acceptable(all_values[-2],all_values[-1],self.options)

    def rows(self):
        previous = None
        data = self.readings+self.cross
        for i,value in enumerate(data):
            dp,di,ds = changes(previous,value)
            status = "基准" if i==0 else ("达标" if acceptable(previous,value,self.options) else "未达标")
            name = i if i<len(self.readings) else f"周向 {self.sectors(i-len(self.readings)+1)} 段"
            yield (name,value.cells,value.nodes,value.strain*100,dp,value.integral,di,
                   value.volume,value.stress,ds,value.part,*value.location,status)
            previous = value

    def window_rows(self):
        old = None
        for line,value in zip(self.rows(),self.readings+self.cross,strict=True):
            if value.window is None:
                continue
            delta = 100*(value.sample_mean-old)/old if old else None
            yield line[0],*value.window,value.sample_volume,100*value.sample_mean,delta
            old = value.sample_mean

    def direction_rows(self):
        if not self.directions:
            return
        base = self.readings[0]
        for label,v in zip(("基准","仅轴向","仅径向","轴向和径向"),
                           (base,*self.directions,self.readings[-1]),strict=True):
            dp,di,_ = changes(base,v) if v is not base else (None,None,None)
            yield (label,v.cells,100*v.strain,dp,v.integral,di,100*v.sample_mean,
                   v.stress,v.part,v.location[0])

    def direction_note(self):
        if not self.directions:
            return "请对二次网格运行自适应加密并选择分方向复核，命令行追加 --adapt-directions。"
        x,r = self.directions
        return (f"采用第 {len(self.plans)-1} 轮的加密位置，周向保持 8 段。"
                f"基准塑性峰值为 {100*self.readings[0].strain:.6g}%，"
                f"仅加密轴向为 {100*x.strain:.6g}%，仅加密径向为 {100*r.strain:.6g}%，"
                f"同时加密为 {100*self.readings[-1].strain:.6g}%。"
                "各组都从初装复算，变化相对基准网格。两个方向的影响不能直接相加。")

    def summary(self):
        first,last = self.readings[0],self.readings[-1]
        where = (f"末轮峰值位于{last.part}，X 约 {last.location[0]:.6g} mm。"
                 if last.strain>EPS else "末轮未检出塑性累积。")
        if self.cross:
            base = self.final.cycle.level*4
            dp,di,ds = changes((self.readings+self.cross)[-2],self.cross[-1])
            delta = (f"峰值变化 {dp:+.4g}%，积分变化 {di:+.4g}%。" if dp is not None and di is not None
                     else f"应力变化 {ds:+.4g}%。" if ds is not None else "")
            verdict = "最后一次变化在阈值内。" if self.cross_ok else "仍对截面网格敏感，请继续复核。"
            note = (f"周向从 {base} 增至 {self.sectors(len(self.cross))} 段，"
                    f"复核峰值为 {100*self.cross[-1].strain:.6g}%。"+delta+verdict+self.cross_error)
        else:
            note = self.cross_error or "尚未复核周向分段。"
        if first.window:
            label,lo,hi = first.window
            where += (f"固定段取{label} X {lo:.6g} 至 {hi:.6g} mm，末轮平均应变 "
                      f"{100*last.sample_mean:.6g}%。该平均值只作对照。")
        return (f"完成 {len(self.readings)-1} 轮加密，单元从 {first.cells} 增至 {last.cells}。"
                f"最大累积塑性应变从 {first.strain*100:.6g}% 变为 {last.strain*100:.6g}%。"
                f"{where}相邻轮变化阈值 {self.options.tolerance:g}%。{self.reason}"+note+LIMITS)


def measure(run,window=None):
    model = run.model
    grid = model.grid
    a = run.frames[-1].gauss_alpha
    vol = model.volumes
    stress = float(max(f.vm.max() for f in run.frames))
    peak = float(a.max())
    part,xyz = "—",(None,None,None)
    if peak>EPS:
        point,cell = np.unravel_index(a.argmax(),a.shape)
        if model.gauss_xyz is None:
            weights = np.prod(1+NATURAL*NATURAL[point]/sqrt(3),axis=1)/8
            xyz = tuple(map(float,weights@grid.xyz[grid.cells[cell]]))
        else:
            xyz = tuple(map(float,model.gauss_xyz[point,cell]))
        part = model.labels[model.regions[cell]]
    sample_volume = sample_mean = 0.
    if run.order==2:
        left,right = grid.xyz[grid.cells[:,0],0],grid.xyz[grid.cells[:,4],0]
        if window is None:
            index = (int(a.max(axis=0).argmax()) if peak>EPS else
                     int(np.maximum.reduce([f.vm for f in run.frames]).argmax()))
            window = (model.labels[model.regions[index]],float(left[index]),float(right[index]))
        label,lo,hi = window
        mask = (model.regions==model.labels.index(label))&(left>=lo)&(right<=hi)
        sample_volume = float(vol[:,mask].sum())
        if not sample_volume>0:
            raise ArithmeticError("固定段未覆盖原零件，请检查加密位置。")
        sample_mean = float((a[:,mask]*vol[:,mask]).sum()/sample_volume)
    return Reading(len(grid.cells),len(grid.xyz),peak,float((a*vol).sum()),
                   float(vol[a>EPS].sum()),stress,part,xyz,window,sample_volume,sample_mean)


def changes(old,new):
    def percent(a,b):
        return 100*(b-a)/a if a else None
    if old is None:
        return None,None,None
    return (percent(old.strain,new.strain),percent(old.integral,new.integral),percent(old.stress,new.stress))


def acceptable(old,new,options):
    # 零值项不做除法。从无塑性到有塑性（或反向）必须重计连续轮数。
    if (old.strain>EPS)!=(new.strain>EPS) or old.part!=new.part:
        return False
    dp,di,ds = changes(old,new)
    if ds is None or abs(ds)>options.tolerance:
        return False
    if new.strain<=EPS:
        return True
    return all(x is not None and abs(x)<=options.tolerance for x in (dp,di))


def indicators(run):
    """以单元内塑性应变加权离差和幅值定位加密区。弹性时用全程应力峰值。"""
    a = run.frames[-1].gauss_alpha
    vol = run.model.volumes
    if a.max()<=EPS:
        stress = np.maximum.reduce([f.vm for f in run.frames])
        return (stress/max(1.,float(stress.max())))**4,int(stress.argmax())
    mean = (a*vol).sum(axis=0)/vol.sum(axis=0)
    score = (vol*((a-mean)**2+.05*a**2)).sum(axis=0)
    return score,int(a.max(axis=0).argmax())


def mark(run,plan):
    """轴向按区间累加指标，强制纳入峰值区，径向每轮二分一个环带。"""
    m = run.model
    g = m.grid
    score,peak = indicators(run)
    left,right = g.xyz[g.cells[:,0],0],g.xyz[g.cells[:,4],0]
    axial,radial = {},{}
    for i in np.flatnonzero(score>0):
        x = float((left[i]+right[i])/2)
        axial[x] = axial.get(x,0.)+score[i]
        band,a,b = m.radial[i]
        if band>=0:
            key = int(band),float((a+b)/2)
            radial[key] = radial.get(key,0.)+score[i]
    if not axial:
        return plan
    focus = float((left[peak]+right[peak])/2)
    chosen = {focus}
    total = axial.get(focus,0.)
    for x in sorted(axial,key=axial.get,reverse=True):
        if len(chosen)>=4 or total>=.55*score.sum():
            break
        if x not in chosen:
            chosen.add(x)
            total += axial[x]
    layers = set(plan.layers)
    if radial:
        layers.add(max(radial,key=radial.get))
    return Refinement(tuple(sorted(chosen.union(plan.planes))),tuple(sorted(layers)))


def adapt(run,options=AdaptOptions(),progress=None):
    """复用相同参数下的成功计算。未完成的周向复核可单独重试。"""
    if options.cross and run.order==2 and options.max_sectors>16:
        options = replace(options,max_sectors=16)
    if options.cross and run.order==1 and options.max_sectors<24:
        raise ValueError("一次单元的周向复核上限可选 24 或 32 段。")
    previous = run.adaptive
    if previous and replace(previous.options,cross=options.cross,max_sectors=options.max_sectors)==options and (
            previous.stable or len(previous.readings)>options.rounds):
        keep = options.cross and previous.sectors(len(previous.cross))<=options.max_sectors
        report = replace(previous,options=options,cross_error="",cross=previous.cross if keep else (),
                         angular_run=previous.angular_run if keep else None)
    else:
        report = _sweeps(run,options,progress)
    # 保持轴向站位和环带完全一致，一次单元增加八段，二次增加四段。
    while options.cross and report.final and not report.cross_ok:
        extra = (1 if run.order==2 else 2)*(len(report.cross)+1)
        if 4*(run.cycle.level+extra)>options.max_sectors:
            break
        def update(msg):
            if progress:
                progress(f"周向复核 {4*(run.cycle.level+extra)} 段 · "+msg)
        try:
            update("生成截面网格")
            other = solve(run.study,run.study.select(run.diameter),run.case,run.motion,run.thermal,run.cycle,
                          progress=update,refinement=replace(report.plans[-1],extra=extra))
            report = replace(report,cross=report.cross+(measure(other,report.readings[0].window),),angular_run=other)
        except (ValueError,ArithmeticError) as exc:
            report = replace(report,cross_error=f"周向复核未完成。{exc}")
            break
    run.adaptive = report
    return report


def check_directions(run,progress=None):
    """分别重放末轮站位与环带。保持基准周向、材料、载荷和时间历程。"""
    report = run.adaptive
    if run.order!=2 or not report or not report.final:
        raise ValueError("请先在二次网格上完成至少一轮自适应加密。")
    if report.directions:
        return report
    plan = report.plans[-1]
    if not plan.planes or not plan.layers:
        raise ValueError("末轮没有同时增加轴向站位和径向环带，无法分方向比较。")
    row = run.study.select(run.diameter)
    values = []
    for name,mesh in (("仅轴向",Refinement(planes=plan.planes)),("仅径向",Refinement(layers=plan.layers))):
        def update(msg):
            if progress:
                progress(name+" · "+msg)
        update("生成网格")
        other = solve(run.study,row,run.case,run.motion,run.thermal,run.cycle,
                      progress=update,refinement=mesh)
        values.append(measure(other,report.readings[0].window))
        del other
    run.adaptive = replace(report,directions=tuple(values))
    return run.adaptive


def _sweeps(run,options,progress):
    row = run.study.select(run.diameter)
    plans = [Refinement()]
    values = [measure(run)]
    current = run
    consecutive = 0
    reason = "达到轮数上限，未连续两轮达标。"
    for i in range(1,options.rounds+1):
        plan = mark(current,plans[-1])
        if plan==plans[-1]:
            reason = "没有可加密的受载区域，无法评估收敛。"
            break
        def update(msg):
            if progress:
                progress(f"自适应第 {i}/{options.rounds} 轮 · {msg}")
        update("生成网格")
        try:
            candidate = solve(run.study,row,run.case,run.motion,run.thermal,run.cycle,
                              progress=update,refinement=plan)
        except (ValueError,ArithmeticError) as exc:
            reason = f"第 {i} 轮停止，保留此前结果。{exc}"
            break
        value = measure(candidate,values[0].window)
        if value.cells<=values[-1].cells:
            reason = "网格未继续细分，停止复算。"
            break
        consecutive = consecutive+1 if acceptable(values[-1],value,options) else 0
        current = candidate
        plans.append(plan)
        values.append(value)
        if consecutive>=2:
            reason = ("局部峰值、应变体积积分和应力峰值连续两轮达标。" if value.strain>EPS
                      else "未检出塑性，应力峰值连续两轮达标，无法判断塑性区收敛。")
            break
    return Report(options,tuple(values),tuple(plans),reason,consecutive>=2,
                  current if current is not run else None)
