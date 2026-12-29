"""整机瞬态记录、复算输入与场文件。基础导入不加载稀疏求解器。"""
from dataclasses import dataclass
import json
from html import escape
from io import BytesIO, StringIO
from math import atan2, degrees
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from design_query import compact_query
from rotor_cycle import NOTE, encode_cycle, PARAMS
from rotor_input import encode
from rotor_motion import parameters
from rotor_options import save_options
from rotor_report import _csv, _table

HISTORY = ("时间 s","阶段","载荷倍率","最高 °C","峰压 MPa","等效应力 MPa","累积等效塑性应变 %",
           "本步最大滑移 μm","本步摩擦热 J","本步塑性热 J","输入热 J","储热 J","本步散热 J","热平衡误差 J",
           "力学残差","热力迭代")
JOINT = ("界面","峰压 MPa","受压 %","切应力 MPa","滑移点","最大滑移 μm","最大开缝 μm","摩擦传矩 N·m","平键传矩 N·m")


def history(run):
    return _rows(run.frames)


def _rows(frames):
    for f in frames:
        yield (f.time,f.phase,f.factor,f.temp.max(),f.traction[:,0].max(),f.vm.max(),100*f.alpha.max(),
               1000*f.slip.max(),f.friction_j,f.plastic_j,f.external_j,f.storage_j,f.rejected_j,
               f.balance,f.residual,f.couplings)


CHECK = ("指标","粗档","细档","细档减粗档","相对变化 %")
CHECK_NOTE = ("两档对照不能证明收敛。峰值各取全程最大值。温度只列温差，应变差以百分点表示。"
              "相对变化以粗档为基准，粗档为零时留空。时间对照保留原载荷折点，网格对照保留原时间步。")


@dataclass(frozen=True)
class Comparison:
    label: str
    rows: tuple
    history: tuple
    message: str
    changed_yield: bool
    angles: tuple = ()
    middle: tuple = ()


def compare(run,kind,progress=None):
    from rotor_machine import rerun
    if kind in run.checks:
        return run.checks[kind]
    angles,middle,note = (),(),""
    if kind=="mesh" and run.order==2:
        from rotor_hotspots import angle_study
        angles,other,middle,note = angle_study(run,progress)
    else:
        other = rerun(run,kind,progress)
    coarse,fine = run.frames,other
    if kind=="time":
        label = f"时间步 {len(coarse)-1} → {len(fine)-1} 步（网格 {run.cycle.level}）"
    elif angles:
        label = f"二次圆弧 8 → {angles[-1][0]} 段（{len(coarse)-1} 步）"
    else:
        if run.cycle.level==4:
            coarse,fine = fine,coarse
        label = f"网格 2 → 4（{len(coarse)-1} 步）"

    def delta(title,measure,relative=True):
        a,b = measure(coarse),measure(fine)
        return title,a,b,b-a,100*(b-a)/a if relative and a else None

    temperature = delta("最高温度 °C",lambda fs:max(f.temp.max() for f in fs),relative=False)
    strain = delta("最大累积塑性应变 %",lambda fs:100*fs[-1].alpha.max())
    rows = (
        temperature,
        delta("末步最高温度 °C",lambda fs:fs[-1].temp.max(),relative=False),
        delta("等效应力峰值 MPa",lambda fs:max(f.vm.max() for f in fs)),
        delta("接触峰压 MPa",lambda fs:max(f.traction[:,0].max() for f in fs)),
        strain,
        delta("累计摩擦热 J",lambda fs:sum(f.friction_j for f in fs)),
        delta("累计塑性转热 J",lambda fs:sum(f.plastic_j for f in fs)),
    )
    changed = yielded(coarse[-1])!=yielded(fine[-1])
    status = ("两档屈服判断不同，请进一步细化复核。" if changed else
              "两档均出现塑性累积。" if yielded(fine[-1]) else "两档均未检出塑性累积。")
    _,p,q,_,change = strain
    relative = f"（相对变化 {change:+.4g}%）" if change is not None else ""
    message = (f"{label}，最高温度变化 {temperature[3]:+.5g} °C，"
               f"最大累积塑性应变从 {p:.5g}% 变为 {q:.5g}%{relative}。"+status)
    result = Comparison(label,rows,tuple(_rows(other)),message+note,changed,angles,tuple(_rows(middle)))
    run.checks[kind] = result
    return result


