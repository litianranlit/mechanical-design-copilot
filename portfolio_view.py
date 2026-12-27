"""联合选型的输入、追问与查看。形状和材料始终随同选中的方案传给图形与下载。"""
from base64 import b64encode
import re

import plotly.graph_objects as go
import streamlit as st

from advisor import STEPS, num
from intake import HEIGHTS, WIDTH, MODULUS, DENSITY, manual_value
import local_llm
import load_view
from load_cases import summary as case_summary, explain_combination
from plan_explain import contrast
from plan_request import ordinal
from planner import PRIORITIES, Search
from portfolio import (Space, Stock, SHAPES, OWN, BY_NAME, CIRCULAR, HOLLOW, SOURCES, MAX_TRIALS,
                       optimize)
from portfolio_explain import conditions, explain, basis, substitutions, measures, explain_option
from portfolio_report import csv_bytes, html_bytes, group_rows, records, FIELDS
from portfolio_request import choose, question_option
from portfolio_refine import refine, isolate
from profile_geometry import diagram, dxf, mesh, stl, SEGMENTS


def clear():
    for key in ("joint_result", "joint_rank", "joint_auto", "joint_note", "joint_restore",
                "joint_fine", "joint_fine_request"):
        st.session_state.pop(key,None)


def reset():
    clear()
    s = st.session_state
    for key in ("joint_error","joint_question","joint_initial","joint_space","joint_inferred","joint_undo"):
        s.pop(key,None)
    s.joint_active = False


def changed():
    clear()
    for key in ("joint_error","joint_question","joint_inferred"):
        st.session_state.pop(key,None)


def switch():
    s = st.session_state
    changed()
    s.conditions = False
    if s.joint_active:
        s.joint_initial = s.get("joint_space", _base())


def _base():
    try:
        b = manual_value(WIDTH,st.session_state.get(WIDTH,""))
    except ValueError:
        b = 20
    return Space(Search(widths=(b,),lower=20,upper=40))


def _own():
    s = st.session_state
    try:
        return Stock(OWN,manual_value(MODULUS,s.get(MODULUS,"")),manual_value(DENSITY,s.get(DENSITY,"")))
    except ValueError:
        return None


def prepare(text, *, fresh=False, use_ai=False):
    s = st.session_state
    packet = s.get("joint_result")
    editing = not fresh and s.get("joint_active") and "j_materials" in s
    if fresh:
        reset()
    changed()
    s.joint_active = True
    s.joint_question = text
    try:
        # 当前表单可能只填了一半。禁止用上一次成功的参数覆盖待修正的输入。
        previous = _input() if editing else s.get("joint_space",_base())
        intent = choose(text, previous, own=_own(), use_ai=use_ai)
    except ValueError as exc:
        s.joint_error = str(exc)
        return
    s.joint_initial = intent.space
    s.joint_inferred = intent.inferred
    if not fresh and intent.space != previous:
        s.joint_undo = previous
    if intent.space.checks != previous.checks:
        s.joint_note = "已更新工况或强度要求，请先核对数值和单位，再确认联合选型。"
    elif packet and not fresh and not intent.inferred and previous == packet[1].space:
        s.joint_auto = packet[0]


def undo():
    changed()
    s = st.session_state
    s.joint_initial = s.pop("joint_undo")
    s.joint_note = "已撤回上次选型要求。请核对后重新计算。"


def open_fine(role):
    s = st.session_state
    packet,fine = s.get("joint_result"),s.get("joint_fine")
    if not packet or not fine:
        return
    item = fine.light if role=="light" else fine.stiff
    if not item:
        return
    previous = packet[1]
    changed()
    s.joint_undo = previous.space
    s.joint_initial = isolate(previous,item)
    s.joint_note = f"已单独选取 {item.size}。核对后再确认计算并下载，撤回可恢复本轮范围。"


def restore(p,index):
    s = st.session_state
    s.joint_initial = p.space
    s.joint_active = True
    s.joint_restore = index
    s.joint_note = "联合选型单复算一致。请核对工况与材料，重新计算后恢复查看项。"


