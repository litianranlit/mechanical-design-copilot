"""多方案生成页面。确认的计算条件、搜索偏好与正式对照表各自独立。"""
import re
import streamlit as st
import plotly.graph_objects as go

from advisor import STIFF as ADVISOR_STIFF, STEPS, num
from intake import HEIGHTS, WIDTH, LABELS, manual_value
import local_llm
from plan_explain import baseline, contrast, criteria, explain_plan, rule
from plan_report import plan_csv, range_text, report_html
from plan_request import parse, ordinal
from planner import Search, BALANCED, STIFF, LIGHT, PRIORITIES, generate


def clear_result():
    for key in ("plan_result", "plan_run", "plan_error", "plan_message", "plan_selection"):
        st.session_state.pop(key, None)


def reset(*, new=False):
    state = st.session_state
    error = state.get("plan_error")
    clear_result()
    state.pop("plan_ready", None)
    if error and not new:
        state.plan_error = error
    if new:
        for key in ("plan_initial", "plan_search", "plan_from_ai", "plan_question", "plan_open", "plan_started"):
            state.pop(key, None)
        state.plan_initial = Search()


def _settings(search):
    s = st.session_state
    s.plan_priority = search.priority
    s.plan_count = search.count
    s.plan_step = search.step
    s.plan_reserve = search.reserve
    s.plan_budget = num(search.budget) if search.budget is not None else ""
    s.plan_tip = num(search.tip_cap) if search.tip_cap is not None else ""
    s.plan_widths = ", ".join(map(num, search.widths))
    s.plan_min = num(search.lower) if search.lower is not None else ""
    s.plan_max = num(search.upper) if search.upper is not None else ""


def _changed():
    clear_result()
    st.session_state.plan_started = True
    for key in ("plan_from_ai", "plan_question", "plan_search"):
        st.session_state.pop(key, None)


def answer_rank_question(text):
    s = st.session_state
    t = re.sub(r"[\s?？。]", "", text)
    packet = s.get("plan_result")
    if not packet:
        return False
    plan = packet[1]
    if re.fullmatch(r"(?:为什么|为何|怎么)(?:这样选|选这个|推荐这个|推荐|排序|排名|这样排)|解释推荐理由|为什么没有入围", t):
        s.plan_message = " ".join(packet[2].paragraphs)
        return True
    if not re.search(r"第[一二三四五六七八九十\d]+.*名", t):
        return False
    # 若同一句还要求修改或另加限制，不能在旧条件下作答。
    if not re.fullmatch(r"(?:请|比较|对比|解释|为什么|为何|选|推荐|看看|第|名|和|与|、|有何区别|差多少|怎么样|哪个更好|[一二三四五六七八九十\d])+", t):
        s.plan_message = "请单独问排名，例如「比较第1和第3名」。修改要求请另发一条。"
        return True
    tokens = re.findall(r"\d+|[一二三四五六七八九十]+", t)
    try:
        indices = [ordinal(n)-1 for n in tokens]
    except ValueError as exc:
        s.plan_message = str(exc)
        return True
    if not 1 <= len(indices) <= 2 or any(not 0 <= i < len(plan.ranked) for i in indices):
        s.plan_message = f"本轮有 {len(plan.ranked)} 项入围。请核对名次，每次最多比较两项。"
        return True
    i = indices[0]
    s.plan_selection = i
    if indices == [0]:
        s.plan_message = " ".join(packet[2].paragraphs)
    else:
        j = indices[1] if len(indices) == 2 else 0
        first, other = plan.ranked[i], plan.ranked[j]
        s.plan_message = (f"第 {i+1} 名 {first.size}，" + contrast(first, other) + rule(plan)
                          if i != j else "请指定两个不同的名次。")
    return True


def prepare(text, *, fresh=False, use_ai=False):
    state = st.session_state
    confirmed = not fresh and (state.get("confirmed") or "plan_result" in state)
    clear_result()
    state.plan_open = True
    state.plan_question = text
    state.pop("plan_from_ai", None)
    state.pop("study_note", None)
    state.pop("study_chat", None)
    previous = Search() if fresh else state.get("plan_search", Search())
    if not fresh and state.get("study_current") and not state.get("plan_started"):
        goal = state.study_current[1]
        previous = Search(STIFF if goal.mode == ADVISOR_STIFF else LIGHT, goal.budget, goal.reserve, step=goal.step)
    try:
        intent = parse(text, previous, use_ai=use_ai)
    except ValueError as exc:
        state.plan_error = str(exc)
        return
    state.plan_initial = intent.search
    state.plan_started = True
    state.plan_from_ai = intent.inferred
    if confirmed and "plan_ready" in state and not intent.inferred:
        state.plan_run = state.plan_ready
    else:
        state.plan_message = ("模型已建议排序目标，请核对后确认生成。" if intent.inferred else
                              "已整理生成条件。请核对梁参数和搜索范围，再确认生成。")