def comparisons(run):
    # 固定展示和文件顺序，与点击顺序无关。
    for kind in ("time","mesh"):
        if kind in run.checks:
            yield kind,run.checks[kind]


def joints(run,f):
    import numpy as np
    for i,j in enumerate(run.model.joints):
        tr = f.traction[j.block]
        slip = f.slip[j.block]
        torque = -j.radius*(tr[:,2]@j.area)/1000
        key = f.torque_nm[i-2] if i>=2 and len(f.torque_nm) else None
        yield (j.label,tr[:,0].max(),100*j.area[tr[:,0]>1.e-8].sum()/j.area.sum(),
               np.linalg.norm(tr[:,1:],axis=1).max(),np.count_nonzero(slip>1.e-9),
               slip.max()*1000,f.opening[j.block].max()*1000,torque,key)


def pretty(rows):
    for row in rows:
        yield tuple("—" if value is None else value if isinstance(value,str) else f"{value:.6g}" for value in row)


def heat_text(run):
    hot = max(run.frames,key=lambda f:f.temp.max())
    return (f"最高温度 {hot.temp.max():.6g} °C，出现在 {hot.time:.6g} s，"
            f"末步最高 {run.frames[-1].temp.max():.6g} °C。"
            f"累计摩擦热 {sum(f.friction_j for f in run.frames):.6g} J，"
            f"塑性转热 {sum(f.plastic_j for f in run.frames):.6g} J。")


def yielded(frame):
    return bool(frame.alpha.max()>1.e-12)


def metal_text(run,*,shaft_only=False):
    last = run.frames[-1]
    cells = run.model.regions==0 if shaft_only else slice(None)
    peak = max(f.vm[cells].max() for f in run.frames)
    strain = last.alpha[cells].max()
    result = ("仅统计阶梯轴。" if shaft_only else "")+f"峰值等效应力 {peak:.6g} MPa，初始屈服强度 {run.study.plan.spec.yield_mpa:g} MPa。"
    if strain>1.e-12:
        return result+f"发生塑性变形，末步最大累积等效塑性应变 {100*strain:.6g}%。卸载后仍保留材料历史。"
    return result+"本次离散载荷历程未检出塑性累积，仍需复核网格和实际材料曲线。"


def friction_text(run):
    top = max(run.frames,key=lambda f:f.slip.max())
    j = max(run.model.joints,key=lambda j:top.slip[j.block].max())
    if top.slip.max()<1.e-9:
        return "未检出受压接触点的不可逆滑移，开缝点不计入。"
    return (f"最大单步滑移位于{j.label}，在 {top.time:.6g} s 达到 {top.slip.max()*1000:.6g} μm。"
            "仅计入受压时的不可逆相对滑移。")


def summary(run):
    method = "27 节点有理二次六面体。" if run.order==2 else ""
    return (method+f"Ø{run.diameter:g} mm，组合 {run.case}，整机轴系 {len(run.model.grid.cells)} 个单元，"
            f"{len(run.frames)-1} 个时间步。"+heat_text(run)+friction_text(run)+metal_text(run))


# 仅规范化完整的只读问句。含改参要求或多重意图的句子继续交给原命令处理。
_QUESTIONS = {
    "哪里应力最集中": "应力集中在哪",
    "应力最集中的位置在哪": "应力集中在哪",
    "这根轴发生屈服了吗": "轴有没有屈服",
    "轴发生屈服了吗": "轴有没有屈服",
    "这根轴有没有屈服": "轴有没有屈服",
    "发生屈服了吗": "有没有屈服",
    "有没有发生屈服": "有没有屈服",
    "最高温度是多少": "最高温度",
    "最高温度有多高": "最高温度",
    "温度最高是多少": "最高温度",
    "最大塑性应变在哪": "塑性峰值在哪",
    "最大塑性应变在哪里": "塑性峰值在哪",
    "塑性应变峰值在哪里": "塑性峰值在哪",
    "哪个地方发生了滑移": "哪里滑移",
    "哪里发生了滑移": "哪里滑移",
    "哪里发生滑移": "哪里滑移",
}


