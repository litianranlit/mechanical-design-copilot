"""整机瞬态记录、复算输入与场文件。基础导入不加载稀疏求解器。"""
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
    for f in run.frames:
        yield (f.time,f.phase,f.factor,f.temp.max(),f.traction[:,0].max(),f.vm.max(),100*f.alpha.max(),
               1000*f.slip.max(),f.friction_j,f.plastic_j,f.external_j,f.storage_j,f.rejected_j,
               f.balance,f.residual,f.couplings)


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


def metal_text(run):
    last = run.frames[-1]
    peak = max(f.vm.max() for f in run.frames)
    result = f"峰值等效应力 {peak:.6g} MPa，初始屈服强度 {run.study.plan.spec.yield_mpa:g} MPa。"
    if last.alpha.max()>1.e-12:
        return result+f"发生塑性变形，末步最大累积等效塑性应变 {100*last.alpha.max():.6g}%。卸载后仍保留材料历史。"
    return result+"本次离散载荷历程未检出塑性累积，仍需复核网格和实际材料曲线。"


def friction_text(run):
    top = max(run.frames,key=lambda f:f.slip.max())
    j = max(run.model.joints,key=lambda j:top.slip[j.block].max())
    if top.slip.max()<1.e-9:
        return "未检出受压接触点的不可逆滑移，开缝点不计入。"
    return (f"最大单步滑移位于{j.label}，在 {top.time:.6g} s 达到 {top.slip.max()*1000:.6g} μm。"
            "仅计入受压时的不可逆相对滑移。")


def summary(run):
    return (f"Ø{run.diameter:g} mm，组合 {run.case}，整机轴系 {len(run.model.grid.cells)} 个单元，"
            f"{len(run.frames)-1} 个时间步。"+heat_text(run)+friction_text(run)+metal_text(run))


def question(run,text):
    q = compact_query(text).strip("。?!")
    if q not in ("整机分析","整机摩擦","哪里滑移","摩擦发热","瞬态温度","最高温度","有没有屈服","弹塑性","塑性变形","残余塑性"):
        return None
    if run is None:
        return "请先在「整机瞬态」计算当前装配，或在命令行使用 --machine。"
    if q in ("哪里滑移","整机摩擦"):
        return friction_text(run)
    if q in ("摩擦发热","瞬态温度","最高温度"):
        return heat_text(run)
    if q=="整机分析":
        return summary(run)
    return metal_text(run)


def vtk(run,frame):
    import numpy as np
    m = run.model
    n,k = len(m.grid.xyz),len(m.grid.cells)
    out = StringIO()
    out.write(f"# vtk DataFile Version 3.0\nMachine t={frame.time:.9g} s\nASCII\nDATASET UNSTRUCTURED_GRID\nPOINTS {n} double\n")
    np.savetxt(out,m.grid.xyz,"%.10g")
    out.write(f"CELLS {k} {9*k}\n")
    np.savetxt(out,m.grid.cells,"8 "+" ".join(["%d"]*8))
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
    scalar("part_id",m.regions)
    scalar("gauss_max_vm_MPa",frame.vm)
    scalar("gauss_max_PEEQ",frame.alpha)
    return out.getvalue().encode("ascii")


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
            '<p>peak.vtk 对应应力峰值时刻，last.vtk 对应末步。场量按单元内八个高斯点最大值输出。'
            '复算时使用四份 JSON 输入，详见 docs/machine.md。</p></html>']
    files["machine.html"] = "".join(text).encode("utf-8")
    b = BytesIO()
    with ZipFile(b,"w") as z:
        for name,data in files.items():
            info = ZipInfo(name)
            info.create_system = 0
            z.writestr(info,data,compress_type=ZIP_DEFLATED,compresslevel=4)
    return b.getvalue()