def followup(text):
    s = st.session_state
    packet = s.get("joint_result")
    if not packet:
        return False
    t = re.sub(r"[\s?？。]", "", text)
    p = packet[1]
    if match:=re.fullmatch(r"(?:解释组合(\d+)|组合(\d+)(?:怎么来的|怎么算的|如何计算))",t):
        try:
            if not p.winner:
                raise ValueError("当前没有入围项，请先查看淘汰原因和全部方案 CSV。")
            index = s.get("joint_rank",0)
            s.joint_note = f"查看第 {index+1} 名。" + explain_combination(
                p.space.checks,p.ranked[index].responses,int(match[1] or match[2]))
        except ValueError as exc:
            s.joint_note = str(exc)
        return True
    if t in ("哪个工况控制设计","哪个组合控制设计","哪个工况最不利","校核结果","安全系数是多少","强度够吗","哪个工况最危险"):
        if not p.winner:
            s.joint_note = "没有满足本轮条件的方案。"+"".join(p.next_steps())
        elif not p.winner.responses:
            s.joint_note = "本轮只检查原工况下挠。要计算弯曲屈服安全系数，请先开启强度校核。"
        else:
            rank = s.get("joint_rank",0)
            s.joint_note = f"查看第 {rank+1} 名。" + case_summary(p.ranked[rank].responses) + p.note
        return True
    if option := question_option(text):
        s.joint_note = explain_option(p,option)
        return True
    if re.fullmatch(r"(?:请|再|帮我)*(?:精细搜索|细化尺寸|精细选型|精细优化|再细一点|加密搜索)",t):
        s.joint_fine_request = True
        s.joint_note = "将在原范围内按 0.1 mm 搜索两个极端目标。"
        return True
    if re.fullmatch(r"(?:为什么|为何|怎么)(?:这样选|推荐这个|推荐|排序|排名|这样排|选这个材料|选这个截面)|解释推荐理由|为什么没有入围",t):
        s.joint_note = "".join(packet[2].paragraphs)
        return True
    if not re.search(r"第[一二三四五六七八九十\d]+.*名",t):
        return False
    pattern = (r"(?:请|比较|对比|解释|为什么|为何|选|推荐|看看|第|名|和|与|、|有何区别|"
               r"差多少|怎么样|哪个更好|[一二三四五六七八九十\d])+")
    if not re.fullmatch(pattern,t):
        s.joint_note = "请单独询问名次，例如「比较第1和第3名」。其他要求请另发一条。"
        return True
    try:
        indices = [ordinal(x)-1 for x in re.findall(r"\d+|[一二三四五六七八九十]+",t)]
    except ValueError as exc:
        s.joint_note = str(exc)
        return True
    if not 1 <= len(indices) <= 2 or any(i < 0 or i >= len(p.ranked) for i in indices):
        s.joint_note = f"本轮有 {len(p.ranked)} 项入围，请给出其中一至两个名次。"
        return True
    i = s.joint_rank = indices[0]
    j = indices[1] if len(indices)>1 else 0
    d = p.ranked[i]
    s.joint_note = (f"第 {i+1} 名 {d.size}，{measures(d)}。" + contrast(d,p.ranked[j])
                    if i!=j else "".join(packet[2].paragraphs) if i==0 else "请指定两个不同的名次。")
    return True


def _settings(space):
    s = st.session_state
    load_view.populate(space.checks)
    search = space.search
    s.j_materials = [m.name for m in space.materials]
    s.j_shapes = list(space.shapes)
    s.j_pair_mode = bool(space.pairs)
    s.j_pairs = [f"{m} · {k}" for m,k in space.pairs]
    s.j_walls = ", ".join(map(num,space.walls))
    s.j_widths = ", ".join(map(num,search.widths))
    s.j_min, s.j_max = num(search.lower),num(search.upper)
    s.j_priority, s.j_reserve, s.j_count, s.j_step = search.priority,search.reserve,search.count,search.step
    s.j_clearance = num(space.clearance) if space.clearance else ""
    s.j_bore = num(space.bore) if space.bore else ""
    s.j_budget = num(search.budget) if search.budget else ""
    s.j_cap = num(search.tip_cap) if search.tip_cap else ""


