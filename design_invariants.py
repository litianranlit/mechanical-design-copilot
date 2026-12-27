"""用等价输入和全网格枚举复核两类设计。单次通过模式与整数种子复现。"""
from collections import Counter
from dataclasses import replace
from math import atan2, degrees, isclose, sqrt
from random import Random

from advisor import exact
from shaft import Factors, SpurGears, MATE_SIDES, design, limits, GOALS
from shaft_audit import sample, audit_exports
from shaft_elements import verify_rows
from shaft_refine import refine
from shaft_request import edit
import combined_audit
import portfolio_refine
from portfolio import optimize


def require(ok,message):
    if not ok:
        raise ArithmeticError(message)


def mixed_spec(seed):
    """刻意加入纯扭转、纯弯曲、反向、单轮毂卸载和非整数系数。"""
    s=sample(seed)
    extra=Random(seed)
    groups=(Factors(0,0,-1),Factors(1,1,0),Factors(-1,0,0),Factors(0,-1,0),
            Factors(.375,1,-1.75),Factors(1,-1,0),Factors(-1.1,1.25,1.7),
            Factors(1.5,-.8,extra.randint(-20,20)/10))
    changes={}
    if not s.drive and not s.torque_nm:
        changes["torque_nm"]=-45
    if not (s.fy1 or s.fz1):
        changes["fy1"]=50
    if not (s.fy2 or s.fz2):
        changes["fz2"]=-50
    return replace(s,combos=groups,**changes)


def capacity(seed):
    """60 个轴径和 8 个组合的上限输入，逐行回读，轮换做梁单元复算。"""
    s=mixed_spec(seed)
    s=replace(s,diameters=tuple(s.journal+i/2 for i in range(1,61)))
    p=design(s)
    require(len(p.options)==60,"候选数量")
    audit_exports(p,seed)
    checks=0
    for i,o in enumerate(p.options):
        require(len(o.results)==8,"组合数量")
        require(bool(o.failures)==any(v.usage2>1 for v in limits(s,o)),"利用率结论")
        if i%7==seed%7:
            checks+=len(verify_rows(s,o,o.results[(seed+i)%8]))
    return Counter(rows=480,element_values=checks,eligible=len(p.feasible))


def symmetry(seed):
    """左右翻转并调换加载位置。横向力在原有两个坐标方向上交换，模长、排名保持。"""
    s=mixed_spec(seed)
    left=design(s)
    mirror=replace(s,x1=s.span-s.x2,x2=s.span-s.x1,fy1=s.fz2,fz1=s.fy2,
                   fy2=s.fz1,fz2=s.fy1,diameters=s.diameters[::-1],
                   combos=tuple(Factors(c.second,c.first,-c.torque) for c in s.combos[::-1]))
    right=design(mirror)
    rows=0
    for l,r in zip(left.options,right.options,strict=True):
        require((l.diameter,l.mass,l.failures)==(r.diameter,r.mass,r.failures),"镜像排名")
        for a,b in zip(l.results,reversed(r.results),strict=True):
            require(a.factor2==b.factor2 and a.twist==-b.twist and a.key==b.key,"镜像强度与扭转")
            require(tuple(v.equivalent2 for v in a.stations)==tuple(v.equivalent2 for v in b.stations[::-1]),"截面顺序")
            for original,transformed in ((a.moves,b.moves),(a.reactions,b.reactions)):
                require(original==tuple(v[::-1] for v in transformed[::-1]),"反力或挠度方向")
            rows+=1
    return Counter(rows=rows,eligible=len(left.feasible))


def superposition(seed):
    """用三个单独作用的基础载荷重建组合，线性叠加限于分量。"""
    s=mixed_spec(seed)
    p=design(s)
    single=design(replace(s,combos=(Factors(1,0,0),Factors(0,1,0),Factors(0,0,1))))
    by_size={o.diameter:o for o in single.options}
    checks=rows=0
    def components(c):
        return (*c.reactions[0],*c.reactions[1],*c.moves[0],*c.moves[1],c.twist,
                *(x for station in c.stations for x in (*station.bending,station.torque)))
    for o in p.options:
        u,v,w=map(components,by_size[o.diameter].results)
        for j,c in enumerate(o.results):
            k=s.combos[j]
            x,y,z=map(exact,(k.first,k.second,k.torque))
            reconstructed=tuple(x*i+y*m+z*n for i,m,n in zip(u,v,w,strict=True))
            require(reconstructed==components(c),"单独加载重建组合")
            if (j+seed)%4==0:
                checks+=len(verify_rows(s,o,c))
            rows+=1
    return Counter(rows=rows,components=rows*21,element_values=checks)


