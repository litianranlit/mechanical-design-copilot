"""本地教学工具，运行 python -m streamlit run app.py。"""

from base64 import b64encode
from datetime import datetime, timezone

import plotly.graph_objects as go
import streamlit as st

from beam import Beam, compare, limit_steps
from bundle import download_files
from camera_memory import remember_camera
from demo import EXAMPLE, HEIGHTS_MM, MAX_DEFLECTION_MM, PROMPT, case_example
from dialogue import Dialogue, Frame, MAX_HISTORY, blank
import design_view
import plan_view
import portfolio_view
from portfolio import Duty, OWN
from portfolio_request import joint_request, split_joint, complete_opening
from portfolio_report import MARKER, verify as verify_portfolio
from plan_request import requested, split_brief
from plan_report import verify_plan_report
from design_query import is_question
from intake import (Draft, Inputs, HEIGHTS, LABELS, LIMIT, manual_value, missing_prompt, model_request,
                    parse_requirement, parse_supplement)
from semantic import MAX_REPLY
import local_llm
from views import curve, geometry, limit_table, section
from report import comparison_text, loading_diagram, model_notes, precision_notes, shortfall, tradeoff
from report_check import verify_bundle

shaft_mode = st.query_params.get("part") in ("shaft", "rotor")
st.set_page_config(page_title="轴系联算" if st.query_params.get("part") == "rotor" else
                   "阶梯传动轴设计" if shaft_mode else "悬臂梁方案比较器", layout="wide")
st.html("""<style>
/* 编辑值尚未送到 Python 时，先在浏览器中撤下结果和下载入口。 */
[data-testid="InputInstructions"] span { display: none; }
[data-testid="InputInstructions"]:has(span)::before { content: "按回车或移开焦点提交"; }
.st-key-request [data-testid="InputInstructions"]:has(span)::before { content: "按 Ctrl + 回车或移开焦点提交"; }
body:has([data-testid="InputInstructions"] span:not(.st-key-study *, .st-key-planner *)) :is(.st-key-comparison, .st-key-review) :where(*) {
  visibility: hidden !important;
}
body:has([data-testid="InputInstructions"] span:not(.st-key-study *, .st-key-planner *)) :is(.st-key-comparison, .st-key-review)::before {
  content: "输入正在编辑，提交修改后请重新确认计算。";
  visibility: visible;
}
body:has([data-testid="InputInstructions"] span:not(.st-key-study *)) .st-key-plan_results,
body:has([data-testid="InputInstructions"] span) .st-key-joint_results,
body:has([data-testid="InputInstructions"] span:not(.st-key-study *)) .st-key-plan_use {
  visibility: hidden; pointer-events: none;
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
.beam-preview { padding: .65rem; border-radius: .6rem; background: #f3f8f8; color: #294659; }
.beam-preview img { display: block; width: 100%; max-width: 660px; margin: 0 auto; }
.beam-preview small { display: block; padding: .3rem; text-align: center; line-height: 1.5; }
.st-key-thread_panel { border-top: 3px solid #087970; }
.st-key-joint { border-top: 3px solid #087970; }
.j-lead { background: linear-gradient(105deg,#113e51,#11665f); color:white; display:flex;
  gap:.9rem 1.5rem; padding:1.05rem 1.2rem; border-radius:12px; flex-wrap:wrap; justify-content:space-between }
.j-lead div { display:grid; gap:.3rem }.j-lead b { font-size:1.18rem; font-weight:600 }
.j-lead small { color:#d0f3ee; font-size:.86rem }
.st-key-thread_panel [data-testid="stText"] { white-space: pre-wrap; overflow-wrap: anywhere; }
.st-key-thread_panel [data-testid="stChatInput"] { border-radius: .7rem; }
.study-bars { display: grid; grid-template-columns: 1.3fr 2fr 2fr 1fr;
  gap: .75rem 1.25rem; align-items: center; padding: 1rem; border-radius: .65rem;
  background: #788e9f12; font-variant-numeric: tabular-nums; font-size: .94rem; }
.study-bars > * { min-width: 0; overflow-wrap: anywhere; }
.study-bars .measure { background: #809bb22b; margin-top: .2rem; }
.study-bars .measure, .study-bars .measure > div { height: .38rem; border-radius: .3rem; }
.limit-window { max-height: 18rem; overflow: auto; font-variant-numeric: tabular-nums; }
.limit-window table { width: 100%; border-collapse: collapse; font-size: .92rem; }
.limit-window :is(th,td) { padding: .55rem .7rem; text-align: right; white-space: nowrap;
  border: 0; border-bottom: 1px solid #8296a733; }
.limit-window :is(th,td):first-child { text-align: left; }
.limit-window th { position: sticky; top: 0; background: var(--st-secondary-background-color, #eef3f6);
  color: var(--st-text-color, #203749); }
.limit-window tr[aria-current="true"] { background: #0c9b8720; font-weight: 600; }
.limit-now { display: inline-block; padding: .05rem .4rem; font-size: .78rem; border-radius: 4px;
  margin-left: .3rem; color: white; background: #087970; }
@media (max-width: 600px) {
  .study-bars { gap: .5rem; font-size: .76rem; padding: .45rem; }
  h1 { font-size: clamp(1.4rem, 8vw, 2.25rem) !important; }
  .st-key-request textarea { min-height: 9rem; }
  .limit-window :is(th,td) { padding: .45rem .24rem; font-size: .8rem; white-space: normal; overflow-wrap: anywhere; }
}
</style>""")
if shaft_mode:
    import shaft_view
    shaft_view.page()
    st.stop()
