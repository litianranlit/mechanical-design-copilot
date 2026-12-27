"""已确认结果的只读提问与高度试算界面。"""
import streamlit as st

from advisor import Goal, LIGHT, MODES, RESERVE, STEPS, height, num, review_design
from design_ai import explain
from design_query import answer_query
import local_llm


def forget_advice():
    state = st.session_state
    for key in ("study_chat", "study_note", "study_panel", "study_current"):
        state.pop(key, None)
    state.reset_study = True


def ask(text):
    state = st.session_state
    state.pop("study_note", None)
    if not state.get("confirmed") or "study_current" not in state:
        state.study_note = "请先核对表单并确认计算，再提问。你的输入已保留。"
        return
    previous = state.get("study_chat", [])
    selected, panel_goal = state.study_current
    last = previous[-1][1] if previous else None
    pair = None if not last else (last.first.height_mm, last.second.height_mm if last.second else None)
    try:
        review = answer_query(text, state.previous, last.goal if last else panel_goal, selected, pair)
    except ValueError as exc:
        state.study_note = str(exc)
        return
    use_ai = state.get("dialog_ai", False) and local_llm.installed()
    with st.spinner("核对原题、候选差异与试算结果…", show_time=True):
        reply = explain(review, text, use_ai=use_ai)
    # 提问只同步探索目标。表单、当前查看项、报告与原题的推荐都保持不变。
    state.study_mode = review.goal.mode
    state.study_cap = review.goal.budget
    if review.goal.mode == RESERVE:
        state.study_reserve = review.goal.reserve
    state.study_current = selected, review.goal
    if review.second and selected in (review.first.height_mm, review.second.height_mm):
        other = review.second if selected == review.first.height_mm else review.first
        state[f"study_peer_{state.rev}_{selected}"] = other.height_mm
    state.study_chat = (previous + [(text, review, reply)])[-4:]


def _trial(review, apply, prefix, snapshot):
    row = review.trial
    if not row:
        return
    st.markdown(f"**试算高度 {height(row)}**　质量 {num(row.mass_kg)} kg　·　下挠约 {row.deflection_mm:.7g} mm"
                f"　·　最大弯曲正应力约 {row.stress_mpa:.6g} MPa")
    if review.can_add:
        if review.goal.mode != LIGHT or review.goal.budget is not None:
            st.caption("加入后仍按原题的挠度上限选最轻项，探索目标仅用于试算。")
        st.button(f"把 {height(row)} 加入候选", key=f"{prefix}_add", on_click=apply,
                  args=(snapshot, st.session_state.rev, review, prefix),
                  help="只修改候选高度。核对后重新计算，原挠度上限和推荐规则保持不变。")
    else:
        st.caption("已达 50 个候选。请先删去一项并重新确认。")


def _context(review):
    pair = height(review.first)
    if review.second:
        pair += " 与 " + height(review.second)
    st.caption(f"{review.goal.label()}　·　对照 {pair}　·　步长 {num(review.goal.step)} mm")


def comparison_bars(review):
    # 只绘制来自复算的数值，不把对话或模型输出拼接进 HTML。
    rows = [row for row in (review.first, review.second, review.trial) if row]
    max_mass = max(row.mass_kg for row in rows)
    max_tip = max(row.deflection_mm for row in rows)

    def bar(value, maximum, color):
        return (f'<div><span>{value:.7g}</span><div class="measure">'
                f'<div style="width:{100 * (value / maximum):.4f}%;background:{color}"></div></div></div>')

    bands = ['<div class="study-bars"><b>高度</b><b>质量 (kg)</b><b>下挠 (mm)</b><b>探索目标</b>']
    for row in rows:
        reasons = review.blockers(row)
        badge = "、".join(reasons) or "达标"
        mark = " · 试算" if row == review.trial else ""
        color = "#bf622a" if "超出质量上限" in reasons else "#3975ae"
        tip_ok = not any("挠度" in s or "余量" in s for s in reasons)
        bands.extend([f"<span>{height(row)}{mark}</span>", bar(row.mass_kg, max_mass, color),
                      bar(row.deflection_mm, max_tip, "#087970" if tip_ok else "#bf622a"),
                      f"<b>{badge}</b>"])
    return "".join(bands) + "</div>"


