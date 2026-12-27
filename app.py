"""本地教学工具，运行 python -m streamlit run app.py。"""

from datetime import datetime, timezone

import plotly.graph_objects as go
import streamlit as st

from beam import Beam, compare
from bundle import download_files
from camera_memory import remember_camera
from demo import EXAMPLE, HEIGHTS_MM, MAX_DEFLECTION_MM, PROMPT
from intake import Inputs, LABELS, manual_value, model_request, parse_requirement, parse_supplement
from semantic import MAX_REPLY
from views import curve, geometry, section
from report import comparison_text, model_notes, precision_notes, shortfall, tradeoff
from report_check import verify_bundle

st.set_page_config(page_title="悬臂梁方案比较器", layout="wide")
st.html("""<style>
/* 编辑值尚未送到 Python 时，先在浏览器中撤下结果和下载入口。 */
[data-testid="InputInstructions"] span { display: none; }
[data-testid="InputInstructions"]:has(span)::before { content: "按回车或移开焦点提交"; }
.st-key-request [data-testid="InputInstructions"]:has(span)::before { content: "按 Ctrl + 回车或移开焦点提交"; }
body:has([data-testid="InputInstructions"] span) :is(.st-key-comparison, .st-key-review) :where(*) {
  visibility: hidden !important;
}
body:has([data-testid="InputInstructions"] span) :is(.st-key-comparison, .st-key-review)::before {
  content: "输入正在编辑，提交修改后请重新确认计算。";
  visibility: visible;
}
[data-testid="stApp"][data-test-script-state="running"] [data-testid="stDownloadButton"],
[data-stale="true"] [data-testid="stDownloadButton"] { visibility: hidden; pointer-events: none; }
/* 给异步加载的 JSON 预留宽度，避免弹层展开后按钮横向跳动。 */
[data-testid="stPopoverBody"]:has(.st-key-suggest) {
  width: min(34rem, calc(100vw - 32px));
  max-width: calc(100vw - 32px);
}
[data-testid="stPopoverBody"]:has(.st-key-suggest) [data-testid="stVerticalBlock"] {
  min-width: 0;
}
[data-testid="stMainBlockContainer"] { padding-top: 3.5rem; padding-bottom: 2rem; }
@media (max-width: 600px) {
  h1 { font-size: clamp(1.4rem, 8vw, 2.25rem) !important; }
  .st-key-request textarea { min-height: 9rem; }
}
</style>""")
st.caption("MECHANICAL DESIGN COPILOT　 /　 01　截面选型")
st.title("矩形悬臂梁方案比较")
st.write("左端固定，右端竖直向下受集中力。只按自由端挠度筛选，再比较质量。")


def select_row(table_key, index):
    st.session_state[table_key] = {"selection": {"rows": [index]}}


def ensure_selection(table_key, default_index):
    if not st.session_state[table_key]["selection"]["rows"]:
        select_row(table_key, default_index)


def select_height(picker, table_key):
    index = st.session_state[picker]
    if index is not None:
        select_row(table_key, index)


def select_point(chart_key, table_key, count):
    points = st.session_state[chart_key]["selection"]["points"]
    if len(points) == 1:
        index = points[0].get("point_index")
        if type(index) is int and 0 <= index < count:
            select_row(table_key, index)


def invalidate():
    st.session_state.confirmed = False
    st.session_state.restored = False
    st.session_state.pop("answer_error", None)
    st.session_state.pop("package_view", None)
    st.session_state.pop("package_error", None)
    st.session_state.pop("calculation_error", None)


def edit_field(key):
    invalidate()
    st.session_state.conditions = False
    st.session_state.sources[key] = "手动填写"


def edit_request():
    invalidate()
    clear_reply()


def reply_key():
    return f"tag_reply_{st.session_state.setdefault('tag_rev', 0)}"


def clear_reply():
    # 轮换组件，避免弹层关闭时浏览器把上次已用的文本再次提交。
    st.session_state.tag_rev = st.session_state.get("tag_rev", 0) + 1


def confirm_preview(snapshot):
    # 若移开输入焦点也触发了改参，只允许确认用户刚才看见的那一组。
    st.session_state.preview_snapshot = snapshot


def as_text(value):
    if isinstance(value, tuple):
        return ", ".join(map(str, value))
    return str(value)