with st.container(horizontal=True,vertical_alignment="center"):
    st.caption("MECHANICAL DESIGN COPILOT　 /　 01　截面选型")
    st.markdown("[打开阶梯传动轴设计 ↗](?part=shaft)　 ·　 [轴系联算与三维有限元 ↗](?part=rotor)")
st.title("悬臂梁方案比较")
st.write("左端固定，右端竖直向下受集中力。可比较实心矩形，也可以联合选择材料、截面和尺寸。")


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
    portfolio_view.clear()
    design_view.forget_advice()
    plan_view.reset()
    st.session_state.confirmed = False
    st.session_state.restored = False
    st.session_state.pop("answer_error", None)
    st.session_state.pop("package_view", None)
    st.session_state.pop("package_error", None)
    st.session_state.pop("calculation_error", None)


def edit_field(key):
    invalidate()
    st.session_state.pop("dialog", None)
    st.session_state.conditions = False
    st.session_state.sources[key] = "手动填写"


def edit_request():
    invalidate()
    portfolio_view.reset()
    plan_view.reset(new=True)
    st.session_state.pop("dialog", None)
    clear_reply()


def load_ai_example():
    st.session_state.request = PROMPT.replace("伸出", "露在夹具外面的那一段是")
    st.session_state.parsed_text = None
    edit_request()


def reply_key():
    return f"tag_reply_{st.session_state.setdefault('tag_rev', 0)}"


def clear_reply():
    # 轮换组件，避免弹层关闭时浏览器把上次已用的文本再次提交。
    st.session_state.tag_rev = st.session_state.get("tag_rev", 0) + 1


def confirm_preview(snapshot):
    # 若移开输入焦点也触发了改参，只允许确认用户刚才看见的那一组。
    st.session_state.preview_snapshot = snapshot


def preview_limit(snapshot, threshold):
    """只改上限，不绕过确认，也不覆盖同一轮刚提交的编辑。"""
    state = st.session_state
    if not state.get("confirmed") or snapshot != (state.request, *(state[k] for k in LABELS)):
        return
    restore_previous()
    state[LIMIT] = str(threshold)
    state.sources[LIMIT] = "临界上限试算"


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
    state.pop("dialog", None)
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


