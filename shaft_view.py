"""双轴承阶梯传动轴工作页。表单和对话共用 Spec，编辑后重新确认。"""
from base64 import b64encode
from dataclasses import replace
from datetime import datetime,timezone
from decimal import Decimal
from math import sqrt,hypot

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from advisor import num
import local_llm
from shaft import Spec,Factors,Drive,ParallelKey,design,GOALS,NOTE,KEY_NOTE,drive_example,squared,limits
from shaft import SpurGears,gear_example,MATE_SIDES,GEAR_NOTE
from shaft_report import GEAR_HEAD,gear_rows
from shaft_request import edit,updates,query,explain,number,numbers,status,summary
from shaft_refine import refine
from shaft_elements import matching, compare
from shaft_report import (HEADINGS,CASE_HEAD,REACTION_HEAD,STATION_HEAD,KEY_HEAD,key_rows,
                          option_rows,results,stations,reactions,verify)
from shaft_diagram import layout,curves,gear_forces
from shaft_geometry import mesh
from shaft_bundle import MAX_SIZE,build,verify_zip

SIZES = {"span":"轴承跨距 L（mm）","journal":"轴颈直径 d（mm）","seat":"单侧轴颈长（mm）",
         "x1":"轮毂 1 位置（mm）","x2":"轮毂 2 位置（mm）","hub_width":"轮毂宽（mm）"}
LOADS = {"fy1":"轮毂 1 · Fy（N）","fz1":"轮毂 1 · Fz（N）",
         "fy2":"轮毂 2 · Fy（N）","fz2":"轮毂 2 · Fz（N）"}
POWER = {"power_kw":"轴上机械功率（kW）","rpm":"转速（r/min）"}
GEARS = {"pitch1":"轮 1 工作节圆直径（mm）","pitch2":"轮 2 工作节圆直径（mm）","pressure_deg":"工作压力角（°）"}
SIDES = {"side1":"轮 1 配对轮方向","side2":"轮 2 配对轮方向"}
KEY = {"width":"键宽（mm）","height":"键高（mm）","length":"平键有效长度（mm）",
       "shear_limit":"许用剪应力（MPa）","pressure_limit":"许用挤压应力（MPa）"}
MATERIAL = {"e_mpa":"弹性模量（MPa）","poisson":"泊松比","density":"密度（kg/m³）","yield_mpa":"屈服强度（MPa）"}
LIMITS = {"required":"要求的安全系数","displacement":"轮毂合位移上限（mm）","twist_deg":"相对扭角上限（°）",
          "mass_cap":"质量上限（kg）","bearing_cap":"单支点反力上限（N）"}
FIELDS = SIZES | LOADS | MATERIAL | LIMITS


def display(value):
    return format(Decimal(num(value)),"f") if value is not None else ""


def populate_fields(data):
    state = st.session_state
    if "gears" in data:
        g=data["gears"]
        state.ax_geared=g is not None
        for k in GEARS:
            state["ax_"+k]=display(getattr(g,k)) if g else ""
        for k in SIDES:
            state["ax_"+k]=getattr(g,k) if g else None
    for field,value in data.items():
        if field=="gears":
            continue
        elif field=="combos":
            state.ax_groups = "\n".join(display(k.torque) if state.ax_geared else
                                         "，".join(map(display,(k.first,k.second,k.torque))) for k in value)
        elif field=="diameters":
            state.ax_diameters = "、".join(map(display,value))
        elif field=="goal":
            state.ax_goal = value
        elif field in ("drive","key"):
            flag,group = ("ax_from_power",POWER) if field=="drive" else ("ax_with_key",KEY)
            state[flag] = value is not None
            for name in group:
                state["ax_"+name] = display(getattr(value,name)) if value else ""
        else:
            state["ax_"+field] = display(value)


def populate(s):
    populate_fields(vars(s))


def start_blank():
    clear()
    state=st.session_state
    state.pop("rt_ready",None)
    state.ax_blank=True
    populate_fields(dict.fromkeys((*FIELDS,"torque_nm","drive","key","gears")))
    state.ax_diameters=""
    state.ax_groups=""
    state.ax_goal=GOALS[0]
    state.ax_feedback="已清空示例尺寸、载荷和材料。默认按质量排序，系数和限制请按需输入。"