def fine_shaft(seed):
    """反向载荷、质量封顶和非整数网格端点，三种排序目标都与全枚举作比较。"""
    s=mixed_spec(seed)
    lo=int(s.journal*10)+Random(seed).randint(2,200)
    end=lo+58
    sizes=tuple(i/10 for i in range(lo,end+1))
    s=replace(s,diameters=(lo/10-.01,end/10+.04))
    rows=fine=0
    for goal in GOALS:
        q=replace(s,goal=goal)
        result=refine(q)
        dense=design(replace(q,diameters=sizes))
        require(result.total==len(sizes) and result.count==len(dense.feasible),"精细尺寸数量")
        require(result.preferred==dense.best,"最优轴径")
        if dense.feasible:
            good=sorted(o.diameter for o in dense.feasible)
            require((result.first.diameter,result.last.diameter)==(good[0],good[-1]),"轴径两端")
        rows+=len(sizes)*len(q.combos)
        fine+=result.probes
    return Counter(rows=rows,searches=len(GOALS),probes=fine)


def dialogue(seed):
    """由修改指令恢复输入和加载顺序，结果与直接输入逐项比较。"""
    s=mixed_spec(seed)
    p=design(s)
    saved=replace(s,combos=(Factors(),))
    for i,k in enumerate(s.combos):
        cmd="组合1改为" if not i else "新增组合"
        saved=edit(saved,cmd+f"{k.first}、{k.second}、{k.torque}")
    saved=edit(saved,"轴身直径"+"、".join(str(x) for x in s.diameters)+"mm")
    if s.drive:
        saved=edit(saved,f"功率{s.drive.power_kw} kW，转速{s.drive.rpm} rpm")
    else:
        saved=edit(saved,f"扭矩{s.torque_nm}Nm")
    if s.key:
        k=s.key
        saved=edit(saved,f"平键{k.width}×{k.height}×{k.length}mm，许用剪应力{k.shear_limit}MPa，许用挤压应力{k.pressure_limit}MPa")
    saved=edit(saved,f"轮毂1侧向力{s.fy1}N，轮毂1竖向力{s.fz1}N，轮毂2侧向力{s.fy2}N，轮毂2竖向力{s.fz2}N")
    require(saved==s and design(saved)==p,"对话重建")
    audit_exports(p,seed)
    return Counter(rows=len(p.options)*8,turns=11+int(bool(s.key)),eligible=len(p.feasible))


def fine_beam(seed):
    """组合梁复算，除最轻外再核对挠度最小项，逐档对照两种目标。"""
    p=combined_audit.check(seed,full=True)
    s=p.space
    f=portfolio_refine.refine(p)
    dense=optimize(p.duty,replace(s,search=replace(s.search,step=.1)))
    require(len(dense.ranked)==f.valid and f.total==dense.total,"联合选型细化数量")
    if dense.ranked:
        require(f.light.mass==min(o.mass for o in dense.ranked),"联合选型最轻")
        require(f.stiff.tip==min(o.tip for o in dense.ranked),"联合选型最小下挠")
    else:
        require(f.light is None and f.stiff is None,"无解时推荐")
    return Counter(rows=dense.total,eligible=f.valid,searches=2,probes=f.evaluated)