def clear_answer():
    st.session_state.answer = ""
    st.session_state.pop("answer_error", None)


def fill_missing():
    state = st.session_state
    invalidate()
    try:
        updates = parse_supplement(state.answer, {key: state[key] for key in LABELS})
    except ValueError as exc:
        state.answer_error = str(exc)
        return
    for key, (value, source) in updates.items():
        state[key] = as_text(value)
        state.sources[key] = "追问补充 · " + source
    state.conditions = False
    clear_answer()


def load_draft(replay=False, suggest=False):
    state = st.session_state
    invalidate()
    clear_answer()
    state.parsed_text = state.request
    reply = state.get(reply_key(), "")
    clear_reply()
    model = (lambda _: reply) if replay else None
    state.draft = parse_requirement(state.request, state.get("previous"), model=model, suggest=suggest)
    state.replayed = replay
    state.conditions = False
    state.base_limit = state.previous.max_deflection_mm if state.get("previous") else None
    state.sources = {}
    for key, source in state.draft.sources.items():
        if source == "上一组":
            origin = state.previous_sources[key].removeprefix("上一组 · ")
            state.sources[key] = "上一组 · " + origin
        else:
            state.sources[key] = state.draft.origin(key)
    for key in LABELS:
        state[key] = "" if state.draft.blocked else as_text(state.draft.values.get(key, ""))


def load_example():
    state = st.session_state
    invalidate()
    clear_answer()
    state.request = PROMPT
    clear_reply()
    state.conditions = False
    state.sources = dict.fromkeys(LABELS, "示例")
    state.pop("draft", None)
    state.pop("parsed_text", None)
    for key, value in Inputs(EXAMPLE, HEIGHTS_MM, MAX_DEFLECTION_MM).values().items():
        state[key] = as_text(value)


def restore_form(inputs, sources):
    state = st.session_state
    invalidate()
    clear_answer()
    state.conditions = False
    state.pop("draft", None)
    # 原文可能曾被手动修正，不能当作这次表单的依据。
    state.request = state.parsed_text = ""
    clear_reply()
    state.sources = sources
    for key, value in inputs.values().items():
        state[key] = as_text(value)


def restore_previous():
    state = st.session_state
    restore_form(state.previous, {key: "上一组 · " + source.removeprefix("上一组 · ")
                                  for key, source in state.previous_sources.items()})
    state.restored = True


def load_package(upload_key, expected_id):
    state = st.session_state
    invalidate()
    archive = state.get(upload_key)
    if archive is None or archive.file_id != expected_id:
        state.package_error = "文件选择已更改，请核对文件名再载入。"
        return
    state.upload_rev += 1
    try:
        inputs, view, _, _, _ = verify_bundle(archive.getvalue())
    except ValueError as exc:
        state.package_error = str(exc)
        return
    # 不将外部计算书中的任意来源文字带入网页。
    restore_form(inputs, dict.fromkeys(LABELS, "下载包复算"))
    state.package_view = view


def field(key, label, default):
    st.session_state.setdefault(key, as_text(default))
    value = st.text_input(label, key=key, on_change=edit_field, args=(key,),
                          disabled=pending or bool(draft and draft.blocked))
    if pending:
        st.caption("等待重新解析")
    elif draft and draft.blocked:
        st.caption("请修改需求或恢复手动示例")
    elif not value.strip():
        st.warning(draft.issues.get(key, f"请补充{LABELS[key]}。") if draft else f"请补充{LABELS[key]}。")
    else:
        st.caption("来源 · " + st.session_state.sources.get(key, "手动填写"))
        try:
            return manual_value(key, value)
        except ValueError as exc:
            st.error(str(exc).replace("候选高度 height_mm", "候选高度"))
    return None


st.session_state.setdefault("sources", dict.fromkeys(LABELS, "示例"))
st.session_state.setdefault("request", PROMPT)
st.text_area("中文需求（离线规则解析）", key="request", height=105,
             placeholder="可直接使用侧栏参数，或输入新需求后解析。", on_change=edit_request)
actions = st.container(horizontal=True, vertical_alignment="center")
st.caption("解析会替换侧栏输入。可输入「把上一组的挠度上限改为 0.2 mm」。")
feedback = st.container()
draft = st.session_state.get("draft")
pending_reply = bool(st.session_state.get(reply_key()))
pending = pending_reply or st.session_state.request != st.session_state.get("parsed_text", PROMPT)
ready = not pending
if pending_reply:
    st.info("标注回复待核对。请在「离线标注」中回放，或点击「解析到表单」丢弃回复并使用规则。")