def load_draft(replay=False, suggest=False, local=False):
    state = st.session_state
    invalidate()
    portfolio_view.reset()
    plan_view.reset(new=True)
    state.pop("dialog", None)
    clear_answer()
    state.parsed_text = state.request
    reply = state.get(reply_key(), "")
    clear_reply()
    state.local_elapsed = None
    base, joint = (state.request, "") if replay else split_joint(state.request)
    base, instruction = (base, "") if replay or joint else split_brief(base)
    if local:
        model = local_llm.LocalModel()
        with st.spinner("正在本机加载 Qwen3-4B 并识别参数…", show_time=True):
            state.draft = parse_requirement(base, state.get("previous"), model=model)
        state.local_elapsed = model.elapsed
        if model.problem:
            state.draft.blocked = model.problem
    else:
        model = (lambda _: reply) if replay else None
        state.draft = parse_requirement(base, state.get("previous"), model=model, suggest=suggest)
    if instruction and not state.draft.blocked:
        plan_view.prepare(instruction, fresh=True, use_ai=local)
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
            if local and key in state.draft.assisted:
                state.sources[key] = local_llm.NAME + " · " + state.sources[key]
    for key in LABELS:
        state[key] = "" if state.draft.blocked else as_text(state.draft.values.get(key, ""))
    if joint and not state.draft.blocked:
        portfolio_view.prepare(joint, fresh=True, use_ai=local)


def load_example():
    state = st.session_state
    invalidate()
    portfolio_view.reset()
    plan_view.reset(new=True)
    state.pop("dialog", None)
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
    restore_values(inputs.values(), sources)


def restore_values(values, sources):
    state = st.session_state
    invalidate()
    portfolio_view.reset()
    plan_view.reset(new=True)
    state.pop("dialog", None)
    clear_answer()
    state.conditions = False
    state.pop("draft", None)
    # 原文可能曾被手动修正，不能当作这次表单的依据。
    state.request = state.parsed_text = ""
    clear_reply()
    state.sources = sources
    for key in LABELS:
        state[key] = as_text(values.get(key, ""))


def restore_previous():
    state = st.session_state
    restore_form(state.previous, {key: "上一组 · " + source.removeprefix("上一组 · ")
                                  for key, source in state.previous_sources.items()})
    state.restored = True


def load_cases_demo(combined=False):
    from demo import combined_example
    duty, space = combined_example() if combined else case_example()
    card = space.materials[0]
    values = {"length_mm": duty.length, "force_n": duty.force, LIMIT: duty.limit,
              "e_mpa": card.e_mpa, "density_kg_m3": card.density}
    restore_values(values, dict.fromkeys(values, "三工况教学示例"))
    st.session_state.joint_active = True
    st.session_state.joint_initial = space
    st.session_state.joint_note = ("已载入三个独立工况。自定材料屈服强度 50 MPa、要求系数 2 均为教学假设，"
                                   "不能用于实际选材。请核对后确认联合选型。")
    if combined:
        st.session_state.joint_note = ("已载入三个基础工况和两个同时加载组合。每一项都必须满足各自限制。"
                                       "材料强度和组合系数均为教学假设，请核对后确认联合选型。")


def load_package(upload_key, expected_id):
    state = st.session_state
    invalidate()
    archive = state.get(upload_key)
    if archive is None or archive.file_id != expected_id:
        state.package_error = "文件选择已更改，请核对文件名再载入。"
        return
    state.upload_rev += 1
    try:
        if archive.name.lower().endswith(".html"):
            if MARKER in archive.getvalue():
                joint, index = verify_portfolio(archive.getvalue())
                duty = joint.duty
                values = {"length_mm": duty.length, "force_n": duty.force, LIMIT: duty.limit}
                for card in joint.space.materials:
                    if card.name == OWN:
                        values.update(e_mpa=card.e_mpa, density_kg_m3=card.density)
                restore_values(values, dict.fromkeys(values, "联合选型单复算"))
                portfolio_view.restore(joint, index)
                return
            plan = verify_plan_report(archive.getvalue())
            # 决策单仅含原工况与搜索条件，不虚构原始候选，也不打开上传的 HTML。
            values = {**vars(plan.beam), LIMIT: plan.limit}
            restore_values(values, dict.fromkeys(values, "决策单复算"))
            state.plan_initial = plan.search
            state.plan_started = state.plan_open = True
            state.plan_message = "决策单复算一致，已恢复工况和生成条件。请核对后重新生成。"
            return
        inputs, view, _, _, _ = verify_bundle(archive.getvalue())
    except ValueError as exc:
        state.package_error = str(exc)
        return
    # 不将外部计算书中的任意来源文字带入网页。
    restore_form(inputs, dict.fromkeys(LABELS, "下载包复算"))
    state.package_view = view