def _input():
    s = st.session_state
    def value(key, label, multiple=False, optional=False):
        raw = s[key].strip()
        if optional and not raw:
            return () if multiple else None
        try:
            return manual_value(HEIGHTS if multiple else WIDTH,raw)
        except ValueError:
            raise ValueError(f"请核对{label}，使用有限正数，多项请用逗号分隔。") from None

    own = _own()
    if OWN in s.j_materials and not own:
        raise ValueError("自定材料使用侧栏的弹性模量和密度，请先填写这两项。")
    materials = tuple(own if x == OWN else BY_NAME[x] for x in s.j_materials)
    widths = value("j_widths","外宽",True,True)
    walls = value("j_walls","厚度",True,True)
    search = Search(s.j_priority,value("j_budget","质量上限",optional=True),s.j_reserve,widths,
                    value("j_min","高度下界"),value("j_max","高度上界"),s.j_step,s.j_count,
                    value("j_cap","下挠上限",optional=True))
    pairs = tuple(tuple(x.split(" · ")) for x in s.j_pairs) if s.j_pair_mode else ()
    if s.j_pair_mode and not pairs:
        raise ValueError("请至少选择一个允许的配对，或关闭配对限制。")
    return Space(search, materials,tuple(s.j_shapes),walls,value("j_clearance","净宽",optional=True),pairs,
                 value("j_bore","所需内孔",optional=True),load_view.read())


def _controls():
    s = st.session_state
    if "joint_initial" in s:
        _settings(s.pop("joint_initial"))
    elif "j_materials" not in s:
        _settings(s.get("joint_space", _base()))
    left,right = st.columns([.9,1.2])
    left.multiselect("候选材料",(*BY_NAME,OWN),key="j_materials",on_change=changed)
    right.multiselect("候选截面",SHAPES,key="j_shapes",on_change=changed)
    if st.checkbox("限定材料与截面配对",key="j_pair_mode",on_change=changed,
                   help="例如只有钢圆管和铝矩形管时，勾选后只计算已有的组合。"):
        options = [f"{m} · {k}" for m in s.j_materials for k in s.j_shapes]
        if any(x not in options for x in s.get("j_pairs",[])):
            s.j_pairs = [x for x in s.j_pairs if x in options]
        st.multiselect("只计算以下配对",options,key="j_pairs",on_change=changed)
    with st.expander("查看材料参数和数据来源"):
        for name,stock in BY_NAME.items():
            label,url = SOURCES[name]
            st.markdown(f"**{name}**　{stock.e_mpa} MPa　·　{stock.density} kg/m³　[{label}]({url})")
        st.caption("内置卡采用室温下的代表值。跨截面套用相同物性供教学比较，不代表可购规格。")
    if OWN in s.j_materials:
        own = _own()
        if own:
            st.caption(f"自定材料取自侧栏 · E = {num(own.e_mpa)} MPa · ρ = {num(own.density)} kg/m³")
    a,b,c,d,e = st.columns([1.35,1,1,.92,1.25])
    a.text_input("外宽 b（mm）",key="j_widths",on_change=changed,
                 disabled=all(k in CIRCULAR for k in s.j_shapes))
    b.text_input("高 / 外径下界",key="j_min",on_change=changed)
    c.text_input("高 / 外径上界",key="j_max",on_change=changed)
    d.selectbox("步长（mm）",STEPS,key="j_step",on_change=changed)
    e.text_input("厚度 t（mm）",key="j_walls",on_change=changed,
                 disabled=not any(k in HOLLOW for k in s.j_shapes))
    st.caption("尺寸单位 mm，外宽和厚度可用逗号分隔。圆截面按外径枚举，外宽等于外径。工字形翼缘和腹板等厚。")
    st.radio("联合选型目标",PRIORITIES,horizontal=True,key="j_priority",on_change=changed)
    a,b,bore,c,d,e = st.columns(6)
    a.text_input("质量上限（kg）",key="j_budget",on_change=changed,placeholder="不限")
    b.text_input("净宽上限（mm）",key="j_clearance",on_change=changed,placeholder="不限",
                 help="所有截面的外宽都要满足，圆形按外径检查。")
    bore.text_input("所需内孔（mm）",key="j_bore",on_change=changed,placeholder="不限",
                    help="需要穿过封闭管腔的圆形物体直径。按直管最小内尺寸计算，装配间隙请自行计入。")
    c.text_input("本轮下挠（mm）",key="j_cap",on_change=changed,placeholder="沿用原题")
    d.number_input("下挠余量（%）",0,99,key="j_reserve",on_change=changed)
    e.number_input("展示前几项",1,20,key="j_count",on_change=changed)
    load_view.controls(changed)
    return _input()