elif pending:
    st.info("需求已修改。请先点击「解析到表单」，或恢复手动示例。")
elif draft and draft.blocked:
    st.error(draft.blocked)
    ready = False
elif draft:
    if draft.examples:
        names = "、".join(LABELS[k] for k in draft.examples)
        st.warning(f"请核对近邻建议的{names}。相似短语可能指代不同的尺寸，参考例句见侧栏。")
    if st.session_state.get("replayed"):
        names = "、".join(LABELS[k] for k in LABELS if k in draft.assisted)
        st.info("标注回复已核对。" + (f"请重点核对模型标注的{names}。" if names else "字段与规则识别一致。"))
    if "上一组" in draft.sources.values():
        old = st.session_state.base_limit
        st.info(f"解析时沿用上一组的尺寸、载荷和材料。挠度上限从 {old} mm 改为 "
                f"{draft.values['max_deflection_mm']} mm。请核对侧栏中的最终取值。")
    for question in draft.questions:
        st.warning(question)
    if draft.questions:
        ready = st.checkbox("已核对以上问题，确认工况符合页面顶部的模型，并采用侧栏填写的各项数值",
                            key="conditions", on_change=invalidate)
    missing = [draft.issues.get(key, f"请补充{label}。") for key, label in LABELS.items()
               if not st.session_state[key].strip()]
    if missing:
        st.info("请在侧栏补齐或更正下列参数，再确认计算。")
        st.text("\n".join(missing))
        st.text_input("补充缺少的数值（只填空白项，工况变更请重新解析原文）",
                      placeholder="例如：长 60 cm，宽 20 mm，自由端向下集中力 50 N",
                      key="answer", on_change=invalidate)
        st.button("补入空白项", key="fill", on_click=fill_missing)
        if st.session_state.get("answer_error"):
            st.error(st.session_state.answer_error)


with st.sidebar:
    st.header("计算条件")
    st.caption("按回车提交单项修改，再确认整组输入。")
    length = field("length_mm", "伸出长度 L（mm）", EXAMPLE.length_mm)
    width = field("width_mm", "水平宽度 b（mm）", EXAMPLE.width_mm)
    heights = field("heights_mm", "竖直高度 h（mm），用逗号分隔", ", ".join(map(str, HEIGHTS_MM)))
    force = field("force_n", "向下集中力 F（N）", EXAMPLE.force_n)
    modulus = field("e_mpa", "弹性模量 E（MPa）", EXAMPLE.e_mpa)
    density = field("density_kg_m3", "密度 ρ（kg/m³）", EXAMPLE.density_kg_m3)
    cap = field("max_deflection_mm", "挠度上限（mm）", MAX_DEFLECTION_MM)
    invalid = [label for label, value in zip(LABELS.values(),
               (length, width, heights, force, modulus, density, cap), strict=True) if value is None]
    if invalid:
        ready = False
    if pending:
        st.caption("请先在主页面重新解析需求。")
    elif draft and draft.blocked:
        st.caption("当前需求无法计算。请更正原文，或恢复参数。")
    elif invalid:
        st.caption("待补齐或更正 · " + "、".join(invalid))
    elif not ready:
        st.caption("请在主页面核对工况并勾选确认。")
    calculate = st.button("确认并计算", key="calculate", type="primary", width="stretch", disabled=not ready)


# 同一轮查看、排序和下载共用一次成功计算。额外核对原始输入，避免丢失回调时误用上轮结果。
state = st.session_state
snapshot = (state.request, *(state[key] for key in LABELS))
preview = state.pop("preview_snapshot", None)
if ready and (calculate or preview == snapshot):
    state.pop("package_error", None)
    try:
        inputs = Inputs(Beam(length, width, force, modulus, density), heights, cap)
        results = compare(inputs.beam, inputs.heights_mm, inputs.max_deflection_mm)
    except ValueError as exc:
        invalidate()
        state.calculation_error = str(exc)
    else:
        state.pop("calculation_error", None)
        state.previous = inputs
        state.previous_sources = state.sources.copy()
        state.results = results
        state.confirmed_snapshot = snapshot
        state.confirmed_at = datetime.now(timezone.utc)
        state.rev = state.get("rev", 0) + 1
        state.confirmed = True