def current_frame():
    state = st.session_state
    draft = state.get("draft") or Draft()
    return Frame({key: state[key] for key in LABELS}, state.sources.copy(),
                 tuple(draft.questions), draft.issues.copy())


def apply_dialogue():
    state = st.session_state
    invalidate()
    clear_answer()
    frame = state.dialog.current
    state.conditions = False
    state.local_elapsed = None
    state.replayed = False
    state.draft = Draft(questions=list(frame.questions), issues=frame.issues.copy())
    state.sources = frame.sources.copy()
    for key, value in frame.fields.items():
        state[key] = value


def start_dialogue():
    state = st.session_state
    portfolio_view.reset()
    plan_view.reset(new=True)
    state.request = state.parsed_text = ""
    clear_reply()
    state.dialog = Dialogue(blank())
    apply_dialogue()


def undo_turn():
    st.session_state.dialog.undo()
    apply_dialogue()


def add_trial(snapshot, revision, review, prefix):
    state = st.session_state
    if (not state.get("confirmed") or state.rev != revision or state.previous != review.inputs
            or snapshot != (state.request, *(state[k] for k in LABELS)) or not review.can_add):
        return
    if prefix == "chat":
        if not state.get("study_chat") or state.study_chat[-1][1] != review or state.get("study_note"):
            return
    elif state.get("study_current") != (review.first.height_mm, review.goal):
        return
    if "dialog" not in state:
        state.dialog = Dialogue(current_frame())
    state.dialog.send(f"新增候选高度 {review.trial.height_mm} mm")
    apply_dialogue()


def adopt_plan(snapshot, version, index):
    state = st.session_state
    packet = state.get("plan_result")
    if (packet is None or version != state.plan_version or packet[0] != state.get("plan_ready")
            or snapshot != (state.request, *(state[k] for k in LABELS))
            or packet[0][2] != snapshot or index != state.get("plan_selection")):
        return
    if "dialog" not in state:
        state.dialog = Dialogue(current_frame())
    state.dialog.adopt(packet[1], index)
    plan_view.reset(new=True)
    apply_dialogue()


def send_turn():
    state = st.session_state
    if (state.request != state.get("parsed_text", PROMPT) or state.get(reply_key())
            or (state.get("draft") and state.draft.blocked) or not state.get("turn_input")):
        return
    text = state.turn_input
    if state.get("joint_active") and state.get("joint_error"):
        text = complete_opening(state.get("joint_question"),text) or text
    base, joint = split_joint(text)
    active = state.get("joint_active", False)
    if not joint and active and portfolio_view.followup(text):
        return
    if not joint and joint_request(text, active=active):
        portfolio_view.prepare(text, use_ai=state.get("dialog_ai",False) and local_llm.installed())
        return
    base, instruction = (base, "") if joint else split_brief(text)
    if not joint and active and not instruction and is_question(text):
        state.joint_note = ("请问「为什么这样选」「哪个工况控制设计」或「比较第1和第3名」。"
                            "弯曲屈服筛选需填写材料强度和要求系数。未评估成本或整体安全。")
        return
    if not instruction and plan_view.answer_rank_question(text):
        return
    if not instruction and requested(text, active="plan_result" in state):
        plan_view.prepare(text, use_ai=state.get("dialog_ai", False) and local_llm.installed())
        return
    if not instruction and is_question(text):
        design_view.ask(state.turn_input)
        return
    if "dialog" not in state:
        state.dialog = Dialogue(current_frame())
    with st.spinner("正在核对本轮修改…", show_time=True):
        fresh = joint or instruction or text.lstrip().startswith(("新题：", "新题:"))
        if fresh:
            plan_view.reset(new=True)
            portfolio_view.reset()
        model = state.get("dialog_ai", False) and local_llm.installed()
        if (instruction or joint) and not base.lstrip().startswith(("新题：", "新题:")):
            base = "新题：" + base
        state.dialog.send(base, use_ai=model)
    apply_dialogue()
    if joint and not state.dialog.current.paused:
        portfolio_view.prepare(joint, fresh=True, use_ai=model)
    if instruction and not state.dialog.current.paused:
        plan_view.prepare(instruction, fresh=True, use_ai=model)


