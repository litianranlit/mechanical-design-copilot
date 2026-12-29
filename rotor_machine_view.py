"""三维装配瞬态历程浏览。"""
from dataclasses import asdict
from importlib.util import find_spec

import plotly.graph_objects as go
import streamlit as st

from rotor_cycle import Schedule, AdaptOptions, PARAMS, NOTE, read_cycle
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
    return {k:(v if k in ("level","steps","order") else display(v)) for k,v in asdict(c).items()}


def change_order():
    clear()
    if st.session_state.mc_order==2:
        st.session_state.mc_level = 2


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
        saved["order"] = st.selectbox("整机单元类型",(1,2),key="mc_order",on_change=change_order,
                                    format_func=lambda i:"一次 · 8 节点六面体" if i==1 else "二次 · 27 节点圆柱曲面")
        if saved["order"]==2:
            st.caption("二次计算从等级 2 开始。圆弧用有理二次插值，截面按面积分配载荷。"
                       "启用局部应力集中分析，每轮可能需要数分钟。")
        cols = st.columns(2)
        for i,(k,lo,hi,label) in enumerate(PARAMS):
            saved[k] = cols[i%2].text_input(label,key="mc_"+k,max_chars=35,on_change=clear,help=f"{lo:g} 至 {hi:g}")
        saved["level"] = cols[0].selectbox("整机网格等级",(2,4),key="mc_level",on_change=clear,
                                           disabled=saved["order"]==2)
        saved["steps"] = cols[1].number_input("加载步数",min_value=2,max_value=80,step=1,key="mc_steps",on_change=clear)
        st.caption("默认前半段逐步加载，随后保载。卸载期间关闭外部热源，卸载时间为 0 时保持加载终态。"
                   "倍率只放大选中组合的径向力和扭矩，不修改原轴系选型。网格 4 的计算可能需要数分钟。")
    return Schedule(**{k:v if k in ("level","steps","order") else number(v) for k,v in saved.items()})


def scene(run,f):
    import numpy as np
    m = run.model
    label = st.radio("场量",("温度 °C","等效应力 MPa","累积塑性应变 %","界面压力 MPa"),horizontal=True,key="mc_field")
    inner = st.checkbox("剖开外圈查看配合面",value=True,key="mc_cut")
    from dataclasses import replace
    g = m.grid
    if run.order==2:
        from rotor_quadratic import linearized
        g = linearized(g)
    mask = np.ones(len(g.cells),dtype=bool)
    if inner:
        centers = g.xyz[g.cells,1:].mean(axis=1)
        parts = np.repeat(m.regions,8) if run.order==2 else m.regions
        mask = (parts==0)|(centers[:,0]<0)|(centers[:,1]<0)
    visible = replace(g,cells=g.cells[mask])
    owner,faces = zip(*visible.triangles())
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
        field = f.vm if label=="等效应力 MPa" else 100*f.alpha
        val = (np.repeat(field,8) if run.order==2 else field)[mask][list(owner)]
    x,y,z = points.T
    i,j,k = np.asarray(faces).T
    fig = go.Figure(go.Mesh3d(x=x,y=y,z=z,i=i,j=j,k=k,intensity=val,intensitymode=mode,
                        colorscale="Turbo",flatshading=True,lighting=dict(ambient=.8,diffuse=.45,specular=.03),
                        colorbar=dict(title=label,thickness=12),cmin=0 if label!="温度 °C" else None,
                        cmax=max(1e-9,float(max(val))) if label!="温度 °C" else None))
    if st.checkbox("显示六面体网格边线",key="mc_edges"):
        edges = set()
        for _,face in visible.surface():
            for a,b in zip(face,face[1:]+face[:1]):
                edges.add((min(a,b),max(a,b)))
        lines = np.full((len(edges),3,3),np.nan)
        lines[:,:2] = points[np.asarray(sorted(edges))]
        ex,ey,ez = lines.reshape(-1,3).T
        fig.add_scatter3d(x=ex,y=ey,z=ez,mode="lines",line=dict(width=1,color="#153740"),
                          opacity=.5,hoverinfo="skip",showlegend=False)
    if label=="累积塑性应变 %" and f is run.frames[-1] and yielded(f):
        from rotor_adaptive import measure
        hot = measure(run)
        hx,hy,hz = hot.location
        fig.add_scatter3d(x=[hx],y=[hy],z=[hz],mode="markers",marker=dict(color="#131929",size=5),
                          name="峰值积分点",showlegend=False)
        st.caption(f"峰值积分点位于{hot.part}，X、Y、Z 分别为 {hx:.5g}、{hy:.5g}、{hz:.5g} mm。")
    fig.update_layout(scene=dict(aspectmode="data",camera_eye=dict(x=.92,y=2,z=1.25),
                                 xaxis_title="X mm",yaxis_title="Y mm",zaxis_title="Z mm"),
                      uirevision="machine")
    _chart(fig,"mc_3d")
    if run.order==2:
        st.caption("每个曲面单元使用 27 个积分点。预览和 VTK 将每个二次单元分成八块显示，"
                   "应力和塑性应变取父单元峰值，温度和接触压力显示节点值。")
    else:
        st.caption("几何按未变形尺寸显示。单元应力与塑性应变取八个积分点最大值。压力仅定义在配合节点。")


