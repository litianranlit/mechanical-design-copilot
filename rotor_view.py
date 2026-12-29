"""轴系联算工作区。与静力页共用经用户确认的几何、载荷和材料。"""
from dataclasses import replace
from importlib.util import find_spec
from threading import Lock

import streamlit as st

from advisor import num
import local_llm
from rotor import Layout, Settings, assess, example_settings, parts, refine
from rotor_assist import answer, modify, explain, fmt, damage_text, bearing_text
from rotor_cad import ASSEMBLY_NOTE, assembly_step
from rotor_fem import Boundary, simulate, beam_vtk
from rotor_input import decode, encode
from rotor_life import Bearing, Fit, Curve, Schedule, CATALOG, PRODUCT, BEARING_NOTE, DUTY_NOTE, FATIGUE_NOTE
from rotor_plots import assembly, field_chart, damage_chart, solid_plot, sensitivity_chart
from rotor_sensitivity import preview, describe, sweep
from rotor_review import HEAD, LEVEL, TETRA, REVIEW_NOTE, compare, comparison_csv, findings, scan
from rotor_report import (MAX_BUNDLE, NOTICE, RANK_HEAD, PART_HEAD, DAMAGE_HEAD, SUPPORT_HEAD,
                          ranks, bearings, bom, blocks, build, restore, section_svg)
from shaft_request import edit, number, numbers
import shaft_view as shaft_ui

solver_lock = Lock()
CUSTOM = ("型号", "孔径 mm", "外径 mm", "宽度 mm", "额定动载荷 N", "额定静载荷 N",
          "脂润滑限速 r/min", "最小挡肩直径 mm", "最大挡肩直径 mm")
PAGES = ("联合选型", "轴承与疲劳", "装配设计", "梁有限元", "三维实体", "接触与振动", "热接触与优化", "整机瞬态", "下载与复算")


def _form_values(cfg):
    show = shaft_ui.display
    values = {"rt_hours": show(cfg.duty.hours), "rt_speed": show(cfg.duty.rpm),
              "rt_shares": "、".join(map(show, cfg.duty.shares)), "rt_divisions": cfg.boundary.divisions,
              "rt_custom": cfg.fit.custom is not None, "rt_ready": True}
    for group in (cfg.curve, cfg.layout, cfg.fit, cfg.boundary):
        for key, value in vars(group).items():
            if key not in ("custom", "divisions"):
                values["rt_"+key] = show(value)
    if cfg.fit.custom:
        for i, x in enumerate(vars(cfg.fit.custom).values()):
            values["rt_item"+str(i)] = str(x) if not i else show(x)
    return values


def _settings(spec):
    state = st.session_state
    def values(*keys):
        return [number(state["rt_"+k]) for k in keys]
    custom = None
    if state.rt_custom:
        custom = Bearing(state.rt_item0.strip(), *values(*(f"item{j}" for j in range(1, 9))))
    stiffness = tuple(number(state[k]) if state[k].strip() else None for k in ("rt_left", "rt_right"))
    speed = spec.drive.rpm if spec.drive else number(state.rt_speed)
    duty = Schedule(speed, numbers(state.rt_shares), number(state.rt_hours))
    return Settings(duty, Curve(*values("ultimate", "at_1k", "at_1m", "bending", "torsion")),
                    Fit(*values("max_od", "static_min"), custom),
                    Layout(*values("hub_od", "min_wall", "gap")), Boundary(state.rt_divisions, *stiffness))


def _restore():
    shaft_ui.clear()
    state = st.session_state
    raw = state.get("rt_import")
    if raw is None:
        return
    try:
        if raw.size > MAX_BUNDLE:
            raise ValueError("原始联算包最大 4 MiB。")
        if raw.name.lower().endswith(".json"):
            s, cfg, d, case = decode(raw.getvalue())
            msg = "已读入参数，不含计算结果。"
        else:
            study, d, case = restore(raw.getvalue())
            s, cfg = study.plan.spec, study.settings
            msg = "联算包复算一致。"
        state.ax_blank = False
        shaft_ui.populate(s)
        state.update(_form_values(cfg))
        state.rt_restore = (d, case)
        state.ax_feedback = msg+"请核对输入并重新确认。"
    except ValueError as exc:
        state.ax_error = str(exc)