def pending():
    state=st.session_state
    loads=(GEARS | SIDES,"齿轮传动") if state.ax_geared else (LOADS,"轮毂载荷")
    label="每行一个扭矩倍率" if state.ax_geared else "每行三个载荷系数"
    stages = [(SIZES,"安装尺寸"),({"diameters":"候选轴身直径（mm）"},"候选直径"),
              loads,(POWER if state.ax_from_power else {"torque_nm":"传递扭矩（N·m）"},"传动参数"),
              (MATERIAL,"材料物性"),(LIMITS,"设计要求"),({"groups":label},"组合")]
    if state.ax_with_key:
        stages.append((KEY,"平键"))
    missing = []
    for fields,stage in stages:
        names = [label for k,label in fields.items() if k not in ("mass_cap","bearing_cap")
                 and not (state.get("ax_"+k) or "").strip()]
        if names:
            missing.append((stage,names))
    return missing


def group_values():
    combos=[]
    for i,line in enumerate(st.session_state.ax_groups.strip().splitlines(),1):
        try:
            values = numbers(line)
            if st.session_state.ax_geared:
                if len(values)!=1 or not values[0]:
                    raise ValueError("直齿轮每行只写一个非零扭矩倍率。")
                values = (0,0,values[0])
            if len(values)!=3:
                raise ValueError("每行应有三个系数，按轮毂 1、轮毂 2、扭矩依次填写。")
            combos.append(Factors(*values))
        except ValueError as exc:
            raise ValueError(f"组合 {i}，{exc}") from exc
    return tuple(combos)


def read():
    state = st.session_state
    data = {}
    for key,label in FIELDS.items():
        if key in LOADS and state.ax_geared:
            data[key]=None
            continue
        value = state["ax_"+key].strip()
        if not value and key in ("mass_cap","bearing_cap"):
            data[key] = None
            continue
        try:
            data[key] = number(value)
        except ValueError as exc:
            raise ValueError(f"请核对{label}。{exc}") from None
    combos = group_values()
    def values(group):
        for field,label in group.items():
            try:
                yield number(state.get("ax_"+field,""))
            except ValueError as exc:
                raise ValueError(f"请核对{label}。{exc}") from None
    if state.ax_geared:
        data["gears"]=SpurGears(*values(GEARS),*(state.get("ax_"+k) for k in SIDES))
    if state.ax_from_power:
        data.update(torque_nm=None,drive=Drive(*values(POWER)))
    else:
        data["torque_nm"] = next(values({"torque_nm":"传递扭矩（N·m）"}))
    if state.ax_with_key:
        data["key"] = ParallelKey(*values(KEY))
    return Spec(**data,diameters=numbers(state.ax_diameters),combos=tuple(combos),goal=state.ax_goal)


def clear_answer():
    for key in ("ax_feedback","ax_error"):
        st.session_state.pop(key,None)


def clear():
    clear_answer()
    # 手工修改后撤销旧对话会覆盖新数据。仅保留刚提交的一步可撤销修改。
    for key in ("ax_packet","ax_undo","ax_index","ax_case","ax_restore","ax_prompt","ax_fine",
                "rt_packet","rt_view","rt_case","rt_restore","rt_solid","rt_step","rt_package","rt_grid",
                "rt_checks","rt_scanned","rt_grid_check","rt_trial","rt_percent","rt_motion","rt_advanced",
                "rt_machine","rt_archive","mc_time"):
        st.session_state.pop(key,None)


def gear_switch():
    clear()
    state=st.session_state
    state.ax_groups=""
    state.ax_blank=True
    state.ax_feedback="已切换载荷来源，请重新填写组合。手填轮毂力与直齿轮载荷不会叠加。"


def reset(power=False,gears=False):
    clear()
    st.session_state.pop("rt_ready",None)
    st.session_state.ax_blank = False
    populate(gear_example() if gears else drive_example() if power else Spec())
    prefix = "已载入直齿轮正反转示例" if gears else "已载入功率与平键示例" if power else "已载入三组载荷"
    st.session_state.ax_feedback = prefix+"，材料与限制都是教学假设，请核对后再确认。"