def conversation_panel(dialog, available):
    frame = dialog.current if dialog else current_frame()
    turns = dialog.turns if dialog else []
    with st.container(key="thread_panel", border=True):
        with st.container(horizontal=True, vertical_alignment="center"):
            filled = ("材料与截面联合选型" if joint_mode else "生成条件已填齐" if auto_height
                      else f"{len(LABELS) - len(frame.missing)} / 7 项已填")
            st.markdown(f"**对话修改参数**　{filled}")
            if available:
                st.toggle("本地 AI 辅助", key="dialog_ai", value=True,
                          help="明确的指令直接处理。遇到陌生的口语尺寸，才请本机 Qwen3-4B 帮忙。")
            if turns:
                st.button("撤回上句", key="undo_turn", on_click=undo_turn)
            st.button("新建对话", key="new_dialog", on_click=start_dialogue,
                      help="清空当前需求、表单和对话，逐项填写。已计算过的参数仍可用「恢复上组参数」找回。")
        if turns:
            if len(turns) > 1:
                with st.expander(f"前面的对话 · {len(turns) - 1} 轮"):
                    for turn in turns[:-1]:
                        st.text(f"第 {turn.number} 轮　{turn.user}")
                        st.text(turn.answer)
            latest = turns[-1]
            st.text(f"你 · {latest.user}")
            if joint_mode and not frame.paused:
                st.text(latest.answer.removesuffix(frame.next_question()) + "请在联合选型区核对设计要求。")
            elif st.session_state.get("confirmed"):
                st.text(latest.answer.removesuffix(frame.next_question()) + "已确认计算，可以继续修改。")
            elif auto_height and not frame.paused:
                st.text(latest.answer.removesuffix(frame.next_question()) + "可继续生成新截面，或补充已有候选。")
            else:
                st.text(latest.answer)
        elif joint_mode:
            st.write("可以指定材料、截面和尺寸，例如「钢和铝合金，矩形管和圆管，壁厚1、2 mm，质量不超过2 kg」。")
        elif auto_height:
            st.write("可直接生成新截面。若已有可选的高度，也可以发「高度 20、30、40 mm」。")
        elif frame.missing:
            st.write(frame.next_question())
        else:
            st.caption("接着当前表单改，例如「宽度改成 25 mm，载荷增加 10 N」。也可以从空白开始。")
        readout = st.container()
        if st.session_state.get("confirmed") and not joint_mode:
            st.caption("也可问「为什么这样选」「比较 30 和 40 mm」「质量不超过 3 kg，如何减小下挠？」")
        if not joint_mode:
            st.caption("试试「生成5个方案，质量不超过3 kg，刚度优先」或「联合选型，比较结构钢和铝合金的圆管」。")
        st.chat_input("修改参数、生成方案或在计算后询问结果", key="turn_input", on_submit=send_turn, max_chars=600)
        if turns:
            st.caption(f"保留最近 {MAX_HISTORY} 轮。手动改侧栏或重新解析原文会结束这段对话。")
        return readout