def _selection():
    s = st.session_state
    def optional(value, label):
        try:
            return manual_value(WIDTH, value) if value.strip() else None
        except ValueError as exc:
            detail = str(exc).replace(LABELS[WIDTH], label)
            raise ValueError(detail if label in detail else f"{label}填写有误。{detail}") from exc

    try:
        widths = manual_value(HEIGHTS, s.plan_widths) if s.plan_widths.strip() else ()
    except ValueError as exc:
        raise ValueError(str(exc).replace("候选高度 height_mm", "宽度").replace("高度", "宽度")) from exc
    return Search(s.plan_priority, optional(s.plan_budget, "质量上限（kg）"), s.plan_reserve, widths,
                  optional(s.plan_min, "高度下界"), optional(s.plan_max, "高度上界"), s.plan_step,
                  s.plan_count, optional(s.plan_tip, "本轮下挠上限（mm）"))


def _controls(beam):
    s = st.session_state
    if "plan_initial" in s:
        _settings(s.pop("plan_initial"))
    elif "plan_priority" not in s:
        _settings(s.get("plan_search", Search()))
    st.radio("排序目标", PRIORITIES, key="plan_priority", horizontal=True, on_change=_changed)
    left, tip, mid, right, end = st.columns(5)
    left.text_input("质量上限（kg）", key="plan_budget", placeholder="不限制", on_change=_changed)
    tip.text_input("本轮下挠上限（mm）", key="plan_tip", placeholder="沿用原题", on_change=_changed,
                   help="只能收紧原题。与余量同时设置时取更严格的值。")
    mid.number_input("挠度余量（%）", 0, 99, key="plan_reserve", on_change=_changed)
    right.selectbox("高度步长（mm）", STEPS, key="plan_step", format_func=num, on_change=_changed)
    end.number_input("展示前几项", 1, 20, key="plan_count", on_change=_changed)
    widths, lo, hi = st.columns([2, 1, 1])
    widths.text_input("可选宽度（mm，用逗号分隔）", key="plan_widths",
                      placeholder=f"留空只用原宽 {num(beam.width_mm)} mm", on_change=_changed)
    lo.text_input("最低高度（mm）", key="plan_min", placeholder="自动", on_change=_changed)
    hi.text_input("最高高度（mm）", key="plan_max", placeholder="自动", on_change=_changed)
    st.caption("高度留空时，按每种宽度从满足下挠目标的最低一档向下取最多 5 档、向上取 12 档。"
               "手填范围从下界按步长递增，不超过上界。最多 12 种宽度、2,000 项。")
    return _selection()


def _table(p, selected):
    balanced = p.search.priority == BALANCED
    head = "<th>相对损失</th>" if balanced else ""
    parts = ['<div class="choices"><table><thead><tr><th>名次</th><th>宽 × 高 (mm)</th>'
             '<th>质量 (kg)</th><th>下挠 (mm)</th><th>正应力 (MPa)</th>' + head + '</tr></thead><tbody>']
    for n, item in enumerate(p.shortlist, 1):
        flag = " ◆" if item.efficient else ""
        loss = f"<td>{100*item.loss:.4g}%</td>" if balanced else ""
        current = str(n == selected + 1).lower()
        parts.append(f'<tr aria-current="{current}"><td>{n}{flag}</td><td>{item.size.removesuffix(" mm")}</td>'
                     f'<td>{item.mass:.7g}</td><td>{item.tip:.7g}</td>'
                     f'<td>{item.row.stress_mpa:.6g}</td>{loss}</tr>')
    return "".join(parts) + "</tbody></table></div>"


