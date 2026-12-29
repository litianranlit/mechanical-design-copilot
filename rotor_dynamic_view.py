"""轴系接触、端面夹紧及动力学交互页面。"""
from dataclasses import asdict
from importlib.util import find_spec
from math import radians

import plotly.graph_objects as go
import streamlit as st

from rotor_contact import Setup, LIMITS, NOTE
from rotor_motion import (CONTACT, CLAMP, MODES, formatted, package, parameters, limited_text,
                          contact_rows, clamp_rows, mode_rows, read_setup)
from shaft_request import number
from shaft_view import _table, display, clear_answer


def invalidate():
    clear_answer()
    for key in ("rt_machine","rt_archive","mc_time"):
        st.session_state.pop(key,None)
    st.session_state.pop("rt_advanced",None)
    st.session_state.pop("rt_motion",None)
    st.session_state.pop("rt_motion_error",None)


def _load():
    state = st.session_state
    invalidate()
    file = state.get("mo_file")
    if file:
        try:
            cfg = read_setup(file.getvalue())
        except ValueError as exc:
            state.rt_motion_error = str(exc)
            return
    else:
        cfg = Setup()
    state.rt_motion_input = {k:display(v) for k,v in asdict(cfg).items()}
    for key,value in state.rt_motion_input.items():
        state["mo_"+key] = value


def _inputs():
    state = st.session_state
    upload = st.file_uploader("载入动力学参数 motion.json",type=("json",),key="mo_file",on_change=_load)
    if upload is not None and state.get("rt_motion_error"):
        raise ValueError(state.rt_motion_error+"请移除或更换文件后再计算。")
    saved = state.setdefault("rt_motion_input",{k:display(v) for k,v in asdict(Setup()).items()})
    with st.expander("调整配合、预紧和激振参数"):
        for title,group in (("两处轮毂共用的配合",LIMITS[:3]),("两端轴向夹紧",LIMITS[3:9]),
                            ("附加质量与同步不平衡",LIMITS[9:])):
            st.markdown("**"+title+"**")
            cols = st.columns(2)
            for j,(key,_,_,label) in enumerate(group):
                state.setdefault("mo_"+key,saved[key])
                saved[key] = cols[j%2].text_input(label,key="mo_"+key,max_chars=35,on_change=invalidate)
        st.caption("附加质量不含程序由体积计算的轮毂与平键。附加质量、不平衡、阻尼和夹紧参数均为教学假设，须自行核实。")
    return Setup(**{k:number(v) for k,v in saved.items()})


def _chart(fig, key):
    fig.update_layout(height=390, margin=dict(t=32,b=28,l=12,r=15),
                      legend=dict(orientation="h",y=1.02,yanchor="bottom",x=0))
    st.plotly_chart(fig,key=key,config={"displaylogo":False})


def _mode(sp):
    i = st.selectbox("查看振型",range(8),key="mo_mode",format_func=lambda j:f"第 {j+1} 阶 · {sp.hz[j]:.4f} Hz")
    v = sp.modes[:,i]
    x = sp.system.x
    scale = max(abs(v[:-4:2]).max(),abs(v[-4:]).max())
    fig = go.Figure()
    for j,(axis,color) in enumerate((("Y","#006f65"),("Z","#c25c26"))):
        fig.add_scatter(x=x,y=v[2*j:-4:4]/scale,name="轴 "+axis,line_color=color,mode="lines+markers")
        fig.add_scatter(x=x[list(sp.system.stations)],y=v[-4+j::2]/scale,name="轮毂 "+axis,mode="markers",
                        marker=dict(size=12,symbol="diamond-open",color=color))
    fig.update_layout(xaxis_title="轴向 X（mm）",yaxis_title="相对振型",hovermode="x unified")
    _chart(fig,"mo_shape")
    st.caption("以最大平移分量归一化。振型不表示实际振幅。对称支承可能出现重频，对应振型的方向和正负可以改变。")


