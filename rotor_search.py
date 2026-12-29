"""在入围轴径与配合量上做有预算的高斯过程搜索。建议必须经每个载荷组合实算。"""
from dataclasses import dataclass, replace
from math import log

import numpy as np

import local_llm
from rotor import parts
from rotor_options import GOALS
from rotor_critical import critical
from rotor_thermal import LocalModel, analyze_pair


@dataclass(frozen=True)
class Trial:
    diameter: float
    fit: float
    origin: str
    mass: float
    peak: float | None
    separation: float | None
    pressure: float | None
    fraction: float | None
    temp: float | None
    vm: float | None
    controlling: int | None
    failures: tuple
    penalty: float

    @property
    def passed(self):
        return not self.failures

    def key(self,goal):
        return (self.mass,self.peak,-self.separation)[GOALS.index(goal)],self.pressure,self.mass,abs(self.fit)


@dataclass
class Search:
    rows: tuple
    best: Trial | None
    pool: int
    goal: str
    checks: tuple
    verify_level: int


def evaluate(study,row,motion,cfg,origin):
    """取各项各自最不利值，控制组合列指振幅最大组合。"""
    s = study.plan.spec
    mass = float(row.option.mass)
    try:
        model = LocalModel(s,row.diameter,study.settings.layout.hub_od,cfg,motion.radial)
        peaks, margins, fields = [],[],[]
        for case in range(1,len(s.combos)+1):
            dyn = critical(study,row,case,motion,curve=False)
            peaks.append(max(dyn.amplitudes))
            margins.append(dyn.separation)
            fields.extend(analyze_pair(study,row,case,motion,cfg,model))
    except (ValueError,ArithmeticError,np.linalg.LinAlgError) as exc:
        return Trial(row.diameter,motion.fit_um,origin,mass,*([None]*7),(str(exc),),20.)
    peak = max(peaks)
    separation = min(margins)
    pressure = float(max(f.pressure.max() for f in fields))
    fraction = min(100*f.fraction for f in fields)
    temp = float(max(f.temperature.max() for f in fields))
    vm = float(max(f.stress.max() for f in fields))
    allowable = s.yield_mpa/s.required
    checks = (("临界间隔不足",(cfg.margin-separation)/max(cfg.margin,1)),
              ("接触压力超限",pressure/cfg.pressure-1),
              ("受压面积不足",(cfg.minimum-fraction)/100),
              ("温度超限",(temp-cfg.temperature)/max(abs(cfg.temperature),1)),
              ("单元中心应力超限",vm/allowable-1))
    failures = tuple(title for title,x in checks if x>1.e-9)
    penalty = sum(min(10,x) for _,x in checks if x>1.e-9)
    return Trial(row.diameter,motion.fit_um,origin,mass,peak,separation,pressure,fraction,
                 temp,vm,peaks.index(peak)+1,failures,penalty)


def _score(t, goal, base):
    if not t.passed:
        return 3+log(1+t.penalty)
    # 将三个不同量纲的目标各自单调压到有限区间。轻量优先时质量可直接从初选读取。
    if goal==GOALS[0]:
        return t.mass/base
    if goal==GOALS[1]:
        return t.peak/(.01+t.peak)
    return 1/(1+t.separation/100)


def propose(pool, rows, goal, masses):
    """在未试验的离散点上最小化后验均值减 1.25 倍标准差。"""
    points = np.array(pool,dtype=float)
    x = (points-points.min(axis=0))/np.maximum(np.ptp(points,axis=0),1.e-9)
    tried = [pool.index((r.diameter,r.fit)) for r in rows]
    left = np.setdiff1d(np.arange(len(pool)),tried)
    if not len(left):
        return []
    # 以全部入围轴中的最大毛坯质量作尺度。优先在已知约束附近改良，并留出探索机会。
    base = max(masses.values())
    prior = np.array([masses[d]/base if goal==GOALS[0] else .5 for d,_ in pool])
    observed = np.array([_score(t,goal,base) for t in rows])
    def cov(a,b):
        return np.exp(-np.square(a[:,None,:]-b[None,:,:]).sum(axis=2)/(2*.32**2))
    K = cov(x[tried],x[tried])+1e-7*np.eye(len(tried))
    cross = cov(x[tried],x[left])
    L = np.linalg.cholesky(K)
    V = np.linalg.solve(L,cross)
    mu = prior[left]+V.T@np.linalg.solve(L,observed-prior[tried])
    sd = np.sqrt(np.maximum(0,1-(V*V).sum(axis=0)))
    score = mu-1.25*sd
    return [pool[left[i]] for i in np.argsort(score,kind="stable")]


def select_with_model(proposals,rows,goal):
    """模型只能从已经限定范围的候选中选一个编号，不能改变计算结果。"""
    short = proposals[:3]
    labels = [str(i) for i in range(1,len(short)+1)]
    choices = " | ".join('"'+n+'"' for n in labels)
    data = {"目标":goal, "已计算":[[t.diameter,t.fit,t.peak,t.separation,list(t.failures)] for t in rows],
            "候选编号、轴径mm、直径过盈μm":[[i,*p] for i,p in zip(labels,short)]}
    try:
        answer = local_llm.compose(
            "为轴毂设计下一次试验选编号。已计算列为轴径、过盈、工作振幅、临界间隔百分比、失败项。"
            "优先避开已知超限，结合目标选择最值得验证的一项。只返回一个编号。", data,
            "root ::= "+choices+"\n").strip().removesuffix(" [end of text]")
        if answer in labels:
            return short[labels.index(answer)],local_llm.NAME+" 选点"
    except ValueError:
        pass
    return proposals[0],"模型不可用或返回无效，采用高斯过程"


def optimize(study,row,motion,cfg,*,use_ai=False,progress=None):
    parts(study,row)
    masses = {r.diameter:float(r.option.mass) for r in study.accepted}
    fits = sorted(set(max(-200,min(200,x)) for x in
                      (motion.fit_um,0,4,8,12,16,24,32,40,motion.fit_um-8,motion.fit_um+8)))
    pool = [(d,u) for d in sorted(masses) for u in fits]
    rows = []
    for i in range(min(len(pool),cfg.rounds)):
        if i==0:
            point,origin = (row.diameter,motion.fit_um),"当前方案"
        else:
            choices = propose(pool,rows,cfg.goal,masses)
            point,origin = choices[0],"高斯过程"
            if use_ai and i==1:
                point,origin = select_with_model(choices,rows,cfg.goal)
        if progress:
            progress(f"第 {i+1} 轮 · Ø{point[0]:g} mm · 过盈 {point[1]:g} μm · {origin}")
        rows.append(evaluate(study,study.select(point[0]),replace(motion,fit_um=point[1]),cfg,origin))
    # 同一候选的约束必须在两档接触网格上都成立。频率模型保持原来的轴向划分。
    verify_level = {2:4,4:6,6:4}[cfg.level]
    checks = []
    best = None
    for trial in sorted((t for t in rows if t.passed),key=lambda t:t.key(cfg.goal)):
        if progress:
            progress(f"网格 {verify_level} 复核 · Ø{trial.diameter:g} mm · 过盈 {trial.fit:g} μm")
        check = evaluate(study,study.select(trial.diameter),replace(motion,fit_um=trial.fit),
                         replace(cfg,level=verify_level),f"网格 {verify_level} 复核")
        checks.append(check)
        if check.passed:
            best = trial
            break
    return Search(tuple(rows),best,len(pool),cfg.goal,tuple(checks),verify_level)