def _model(d,length):
    points,faces = mesh(d.section,length)
    x,y,z = zip(*points)
    i,j,k = zip(*faces)
    fig = go.Figure(go.Mesh3d(x=x,y=y,z=z,i=i,j=j,k=k,color="#29948d",flatshading=True,
                             lighting=dict(ambient=.52,diffuse=.82,specular=.24),
                             hovertemplate="X %{x:.5g} mm<br>Y %{y:.5g} mm<br>Z %{z:.5g} mm<extra></extra>"))
    b,h = d.width,d.section.h
    fig.update_layout(height=290,margin=dict(l=0,r=0,t=0,b=0),
                      scene=dict(xaxis_visible=False,yaxis_visible=False,zaxis_visible=False,
                                 aspectmode="manual",aspectratio=dict(x=2.6,y=.64*b/max(b,h),z=.64*h/max(b,h)),
                                 camera=dict(eye=dict(x=1.8,y=-2.15,z=.95))))
    return fig


def _frontier(p):
    fig = go.Figure()
    for m in p.space.materials:
        items = [(i,d) for i,d in enumerate(p.ranked,1) if d.stock == m]
        if items:
            fig.add_scatter(x=[x.row.mass_kg for _,x in items],y=[x.row.deflection_mm for _,x in items],
                            text=[f"第 {i} 名 · {d.section.kind} {d.section.size}" for i,d in items],
                            name=m.name,mode="markers",opacity=.72,
                            hovertemplate="%{text}<br>%{x:.6g} kg · %{y:.6g} mm<extra></extra>")
    items = sorted((d for d in p.ranked if d.efficient),key=lambda x:x.mass)
    fig.add_scatter(x=[d.row.mass_kg for d in items],y=[d.row.deflection_mm for d in items],
                    name="非支配边界",mode="lines",line=dict(color="#128c81",width=2),hoverinfo="skip")
    fig.add_scatter(x=[p.winner.row.mass_kg],y=[p.winner.row.deflection_mm],name="首选",mode="markers",
                    marker=dict(symbol="star",size=15,color="#ed8b27"),hoverinfo="skip")
    fig.update_layout(height=330,xaxis_title="质量（kg）",yaxis_title="下挠（mm）",
                      margin=dict(l=10,r=15,t=20,b=15),legend=dict(orientation="h"))
    return fig


def _fine(p):
    s = st.session_state
    requested = s.pop("joint_fine_request",False)
    if p.search.step==.1:
        st.caption("当前已按 0.1 mm 全量枚举。")
        return
    if st.button("精细搜索至 0.1 mm",key="joint_refine",
                 help="保留材料、截面、宽度、厚度与全部限制。只加密高度或外径，搜索最轻与下挠最小两项。") or requested:
        with st.spinner("正在复算各组尺寸边界…"):
            try:
                s.joint_fine = refine(p)
            except ValueError as exc:
                st.warning(str(exc))
                return
    f = s.get("joint_fine")
    if not f:
        return
    with st.container(border=True):
        st.markdown("**细化高度或外径 · 0.1 mm**")
        st.caption(f"原限制不变，网格共 {f.total:,} 项。二分查找复算 {f.evaluated:,} 项，"
                   f"按各组边界统计 {f.valid:,} 项入围。仅比较两端目标，原排名和下载保留。")
        if not f.light:
            st.write("加密尺寸后仍无解，未放宽限制。")
            return
        for key,title,item in (("light","质量最小",f.light),("stiff","下挠最小",f.stiff)):
            st.write(f"{title} · {item.size}，{measures(item)}，最小下挠余量约 {p.margin(item):.6g} mm。")
            if p.winner:
                st.caption("精细方案"+contrast(item,p.winner))
            st.button(f"单独查看{title}方案",key=f"fine_{key}",on_click=open_fine,args=(key,))