_STYLE = """<style>
.st-key-planner {border-top:3px solid #087970;padding-top:.35rem}
.plan-summary {background:linear-gradient(105deg,#123f4f,#146769);color:#fff;padding:1.15rem 1.3rem;
  border-radius:12px;display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap}
.plan-summary div {display:grid;gap:.1rem}.plan-summary span {font-size:.88rem;color:#d4edeb}
.plan-summary b {font-size:1.24rem;font-weight:600;font-variant-numeric:tabular-nums}
.plan-summary div:first-child b {font-size:1.5rem}
.choices {overflow:auto;max-height:21rem;border:1px solid #81989945;border-radius:10px}
.choices table {width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
.choices td,.choices th {font-size:.88rem;border:0;text-align:right;padding:.53rem .6rem;white-space:nowrap}
.choices th {background:#7895a317;font-weight:500}
.choices tbody tr:first-child {font-weight:bold}
.choices tbody tr[aria-current="true"] {background:#08998020}
.choices tbody tr+tr {border-top:1px solid #7c97972b}
.choices td:first-child,.choices th:first-child {text-align:left}
@media(max-width:700px){.choices td,.choices th{font-size:.79rem;padding:.5rem .4rem}
.plan-summary{padding:.8rem}.plan-summary b {font-size:1rem}}
</style>"""


def _summary(p):
    item = p.winner
    size = item.size if item else "无符合项"
    fields = [("推荐截面 · 宽 × 高", size)]
    if item:
        fields += [("质量", f"{item.mass:.7g} kg"), ("自由端下挠", f"{item.tip:.7g} mm")]
    fields.append(("入围 / 已验证", f"{len(p.ranked)} / {p.total}"))
    return '<div class="plan-summary">' + "".join(
        f"<div><span>{k}</span><b>{v}</b></div>" for k, v in fields) + "</div>"


def tradeoff_plot(p, selected):
    """展示所有达标设计，连线只用于识别相互取舍的离散点。"""
    fig = go.Figure()
    options = list(enumerate(p.ranked))
    for flag, color, label in ((False, "#8595a5", "其他入围"), (True, "#087970", "前沿")):
        pairs = sorted(((n, d) for n, d in options if d.efficient == flag), key=lambda x: x[1].mass)
        if not pairs:
            continue
        fig.add_trace(go.Scatter(
            x=[item.row.mass_kg for _, item in pairs], y=[item.row.deflection_mm for _, item in pairs],
            name=label, mode="markers+lines" if flag else "markers",
            marker=dict(color=color, size=9, symbol="diamond" if flag else "circle"),
            line=dict(color=color, width=1.4, dash="dot"),
            text=[f"第 {i+1} 名 · {item.size}" for i, item in pairs],
            hovertemplate="%{text}<br>%{x:.7g} kg · %{y:.7g} mm<extra></extra>"))
    item = p.ranked[selected]
    fig.add_trace(go.Scatter(x=[item.row.mass_kg], y=[item.row.deflection_mm],
                             name=f"第 {selected+1} 名", mode="markers", hoverinfo="skip",
                             marker=dict(color="#da7635", size=17, symbol="circle-open", line_width=3)))
    fig.update_layout(height=250, margin=dict(l=5, r=12, t=4, b=0),
                      legend=dict(orientation="h", x=0, y=1.03, yanchor="bottom", font_size=11),
                      xaxis_title="质量 / kg", yaxis_title="下挠 / mm")
    return fig


