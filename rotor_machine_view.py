"""三维装配瞬态历程浏览。"""
from dataclasses import asdict
from importlib.util import find_spec

import plotly.graph_objects as go
import streamlit as st

from rotor_cycle import Schedule, PARAMS, NOTE, read_cycle
from rotor_cycle_report import HISTORY, JOINT, history, joints, pretty, package, heat_text, metal_text, friction_text
from rotor_cycle_report import CHECK, CHECK_NOTE, compare, comparisons, yielded
from rotor_advanced_view import settings
from rotor_dynamic_view import _inputs, _chart
from shaft_request import number
from shaft_view import _table, clear_answer, display


def clear():
    clear_answer()
    for k in ("rt_machine","rt_archive","mc_time"):
        st.session_state.pop(k,None)


def values(c):
    return {k:(v if k in ("level","steps") else display(v)) for k,v in asdict(c).items()}


def load_cycle():
    clear()
    s = st.session_state
    s.pop("mc_error",None)
    try:
        s.mc_saved = values(read_cycle(s.mc_file.getvalue()) if s.mc_file else Schedule())
    except ValueError as exc:
        s.mc_error = str(exc)
        return
    for k,v in s.mc_saved.items():
        s["mc_"+k] = v


def inputs():
    s = st.session_state
    f = st.file_uploader("载入整机参数 cycle.json",type=("json",),key="mc_file",on_change=load_cycle)
    if f is not None and s.get("mc_error"):
        raise ValueError(s.mc_error+"请移除或更换文件。")
    saved = s.setdefault("mc_saved",values(Schedule()))
    for k,v in saved.items():
        s.setdefault("mc_"+k,v)
    with st.expander("时间、摩擦与弹塑性参数",expanded=True):
        cols = st.columns(2)
        for i,(k,lo,hi,label) in enumerate(PARAMS):
            saved[k] = cols[i%2].text_input(label,key="mc_"+k,max_chars=35,on_change=clear,help=f"{lo:g} 至 {hi:g}")
        saved["level"] = cols[0].selectbox("整机网格等级",(2,4),key="mc_level",on_change=clear)
        saved["steps"] = cols[1].number_input("加载步数",min_value=2,max_value=80,step=1,key="mc_steps",on_change=clear)
        st.caption("默认前半段逐步加载，随后保载。卸载期间关闭外部热源，卸载时间为 0 时保持加载终态。"
                   "倍率只放大选中组合的径向力和扭矩，不修改原轴系选型。网格 4 的计算可能需要数分钟。")
    return Schedule(**{k:v if k in ("level","steps") else number(v) for k,v in saved.items()})


def scene(run,f):
    import numpy as np
    m = run.model
    label = st.radio("场量",("温度 °C","等效应力 MPa","累积塑性应变 %","界面压力 MPa"),horizontal=True,key="mc_field")
    inner = st.checkbox("剖开外圈查看配合面",value=True,key="mc_cut")
    from dataclasses import replace
    g = m.grid
    mask = np.ones(len(g.cells),dtype=bool)
    if inner:
        centers = g.xyz[g.cells,1:].mean(axis=1)
        mask = (m.regions==0)|(centers[:,0]<0)|(centers[:,1]<0)
    owner,faces = zip(*replace(g,cells=g.cells[mask]).triangles())
    points = g.xyz
    mode = "vertex"
    if label=="温度 °C":
        val = f.temp
    elif label=="界面压力 MPa":
        val = np.zeros(len(points))
        for j in m.joints:
            val[j.inner] = val[j.outer] = f.traction[j.block,0]
    else:
        mode = "cell"
        val = (f.vm if label=="等效应力 MPa" else 100*f.alpha)[mask][list(owner)]
    x,y,z = points.T
    i,j,k = np.asarray(faces).T
    fig = go.Figure(go.Mesh3d(x=x,y=y,z=z,i=i,j=j,k=k,intensity=val,intensitymode=mode,
                        colorscale="Turbo",flatshading=True,lighting=dict(ambient=.8,diffuse=.45,specular=.03),
                        colorbar=dict(title=label,thickness=12),cmin=0 if label!="温度 °C" else None,
                        cmax=max(1e-9,float(max(val))) if label!="温度 °C" else None))
    fig.update_layout(scene=dict(aspectmode="data",camera_eye=dict(x=.92,y=2,z=1.25),
                                 xaxis_title="X mm",yaxis_title="Y mm",zaxis_title="Z mm"),
                      uirevision="machine")
    _chart(fig,"mc_3d")
    st.caption("几何按未变形尺寸显示。单元应力与塑性应变取八个积分点最大值。压力仅定义在配合节点。")


