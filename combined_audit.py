"""独立重建悬臂梁组合弯矩图并积分。复核联合选型与全部组合的下载列。"""
from collections import Counter
from dataclasses import replace
from datetime import datetime
import argparse
import csv
from io import StringIO
from math import isclose
from random import Random
from time import monotonic

from load_cases import Checks,Combination,Load,POINT,UNIFORM,STRENGTH
from load_request import edit
from portfolio import Duty,Space,CARDS,SHAPES,Search,TIP,optimize
from portfolio_refine import refine
from portfolio_report import html_bytes,csv_bytes,verify


def problem(seed):
    r=Random(seed)
    L=r.randint(250,780)
    duty=Duty(L,r.randint(10,180),r.choice([.4,.8,1,2]))
    extra=tuple(Load(POINT,r.randint(5,250),r.choice([.5,1,2]),r.randint(1,L))
                if r.randrange(2) else Load(UNIFORM,r.randint(1,50)/100,r.choice([.5,1,2]))
                for _ in range(r.randint(1,5)))
    mixes=[]
    for i in range(r.randint(1,4)):
        weights = [r.choice([0,.5,.7,1,1.1,1.2,1.5]) for _ in range(len(extra)+1)]
        weights[i%len(weights)]=1
        mixes.append(Combination(tuple(weights),r.choice([1,2,3])+.1*i))
    stocks=tuple(r.sample(CARDS,r.randint(1,2)))
    if seed%4:
        checks=Checks(extra,r.choice([1.25,1.5,2]),tuple((m.name,r.randint(60,320)) for m in stocks),tuple(mixes))
    else:
        checks=Checks(extra,combinations=tuple(mixes))
    low=r.randint(18,40)
    search=Search(widths=(r.randint(12,35),),lower=low,upper=low+r.randint(2,6),reserve=r.choice([0,10,25]),
                  tip_cap=r.choice([None,duty.limit]))
    return duty,Space(search,stocks,tuple(r.sample(SHAPES,2)),(2,3),checks=checks)


def reference(duty,checks):
    L=duty.length
    base=[(duty.force,L,0,duty.limit)]
    for load in checks.extra:
        if load.kind==POINT:
            base.append((load.value,load.position or L,0,load.limit))
        else:
            base.append((0,L,load.value,load.limit))
    tests=[([1 if n==i else 0 for n in range(len(base))],v[3]) for i,v in enumerate(base)]
    tests.extend((c.weights,c.limit) for c in checks.combinations)
    nodes=sorted({0,*(v[1] for v in base)})
    for coeffs,limit in tests:
        def bending(x):
            # 由截开右侧自由体对切面的力矩求解，不依赖集中力和均布载荷闭式挠度公式。
            return sum(k*(f*max(0,a-x)+q*(L-x)**2/2) for k,(f,a,q,_) in zip(coeffs,base,strict=True))
        integral=0
        for a,b in zip(nodes,nodes[1:]):
            integral+=(b-a)*sum(w*bending(x)*(L-x) for x,w in ((a,1),((a+b)/2,4),(b,1)))/6
        yield bending(0),integral,limit


def close(x,y):
    if not isclose(float(x),float(y),rel_tol=1e-11,abs_tol=1e-12):
        raise ArithmeticError(f"复算差异 {x} 和 {y}")


def check(seed,full=False):
    duty,s=problem(seed)
    p=optimize(duty,s)
    cases=list(reference(duty,s.checks))
    for o in p.ranked+p.rejected:
        strength=dict(s.checks.yields).get(o.stock.name)
        tip_fail=stress_fail=False
        for r,(moment,integral,limit) in zip(o.responses,cases,strict=True):
            target=min(limit*(100-s.search.reserve)/100,s.search.tip_cap or limit)
            stress=moment*o.section.h/2/float(o.inertia)
            move=integral/(o.stock.e_mpa*float(o.inertia))
            close(r.tip,move)
            close(r.stress,stress)
            close(r.target,target)
            if strength is not None:
                close(r.factor,strength/stress)
                if not isclose(strength/stress,s.checks.factor,rel_tol=1e-12):
                    stress_fail |= strength/stress<s.checks.factor
                else:
                    stress_fail |= r.strength_failed
            tip_fail |= move>target if not isclose(move,target,rel_tol=1e-12) else r.tip>r.target
        if (TIP in o.reasons)!=tip_fail or (STRENGTH in o.reasons)!=stress_fail:
            raise ArithmeticError("筛选不一致")
    if full:
        replay=replace(s,checks=replace(s.checks,combinations=()))
        for c in s.checks.combinations:
            command="新增组合，系数"+"、".join(map(str,c.weights))+f"，下挠上限{c.limit} mm"
            replay=edit(command,replay)
        if replay!=s:
            raise ValueError("中文组合重建失败")
        i=seed%max(len(p.ranked),1)
        if verify(html_bytes(p,i))!=(p,i):
            raise ValueError("报告重载不一致")
        rows=list(csv.DictReader(StringIO(csv_bytes(p).decode("utf-8-sig"))))
        if len(rows)!=p.total:
            raise ValueError("组合全表数量不一致")
        for row,o in zip(rows,p.ranked+p.rejected,strict=True):
            for r in o.responses[s.checks.base_count:]:
                prefix=f"组合{r.combo}_"
                close(row[prefix+"下挠_mm"],r.tip)
                close(row[prefix+"应力_MPa"],r.stress)
                if row[prefix+"判定"]!=r.status:
                    raise ValueError("CSV 中组合状态不一致")
        if seed%10==0:
            f=refine(p)
            brute=optimize(duty,replace(s,search=replace(s.search,step=.1)))
            if len(brute.ranked)!=f.valid or (f.light and f.light.mass!=brute.winner.mass):
                raise ValueError("联合选型加密尺寸不一致")
    return p


def audit(seed,cases,seconds,full):
    start=last=monotonic()
    counts=Counter()
    for i in range(seed,seed+cases):
        try:
            p=check(i,full)
        except Exception as exc:
            raise ValueError(f"复现种子 {i}") from exc
        counts["设计"]+=1
        counts["候选"]+=p.total
        counts["组合校核"]+=p.total*len(p.space.checks.combinations)
        counts["入围"]+=len(p.ranked)
        counts["无解"]+=int(p.winner is None)
        now=monotonic()
        if now-last>=60:
            print(datetime.now().isoformat(timespec="seconds"),i,dict(counts),flush=True)
            last=now
        if seconds and now-start>=seconds:
            break
    return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,default=7340000)
    parser.add_argument("--cases",type=int,default=60)
    parser.add_argument("--seconds",type=int)
    parser.add_argument("--full",action="store_true")
    args=parser.parse_args()
    if args.cases<1 or args.seconds is not None and args.seconds<1:
        parser.error("组数与时间应为正整数。")
    print(datetime.now().isoformat(timespec="seconds"),"开始",args,flush=True)
    result=audit(**vars(args))
    print(datetime.now().isoformat(timespec="seconds"),"核对通过",dict(result),flush=True)
