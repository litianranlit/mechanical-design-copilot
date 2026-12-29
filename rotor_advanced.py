"""热接触、陀螺临界转速与优化记录的统一入口及离线交付。"""
from dataclasses import dataclass,replace
from html import escape
from io import BytesIO
from math import atan2, degrees
from zipfile import ZipFile, ZipInfo

from design_query import compact_query
from rotor_contact import contacts
from rotor_input import encode
from rotor_motion import parameters
from rotor_options import NOTE, save_options, INPUTS
from rotor_report import _csv, _table


@dataclass
class Review:
    study: object
    diameter: float
    case: int
    motion: object
    cfg: object
    fields: tuple
    spin: object
    blocked: str
    search: object


def review(study,row,case,motion,cfg,*,search=False,use_ai=False,progress=None):
    from rotor_thermal import analyze_pair
    from rotor_critical import critical
    from rotor_search import optimize
    fits, clamps = contacts(study,row,case,motion)
    if progress:
        progress("计算两处轴毂温度、接触压力和热应力")
    fields = analyze_pair(study,row,case,motion,cfg)
    reason = [c.side+" 端失去夹紧" for c in clamps if c.compression<=0]
    if any(f.transverse<=0 for f in fits):
        reason.append("存在游离轮毂")
    blocked = "、".join(reason)
    if blocked:
        blocked += "，暂停临界转速分析。"
    spin = None
    if not blocked:
        if progress:
            progress("计算陀螺分支与同步交点")
        spin = critical(study,row,case,motion)
    result = None
    if search and all(c.compression>0 for c in clamps):
        result = optimize(study,row,motion,cfg,use_ai=use_ai,progress=progress)
    elif search:
        blocked += "请先恢复夹紧，再进行自动优化。"
    return Review(study,row.diameter,case,motion,cfg,fields,spin,blocked,result)


THERMAL = ("轮毂","发热 W","轴端 W","对流 W","最高 °C","峰压 MPa","受压 %","最大开缝 μm",
           "中心等效应力峰值 MPa","迭代次数","相对残差")
CROSS = ("序号","同步交点 r/min","涡动","相对残差","与工作点间隔 %","超过目录限速")
TRACE = ("轮次","选点方式","直径 mm","直径过盈 μm","轴毛坯 kg","工作振幅 μm","振幅控制组合","临界间隔 %",
         "峰压 MPa","受压 %","最高 °C","应力 MPa","结论")


def heat_rows(a):
    for j,h in enumerate(a.fields,1):
        yield (j,h.power,h.ends,h.convection,h.temperature.max(),h.pressure.max(),h.fraction*100,
               1000*h.opening.max(),h.stress.max(),h.steps,h.residual)


def crossing_rows(spin):
    for j,c in enumerate(spin.roots,1):
        yield (j,c.rpm,c.whirl,c.residual,100*abs(c.rpm-spin.current)/spin.current,
               "是" if c.rpm>spin.limit else "否")


def trace_rows(search,*,checks=False):
    failed = {(v.diameter,v.fit) for v in search.checks if not v.passed}
    for j,t in enumerate(search.checks if checks else search.rows,1):
        line = "、".join(t.failures)
        if not line:
            line = ("相邻网格未通过" if (t.diameter,t.fit) in failed else
                    "本轮推荐" if t==search.best else "复核通过" if checks else "初算通过")
        yield (j,t.origin,t.diameter,t.fit,t.mass,t.peak,t.controlling,t.separation,t.pressure,t.fraction,
               t.temp,t.vm,line)


def pretty(rows):
    for values in rows:
        yield tuple("—" if x is None else x if isinstance(x,str) else f"{x:.7g}" for x in values)


def heat_text(a):
    return "".join(f"轮毂 {j} 局部最高 {h.temperature.max():.5g} °C，接触峰压 {h.pressure.max():.5g} MPa，"
                   f"受压面积占 {100*h.fraction:.5g}%，轴端导热 {h.ends:.5g} W，外圆对流 {h.convection:.5g} W。"
                   for j,h in enumerate(a.fields,1))


def spin_text(a):
    if a.blocked:
        return a.blocked
    s = a.spin
    return (f"工作点 {s.current:g} r/min，含盘陀螺效应的最大轮毂振幅 {max(s.amplitudes):.6g} μm。"
            f"最近的临界转速（同步交点）约 {s.nearest.rpm:.7g} r/min，{s.nearest.whirl}涡动，"
            f"与工作点间隔 {s.separation:.6g}%（以工作转速为分母）。"
            f"轴承目录限速 {s.limit:g} r/min。同步交点不等于响应峰值，不可据此试车。")


def search_text(search):
    if not search:
        return "当前没有优化记录。请运行自动迭代。"
    b = search.best
    lead = f"{search.goal}，在 {search.pool} 个候选中复算 {len(search.rows)} 个，每轮核对全部载荷组合。"
    if not b:
        return lead+"本轮没有可推荐项。请查看每轮淘汰原因。"
    message = (f"已验证项中推荐 Ø{b.diameter:g} mm、直径过盈 {b.fit:g} μm，"
               f"轴毛坯质量 {b.mass:.6g} kg，最不利工作振幅 {b.peak:.6g} μm，最小临界间隔 {b.separation:.6g}%。")
    base = search.rows[0]
    if b==base:
        message += "本轮保留原方案。"
    elif base.peak is not None:
        message += (f"相对原方案，轴毛坯质量变化 {b.mass-base.mass:+.5g} kg，"
                    f"最大工作振幅变化 {b.peak-base.peak:+.5g} μm。")
    v = search.checks[-1]
    message += (f"网格 {search.verify_level} 复核通过，最大接触压力 {b.pressure:.5g} → {v.pressure:.5g} MPa，"
                f"单元中心应力峰值 {b.vm:.5g} → {v.vm:.5g} MPa。")
    return lead+message+"两档通过不代表网格收敛，仅在已验证候选中比较，未证明全局最优。"