def restore():
    state = st.session_state
    clear()
    raw = state.get("ax_import")
    if not raw:
        return
    try:
        zipped=raw.name.lower().endswith(".zip")
        if raw.size>(MAX_SIZE if zipped else 1024**2):
            raise ValueError("核算单最多 1 MiB，传动轴 ZIP 最多 2 MiB。")
        p,i,j = (verify_zip if zipped else verify)(raw.getvalue())
    except ValueError as exc:
        state.ax_error = str(exc)
        return
    state.ax_blank = False
    populate(p.spec)
    state.ax_restore = (i,j)
    state.pop("rt_ready", None)
    if state.get("ax_study"):
        state.rt_restore = (p.options[i].diameter, j+1)
    label="传动轴整包" if zipped else "传动轴核算单"
    state.ax_feedback = label+"复算一致。请核对后重新确认，恢复原查看直径和组合。"


def undo():
    old = st.session_state.pop("ax_undo")
    clear()
    if isinstance(old,dict) and "rt_previous" in old:
        from rotor_view import _form_values
        spec, cfg = old["rt_previous"]
        populate(spec)
        st.session_state.update(_form_values(cfg))
    elif isinstance(old,dict):
        st.session_state.update(old)
    else:
        populate(old)
    st.session_state.ax_feedback = "已撤回上次轴设计修改，请重新确认。"


def use_fine(spec,value):
    state = st.session_state
    if not state.get("ax_packet") or state.ax_packet[0].spec!=spec or read()!=spec:
        return
    clear()
    state.ax_undo = spec
    populate(replace(spec,diameters=tuple(sorted((*spec.diameters,value)))))
    state.ax_feedback = f"已加入 Ø{num(value)} mm，请核对轮毂内径与加工尺寸后重新确认。"


def send():
    state = st.session_state
    text = state.ax_message
    clear_answer()
    try:
        if state.get("ax_blank") and not state.get("ax_packet") and (not state.get("ax_study") or pending()):
            changes = updates(text,group_values(),geared=state.ax_geared)
            keys = (*FIELDS,*POWER,*KEY,*GEARS,*SIDES,"geared","from_power","with_key","torque_nm","goal","groups","diameters")
            prior = {"ax_"+k:state.get("ax_"+k,"") for k in keys}
            clear()
            state.ax_undo = prior
            populate_fields(changes)
            state.ax_feedback = f"已记录「{text}」。请继续补充或核对表单。"
            return
        s = read()
        if state.get("ax_study"):
            from rotor_view import command
            command(s,text)
            return
        if state.get("ax_packet") and state.ax_packet[0].spec==s:
            p = state.ax_packet[0]
            answer = query(p,p.options[state.ax_index].diameter,text)
            if answer:
                state.ax_feedback = answer
                return
        updated = edit(s,text)
    except ValueError as exc:
        state.ax_error = f"{exc} 本次指令未应用。查看或比较结果需要先确认计算。"
        return
    clear()
    state.ax_undo = s
    populate(updated)
    state.ax_prompt = text
    state.ax_feedback = f"已回填「{text}」。请核对数据和单位后重新确认。"


def _input(group):
    for key,label in group.items():
        st.text_input(label,key="ax_"+key,on_change=clear,max_chars=40,
                      placeholder="留空不限" if key in ("bearing_cap","mass_cap") else None)