def import_panel():
    st.sidebar.file_uploader("载入轴系联算 ZIP 或 JSON", type=("zip", "json"), key="rt_import",
                             on_change=_restore, help="原始联算 ZIP 最大 4 MiB，参数 JSON 最大 32 KiB。")


def _drop_case():
    shaft_ui.clear_answer()
    for key in ("rt_machine","rt_archive","mc_time"):
        st.session_state.pop(key,None)
    st.session_state.pop("rt_advanced",None)
    st.session_state.pop("rt_motion",None)
    st.session_state.pop("rt_package", None)
    st.session_state.pop("rt_trial", None)
    st.session_state.pop("rt_percent", None)


def _drop_view():
    _drop_case()
    st.session_state.pop("rt_step", None)
    st.session_state.pop("rt_solid", None)


def _comparisons(checks, key):
    st.caption(REVIEW_NOTE)
    for d, msg in zip(dict.fromkeys(c.diameter for c in checks), findings(checks), strict=True):
        if any(c.issue for c in checks if c.diameter == d):
            st.warning(msg)
        else:
            st.write(msg)
    with st.expander("各组合梁与实体对照"):
        shaft_ui._table(HEAD, (tuple(fmt(x, 8) if isinstance(x, float) else str(x) for x in c.values())
                               for c in checks))
    st.download_button("下载三维对照 CSV", comparison_csv(checks), "comparison.csv", "text/csv",
                       key=key, on_click="ignore")


def command(spec, text):
    state = st.session_state
    packet = state.get("rt_packet")
    if packet and packet[0].plan.spec == spec:
        study = packet[0]
        checks = tuple(c for (d, _), group in sorted(state.get("rt_checks", {}).items())
                       if d == state.rt_view for c in group)
        from rotor_motion import question
        from rotor_advanced import question as advanced_question
        from rotor_cycle_report import question as machine_question
        result = (machine_question(state.get("rt_machine"),text,view=state.get("mc_result")) or
                  advanced_question(state.get("rt_advanced"),text) or question(state.get("rt_motion"),text)
                  or answer(study, study.select(state.rt_view), text, checks))
        if result:
            state.ax_feedback = result
            return
    settings = _settings(spec)
    new = modify(settings, text)
    updated = spec if new else edit(spec, text)
    if new is None:
        new = settings
        if updated.drive:
            new = replace(new, duty=replace(new.duty, rpm=updated.drive.rpm))
    if updated == spec:
        new.duty.check(spec)
    shaft_ui.clear()
    state.ax_undo = {"rt_previous": (spec, settings)}
    state.ax_blank = False
    shaft_ui.populate(updated)
    state.update(_form_values(new))
    state.ax_prompt = text
    state.ax_feedback = f"已回填「{text}」。请核对运行占比和单位后重新联算。"