def checks(run,lock):
    st.markdown("#### 时间步与网格对照")
    mesh = "对照网格 4" if run.cycle.level==2 else "对照网格 2"
    if run.order==2:
        mesh = "周向对照 8 / 12 / 16 段"
        st.caption("保持轴向分段和径向环带，分别求解 12、16 段二次圆弧与相连方芯，可能需要数分钟。"
                   "此项以基准网格为起点，独立于上方自适应加密。")
    else:
        st.caption("每项都从初装独立复算。时间步减半保留原加载与卸载时刻，网格对照只切换等级。"
                   "网格 4 可能需要数分钟。原时间滑块和三维场保持不变。")
    choices = (("time","时间步减半"),("mesh",mesh))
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
            if check.angles:
                from rotor_hotspots import ANGLE_HEAD
                _table(ANGLE_HEAD,pretty(check.angles))
                st.caption("各档变化相对前一档。下表比较起始和最后完成的周向网格。")
            _table(CHECK,pretty(check.rows))
        st.caption(CHECK_NOTE+" ZIP 已包含 checks.csv 与对照历程。可追问「整机精度」。")


def adaptive_panel(run,lock):
    from rotor_adaptive import HEAD,WINDOW,DIRECTIONS,adapt,check_directions
    s = st.session_state
    with st.expander("自适应加密与收敛分析",expanded=True):
        st.caption("按塑性分布选择轴向区间和径向环带。没有塑性时跟踪应力集中区。"
                   "每轮从初装重新求解，连续两轮达标后提前停止。")
        left,right = st.columns(2)
        rounds = left.number_input("最多加密轮数",min_value=1,max_value=5,value=3,key="mc_adapt_rounds")
        tol = right.number_input("相邻轮变化阈值 %",min_value=.1,max_value=20.,value=5.,step=.5,key="mc_adapt_tol")
        cross = st.checkbox("追加周向复核（建议用于塑性算例，可能需要数分钟）",key="mc_adapt_angle")
        levels = (12,16) if run.order==2 else (24,32)
        sectors = st.selectbox("周向复核上限",levels,key="mc_adapt_sectors",
                               help="按当前阶次逐档细化，达到规模预算后保留已完成的结果。") if cross else 24
        options = AdaptOptions(rounds,tol,cross,sectors)
        if st.button("运行自适应加密",key="mc_adapt"):
            status = st.empty()
            try:
                with lock:
                    adapt(run,options,progress=status.info)
                s.pop("rt_archive",None)
                clear_answer()
            finally:
                status.empty()
        report = run.adaptive
        if not report:
            return run
        if options!=report.options:
            st.info("复核设置已改变。当前图表与下载仍为上次结果，请重新运行以更新。")
        st.write(report.summary())
        if not report.stable or (report.options.cross and not report.cross_ok):
            st.warning("请检查各轮变化和停止原因，当前结果不宜用于定型。")
        data = list(report.rows())
        fig = go.Figure()
        x = [f"第 {i} 轮" if isinstance(i,int) else i for i,*_ in data]
        if any(row[3] for row in data):
            fig.add_scatter(x=x,y=[v[3] for v in data],mode="lines+markers",name="峰值应变 %",line_color="#b05222")
            fig.add_scatter(x=x,y=[v[5] for v in data],mode="lines+markers",name="应变体积积分 mm³",
                            yaxis="y2",line_color="#087c70")
            fig.update_layout(yaxis_title="峰值应变 %",yaxis2=dict(title="积分 mm³",overlaying="y",side="right"))
        else:
            fig.add_scatter(x=x,y=[v[8] for v in data],mode="lines+markers",name="应力峰值 MPa")
            fig.update_layout(yaxis_title="等效应力峰值 MPa")
        _chart(fig,"mc_convergence")
        _table(HEAD,pretty(data))
        if report.readings[0].window:
            st.caption("以下按基准峰值单元的轴向范围对同一零件取体积平均，所有轮次的空间范围相同。")
            _table(WINDOW,pretty(report.window_rows()))
            if report.final and not report.directions:
                st.caption("分方向复核将末轮的轴向和径向加密拆开，各自独立复算一次，可能需要数分钟。")
                if st.button("分方向复核",key="mc_directions",disabled=options!=report.options):
                    status = st.empty()
                    try:
                        with lock:
                            report = check_directions(run,progress=status.info)
                        s.pop("rt_archive",None)
                        clear_answer()
                    except (ValueError,ArithmeticError) as exc:
                        st.error(f"分方向复核未完成，保留上一次加密结果。{exc}")
                    finally:
                        status.empty()
            if report.directions:
                st.write(report.direction_note())
                _table(DIRECTIONS,pretty(report.direction_rows()))
                st.caption("下载包包含 directions.csv，可追问「哪个方向更敏感」。")
        st.caption("变化按前一轮为基数，分母为零时留空。体积积分用无量纲应变逐积分点累加。"
                   "ZIP 增加 convergence.csv 和 adaptive.json，可追问「塑性收敛了吗」。")
        if report.final:
            st.caption("加密末轮场文件为 adaptive-last.vtk。原时间步与网格对照均以基准计算为准。")
            choices = {"基准":run,"加密末轮":report.final}
            if report.angular_run:
                choices["周向复核"] = report.angular_run
            chosen = st.radio("查看计算结果",tuple(choices),horizontal=True,key="mc_result",on_change=clear_answer)
            return choices[chosen]
        return run


