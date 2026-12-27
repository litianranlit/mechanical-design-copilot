"""用分段曲率积分、独立自由体图及导出回读核对阶梯轴。可用种子复现。"""
import argparse
from collections import Counter
from datetime import datetime
from math import hypot, pi, isclose, sqrt, degrees
from random import Random
from time import monotonic

from shaft import Spec, Factors, Drive, ParallelKey, design, LIMITS, GOALS


def sample(seed):
    r = Random(seed)
    span = r.randint(180,780)
    journal,seat = r.randint(10,35),r.randint(10,40)
    width = r.randint(10,35)
    a,b = r.randint(40,span//2-20),r.randint(span//2+20,span-40)
    sizes = tuple(journal+i/2 for i in r.sample(range(2,84),r.randint(2,6)))
    loads = [r.randint(-1200,1200) for _ in range(4)]
    combos = tuple(Factors(1,j/10,(-1)**j*r.randint(3,20)/10) for j in r.sample(range(1,19),r.randint(1,5)))
    torque = r.randint(-180,180)
    drive = Drive(r.randint(1,125)/10,r.randint(450,3500)) if seed%3==1 else None
    key = (ParallelKey(6,6,r.randint(8,width),r.randint(25,110),r.randint(45,190))
           if seed%2 else None)
    return Spec(span,journal,seat,sizes,a,b,width,*loads,None if drive else torque,
                r.randint(65000,220000),r.randint(20,36)/100,r.randint(2600,8000),r.randint(60,350),
                r.randint(12,40)/10,r.randint(1,100)/100,r.randint(1,100)/100,
                r.choice((None,None,r.randint(300,2000))),r.choice((None,None,r.randint(1,6))),
                combos,r.choice(GOALS),drive,key)


def close(got,want):
    if not isclose(float(got),want,rel_tol=2e-10,abs_tol=2e-10):
        raise ArithmeticError(f"计算不符 {float(got)} 和 {want}")


def plane(s,D,u,v):
    # 从左端起积分曲率，先设左端斜率为零，最后减去直线项满足右端位移边界。
    L,a,b,e = s.span,s.x1,s.x2,s.seat/2
    left = -((L-a)*u+(L-b)*v)/L
    right = -u-v-left
    z = angle = 0
    moments = []
    points = (0,e,a,b,L-e,L)
    history = [0]
    def moment(x):
        return -left*x-u*max(0,x-a)-v*max(0,x-b)
    for j,(lo,hi) in enumerate(zip(points,points[1:])):
        d = s.journal if j in (0,4) else D
        EI = s.e_mpa * (pi*(d/2)**4/4)
        dx = hi-lo
        k1,k2 = moment(lo)/EI,moment(hi)/EI
        z += angle*dx + (2*k1+k2)*dx**2/6
        angle += (k1+k2)*dx/2
        history.append(z)
        moments.append(moment(hi))
    return (left,right),moments[:4],tuple(points[i]*z/L-history[i] for i in (2,3))


def check(seed, full=False):
    s = sample(seed)
    p = design(s)
    if len(p.options)!=len(s.diameters) or {d.diameter for d in p.options}!=set(s.diameters):
        raise ValueError("候选尺寸范围不一致")
    scores = []
    for o in p.options:
        D = o.diameter
        mass = pi/4 * (D*D*(s.span-s.seat)+2*s.journal**2*s.seat)*s.density*1e-9
        close(o.mass,mass)
        peak,move = 0,0
        issues = set()
        for c,k in zip(o.results,s.combos,strict=True):
            ry,my,vy = plane(s,D,k.first*s.fy1,k.second*s.fy2)
            rz,mz,vz = plane(s,D,k.first*s.fz1,k.second*s.fz2)
            for j in range(2):
                close(c.reactions[j][0],ry[j])
                close(c.reactions[j][1],rz[j])
                close(c.moves[j][0],vy[j])
                close(c.moves[j][1],vz[j])
            base = s.drive.power_kw*1000/(2*pi*s.drive.rpm/60) if s.drive else s.torque_nm
            T = k.torque*base*1000
            theta = degrees(T*(s.x2-s.x1)*2*(1+s.poisson)/(s.e_mpa*pi*(D/2)**4/2))
            close(c.twist,theta)
            vm = 0
            for j,st in enumerate(c.stations):
                radius = (D if j in (1,2) else s.journal)/2
                I = pi*radius**4/4
                shear = T*radius/(2*I) if j in (1,2) else 0
                normal = hypot(my[j],mz[j])*radius/I
                # 从两个面内主应力及第三主应力零计算等效应力。
                principal = hypot(normal/2,shear)
                high,low = normal/2+principal,normal/2-principal
                eq = sqrt((high**2+low**2+(high-low)**2)/2)
                close(sqrt(st.equivalent2),eq)
                vm = max(vm,eq)
            close(sqrt(c.factor2),s.yield_mpa/vm)
            v = max(map(hypot,vy,vz))
            peak,move = max(peak,vm),max(move,v)
            limits = (v>s.displacement,abs(theta)>s.twist_deg,s.yield_mpa/vm<s.required,
                      s.bearing_cap is not None and max(map(hypot,ry,rz))>s.bearing_cap)
            failures = tuple(n for n,bad in zip(LIMITS,limits) if bad)
            if s.key:
                key = s.key
                # 独立比较许用扭矩，避免照抄被测代码计算所需长度的路径。
                rD = D/2
                shear_per_mm = key.shear_limit*key.width*rD
                pressure_per_mm = key.pressure_limit*key.height*rD/2
                close(c.key.length_needed,abs(T)/min(shear_per_mm,pressure_per_mm))
                close(c.key.shear,abs(T)/rD/key.width/key.length)
                close(c.key.pressure,abs(T)/rD/(key.height/2)/key.length)
                for label,capacity in zip(LIMITS[5:],(shear_per_mm,pressure_per_mm)):
                    if abs(T)>capacity*key.length and not isclose(abs(T),capacity*key.length,rel_tol=1e-13):
                        failures += (label,)
            if c.failures != failures:
                raise ArithmeticError("组合判定不一致")
            issues.update(failures)
        if s.mass_cap is not None and mass>s.mass_cap:
            issues.add(LIMITS[4])
        if issues != set(o.failures):
            raise ArithmeticError("淘汰原因不一致")
        if full:
            from shaft import limits as limit_checks
            enabled = (True,True,True,s.bearing_cap is not None,s.mass_cap is not None,bool(s.key),bool(s.key))
            checks = zip((label for label,active in zip(LIMITS,enabled) if active),limit_checks(s,o),strict=True)
            if issues!={label for label,item in checks if item.usage2>1}:
                raise ArithmeticError("限制利用率与筛选结论不一致")
        scores.append((bool(issues), (mass,move,peak)[GOALS.index(s.goal)],mass,D))
    if [o.diameter for o in p.options]!=[x[-1] for x in sorted(scores)]:
        raise ArithmeticError("排名不一致")
    if full:
        audit_exports(p,seed)
        from shaft_elements import verify_rows
        option = p.options[seed%len(p.options)]
        verify_rows(s,option,option.results[seed%len(s.combos)])
        if seed%20==0:
            check_refinement(s)
    return p


def check_refinement(s):
    from dataclasses import replace
    from shaft_refine import refine
    # 在候选范围内按 0.1 mm 完全枚举最多 51 项，比对所有端点与最优值。
    lo,hi = round(min(s.diameters)*10),round(max(s.diameters)*10)
    stop = min(hi,lo+50)
    test = replace(s,diameters=(lo/10,stop/10))
    f = refine(test)
    brute = design(replace(test,diameters=tuple(i/10 for i in range(lo,stop+1))))
    if f.count!=len(brute.feasible) or f.preferred!=brute.best:
        raise ArithmeticError("细化与逐档枚举不一致")
    if f.count:
        valid = sorted(o.diameter for o in brute.feasible)
        if (valid[0],valid[-1])!=(f.first.diameter,f.last.diameter):
            raise ArithmeticError("可行区间边界错误")


def audit_exports(p,seed):
    from shaft_report import verify,html_bytes,csv_bytes,FIELDS
    from shaft_geometry import step,stl,dxf,SEGMENTS
    from io import StringIO
    from math import sin,tau
    from collections import Counter
    import csv
    s = p.spec
    i,j = seed%len(p.options),seed%len(s.combos)
    if verify(html_bytes(p,i,j))!=(p,i,j):
        raise ValueError("核算单回放失败")
    rows = csv.reader(StringIO(csv_bytes(p).decode("utf-8-sig")))
    header = tuple(next(rows))
    if header[:len(FIELDS)]!=FIELDS or len(header)!=len(FIELDS)+(4 if s.key else 0)+(9 if s.gears else 0):
        raise ValueError("列名不一致")
    for o in p.options:
        for r in o.results:
            row = next(rows)
            if len(row)!=len(header) or row[25]!=r.critical.label or int(row[3])!=r.number:
                raise ValueError("CSV 行未对应组合")
            if s.key:
                close(float(row[len(FIELDS)+3]),float(r.key.length_needed))
            if s.gears:
                if row[4:6]!=["",""] or row[-6:-4]!=["方向 "+s.gears.side1,"方向 "+s.gears.side2]:
                    raise ValueError("齿轮输入与 CSV 不符")
                for i,value in enumerate(r.actions[:4],7):
                    close(float(row[i]),float(value))
                for i,(ft,fr,_,_) in enumerate(s.gears.components(r.actions[4])):
                    close(float(row[-4+2*i]),float(ft))
                    close(float(row[-3+2*i]),float(fr))
            for k,value in ((0,o.diameter),(1,o.mass),(11,r.actions[4]/1000),
                            (12,r.reactions[0][0]),(15,r.reactions[1][1]),(24,r.twist),
                            (26,sqrt(r.equivalent2)),(27,sqrt(r.factor2))):
                close(float(row[k]),float(value))
    if next(rows,None) is not None:
        raise ValueError("CSV 多出行")
    D = p.options[i].diameter
    data = dxf(s,D).decode("ascii").splitlines()
    outline = [float(v) for v in data[data.index("AcDbPolyline")+6:-4:2]]
    pairs = list(zip(outline[::2],outline[1::2]))
    if len(pairs)!=12:
        raise ValueError("轴截面轮廓数据不完整")
    area = abs(sum(x*v-y*u for (x,y),(u,v) in zip(pairs,pairs[1:]+pairs[:1])))/2
    close(area,(s.span-s.seat)*D+2*s.seat*s.journal)
    cad = step(s,D)
    if cad.count(b"MANIFOLD_SOLID_BREP(")!=1 or cad.count(b"CYLINDRICAL_SURFACE(")!=3:
        raise ValueError("STEP 实体数或外圆数错误")
    if seed%10:
        return
    vertices = [tuple(map(float,line.split()[1:])) for line in stl(s,D).splitlines()
                if line.lstrip().startswith(b"vertex ")]
    edges = Counter()
    volume = 0
    for a,b,c in zip(vertices[::3],vertices[1::3],vertices[2::3],strict=True):
        edges.update(((a,b),(b,c),(c,a)))
        volume += sum(a[k]*(b[k-2]*c[k-1]-b[k-1]*c[k-2]) for k in range(3))/6
    if len(vertices)!=SEGMENTS*36 or any(n!=1 or edges[b,a]!=1 for (a,b),n in edges.items()):
        raise ValueError("STL 外表面未闭合")
    shape_factor = sin(tau/SEGMENTS)/(tau/SEGMENTS)
    close(volume,float(p.options[i].mass)*1e9/s.density*shape_factor)


def audit(seed=7010000,cases=50,seconds=None,full=False):
    started = monotonic()
    last = started
    stats = Counter()
    for i in range(seed,seed+cases):
        try:
            p = check(i,full)
        except Exception as exc:
            raise ValueError(f"复现种子 {i}") from exc
        stats["设计"]+=1
        stats["候选"]+=len(p.options)
        stats["组合校核"]+=len(p.options)*len(p.spec.combos)
        stats["入围"]+=len(p.feasible)
        stats["功率换算"]+=int(bool(p.spec.drive))
        stats["平键校核"]+=int(bool(p.spec.key))
        if full:
            stats["精细搜索对照"]+=int(i%20==0)
            stats["STL 回读"]+=int(i%10==0)
        stats["无解"]+=int(not p.best)
        now = monotonic()
        if now-last >= 60:
            print(datetime.now().isoformat(timespec="seconds"),i,dict(stats),flush=True)
            last = now
        if seconds and now-started>=seconds:
            break
    return stats


if __name__=="__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed",type=int,default=7010000)
    ap.add_argument("--cases",type=int,default=50)
    ap.add_argument("--seconds",type=int)
    ap.add_argument("--full",action="store_true")
    args = ap.parse_args()
    if args.cases<=0 or (args.seconds is not None and args.seconds<=0):
        ap.error("测试组数和时长应为正整数。")
    print(datetime.now().isoformat(timespec="seconds"),"开始",args,flush=True)
    results = audit(**vars(args))
    print(datetime.now().isoformat(timespec="seconds"),"核对通过",dict(results),flush=True)