def checks(run,lock):
    st.markdown("#### 时间步与网格对照")
    st.caption("每项都从初装独立复算。时间步减半保留原加载与卸载时刻，网格对照只切换等级。"
               "网格 4 可能需要数分钟。原时间滑块和三维场保持不变。")
    choices = (("time","时间步减半"),("mesh","对照网格 4" if run.cycle.level==2 else "对照网格 2"))
    for col,(kind,title) in zip(st.columns(2),choices,strict=True):
        if col.button(title,key="mc_check_"+kind,disabled=kind in run.checks):
            status = st.empty()
            try:
                with lock:
                    compare(run,kind,progress=status.info)
                st.session_state.pop("rt_archive",None)
                clear_answer()
            except (ValueError,ArithmeticError) as exc:
                st.error(f"{title}未完成，保留原计算结果。{exc}")
            finally:
                status.empty()
    if run.checks:
        for _,check in comparisons(run):
            if check.changed_yield:
                st.warning(check.message)
            else:
                st.write(check.message)
            _table(CHECK,pretty(check.rows))
        st.caption(CHECK_NOTE+" ZIP 已包含 checks.csv 与对照历程。可追问「整机精度」。")


def results(run,lock):
    s = st.session_state
    peak = max(range(len(run.frames)),key=lambda i:run.frames[i].vm.max())
    f = run.frames[st.select_slider("时间步",options=list(range(len(run.frames))),value=peak,key="mc_time",
                                 format_func=lambda i:f"{run.frames[i].time:.6g} s · {run.frames[i].phase}")]
    st.caption(f"下方三项只显示选中时刻。全程应力峰值出现在 {run.frames[peak].time:.6g} s。")
    left,mid,right = st.columns(3)
    left.metric("最高温度",f"{f.temp.max():.5g} °C")
    mid.metric("等效应力峰值",f"{f.vm.max():.5g} MPa")
    right.metric("最大累积塑性应变",f"{100*f.alpha.max():.5g}%")
    if yielded(run.frames[-1]):
        st.warning(metal_text(run))
    field,contact,curve = st.tabs(("整机三维场","四处摩擦界面","温度与塑性历程"))
    with field:
        scene(run,f)
        st.write(f"载荷倍率 {f.factor:g}，A、B 支承合力分别为 "
                 f"{sum(f.reactions[0]**2)**.5:.5g} N 和 {sum(f.reactions[1]**2)**.5:.5g} N。")
    with contact:
        _table(JOINT,pretty(joints(run,f)))
        st.write(friction_text(run))
        st.caption("滑移点只统计仍有压力的点。传矩保留方向，平键按等效扭簧分担。")
    with curve:
        st.write(heat_text(run))
        fig = go.Figure()
        times = [x.time for x in run.frames]
        fig.add_scatter(x=times,y=[x.temp.max() for x in run.frames],name="最高温度",line_color="#b05c20")
        fig.add_scatter(x=times,y=[100*x.alpha.max() for x in run.frames],name="累积塑性应变",
                        yaxis="y2",line_color="#087c70")
        fig.update_layout(xaxis_title="时间 s",yaxis_title="最高温度 °C",
                          yaxis2=dict(title="累积塑性应变 %",overlaying="y",side="right",rangemode="tozero"))
        if run.cycle.cooling:
            fig.add_vline(x=run.cycle.duration,line_dash="dash")
        _chart(fig,"mc_history")
        _table(HISTORY,pretty(history(run)))
    checks(run,lock)
    if "rt_archive" not in s:
        s.rt_archive = package(run)
    st.download_button("下载整机瞬态 ZIP",s.rt_archive,"machine.zip","application/zip",on_click="ignore")
    st.caption("可追问「哪里滑移」「有没有屈服」「瞬态温度」。ZIP 含四份输入、逐步记录、峰值应力与末步 VTK。")


def panel(study,row,case,lock):
    st.subheader(f"组合 {case} · 整机摩擦、瞬态热力与弹塑性")
    st.caption(NOTE)
    if row.failures:
        st.warning("请先选择通过原联算的轴径。")
        return
    if find_spec("scipy") is None:
        st.info("请安装仿真依赖，并重启网页。")
        st.code(r".\.venv\Scripts\python.exe -m pip install -r requirements-simulation.txt")
        return
    motion = _inputs()
    cfg = settings(machine=True)
    cycle = inputs()
    s = st.session_state
    st.write(f"Ø{row.diameter:g} mm · 过盈 {motion.fit_um:g} μm · 摩擦系数 {motion.friction:g} · "
             f"外圆发热 {cfg.watts1:g} / {cfg.watts2:g} W · 初始屈服 {study.plan.spec.yield_mpa:g} MPa")
    run = s.get("rt_machine")
    if run and (run.study,run.diameter,run.case,run.motion,run.thermal,run.cycle)!=(study,row.diameter,case,motion,cfg,cycle):
        clear()
        run = None
    if st.button("计算整机瞬态",key="mc_run",type="primary"):
        from rotor_machine import solve
        clear()
        status = st.empty()
        try:
            with lock:
                run = solve(study,row,case,motion,cfg,cycle,progress=status.info)
                s.rt_machine = run
        finally:
            status.empty()
    if run:
        results(run,lock)