def _vibration(sp):
    amps = sp.amplitudes*1000
    first,second = st.columns(2)
    first.metric(f"工作点 {sp.rpm[sp.current]:g} r/min", f"{max(amps[:,sp.current]):.5g} μm")
    second.metric(f"扫频样本峰值 · {sp.rpm[sp.peak]:.6g} r/min",f"{max(amps[:,sp.peak]):.6g} μm")
    if sp.speed_limit < sp.rpm[-1]:
        st.write(limited_text(sp))
    fig = go.Figure()
    for i,color in enumerate(("#006f65","#c25c26")):
        fig.add_scatter(x=sp.rpm,y=amps[i],name=f"轮毂 {i+1}",line_color=color,mode="lines")
    fig.add_vline(x=sp.rpm[sp.current],line_dash="dot",line_color="#16716f")
    if sp.speed_limit < sp.rpm[-1]:
        fig.add_vrect(x0=sp.speed_limit,x1=sp.rpm[-1],fillcolor="#d87c46",opacity=.13,line_width=0)
    fig.update_layout(xaxis_title="转速（r/min）",yaxis_title="轨迹长半轴（μm）",hovermode="x unified")
    _chart(fig,"mo_curve")
    st.caption("虚线标记工作点，橙色底纹为超过轴承目录限速的区间。激励为同步旋转不平衡，保持静态接触切线不变。")
    import numpy as np
    point = st.radio("轮毂轨迹",("工作点","扫频峰值"),key="mo_where",horizontal=True)
    fig = go.Figure()
    phase = np.exp(1j*np.linspace(0,2*np.pi,181))
    for i,orbit in enumerate(sp.orbit):
        y,z = (1000*orbit[:,sp.current if point=="工作点" else sp.peak,None]*phase).real
        fig.add_scatter(x=y,y=z,name=f"轮毂 {i+1}",mode="lines")
    fig.update_layout(xaxis_title="Y（μm）",yaxis_title="Z（μm）",yaxis_scaleanchor="x")
    _chart(fig,"mo_orbit")


def panel(study,row,case,lock):
    st.subheader(f"组合 {case} · 接触、预紧与振动")
    st.caption(NOTE)
    if row.failures:
        st.warning("只对已有装配清单的入围项计算。请先查看未入围原因。")
        return
    if find_spec("numpy") is None:
        st.info("请安装网页依赖中的 NumPy。")
        return
    state = st.session_state
    cfg = _inputs()
    st.write(f"直径过盈 {cfg.fit_um:g} μm，初装预紧 {cfg.preload:g} N/端，工作转速 "
             f"{study.settings.duty.rpm:g} r/min，阻尼比 {cfg.damping:.2%}。")
    a = state.get("rt_motion")
    if a and (a.diameter,a.case,a.cfg) != (row.diameter,case,cfg):
        invalidate()
        a = None
    if st.button("计算接触与振动",type="primary",key="mo_run"):
        from rotor_dynamics import analyze
        invalidate()
        with st.spinner("平衡接触力并求解装配模态与频率响应…"),lock:
            a = analyze(study,row,case,cfg)
            state.rt_motion = a
    if a is None:
        return
    for issue in a.issues():
        st.warning(issue)
    face, preload, modes, sweep = st.tabs(["圆柱接触","预紧与分离","模态","振动响应"])
    with face:
        _table(CONTACT,formatted(contact_rows(a)))
        fig = go.Figure()
        for i,f in enumerate(a.fits,1):
            fig.add_scatter(x=list(range(361)),y=[f.pressure(radians(t),cfg) for t in range(361)],
                            name=f"轮毂 {i}",mode="lines")
        fig.update_layout(xaxis_title="轴表面角度（°） · +Y 朝 +Z", yaxis_title="压力（MPa）")
        _chart(fig,"mo_pressure")
        st.caption("仅压不拉的弹性圆柱面。摩擦上限是估算值，不抵扣静力页平键上的扭矩。")
    with preload:
        _table(CLAMP,formatted(clamp_rows(a)))
        for c in a.clamps:
            st.write(f"{c.side} 端串联 {c.faces} 个端面，等效承压面积 {c.area:.6g} mm²，"
                     f"夹紧件组刚度 {c.stiffness:.6g} N/mm。")
        st.caption("沉降减少有效预紧。达到分离临界值时，接触压力归零。紧固件为等效弹簧，未校核螺纹与强度。")
    if a.spectrum:
        sp = a.spectrum
        with modes:
            st.write(f"一阶频率 {sp.hz[0]:.6g} Hz，低阶最大相对残差 {sp.residual:.3g}。"
                     f"轴质量 {sp.system.shaft_kg:.5g} kg，两处集中质量 {sp.system.hub_kg[0]:.5g}、"
                     f"{sp.system.hub_kg[1]:.5g} kg。")
            _mode(sp)
            _table(MODES,formatted(mode_rows(sp)))
        with sweep:
            _vibration(sp)
    else:
        modes.warning(a.blocked)
        sweep.warning(a.blocked)
    st.download_button("下载接触与振动 ZIP",package(study,row,a),"motion.zip","application/zip",on_click="ignore")
    st.download_button("下载动力学参数",parameters(cfg),"motion.json","application/json",on_click="ignore")
    st.caption("可追问「预紧力够吗」「哪里会共振」「限速内最大振幅」。调整参数后需重新计算，本页不会更改联合初选结果。")