def sidebar():
    with st.sidebar:
        st.subheader("传动轴参数")
        st.button("从空白开始设计",key="ax_blank_start",on_click=start_blank,width="stretch")
        st.button("载入阶梯轴示例",key="ax_demo",on_click=reset,width="stretch")
        st.button("载入功率与平键示例",key="ax_power_demo",on_click=reset,args=(True,),width="stretch")
        st.button("载入直齿轮正反转示例",key="ax_gear_demo",on_click=reset,args=(True,True),width="stretch")
        st.caption("材料数据与组合系数为教学假设，实际输入须另行核实。")
        with st.expander("轴颈与安装位置",expanded=True):
            st.caption("两端轴颈等长等径，轴承居中。位置从左轴承中心量起。")
            _input(SIZES)
        with st.expander("基础载荷",expanded=True):
            st.caption("X 沿轴线向右，Z 向上。向下的力填写负数。两轮毂传递等大反向的扭矩。")
            if st.checkbox("由直齿轮传动换算轮毂力",key="ax_geared",on_change=gear_switch):
                st.caption(GEAR_NOTE)
                _input(GEARS)
                for field,title in SIDES.items():
                    st.selectbox(title,MATE_SIDES,index=None,key="ax_"+field,on_change=clear,
                                 placeholder="从本轴指向配对轮")
            else:
                _input(LOADS)
            if st.checkbox("由功率和转速换算扭矩",key="ax_from_power",on_change=clear):
                _input(POWER)
                st.caption("使用传动轴上的机械功率，不自动估算传动效率。")
            else:
                _input({"torque_nm":"传递扭矩（N·m）"})
        if st.checkbox("同时校核两处平键",key="ax_with_key",on_change=clear):
            st.caption(KEY_NOTE)
            _input(KEY)
        with st.expander("材料物性"):
            _input(MATERIAL)
        with st.expander("筛选限制",expanded=True):
            _input(LIMITS)
        st.file_uploader("恢复传动轴核算单或 ZIP",type=("html","zip"),key="ax_import",on_change=restore,
                         help="原始 HTML 最多 1 MiB，原始传动轴 ZIP 最多 2 MiB。复算一致后回填。")
        available = local_llm.installed()
        st.toggle("本机 Qwen 组织解读",key="ax_ai",value=available,disabled=not available,
                  help="模型只选择已复算的证据。修改模型开关后请重新计算。")


def _model(s,o,r):
    pts,faces = mesh(s,o.diameter)
    x,y,z = zip(*pts)
    i,j,k = zip(*faces)
    fig = go.Figure(go.Mesh3d(x=x,y=y,z=z,i=i,j=j,k=k,color="#439c95",flatshading=False,
                              hovertemplate="x %{x:.3f} · y %{y:.3f} · z %{z:.3f} mm<extra></extra>",
                              lighting=dict(ambient=.46,diffuse=.84,specular=.38)))
    L = float(s.length)
    arm = max(L*.115,o.diameter*.8)
    vectors = [("支承 A",0,*r.reactions[0],"#15815e"),("支承 B",s.span,*r.reactions[1],"#15815e"),
               ("轮毂 1",s.x1,*r.actions[:2],"#d37b1c"),("轮毂 2",s.x2,*r.actions[2:4],"#d37b1c")]
    for label,x0,fy,fz,color in vectors:
        magnitude = hypot(fy,fz)
        if not magnitude:
            continue
        u,v = float(fy)/magnitude,float(fz)/magnitude
        tip = (s.journal if label.startswith("支") else o.diameter)/2+arm
        msg = f"{label}　Fy {fy:.5g} N　Fz {fz:.5g} N"
        fig.add_scatter3d(x=[x0,x0],y=[0,u*tip],z=[0,v*tip],mode="lines",line=dict(width=6,color=color),
                          hovertemplate=msg+"<extra></extra>",showlegend=False)
        fig.add_cone(x=[x0],y=[u*tip],z=[v*tip],u=[0],v=[u],w=[v],anchor="tip",sizemode="absolute",
                     sizeref=arm*.24,colorscale=[[0,color],[1,color]],showscale=False,hoverinfo="skip")
    fig.update_layout(height=300,margin=dict(l=0,r=0,t=0,b=0),showlegend=False,
                      scene=dict(xaxis_visible=False,yaxis_visible=False,zaxis_visible=False,
                      aspectmode="data",camera=dict(eye=dict(x=.85,y=-2.05,z=1.05))))
    return fig


def _charts(s,o,r):
    x,y,z,h,m = curves(s,o,r)
    fig = make_subplots(rows=3,cols=1,shared_xaxes=True,vertical_spacing=.1)
    for row,xx,yy,name,color in (
            (1,x,m,"合弯矩","#076b68"),
            (2,[0,s.x1,s.x1,s.x2,s.x2,s.span],[0,0,float(r.actions[4])/1000,float(r.actions[4])/1000,0,0],
             "扭矩","#bd6610"),
            (3,x,y,"侧向位移","#476bb5"),(3,x,z,"竖向位移","#a35481"),(3,x,h,"合位移","#0c8375")):
        fig.add_scatter(x=xx,y=yy,name=name,line=dict(color=color,width=2.4),
                        hovertemplate=name+" %{y:.6g}<extra></extra>",row=row,col=1)
    for xx in (s.x1,s.x2):
        fig.add_vline(x=xx,line_dash="dot",line_color="#86a3ac",row="all",col=1)
    fig.add_scatter(x=[s.x1,s.x2],y=[sqrt(squared(v)) for v in r.moves],mode="markers",
                    marker=dict(color="#0c8375",size=10),showlegend=False,
                    hovertemplate="筛选点 %{y:.7g} mm<extra></extra>",row=3,col=1)
    for i,title in enumerate(("弯矩 N·m","扭矩 N·m","位移 mm"),1):
        fig.update_yaxes(title_text=title,row=i,col=1)
    fig.update_xaxes(title_text="距左轴承中心 x / mm",row=3,col=1)
    fig.update_layout(hovermode="x unified",height=520,margin=dict(l=10,r=15,t=20,b=12),
                      legend=dict(orientation="h",y=-.18))
    return fig