def _inputs(spec):
    state = st.session_state
    # Streamlit 会清理本轮没有绘制的控件。保留手工输入，以便从静力页或错误的几何参数返回。
    defaults = _form_values(example_settings(spec))
    if not state.get("rt_ready"):
        state.update(defaults)
        state.pop("rt_saved", None)
    for key, value in {**defaults, **state.get("rt_saved", {})}.items():
        if key not in state:
            state[key] = value
    reset = shaft_ui.clear

    def entry(target, key, title, **kwargs):
        target.text_input(title, key="rt_"+key, max_chars=120 if key == "shares" else 40,
                          on_change=reset, **kwargs)

    with st.container(border=True):
        st.subheader("运行条件")
        cols = st.columns([1, 1, 1.5])
        entry(cols[0], "hours", "目标寿命（h）")
        if spec.drive:
            cols[1].caption("随功率输入同步的转速")
            cols[1].write(f"**{num(spec.drive.rpm)} r/min**")
        else:
            entry(cols[1], "speed", "定速运行（r/min）")
        entry(cols[2], "shares", f"{len(spec.combos)} 组运行占比（%，合计 100）")
        st.caption(DUTY_NOTE)
        with st.expander("轴承目录、安装空间与支承刚度"):
            a, b, c = st.columns(3)
            entry(a, "max_od", "轴承外径上限（mm）")
            entry(b, "static_min", "最小静载安全系数")
            entry(c, "gap", "轴向最小间距（mm）")
            entry(a, "hub_od", "轮毂外径（mm）")
            entry(b, "min_wall", "轮毂最小壁厚（mm）")
            c.selectbox("每段梁单元数", (1, 2, 4, 8), key="rt_divisions", on_change=reset)
            a, b = st.columns(2)
            entry(a, "left", "A 端径向刚度（N/mm）", placeholder="留空为刚性")
            entry(b, "right", "B 端径向刚度（N/mm）", placeholder="留空为刚性")
            st.caption("刚度描述轴承与机座的整体支承，两个横向方向取相同值。保留原静力筛选，并额外检查计入柔度后的轮毂位移。")
            st.markdown("内置 NSK 开式型号　"+" · ".join(f"[{b.code}]({PRODUCT.format(b.code)})" for b in CATALOG))
            if st.checkbox("加入一个自定义深沟球轴承", key="rt_custom", on_change=reset):
                cols = st.columns(3)
                for j, title in enumerate(CUSTOM):
                    entry(cols[j % 3], "item"+str(j), title)
                st.caption("请使用厂家核实的数据，型号为不同于内置型号的英文字母或数字。")
        with st.expander("轴材料与疲劳曲线 · 教学假设"):
            a, b, c = st.columns(3)
            entry(a, "ultimate", "抗拉强度（MPa）")
            entry(b, "at_1k", "10³ 次应力幅（MPa）")
            entry(c, "at_1m", "10⁶ 次应力幅（MPa）")
            entry(a, "bending", "弯曲缺口系数")
            entry(b, "torsion", "扭转缺口系数")
            st.caption(FATIGUE_NOTE)
        st.caption("可说「目标寿命改为18000小时」「运行占比80、15、5」「左支承刚度120000 N/mm」。修改后需重新确认。")
        state.rt_saved = {k: state[k] for k in defaults}
        if state.rt_custom:
            state.rt_saved.update({"rt_item"+str(j): state["rt_item"+str(j)] for j in range(len(CUSTOM))})


def _apply_trial(study, trial, diameter, case):
    state = st.session_state
    if (not state.get("rt_packet") or state.rt_packet[0] != study or not state.get("rt_trial")
            or state.rt_trial[0] != trial or state.rt_view != diameter or state.rt_case != case):
        return
    shaft_ui.clear()
    state.ax_undo = {"rt_previous": (study.plan.spec, study.settings)}
    state.update(_form_values(trial.settings))
    state.rt_restore = (diameter, case)
    state.ax_feedback = "已回填预演占比。请核对后重新联算，再下载更新的结果。"


def _trial(study, row, case):
    if len(study.plan.spec.combos) < 2:
        return
    state = st.session_state
    st.subheader("改变运行占比会怎样")
    share = study.settings.duty.shares[case-1]
    st.caption(f"正在查看组合 {case}，当前占比 {num(share)}%。其余组合按原比例分配，保留最多 6 位小数。"
               "载荷大小、目标时间和转速保持不变。也可追问「组合2占比改为40%会怎样」。")
    percent = st.slider(f"组合 {case} 的预演占比（%）", 1, 99,
                        min(99, max(1, round(share*2))), 1, key="rt_percent",
                        on_change=lambda: st.session_state.pop("rt_trial", None))
    if st.button("预演寿命与选型", key="rt_preview"):
        state.pop("rt_trial", None)
        alternative = preview(study, case, percent)
        state.rt_trial = (alternative, sweep(study, row, case) if not row.failures else ())
    if state.get("rt_trial"):
        alternative, points = state.rt_trial
        st.write(describe(study, row, alternative))
        if points:
            st.plotly_chart(sensitivity_chart(points, row, case, share, percent), key="rt_sweep_plot",
                            config={"displaylogo":False})
            allowed = [pt.percent for pt in points if pt.passed]
            if allowed:
                st.caption(f"保留当前轴径与两端原型号，在 1% 到 99% 的 99 个整点中，"
                           f"有 {len(allowed)} 个同时满足寿命条件，最高为 {max(allowed)}%。"
                           "纵轴为目标小时数除以单套 L10h，以及轴的最大 D。超过 1 即超限。"
                           "未检查整点之间的占比，不能据此给出安全运行上限。")
            else:
                st.warning("保留原轴承时，99 个整点没有同时满足寿命条件的占比。")
        if alternative.settings != study.settings:
            st.button("将预演占比填回表单", key="rt_use_trial", on_click=_apply_trial,
                      args=(study, alternative, row.diameter, case))


