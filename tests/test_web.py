from math import nextafter
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from beam import compare
from demo import EXAMPLE, HEIGHTS_MM
from views import geometry, curve, report


@pytest.fixture
def rotor_page(monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    app = AppTest.from_file(str(Path(__file__).parents[1] / "app.py"), default_timeout=20)
    app.query_params["part"] = "rotor"
    app.run()
    app.button(key="rt_confirm").click().run()
    assert not app.exception and app.selectbox(key="rt_view").value == 30
    return app


def test_rotor_sensitivity_apply_only_after_preview(rotor_page):
    from rotor_view import PAGES
    page = rotor_page
    page.radio(key="rt_panel").set_value(PAGES[1]).run()
    page.slider(key="rt_percent").set_value(40).run()
    page.button(key="rt_preview").click().run()
    assert not page.exception and not page.error
    assert page.session_state.rt_trial[0].settings.duty.shares == (52.5,40,7.5)
    assert page.session_state.rt_packet[0].settings.duty.shares == (70,20,10)
    page.selectbox(key="rt_case").set_value(3).run()
    assert "rt_trial" not in page.session_state
    page.selectbox(key="rt_case").set_value(2).run()
    page.slider(key="rt_percent").set_value(40).run()
    page.button(key="rt_preview").click().run()
    page.button(key="rt_use_trial").click().run()
    assert not page.exception and "rt_packet" not in page.session_state
    page.button(key="rt_confirm").click().run()
    assert page.session_state.rt_packet[0].preferred.supports[1].chosen.bearing.code == "6204"
    page.button(key="ax_undo_action").click().run()
    assert page.text_input(key="rt_shares").value == "70、20、10"


def test_motion_results_reset_and_lift(rotor_page):
    from rotor_view import PAGES
    page = rotor_page
    page.radio(key="rt_panel").set_value(PAGES[5]).run()
    page.button(key="mo_run").click().run()
    assert not page.exception and page.session_state.rt_motion.spectrum.hz[0] == pytest.approx(400.508,abs=.001)
    page.chat_input(key="ax_message").set_value("预紧力够吗").run()
    assert "3199.012" in page.session_state.ax_feedback
    page.text_input(key="mo_separate_a").set_value("4000").run()
    assert not page.get("download_button") and "rt_motion" not in page.session_state
    page.button(key="mo_run").click().run()
    assert page.session_state.rt_motion.spectrum is None
    page.selectbox(key="rt_case").set_value(3).run()
    assert not page.exception and "rt_motion" not in page.session_state


def test_advanced_search_and_invalidation(rotor_page):
    pytest.importorskip("scipy")
    from rotor_view import PAGES
    page = rotor_page
    page.radio(key="rt_panel").set_value(PAGES[6]).run()
    page.selectbox(key="ad_goal").set_value("减振优先").run()
    page.button(key="ad_search").click().run()
    assert not page.exception and not page.error
    a = page.session_state.rt_advanced
    assert len(a.search.rows)==5 and a.search.best.peak<a.search.rows[0].peak
    page.radio(key="ad_field").set_value("等效应力").run()
    page.radio(key="ad_part").set_value("轮毂 2").run()
    page.chat_input(key="ax_message").set_value("临界转速").run()
    assert "23448.71" in page.session_state.ax_feedback
    page.button(key="ad_apply").click().run()
    assert page.selectbox(key="rt_view").value==a.search.best.diameter
    assert float(page.text_input(key="mo_fit_um").value)==a.search.best.fit
    assert not page.get("download_button") and "rt_advanced" not in page.session_state
    page.button(key="ad_run").click().run()
    assert page.session_state.rt_advanced.spin and not page.session_state.rt_advanced.search
    page.text_input(key="ad_watts1").set_value("-1").run()
    assert page.error and "rt_advanced" not in page.session_state
    page.text_input(key="ad_watts1").set_value("0").run()
    page.button(key="ad_run").click().run()
    page.radio(key="rt_panel").set_value(PAGES[5]).run()
    page.text_input(key="mo_fit_um").set_value("2").run()
    assert not page.exception and "rt_advanced" not in page.session_state


def test_machine_result_reset(rotor_page):
    pytest.importorskip("scipy")
    from rotor_view import PAGES
    page = rotor_page
    page.radio(key="rt_panel").set_value(PAGES[7]).run()
    page.text_input(key="mc_scale").set_value("4").run()
    page.button(key="mc_run").click().run(timeout=60)
    assert not page.exception and not page.error
    frames = page.session_state.rt_machine.frames
    assert page.select_slider(key="mc_time").value==max(range(len(frames)),key=lambda i:frames[i].vm.max())
    original = page.session_state.rt_archive
    page.select_slider(key="mc_time").set_value(9).run()
    page.button(key="mc_check_time").click().run(timeout=60)
    assert not page.exception and not page.error
    assert page.select_slider(key="mc_time").value==9
    assert page.session_state.rt_archive!=original and "time" in page.session_state.rt_machine.checks
    page.chat_input(key="ax_message").set_value("整机精度").run()
    assert "不能证明收敛" in page.session_state.ax_feedback
    page.chat_input(key="ax_message").set_value("有没有屈服").run()
    assert "发生塑性变形" in page.session_state.ax_feedback
    page.selectbox(key="rt_case").set_value(3).run()
    assert "rt_machine" not in page.session_state and "rt_archive" not in page.session_state
    assert not page.get("download_button")


def test_quadratic_result_reset(rotor_page):
    pytest.importorskip("scipy")
    from rotor_view import PAGES
    page = rotor_page
    page.radio(key="rt_panel").set_value(PAGES[7]).run()
    page.selectbox(key="mc_level").set_value(4).run()
    page.selectbox(key="mc_order").set_value(2).run()
    assert page.selectbox(key="mc_level").value==2 and page.selectbox(key="mc_level").disabled
    page.number_input(key="mc_steps").set_value(2).run()
    page.text_input(key="mc_cooling").set_value("0").run()
    page.button(key="mc_run").click().run(timeout=120)
    assert not page.exception and not page.error
    assert page.session_state.rt_machine.order==2
    archive = page.session_state.rt_archive
    for query,expected in [("哪里应力最集中？","同截面"),("这根轴发生屈服了吗？","仅统计阶梯轴"),
                           ("最高温度是多少？","最高温度"),("最大塑性应变在哪里？","未检出塑性"),
                           ("哪个地方发生了滑移？","滑移")]:
        page.chat_input(key="ax_message").set_value(query).run()
        assert expected in page.session_state.ax_feedback and "ax_error" not in page.session_state
        assert page.session_state.rt_archive==archive
    page.checkbox(key="mc_edges").check().run()
    assert not page.exception and page.session_state.rt_archive
    page.selectbox(key="mc_order").set_value(1).run()
    assert "rt_machine" not in page.session_state and "rt_archive" not in page.session_state
    assert not page.exception and not page.get("download_button")


def test_adaptive_result_reset(rotor_page):
    pytest.importorskip("scipy")
    from rotor_view import PAGES
    from zipfile import ZipFile
    from io import BytesIO
    page = rotor_page
    page.radio(key="rt_panel").set_value(PAGES[7]).run()
    page.text_input(key="mc_scale").set_value("4").run()
    page.button(key="mc_run").click().run(timeout=60)
    page.number_input(key="mc_adapt_rounds").set_value(1).run()
    page.button(key="mc_adapt").click().run(timeout=60)
    assert not page.exception and not page.error
    with ZipFile(BytesIO(page.session_state.rt_archive)) as z:
        assert "convergence.csv" in z.namelist()
    page.radio(key="mc_result").set_value("加密末轮").run()
    page.select_slider(key="mc_time").set_value(9).run()
    page.radio(key="mc_field").set_value("累积塑性应变 %").run()
    page.checkbox(key="mc_edges").check().run()
    assert not page.exception and any("峰值积分点位于阶梯轴" in x.value for x in page.caption)
    page.chat_input(key="ax_message").set_value("有没有屈服").run()
    assert "加密末轮" in page.session_state.ax_feedback
    page.chat_input(key="ax_message").set_value("塑性收敛了吗").run()
    assert "未连续两轮" in page.session_state.ax_feedback
    page.number_input(key="mc_adapt_tol").set_value(7.).run()
    assert any("上次结果" in x.value for x in page.info)
    page.text_input(key="mc_scale").set_value("1").run()
    assert "rt_machine" not in page.session_state and "rt_archive" not in page.session_state
    assert not page.exception and not page.get("download_button")


def test_rotor_grid_and_undo(rotor_page):
    page = rotor_page
    page.button(key="rt_refine").click().run()
    assert page.session_state.rt_grid.preferred.diameter == 28.4
    page.button(key="rt_apply").click().run()
    assert "rt_packet" not in page.session_state
    page.button(key="rt_confirm").click().run()
    assert page.selectbox(key="rt_view").value == 28.4
    assert page.session_state.rt_packet[0].preferred.diameter == 28.4
    page.button(key="ax_undo_action").click().run()
    page.button(key="rt_confirm").click().run()
    assert not page.exception and page.selectbox(key="rt_view").value == 30


def test_rotor_form_survives_nav_but_not_reset(rotor_page):
    page = rotor_page
    page.chat_input(key="ax_message").set_value("目标寿命改为18000小时").run()
    assert page.text_input(key="rt_hours").value == "18000"
    assert "rt_packet" not in page.session_state
    page.toggle(key="ax_study").set_value(False).run()
    page.button(key="ax_confirm").click().run()
    page.toggle(key="ax_study").set_value(True).run()
    assert not page.exception and page.text_input(key="rt_hours").value == "18000"
    page.button(key="rt_confirm").click().run()
    assert page.session_state.rt_packet[0].preferred.supports[1].chosen.bearing.code == "6204"
    page.button(key="ax_power_demo").click().run()
    assert page.text_input(key="rt_hours").value == "12000"


def test_rotor_pages_and_stale_files(rotor_page):
    from rotor_view import PAGES
    page = rotor_page
    for group in PAGES[1:]:
        page.radio(key="rt_panel").set_value(group).run()
        assert not page.exception and not page.error
    page.button(key="rt_make").click().run()
    assert len(page.get("download_button")) == 3
    page.selectbox(key="rt_case").set_value(3).run()
    assert "rt_package" not in page.session_state and len(page.get("download_button")) == 1
    page.selectbox(key="rt_view").set_value(28).run()
    page.radio(key="rt_panel").set_value(PAGES[2]).run()
    assert page.warning and not page.get("download_button")
    page.text_input(key="rt_shares").set_value("80,10,5").run()
    assert page.error and "rt_packet" not in page.session_state
    page.text_input(key="rt_shares").set_value("80,15,5").run()
    assert not page.error and "rt_packet" not in page.session_state


def test_rotor_solid_state(rotor_page):
    pytest.importorskip("scipy")
    from rotor_view import PAGES
    page = rotor_page
    page.radio(key="rt_panel").set_value(PAGES[4]).run()
    page.radio(key="rt_level").set_value(2).run()
    page.button(key="rt_solve").click().run()
    assert len(page.session_state.rt_solid[2]) == 3
    page.selectbox(key="rt_case").set_value(3).run()
    assert len(page.get("download_button")) == 2 and not page.exception
    page.chat_input(key="ax_message").set_value("三维复核结果").run()
    assert "最大相对扭角幅值" in page.session_state.ax_feedback
    page.selectbox(key="rt_view").set_value(28).run()
    assert not page.get("download_button")
    page.button(key="rt_solve").click().run()
    page.radio(key="rt_panel").set_value(PAGES[0]).run()
    assert any("实体对照出现超限" in item.value for item in page.warning)
    page.text_input(key="rt_hours").set_value("15000").run()
    assert "rt_checks" not in page.session_state and "rt_solid" not in page.session_state


def plan_say(page, message):
    page.chat_input(key="turn_input").set_value(message).run()
    assert not page.exception, page.exception


@pytest.fixture
def shaft_page(monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    app=AppTest.from_file(str(Path(__file__).parents[1] / "app.py"),default_timeout=15)
    app.query_params["part"]="shaft"
    return app.run()


def test_build_shaft_from_blank_in_six_turns(shaft_page):
    from dataclasses import replace
    from shaft import Spec,Factors
    page=shaft_page
    page.button(key="ax_power_demo").click().run()
    page.button(key="ax_confirm").click().run()
    page.button(key="ax_blank_start").click().run()
    assert not page.exception and not page.get("download_button")
    assert not page.checkbox(key="ax_from_power").value and not page.checkbox(key="ax_with_key").value
    assert all(not x.value for x in page.text_input)
    assert not page.text_area(key="ax_groups").value
    messages=[x.value for x in page.code]
    assert len(messages)==6 and "20 项" in page.info[-1].value
    page.chat_input(key="ax_message").set_value("轴承跨距300mm，型号你来猜").run()
    assert page.warning and page.text_input(key="ax_span").value==""
    for i,text in enumerate(messages):
        assert "ax_confirm" not in [b.key for b in page.button]
        page.chat_input(key="ax_message").set_value(text).run()
        assert not page.exception and not page.warning
        if i==1:
            page.button(key="ax_undo_action").click().run()
            assert page.text_input(key="ax_span").value=="300"
            assert page.text_input(key="ax_diameters").value==""
            page.chat_input(key="ax_message").set_value(text).run()
    assert not page.error and not page.get("download_button")
    page.button(key="ax_confirm").click().run()
    assert page.session_state.ax_packet[0].spec==replace(Spec(),combos=(Factors(),))
    assert page.session_state.ax_packet[0].best.diameter==24


def test_shaft_gears_restore_and_reversal(shaft_page):
    from shaft import gear_example
    from shaft_report import html_bytes
    page=shaft_page
    page.button(key="ax_gear_demo").click().run()
    assert page.checkbox(key="ax_geared").value and page.selectbox(key="ax_side1").value=="+Z"
    assert page.text_area(key="ax_groups").value.splitlines()==["1","1.6","-1.6"]
    page.button(key="ax_confirm").click().run()
    assert not page.exception and len(page.get("download_button"))==7
    p=page.session_state.ax_packet[0]
    assert p.spec==gear_example() and p.best.diameter==30
    page.chat_input(key="ax_message").set_value("为什么反向结果不同").run()
    assert "只有切向力换向" in page.info[0].value
    page.chat_input(key="ax_message").set_value("轮毂1向下100N").run()
    assert page.warning and page.session_state.ax_packet[0]==p
    page.chat_input(key="ax_message").set_value("新增组合-2倍").run()
    assert not page.get("download_button") and page.text_area(key="ax_groups").value.endswith("-2")
    page.button(key="ax_undo_action").click().run()
    page.checkbox(key="ax_geared").uncheck().run()
    assert not page.exception and not page.text_area(key="ax_groups").value
    assert not page.text_input(key="ax_fy1").value and not page.get("download_button")
    page.file_uploader[0].upload("gears.html",html_bytes(p,1,2),"text/html").run()
    page.button(key="ax_confirm").click().run()
    assert page.session_state.ax_packet[0]==p and page.session_state.ax_case==2
    page.selectbox(key="ax_side1").select("-Z").run()
    assert not page.get("download_button")
    page.text_area(key="ax_groups").set_value("1、1、1").run()
    assert page.error and "每行只写一个" in page.error[0].value


def test_shaft_zip_restoration_and_corruption(shaft_page):
    from shaft_bundle import build
    from design_examples import STAMP
    from shaft import design,gear_example
    plan=design(gear_example())
    files,payload=build(plan,7,2,STAMP)
    page=shaft_page
    page.file_uploader[0].upload("shaft.zip",payload,"application/zip").run()
    assert not page.exception and not page.get("download_button")
    assert "传动轴整包复算一致" in page.info[0].value
    page.button(key="ax_confirm").click().run()
    assert page.session_state.ax_packet[0]==plan
    assert (page.session_state.ax_index,page.session_state.ax_case)==(7,2)
    assert len(page.get("download_button"))==7 and "未入围" in page.warning[-1].value
    changed=payload.replace(files["shaft.step"],b"x"*len(files["shaft.step"]))
    page.file_uploader[0].upload("other.zip",changed,"application/zip").run()
    assert not page.exception and not page.get("download_button")
    assert "整包复算不一致" in page.warning[0].value


def test_shaft_empty_gear_intake(shaft_page):
    page=shaft_page
    page.button(key="ax_blank_start").click().run()
    page.checkbox(key="ax_geared").check().run()
    assert "21 项" in page.info[-1].value
    messages=[c.value for c in page.code]
    assert len(messages)==7
    for msg in messages:
        page.chat_input(key="ax_message").set_value(msg).run()
        assert not page.exception and not page.warning
    page.button(key="ax_confirm").click().run()
    assert page.session_state.ax_packet[0].spec.gears.pitch1==120
    assert len(page.get("download_button"))==6


def test_drive_and_key_switching(shaft_page):
    page=shaft_page
    page.button(key="ax_power_demo").click().run()
    assert page.checkbox(key="ax_from_power").value and page.checkbox(key="ax_with_key").value
    page.button(key="ax_confirm").click().run()
    assert not page.exception and len(page.get("download_button"))==7
    assert page.session_state.ax_packet[0].best.diameter==32
    page.chat_input(key="ax_message").set_value("平键需要多长").run()
    assert "23.253" in page.info[0].value
    page.chat_input(key="ax_message").set_value("扭矩改为80 N·m").run()
    assert not page.get("download_button") and not page.checkbox(key="ax_from_power").value
    assert page.text_input(key="ax_torque_nm").value=="80"
    page.button(key="ax_undo_action").click().run()
    assert page.text_input(key="ax_rpm").value=="1100"
    page.text_input(key="ax_length").set_value("33").run()
    assert page.error and "轮毂宽度" in page.error[0].value
    page.button(key="ax_demo").click().run()
    assert not page.exception and not page.checkbox(key="ax_with_key").value


def test_shaft_form_dialogue_and_refinement(shaft_page):
    page=shaft_page
    assert not page.exception and not page.get("download_button")
    page.button(key="ax_confirm").click().run()
    assert len(page.get("download_button"))==6
    page.chat_input(key="ax_message").set_value("比较24和28 mm").run()
    assert "质量相差" in page.info[0].value and len(page.get("download_button"))==6
    page.button(key="ax_refine").click().run()
    assert page.session_state.ax_fine.first.diameter==26.6
    page.button(key="ax_use_fine").click().run()
    assert not page.get("download_button") and "26.6" in page.text_input(key="ax_diameters").value
    page.button(key="ax_confirm").click().run()
    assert page.session_state.ax_packet[0].best.diameter==26.6
    page.button(key="ax_undo_action").click().run()
    assert not page.get("download_button") and "26.6" not in page.text_input(key="ax_diameters").value
    page.chat_input(key="ax_message").set_value("只保留组合1").run()
    page.button(key="ax_confirm").click().run()
    assert page.session_state.ax_packet[0].best.diameter==24
    page.text_input(key="ax_x2").set_value("90").run()
    assert page.error and not page.get("download_button")
    page.chat_input(key="ax_message").set_value("扭矩80Nm").run()
    assert page.text_input(key="ax_x2").value=="90" and not page.exception


def test_shaft_change_selection_drops_old_reply_and_manual_edit_cancels_undo(shaft_page):
    page=shaft_page
    page.chat_input(key="ax_message").set_value("扭矩改为60Nm").run()
    page.button(key="ax_confirm").click().run()
    page.chat_input(key="ax_message").set_value("组合2怎么算的").run()
    assert "108 N·m" in page.info[0].value
    page.selectbox(key="ax_index").select_index(1).run()
    assert not page.exception and not page.info and page.get("download_button")
    page.chat_input(key="ax_message").set_value("哪项最接近上限").run()
    assert "利用率" in page.info[0].value
    page.selectbox(key="ax_case").select_index(2).run()
    assert not page.info and page.button(key="ax_undo_action")
    page.text_input(key="ax_x2").set_value("205").run()
    assert not page.get("download_button") and "ax_undo_action" not in [b.key for b in page.button]
    assert page.text_input(key="ax_x2").value=="205"


def test_shaft_no_match_and_restoration(shaft_page):
    from shaft_report import html_bytes
    page=shaft_page
    page.text_input(key="ax_bearing_cap").set_value("10").run()
    page.button(key="ax_confirm").click().run()
    assert not page.exception and not page.session_state.ax_packet[0].best and page.warning
    p=page.session_state.ax_packet[0]
    page.text_input(key="ax_fz1").set_value("25").run()
    assert not page.get("download_button")
    page.file_uploader[0].upload("shaft.html",html_bytes(p,2,2),"text/html").run()
    assert not page.exception and page.text_input(key="ax_fz1").value=="-850"
    assert not page.get("download_button")
    page.button(key="ax_confirm").click().run()
    assert page.session_state.ax_index==2 and page.session_state.ax_case==2
    assert page.session_state.ax_packet[0]==p
    page.file_uploader[0].upload("bad.html",b"bad","text/html").run()
    assert not page.exception and page.warning and not page.get("download_button")


def test_combination_update_requires_new_confirmation(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    page.toggle(key="joint_active").set_value(True).run()
    page.button(key="joint_combo_demo").click().run()
    page.button(key="joint_generate").click().run()
    p=page.session_state.joint_result[1]
    assert len(p.ranked)==17 and page.number_input(key="lc_mix").value==2
    plan_say(page,"组合2怎么算的")
    assert "按合计应力" in page.session_state.joint_note and len(page.get("download_button"))==4
    plan_say(page,"删除组合1")
    assert not page.get("download_button") and page.number_input(key="lc_mix").value==1
    page.button(key="j_undo").click().run()
    assert page.number_input(key="lc_mix").value==2
    page.text_input(key="lc_weight_1").set_value("1,-1,0").run()
    assert page.error and not page.get("download_button")
    page.text_input(key="lc_weight_1").set_value("1,0,1").run()
    plan_say(page,"清空组合")
    assert page.number_input(key="lc_mix").value==0 and not page.get("download_button")
    page.button(key="joint_generate").click().run()
    assert len(page.session_state.joint_result[1].ranked)==45


def test_independent_loads_example_and_undo(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    page.toggle(key="joint_active").set_value(True).run()
    page.button(key="joint_demo").click().run()
    assert not page.exception and not page.get("download_button")
    assert page.checkbox(key="lc_strength").value and page.number_input(key="lc_count").value==2
    page.button(key="joint_generate").click().run()
    p=page.session_state.joint_result[1]
    assert len(p.ranked)==45 and p.winner.section.h==36
    plan_say(page,"哪个工况控制设计")
    assert "工况 1" in page.session_state.joint_note and "工况 2" in page.session_state.joint_note
    assert len(page.get("download_button"))==4
    plan_say(page,"删除工况2")
    assert not page.get("download_button") and page.number_input(key="lc_count").value==1
    page.button(key="j_undo").click().run()
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1]==p
    page.text_input(key="lc_at_2").set_value("610").run()
    assert not page.get("download_button") and any("梁长" in x.value for x in page.error)
    page.text_input(key="lc_at_2").set_value("300").run()
    page.selectbox(key="lc_kind_2").set_value("全长均布载荷").run()
    assert not page.text_input(key="lc_value_2").value and page.error
    page.text_input(key="lc_value_2").set_value(".3").run()
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].space.checks.extra[0].position is None
    page.text_input(key="lc_required").set_value("0.9").run()
    assert not page.get("download_button") and page.error


def test_dialogue_preserves_unfinished_case_edits(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    page.toggle(key="joint_active").set_value(True).run()
    page.button(key="joint_demo").click().run()
    page.text_input(key="lc_value_2").set_value("").run()
    plan_say(page,"把安全系数改成2.5")
    assert page.error and page.text_input(key="lc_value_2").value==""
    assert float(page.text_input(key="lc_required").value)==2 and not page.get("download_button")
    page.text_input(key="lc_value_2").set_value("140").run()
    plan_say(page,"把安全系数改成2.5")
    assert not page.error and not page.get("download_button")
    page.button(key="joint_generate").click().run()
    checks=page.session_state.joint_result[1].space.checks
    assert checks.extra[0].value==140 and checks.factor==2.5


def test_strength_missing_property_and_all_rejected(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    plan_say(page,"联合选型，结构钢，矩形管")
    page.checkbox(key="lc_strength").check().run()
    page.text_input(key="lc_required").set_value("2").run()
    assert any("屈服强度" in x.value for x in page.error)
    page.text_input(key="lc_yield_0").set_value("1").run()
    page.button(key="joint_generate").click().run()
    assert not page.exception and not page.session_state.joint_result[1].winner
    assert len(page.get("download_button"))==2
    plan_say(page,"关闭强度校核")
    assert not page.get("download_button")
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].winner


def test_model_preference_is_confirmed_before_reranking(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:True)
    monkeypatch.setattr(local_llm,"compose",lambda *args:"减小下挠")
    plan_say(page,"联合选型，钢圆管和铝矩形管")
    page.button(key="joint_generate").click().run()
    plan_say(page,"希望端头别塌")
    assert page.session_state.joint_inferred
    assert "joint_result" not in page.session_state and not page.get("download_button")
    assert page.session_state.joint_space.search.priority=="刚度优先"
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].total==126


def test_joint_missing_bore_and_direct_answer(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    plan_say(page,"只用结构钢，梁内需要走线")
    assert "内孔" in page.session_state.joint_error
    plan_say(page,"18 mm")
    page.button(key="joint_generate").click().run()
    p=page.session_state.joint_result[1]
    assert p.space.bore==18 and len(p.space.materials)==1 and p.winner.section.opening>=18
    plan_say(page,"内孔不限")
    assert not page.session_state.joint_result[1].space.bore


def test_stock_pair_controls(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    plan_say(page,"只有钢圆管和铝矩形管")
    assert page.checkbox(key="j_pair_mode").value
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].total==126
    page.multiselect(key="j_pairs").set_value([]).run()
    assert page.error and not page.get("download_button")
    page.checkbox(key="j_pair_mode").uncheck().run()
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].total==252


def test_fine_selection_is_separate_and_reversible(page,monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    plan_say(page,"联合选型，质量上限706克")
    page.button(key="joint_generate").click().run()
    assert not page.session_state.joint_result[1].winner
    plan_say(page,"细化尺寸")
    assert page.session_state.joint_fine.light.section.h==38.9
    assert len(page.get("download_button"))==2
    page.button(key="fine_light").click().run()
    assert not page.get("download_button")
    page.button(key="joint_generate").click().run()
    p=page.session_state.joint_result[1]
    assert p.total==1 and p.winner.section.h==38.9 and len(page.get("download_button"))==4
    page.button(key="j_undo").click().run()
    assert page.session_state.joint_space.size==693
    assert "joint_result" not in page.session_state and not page.get("download_button")


def test_portfolio_controls_no_stale_rank_or_download(page,monkeypatch):
    import local_llm
    from portfolio import PIPE, STIFF
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    plan_say(page,"钢和铝合金，矩形管和圆管，壁厚1、2mm，质量优先")
    assert not page.get("download_button")
    page.button(key="joint_generate").click().run()
    p=page.session_state.joint_result[1]
    assert len(page.get("download_button"))==4 and p.total==168
    plan_say(page,"比较第3和第1名")
    assert page.session_state.joint_rank==2 and "质量" in page.session_state.joint_note
    plan_say(page,"为什么不选铝合金")
    assert page.session_state.joint_result[1]==p and page.session_state.joint_rank==2
    assert "没有入围项" in page.session_state.joint_note
    plan_say(page,"改成刚度优先")
    assert page.session_state.joint_result[1].search.priority==STIFF
    plan_say(page,"只用铝合金，圆管，质量不超过0.15kg")
    assert page.session_state.joint_result[1].space.shapes==(PIPE,)
    assert not page.session_state.joint_result[1].winner and len(page.get("download_button"))==2
    page.button(key="j_undo").click().run()
    assert page.session_state.joint_space.materials==p.space.materials and not page.get("download_button")
    page.button(key="joint_generate").click().run()
    plan_say(page,"只用铝合金，强度优先")
    assert page.button(key="joint_generate").disabled and not page.get("download_button")
    page.text_input(key="j_budget").set_value("1.2").run()
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].search.budget==1.2
    page.text_input(key="force_n").set_value("120").run()
    assert "joint_result" not in page.session_state and not page.get("download_button")
    page.toggle(key="joint_active").set_value(False).run()
    page.button(key="calculate").click().run()
    assert not page.exception and len(page.get("download_button"))==4


@pytest.mark.parametrize("mode",["chat","parse"])
def test_portfolio_needs_only_load_length_and_limit(page,monkeypatch,mode):
    import local_llm
    monkeypatch.setattr(local_llm,"installed",lambda:False)
    text=("悬臂梁，左端固定，伸出600mm，自由端竖直向下集中力50N，下挠上限0.5mm。"
          "联合选型，结构钢和铝合金，工字形，宽20毫米，高20到45mm")
    if mode=="chat":
        plan_say(page,text)
    else:
        page.text_area(key="request").set_value(text).run()
        page.button(key="parse").click().run()
    assert not page.warning and not page.exception
    assert all(not page.session_state[key] for key in ("width_mm","heights_mm","e_mpa","density_kg_m3"))
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].total==156
    page.multiselect(key="j_materials").set_value(["自定材料"]).run()
    assert page.error and not page.get("download_button")
    page.text_input(key="e_mpa").set_value("210000").run()
    page.text_input(key="density_kg_m3").set_value("7850").run()
    page.button(key="joint_generate").click().run()
    assert page.session_state.joint_result[1].total==78
    page.button(key="reset").click().run()
    assert not page.session_state.joint_active and not page.get("download_button")


def test_new_plan_followups_clear_stale_decisions(page, monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    page.button(key="calculate").click().run()
    original = page.session_state.previous
    plan_say(page, "生成3个方案，宽18、20、22mm，高20到40mm，质量在3kg以内，刚度优先")
    plan = page.session_state.plan_result[1]
    assert plan.total == 63 and len(plan.ranked) == 13 and plan.winner.size == "18 × 35 mm"
    assert len(page.get("download_button")) == 6
    plan_say(page, "比较第3和第5名")
    assert "质量" in page.session_state.plan_message and page.session_state.plan_selection == 2
    plan_say(page, "为什么选第一名？")
    assert page.session_state.plan_selection == 0 and "本轮推荐" in page.session_state.plan_message
    plan_say(page, "第100名")
    assert "13 项入围" in page.session_state.plan_message
    plan_say(page, "改成质量优先")
    assert page.session_state.plan_result[1].winner.size == "18 × 29 mm"
    assert page.session_state.plan_search.budget == 3
    assert page.session_state.previous == original
    plan_say(page, "预算不限")
    assert page.session_state.plan_search.budget is None
    plan_say(page, "生成方案，质量不超过-1kg")
    assert "plan_result" not in page.session_state and page.button(key="plan_generate").disabled
    assert len(page.get("download_button")) == 4
    page.text_input(key="plan_budget").set_value("2.4").run()
    page.button(key="plan_generate").click().run()
    assert not page.exception and not page.session_state.plan_result[1].winner
    assert not any(b.key == "plan_use" for b in page.button)
    page.text_input(key="plan_budget").set_value("3").run()
    assert "plan_result" not in page.session_state and len(page.get("download_button")) == 4
    page.button(key="plan_generate").click().run()
    page.text_input(key="force_n").set_value("100").run()
    assert "plan_result" not in page.session_state and not page.get("download_button")


def test_six_confirmed_values_adopt_and_undo(page, monkeypatch):
    from demo import PROMPT
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    core = PROMPT.split("，哪种")[0].replace("，竖直高度可以选 20、30 或 40 mm", "")
    parse(page, core+"。请生成3个方案，宽18、20、22 mm，高20到40 mm，质量不超过3kg，刚度优先。")
    assert not page.session_state.heights_mm and "plan_result" not in page.session_state
    assert page.button(key="calculate").disabled
    page.button(key="plan_generate").click().run()
    assert not page.exception and page.session_state.plan_result[1].winner.size == "18 × 35 mm"
    page.selectbox(key="plan_selection").select(4).run()
    assert page.button(key="plan_use").label == "采用 18 × 32 mm"
    page.button(key="plan_use").click().run()
    assert (float(page.session_state.width_mm), float(page.session_state.heights_mm)) == (18, 32)
    assert not page.get("download_button") and not page.button(key="calculate").disabled
    page.button(key="calculate").click().run()
    assert "32.0 mm" in page.success[0].value
    page.button(key="undo_turn").click().run()
    assert not page.session_state.heights_mm and float(page.session_state.width_mm) == 20
    assert not page.get("download_button") and not page.exception


def test_planner_requires_complete_valid_inputs_and_no_conflicting_heights(page):
    from demo import PROMPT
    parse(page, PROMPT + " 竖直高度改选22 mm。")
    if "冲突" not in str(page.session_state.draft.issues):
        parse(page, PROMPT + " 高度22mm")
    assert not any(b.key == "plan_generate" for b in page.button)
    page.button(key="reset").click().run()
    page.text_input(key="heights_mm").set_value("").run()
    assert any(b.key == "plan_generate" for b in page.button)
    page.text_input(key="force_n").set_value("").run()
    assert not any(b.key == "plan_generate" for b in page.button)


def test_inferred_plan_requires_confirmation_and_reset(page, monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: True)
    monkeypatch.setattr(local_llm, "compose", lambda *a: "减小下挠")
    page.run()
    page.button(key="calculate").click().run()
    plan_say(page, "生成方案，质量不超过3kg，末端别往下沉太多")
    assert "plan_result" not in page.session_state and page.session_state.plan_from_ai
    assert page.radio(key="plan_priority").value == "刚度优先"
    page.button(key="plan_generate").click().run()
    assert page.session_state.plan_result[1].winner.size == "20 × 31 mm"
    assert "本机复算" in page.session_state.plan_result[2].origin
    page.button(key="reset").click().run()
    assert not page.text_input(key="plan_budget").value
    assert page.radio(key="plan_priority").value == "质量优先"
    assert not page.exception and not page.get("download_button")


def test_curve_and_solid():
    rows, best = compare(EXAMPLE, HEIGHTS_MM, 0.5)
    for row in rows:
        line = curve(EXAMPLE, row).data[0]
        assert (line.x[0], line.y[0]) == (0, 0)
        assert (line.x[-1], line.y[-1]) == (600, -row.deflection_mm)
        assert line.y[50] == pytest.approx(-5 * row.deflection_mm / 16)
        mesh = geometry(EXAMPLE, row).data[0]
        points = list(zip(mesh.x, mesh.y, mesh.z))
        volume = 0
        for i,j,k in zip(mesh.i,mesh.j,mesh.k):
            a,b,c = points[i],points[j],points[k]
            volume += sum(a[n]*(b[(n+1)%3]*c[(n+2)%3]-b[(n+2)%3]*c[(n+1)%3])
                          for n in range(3))/6
        assert volume * EXAMPLE.density_kg_m3 * 1e-9 == pytest.approx(row.mass_kg)


def test_report_selection():
    rows, best = compare(EXAMPLE, HEIGHTS_MM, 0.5)
    html = report(EXAMPLE, rows, 0.5, best, rows[-1])
    assert "最轻方案为 30 mm" in html and "当前查看高度 40 mm" in html
    assert "0.16875" in html and "N·mm" in html
    assert "无符合" in report(EXAMPLE, rows, 0.1, None, rows[0])


def test_report_precision_and_worked_example():
    limit = nextafter(0.4, 0)
    rows, best = compare(EXAMPLE, HEIGHTS_MM, limit)
    html = report(EXAMPLE, rows, limit, best, rows[1])
    assert "最轻方案为 40 mm" in html and "当前查看高度 30 mm" in html
    assert "45000.0 mm⁴" in html and "30000 N·mm" in html
    assert f"δ ≤ {limit}" in html and "<td>0.4</td><td>否</td>" in html
    assert "http" not in html and "<script" not in html
    # 让计算结果略高于 0.4，确保表格没有把超限值舍入成上限。
    from dataclasses import replace
    beam = replace(EXAMPLE, force_n=50.00000000001)
    rows, best = compare(beam, HEIGHTS_MM, 0.4)
    assert best.height_mm == 40
    assert f"<td>{rows[1].deflection_mm}</td><td>否</td>" in report(beam, rows, 0.4, best, rows[1])


def test_confirmation():
    app = AppTest.from_file(str(Path(__file__).parents[1] / "app.py"), default_timeout=20).run()
    assert not app.exception and not app.dataframe
    app.button(key="calculate").click().run()
    assert not app.exception and "30.0 mm" in app.success[0].value
    assert not app.button(key="restore").disabled
    assert len(app.get("plotly_chart")) == 3
    for value in ("0.2", "0.1", "-1"):
        app.text_input(key="max_deflection_mm").set_value(value).run()
        assert not app.dataframe and not app.get("download_button")
        if value == "-1":
            assert app.button(key="calculate").disabled and app.error
            continue
        app.button(key="calculate").click().run()
        assert not app.exception
        if value == "0.2":
            assert "40.0 mm" in app.success[0].value
        else:
            assert app.warning and not app.success


@pytest.fixture
def page():
    return AppTest.from_file(str(Path(__file__).parents[1] / "app.py"), default_timeout=15).run()


def tag_box(page):
    return page.text_area(key=f"tag_reply_{page.session_state.tag_rev}")


def say(page, message):
    page.chat_input(key="turn_input").set_value(message).run()
    assert not page.exception and not page.dataframe and not page.get("download_button")


def test_question_is_readonly_and_trying_a_new_height_requires_confirmation(page, monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    say(page, "为什么推荐30mm？")
    assert any("请先核对" in note.value for note in page.info)
    page.button(key="calculate").click().run()
    confirmed = page.session_state.previous
    revision = page.session_state.rev
    for question in ["为什么推荐 30 mm？", "比较20和40mm", "质量不超过3kg，怎么减小下挠？"]:
        page.chat_input(key="turn_input").set_value(question).run()
        assert not page.exception and page.dataframe and page.get("download_button")
        assert page.session_state.previous == confirmed and page.session_state.rev == revision
    answer = page.session_state.study_chat[-1]
    assert answer[1].trial.height_mm == 31 and answer[2].origin == "本机复算"
    assert page.radio(key="study_mode").value == "减小下挠"
    assert page.number_input(key="study_cap").value == 3
    assert "31 mm" in page.button(key="panel_add").label
    page.button(key="chat_add").click().run()
    assert not page.exception and not page.dataframe and not page.get("download_button")
    assert "study_chat" not in page.session_state and not page.session_state.confirmed
    assert page.text_input(key="heights_mm").value.endswith("31.0")
    page.button(key="confirm_preview").click().run()
    assert "30.0 mm" in page.success[0].value
    assert page.session_state.previous.heights_mm == (20, 30, 40, 31)
    assert page.session_state.previous.beam == confirmed.beam
    page.button(key="undo_turn").click().run()
    assert not page.dataframe and "31" not in page.text_input(key="heights_mm").value


def test_advice_followup_and_bad_question_do_not_reuse_trial(page, monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    page.button(key="calculate").click().run()
    page.chat_input(key="turn_input").set_value("我想预留25%的挠度余量").run()
    assert page.slider(key="study_reserve").value == 25
    assert "31 mm" in page.button(key="chat_add").label
    page.chat_input(key="turn_input").set_value("这个能生产吗？").run()
    assert page.session_state.confirmed and not any(b.key == "chat_add" for b in page.button)
    page.chat_input(key="turn_input").set_value("比较 20 和 30 mm").run()
    assert page.session_state.study_chat[-1][1].goal.reserve == 25
    page.slider(key="study_reserve").set_value(50).run()
    assert "study_chat" not in page.session_state and page.get("download_button")
    page.button(key="panel_add").click().run()
    assert not page.dataframe and page.text_input(key="heights_mm").value.endswith("36.0")


def test_bad_model_answer_and_reset_never_leak_old_goals(page, monkeypatch):
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: True)
    monkeypatch.setattr(local_llm, "compose", lambda *args: "直接生产9999")
    page.button(key="calculate").click().run()
    page.button(key="study_explain").click().run()
    assert "已改用" in page.session_state.study_panel[1].origin
    assert not any("直接生产9999" in item.value for item in page.markdown)
    page.number_input(key="study_cap").set_value(2.5).run()
    assert not any(b.key == "panel_add" for b in page.button)
    assert "study_panel" not in page.session_state
    page.button(key="reset").click().run()
    assert not page.exception and not page.dataframe
    page.button(key="calculate").click().run()
    assert page.number_input(key="study_cap").value is None


def test_dialogue_ambiguity_review_and_context_reset(page):
    page.button(key="calculate").click().run()
    say(page, "改成0.2mm")
    assert page.button(key="calculate").disabled
    assert not any(b.key == "confirm_preview" for b in page.button)
    say(page, "挠度上限")
    page.button(key="confirm_preview").click().run()
    assert "40.0 mm" in page.success[0].value
    assert "对话第 2 轮" in page.session_state.previous_sources["max_deflection_mm"]
    say(page, "长度改为75 cm，宽度改为20 N")
    assert page.button(key="calculate").disabled
    assert float(page.text_input(key="length_mm").value) == 600
    page.button(key="undo_turn").click().run()
    assert not page.button(key="calculate").disabled and not page.dataframe
    page.text_input(key="width_mm").set_value("28").run()
    assert "dialog" not in page.session_state
    say(page, "宽增加2mm")
    assert page.text_input(key="width_mm").value == "30.0"
    page.button(key="restore").click().run()
    assert "dialog" not in page.session_state
    assert float(page.text_input(key="width_mm").value) == 20


def test_dialogue_fill_uses_current_draft_and_new_session_is_blank(page):
    parse(page, "实心矩形悬臂梁，自由端向下集中力50 N，长60cm，宽2cm。")
    say(page, "20、30、40mm")
    say(page, "200 GPa")
    say(page, "7850 kg/m³")
    say(page, "0.5mm")
    assert not page.button(key="calculate").disabled
    page.button(key="confirm_preview").click().run()
    assert "30.0 mm" in page.success[0].value
    page.button(key="new_dialog").click().run()
    assert page.button(key="calculate").disabled and not page.dataframe
    assert not any(page.session_state.dialog.current.fields.values())
    assert not page.session_state.dialog.turns
    say(page, "65")
    say(page, "cm")
    assert page.text_input(key="length_mm").value == "650.0"
    say(page, "宽20mm，高20mm，力50N，弹性模量200GPa，密度7850kg/m³，上限0.5mm")
    assert page.button(key="calculate").disabled
    say(page, "左端固定，右端向下集中力，实心矩形")
    assert not page.button(key="calculate").disabled


def test_local_ai_review_and_failure_clear_old_results(page, monkeypatch):
    import local_llm

    monkeypatch.setattr(local_llm, "installed", lambda: True)
    calls = []

    def infer(data):
        calls.append(data["text"])
        if len(calls) > 1:
            raise TimeoutError
        return "\n".join(f"{q}={tag}" for q, tag in zip(data["quantities"], "LFBHHHERD", strict=True))

    monkeypatch.setattr(local_llm, "infer", infer)
    page.run()
    page.button(key="ai_example").click().run()
    assert page.button(key="calculate").disabled and not calls
    page.button(key="local_llm").click().run()
    assert not page.exception and not page.dataframe and not page.get("download_button")
    assert "露在夹具外面" in calls[0]
    assert "Qwen3-4B · 模型标注 · 原文 · 60 cm" in page.session_state.sources["length_mm"]
    page.button(key="confirm_preview").click().run()
    assert len(calls) == 1 and "30.0 mm" in page.success[0].value
    page.button(key="local_llm").click().run()
    assert "超时" in page.error[0].value and page.button(key="calculate").disabled
    assert not page.dataframe and not page.get("download_button")
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    page.button(key="reset").click().run()
    assert page.button(key="local_llm").disabled
    page.button(key="parse").click().run()
    assert not page.exception and not page.button(key="calculate").disabled and len(calls) == 2


def test_nearest_requires_review_and_clears_stale_state(page):
    text = (Path(__file__).parents[1] / "docs/model-prompt.txt").read_text(encoding="utf-8")
    page.text_area(key="request").set_value(text).run()
    page.button(key="suggest").click().run()
    assert not page.exception and not page.dataframe and not page.get("download_button")
    assert "近邻建议" in page.session_state.sources["length_mm"]
    assert any("近邻建议" in warning.value for warning in page.warning)
    page.button(key="calculate").click().run()
    assert "30.0 mm" in page.success[0].value
    page.button(key="parse").click().run()
    assert not page.dataframe and page.button(key="calculate").disabled
    assert not page.get("download_button")


def test_tag_replay_review_errors_and_restore(page):
    import json
    from demo import PROMPT
    from intake import model_request

    text = PROMPT.replace("伸出", "从夹具到尖端的距离为")
    page.text_area(key="request").set_value(text).run()
    data = json.loads(model_request(text))
    assert json.loads(page.code[0].value) == data
    tags = ["length_mm", "force_n", "width_mm", *["heights_mm"] * 3,
            "e_mpa", "density_kg_m3", "max_deflection_mm"]
    reply = json.dumps({
        "version": "beam-tags-v1",
        "request_id": data["schema"]["properties"]["request_id"]["const"],
        "items": [{"source": source, "field": tag}
                  for source, tag in zip(data["quantities"], tags, strict=True)],
    })
    tag_box(page).set_value(reply).run()
    assert page.button(key="calculate").disabled and not page.dataframe
    page.button(key="replay").click().run()
    assert not page.exception and not page.dataframe and not tag_box(page).value
    assert page.session_state.sources["length_mm"] == "模型标注 · 原文 · 60 cm"
    assert page.text_input(key="length_mm").value == "600.0"
    page.button(key="confirm_preview").click().run()
    assert "30.0 mm" in page.success[0].value
    previous = page.session_state.previous
    tag_box(page).set_value("{}").run()
    assert not page.dataframe and not page.get("download_button")
    page.button(key="replay").click().run()
    assert page.error and page.button(key="calculate").disabled
    assert page.session_state.previous == previous
    page.button(key="restore").click().run()
    assert not page.exception and not page.dataframe
    assert "模型标注" in page.session_state.sources["length_mm"]
    page.button(key="calculate").click().run()
    assert page.dataframe


def test_tag_reply_discard_on_changes(page):
    tag_box(page).set_value("{}").run()
    page.button(key="parse").click().run()
    assert not page.error and not tag_box(page).value
    assert not page.button(key="calculate").disabled
    tag_box(page).set_value("{}").run()
    page.text_area(key="request").set_value("两端简支，中间加载").run()
    assert not page.exception and not page.button(key="calculate").value
    assert len(page.text_area) == 1
    page.button(key="parse").click().run()
    assert page.error and page.button(key="calculate").disabled


def parse(page, text):
    page.text_area(key="request").set_value(text).run()
    assert not page.dataframe and not page.get("download_button")
    page.button(key="parse").click().run()
    assert not page.exception and not page.dataframe


def test_parse_update_and_reset(page):
    update = "把上一组的挠度上限改为 0.2 mm。"
    parse(page, update)
    assert "没有已确认" in page.error[0].value and page.button(key="calculate").disabled
    page.button(key="reset").click().run()
    page.button(key="parse").click().run()
    assert not page.exception and not page.warning
    assert page.text_input(key="length_mm").value == "600.0"
    assert any("60 cm" in c.value for c in page.caption)
    page.text_input(key="density_kg_m3").set_value("8000").run()
    page.button(key="calculate").click().run()
    assert "30.0 mm" in page.success[0].value
    page.text_input(key="width_mm").set_value("-1").run()
    assert page.button(key="calculate").disabled
    assert page.error and not page.dataframe
    page.text_input(key="width_mm").set_value("1e308").run()
    page.button(key="calculate").click().run()
    assert page.error and not page.dataframe
    parse(page, update)
    assert float(page.text_input(key="density_kg_m3").value) == 8000
    assert float(page.text_input(key="width_mm").value) == 20
    page.button(key="calculate").click().run()
    assert "40.0 mm" in page.success[0].value
    parse(page, "两端简支，中间加载。")
    assert "不支持" in page.error[0].value and page.button(key="calculate").disabled
    assert all(not widget.value for widget in page.text_input)
    page.button(key="reset").click().run()
    assert not page.exception and not page.warning and not page.dataframe
    assert page.text_input(key="density_kg_m3").value == "7850"


def test_followup_resolution(page):
    from demo import PROMPT

    parse(page, PROMPT.replace("60 cm", "60 cm，也就是60 mm"))
    assert page.button(key="calculate").disabled and not page.text_input(key="length_mm").value
    assert any("冲突" in c.value for c in page.warning)
    page.text_input(key="length_mm").set_value("600").run()
    assert not page.warning and not any("冲突" in c.value for c in page.info)
    page.button(key="calculate").click().run()
    assert page.dataframe
    parse(page, PROMPT.replace("50 N", "5 公斤"))
    assert not page.text_input(key="force_n").value
    assert "悬挂质量" in page.warning[0].value
    page.text_input(key="force_n").set_value("50").run()
    assert page.button(key="calculate").disabled
    page.checkbox(key="conditions").check().run()
    page.button(key="calculate").click().run()
    assert page.dataframe
    page.checkbox(key="conditions").uncheck().run()
    assert not page.dataframe and not page.get("download_button")
    parse(page, "我想做个能扛 5 公斤的支架。")
    assert all(not widget.value for widget in page.text_input)
    assert not page.checkbox(key="conditions").value


def test_selected_row_changes_report_and_charts(page):
    page.button(key="calculate").click().run()
    initial = page.get("download_button")[0].proto.url
    charts = [c.proto.spec for c in page.get("plotly_chart")]
    # AppTest 没有行点击方法，注入与前端相同的 selection 事件。
    page.session_state["results_1"] = {"selection": {"rows": [2], "columns": [], "cells": []}}
    page.run()
    assert not page.exception and "30.0 mm" in page.success[0].value
    assert "40.0 mm" in page.subheader[-1].value
    assert any("0.942 kg" in s.value and "与推荐项" in s.value for s in page.markdown)
    assert page.get("download_button")[0].proto.url != initial
    assert all(a != b.proto.spec for a, b in zip(charts, page.get("plotly_chart"), strict=True))
    page.text_input(key="heights_mm").set_value("20").run()
    page.button(key="calculate").click().run()
    assert not page.exception and "20.0 mm" in page.subheader[-1].value
    assert page.warning and page.get("download_button")
    assert any("超出上限" in s.value for s in page.markdown)
    assert any("20.0 mm（挠度超限，仅供比较）" in c.value for c in page.caption)


def test_cleared_parsed_value_needs_refill(page):
    page.button(key="parse").click().run()
    page.text_input(key="width_mm").set_value(" ").run()
    assert page.button(key="calculate").disabled
    assert any("水平宽度" in item.value for item in page.warning)
    page.text_input(key="width_mm").set_value("25").run()
    assert not page.button(key="calculate").disabled and not page.warning
    assert any("手动填写" in item.value for item in page.caption)


def test_consecutive_updates_with_no_solution_and_recovery(page):
    page.button(key="parse").click().run()
    page.text_input(key="density_kg_m3").set_value("8000").run()
    page.button(key="calculate").click().run()
    assert "30.0 mm" in page.success[0].value
    prior = page.session_state.previous
    urls = set()
    for quantity, limit, expected in [
        ("200 μm", 0.2, 40), ("0.01 cm", 0.1, None),
        ("0.0004 m", 0.4, 30), ("0.16875 mm", 0.16875, 40),
    ]:
        parse(page, f"把上一组的挠度上限改为 {quantity}。")
        assert not page.success and not page.get("plotly_chart")
        assert page.session_state.previous == prior
        assert f"从 {prior.max_deflection_mm} mm" in page.info[0].value
        captions = [c.value for c in page.caption]
        assert "来源 · 上一组 · 手动填写" in captions
        assert "来源 · 上一组 · 原文 · 60 cm" in captions
        assert not any("上一组 · 上一组" in c for c in captions)
        page.button(key="calculate").click().run()
        assert not page.exception and len(page.get("plotly_chart")) == 3
        assert page.dataframe and page.get("download_button")
        urls.add(page.get("download_button")[0].proto.url)
        current = page.session_state.previous
        assert current.values() == {**prior.values(), "max_deflection_mm": limit}
        assert current.beam.density_kg_m3 == 8000
        if expected:
            assert f"{expected}.0 mm" in page.success[0].value
        else:
            assert not page.success and "无符合" in page.warning[0].value
            assert any("0.06875 mm" in m.value for m in page.markdown)
        prior = current
    assert len(urls) == 4


def test_source_after_retyping_and_unconfirmed_changes(page):
    page.button(key="parse").click().run()
    page.button(key="calculate").click().run()
    for value in ("25", "20.0"):
        page.text_input(key="width_mm").set_value(value).run()
        assert page.session_state.sources["width_mm"] == "手动填写"
    parse(page, "上一组挠度上限=0.2mm")
    assert page.session_state.sources["width_mm"] == "上一组 · 原文 · 20 mm"
    page.button(key="reset").click().run()
    assert set(page.session_state.sources.values()) == {"示例"}


def test_report_sources_and_no_solution():
    from intake import LABELS
    rows, best = compare(EXAMPLE, HEIGHTS_MM, 0.1)
    sources = dict.fromkeys(LABELS, "手动填写")
    sources["length_mm"] = "<script>60 cm</script>"
    html = report(EXAMPLE, rows, 0.1, best, rows[0], sources)
    assert "0.06875 mm" in html and html.count("手动填写") == 6
    assert "&lt;script&gt;" in html and "<script>" not in html


@pytest.mark.parametrize("key, bad, message", [
    ("width_mm", "-20", "有限正数"),
    ("force_n", "5kg", "不带单位"),
    ("e_mpa", "1e999", "有限正数"),
    ("heights_mm", "20、20.0", "不能重复"),
    ("heights_mm", "20,,40", "逗号"),
    ("length_mm", "nan", "数字"),
    ("max_deflection_mm", "0", "有限正数"),
])
def test_invalid_before_confirmation(page, key, bad, message):
    original = page.text_input(key=key).value
    page.text_input(key=key).set_value(bad).run()
    assert message in page.error[0].value
    assert page.button(key="calculate").disabled
    assert "previous" not in page.session_state
    page.text_input(key=key).set_value(original).run()
    assert not page.error and not page.button(key="calculate").disabled
    assert not page.dataframe and "previous" not in page.session_state


def test_supplement_only_empty_fields_and_confirm(page):
    parse(page, "实心矩形悬臂梁，自由端向下集中力50 N，长60cm，宽2cm。")
    page.text_input(key="width_mm").set_value("25").run()
    page.text_input(key="answer").set_value("宽2cm，高20、30、40mm").run()
    page.button(key="fill").click().run()
    assert "冲突" in page.error[0].value
    assert not page.text_input(key="heights_mm").value
    assert page.text_input(key="width_mm").value == "25"
    page.text_input(key="answer").set_value("宽25mm，高20、30、40mm，E=200GPa").run()
    page.button(key="fill").click().run()
    assert not page.error and page.button(key="calculate").disabled
    assert page.session_state.sources["width_mm"] == "手动填写"
    assert page.session_state.sources["e_mpa"] == "追问补充 · 200GPa"
    page.text_input(key="answer").set_value("密度7.85g/cm³，挠度上限500μm").run()
    page.button(key="fill").click().run()
    assert not page.exception and not page.dataframe and not page.button(key="calculate").disabled
    assert page.text_input(key="density_kg_m3").value == "7850.0"
    page.button(key="calculate").click().run()
    assert "30.0 mm" in page.success[0].value
    assert page.session_state.previous.beam.width_mm == 25


def test_supplement_never_confirms_conditions(page):
    parse(page, "我想做个能扛 5 公斤的支架。")
    page.checkbox(key="conditions").check().run()
    page.text_input(key="answer").set_value("长60cm，宽20mm，高20、30、40mm，力值50N，"
                                            "E=200GPa，密度7850kg/m³，挠度上限0.5mm").run()
    page.button(key="fill").click().run()
    assert not page.exception and page.button(key="calculate").disabled
    assert not page.checkbox(key="conditions").value and not page.dataframe
    page.checkbox(key="conditions").check().run()
    page.button(key="calculate").click().run()
    assert "30.0 mm" in page.success[0].value


def test_wrong_direction_and_rejected_followup_preserve_history(page):
    from demo import PROMPT

    page.button(key="calculate").click().run()
    previous = page.session_state.previous
    parse(page, PROMPT + "宽度方向竖直")
    assert "方向" in page.error[0].value and page.button(key="calculate").disabled
    assert not page.checkbox and all(not w.value for w in page.text_input)
    parse(page, PROMPT.replace("截面宽 20 mm，", ""))
    page.text_input(key="answer").set_value("宽2cm，另加一个向下的点载荷").run()
    page.button(key="fill").click().run()
    assert "不支持" in page.error[0].value
    assert not page.text_input(key="width_mm").value
    assert page.button(key="calculate").disabled and not page.get("download_button")
    assert page.session_state.previous == previous
    parse(page, "把上一组的挠度上限改为0.2mm")
    page.button(key="calculate").click().run()
    assert "40.0 mm" in page.success[0].value


def test_changed_objective_blocks_downloads_until_new_confirmation(page):
    from demo import PROMPT

    page.button(key="calculate").click().run()
    previous = page.session_state.previous
    for phrase, reason in (("选下挠最小的", "选择目标"), ("必须通过强度验算", "附加约束")):
        parse(page, PROMPT + phrase)
        assert reason in page.error[0].value and page.button(key="calculate").disabled
        assert not page.get("download_button") and page.session_state.previous == previous
    page.button(key="restore").click().run()
    assert not page.get("download_button") and not page.button(key="calculate").disabled
    page.button(key="calculate").click().run()
    assert "30.0 mm" in page.success[0].value and page.get("download_button")


def test_unsorted_selection_and_overlay(page):
    import json

    page.text_input(key="heights_mm").set_value("40,20,30").run()
    page.button(key="calculate").click().run()
    assert page.session_state["results_1"]["selection"]["rows"] == [2]
    assert len(page.get("download_button")) == 4
    urls = [d.proto.url for d in page.get("download_button")]
    page.toggle(key="overlay").set_value(True).run()
    assert not page.exception
    assert urls == [d.proto.url for d in page.get("download_button")]
    for selected, height, tip in [([1],20,1.35), ([0],40,.16875), ([],30,.4)]:
        page.session_state["results_1"] = {"selection": {"rows": selected}}
        page.run()
        assert not page.exception
        assert "30.0 mm" in page.success[0].value
        chart, model, line = [json.loads(c.proto.spec)["data"] for c in page.get("plotly_chart")]
        assert chart[0]["marker"]["size"].index(16) == [40,20,30].index(height)
        assert max(model[0]["z"]) == height/2
        assert line[0]["y"][-1] == model[-1]["customdata"][-1] == -tip
        assert model[-1]["z"][-1] == pytest.approx(-90 * tip / 1.35)
        assert all((old == new.proto.url) == (height == 30)
                   for old,new in zip(urls,page.get("download_button"),strict=True))


def test_export_precision_only_affects_step(page):
    page.text_input(key="heights_mm").set_value("30,1e-7").run()
    page.button(key="calculate").click().run()
    assert len(page.get("download_button")) == 4
    page.session_state["results_1"] = {"selection": {"rows": [1]}}
    page.run()
    assert not page.exception
    assert [b.proto.label for b in page.get("download_button")] == ["下载 HTML 计算书","下载位移曲线 CSV", "打包下载 ZIP"]
    assert any("无法生成 STEP" in c.value for c in page.caption)


def test_fifty_candidates_select_last_and_reset(page):
    heights = ",".join(map(str, range(1,51)))
    page.text_input(key="heights_mm").set_value(heights).run()
    page.button(key="calculate").click().run()
    page.session_state["results_1"] = {"selection": {"rows": [49]}}
    page.run()
    assert not page.exception and "50.0 mm" in page.subheader[-1].value
    page.text_input(key="heights_mm").set_value("42,39").run()
    assert not page.get("download_button")
    page.button(key="calculate").click().run()
    assert not page.exception and "39.0 mm" in page.subheader[-1].value
    assert page.session_state["results_2"]["selection"]["rows"] == [1]


def test_limit_trial_requires_confirmation_and_retains_prior_inputs(page):
    page.button(key="calculate").click().run()
    before = page.session_state.previous
    page.button(key="trial_1_0").click().run()
    assert not page.exception and not page.dataframe and not page.get("download_button")
    assert page.session_state.previous == before and page.text_input(key="max_deflection_mm").value == "0.16875"
    page.button(key="restore").click().run()
    assert float(page.text_input(key="max_deflection_mm").value) == 0.5
    page.button(key="confirm_preview").click().run()
    page.button(key="trial_2_0").click().run()
    page.button(key="confirm_preview").click().run()
    after = page.session_state.previous
    assert after.beam == before.beam and after.heights_mm == before.heights_mm
    assert "40.0 mm" in page.success[0].value and after.max_deflection_mm == 0.16875
    assert page.button(key="trial_3_0").disabled
    assert page.session_state.previous_sources["max_deflection_mm"] == "临界上限试算"


def test_stale_trial_click_does_not_overwrite_edits(page):
    page.button(key="calculate").click().run()
    page.text_input(key="width_mm").set_value("22")
    page.button(key="trial_1_0").click().run()
    assert not page.exception and not page.get("download_button")
    assert page.text_input(key="width_mm").value == "22"
    assert page.text_input(key="max_deflection_mm").value == "0.5"


def test_trial_from_displayed_equality_that_failed(page):
    page.text_input(key="heights_mm").set_value("17").run()
    tip = 2.1982495420313453
    page.text_input(key="max_deflection_mm").set_value(str(tip)).run()
    page.button(key="calculate").click().run()
    assert not page.success
    page.button(key="trial_1_0").click().run()
    assert float(page.text_input(key="max_deflection_mm").value) == nextafter(tip, float("inf"))
    page.button(key="confirm_preview").click().run()
    assert "17.0 mm" in page.success[0].value


def test_trial_long_list(page):
    page.text_input(key="heights_mm").set_value(",".join(str(i) for i in range(1, 51))).run()
    page.button(key="calculate").click().run()
    page.selectbox(key="trial_choice_1").select(49).run()
    page.button(key="trial_1").click().run()
    page.button(key="confirm_preview").click().run()
    assert not page.exception and "推荐高度 1.0 mm" in page.success[0].value


def test_precision_warning_follows_revision_even_on_other_row(page):
    from beam import calculate
    tip = calculate(EXAMPLE, 17).deflection_mm
    page.text_input(key="heights_mm").set_value("17,30").run()
    page.text_input(key="max_deflection_mm").set_value(str(tip)).run()
    page.button(key="calculate").click().run()
    assert "临界提示" in page.warning[0].value and "30.0 mm" in page.success[0].value
    page.session_state["results_1"] = {"selection": {"rows": [0]}}
    page.run()
    assert "17.0 mm" in page.warning[0].value and "17.0 mm" in page.subheader[-1].value
    page.text_input(key="max_deflection_mm").set_value("0.5").run()
    page.button(key="calculate").click().run()
    assert not page.warning and "30.0 mm" in page.success[0].value


def test_decimal_input_cannot_round_no_solution_into_solution(page):
    page.button(key="calculate").click().run()
    page.text_input(key="max_deflection_mm").set_value("0.168749999999999999").run()
    assert "精度" in page.error[0].value and "0.16875" in page.error[0].value
    assert page.button(key="calculate").disabled and not page.get("download_button")
    page.text_input(key="max_deflection_mm").set_value("0.16874999999999998").run()
    page.button(key="calculate").click().run()
    assert "无符合条件的方案" in page.warning[0].value


def test_custom_angles_survive_selection_and_preset_switch(page):
    import json

    page.button(key="calculate").click().run()
    page.segmented_control(key="view").set_value("自定义").run()
    page.slider(key="azimuth").set_value(-45).run()
    page.slider(key="elevation").set_value(35).run()

    def eye():
        chart = page.get("plotly_chart")[1]
        return json.loads(chart.proto.spec)["layout"]["scene"]["camera"]["eye"]

    original = eye()
    assert original["x"] < 0 and original["z"] > 0
    page.session_state["results_1"] = {"selection": {"rows": [2]}}
    page.run()
    assert "40.0 mm" in page.subheader[-1].value and eye() == original
    page.segmented_control(key="view").set_value("正视").run()
    assert eye()["x"] == 0
    page.segmented_control(key="view").set_value("自定义").run()
    assert eye() == original and "30.0 mm" in page.success[0].value

def test_skip_unrenderable_mesh_without_discarding_results(page):
    for key, value in dict(length_mm="1e155", width_mm="1e155", force_n="1e-155",
                           e_mpa="1e155", density_kg_m3="1", heights_mm="1").items():
        page.text_input(key=key).set_value(value)
    page.run()
    page.button(key="calculate").click().run()
    assert not page.exception and page.dataframe
    assert any("单精度范围" in w.value for w in page.warning)
    assert [d.proto.label for d in page.get("download_button")] == ["下载 HTML 计算书", "下载位移曲线 CSV", "打包下载 ZIP"]


def test_range_error_removes_downloads_and_keeps_last_valid_inputs(page):
    page.button(key="calculate").click().run()
    valid = page.session_state.previous
    page.text_input(key="force_n").set_value("1e-321").run()
    page.button(key="calculate").click().run()
    assert not page.exception and "计算范围" in page.error[0].value
    assert not page.get("download_button") and not page.dataframe
    assert valid == page.session_state.previous
    assert not page.session_state.confirmed


def test_restore_is_manual_and_never_autocomputes(page):
    assert page.button(key="restore").disabled
    page.button(key="parse").click().run()
    page.text_input(key="density_kg_m3").set_value("８０００").run()
    page.text_input(key="max_deflection_mm").set_value("０．１").run()
    page.button(key="calculate").click().run()
    assert "无符合" in page.warning[0].value
    original = page.session_state.previous
    for _ in range(2):
        parse(page, "两端简支，中间加载。")
        assert all(w.disabled for w in page.text_input)
        page.button(key="restore").click().run()
        assert not page.exception and not page.error and not page.checkbox
        assert not page.dataframe and not page.get("download_button")
        assert page.text_area(key="request").value == ""
        assert page.text_input(key="density_kg_m3").value == "8000.0"
        assert page.session_state.sources["density_kg_m3"] == "上一组 · 手动填写"
        assert page.session_state.sources["length_mm"] == "上一组 · 原文 · 60 cm"
        page.button(key="calculate").click().run()
        assert page.session_state.previous == original
        assert "无符合" in page.warning[0].value


def test_answer_error_expires_and_conditions_require_recheck(page):
    parse(page, "我想做个能扛 5 公斤的支架。")
    page.text_input(key="answer").set_value("宽-2cm").run()
    page.button(key="fill").click().run()
    assert page.error
    page.text_input(key="answer").set_value("宽2cm").run()
    assert not page.error
    page.button(key="fill").click().run()
    page.checkbox(key="conditions").check().run()
    page.text_input(key="width_mm").set_value("30").run()
    assert not page.checkbox(key="conditions").value


@pytest.mark.parametrize("rows", [[-1], [3], [True], [1, 2], ["2"]])
def test_unusable_selection_falls_back_to_recommendation(page, rows):
    page.button(key="calculate").click().run()
    before = [button.proto.url for button in page.get("download_button")]
    page.session_state["results_1"] = {"selection": {"rows": rows}}
    page.run()
    assert not page.exception and "30.0 mm" in page.subheader[-1].value
    assert [button.proto.url for button in page.get("download_button")] == before


def test_fullwidth_numeric_fields_and_bad_superscripts(page):
    page.text_input(key="heights_mm").set_value("４０，２０、３Ｅ＋１").run()
    page.text_input(key="max_deflection_mm").set_value("２ｅ−１").run()
    page.button(key="calculate").click().run()
    assert not page.exception and "40.0 mm" in page.success[0].value
    for bad in ("5²", "①", "３Ｅ－２mm", "３，３．０", "−３"):
        page.text_input(key="heights_mm").set_value(bad).run()
        assert page.error and not page.get("download_button") and page.button(key="calculate").disabled


def test_selection_does_not_repeat_comparison(page, monkeypatch):
    import beam
    calls = []

    def record(*args):
        calls.append(args)
        return compare(*args)

    monkeypatch.setattr(beam, "compare", record)
    page.button(key="calculate").click().run()
    assert len(calls) == 1
    page.pills[0].set_value(2).run()
    assert "40.0 mm" in page.subheader[-1].value
    page.button(key="return_default").click().run()
    page.segmented_control(key="view").set_value("截面").run()
    assert len(calls) == 1 and not page.exception
    page.text_input(key="width_mm").set_value("22").run()
    assert not page.get("download_button")
    page.button(key="calculate").click().run()
    assert len(calls) == 2 and calls[-1][0].width_mm == 22


def test_session_isolation_and_unannounced_changes(page):
    page.text_input(key="length_mm").set_value("345").run()
    page.button(key="calculate").click().run()
    second = AppTest.from_file(str(Path(__file__).parents[1] / "app.py"), default_timeout=15).run()
    assert second.button(key="restore").disabled
    assert "previous" not in second.session_state and not second.get("download_button")
    parse(second, "上一组挠度上限=0.2mm")
    assert "没有已确认" in second.error[0].value
    page.run()
    assert page.session_state.previous.beam.length_mm == 345
    assert page.get("download_button")
    page.session_state.confirmed_snapshot = ("失效状态",)
    page.run()
    assert not page.session_state.confirmed and not page.get("download_button")


def upload_bundle(page, content, name="查看项.zip", mime="application/zip"):
    page.file_uploader[0].upload(name, content, mime).run()
    assert not page.exception
    button = next(b for b in page.button if b.label == "复算并载入表单")
    assert not button.disabled
    button.click().run()
    assert not page.exception


def test_reload_decision_recomputes_before_restore(page, monkeypatch):
    from plan_report import report_html
    from planner import Search, STIFF, generate
    import local_llm
    monkeypatch.setattr(local_llm, "installed", lambda: False)
    search = Search(STIFF, 3, 10, (18,20,22), 20, 40, 1, 5, .35)
    plan = generate(EXAMPLE, .5, search)
    decision = report_html(plan).encode()
    page.text_input(key="length_mm").set_value("654").run()
    upload_bundle(page, decision.replace(b"2.9673", b"1.9673"), "bad.html", "text/html")
    assert "不一致" in page.error[0].value and page.text_input(key="length_mm").value == "654"
    upload_bundle(page, decision, "decision.html", "text/html")
    assert not page.get("download_button") and page.button(key="calculate").disabled
    assert float(page.session_state.length_mm) == 600 and page.session_state.heights_mm == ""
    assert page.session_state.plan_search == search
    page.button(key="plan_generate").click().run()
    assert not page.exception and page.session_state.plan_result[1] == plan


@pytest.mark.parametrize("limit", [.5, .1])
def test_reopen_downloaded_view_requires_confirmation(page, limit):
    from datetime import datetime, timezone
    from bundle import pack
    from report import curve_csv
    from solid import step_model

    rows, best = compare(EXAMPLE, (40, 20, 30), limit)
    stamp = datetime.now(timezone.utc)
    selected = rows[1]
    html = report(EXAMPLE, rows, limit, best, selected).encode()
    data = pack(html, curve_csv(EXAMPLE, selected), step_model(EXAMPLE, selected, stamp), stamp)
    upload_bundle(page, data)
    assert not page.dataframe and not page.get("download_button")
    assert page.button(key="restore").disabled and not page.button(key="calculate").disabled
    assert set(page.session_state.sources.values()) == {"下载包复算"}
    page.button(key="calculate").click().run()
    assert "20.0 mm" in page.subheader[-1].value
    assert not any("确认后恢复" in i.value for i in page.info)
    assert bool(page.success) == bool(best)
    page.button(key="return_default").click().run()
    assert ("30.0 mm" if best else "40.0 mm") in page.subheader[-1].value
    # 将查看索引从有效变为越界，不能沿用已下载的选择。
    upload_bundle(page, data)
    page.text_input(key="heights_mm").set_value("32").run()
    page.button(key="calculate").click().run()
    assert not page.exception and "32.0 mm" in page.subheader[-1].value


def test_bad_package_keeps_valid_history_and_edited_fields(page):
    page.button(key="calculate").click().run()
    valid = page.session_state.previous
    page.text_input(key="length_mm").set_value("800").run()
    upload_bundle(page, b"not a zip")
    assert "未载入下载包" in page.error[0].value
    assert not page.get("download_button") and page.session_state.previous == valid
    assert page.text_input(key="length_mm").value == "800"
    page.button(key="restore").click().run()
    assert not page.error and float(page.text_input(key="length_mm").value) == 600


def test_preview_confirm_uses_only_displayed_values(page):
    page.button(key="parse").click().run()
    assert any("长度 600.0 mm" in m.value and "20.0, 30.0, 40.0" in m.value for m in page.markdown)
    # 同一个事件批次里失焦更新了上限，用户仍点着先前预览的确认按钮。
    page.text_input(key="max_deflection_mm").set_value("0.2")
    page.button(key="confirm_preview").click().run()
    assert not page.exception and not page.dataframe and "previous" not in page.session_state
    assert any("自由端下挠 ≤ 0.2 mm" in m.value for m in page.markdown)
    page.button(key="confirm_preview").click().run()
    assert "40.0 mm" in page.success[0].value and not page.exception
    assert page.session_state.previous.max_deflection_mm == .2
    page.text_input(key="width_mm").set_value("-1").run()
    assert all(b.key != "confirm_preview" for b in page.button)
    assert not page.get("download_button")


def test_pending_or_unchecked_draft_has_no_preview_button(page):
    page.text_area(key="request").set_value("我想做个能扛 5 公斤的支架。").run()
    assert all(b.key != "confirm_preview" for b in page.button)
    page.button(key="parse").click().run()
    page.text_input(key="answer").set_value("长60cm，宽20mm，高30mm，力值50N，"
                                            "E=200GPa，密度7850kg/m³，挠度上限0.5mm").run()
    page.button(key="fill").click().run()
    assert all(b.key != "confirm_preview" for b in page.button)
    page.checkbox(key="conditions").check().run()
    page.button(key="confirm_preview").click().run()
    assert page.success and not page.exception