def question(run,text,*,view=None):
    q = compact_query(text).strip("。?!")
    q = q.removeprefix("请问").lstrip(",")
    q = _QUESTIONS.get(q,q)
    if q in ("分方向复核","哪个方向更敏感","轴向还是径向"):
        if not run or not run.adaptive:
            return "请在二次网格完成自适应加密和分方向复核，或使用 --quadratic --adapt-directions。"
        report = run.adaptive
        note = report.direction_note()
        if not report.directions:
            return note
        base = report.readings[0]
        a,r = report.directions
        if any(v.strain<=1.e-12 for v in (base,a,r)):
            return note+"至少一组未检出塑性，不能用相对变化比较塑性敏感性。"
        if len({v.part for v in (base,a,r)})>1:
            return note+"峰值所在零件发生切换，请先比较同一零件的固定段平均值。"
        dx,dr = (100*(v.strain/base.strain-1) for v in (a,r))
        which = ("两个方向的峰值变化幅度接近。" if abs(abs(dx)-abs(dr))<.01 else
                 f"本轮塑性峰值对{'轴向' if abs(dx)>abs(dr) else '径向'}加密更敏感。")
        return note+f"仅轴向变化 {dx:+.4g}%，仅径向变化 {dr:+.4g}%。"+which
    if q in ("应力集中","局部应力","应力集中在哪","应力集中在哪里","应力集中系数","局部应力集中","危险截面"):
        if run is None or run.order!=2:
            return "请在整机瞬态选择二次曲面单元，或在命令行追加 --quadratic。"
        from rotor_hotspots import explain
        return explain(selected(run,view))
    if q in ("周向收敛了吗","圆柱曲面","二次单元收敛了吗"):
        if run and run.order==2 and "mesh" in run.checks:
            return run.checks["mesh"].message
        if run and run.order==2 and run.adaptive and run.adaptive.options.cross:
            return run.adaptive.summary()
        return "请选择二次曲面单元并运行周向对照，或使用 --quadratic --machine-check mesh。"
    if q=="塑性峰值在哪" and run and run.order==2 and not run.adaptive:
        from rotor_adaptive import measure
        value = measure(run)
        if value.strain<=1.e-12:
            return "当前二次网格未检出塑性累积。"
        return f"二次网格峰值位于{value.part}，X 约 {value.location[0]:.6g} mm，最大累积塑性应变 {value.strain*100:.6g}%。"
    if q in ("收敛了吗","塑性收敛了吗","自适应加密","自适应网格","网格收敛了吗","收敛性分析","塑性峰值在哪","周向复核"):
        if run is None or run.adaptive is None:
            return "请在「整机瞬态」先运行自适应加密，或使用 --adapt。周向复核可加 --adapt-angle。"
        if q=="塑性峰值在哪":
            value = (run.adaptive.cross or run.adaptive.readings)[-1]
            if value.strain<=1.e-12:
                return "最后完成的网格未检出塑性累积。"
            x,y,z = value.location
            return (f"最后完成的网格中，{value.part}的塑性峰值为 {100*value.strain:.6g}%，"
                    f"积分点坐标 X、Y、Z 分别为 {x:.6g}、{y:.6g}、{z:.6g} mm。位置随网格变化。")
        return run.adaptive.summary()
    if q in ("整机精度","整机收敛了吗","整机对照","时间步对照","网格对照"):
        if run and run.adaptive and q in ("整机精度","整机收敛了吗"):
            return run.adaptive.summary()
        kind = {"时间步对照":"time","网格对照":"mesh"}.get(q)
        found = [v.message for k,v in comparisons(run) if kind is None or k==kind] if run else []
        if not found:
            return "请在「整机瞬态」计算后选择相应对照，或使用 --machine-check "+(kind or "both")+"。"
        return "".join(found)+CHECK_NOTE
    if q not in ("整机分析","整机摩擦","哪里滑移","摩擦发热","瞬态温度","最高温度","有没有屈服","轴有没有屈服","弹塑性","塑性变形","残余塑性"):
        return None
    if run is None:
        return "请先在「整机瞬态」计算当前装配，或在命令行使用 --machine。"
    prefix = "基准网格。" if run.adaptive else ""
    if run.adaptive and view in ("加密末轮","周向复核"):
        choice = selected(run,view)
        if choice is not run:
            run,prefix = choice,view+"。"
    if q in ("哪里滑移","整机摩擦"):
        return prefix+friction_text(run)
    if q in ("摩擦发热","瞬态温度","最高温度"):
        return prefix+heat_text(run)
    if q=="整机分析":
        return prefix+summary(run)
    return prefix+metal_text(run,shaft_only=q=="轴有没有屈服")


