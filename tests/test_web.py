from math import nextafter
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from beam import compare
from demo import EXAMPLE, HEIGHTS_MM
from views import geometry, curve, report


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


def upload_bundle(page, content):
    page.file_uploader[0].upload("查看项.zip", content, "application/zip").run()
    assert not page.exception
    button = next(b for b in page.button if b.label == "复算并载入表单")
    assert not button.disabled
    button.click().run()
    assert not page.exception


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