def _readout(p,answer):
    s = st.session_state
    st.divider()
    st.caption(f"本轮枚举 {p.total:,} 项　 /　 入围 {len(p.ranked):,} 项　 /　 {conditions(p)}")
    if p.space.checks.extra or p.space.checks.combinations:
        st.caption("所有工况均须满足各自下挠目标。排序用最大下挠，汇总弯曲正应力取各工况的最大值。")
    picked = 0
    if p.winner:
        d = p.winner
        tip_label = "下挠"
        bending = ""
        if p.space.checks.extra or p.space.checks.combinations:
            peak = max(d.responses, key=lambda r: r.tip)
            tip_label = f"最大下挠 · {peak.title}（限 {peak.target:.7g} mm）"
        if p.space.checks.factor is not None:
            weakest = min(d.responses, key=lambda r: r.factor)
            bending = (f'<div><small>最低弯曲安全系数 · {weakest.title}</small>'
                       f'<b>{weakest.factor:.7g}</b></div>')
        st.html(f'<div class="j-lead"><div><small>本轮首选 · {p.search.priority}</small><b>{d.size}</b></div>'
                f'<div><small>质量</small><b>{d.mass:.7g} kg</b></div>'
                f'<div><small>{tip_label}</small><b>{d.tip:.7g} mm</b></div>{bending}</div>')
    else:
        st.warning("本轮没有满足全部约束的方案。")
    for line in answer.paragraphs:
        st.write(line)
    st.caption(answer.origin)
    if p.winner:
        rows = [{"名次":i,"材料":x.stock.name,"截面":x.section.kind,"尺寸":x.section.size,
                 "质量 kg":x.row.mass_kg,"下挠 mm":x.row.deflection_mm,"弯曲应力 MPa":x.row.stress_mpa,
                 "非支配":"是" if x.efficient else "否","折中损失":format(x.loss,".6g")}
                for i,x in enumerate(p.shortlist,1)]
        st.dataframe(rows,hide_index=True,width="stretch",height=min(330,40+len(rows)*35))
        if len(p.ranked)<p.search.count:
            st.caption("入围项不足指定数量，已列出全部入围项。")
        picked = st.selectbox("查看入围方案",range(len(p.ranked)),key="joint_rank",
                              format_func=lambda i:f"第 {i+1} 名 · {p.ranked[i].size}")
        d = p.ranked[picked]
        if picked:
            st.info("查看项"+contrast(d,p.winner))
        try:
            a,b = st.columns([1,1.9],vertical_alignment="center")
            svg = b64encode(diagram(d.section).encode("utf-8")).decode("ascii")
            a.html('<div class="j-section"><img alt="查看项的截面尺寸图" '
                   f'style="width:100%;display:block;max-width:340px;margin:auto" src="data:image/svg+xml;base64,{svg}"></div>')
            b.plotly_chart(_model(d,p.duty.length),key="joint_mesh",config={"displaylogo":False})
            st.caption("截面按真实比例绘制。三维模型沿梁长单独缩放，可拖动旋转。下载模型按实际尺寸，单位 mm。")
            profile,solid = dxf(d.section),stl(d.section,p.duty.length)
        except ValueError as exc:
            st.warning(str(exc))
            profile = solid = None
        st.write(f"查看项　{measures(d)}。面积 {d.area:.7g} mm²，水平轴二次矩 {d.inertia:.7g} mm⁴，"
                 f"固定端弯曲正应力 {d.row.stress_mpa:.7g} MPa。")
        load_view.result(p,d)
        if d.section.opening:
            st.caption(f"理想直管内可通过直径 {d.section.opening:.8g} mm 的圆，未计圆角、装配间隙与制造误差。")
        with st.expander("只换一种材料或改变截面，会有什么变化？"):
            lines = substitutions(p,d)
            for line in lines or ["当前范围缺少可直接对照的方案，请扩展材料或尺寸范围。"]:
                st.write(line)
        with st.expander("比较目标与质量、下挠的取舍"):
            for goal,x in p.alternatives().items():
                st.write(f"{goal} · {x.size}，{measures(x)}。")
            st.plotly_chart(_frontier(p),key="joint_frontier",config={"displaylogo":False})
            st.caption("横轴越靠左越轻，纵轴越靠下越刚。非支配表示没有其他入围项在两项指标都不差的前提下，至少一项更好。")
        if solid:
            with st.container(horizontal=True):
                suffix = str(picked+1)
                st.download_button("下载查看项截面 DXF",profile,f"section-{suffix}.dxf","application/dxf",
                                   key="j_dxf",on_click="ignore")
                st.download_button("下载查看项实体 STL",solid,f"beam-{suffix}.stl","model/stl",
                                   key="j_stl",on_click="ignore")
            if d.section.kind in CIRCULAR:
                st.caption(f"截面文件采用解析圆，三维显示与 STL 用 {SEGMENTS} 段逼近圆周。力学计算使用圆形公式。")
    else:
        for note in p.next_steps():
            if not any(note in line for line in answer.paragraphs):
                st.write(note)
    _fine(p)
    with st.expander("各材料与截面的入围情况"):
        headers = ("材料","截面","入围 / 枚举","组内首选的总名次","尺寸","质量 kg","下挠 mm")
        st.dataframe([dict(zip(headers,row,strict=True)) for row in group_rows(p)],hide_index=True,width="stretch")
    with st.expander("查看筛选规则与排除项"):
        st.write(basis(p))
        excluded = [{k: v if v != "" else None for k,v in zip(FIELDS,r,strict=True)}
                    for r in records(p) if r[0]==""]
        if excluded:
            st.dataframe(excluded,hide_index=True,width="stretch",height=min(310,40+35*len(excluded)))
        else:
            st.caption("无排除项。")
    with st.container(horizontal=True):
        st.download_button("下载联合选型单",html_bytes(p,picked),"joint-selection.html","text/html",
                           key="j_html",on_click="ignore")
        st.download_button("下载联合选型全表",csv_bytes(p),"joint-options.csv","text/csv",
                           key="j_csv",on_click="ignore")
    st.caption(p.note)