def issues(a):
    cfg = a.cfg
    s = a.study.plan.spec
    for j,f in enumerate(a.fields,1):
        flags = []
        if f.pressure.max()>cfg.pressure:
            flags.append("压力超限")
        if f.temperature.max()>cfg.temperature:
            flags.append("温度超限")
        if f.fraction*100+1.e-7<cfg.minimum:
            flags.append("受压面积不足")
        if f.stress.max()>s.yield_mpa/s.required:
            flags.append("单元中心等效应力超限")
        if f.fraction<1-1.e-9:
            flags.append("局部脱开，恒定界面热导与冷态线性化需复核")
        if flags:
            yield f"轮毂 {j} "+"、".join(flags)+"。"
    if a.blocked:
        yield a.blocked
    elif a.spin.separation<cfg.margin:
        yield "临界间隔低于设定值。"


def question(a,text):
    q = compact_query(text).strip("。?!")
    if q not in ("临界转速","临界转速是多少","坎贝尔图","热力耦合","热接触","三维接触压力","热平衡",
                 "自动优化结果","优化推荐","为什么推荐这个方案"):
        return None
    if a is None:
        return "请在「热接触与优化」中计算当前组合，或用 --advanced 运行。"
    if q in ("自动优化结果","优化推荐","为什么推荐这个方案"):
        return search_text(a.search) if a.search else (a.blocked or search_text(None))
    head = f"Ø{a.diameter:g} mm，组合 {a.case}。"
    if q in ("临界转速","临界转速是多少","坎贝尔图"):
        return head+spin_text(a)
    return head+heat_text(a)+"".join(issues(a))


def package(a):
    s = a.study.plan.spec
    files = {"input.json":encode(s,a.study.settings,a.diameter,a.case),
             "motion.json":parameters(a.motion),"advanced.json":save_options(a.cfg)}
    html = ['<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
            '<title>轴系进阶复核</title><style>body{font:16px/1.7 system-ui;color:#18394a;margin:auto;'
            'padding:2%;max-width:1200px}h2{color:#08675b}.scroll{overflow:auto}table{border-collapse:collapse;'
            'width:100%}th,td{border:1px solid #b6d1d2;padding:6px}th{background:#e6f5ef}'
            '@media print{table{font-size:9px}.scroll{overflow:visible}}</style><h1>轴毂热接触与转子临界转速</h1>',
            f"<p>Ø{a.diameter:g} mm · 组合 {a.case} · 直径过盈 {a.motion.fit_um:g} μm · 网格等级 {a.cfg.level}</p>",
            f"<p>{NOTE}</p><p>{escape(heat_text(a))}</p><p>{escape(''.join(issues(a)))}</p>"]
    def table(name,title,head,data):
        values = tuple(data)
        files[name+".csv"] = _csv(head,values)
        html.extend([f"<h2>{title}</h2>",_table(head,pretty(values))])
    table("heat","局部稳态与法向接触",THERMAL,heat_rows(a))
    for j,f in enumerate(a.fields,1):
        files[f"hub{j}.vtk"] = f.vtk()
        p = f.pair
        files[f"interface{j}.csv"] = _csv(("轴向 X mm","方位 °","节点面积 mm²","轴 °C","孔 °C","压力 MPa","开缝 μm"),
            ((p.grid.xyz[i,0]+f.center,degrees(atan2(z,y))%360,area,f.temperature[i],f.temperature[o],v,g*1000)
             for i,o,(y,z),area,v,g in zip(p.inside,p.outside,p.normals,p.area,f.pressure,f.opening,strict=True)))
    if a.spin:
        spin = a.spin
        html.append("<p>"+spin_text(a)+"</p>")
        table("crossings","前八个同步交点",CROSS,crossing_rows(spin))
        files["campbell.csv"] = _csv(("转速 r/min","同步 Hz",*(f"第{i}频率 Hz" for i in range(1,9))),
                                     ((rpm,rpm/60,*hz) for rpm,hz in zip(spin.rpm,spin.hz,strict=True)))
    if a.search:
        html.append("<p>"+escape(search_text(a.search))+"</p>")
        table("iterations","全组合自动迭代记录",TRACE,trace_rows(a.search))
        if a.search.checks:
            table("mesh_check","相邻接触网格复核",TRACE,trace_rows(a.search,checks=True))
        b = a.search.best
        if b:
            files["winner/input.json"] = encode(s,a.study.settings,b.diameter,a.case)
            files["winner/motion.json"] = parameters(replace(a.motion,fit_um=b.fit))
            html.append("<p>图表和 VTK 对应原始查看项。推荐项请使用 winner 目录的两份输入配合原 advanced.json 复算。</p>")
    html.append("<h2>复核参数</h2>"+_table(("参数","输入"),((label,getattr(a.cfg,k)) for k,_,_,label in INPUTS)))
    html.append("<p>细节见项目 docs/advanced.md。使用三份输入重新计算，切勿直接沿用旧报告结论。</p></html>")
    files["advanced.html"] = "".join(html).encode("utf-8")
    buf = BytesIO()
    with ZipFile(buf,"w") as z:
        for name,data in files.items():
            info = ZipInfo(name)
            info.create_system = 0
            z.writestr(info,data)
    return buf.getvalue()
