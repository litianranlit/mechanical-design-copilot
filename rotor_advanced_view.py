"""轴系热接触、临界转速与自动迭代面板。"""
from dataclasses import asdict
from importlib.util import find_spec

import plotly.graph_objects as go
import streamlit as st

from rotor_advanced import (THERMAL, CROSS, TRACE, pretty, heat_rows, crossing_rows, trace_rows,
                            issues, review, package, spin_text, search_text)
from rotor_options import Options, INPUTS, GOALS, NOTE, read_options, save_options
from rotor_dynamic_view import _inputs, _chart
from shaft_view import display, _table, clear_answer
from shaft_request import number

COLORS = ["#007568","#db692d","#4f68b5","#915693"]


def reset():
    clear_answer()
    for key in ("rt_machine","rt_archive","mc_time"):
        st.session_state.pop(key,None)
    st.session_state.pop("rt_advanced",None)


def import_config():
    reset()
    s = st.session_state
    s.pop("ad_error",None)
    file = s.get("ad_file")
    try:
        cfg = read_options(file.getvalue()) if file is not None else Options()
    except ValueError as exc:
        s.ad_error = str(exc)
        return
    s.ad_saved = values(cfg)
    for k,v in s.ad_saved.items():
        s["ad_"+k] = v


def values(cfg):
    return {k:(v if k in ("level","rounds","goal") else display(v)) for k,v in asdict(cfg).items()}


def settings(*,machine=False):
    s = st.session_state
    file = st.file_uploader("载入进阶参数 advanced.json",type=("json",),key="ad_file",on_change=import_config)
    if file is not None and s.get("ad_error"):
        raise ValueError(s.ad_error+"请移除或更换文件。")
    saved = s.setdefault("ad_saved",values(Options()))
    for k,v in saved.items():
        s.setdefault("ad_"+k,v)
    with st.expander("热边界、材料与筛选条件"):
        cols = st.columns(2)
        for i,(k,lo,hi,label) in enumerate(INPUTS[:8] if machine else INPUTS):
            saved[k] = cols[i%2].text_input(label,key="ad_"+k,max_chars=35,on_change=reset,
                                           help=f"取值范围 {lo:g} 至 {hi:g}")
        if machine:
            st.caption("整机采用连续轴身，内圈外表面按等效热导散热。环境温度同时作为初温。"
                       "仅使用前八项热参数，整机网格在下方另选。")
        else:
            st.caption("两处局部轴段独立，端面恒温。请按试验或供应商资料填写。")
    if not machine:
        a,b,c = st.columns(3)
        saved["level"] = a.selectbox("接触网格等级",(2,4,6),key="ad_level",on_change=reset)
        saved["goal"] = b.selectbox("优化目标",GOALS,key="ad_goal",on_change=reset)
        saved["rounds"] = c.selectbox("最多迭代轮数",range(1,13),key="ad_rounds",on_change=reset)
    return Options(**{k:v if k in ("goal","level","rounds") else number(v) for k,v in saved.items()})