def selected(run,view):
    if run.adaptive and view=="加密末轮" and run.adaptive.final:
        return run.adaptive.final
    if run.adaptive and view=="周向复核" and run.adaptive.angular_run:
        return run.adaptive.angular_run
    return run


def vtk(run,frame):
    import numpy as np
    m = run.model
    grid = m.grid
    if run.order==2:
        from rotor_quadratic import linearized
        grid = linearized(grid)
    n,k = len(grid.xyz),len(grid.cells)
    out = StringIO()
    out.write(f"# vtk DataFile Version 3.0\nMachine t={frame.time:.9g} s\nASCII\nDATASET UNSTRUCTURED_GRID\nPOINTS {n} double\n")
    np.savetxt(out,m.grid.xyz,"%.10g")
    out.write(f"CELLS {k} {9*k}\n")
    np.savetxt(out,grid.cells,"8 "+" ".join(["%d"]*8))
    out.write(f"CELL_TYPES {k}\n"+"12\n"*k)
    def scalar(name,v):
        out.write(f"SCALARS {name} double\nLOOKUP_TABLE default\n")
        np.savetxt(out,v,"%.10g")
    out.write(f"POINT_DATA {n}\nVECTORS displacement_mm double\n")
    np.savetxt(out,frame.displacement,"%.10g")
    scalar("temperature_C",frame.temp)
    for label,values in (("pressure_MPa",frame.traction[:,0]),("slip_mm",frame.slip),("opening_mm",frame.opening)):
        data = np.zeros(n)
        for j in m.joints:
            data[j.inner] = data[j.outer] = values[j.block]
        scalar(label,data)
    out.write(f"CELL_DATA {k}\n")
    if run.order==2:
        scalar("quadratic_parent",np.repeat(np.arange(len(m.regions)),8))
    for key,values in (("part_id",m.regions),("gauss_max_vm_MPa",frame.vm),("gauss_max_PEEQ",frame.alpha)):
        scalar(key,np.repeat(values,8) if run.order==2 else values)
    return out.getvalue().encode("ascii")