def chat_readout(apply, snapshot):
    state = st.session_state
    if state.get("study_note"):
        st.info(state.study_note)
        return
    messages = state.get("study_chat")
    if not messages:
        return
    if len(messages) > 1:
        with st.expander("之前的方案问答"):
            for question, review, reply in messages[:-1]:
                st.text(question)
                _context(review)
                st.text("\n".join(reply.paragraphs))
    question, review, reply = messages[-1]
    st.text(f"你 · {question}")
    _context(review)
    for line in reply.paragraphs:
        st.write(line)
    _trial(review, apply, "chat", snapshot)
    st.caption(f"{reply.origin}　·　目标已同步到设计助手，原题参数未改。仅供教学，未校核强度。")


def panel(inputs, selected, apply, snapshot):
    state = st.session_state
    if state.pop("reset_study", False):
        # 不让隐藏组件在新算例第一次显示时恢复上一题的预算或目标。
        state.study_mode = LIGHT
        state.study_cap = None
        state.study_step = 1.0
        state.study_reserve = 20
    available = local_llm.installed()
    previous = state.get("study_current")
    with st.expander("设计助手 · 解读结果、比较方案与试算新高度"):
        with st.container(key="study"):
            st.caption("固定梁长、宽度、载荷和材料，只探索截面高度。下方目标不会改动原题推荐。")
            mode = st.radio("设计目标", MODES, key="study_mode", horizontal=True)
            reserve = 0
            if mode == RESERVE:
                state.setdefault("study_reserve", 20)
                reserve = st.slider("至少预留原挠度上限的百分比", 1, 99, format="%d%%", key="study_reserve")
            left, middle, right = st.columns(3)
            budget = left.number_input("质量上限（kg，可留空）", min_value=0.0, value=None,
                                       placeholder="不限制", step=.1, format="%.6f", key="study_cap")
            step = middle.selectbox("试算高度步长（mm）", STEPS, format_func=num, key="study_step")
            other = [v for v in inputs.heights_mm if v != selected.height_mm]
            peer = right.selectbox(f"与 {height(selected)} 对照", [None, *other],
                                   format_func=lambda x: "自动选择" if x is None else f"{num(x)} mm",
                                   key=f"study_peer_{state.rev}_{selected.height_mm}", disabled=not other)
            try:
                goal = Goal(mode, reserve, budget, step)
                r = review_design(inputs, goal, focus=selected.height_mm, peer=peer)
            except ValueError as exc:
                state.pop("study_panel", None)
                state.pop("study_current", None)
                st.error(str(exc))
                return
            state.study_current = (selected.height_mm, goal)
            if previous != state.study_current:
                state.pop("study_chat", None)
                state.pop("study_note", None)
            if state.get("study_panel", (None,))[0] != r:
                state.pop("study_panel", None)
            st.markdown("**原题为什么这样选**")
            st.write(r.verdict())
            st.html(comparison_bars(r))
            st.caption("各列按所列最大值缩放。达标按精确值判定，同时考虑本次设置的质量上限和挠度目标。")
            st.write(r.pair())
            st.markdown(f"**按目标试算**　下挠目标 ≤ {r.target:.8g} mm")
            st.write(r.suggestion())
            _trial(r, apply, "panel", snapshot)
            if available and st.button("让本地 AI 解读", key="study_explain"):
                with st.spinner("Qwen3-4B 正在组织解读…", show_time=True):
                    reply = explain(r, f"{goal.label()}，请解释原题、比较这两种方案并提出优化建议。")
                    state.study_panel = r, reply
            if "study_panel" in state:
                reply = state.study_panel[1]
                st.caption(reply.origin)
                st.write("\n\n".join(reply.paragraphs))
            st.caption("试算使用从零开始的等间距高度。仅供教学，没有校核强度、稳定性和制造条件。")