def _life(study, row, case):
    st.subheader("两端轴承独立初选")
    for side in row.supports:
        st.write(bearing_text(side)+f"所需 C ≥ {side.required_c:.6g} N，C₀ ≥ {side.required_c0:.6g} N。")
    shaft_ui._table(SUPPORT_HEAD, bearings(row))
    st.caption(BEARING_NOTE)
    st.subheader("哪些组合消耗疲劳寿命")
    st.write(damage_text(row))
    if row.fatigue.worst.damage is not None:
        st.plotly_chart(damage_chart(row), key="rt_damage_plot", config={"displaylogo":False})
    else:
        st.warning("存在超出模型适用范围的组合，已暂停损伤排序。")
    shaft_ui._table(("截面", "X mm", "累积损伤", "估算小时"),
                    ((v.label, fmt(v.x), fmt(v.damage), fmt(v.life_h, 8)) for v in row.fatigue.stations))
    with st.expander("逐段应力、循环数与损伤"):
        shaft_ui._table(DAMAGE_HEAD, blocks(row))
    st.caption(FATIGUE_NOTE)
    _trial(study, row, case)


def _assembly(study, row):
    state = st.session_state
    st.write("三处轴向间距 "+" / ".join(map(fmt, row.mounting.clearances))+
             f" mm，轮毂剩余壁厚 {fmt(row.mounting.wall)} mm。")
    if row.failures:
        st.warning("当前查看项未入围，暂停装配建模。请核对失败原因，或切换查看直径。")
        return
    exploded = st.toggle("爆炸视图", key="rt_explode")
    st.plotly_chart(assembly(study, row, exploded), key="rt_scene", config={"displaylogo":False})
    st.caption(ASSEMBLY_NOTE+" 爆炸视图仅分开显示零件。")
    shaft_ui._table(PART_HEAD, bom(study, row))
    if find_spec("gmsh") is None:
        st.info("如需导出装配 STEP，请安装 requirements-simulation.txt。")
        return
    if st.button("生成并复核装配 STEP", key="rt_build_step"):
        state.pop("rt_step", None)
        with st.spinner("构建键槽与零件，回读 STEP 并核对净体积和重叠…"):
            state.rt_step = assembly_step(study, row)
    if state.get("rt_step"):
        st.success(f"{len(parts(study,row))} 个实体回读通过，未发现超出容差的实体体积重叠。")
        st.download_button("下载多实体 STEP", state.rt_step, "rotor.step", "application/step", on_click="ignore")


def _beam(study, row, case, field):
    spec = study.plan.spec
    st.subheader(f"组合 {case} · {len(field.elements)} 个梁单元")
    st.write(f"轮毂测点最大合位移 {fmt(row.peak_pair[case-1])} mm。网格节点最大合位移 "
             f"{fmt(field.peak.displacement)} mm，位于 X = {fmt(field.peak.x)} mm。")
    st.caption("两条虚线标出轮毂中心。位移限制只检查这两个测点，网格节点的最大值会随采样密度变化。")
    st.plotly_chart(field_chart(field, spec), key="rt_beam_plot", config={"displaylogo":False})
    st.write(f"梁应变能 {fmt(field.strain_energy)} + 支承储能 {fmt(field.support_energy)} "
             f"= 线性加载外力功 {fmt(field.external_half_work)} N·mm。能量、反力、位移、扭角与应力复核一致。")
    st.download_button("下载梁网格 VTK", beam_vtk(field), "beam.vtk", "application/octet-stream", on_click="ignore")