def concentration(run,f):
    from rotor_hotspots import HEAD,critical,explain
    st.write(explain(run))
    st.caption(f"下图为当前时刻 {f.time:.6g} s。各截面取轴上高斯点最大等效应力。")
    fig = go.Figure()
    x = [v.x for v in f.sections]
    for key,name,color in (("peak","局部峰值","#b05222"),("nominal","截面名义值","#087c70")):
        fig.add_scatter(x=x,y=[getattr(v,key) for v in f.sections],mode="lines+markers",
                        marker_size=4,line_color=color,name=name)
    spec = run.study.plan.spec
    for center in (spec.x1,spec.x2):
        fig.add_vrect(x0=center-spec.hub_width/2,x1=center+spec.hub_width/2,
                      fillcolor="#769cad",opacity=.12,line_width=0)
    fig.update_layout(xaxis_title="轴向 X mm",yaxis_title="等效应力 MPa")
    _chart(fig,"mc_local")
    st.caption("阴影为轮毂配合段。表中按各区域加载期间的最大应力排序，零外载算例取全历程。"
               "外载倍率为零或名义值接近零时，比值留空。")
    _table(HEAD,pretty((time,scale,*cut) for time,scale,cut in critical(run)))
    st.caption("可追问「应力集中在哪」「周向收敛了吗」。下载包包含截面曲线、热点表和有理曲面节点权重。")


def results(base,lock):
    s = st.session_state
    run = adaptive_panel(base,lock)
    peak = max(range(len(run.frames)),key=lambda i:run.frames[i].vm.max())
    f = run.frames[st.select_slider("时间步",options=list(range(len(run.frames))),value=peak,key="mc_time",
                                 format_func=lambda i:f"{run.frames[i].time:.6g} s · {run.frames[i].phase}")]
    st.caption(f"当前网格 {len(run.model.grid.cells)} 个单元。下方三项只显示选中时刻。"
               f"全程应力峰值出现在 {run.frames[peak].time:.6g} s。")
    left,mid,right = st.columns(3)
    left.metric("最高温度",f"{f.temp.max():.5g} °C")
    mid.metric("等效应力峰值",f"{f.vm.max():.5g} MPa")
    right.metric("最大累积塑性应变",f"{100*f.alpha.max():.5g}%")
    if yielded(run.frames[-1]):
        st.warning(metal_text(run))
    names = ["整机三维场","四处摩擦界面","温度与塑性历程"]
    if run.order==2:
        names.append("局部应力集中")
    field,contact,curve,*local = st.tabs(names)
    if local:
        with local[0]:
            concentration(run,f)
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
    checks(base,lock)
    if "rt_archive" not in s:
        s.rt_archive = package(base)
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