def adaptive_files(report,files):
    from rotor_adaptive import HEAD,WINDOW,DIRECTIONS
    sections = ["<h2>自适应加密与收敛趋势</h2>",f"<p>{escape(report.summary())}</p>",
                _table(HEAD,pretty(report.rows())),
                "<p>峰值应变为最大累积等效塑性应变。变化按相邻两轮计算，分母为零时留空。"
                "应变体积积分使用无量纲应变和各积分点体积。周向复核保留末轮分段，逐档和前一档比较。</p>"]
    files["convergence.csv"] = _csv(HEAD,report.rows())
    if report.readings[0].window:
        files["fixed-window.csv"] = _csv(WINDOW,report.window_rows())
        sections.extend(("<h2>固定轴向区间</h2><p>取基准峰值单元所在的整段同一零件，"
                         "各轮用同一组轴向边界，按高斯点体积平均。平均值不参与峰值达标判定。</p>",
                         _table(WINDOW,pretty(report.window_rows()))))
    config = report.options
    flags = f"--adapt --adapt-rounds {config.rounds} --adapt-tol {config.tolerance}"
    if report.directions:
        flags += " --adapt-directions"
        files["directions.csv"] = _csv(DIRECTIONS,report.direction_rows())
        sections.extend(("<h2>分方向复核</h2>",f"<p>{escape(report.direction_note())}</p>",
                         _table(DIRECTIONS,pretty(report.direction_rows()))))
    if config.cross:
        flags += " --adapt-angle"
        if config.max_sectors!=24:
            flags += f" --adapt-sectors {config.max_sectors}"
    sections.append(f"<p>复算请载入四份 JSON 输入，并追加 <code>{flags}</code>。"
                    "加密方案和停止原因见 adaptive.json。</p>")
    data = dict(rounds=config.rounds,tolerance_percent=config.tolerance,cross=config.cross,
                sweep_stable=report.stable,cross_within_tolerance=report.cross_ok if report.cross else None,
                stop=report.reason,cross_error=report.cross_error,
                checked_sectors=[report.sectors(i+1) for i in range(len(report.cross))],
                plans=[dict(planes_mm=p.planes,radial_fractions=p.layers) for p in report.plans])
    if config.max_sectors!=24:
        data["max_sectors"] = config.max_sectors
    if report.directions:
        data["direction_check"] = True
    files["adaptive.json"] = json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False).encode("utf-8")
    if report.final:
        last = report.final
        files["adaptive-last.vtk"] = vtk(last,last.frames[-1])
        files["adaptive-history.csv"] = _csv(HISTORY,history(last))
        sections.append("<p>adaptive-last.vtk 和 adaptive-history.csv 对应末轮加密的场与历程。"
                        "本页原时间历程、peak.vtk 和 last.vtk 仍对应基准计算。</p>")
    if report.angular_run:
        angular = report.angular_run
        files["angular-last.vtk"] = vtk(angular,angular.frames[-1])
        files["angular-history.csv"] = _csv(HISTORY,history(angular))
        sections.append("<p>angular-last.vtk 和 angular-history.csv 对应最后完成的周向复核。</p>")
    return sections


def high_order_files(run,files,prefix=""):
    from rotor_hotspots import HEAD,critical,explain,rows
    from rotor_quadratic import NODES
    model = run.model
    data = dict(coordinates_mm=model.grid.xyz.tolist(),weights=model.weights.tolist(),
                natural_nodes=NODES.tolist(),cells=model.grid.cells.tolist(),part_id=model.regions.tolist())
    files[prefix+"geometry.json"] = json.dumps(data,separators=(",",":"),allow_nan=False).encode("ascii")
    files[prefix+"sections.csv"] = _csv(HEAD,rows(run))
    top = [(time,factor,*cut) for time,factor,cut in critical(run)]
    files[prefix+"hotspots.csv"] = _csv(HEAD,top)
    return ["<h2>轴上局部应力集中</h2>",f"<p>{escape(explain(run))}</p>",_table(HEAD,pretty(top)),
            "<p>geometry.json 包含二次节点、权重、自然坐标与从零开始的连接编号。"
            "VTK 按每个二次单元八个子六面体显示，场量保留父单元积分点峰值。"
            "各时刻的轴向截面见 sections.csv。命令行可用 --quadratic 重新计算。</p>"]