def _table(head,rows):
    st.dataframe([dict(zip(head,row,strict=True)) for row in rows],width="stretch",hide_index=True)


def _fine(s):
    if st.button("细化轴径至 0.1 mm",key="ax_refine",help="在原直径范围内按 0.1 mm 网格查找，原限制保持不变。"):
        st.session_state.ax_fine = refine(s)
    f = st.session_state.get("ax_fine")
    if not f:
        return
    with st.container(border=True):
        st.write(f"细化网格共 {f.total:,} 档，搜索复算 {f.probes} 档，满足全部限制的有 {f.count:,} 档。")
        if not f.preferred:
            st.caption("范围内未找到可行的 0.1 mm 网格尺寸。原候选与下载不变。")
            return
        st.write(f"可行直径从 {num(f.first.diameter)} 至 {num(f.last.diameter)} mm。"
                 f"按{s.goal}选取 "+summary(f.preferred))
        if f.preferred.diameter not in s.diameters:
            if len(s.diameters)<60:
                st.button("将细化直径加入候选",on_click=use_fine,key="ax_use_fine",args=(s,f.preferred.diameter))
            else:
                st.caption("当前已列满 60 项，请先移除一个候选。")
        st.caption("本次搜索只检查 0.1 mm 的整数倍，装配与制造需另核。加入并重新计算后才会更新排名和文件。")