def _solid(study, row, case):
    state = st.session_state
    if find_spec("scipy") is None:
        st.info("实体计算需要 NumPy 和 SciPy。请先安装 requirements-simulation.txt，梁网格可单独运行。")
        return
    from rotor_solid import SOLID_NOTE
    st.subheader(f"组合 {case} · 三维实体对照")
    levels = (2, 4, 6)
    if not row.failures and find_spec("gmsh") is not None:
        levels += tuple(TETRA.values())
    else:
        st.caption("装配轴四面体需要入围的轴径并安装 Gmsh。")
    mesh = st.radio("计算几何与网格等级", levels, index=1, horizontal=True, key="rt_level",
                    format_func=LEVEL.__getitem__)
    if mesh in TETRA.values():
        from rotor_tetra import NOTE
        st.write(NOTE)
        st.caption("使用 STEP 装配中同一套几何参数。" + ("轴身有两处键槽。" if study.plan.spec.key else "本轮为光轴身。"))
    else:
        st.write(SOLID_NOTE)
    st.caption("一次求解全部组合，切换组合即可查看。加密网格可能需要数十秒。")
    fields = state.setdefault("rt_solid", {})
    records = state.setdefault("rt_checks", {})
    if st.button("运行三维有限元", key="rt_solve"):
        with st.spinner("组装刚度矩阵，求解并核对能量与支承反力…"), solver_lock:
            fields[mesh], records[row.diameter, mesh] = compare(study, row, mesh)
    checks = tuple(c for (d, _), group in sorted(records.items()) if d == row.diameter for c in group)
    if checks:
        _comparisons(checks, "rt_compare")
    if fields:
        shaft_ui._table(("网格", "节点", "单元", "轮毂位移 mm", "扭角 °", "最大中心应力 MPa", "相对残差"),
                        ((LEVEL[n], str(len(f.grid.xyz)), str(len(f.grid.cells)), fmt(f.motion), fmt(f.twist),
                          fmt(f.vm.max()), fmt(f.residual, 3)) for n, group in sorted(fields.items())
                         for f in (group[case-1],)))
    if mesh not in fields:
        return
    solid = fields[mesh][case-1]
    if mesh in TETRA.values():
        from rotor_cad import volumes
        net = volumes(study, row)["shaft"]
        st.caption(f"装配中轴的净体积 {net:.7g} mm³。四面体体积 {solid.volume:.7g} mm³，偏差 "
                   f"{(solid.volume/net-1)*100:+.3f}%。圆面直边近似和载荷分布均影响对照结果。")
    reference = row.peak_pair[case-1]
    st.write(f"梁轮毂合位移 {fmt(reference)} mm，三维截面轴线位移最大值 {fmt(solid.motion)} mm。"
             f"相差 {fmt(abs(solid.motion-reference))} mm。")
    left, right = st.columns(2)
    view = left.radio("着色", ("等效应力", "位移"), horizontal=True, key="rt_color")
    scale = right.slider("变形倍率", 0, 300, 30, 5, key="rt_scale")
    st.plotly_chart(solid_plot(solid, scale, view=="等效应力"), key="rt_solid_plot",
                    config={"displaylogo":False})
    st.caption("变形倍率只影响显示。表面颜色取邻接单元中心值或节点位移，下载文件始终保留真实尺度。")
    st.download_button("下载三维结果 VTK", solid.vtk(), "rotor-solid.vtk", "application/octet-stream", on_click="ignore")


def _exports(study, row, case):
    state = st.session_state
    st.write("ZIP 包含完整输入、联算报告、原静力核算单、轴承对照、疲劳明细、候选表、各组梁节点与当前组合 VTK。"
             "入围项另附装配剖面和清单。STEP 与三维结果在对应面板独立导出。")
    st.download_button("下载输入 JSON", encode(study.plan.spec, study.settings, row.diameter, case),
                       "input.json", "application/json", on_click="ignore")
    if st.button("复算并生成联算包", key="rt_make"):
        state.pop("rt_package", None)
        with st.spinner("检查各组梁网格并核对原始文件…"):
            files, raw = build(study, row, case)
            restore(raw)
            state.rt_package = (files["report.html"], raw)
    if state.get("rt_package"):
        html, archive = state.rt_package
        st.download_button("下载轴系联算 ZIP", archive, "rotor-study.zip", "application/zip", on_click="ignore")
        st.download_button("下载联算报告 HTML", html, "report.html", "text/html", on_click="ignore")
        st.caption("重新载入时请使用原始联算 ZIP 或输入 JSON。")


