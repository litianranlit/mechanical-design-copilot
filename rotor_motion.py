"""动力学报告与可复用参数。基础功能不导入 NumPy。"""
import json
from dataclasses import asdict
from io import BytesIO
from math import radians
from zipfile import ZipFile, ZipInfo

from design_query import compact_query
from rotor_contact import Setup, LIMITS, NOTE
from rotor_input import encode, _fields
from rotor_report import _csv, _table, NOTICE


def parameters(cfg):
    return (json.dumps(asdict(cfg), indent=2, allow_nan=False)+"\n").encode("utf8")


def read_setup(raw):
    if type(raw) is not bytes or len(raw)>8192:
        raise ValueError("动力学参数文件最大 8 KiB。")
    try:
        obj = json.loads(raw.decode("utf-8-sig"),object_pairs_hook=_fields)
        if type(obj) is not dict or set(obj) != set(asdict(Setup())):
            raise ValueError
        return Setup(**obj)
    except (ValueError,TypeError,RecursionError,OverflowError):
        raise ValueError("请使用完整的动力学参数 JSON，核对字段、单位和取值。") from None


CONTACT = ("轮毂","接触","圆弧 °","偏移 μm","最小 MPa","最大 MPa","摩擦上限 N·m","需求 N·m")
CLAMP = ("端","初装 N","沉降后 N","分离载荷 N","分离临界 N","紧固件 N","剩余夹紧 N","平均 MPa","开缝 μm","状态")
MODES = ("阶次","频率 Hz","1× 对应 r/min","相邻网格变化 %")


def contact_rows(a):
    for i,f in enumerate(a.fits,1):
        yield (i, f.state, f.arc, 1000*f.offset, f.p_min, f.p_max, f.friction_nm, f.torque_nm)


def clamp_rows(a):
    for c in a.clamps:
        yield (c.side,a.cfg.preload,c.retained,c.pull,c.threshold,c.bolt_force,c.compression,c.pressure,
               1000*c.gap,c.state)


def mode_rows(sp):
    for i,hz in enumerate(sp.hz[:8]):
        yield (i+1,hz,hz*60,sp.refinement[i]*100 if i<4 else "—")


def formatted(rows):
    for row in rows:
        yield tuple(f"{x:.7g}" if not isinstance(x,str) else x for x in row)


def limited_text(sp):
    i = sp.limited_peak
    end = min(sp.speed_limit, sp.rpm[-1])
    return (f"在 0 至 {end:g} r/min 内，样本最大振幅为 {1000*max(sp.amplitudes[:,i]):.6g} μm，"
            f"出现在 {sp.rpm[i]:.7g} r/min。此范围仅按扫描终点和轴承限速截取，未校核运行安全。")


def summary(a):
    sp = a.spectrum
    text = (f"Ø{a.diameter:g} mm，组合 {a.case}。"
            + "".join(f"轮毂 {i} {f.state}接触，最大压力 {f.p_max:.6g} MPa。" for i,f in enumerate(a.fits,1))
            + "".join(f"{c.side} 端{c.state}，剩余夹紧力 {c.compression:.6g} N。" for c in a.clamps))
    if sp:
        amps = sp.amplitudes
        text += (f"第一阶 {sp.hz[0]:.6g} Hz，工作点 {sp.rpm[sp.current]:g} r/min 的轮毂最大振幅 "
                 f"{1000*max(amps[:,sp.current]):.6g} μm。扫频样本峰值 {1000*max(amps[:,sp.peak]):.6g} μm，"
                 f"位于 {sp.rpm[sp.peak]:.7g} r/min。")
        if sp.rpm[-1] > sp.speed_limit:
            text += limited_text(sp)
    return text+"".join(a.issues())