def panel(duty,snapshot,feedback,load_demo):
    s = st.session_state
    with st.container(key="joint",border=True):
        with st.container(horizontal=True,vertical_alignment="center"):
            st.markdown("### 材料、截面与尺寸")
            st.button("载入三工况教学示例",key="joint_demo",on_click=load_demo,
                      help="替换当前工况与选型条件，使用假设的自定材料。需再次核对。")
            st.button("载入同时加载示例",key="joint_combo_demo",on_click=load_demo,args=(True,),
                      help="替换表单，在三工况教学示例上增加两个同时加载组合。")
        st.caption("仅从侧栏沿用梁长、端力和原下挠上限。宽度、厚度、材料和高度范围按下方条件独立选型。")
        if duty:
            st.write(f"梁长 {num(duty.length)} mm　·　端部向下 {num(duty.force)} N　·　原下挠上限 {num(duty.limit)} mm")
        if s.get("joint_question"):
            st.text("选型要求 · "+s.joint_question)
        if s.get("joint_error"):
            st.warning(s.joint_error+" 这条要求尚未采用，请重新发送或手动调整。")
        if s.get("joint_inferred"):
            st.info("本地 AI 根据口语建议了排序目标，请先核对。")
        if s.get("joint_note"):
            feedback.info(s.joint_note)
        if s.get("joint_undo"):
            st.button("撤回上次选型要求",on_click=undo,key="j_undo")
        try:
            space = _controls()
            if duty and space.checks.enabled:
                space.checks.prepare(duty,space.search)
            s.joint_space = space
            if space.size > MAX_TRIALS:
                raise ValueError(f"共 {space.size} 项，超过 {MAX_TRIALS} 项。请缩小范围或增大步长。")
        except ValueError as exc:
            clear()
            st.error(str(exc))
            return
        ready = (duty,snapshot)
        packet = s.get("joint_result")
        if packet and (packet[0] != ready or packet[1].space != space):
            clear()
        auto = s.pop("joint_auto",None)
        if not duty:
            st.info("请核对工况并补齐梁长、端力和原下挠上限。无需预填候选高度或材料物性。")
            return
        st.caption(f"将逐项计算 {space.size:,} 个组合，全部上限含等号。可以问「为什么不选铝合金」或「比较第1和第3名」，也能发「细化尺寸」。")
        if st.button("确认并联合选型",key="joint_generate",type="primary",disabled=bool(s.get("joint_error"))) or auto == ready:
            restore_index = s.pop("joint_restore",0)
            clear()
            with st.spinner("正在计算截面特性、验证约束并核对推荐理由…",show_time=True):
                try:
                    plan = optimize(duty,space)
                except ValueError as exc:
                    st.error(str(exc))
                    return
                use_ai = s.get("dialog_ai",False) and local_llm.installed()
                answer = explain(plan,s.get("joint_question",""),use_ai=use_ai)
            s.joint_result = ready,plan,answer
            if plan.ranked:
                s.joint_rank = restore_index if restore_index < len(plan.ranked) else 0
            feedback.caption(f"本轮共 {plan.total} 项，{len(plan.ranked)} 项入围。"
                             + (f"首选 {plan.winner.size}。" if plan.winner else "没有满足条件的组合。"))
        if "joint_result" in s:
            with st.container(key="joint_results"):
                _readout(*s.joint_result[1:])