def field(key, label, default):
    st.session_state.setdefault(key, as_text(default))
    value = st.text_input(label, key=key, on_change=edit_field, args=(key,),
                          disabled=pending or bool(draft and draft.blocked))
    if pending:
        st.caption("等待重新解析")
    elif draft and draft.blocked:
        st.caption("请修改需求或恢复手动示例")
    elif not value.strip():
        if joint_mode and key not in ("length_mm","force_n",LIMIT):
            st.caption("联合选型可留空。选自定材料时请填写弹性模量与密度。")
        elif key == HEIGHTS and height_optional:
            st.caption("生成新方案可留空。只比较给定高度时请填写。")
        else:
            st.warning(draft.issues.get(key, missing_prompt(key)) if draft else missing_prompt(key))
    else:
        st.caption("来源 · " + st.session_state.sources.get(key, "手动填写"))
        try:
            return manual_value(key, value)
        except ValueError as exc:
            st.error(str(exc).replace("候选高度 height_mm", "候选高度"))
    return None


st.session_state.setdefault("sources", dict.fromkeys(LABELS, "示例"))
for key, default in Inputs(EXAMPLE, HEIGHTS_MM, MAX_DEFLECTION_MM).values().items():
    st.session_state.setdefault(key, as_text(default))
st.session_state.setdefault("request", PROMPT)
available = local_llm.installed()
st.text_area("中文需求（本机处理）", key="request", height=105,
             placeholder="可直接使用侧栏参数，或输入新需求后解析。", on_change=edit_request)
actions = st.container(horizontal=True, vertical_alignment="center")
st.caption("上方用于整题解析，会替换侧栏输入。只改几项，请用下方对话。")
feedback = st.container()
draft = st.session_state.get("draft")
height_optional = not draft or draft.issues.get(HEIGHTS) in (None, missing_prompt(HEIGHTS))
pending_reply = bool(st.session_state.get(reply_key()))
pending = pending_reply or st.session_state.request != st.session_state.get("parsed_text", PROMPT)
joint_mode = st.toggle("材料与截面联合选型", key="joint_active", on_change=portfolio_view.switch,
                       help="比较不同材料、实心和空心截面。关闭后返回实心矩形比较。")
ready = not pending
dialog = st.session_state.get("dialog")
dialog_slot = st.container()
if dialog and dialog.current.paused:
    ready = False
if pending_reply:
    st.info("标注回复待核对。请在「离线标注」中回放，或点击「解析到表单」丢弃回复并使用规则。")
elif pending:
    options = "「解析到表单」或「本地 AI 解析」" if available else "「解析到表单」"
    st.info(f"需求已修改。请先点击{options}，或恢复手动示例。")
elif draft and draft.blocked:
    st.error(draft.blocked)
    ready = False