def _readout(p, reply, apply, snapshot):
    s = st.session_state
    st.html(_STYLE + _summary(p))
    st.caption(criteria(p) + "。按十进制输入判定，仅在下列范围排序。")
    st.write(" ".join(reply.paragraphs))
    st.caption(reply.origin + "　·　" + range_text(p))
    if s.get("confirmed"):
        st.write(baseline(p, s.results[1]))
    if p.ranked:
        n = len(p.shortlist)
        selected = s.get("plan_selection", 0)
        table, graph = st.columns([1.45, 1])
        table.html(_table(p, selected))
        graph.plotly_chart(tradeoff_plot(p, selected), key=f"plan_plot_{s.plan_version}", config={"displayModeBar": False})
        st.caption(f"表中展示前 {n} 项，图中包含全部入围项。◆ 标记取舍前沿，即无法在不增加另一项的前提下继续减轻质量或减小下挠。"
                   "越靠左越轻，越靠下刚度越高。橙圈标记正在查看的名次。"
                   + ("达标项不足请求数量，未用超限项补齐。" if n < p.search.count else ""))
        with st.container(horizontal=True, vertical_alignment="bottom"):
            rank = st.selectbox("在全部入围项中查看或采用", range(len(p.ranked)), key="plan_selection", width=270,
                                format_func=lambda i: f"第 {i + 1} 名 · {p.ranked[i].size}")
            choice = p.ranked[rank]
            st.button(f"采用 {choice.size}", key="plan_use", on_click=apply,
                      args=(snapshot, s.plan_version, rank), type="primary",
                      help="用所选宽度和单个高度替换表单中的宽度和候选列表，保留原挠度上限。可撤回。")
        if rank:
            st.write(f"第 {rank+1} 名" + contrast(choice, p.winner))
        if len(p.ranked) > 1:
            parts = [f"{goal}选 {d.size}" for goal, d in p.alternatives().items()]
            st.caption("同样的约束下，" + "，".join(parts) + "。")
        st.caption("采用会替换宽度和候选高度列表，可撤回。再次确认后查看三维模型和正式计算书。")
    with st.expander("查看筛选规则与排除记录"):
        st.write(rule(p))
        st.caption("高度或计算下挠不小于梁长的截面不参与排名。所有上限含等号。")
        if p.rejected:
            st.dataframe([{"宽 × 高": item.size, "质量 (kg)": item.row.mass_kg, "下挠 (mm)": item.row.deflection_mm,
                           "排除原因": "、".join(item.reasons)} for item in p.rejected],
                         hide_index=True, height=min(270, 40 + len(p.rejected) * 35), width="stretch")
        else:
            st.write("没有排除项。")
    with st.container(horizontal=True):
        st.download_button("下载选型决策单", report_html(p).encode(), "design-plan.html", "text/html",
                           on_click="ignore", key="plan_html")
        st.download_button("下载全部方案 CSV", plan_csv(p), "design-options.csv", "text/csv",
                           on_click="ignore", key="plan_csv")
    st.caption("决策单使用可复算的固定表述。仅供教学，应力供参考，未校核强度或制造条件。")


def panel(beam, limit, snapshot, apply, feedback, *, empty=False):
    s = st.session_state
    ready = (beam, limit, snapshot)
    s.plan_ready = ready
    if s.get("plan_error"):
        feedback.info(s.plan_error)
    elif s.get("plan_message"):
        feedback.caption(s.plan_message)
    expanded = bool(empty or s.get("plan_open"))
    with st.expander("生成多套方案 · 计算验证、筛选与推荐", expanded=expanded,
                     key="plan_expand_" + str(expanded)):
        with st.container(key="planner"):
            st.caption(f"左端固定 · 右端向下 {num(beam.force_n)} N · 梁长 {num(beam.length_mm)} mm · "
                       f"基准宽 {num(beam.width_mm)} mm · 弹性模量 {num(beam.e_mpa)} MPa · "
                       f"密度 {num(beam.density_kg_m3)} kg/m³ · 原下挠上限 {num(limit)} mm")
            if s.get("plan_question"):
                st.text("生成要求 · " + s.plan_question)
            if s.get("plan_error"):
                st.warning("这条生成要求尚未采用。请重新发送，或手动调整以下条件后生成。")
            if s.get("plan_from_ai"):
                st.info("本地 AI 根据口语推测了排序目标，请先核对。")
            try:
                search = _controls(beam)
                s.plan_search = search
            except ValueError as exc:
                s.pop("plan_result", None)
                s.pop("plan_run", None)
                s.pop("plan_search", None)
                st.error(str(exc))
                return
            packet = s.get("plan_result")
            if packet and (packet[0] != ready or packet[1].search != search):
                s.pop("plan_result", None)
            requested = s.pop("plan_run", None)
            if st.button("确认条件并生成方案", key="plan_generate", type="primary",
                         disabled=bool(s.get("plan_error"))) or requested == ready:
                clear_result()
                s.plan_version = s.get("plan_version", 0) + 1
                s.plan_started = True
                s.plan_open = True
                with st.spinner("正在逐项计算、筛选和核对推荐理由…", show_time=True):
                    try:
                        plan = generate(beam, limit, search)
                    except ValueError as exc:
                        st.error(str(exc))
                        return
                    use_ai = s.get("dialog_ai", False) and local_llm.installed()
                    answer = explain_plan(plan, s.get("plan_question", ""), use_ai=use_ai)
                    s.plan_result = (ready, plan, answer)
                s.plan_message = f"已验证 {plan.total} 项，{len(plan.ranked)} 项入围。" + (
                    f"本轮推荐 {plan.winner.size}。" if plan.winner else "没有符合条件的方案。")
                feedback.caption(s.plan_message + " 可以接着问「为什么选第一名」或「比较第1和第3名」。")
            if "plan_result" in s:
                with st.container(key="plan_results"):
                    _readout(*s.plan_result[1:], apply, snapshot)