def _results(p,answer,created):
    s = p.spec
    with st.container(key="ax_results"):
        st.divider()
        if p.best:
            d = p.best
            st.html(f'<div class="j-lead"><div><small>推荐轴身 · {s.goal}</small><b>Ø{num(d.diameter)} mm</b></div>'
                    f'<div><small>轴质量</small><b>{d.mass:.6g} kg</b></div>'
                    f'<div><small>最大轮毂位移</small><b>{sqrt(d.motion.move2):.5g} mm</b></div>'
                    f'<div><small>最低安全系数 · 组合 {d.strength.number}</small><b>{d.factor:.5g}</b></div></div>')
        else:
            st.warning("本轮没有满足全部条件的直径。下方保留未入围项，便于核对原因。")
        for line in answer.paragraphs:
            st.write(line)
        st.caption(answer.origin)
        _fine(s)
        _table(HEADINGS,option_rows(p))
        l,r = st.columns(2)
        which = l.selectbox("查看轴身直径",range(len(p.options)),key="ax_index",on_change=clear_answer,
                            format_func=lambda i:f"Ø{num(p.options[i].diameter)} mm · {status(p.options[i])}")
        o = p.options[which]
        group = r.selectbox("查看载荷组合",range(len(o.results)),key="ax_case",on_change=clear_answer,
                            format_func=lambda i:f"组合 {i+1} · 扭矩 {o.results[i].actions[4]/1000:.6g} N·m")
        case = o.results[group]
        if o.failures:
            st.warning("正在查看未入围的轴身，导出文件对应此直径。"+status(o))
        st.markdown(f"#### 轴身 Ø{num(o.diameter)} mm　 /　 组合 {group+1}")
        svg = b64encode(layout(s,o.diameter).encode("utf-8")).decode("ascii")
        st.html(f'<img alt="阶梯轴与两个轮毂、两个轴承的位置" style="width:100%" src="data:image/svg+xml;base64,{svg}">')
        view,report = st.columns([1.05,1])
        with view:
            st.plotly_chart(_model(s,o,case),key="ax_model",config={"displaylogo":False})
            st.caption("可拖动旋转。橙色为轮毂力，绿色为轴承反力。箭头仅示方向，实体只包含轴。")
        with report:
            u,v,w,z,t = case.actions
            st.write(f"两轮毂 (Fy, Fz) 分别为 ({u:.6g}, {v:.6g}) N 和 ({w:.6g}, {z:.6g}) N。"
                     f"传递扭矩 {t/1000:.6g} N·m。")
            _table(REACTION_HEAD,reactions(case))
            st.write(f"本组合的名义强度控制位置为{case.critical.label}，"
                     f"等效应力 {sqrt(case.equivalent2):.6g} MPa，安全系数 {sqrt(case.factor2):.6g}。")
        st.markdown("**关键截面 · 当前组合**")
        _table(STATION_HEAD,stations(case))
        if s.gears:
            st.markdown("**齿轮载荷换算 · 当前组合**")
            encoded=b64encode(gear_forces(s,case).encode("utf-8")).decode("ascii")
            st.html(f'<img alt="两个齿轮的切向力和径向分离力方向" style="width:100%" src="data:image/svg+xml;base64,{encoded}">')
            _table(GEAR_HEAD,gear_rows(s.gears,case))
            st.caption("切向力按绕 +X 为正。扭矩反向时切向力反向，径向分离力仍背向配对轮。")
        cross = compare(s,o,case)
        matches = sum(matching(a,b) for _,a,b in cross)
        with st.expander(f"梁单元独立复核 · {matches} / {len(cross)} 项一致"):
            st.caption("按两个轴承中心、两个轴肩与两个轮毂中心划分 5 段，分别求两个平面的弯曲和绕轴扭转。"
                       "对照当前直径和组合。两种算法共用理想化模型，未模拟真实槽口、配合与局部接触。")
            _table(("检查项","选型值","梁单元解","绝对差"),
                   ((name,f"{a:.9g}",f"{b:.9g}",f"{abs(a-b):.3g}") for name,a,b in cross))
            st.caption("按未舍入数值比较。容差为两个绝对值与 1 的最大值乘 10⁻¹²。")
        if matches!=len(cross):
            st.error("梁单元与选型解存在差异，请核对当前组合，已暂停本页导出。")
            return
        st.markdown("**查看直径 · 全部组合**")
        _table(CASE_HEAD,results(o))
        rows = sorted(limits(s,o),key=lambda item:item.usage2,reverse=True)
        with st.expander(f"限制利用率 · {rows[0].label}最高，约 {sqrt(rows[0].usage2):.4%}"):
            st.caption("各项按实际值除以上限排序，等于上限仍满足。应力上限取屈服强度除以要求的安全系数。"
                       "并列时列出最先出现的组合，结论以未舍入数值为准。")
            _table(("检查项","来源","实际值","上限","单位","利用率","结论"),
                   ((v.label,v.source,f"{sqrt(v.value2):.7g}",f"{v.cap:.7g}",v.unit,
                     f"{sqrt(v.usage2):.5%}",v.verdict) for v in rows))
        if s.key:
            st.markdown("**平头平键 · 两轮毂分别传递全部扭矩**")
            _table(KEY_HEAD,key_rows(s,o))
            st.caption(KEY_NOTE)
        st.caption("每个组合分别比较两轮毂中心的合位移与扭角幅值。质量上限只在候选总表中判定。")
        with st.expander("查看合弯矩、传递扭矩与位移曲线"):
            st.plotly_chart(_charts(s,o,case),key="ax_curves",config={"displaylogo":False})
            st.caption("虚线为两个轮毂中心平面。合位移的两个实心标记参与筛选，其余点为画图采样，未限制全轴最大位移。")
        st.caption(NOTE)
        try:
            files,bundle=build(p,which,group,created)
        except (ValueError,ArithmeticError) as exc:
            st.error(f"本轮文件复核异常，已暂停导出。{exc}")
            return
        st.download_button("打包下载传动轴 ZIP",bundle,"shaft-design.zip","application/zip",
                           on_click="ignore",type="primary")
        st.caption(f"整包共 {len(files)} 个文件，包含当前直径全部组合的梁单元复核表。可用原 ZIP 恢复。")
        with st.container(horizontal=True):
            for name,label,mime in (("shaft.html","下载轴核算单","text/html"),
                                    ("shaft.csv","下载组合 CSV","text/csv"),
                                    ("shaft.step","轴实体 STEP","application/step"),
                                    ("shaft.dxf","轴截面 DXF","application/dxf"),
                                    ("shaft.stl","轴网格 STL","model/stl"),
                                    ("key.step","单根平键 STEP","application/step")):
                if name in files:
                    st.download_button(label,files[name],name,mime,on_click="ignore")
        st.caption("模型与核算单跟随查看项，CSV 包括全部直径。DXF 为沿轴线剖开的完整外形。尺寸单位 mm。")