elif draft:
    if st.session_state.get("local_elapsed") is not None:
        names = "、".join(LABELS[k] for k in LABELS if k in draft.assisted)
        st.info(f"{local_llm.NAME} 本机推理完成 · {st.session_state.local_elapsed:.1f} 秒。"
                + (f"请重点核对模型补识别的{names}。" if names else "未额外补入尺寸，请核对以下参数。"))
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
    missing = [draft.issues.get(key, missing_prompt(key)) for key in LABELS
               if not st.session_state[key].strip()]
    questions = [q for q in draft.questions if not joint_mode or not q.startswith("截面是否为实心矩形")]
    if questions and (joint_mode or not dialog or not missing or dialog.current.missing == [HEIGHTS]):
        for question in questions:
            st.warning(question)
        checked = st.checkbox("已核对以上问题，确认工况符合页面顶部的模型，并采用侧栏填写的各项数值",
                              key="conditions", on_change=invalidate)
        ready = ready and checked
    if joint_mode:
        missing = [draft.issues.get(k, missing_prompt(k)) for k in ("length_mm","force_n",LIMIT)
                   if not st.session_state[k].strip()]
    if missing and not dialog and missing != [missing_prompt(HEIGHTS)]:
        st.info("请补齐或更正下列参数，再确认计算。生成新方案时可留空候选高度。")
        st.text("\n".join(item for item in missing if item != missing_prompt(HEIGHTS)))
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
    auto_height = invalid == [LABELS[HEIGHTS]] and not st.session_state.heights_mm.strip() and height_optional
    can_joint = ready and all(x is not None for x in (length, force, cap))
    can_generate = ready and (not invalid or auto_height)
    if invalid:
        ready = False
    if pending:
        st.caption("请先在主页面重新解析需求。")
    elif draft and draft.blocked:
        st.caption("当前需求无法计算。请更正原文，或恢复参数。")
    elif joint_mode:
        st.caption("联合选型使用梁长、端力与原下挠上限。请在主页面核对材料和截面后计算。")
    elif auto_height:
        st.caption("现在可以生成新截面。要比较已有候选，请填写高度。")
    elif invalid:
        st.caption("待补齐或更正 · " + "、".join(invalid))
    elif dialog and dialog.current.paused:
        st.caption("请回答对话中的追问、重写本轮或撤回上句。")
    elif not ready:
        st.caption("请在主页面核对工况并勾选确认。")
    calculate = st.button("确认并计算", key="calculate", type="primary", width="stretch", disabled=not ready or joint_mode)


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
        design_view.forget_advice()
        state.rev = state.get("rev", 0) + 1
        state.confirmed = True
elif state.get("confirmed") and (not ready or state.confirmed_snapshot != snapshot):
    invalidate()

readout = None
if not pending and not (draft and draft.blocked):
    with dialog_slot:
        readout = conversation_panel(dialog, available)
        if joint_mode:
            portfolio_view.panel(Duty(length,force,cap) if can_joint else None,snapshot,readout,load_cases_demo)
        elif can_generate and not state.get("calculation_error"):
            plan_view.panel(Beam(length, width, force, modulus, density), cap, snapshot, adopt_plan,
                            readout, empty=auto_height)
        elif state.get("plan_error") or state.get("plan_question"):
            readout.info(state.get("plan_error") or "生成要求已记录，请先补齐除高度外的梁参数，并核对工况。")