elif state.get("confirmed") and (not ready or state.confirmed_snapshot != snapshot):
    invalidate()

# 操作栏显示在原文下方，等本轮计算完成后再决定能否恢复。
with actions:
    st.button("解析到表单", key="parse", on_click=load_draft)
    st.button("恢复手动示例", key="reset", on_click=load_example)
    st.button("恢复上组参数", key="restore", on_click=restore_previous,
              disabled="previous" not in st.session_state,
              help="清空需求，恢复本页最近一次成功计算的七项输入。需要重新确认。")
    with st.popover("载入下载包", key="open_bundle"):
        st.caption("刷新后可从本项目的 ZIP 恢复参数和查看项。只在本机核对，载入会替换原文与表单。")
        upload_key = f"package_{st.session_state.setdefault('upload_rev', 0)}"
        uploaded = st.file_uploader("选择本项目下载的 ZIP（不超过 1 MiB）", type="zip",
                                    max_upload_size=1, key=upload_key)
        if uploaded is not None:
            st.text(f"已接收 {uploaded.name}（{uploaded.size} 字节）")
        st.button("复算并载入表单", disabled=uploaded is None, key=f"load_zip_{upload_key}",
                  on_click=load_package, args=(upload_key, uploaded.file_id if uploaded else None))
    with st.popover("离线标注", key="open_tags"):
        st.caption("近邻分类器只在本机比较短语，为规则未识别的尺寸提供建议。请核对后再计算。")
        st.button("用近邻建议解析", key="suggest", disabled=pending_reply,
                  on_click=load_draft, args=(False, True))
        st.caption("也可将请求复制给自己的本机适配器，粘贴回复后回放。")
        try:
            request = model_request(state.request)
        except ValueError as exc:
            st.caption(str(exc))
        else:
            st.code(request, language="json", wrap_lines=True, height=150)
            st.text_area("标注回复 JSON", key=reply_key(), height=105, on_change=invalidate,
                         help=f"最多 {MAX_REPLY} 字符。回放会替换侧栏，需重新确认。")
            st.button("回放到表单", key="replay", disabled=not pending_reply,
                      on_click=load_draft, args=(True,))

if state.get("package_error"):
    feedback.error(f"未载入下载包，原表单保留。{state.package_error}")
if state.get("calculation_error"):
    feedback.error(f"请核对数值与单位。{state.calculation_error}")
    st.stop()
if not state.get("confirmed"):
    if "package_view" in state:
        feedback.info("下载包复算一致。请核对侧栏和页面顶部的工况，确认后恢复查看项。修改输入会清除原选择。")
    elif state.get("restored"):
        feedback.caption("已恢复上组参数。可在侧栏继续修改，确认后重新计算。")
    if invalid and not pending and not (draft and draft.blocked):
        errors = [label for key, label in LABELS.items() if label in invalid and state[key].strip()]
        if errors or not draft:
            feedback.info("请展开侧栏更正以下参数。  \n" + "、".join(errors or invalid))
    if ready:
        with st.container(key="review", border=True):
            st.markdown("**核对计算条件**")
            st.write(f"长度 {length} mm　·　宽度 {width} mm　·　候选高度 {as_text(heights)} mm")
            st.write(f"向下载荷 {force} N　·　弹性模量 {modulus} MPa　·　密度 {density} kg/m³")
            st.write(f"自由端下挠 ≤ {cap} mm，达标后按质量选最轻项。")
            st.caption("请核对侧栏中的数值与来源。点左上角双箭头可展开侧栏修改。")
            st.button("确认以上参数并计算", key="confirm_preview", type="primary",
                      on_click=confirm_preview, args=(snapshot,))
    st.stop()