def page():
    state = st.session_state
    direct = st.query_params.get("part") == "rotor"
    if "ax_span" not in state:
        reset(gears=direct)
    st.html("""<style>
    body:has([data-testid="InputInstructions"] span) :is(.st-key-ax_results,.st-key-ax_confirm,.st-key-rt_results,.st-key-rt_confirm) * {
      visibility:hidden !important; pointer-events:none !important}
    </style>""")
    st.caption("MECHANICAL DESIGN COPILOT　 /　 02　零件设计")
    active = st.toggle("轴系联算 · 轴承、疲劳、装配与有限元", value=direct, key="ax_study",on_change=clear)
    st.title("轴系联算" if active else "阶梯传动轴设计")
    st.write("沿用两端支承、两个轮毂的载荷组合，按运行时间筛选轴承和轴径，再查看装配与变形。"
             if active else "两端轴承支承，两个轮毂同时传力。保留轴颈接口，比较轴身直径与各组载荷下的弯扭响应。")
    st.markdown("[返回悬臂梁选型](?part=beam)　·　输入材料和限制为教学假设，需按实际设计核实。")
    sidebar()
    if active:
        from rotor_view import page as study_page, import_panel
        import_panel()
    with st.container(border=True):
        diam,goal = st.columns([1.6,1])
        diam.text_input("候选轴身直径 D（mm）",key="ax_diameters",max_chars=1000,on_change=clear)
        goal.selectbox("筛选目标",GOALS,key="ax_goal",on_change=clear)
        inputs,guide = st.columns([1,1.15])
        geared=state.ax_geared
        inputs.text_area("各组扭矩倍率 kT" if geared else "组合系数　k₁，k₂，kT",
                         key="ax_groups",height=112,max_chars=1100,on_change=clear)
        if geared:
            guide.markdown("**每行一个非零扭矩倍率**")
            guide.write("最多 8 组，每组都从实际扭矩重新算两轮的切向力和径向分离力。负数代表反向。")
            guide.caption("可分别输入 1、1.6、-1.6，每行一个数。")
            prompt="例如「新增组合-1.5倍」「齿轮力怎么算的」「为什么反向结果不同」"
        else:
            guide.markdown("**每行一组，同时施加**")
            guide.write("三个系数分别乘轮毂 1 的两向力、轮毂 2 的两向力和传递扭矩。负数反向，0 卸载。各行独立，最多 8 组。")
            guide.caption("示例第二行把两处力分别放大 1.5 和 1.2 倍，扭矩放大 1.8 倍。")
            prompt="例如「扭矩改为80 N·m」「新增组合1、1、2」「比较24和28mm」"
        if active:
            prompt = "试试「目标寿命改为18000小时」「为什么不选6004」「哪个组合最伤轴」"
        st.chat_input(prompt,key="ax_message",max_chars=300,on_submit=send)
        if state.get("ax_feedback"):
            st.info(state.ax_feedback)
        if state.get("ax_error"):
            st.warning(state.ax_error)
        if "ax_undo" in state:
            st.button("撤回上次轴设计修改",key="ax_undo_action",on_click=undo)
        with st.expander("对话示例与计算范围"):
            if geared:
                st.write("直齿轮参数　「齿轮1节圆直径120mm，齿轮2节圆直径160mm，压力角20°，方向+Z、+Y」")
                st.write("扭矩倍率　「组合2改为1.2倍」「新增组合-1.5倍」「删除组合3」")
            else:
                st.write("修改示例　「扭矩改为80 N·m，安全系数至少2」「轮毂1向下900 N」「轴承跨距350 mm」")
                st.write("组合示例　「组合2改为1.2、1.1、1.8」「只保留组合1」「删除组合3」")
            st.write("确认后追问　「哪个组合控制设计」「为什么不选25 mm」「优化建议」")
            st.write("核对载荷　「组合2怎么算的」「哪项最接近上限」")
            st.write("传动参数　「功率7.5 kW，转速1100 rpm」「扭矩怎么算的」「平键需要多长」")
            st.write("平键示例　「平键8×7×24mm，许用剪应力50MPa，许用挤压应力90MPa」")
            st.caption(NOTE)
    if state.get("ax_blank") and (todo:=pending()):
        stage,names=todo[0]
        st.info(f"还需补充 {sum(len(fields) for _,fields in todo)} 项。下一步请核对{stage}，填写"+"、".join(names)+"。")
        st.caption("可分多轮发到对话框，也可直接填表。力分量为零时请明确填 0。未填完整前无法计算。")
        with st.expander("查看分轮输入格式"):
            actions=("齿轮1节圆直径120mm，齿轮2节圆直径160mm，压力角20°，方向+Z、+Y",) if geared else (
                     "轮毂1侧向力300N，轮毂1向下850N，轮毂2侧向力-400N，轮毂2向下500N",)
            torque="功率7.5kW，转速1100rpm" if state.ax_from_power else "扭矩65Nm"
            examples=(*actions,torque) if geared or state.ax_from_power else (actions[0]+"，"+torque,)
            for example in ("轴承跨距300mm，轴颈直径20mm，轴颈长18mm，轮毂1位置80mm，轮毂2位置220mm，轮毂宽32mm",
                            "轴身直径22、24、25、28、30、32、35、38、40mm",
                            *examples,
                            "弹性模量200GPa，泊松比0.3，密度7850kg/m³，屈服强度200MPa",
                            "安全系数至少2，位移上限0.15mm，扭角上限0.25°","新增组合1倍" if geared else "新增组合1、1、1"):
                st.code(example,language=None,wrap_lines=True)
            if state.ax_with_key:
                st.code("平键8×7×24mm，许用剪应力50MPa，许用挤压应力90MPa",language=None,wrap_lines=True)
        return
    try:
        spec = read()
    except ValueError as exc:
        state.pop("ax_packet",None)
        st.error(str(exc))
        return
    if state.get("ax_packet") and state.ax_packet[0].spec!=spec:
        state.pop("ax_packet")
    st.caption(f"轴承跨距 {num(spec.span)} mm　 /　 轴颈 Ø{num(spec.journal)} mm　 /　 "
               f"{len(spec.diameters)} 项 × {len(spec.combos)} 组　 /　 轮毂位移 ≤ {num(spec.displacement)} mm　 /　"
               f"扭角幅值 ≤ {num(spec.twist_deg)}°　 /　 安全系数 ≥ {num(spec.required)}")
    if spec.drive:
        st.write(f"轴上功率 {num(spec.drive.power_kw)} kW　 /　 {num(spec.drive.rpm)} r/min　 /　 "
                 f"换算基础扭矩 {spec.base_torque:.8g} N·m")
    if spec.key:
        k=spec.key
        st.caption(f"每个轮毂配一根 {num(k.width)} × {num(k.height)} × {num(k.length)} mm 平键。"
                   f"许用剪应力 {num(k.shear_limit)} MPa，许用挤压应力 {num(k.pressure_limit)} MPa。")
    if spec.gears:
        st.caption(GEAR_NOTE)
        _table(("组合","扭矩 N·m","轮 1 Fy N","轮 1 Fz N","轮 2 Fy N","轮 2 Fz N"),
               ((str(i),f"{t/1000:.7g}",*(f"{f:.7g}" for f in (y,z,u,v)))
                for i,(y,z,u,v,t) in enumerate(map(spec.actions,spec.combos),1)))
    if active:
        study_page(spec)
        return
    if st.button("确认并校核传动轴",type="primary",key="ax_confirm"):
        with st.spinner("逐个直径复算各载荷组合…"):
            p = design(spec)
            answer = explain(p,state.get("ax_prompt",""),use_ai=state.ax_ai and local_llm.installed())
        state.ax_packet = (p,answer,datetime.now(timezone.utc))
        state.ax_index,state.ax_case = state.pop("ax_restore",(0,p.options[0].strength.number-1))
    if state.get("ax_packet"):
        _results(*state.ax_packet)