def local_plot(field,mode):
    import numpy as np
    p = field.pair
    g = p.grid
    ids = np.arange(len(g.cells))
    # 显示去掉 +Y、+Z 象限后的独立实体，保留剖面上的单元面。
    keep = (g.xyz[g.cells,1:].mean(axis=1)<=0).any(axis=1)
    from dataclasses import replace
    cut = replace(g,cells=g.cells[keep])
    owner,faces = zip(*cut.triangles())
    i,j,k = np.asarray(faces).T
    x,y,z = g.xyz.T
    temp = mode=="温度场"
    fig = go.Figure(go.Mesh3d(x=x+field.center,y=y,z=z,i=i,j=j,k=k,
        intensity=field.temperature if temp else field.stress[ids[keep][list(owner)]],
        intensitymode="vertex" if temp else "cell",colorscale="Turbo",flatshading=True,
        colorbar=dict(title="°C" if temp else "MPa",thickness=12),
        lighting=dict(ambient=.78,diffuse=.48,specular=.05),hoverinfo="x+y+z+text"))
    fig.update_layout(scene=dict(aspectmode="data",xaxis_title="X mm",yaxis_title="Y mm",zaxis_title="Z mm",
                                 xaxis_nticks=4,yaxis_nticks=5,zaxis_nticks=5,
                                 camera_eye=dict(x=1.65,y=1.7,z=1.25)))
    _chart(fig,"ad_3d")
    st.caption("为查看内部场量，图中隐去一个象限。网格采用完整圆周。显示未变形几何，单元中心应力不代表边缘峰值。")
    n = 4*g.level
    t = np.degrees(np.arctan2(p.normals[:n,1],p.normals[:n,0]))%360
    order = np.argsort(t)
    loads = field.pressure.reshape(-1,n)[:,order]
    surface = go.Figure(go.Heatmap(x=np.r_[t[order],360.],y=g.xyz[p.inside[::n],0]+field.center,
                      z=np.column_stack((loads,loads[:,0])),colorscale="Viridis",zmin=0,colorbar=dict(title="MPa",thickness=12),
                      hovertemplate="方位 %{x:.2f}°<br>X %{y:.3f} mm<br>接触压力 %{z:.5g} MPa<extra></extra>"))
    surface.update_layout(xaxis_title="周向角（°） · +Y 朝 +Z",yaxis_title="轴向 X（mm）",
                          xaxis_range=(0,360),xaxis_dtick=45,
                          yaxis_range=(field.center-p.width/2,field.center+p.width/2))
    _chart(surface,"ad_surface")


def campbell(spin):
    fig = go.Figure()
    for i,color in enumerate(COLORS):
        fig.add_scatter(x=spin.rpm,y=spin.hz[:,i],name=f"频率 {i+1}",mode="lines",line_color=color)
    fig.add_scatter(x=spin.rpm,y=spin.rpm/60,name="1× 同步",mode="lines",line=dict(color="#333",dash="dash"))
    roots = [c for c in spin.roots if c.rpm<=spin.rpm[-1]]
    if roots:
        fig.add_scatter(x=[c.rpm for c in roots],y=[c.rpm/60 for c in roots],text=[c.whirl for c in roots],
                        name="同步交点",mode="markers",marker=dict(size=10,color="#9f3216"))
    if spin.limit<spin.rpm[-1]:
        fig.add_vrect(x0=spin.limit,x1=spin.rpm[-1],fillcolor="#d87c46",opacity=.13,line_width=0)
    fig.add_vline(x=spin.current,line_dash="dot",line_color="#007568")
    fig.update_layout(xaxis_title="转速（r/min）",yaxis_title="涡动频率（Hz）",hovermode="x unified")
    _chart(fig,"ad_campbell")
    st.caption("按频率排序显示前四条曲线。点线为工作转速，橙色底纹表示超出轴承目录限速。"
               "表中列出前八个数学交点，包括图外的结果。此处加入轮毂倾转惯量，零转速频率与基础振动页存在差异。")
    if roots:
        with st.expander("放大首个同步交点附近的频率分裂"):
            first = roots[0].rpm
            left, right = .88*first,min(spin.rpm[-1],1.12*first)
            fig.update_layout(xaxis_range=(left,right),yaxis_range=(left/60,1.02*right/60))
            _chart(fig,"ad_detail")
    _table(CROSS,pretty(crossing_rows(spin)))


def use_winner(a):
    s = st.session_state
    if s.get("rt_advanced") is not a or not a.search or not a.search.best:
        return
    from rotor_view import _drop_view
    b = a.search.best
    _drop_view()
    s.rt_view = b.diameter
    s.rt_motion_input["fit_um"] = display(b.fit)
    s.mo_fit_um = display(b.fit)
    s.ax_feedback = f"已切换至 Ø{b.diameter:g} mm、直径过盈 {b.fit:g} μm。请重新计算确认。"