def gears(seed):
    """从两处横向力反求接触力矩和工作压力角。每连续 16 组覆盖四向配对。"""
    r=Random(seed)
    g=SpurGears(r.randint(85,250),r.randint(85,250),r.randint(10,450)/10,
                MATE_SIDES[seed%4],MATE_SIDES[seed//4%4])
    k=r.randint(11,30)/10
    s=replace(mixed_spec(seed),gears=g,fy1=None,fy2=None,fz1=None,fz2=None,
              combos=tuple(Factors(0,0,v) for v in (1,k,-k)))
    p=design(s)
    rows=checks=0
    for o in p.options:
        for c in o.results:
            y,z,u,v,t=c.actions
            for dy,dz,d,side,moment in ((y,z,g.pitch1,g.side1,t),(u,v,g.pitch2,g.side2,-t)):
                # 从作用点与实际力的叉积求转矩，从点积求指向轴心的分量。
                sign=1 if side[0]=="+" else -1
                py,pz=(sign*exact(d)/2,0) if side[1]=="Y" else (0,sign*exact(d)/2)
                cross=py*dz-pz*dy
                inward=-py*dy-pz*dz
                require(cross==moment and inward>0,"齿轮接触力方向或力矩")
                require(isclose(degrees(atan2(inward,abs(cross))),g.pressure_deg,abs_tol=2e-12),"反求工作压力角")
            for j in (0,1):
                require(c.reactions[0][j]+c.reactions[1][j]+c.actions[j]+c.actions[j+2]==0,"支点合力")
                require(c.reactions[1][j]*exact(s.span)+c.actions[j]*exact(s.x1)+
                        c.actions[j+2]*exact(s.x2)==0,"支点力矩")
            rows+=1
        checks+=len(verify_rows(s,o,o.results[(seed+rows//3)%3]))
    audit_exports(p,seed)
    return Counter(rows=rows,element_values=checks,eligible=len(p.feasible))


def fine_gears(seed):
    """从中间档响应生成临界限制，比较正反转下 40 档逐一校核与快速筛选。"""
    r = Random(seed)
    base = sample(seed + (seed // 16) % 13)
    torque = None if base.drive else r.choice((-1, 1)) * r.randint(2, 155)
    pair = SpurGears(r.randint(80, 250), r.randint(80, 250), r.choice((14.5, 20, 25, 30, 45)),
                     MATE_SIDES[seed % 4], MATE_SIDES[seed // 4 % 4])
    factors = (1, r.randint(11, 23) / 10, -r.randint(11, 23) / 10)
    s = replace(base, gears=pair, fy1=None, fy2=None, fz1=None, fz2=None, torque_nm=torque,
                combos=tuple(Factors(0, 0, t) for t in factors), goal=GOALS[seed // 16 % len(GOALS)])
    center = sorted(s.diameters)[len(s.diameters) // 2]
    ref = next(o for o in design(s).options if o.diameter == center)

    def near(value):
        return float(value) * r.choice((.97, .9999999, 1.0000001, 1.08))

    mass = near(ref.mass) if r.randrange(3) else None
    bearing = near(sqrt(max(c.reaction2 for c in ref.results))) if r.randrange(4) == 0 else None
    lo = max(s.journal * 10 + 1, int(center * 10) - 19)
    sizes = tuple((lo + j) / 10 for j in range(40))
    # 输入端点故意偏离网格，覆盖向内取整的情况。
    s = replace(s, diameters=(sizes[0] - .02, sizes[-1] + .02),
                displacement=near(sqrt(ref.motion.move2)), twist_deg=near(abs(ref.rotation.twist)),
                yield_mpa=near(sqrt(ref.strength.equivalent2) * s.required),
                mass_cap=mass, bearing_cap=bearing)
    dense = design(replace(s, diameters=sizes))
    fast = refine(s)
    require(fast.total == len(sizes) and fast.count == len(dense.feasible), "齿轮轴入围数量")
    require(fast.preferred == dense.best, "齿轮轴首选")
    valid = sorted(o.diameter for o in dense.feasible)
    if valid:
        require((fast.first.diameter, fast.last.diameter) == (valid[0], valid[-1]), "齿轮轴可行区间")
        require(valid == [d for d in sizes if valid[0] <= d <= valid[-1]], "齿轮轴可行区间不连续")
    else:
        require(fast.first is None and fast.last is None, "齿轮轴无解区间")

    stats = Counter(rows=len(sizes) * len(factors), feasible=int(bool(valid)), probes=fast.probes)
    stats[s.goal] += 1
    item = dense.options[seed % len(sizes)]
    stats["element_values"] += len(verify_rows(dense.spec, item, item.results[seed % len(factors)]))
    if seed % 20 == 0:
        from design_examples import STAMP
        from shaft_bundle import build, verify_zip
        idx = next(j for j, option in enumerate(dense.options) if option.diameter == center)
        _, raw = build(dense, idx, 2, STAMP)
        require(verify_zip(raw) == (dense, idx, 2), "齿轮轴反转整包回读")
        stats["archives"] += 1
    return stats


def bundle(seed):
    """带与不带键、齿轮的原始 ZIP 回放。重新构造全部组合并验证当前直径。"""
    from datetime import datetime,timezone,timedelta
    import shaft_bundle
    s=mixed_spec(seed)
    if seed%4 in (0,1):
        g=SpurGears(125,155,20,MATE_SIDES[seed//4%4],MATE_SIDES[seed//16%4])
        s=replace(s,fy1=None,fy2=None,fz1=None,fz2=None,gears=g,
                  combos=tuple(Factors(0,0,k) for k in (1,-1,1.5,-1.5)))
    p=design(s)
    i,j=seed%len(p.options),seed//4%len(s.combos)
    files,raw=shaft_bundle.build(p,i,j,datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(seconds=seed%86400))
    require(shaft_bundle.verify_zip(raw)==(p,i,j),"重建整包")
    require(len(files["beam-check.csv"].splitlines())==1+10*len(s.combos),"复核行数")
    require(("gear-forces.svg" in files)==bool(s.gears) and ("key.step" in files)==bool(s.key),"可选零件")
    return Counter(rows=len(s.combos)*len(p.options),files=len(files),element_values=10*len(s.combos))


MODES={f.__name__:f for f in (capacity,symmetry,superposition,fine_shaft,dialogue,fine_beam,gears,bundle,fine_gears)}


def run(mode,seed,cases):
    counts=Counter()
    for i in range(seed,seed+cases):
        try:
            counts.update(MODES[mode](i))
        except Exception as exc:
            raise RuntimeError(f"复现 {mode} --seed {i} --cases 1") from exc
    return counts


if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=(*MODES,"all"))
    ap.add_argument("--seed",type=int,default=81110001)
    ap.add_argument("--cases",type=int,default=1)
    args=ap.parse_args()
    if args.cases<1:
        ap.error("请输入正的样本数量。")
    for name in MODES if args.mode=="all" else (args.mode,):
        print(name,args.seed,args.cases,dict(run(name,args.seed,args.cases)),flush=True)