def _apply_grid(study, diameter):
    state = st.session_state
    if not state.get("rt_packet") or state.rt_packet[0] != study or not state.get("rt_grid"):
        return
    selected = next((r for r in state.rt_grid.rows if r.diameter == diameter), None)
    if selected is None or selected.failures:
        return
    spec = study.plan.spec
    if diameter in spec.diameters or len(spec.diameters) >= 60:
        return
    carry = tuple(c for c in state.get("rt_scanned", ()) if c.diameter == diameter)
    shaft_ui.clear()
    state.ax_undo = {"rt_previous": (spec, study.settings)}
    target = replace(spec, diameters=tuple(sorted((*spec.diameters, diameter))))
    shaft_ui.populate(target)
    if carry:
        state.rt_grid_check = (target, study.settings, carry)
    state.rt_restore = (diameter, selected.option.strength.number)
    state.ax_feedback = f"已将 Ø{num(diameter)} mm 加入候选。请核对后重新联算，下载才会更新。"


def _grid(study):
    state = st.session_state
    if st.button("按 0.1 mm 逐档联算", key="rt_refine"):
        with st.spinner("逐档复核静力、支承柔度、轴承、疲劳与装配…"):
            state.rt_grid = refine(study)
    grid = state.get("rt_grid")
    if grid is None:
        return
    st.caption(f"细化范围内共 {len(grid.rows)} 档，{grid.count} 档入围。原候选与导出直径暂不变。")
    if not grid.preferred:
        st.info("当前范围内没有通过全部条件的 0.1 mm 网格尺寸。")
        return
    best = grid.preferred
    st.write(f"联算细化建议 Ø{num(best.diameter)} mm，毛坯质量 {fmt(best.option.mass)} kg。"+damage_text(best))
    near = [r for r in grid.rows if abs(r.diameter-best.diameter) < .201]
    shaft_ui._table(RANK_HEAD, ranks(replace(study, candidates=tuple(near))))
    if find_spec("scipy") is not None:
        st.caption("可对入围前三档复核毛坯中、细网格。加入装配轴时再计算两档四面体，"
                   "最多复核前六个轴径，找到四档网格均未超限的首项即停。可能需要几分钟。")
        regular = st.button("逐组复核前三档", key="rt_scan")
        mounted = find_spec("gmsh") is not None and st.button("同时复核毛坯与装配轴", key="rt_scan_assembly")
        if regular or mounted:
            state.pop("rt_scanned", None)
            status = st.empty()
            try:
                with st.spinner("逐档复核全部组合的实体位移与扭角…"), solver_lock:
                    state.rt_scanned = scan(study, grid, mounted, status.caption)
            finally:
                status.empty()
        if state.get("rt_scanned"):
            checks = state.rt_scanned
            _comparisons(checks, "rt_grid_compare")
            for diameter in dict.fromkeys(c.diameter for c in checks):
                if any(c.issue for c in checks if c.diameter == diameter):
                    continue
                if diameter != best.diameter and diameter not in study.plan.spec.diameters and len(study.plan.spec.diameters) < 60:
                    n = len({c.level for c in checks if c.diameter == diameter})
                    st.button(f"将 {n} 档网格均未超限的 Ø{num(diameter)} mm 加入候选", key="rt_apply_scan",
                              on_click=_apply_grid, args=(study, diameter))
                break
            else:
                st.warning("已复核范围内没有各档网格都未超限的轴径。请另选候选继续检查。")
    if best.diameter not in study.plan.spec.diameters:
        if len(study.plan.spec.diameters) < 60:
            st.button("将联算建议加入候选", key="rt_apply", on_click=_apply_grid, args=(study, best.diameter))
        else:
            st.caption("原候选已满 60 项，请先移除一个直径。")