def question(a, text):
    t = compact_query(text).strip("。?!")
    preload = ("预紧力够吗","会不会分离","预紧力分析","剩余夹紧力")
    contact = ("接触压力","接触分析","轮毂接触压力","接触压力是多少")
    modes = ("模态分析","一阶频率","一阶频率是多少","固有频率")
    vibration = ("振动分析","哪里会共振","工作点振幅","限速内最大振幅")
    if t not in (*preload, *contact, *modes, *vibration, "装配动力学"):
        return None
    if a is None:
        return "请先在「接触与振动」里计算当前组合，或在命令行加 --dynamics 并确认输入。"
    start = f"Ø{a.diameter:g} mm，组合 {a.case}。"
    if t in preload:
        return start+"".join(f"{c.side} 端分离载荷 {c.pull:g} N，临界值 {c.threshold:.7g} N，"
                             f"剩余夹紧力 {c.compression:.7g} N，{c.state}。" for c in a.clamps)+"未校核紧固件强度。"
    if t in contact:
        return start+"".join(f"轮毂 {i} 为{f.state}，受压圆弧 {f.arc:.6g}°，"
                             f"压力 {f.p_min:.6g} 至 {f.p_max:.6g} MPa。"
                             for i,f in enumerate(a.fits,1))+"局部承压强度需另核。"
    sp = a.spectrum
    if not sp:
        return summary(a)
    if t in modes:
        return (start+"前四阶横向频率为 "+"、".join(f"{v:.6g}" for v in sp.hz[:4])+" Hz。"
                f"相邻网格最大变化 {100*max(sp.refinement):.4g}%。频率相同的振型可能对应不同弯曲方向。")
    if t in vibration:
        amps = sp.amplitudes*1000
        return (start+f"工作点 {sp.rpm[sp.current]:g} r/min 两轮毂振幅分别为 "
                f"{amps[0,sp.current]:.6g} 和 {amps[1,sp.current]:.6g} μm。"
                f"全扫频样本峰值 {max(amps[:,sp.peak]):.6g} μm，位于 {sp.rpm[sp.peak]:.7g} r/min。"
                +limited_text(sp)+"峰值可能在扫描边界，不能直接判为共振。"+"".join(a.issues()))
    return summary(a)


def package(study,row,a):
    if row.diameter != a.diameter or row != study.select(a.diameter):
        raise ValueError("当前轴径与动力学结果不一致。")
    files = {"input.json":encode(study.plan.spec,study.settings,a.diameter,a.case),
             "motion.json":parameters(a.cfg)}
    html = ['<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
            '<title>轴系接触与振动</title><style>body{font:16px/1.7 system-ui;color:#153640;margin:auto;'
            'padding:2%;max-width:1100px}h2{color:#09675c}.scroll{overflow:auto}table{border-collapse:collapse;'
            'width:100%}th,td{border:1px solid #bdcfcf;padding:6px}th{background:#e6f5ef}'
            '@media print{table{font-size:10px}.scroll{overflow:visible}}</style><h1>轴系接触与振动</h1>',
            f"<p>{summary(a)}</p><p>{NOTE}{NOTICE}</p>"]
    def table(name,title,head,rows):
        rows = list(rows)
        files[name+".csv"] = _csv(head,rows)
        html.extend([f"<h2>{title}</h2>",_table(head,formatted(rows))])
    table("contacts","轮毂圆柱面",CONTACT,contact_rows(a))
    table("clamps","轴向夹紧",CLAMP,clamp_rows(a))
    files["pressure.csv"] = _csv(("轴表面角度 °","轮毂 1 MPa","轮毂 2 MPa"),
        ((i,*(f.pressure(radians(i),a.cfg) for f in a.fits)) for i in range(361)))
    sp = a.spectrum
    if sp:
        table("frequencies","前八阶横向模态",MODES,mode_rows(sp))
        html.append(f"<p>最大低阶相对残差 {sp.residual:.3g}，轴承目录限速 {sp.speed_limit:g} r/min。"
                    "扫频为同步不平衡线性响应，不能将交点直接作为运行转速。振型坐标仅表示相对形状。</p>")
        amps = sp.amplitudes
        files["sweep.csv"] = _csv(("r/min","Hz","轮毂1 μm","轮毂2 μm","界面1相对 μm","界面2相对 μm"),
            ((v,v/60,*(1000*amps[:,i]),*(1000*sp.relative[:,i])) for i,v in enumerate(sp.rpm)))
        def shapes():
            for j,v in enumerate(sp.modes.T):
                for i,x in enumerate(sp.system.x):
                    yield j+1,"轴",x,v[4*i],v[4*i+2]
                for i,node in enumerate(sp.system.stations):
                    yield j+1,f"轮毂{i+1}",sp.system.x[node],v[-4+2*i],v[-3+2*i]
        files["modes.csv"] = _csv(("阶次","部件","X mm","Y 质量归一化","Z 质量归一化"),shapes())
    html.append("<h2>输入假设</h2>"+_table(("参数","输入"),((label,getattr(a.cfg,k)) for k,_,_,label in LIMITS)))
    html.append("<p>复算时同时使用 input.json 与 motion.json。两份文件分别记录轴系和动力学参数。</p></html>")
    files["motion.html"] = "".join(html).encode("utf8")
    buf = BytesIO()
    with ZipFile(buf,"w") as z:
        for name,data in files.items():
            info = ZipInfo(name)
            info.create_system = 0
            z.writestr(info,data)
    return buf.getvalue()