# 操作栏显示在原文下方，等本轮计算完成后再决定能否恢复。
with actions:
    st.button("解析到表单", key="parse", on_click=load_draft)
    st.button("本地 AI 解析", key="local_llm", disabled=pending_reply or not available,
              on_click=load_draft, kwargs={"local": True},
              help=("调用本机 Qwen3-4B 识别数值含义。每次单独加载，完成后释放显存，需人工确认。"
                    if available else "未安装本地模型。安装方法见 docs/local-model.md，仍可用左侧按钮解析。"))
    if available:
        st.button("载入 AI 示例", key="ai_example", on_click=load_ai_example,
                  help="将原文换成口语描述，再点「本地 AI 解析」试试。")
    st.button("恢复手动示例", key="reset", on_click=load_example)
    st.button("恢复上组参数", key="restore", on_click=restore_previous,
              disabled="previous" not in st.session_state,
              help="清空需求，恢复本页最近一次成功计算的七项输入。需要重新确认。")
    with st.popover("载入下载包", key="open_bundle"):
        st.caption("ZIP 恢复原题参数和查看项。选型决策单和联合选型单恢复工况与生成条件。只在本机核对，载入会替换原文与表单。")
        upload_key = f"package_{st.session_state.setdefault('upload_rev', 0)}"
        uploaded = st.file_uploader("选择本项目的 ZIP 或选型决策单 HTML（不超过 1 MiB）", type=["zip", "html"],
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
if joint_mode:
    st.stop()
if state.get("calculation_error"):
    feedback.error(f"请核对数值与单位。{state.calculation_error}")
    st.stop()
if not state.get("confirmed"):
    if readout is not None:
        with readout:
            design_view.chat_readout(add_trial, snapshot)
    if "package_view" in state:
        feedback.info("下载包复算一致。请核对侧栏和页面顶部的工况，确认后恢复查看项。修改输入会清除原选择。")
    elif state.get("restored") and state.sources.get(LIMIT) == "临界上限试算":
        feedback.info(f"上限从 {state.previous.max_deflection_mm} mm 改为 {cap} mm。"
                      "其余参数沿用上组，确认后才会更新结果。")
    elif state.get("restored"):
        feedback.caption("已恢复上组参数。可在侧栏继续修改，确认后重新计算。")
    if invalid and not auto_height and not pending and not (draft and draft.blocked):
        errors = [label for key, label in LABELS.items() if label in invalid and state[key].strip()]
        if errors or not draft:
            feedback.info("请展开侧栏更正以下参数。  \n" + "、".join(errors or invalid))
    if ready:
        with st.container(key="review", border=True):
            details, diagram = st.columns([1, 1.2], vertical_alignment="center")
            with details:
                st.markdown("**核对计算条件**")
                st.write(f"长度 {length} mm　·　宽度 {width} mm　·　候选高度 {as_text(heights)} mm")
                st.write(f"向下载荷 {force} N　·　弹性模量 {modulus} MPa　·　密度 {density} kg/m³")
                st.write(f"自由端下挠 ≤ {cap} mm，达标后按质量选最轻项。")
            with diagram:
                # 仅画边界条件和第一项几何。确认前不求解，也不预选推荐项。
                sketch = loading_diagram(Beam(length, width, force, modulus, density), heights[0], standalone=True)
                # st.html 会移除内联 SVG。按图片加载，保留与计算书相同的几何和标注。
                image = b64encode(sketch.encode()).decode("ascii")
                st.html(f'<div class="beam-preview"><img alt="悬臂梁受力示意与首项截面" '
                        f'src="data:image/svg+xml;base64,{image}">'
                        f'<small>左端固定，右端向下受力。侧视图不按比例。<br>'
                        f'右图为首个截面，水平宽 {width} mm，竖直高 {heights[0]} mm。</small></div>')
            st.caption("请核对侧栏中的数值与来源。点左上角双箭头可展开侧栏修改。")
            st.button("确认以上参数并计算", key="confirm_preview", type="primary",
                      on_click=confirm_preview, args=(snapshot,))
    st.stop()

beam = state.previous.beam
limit = state.previous.max_deflection_mm
rows, best = state.results
with st.container(key="comparison"):
    if "plan_result" in state:
        st.subheader("原题候选 · 按挠度达标后质量最轻选择")
        st.caption("下方图表和计算书沿用原题。要查看新截面的三维模型，请先在上方采用方案并重新确认。")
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
    design_view.panel(state.previous, selected, add_trial, snapshot)
    if readout is not None:
        with readout:
            design_view.chat_readout(add_trial, snapshot)
    with st.expander("改变挠度上限，哪种截面最轻？"):
        steps = limit_steps(beam, rows)
        st.caption(f"当前上限 d = {limit} mm。放宽上限不会改变各截面的下挠和质量，但可能让更轻的截面达标。")
        st.html(limit_table(steps, limit))
        if steps:
            st.caption("把临界值带回表单，核对后再计算。若显示的下挠略小于精确值，这里会取能达标的最小可填上限。")
            with st.container(horizontal=True, vertical_alignment="center"):
                if len(steps) <= 5:
                    for i, (threshold, _) in enumerate(steps):
                        st.button(f"试用 {threshold} mm", key=f"trial_{state.rev}_{i}", disabled=threshold == limit,
                                  on_click=preview_limit, args=(snapshot, threshold))
                else:
                    choice = st.selectbox("选择临界值", range(len(steps)), key=f"trial_choice_{state.rev}",
                                          format_func=lambda i: f"{steps[i][0]} mm → 高 {steps[i][1].height_mm} mm",
                                          label_visibility="collapsed")
                    threshold = steps[choice][0]
                    st.button("带入临界值", key=f"trial_{state.rev}", disabled=threshold == limit,
                              on_click=preview_limit, args=(snapshot, threshold))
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