def _results(study, explanation):
    state = st.session_state
    with st.container(key="rt_results"):
        best = study.preferred
        if best:
            st.success(f"联合初选 Ø{num(best.diameter)} mm　·　{len(study.accepted)} / {len(study.candidates)} 档入围")
        else:
            st.warning("本轮没有轴径通过全部条件。保留未入围项与计算明细，暂停装配导出。")
        st.caption(NOTICE)
        one, two = st.columns(2)
        d = one.selectbox("查看轴径", [item.diameter for item in study.candidates], key="rt_view",
                          format_func=lambda v:f"Ø{num(v)} mm", on_change=_drop_view)
        case = two.selectbox("查看组合", range(1, len(study.plan.spec.combos)+1), key="rt_case",
                             format_func=lambda v:f"组合 {v}", on_change=_drop_case)
        row = study.select(d)
        if row.failures:
            st.warning("查看项未入围。"+"、".join(row.failures))
        elif row != best:
            st.info("正在查看其他入围项。所有图形与下载跟随当前查看项。")
        page = st.radio("设计复核", PAGES, horizontal=True, key="rt_panel", label_visibility="collapsed")
        if page != PAGES[1]:
            state.pop("rt_trial", None)
        if page != PAGES[4]:
            checks = [c for (diameter, _), group in state.get("rt_checks", {}).items()
                      if diameter == d or (best and diameter == best.diameter) for c in group if c.issue]
            if checks:
                st.warning("实体对照出现超限。"+"".join(findings(checks))+"请复核后再使用。联算包仅记录梁模型初选。")
        if page == PAGES[0]:
            st.caption(explanation.origin+" · 以下解读针对本轮推荐")
            for text in explanation.paragraphs:
                st.write(text)
            if not row.failures:
                st.image(section_svg(study, row), width="stretch")
            shaft_ui._table(RANK_HEAD, ranks(study))
            _grid(study)
        elif page == PAGES[1]:
            _life(study, row, case)
        elif page == PAGES[2]:
            _assembly(study, row)
        elif page == PAGES[3]:
            field = simulate(study.plan.spec, row.option, row.option.results[case-1], study.settings.boundary)
            _beam(study, row, case, field)
        elif page == PAGES[4]:
            _solid(study, row, case)
        elif page == PAGES[5]:
            from rotor_dynamic_view import panel
            panel(study,row,case,solver_lock)
        elif page == PAGES[6]:
            from rotor_advanced_view import panel
            panel(study,row,case,solver_lock)
        elif page == PAGES[7]:
            from rotor_machine_view import panel
            panel(study,row,case,solver_lock)
        else:
            _exports(study, row, case)


def page(spec):
    state = st.session_state
    _inputs(spec)
    try:
        cfg = _settings(spec)
        cfg.duty.check(spec)
        if state.get("rt_packet"):
            prior = state.rt_packet[0]
            if prior.plan.spec != spec or prior.settings != cfg:
                state.pop("rt_packet")
                state.pop("rt_checks", None)
                state.pop("rt_scanned", None)
                _drop_view()
        if st.button("确认并联算轴系", type="primary", key="rt_confirm"):
            _drop_view()
            state.pop("rt_grid", None)
            state.pop("rt_checks", None)
            state.pop("rt_scanned", None)
            state.pop("rt_packet", None)
            with st.spinner("逐个轴径检查支承、疲劳、壁厚与安装空间…"):
                study = assess(spec, cfg)
                explanation = explain(study, state.get("ax_prompt", ""),
                                      use_ai=state.ax_ai and local_llm.installed())
            state.rt_packet = (study, explanation)
            prior = state.pop("rt_grid_check", None)
            if prior and prior[:2] == (spec, cfg):
                state.rt_checks = {(c.diameter, c.level): tuple(v for v in prior[2] if v.level == c.level)
                                   for c in prior[2]}
            first = study.candidates[0]
            d, case = state.pop("rt_restore", (first.diameter, first.option.strength.number))
            state.rt_view, state.rt_case = d, case
            state.rt_panel = PAGES[0]
            state.ax_blank = False
        if state.get("rt_packet"):
            _results(*state.rt_packet)
    except (ValueError, ArithmeticError, OSError, ImportError) as exc:
        st.error(f"本次操作未完成。{exc}")