def results(a):
    for line in issues(a):
        st.warning(line)
    x,y,z = st.columns(3)
    x.metric("最高节点温度",f"{max(h.temperature.max() for h in a.fields):.3f} °C")
    y.metric("最高接触压力",f"{max(h.pressure.max() for h in a.fields):.4g} MPa")
    z.metric("最近同步交点",f"{a.spin.nearest.rpm:.7g} r/min" if a.spin else "暂停")
    heat,crit,optim = st.tabs(("三维热接触","坎贝尔图与临界转速","AI 迭代记录"))
    with heat:
        left,right = st.columns(2)
        i = left.radio("局部模型",("轮毂 1","轮毂 2"),horizontal=True,key="ad_part")
        mode = right.radio("查看场量",("温度场","等效应力"),horizontal=True,key="ad_field")
        local_plot(a.fields[0 if i=="轮毂 1" else 1],mode)
        _table(THERMAL,pretty(heat_rows(a)))
        st.caption("法向压力只压不拉。热导固定，不随开缝反馈。压强与开缝结果来自局部三维模型。")
    with crit:
        if a.spin:
            st.write(spin_text(a))
            campbell(a.spin)
        else:
            st.warning(a.blocked)
    with optim:
        if a.search:
            st.write(search_text(a.search))
            _table(TRACE,pretty(trace_rows(a.search)))
            if a.search.checks:
                st.markdown("**相邻接触网格复核**")
                _table(TRACE,pretty(trace_rows(a.search,checks=True)))
            if a.search.best:
                st.button("将推荐项带入当前设计",key="ad_apply",on_click=use_winner,args=(a,))
            st.caption("仅更改轴径与直径过盈。候选须通过原联算、各组合热接触、临界间隔及单元中心应力筛选。"
                       "未复核带键槽的整轴实体、疲劳温度修正及制造公差。")
        else:
            st.info("点击「自动迭代优化」，按所选预算逐轮验证。")
    st.download_button("下载热接触与优化 ZIP",package(a),"advanced.zip","application/zip",on_click="ignore")
    st.download_button("下载进阶参数",save_options(a.cfg),"advanced.json","application/json",on_click="ignore")
    st.caption("可追问「临界转速是多少」「热平衡」「自动优化结果」。导出包中的三维场对应原先查看的方案。")


def panel(study,row,case,lock):
    st.subheader(f"组合 {case} · 热接触与自动迭代")
    st.caption(NOTE)
    if row.failures:
        st.warning("请先选择已通过联合初选的轴径。")
        return
    if find_spec("scipy") is None:
        st.info("需安装可选仿真依赖。在项目目录执行以下命令，随后重启网页。")
        st.code(r".\.venv\Scripts\python.exe -m pip install -r requirements-simulation.txt")
        return
    s = st.session_state
    motion = _inputs()
    cfg = settings()
    a = s.get("rt_advanced")
    if a and (a.study,a.diameter,a.case,a.motion,a.cfg)!=(study,row.diameter,case,motion,cfg):
        reset()
        a = None
    st.write(f"当前 Ø{row.diameter:g} mm · 直径过盈 {motion.fit_um:g} μm · "
             f"发热 {cfg.watts1:g} / {cfg.watts2:g} W · 工作转速 {study.settings.duty.rpm:g} r/min")
    st.caption("高斯过程根据实算数据逐轮选点。启用本机 AI 时，第二轮让 Qwen 从三个候选中选一个，"
               "其余轮次由高斯过程选点。每轮复算所有载荷组合，耗时取决于网格和轮数。")
    left,right = st.columns(2)
    run = left.button("计算热接触与临界转速",type="primary",key="ad_run")
    search = right.button("自动迭代优化",key="ad_search")
    if run or search:
        reset()
        status = st.empty()
        try:
            with lock:
                a = review(study,row,case,motion,cfg,search=search,use_ai=s.get("ax_ai",False),progress=status.info)
                s.rt_advanced = a
        finally:
            status.empty()
    if a:
        results(a)