beam = state.previous.beam
limit = state.previous.max_deflection_mm
rows, best = state.results
with st.container(key="comparison"):
    eligible = {r for r in rows if beam.excess_mm(r.height_mm, limit) <= 0}
    if best:
        st.success(f"推荐高度 {best.height_mm} mm　·　质量 {best.mass_kg} kg　·　下挠 {best.deflection_mm} mm")
        alternatives = [r for r in rows if r in eligible and r != best]
        if alternatives:
            other = min(alternatives, key=lambda r: r.height_mm)
            st.write(f"改用 {other.height_mm} mm 时，" + tradeoff(beam, other, best))
        else:
            st.write("只有这一项满足挠度上限。")
    else:
        st.warning("无符合条件的方案。所有候选的下挠都超过上限。")
        st.write(shortfall(beam, rows, limit))

    for note in model_notes(beam, rows):
        st.warning(note)
    for note in precision_notes(beam, rows, limit):
        st.warning(note)

    table_key = f"results_{st.session_state.rev}"
    default_index = rows.index(best) if best else 0
    initial_index = st.session_state.get("package_view", default_index)
    left, right = st.columns([3, 2])
    with left:
        st.subheader("候选截面")
        st.caption(f"共 {len(rows)} 项，{len(eligible)} 项达标。点表头排序，勾选行首或点散点切换查看项。")
        event = st.dataframe([{"高度 (mm)": r.height_mm, "质量 (kg)": r.mass_kg,
                               "最大正应力 (MPa)": r.stress_mpa, "下挠 (mm)": r.deflection_mm,
                               "挠度": "达标" if r in eligible else "超限"} for r in rows],
                             column_config={name: st.column_config.NumberColumn(format="plain")
                                            for name in ("高度 (mm)", "质量 (kg)", "最大正应力 (MPa)", "下挠 (mm)")},
                             hide_index=True, on_select=lambda: ensure_selection(table_key, default_index),
                             selection_mode="single-row",
                             key=table_key, width="stretch",
                             selection_default={"selection": {"rows": [initial_index]}})
        indices = event["selection"]["rows"]
        # Streamlit 返回输入顺序中的行号，即使用户已点表头排序。
        current = (indices[0] if len(indices) == 1 and type(indices[0]) is int
                   and 0 <= indices[0] < len(rows) else default_index)
        selected = rows[current]
    with right:
        chart = go.Figure(go.Scatter(x=[r.mass_kg for r in rows], y=[r.deflection_mm for r in rows],
                                     text=[f"{r.height_mm} mm" for r in rows], mode="markers",
                                     marker=dict(size=[16 if r == selected else 10 for r in rows],
                                                 line=dict(width=[3 if r == selected else 0 for r in rows], color="#253951"),
                                                 color=["#087970" if r in eligible else "#c55a28" for r in rows]),
                                     customdata=[[str(r.mass_kg), str(r.deflection_mm)] for r in rows],
                                     hovertemplate="高度 %{text}<br>%{customdata[0]} kg · %{customdata[1]} mm<extra></extra>"))
        chart.add_hline(y=limit, line_dash="dash")
        chart.add_annotation(text=f"虚线 · 挠度上限 {limit} mm", x=0, y=1, xref="paper", yref="paper",
                             xanchor="left", yanchor="bottom", yshift=4, showarrow=False)
        chart.update_layout(height=240, margin=dict(t=32,b=20,l=10,r=10),
                            xaxis_title="质量 / kg", yaxis_title="下挠 / mm")
        chart_key = f"points_{st.session_state.rev}_{current}"
        st.plotly_chart(chart, key=chart_key, selection_mode="points",
                        on_select=lambda: select_point(chart_key, table_key, len(rows)))

    # 如散点重叠或触屏首次轻点只显示提示，可直接按高度切换。
    picker = f"height_picker_{st.session_state.rev}_{current}"
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader(f"当前查看　h = {selected.height_mm} mm", width="content")
        if len(rows) > 1:
            choices = dict(label="按高度切换查看项", options=range(len(rows)),
                           format_func=lambda i: f"{rows[i].height_mm} mm",
                           key=picker, on_change=select_height, args=(picker, table_key),
                           label_visibility="collapsed")
            if len(rows) <= 5:
                st.pills(**choices, default=current, required=True)
            else:
                st.selectbox(**choices, index=current, width=180)
        if not indices or current != default_index:
            st.button("返回推荐项" if best else "返回首项", key="return_default",
                      on_click=select_row, args=(table_key, default_index))
    st.caption(f"质量 {selected.mass_kg} kg　·　最大弯曲正应力 {selected.stress_mpa} MPa")
    comparison = comparison_text(beam, selected, limit)
    if selected not in eligible:
        st.write(f"{comparison}，超出上限，不能入选。")
    elif selected != best:
        st.write(f"{comparison}，满足要求。"
                 "与推荐项相比，" + tradeoff(beam, selected, best))
    else:
        st.write(f"{comparison}，满足要求且质量最小。")
    model, plot = st.columns(2)
    with model:
        view = st.segmented_control("查看方向", ["轴测", "正视", "截面", "自定义"], default="轴测",
                                    key="view", required=True)
        st.caption(f"X 长 {beam.length_mm}、Y 宽 {beam.width_mm}、Z 高 {selected.height_mm} mm。橙色箭头沿 −Z。")
        dimensions = [beam.length_mm, beam.width_mm, *(r.height_mm for r in rows)]
        camera_data = None
        if view != "截面" and (min(dimensions) < 2**-126 or max(dimensions) > 2**127):
            st.warning("尺寸超出三维显示的单精度范围。请核对单位，可继续查看表格和下载计算书。")
        elif view == "截面":
            st.caption("从自由端看向固定端，水平和竖直坐标等比例。")
            st.plotly_chart(section(beam, selected))
        else:
            angles = None
            if view == "自定义":
                az, el = st.session_state.get("saved_angles", (30, 20))
                horizontal, vertical = st.columns(2)
                angles = (
                    horizontal.slider("方位角", -180, 180, az, format="%d°", key="azimuth"),
                    vertical.slider("仰角", -85, 85, el, format="%d°", key="elevation"),
                )
                st.session_state.saved_angles = angles
                st.caption("两个角度为 0° 时是正视，方位角从 −Y 朝 +X 转。拖动后切换高度保留视角，调整滑块会重新定位。")
            overlay = st.toggle("叠加变形中线", key="overlay")
            model_fig = geometry(beam, selected, overlay=overlay, candidates=rows,
                                 front=view == "正视", angles=angles)
            if overlay:
                st.caption(f"紫线全组共用倍率，竖向{model_fig.data[-1].name}。实体和 STEP 保持原尺寸。")
            revision = f"{state.rev}-{view}-{angles}"
            scene = f"{revision}-{current}-{overlay}"
            model_fig.update_layout(meta={"beamScene": scene})
            camera_data = dict(revision=revision, scene=scene)
            st.plotly_chart(model_fig)
        remember_camera(key="camera_memory", data=camera_data)
    with plot:
        st.caption("实际竖向位移，向下为负。横纵轴独立缩放，数值未放大。")
        st.write(f"自由端位移　−{selected.deflection_mm} mm")
        st.plotly_chart(curve(beam, selected, best))
    st.divider()
    status = "挠度达标" if selected in eligible else "挠度超限，仅供比较"
    st.caption(f"下载查看项 · h = {selected.height_mm} mm（{status}）　｜　"
               + (f"推荐 {best.height_mm} mm" if best else "无符合条件的方案")
               + "　｜　计算书含全表，STEP 为未变形实体，CSV 为实际位移。")
    html, csv_data, step, archive = download_files(
        state.previous, rows, best, selected, state.previous_sources, state.confirmed_at)
    downloads = st.columns([1, 1.3, 1, 1])
    downloads[0].download_button("下载 HTML 计算书", html,
                                 file_name="beam-report.html", mime="text/html", on_click="ignore", width="stretch")
    if step is not None:
        downloads[1].download_button("下载当前查看项 STEP（实验）", step,
                                     file_name=f"beam-h{selected.height_mm}mm.step", mime="model/step",
                                     on_click="ignore", width="stretch")
    else:
        downloads[1].caption("尺寸小于或等于导出精度，或体积超出核对范围，无法生成 STEP。ZIP 仅含 HTML 与 CSV。")
    downloads[2].download_button("下载位移曲线 CSV", csv_data,
                                 file_name=f"curve-h{selected.height_mm}mm.csv", mime="text/csv",
                                 on_click="ignore", width="stretch")
    downloads[3].download_button("打包下载 ZIP", archive,
                                 file_name=f"beam-h{selected.height_mm}mm-limit{limit}mm.zip",
                                 mime="application/zip", type="primary", on_click="ignore", width="stretch")
    st.caption("仅供教学。采用小挠度 Euler–Bernoulli 模型，忽略自重、剪切和连接局部效应。未校核强度。")