def package(run):
    m = run.model
    peak = max(run.frames,key=lambda f:f.vm.max())
    files = {"input.json":encode(run.study.plan.spec,run.study.settings,run.diameter,run.case),
             "motion.json":parameters(run.motion),"advanced.json":save_options(run.thermal),
             "cycle.json":encode_cycle(run.cycle),"history.csv":_csv(HISTORY,history(run)),
             "joints.csv":_csv(("时间 s",*JOINT),((f.time,*line) for f in run.frames for line in joints(run,f))),
             "reactions.csv":_csv(("时间 s","A Y N","A Z N","B Y N","B Z N"),
                                  ((f.time,*f.reactions.ravel()) for f in run.frames)),
             "peak.vtk":vtk(run,peak),"last.vtk":vtk(run,run.frames[-1])}
    def surface():
        for f in run.frames:
            for j in m.joints:
                for k,(node,area) in enumerate(zip(j.inner,j.area,strict=True),j.block.start):
                    x,y,z = m.grid.xyz[node]
                    yield (f.time,j.label,x,degrees(atan2(z,y))%360,area,*f.traction[k],f.slip[k]*1000,f.opening[k]*1000)
    files["contact.csv"] = _csv(("时间 s","界面","X mm","方位 °","面积 mm²","压力 MPa","轴向切应力 MPa",
                                  "周向切应力 MPa","单步滑移 μm","开缝 μm"),surface())
    text = ['<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
            '<title>整机轴系热力瞬态</title><style>body{font:16px/1.7 system-ui;color:#153740;max-width:1200px;'
            'margin:auto;padding:2%}.scroll{overflow:auto}table{border-collapse:collapse}th,td{padding:7px;'
            'border:1px solid #bcd2ce}th{background:#e4f4f0}h2{color:#17665e}</style>',
            '<h1>整机轴系热力瞬态</h1>',f'<p>{escape(summary(run))}</p><p>{NOTE}</p>',
            f'<p>网格等级 {run.cycle.level}，摩擦系数 {run.motion.friction:g}，轮毂过盈 {run.motion.fit_um:g} μm，'
            f'发热 {run.thermal.watts1:g} / {run.thermal.watts2:g} W。热量自初装状态起累计。</p>',
            '<h2>时间历程</h2>',_table(HISTORY,pretty(history(run))),
            f'<h2>峰值应力时刻的四处界面 · {peak.time:g} s</h2>',_table(JOINT,pretty(joints(run,peak))),
            '<h2>加载与材料输入</h2>',_table(("参数","取值"),((title,getattr(run.cycle,key)) for key,_,_,title in PARAMS)),
            '<p>peak.vtk 对应应力峰值时刻，last.vtk 对应末步。场量按单元内'
            +('二十七' if run.order==2 else '八')+'个高斯点最大值输出。'
            '复算时使用四份 JSON 输入，详见 docs/machine.md。</p>']
    if run.order==2:
        text.extend(high_order_files(run,files))
    if run.checks:
        sections = ["<h2>时间步与网格对照</h2>",f"<p>{CHECK_NOTE}</p>"]
        data = []
        for kind,check in comparisons(run):
            sections.extend((f"<p>{escape(check.message)}</p>",_table(CHECK,pretty(check.rows))))
            data.extend((check.label,*row) for row in check.rows)
            files[kind+"-history.csv"] = _csv(HISTORY,check.history)
            if check.angles:
                from rotor_hotspots import ANGLE_HEAD
                sections.append(_table(ANGLE_HEAD,pretty(check.angles)))
                files["circumference.csv"] = _csv(ANGLE_HEAD,check.angles)
                if check.middle:
                    files["mesh12-history.csv"] = _csv(HISTORY,check.middle)
        files["checks.csv"] = _csv(("对照",*CHECK),data)
        text.extend(sections)
    if run.adaptive:
        text.extend(adaptive_files(run.adaptive,files))
        if run.order==2:
            for item,prefix in ((run.adaptive.final,"adaptive-"),(run.adaptive.angular_run,"angular-")):
                if item:
                    high_order_files(item,files,prefix)
    text.append("</html>")
    files["machine.html"] = "".join(text).encode("utf-8")
    b = BytesIO()
    with ZipFile(b,"w") as z:
        for name,data in files.items():
            info = ZipInfo(name)
            info.create_system = 0
            z.writestr(info,data,compress_type=ZIP_DEFLATED,compresslevel=4)
    return b.getvalue()
