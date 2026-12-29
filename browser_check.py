"""本地 Chrome 浏览器冒烟测试。由项目根目录运行。"""
import base64
import csv
import json
import os
import re
from pathlib import Path
from math import isclose
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler

from websockets.sync.client import connect

from bundle import unpack
from demo import EXAMPLE, PROMPT
from planner import BALANCED, STIFF, Search, generate
from plan_report import verify_plan_report, plan_csv, report_html
from portfolio import Duty, Space, CARDS, RECT, optimize
from portfolio_report import verify as verify_portfolio, csv_bytes, html_bytes
from profile_geometry import dxf, stl
from report_check import verify
from step_check import check_step


def until(check, timeout=12):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            value = check()
            if value:
                return value
        except (OSError, IndexError):
            pass
        time.sleep(.12)
    raise TimeoutError(check)


def exercise(ws, folder, url):
    serial = 0
    deadline = time.monotonic() + (250 if "--quadratic" in sys.argv else 120)

    def call(method, **params):
        nonlocal serial
        if time.monotonic() > deadline and method != "Browser.close":
            raise TimeoutError("浏览器交互超过 120 秒")
        serial += 1
        ws.send(json.dumps(dict(id=serial, method=method, params=params)))
        while True:
            packet = json.loads(ws.recv(timeout=8))
            if packet.get("id") == serial:
                if "error" in packet:
                    raise RuntimeError(packet)
                return packet["result"]

    def js(code):
        response = call("Runtime.evaluate", expression=code, returnByValue=True)
        if "exceptionDetails" in response:
            raise RuntimeError(response)
        return response["result"].get("value")

    def navigate(target=None):
        # 等待新页面的加载事件，避免在旧执行上下文被销毁时读 DOM。
        call("Page.enable")
        if target is None:
            call("Page.reload", ignoreCache=True)
        else:
            call("Page.navigate", url=target)
        while json.loads(ws.recv(timeout=12)).get("method") != "Page.loadEventFired":
            pass
        call("Page.disable")

    def check_print(html, name, expected_pages=2):
        # 最后才离开应用。以下载字节构造独立文档，避免访问本机其他文件。
        data = base64.b64encode(html.encode()).decode()
        navigate("data:text/html;charset=utf-8;base64," + data)
        until(lambda: js("document.readyState==='complete' && !!document.querySelector('article ol')"))
        for media, width in (("screen", 390), ("print", 680)):
            call("Emulation.setEmulatedMedia", media=media)
            call("Emulation.setDeviceMetricsOverride", width=width, height=1050,
                 deviceScaleFactor=1, mobile=False)
            assert js("""(()=>{
                const graphs=[...document.querySelectorAll('svg')];
                return document.documentElement.scrollWidth<=innerWidth && graphs.length===2 &&
                    graphs.every(g=>[...g.querySelectorAll('text')].every(t=>{
                        const b=t.getBBox();
                        return b.x>=0 && b.y>=0 && b.x+b.width<=g.viewBox.baseVal.width
                            && b.y+b.height<=g.viewBox.baseVal.height;
                    })) && (!matchMedia('print').matches ||
                        [...document.querySelectorAll('td,th,section')].every(e=>e.scrollWidth<=e.clientWidth+1));
            })()"""), (name, media)
        pdf = base64.b64decode(call("Page.printToPDF", preferCSSPageSize=True,
                                    printBackground=False, displayHeaderFooter=False)["data"])
        pages = len(re.findall(rb"/Type */Page\b", pdf))
        print(name, "打印页数", pages, flush=True)
        assert pdf.startswith(b"%PDF-") and pages == expected_pages, (name, pages)
        if name == "推荐 30 查看 40" and "--report-screen" in sys.argv:
            call("Emulation.setEmulatedMedia", media="screen")
            call("Emulation.setDeviceMetricsOverride", width=960, height=1080,
                 deviceScaleFactor=1, mobile=False)
            Path("docs").mkdir(exist_ok=True)
            for selector in ("main", "article"):
                box = js(f"document.querySelector('{selector}').getBoundingClientRect().toJSON()")
                clip = {key:box[key] for key in ("x", "y", "width", "height")}
                image = call("Page.captureScreenshot", captureBeyondViewport=True, clip=dict(clip, scale=1))
                Path(f"docs/report-{selector}.png").write_bytes(base64.b64decode(image["data"]))

    def check_plan_print(plan,*,joint=False):
        if joint:
            content = html_bytes(plan)
            assert verify_portfolio(content) == (plan,0)
            lines = len(plan.shortlist) + len(plan.leaders())
            if plan.space.checks.enabled:
                lines += len(plan.space.checks.loads(plan.duty)) * (2 if plan.ranked else 1)
        else:
            content = report_html(plan).encode()
            assert verify_plan_report(content) == plan
            lines = plan.total
        navigate("data:text/html;charset=utf-8;base64," + base64.b64encode(content).decode())
        until(lambda: js("document.readyState==='complete' && document.querySelectorAll('tbody tr').length")
              == lines)
        call("Emulation.setEmulatedMedia", media="screen")
        call("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=1, mobile=False)
        assert js("document.documentElement.scrollWidth <= innerWidth")
        call("Emulation.setEmulatedMedia", media="print")
        call("Emulation.setDeviceMetricsOverride", width=1024, height=750, deviceScaleFactor=1, mobile=False)
        assert js("""[...document.querySelectorAll('td,th')].every(e=>e.scrollWidth<=e.clientWidth+1)""")
        pdf = base64.b64decode(call("Page.printToPDF", preferCSSPageSize=True, printBackground=False,
                                    displayHeaderFooter=False)["data"])
        pages = len(re.findall(rb"/Type */Page\b", pdf))
        assert pdf.startswith(b"%PDF-") and pages >= max(1, lines//40), pages
        print(f"决策单 {plan.total} 项，{len(plan.ranked)} 项入围，打印 {pages} 页。", flush=True)

    def wait_for(text):
        try:
            until(lambda: text in js("document.body.innerText"))
        except TimeoutError as exc:
            state = js("""document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state')""")
            raise TimeoutError(f"等待页面文字「{text}」超时，Streamlit 状态 {state}") from exc
        print("已显示", text, flush=True)

    def click(element, dx=None, dy=None):
        x, y = js(f"""(()=>{{const e={element};e.scrollIntoView({{block:'center'}});
            const r=e.getBoundingClientRect();return [r.left+{dx or 'r.width/2'}, r.top+{dy or 'r.height/2'}]}})()""")
        mouse_click(x, y, wait_for_grid=dx is not None)

    def mouse_click(x, y, *, wait_for_grid=False):
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
            if kind == "mouseMoved" and wait_for_grid:
                # 表格在滚动后异步更新画布的命中区域，等两帧再按下。
                call("Runtime.evaluate", awaitPromise=True, expression="""
                    new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(true))))
                """)

    def tap(x, y):
        call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[dict(x=x, y=y)])
        time.sleep(.1)
        call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def stable_point(element):
        # 图表可能先于按钮出现。连续两次命中同一点后只发送一次操作。
        previous = None

        def ready():
            nonlocal previous
            point = js(f"""(()=>{{
                const app=document.querySelector('[data-testid=stApp]');
                if (app?.getAttribute('data-test-script-state')!=='notRunning') return null;
                const e={element};
                if (!e || e.disabled || e.getAttribute('aria-disabled')==='true') return null;
                const center=()=>{{
                    const r=e.getBoundingClientRect();
                    const x=r.x+r.width/2,y=r.y+r.height/2;
                    return r.width && r.height && e.contains(document.elementFromPoint(x,y)) ? [x,y] : null;
                }};
                // 弹层内的按钮已经可见时，不要再次滚动并触发弹层重新定位。
                const visible=center();
                if (visible) return visible;
                e.scrollIntoView({{block:'center',behavior:'instant'}});
                return null;
            }})()""")
            stable = point and point == previous
            previous = point
            return point if stable else None

        try:
            return until(ready)
        except TimeoutError as exc:
            raise TimeoutError(f"操作目标未就绪或被遮挡，{element}") from exc

    def tap_element(element):
        tap(*stable_point(element))

    def button(label):
        target = f"[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='{label}')"
        mouse_click(*stable_point(target))

    def snapshot(name):
        if "--screens" in sys.argv:
            dest = Path("docs")
            dest.mkdir(exist_ok=True)
            (dest / (name + ".png")).write_bytes(base64.b64decode(call("Page.captureScreenshot")["data"]))

    def capture_panel(name, element):
        if "--screens" not in sys.argv and "--trial-screens" not in sys.argv:
            return
        js(f"({element}).scrollIntoView({{block:'center',behavior:'instant'}})")
        # 展开动画结束后，只截取本轮要展示的控件。
        until(lambda: js(f"({element}).getAnimations({{subtree:true}}).every(a=>a.playState!=='running')"))
        box = js(f"({element}).getBoundingClientRect().toJSON()")
        clip = {key: box[key] for key in ("x", "y", "width", "height")}
        data = call("Page.captureScreenshot", clip=dict(clip, scale=1 if name in ("advisor", "planner", "portfolio", "cases", "shaft","combined","drive","gears") else 1.5))["data"]
        Path(f"docs/{name}.png").write_bytes(base64.b64decode(data))

    def replace_text(element, text, *, submit=True):
        mouse_click(*stable_point(element))
        until(lambda: js(f"document.activeElement===({element})"))
        call("Input.dispatchKeyEvent", type="keyDown", modifiers=2, key="a", code="KeyA", windowsVirtualKeyCode=65)
        call("Input.dispatchKeyEvent", type="keyUp", key="a", code="KeyA", windowsVirtualKeyCode=65)
        call("Input.insertText", text=text)
        if submit:
            js("document.activeElement.blur()")

    def no_downloads():
        return js("""![...document.querySelectorAll('[data-testid=stDownloadButton] button')]
            .some(e=>getComputedStyle(e).visibility==='visible')""")

    def check_edit_guard(element, value, message, index):
        # 用原来的坐标点击，专门覆盖输入框失焦与下载发生在同一次点击的情形。
        replace_text(element, value, submit=False)
        until(lambda: js("!!document.querySelector('[data-testid=InputInstructions] span')"))
        assert js("""[...document.querySelectorAll('.st-key-comparison *')]
            .every(e=>getComputedStyle(e).visibility==='hidden')""")
        assert no_downloads()
        click(f"document.querySelectorAll('[data-testid=stDownloadButton] button')[{index}]")
        wait_for(message)
        until(lambda: js("!document.querySelector('.st-key-comparison')"))
        assert not [p for p in folder.iterdir() if p.is_file()]
        button("恢复上组参数")
        wait_for("已恢复上组参数")
        until(lambda: js("""document.querySelector('textarea').value==='' &&
            Number(document.querySelector('.st-key-force_n input').value)===50 &&
            Number(document.querySelector('.st-key-width_mm input').value)===20"""))
        assert no_downloads()
        button("确认并计算")
        wait_for("下载 HTML 计算书")
        verify_view(30, .4)

    def enter_request(text):
        replace_text("document.querySelector('textarea')", text)
        wait_for("需求已修改")
        until(no_downloads)
        button("解析到表单")

    def send_turn(text, response, timeout=12, *, readonly=False, shaft=False):
        container = "document.body" if shaft else "document.querySelector('.st-key-thread_panel')"
        panel = ".st-key-ax_message" if shaft else ".st-key-thread_panel"
        target = f"document.querySelector('{panel} textarea')"
        until(lambda: js(f"!!{target} && !({target}).value"))
        replace_text(target, text, submit=False)
        for event in ("keyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=event, key="Enter", code="Enter", windowsVirtualKeyCode=13)
        until(lambda: response in js(container+"?.innerText || ''"),
              timeout=timeout)
        if readonly:
            until(lambda: not no_downloads())
        else:
            until(no_downloads)
        print("对话通过", text, response, flush=True)

    def close_tags():
        if "回放到表单" in js("document.body.innerText"):
            call("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
            call("Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape", windowsVirtualKeyCode=27)

    def check_suggestion(touch=False):
        wait_for("用近邻建议解析")
        target = "document.querySelector('.st-key-suggest button')"
        initial = js(target + ".getBoundingClientRect().x")
        until(lambda: js("""!!document.querySelector('[data-testid=stPopoverBody] pre')"""))
        assert js("""(()=>{const box=document.querySelector('[data-testid=stPopoverBody]');
            const r=box.getBoundingClientRect();
            return r.left>=0 && r.right<=innerWidth && box.scrollWidth<=box.clientWidth+1})()""")
        if touch:
            tap_element(target)
        else:
            button("用近邻建议解析")
        wait_for("请核对近邻建议")
        assert abs(js(target + ".getBoundingClientRect().x") - initial) < 2
        close_tags()
        assert no_downloads()

    def replay_tags(reply):
        if "回放到表单" not in js("document.body.innerText"):
            click("document.querySelector('.st-key-open_tags button')")
        wait_for("标注回复 JSON")
        replace_text("document.querySelector('[class*=st-key-tag_reply_] textarea')", reply)
        wait_for("标注回复待核对")
        assert no_downloads()
        button("回放到表单")
        until(lambda: js("""document.querySelector('[data-testid=stApp]').getAttribute('data-test-script-state')==='notRunning'
              && !document.body.innerText.includes('标注回复待核对')"""))
        close_tags()

    def download(label="下载 HTML 计算书", filename="beam-report.html", *, keep=False):
        until(lambda: js("document.querySelector('[data-testid=stApp]').getAttribute('data-test-script-state')==='notRunning'"))
        button(label)
        path = folder / filename
        until(path.exists)
        raw = path.read_bytes()
        if not keep:
            path.unlink()
        if filename in ("rotor-study.zip","rotor.step","input.json","beam.vtk","rotor-solid.vtk","report.html","comparison.csv","motion.zip","advanced.zip","machine.zip"):
            return raw
        if filename=="shaft-design.zip":
            from shaft_bundle import verify_zip
            return verify_zip(raw)
        if filename.endswith(".zip"):
            html, curve, step = unpack(raw)
            verify(html, curve=curve, step=step)
            return html, curve, step
        content = raw.decode("utf-8")
        if filename == "design-plan.html":
            return verify_plan_report(raw)
        if filename == "joint-selection.html":
            return verify_portfolio(raw)
        if filename == "shaft.html":
            from shaft_report import verify as verify_shaft
            return verify_shaft(raw)
        if filename.endswith(".html"):
            verify(content)
        return content

    def load_zip(path):
        if "复算并载入表单" not in js("document.body.innerText"):
            click("document.querySelector('.st-key-open_bundle button')")
        until(lambda: js("!!document.querySelector('input[type=file]')"))
        root = call("DOM.getDocument")["root"]["nodeId"]
        node = call("DOM.querySelector", nodeId=root, selector="input[type=file]")["nodeId"]
        call("DOM.setFileInputFiles", nodeId=node, files=[str(path)])
        wait_for(f"已接收 {path.name}（{path.stat().st_size} 字节）")
        button("复算并载入表单")

    call("Browser.setDownloadBehavior", behavior="allow", downloadPath=str(folder))
    height = 3000 if "--drive" in sys.argv else 2600 if "--shaft" in sys.argv or "--combined" in sys.argv else 2300 if "--cases" in sys.argv else 2100 if any(x in sys.argv for x in ("--advisor","--planner","--portfolio")) else (1160 if "--local-llm" in sys.argv else 1420)
    call("Emulation.setDeviceMetricsOverride", width=1560, height=height, deviceScaleFactor=1, mobile=False)
    try:
        navigate(url)
        wait_for("解析到表单")
        # 首屏的解析输入先出现，后面的设计开关可能还没有挂载。
        until(lambda: js("document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state')==='notRunning'"))
        if "--rotor" in sys.argv:
            from rotor import assess,example_settings
            from rotor_input import decode
            from rotor_report import restore,build
            from shaft import gear_example
            link = js("""[...document.links].find(a=>a.textContent.includes('轴系联算与三维有限元'))?.href""")
            assert link and link.endswith("?part=rotor") and link.startswith(url.rstrip("/"))
            call("Emulation.setDeviceMetricsOverride",width=1400,height=2600,deviceScaleFactor=1,mobile=False)
            navigate(link)
            wait_for("确认并联算轴系")
            if "--local-llm" not in sys.argv and js("!!document.querySelector('.st-key-ax_ai input:checked')"):
                click("document.querySelector('.st-key-ax_ai label')")
                until(lambda: js("!document.querySelector('.st-key-ax_ai input').checked"))
            def confirm_study():
                button("确认并联算轴系")
                until(lambda: "联合初选 Ø30 mm" in js("document.body.innerText"),timeout=45)
                if "--local-llm" in sys.argv:
                    wait_for("Qwen3-4B 组织解读")
            def panel(name):
                label = f"[...document.querySelectorAll('.st-key-rt_panel label')].find(x=>x.innerText.trim()==='{name}')"
                mouse_click(*stable_point(label))
            def wait_for_hours(value):
                # 对话反馈先于输入框回填，下载区也可能在界面重绘前先隐藏。
                until(lambda: js(f"""
                    document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state')==='notRunning'
                    && document.querySelector('.st-key-rt_hours input')?.value==='{value}'
                    && !document.querySelector('.st-key-rt_results')
                """))
            confirm_study()
            until(lambda: js("document.querySelector('.st-key-rt_results img')?.naturalWidth>0"))
            send_turn("为什么不选6004","A 端 6004 的 L10h",shaft=True)
            send_turn("哪个组合最伤轴","组合 2 贡献",shaft=True)
            panel("轴承与疲劳")
            wait_for("哪些组合消耗疲劳寿命")
            wait_for("B 端初选 6004")
            send_turn("组合2占比改为40%会怎样","重新初选 6204",shaft=True)
            button("预演寿命与选型")
            wait_for("最高为 36%")
            wait_for("11482.47 h")
            assert js("document.querySelector('.st-key-rt_shares input').value==='70、20、10'")
            panel("装配设计")
            wait_for("爆炸视图")
            mouse_click(*stable_point("document.querySelector('.st-key-rt_explode label')"))
            until(lambda: js("document.querySelector('.st-key-rt_explode input:checked')!==null && !!document.querySelector('.st-key-rt_scene canvas')"))
            if "--simulation" in sys.argv:
                button("生成并复核装配 STEP")
                wait_for("9 个实体回读通过")
                step=download("下载多实体 STEP","rotor.step")
                assert step.count(b"MANIFOLD_SOLID_BREP")==9
            if "--screens" in sys.argv:
                time.sleep(.8)
                capture_panel("rotor", "document.querySelector('.st-key-rt_results')")
            panel("梁有限元")
            wait_for("20 个梁单元")
            assert b"POINTS 21 double" in download("下载梁网格 VTK","beam.vtk")
            if "--simulation" in sys.argv:
                panel("三维实体")
                button("运行三维有限元")
                until(lambda: "下载三维结果 VTK" in js("document.body.innerText"),timeout=60)
                until(lambda: js("!!document.querySelector('.st-key-rt_solid_plot canvas')"))
                vtk=download("下载三维结果 VTK","rotor-solid.vtk")
                assert b"POINTS 4763 double" in vtk and b"CELL_TYPES 4096" in vtk
                comparison=download("下载三维对照 CSV","comparison.csv")
                assert len(comparison.decode("utf-8-sig").splitlines())==4
                send_turn("三维复核结果","最大相对扭角幅值",readonly=True,shaft=True)
                label = "[...document.querySelectorAll('.st-key-rt_level label')].find(x=>x.innerText.trim()==='装配轴标准')"
                mouse_click(*stable_point(label))
                wait_for("轴身有两处键槽")
                until(lambda: "下载三维结果 VTK" not in js("document.body.innerText"))
                button("运行三维有限元")
                until(lambda: "下载三维结果 VTK" in js("document.body.innerText"),timeout=60)
                wait_for("四面体体积")
                tetra=download("下载三维结果 VTK","rotor-solid.vtk")
                assert b"\n24\n24\n" in tetra
                comparison=download("下载三维对照 CSV","comparison.csv").decode("utf-8-sig")
                assert len(comparison.splitlines())==7 and "装配轴标准" in comparison
                if "--screens" in sys.argv:
                    time.sleep(.8)
                    capture_panel("rotor-solid", "document.querySelector('.st-key-rt_results')")
            panel("接触与振动")
            button("计算接触与振动")
            wait_for("下载接触与振动 ZIP")
            from io import BytesIO as MotionBuffer
            from zipfile import ZipFile as MotionZip
            with MotionZip(MotionBuffer(download("下载接触与振动 ZIP","motion.zip"))) as archive:
                assert archive.testzip() is None and "sweep.csv" in archive.namelist()
                assert "400.508 Hz" in archive.read("motion.html").decode()
            send_turn("预紧力够吗","剩余夹紧力 1087.594 N",readonly=True,shaft=True)
            send_turn("限速内最大振幅","样本最大振幅为 3.41678 μm",readonly=True,shaft=True)
            if "--simulation" in sys.argv:
                panel("热接触与优化")
                button("自动迭代优化")
                until(lambda: "下载热接触与优化 ZIP" in js("document.body.innerText"),timeout=95)
                until(lambda: js("!!document.querySelector('.st-key-ad_3d canvas')"))
                with MotionZip(MotionBuffer(download("下载热接触与优化 ZIP","advanced.zip"))) as archive:
                    assert archive.testzip() is None and len(archive.namelist())==15
                    assert "mesh_check.csv" in archive.namelist()
                    assert b"temperature_C" in archive.read("hub1.vtk")
                    assert "23448.71" in archive.read("advanced.html").decode()
                    assert len(archive.read("iterations.csv").splitlines())==6
                    if "--local-llm" in sys.argv:
                        assert "Qwen3-4B 选点" in archive.read("iterations.csv").decode("utf-8-sig")
                send_turn("临界转速是多少","同步交点）约 23448.71 r/min",readonly=True,shaft=True)
                send_turn("自动优化结果","已验证项中推荐",readonly=True,shaft=True)
                panel("整机瞬态")
                button("计算整机瞬态")
                until(lambda: "下载整机瞬态 ZIP" in js("document.body.innerText"),timeout=75)
                until(lambda: js("!!document.querySelector('.st-key-mc_3d canvas')"))
                with MotionZip(MotionBuffer(download("下载整机瞬态 ZIP","machine.zip"))) as transient:
                    assert transient.testzip() is None and len(transient.namelist())==11
                    assert b"gauss_max_PEEQ" in transient.read("peak.vtk")
                send_turn("有没有屈服","未检出塑性累积",readonly=True,shaft=True)
                button("时间步减半")
                until(lambda: "ZIP 已包含 checks.csv" in js("document.body.innerText"),timeout=90)
                with MotionZip(MotionBuffer(download("下载整机瞬态 ZIP","machine.zip"))) as checked:
                    assert checked.testzip() is None and len(checked.namelist())==13
                    assert len(checked.read("time-history.csv").splitlines())==20
                    assert len(checked.read("checks.csv").splitlines())==8
                send_turn("整机精度","两档均未检出塑性累积",readonly=True,shaft=True)
                button("运行自适应加密")
                until(lambda: "ZIP 增加 convergence.csv" in js("document.body.innerText"),timeout=80)
                with MotionZip(MotionBuffer(download("下载整机瞬态 ZIP","machine.zip"))) as refined:
                    assert refined.testzip() is None and len(refined.namelist())==17
                    assert "adaptive-last.vtk" in refined.namelist()
                    assert len(refined.read("convergence.csv").splitlines())>=4
                send_turn("塑性峰值在哪","最后完成的网格未检出塑性累积",readonly=True,shaft=True)
                if "--quadratic" in sys.argv:
                    mouse_click(*stable_point("document.querySelector('.st-key-mc_order input')"))
                    item = "[...document.querySelectorAll('[role=option]')].find(el=>el.innerText.includes('27 节点'))"
                    mouse_click(*stable_point(item))
                    wait_for("启用局部应力集中分析")
                    until(lambda: "下载整机瞬态 ZIP" not in js("document.body.innerText"))
                    button("计算整机瞬态")
                    until(lambda: "下载整机瞬态 ZIP" in js("document.body.innerText"),timeout=115)
                    tab = "[...document.querySelectorAll('[role=tab]')].find(el=>el.textContent.includes('局部应力集中'))"
                    mouse_click(*stable_point(tab))
                    until(lambda: js("!!document.querySelector('.st-key-mc_local .js-plotly-plot')"))
                    send_turn("应力集中在哪","同截面名义值",readonly=True,shaft=True)
                    with MotionZip(MotionBuffer(download("下载整机瞬态 ZIP","machine.zip"))) as curved:
                        assert curved.testzip() is None and json.loads(curved.read("cycle.json"))["order"]==2
                        assert len(json.loads(curved.read("geometry.json"))["cells"][0])==27
                        assert "hotspots.csv" in curved.namelist() and "sections.csv" in curved.namelist()
            panel("下载与复算")
            spec=gear_example()
            cfg=example_settings(spec)
            assert decode(download("下载输入 JSON","input.json"))==(spec,cfg,30,2)
            button("复算并生成联算包")
            wait_for("下载轴系联算 ZIP")
            study,d,case=restore(download("下载轴系联算 ZIP","rotor-study.zip",keep=True))
            assert (study,d,case)==(assess(spec,cfg),30,2)
            report=download("下载联算报告 HTML","report.html")
            assert report==build(study,study.select(d),case)[0]["report.html"]
            send_turn("目标寿命改为18000小时","请核对运行占比",shaft=True)
            wait_for_hours(18000)
            confirm_study()
            wait_for("B 端初选 6204")
            root=call("DOM.getDocument")["root"]["nodeId"]
            node=call("DOM.querySelector",nodeId=root,selector=".st-key-rt_import input[type=file]")["nodeId"]
            call("DOM.setFileInputFiles",nodeId=node,files=[str(folder/"rotor-study.zip")])
            wait_for("联算包复算一致")
            until(no_downloads)
            wait_for_hours(12000)
            confirm_study()
            wait_for("B 端初选 6004")
            panel("下载与复算")
            wait_for("下载输入 JSON")
            entry="document.querySelector('.st-key-rt_shares input')"
            replace_text(entry,"60,15,5",submit=False)
            until(no_downloads)
            js("document.activeElement.blur()")
            wait_for("占比之和必须为 100%")
            call("Emulation.setDeviceMetricsOverride",width=360,height=780,deviceScaleFactor=1,mobile=True)
            until(lambda:js("innerWidth===360 && document.documentElement.scrollWidth<=innerWidth"))
            navigate("data:text/html;charset=utf-8;base64,"+base64.b64encode(report).decode())
            assert js("document.documentElement.scrollWidth<=innerWidth && document.querySelectorAll('table').length===6")
            call("Emulation.setEmulatedMedia", media="print")
            call("Emulation.setDeviceMetricsOverride",width=1024,height=750,deviceScaleFactor=1,mobile=False)
            assert js("[...document.querySelectorAll('.scroll')].every(e=>e.scrollWidth<=e.clientWidth+1)")
            pdf = base64.b64decode(call("Page.printToPDF", preferCSSPageSize=True)["data"])
            assert pdf.startswith(b"%PDF-")
            print("轴系联算、装配与梁仿真、改参、下载复算、恢复、窄屏和打印通过。",flush=True)
            return
        if any(m in sys.argv for m in ("--shaft","--drive","--gears")):
            from shaft import design,Spec,drive_example,gear_example
            from shaft_geometry import key_step
            gears = "--gears" in sys.argv
            drive = "--drive" in sys.argv or gears
            if gears:
                call("Emulation.setDeviceMetricsOverride",width=1500,height=3450,deviceScaleFactor=1,mobile=False)
            from shaft_geometry import step as shaft_step,stl as shaft_stl,dxf as shaft_dxf
            from shaft_report import csv_bytes as shaft_csv
            link = js("""[...document.links].find(a=>a.textContent.includes('打开阶梯传动轴设计'))?.href""")
            assert link and link.endswith("?part=shaft") and link.startswith(url.rstrip("/")), link
            navigate(link)
            wait_for("确认并校核传动轴")
            def offline():
                if "--local-llm" not in sys.argv and js("!!document.querySelector('.st-key-ax_ai input:checked')"):
                    click("document.querySelector('.st-key-ax_ai label')")
                    until(lambda: js("!document.querySelector('.st-key-ax_ai input').checked"))
            offline()
            if gears:
                button("载入直齿轮正反转示例")
                wait_for("已载入直齿轮正反转示例")
            elif drive:
                button("载入功率与平键示例")
                wait_for("已载入功率与平键示例")
            button("确认并校核传动轴")
            until(lambda: "轴实体 STEP" in js("document.body.innerText"),timeout=40)
            wait_for("推荐轴身")
            wait_for("梁单元独立复核 · 10 / 10 项一致")
            if "--local-llm" in sys.argv:
                wait_for("Qwen3-4B 组织解读")
            until(lambda: js("!!document.querySelector('.st-key-ax_model canvas')"))
            capture_panel("gears" if gears else "drive" if drive else "shaft","document.querySelector('.st-key-ax_results')")
            if gears:
                send_turn("为什么反向结果不同","只有切向力换向",readonly=True,shaft=True)
            send_turn("组合2怎么算的","(-1736.236, -631.9381) N" if gears else "(-202, 1095) N",readonly=True,shaft=True)
            send_turn("哪项最接近上限","91.8643%" if gears else "96.8882%" if drive else "80.8738%",readonly=True,shaft=True)
            p,i,j = download("下载轴核算单","shaft.html",keep=True)
            assert p==design(gear_example() if gears else drive_example() if drive else Spec()) and (i,j)==(0,1)
            assert download("打包下载传动轴 ZIP","shaft-design.zip",keep=True)==(p,i,j)
            from zipfile import ZipFile
            with ZipFile(folder/"shaft-design.zip") as archive:
                assert archive.read("shaft.html")==(folder/"shaft.html").read_bytes()
                assert len(archive.read("beam-check.csv").splitlines())==1+10*len(p.spec.combos)
            D = p.best.diameter
            assert download("下载组合 CSV","shaft.csv").encode()==shaft_csv(p)
            assert download("轴截面 DXF","shaft.dxf").encode()==shaft_dxf(p.spec,D)
            assert download("轴网格 STL","shaft.stl").encode()==shaft_stl(p.spec,D)
            assert download("轴实体 STEP","shaft.step").split("DATA;")[-1]==shaft_step(p.spec,D).decode().split("DATA;")[-1]
            if drive:
                assert download("单根平键 STEP","key.step").split("DATA;")[-1]==key_step(p.spec.key).decode().split("DATA;")[-1]
            selector = "document.querySelector('.st-key-ax_rpm input')" if drive else "document.querySelector('.st-key-ax_torque_nm input')"
            replace_text(selector,"80",submit=False)
            until(no_downloads)
            js("document.activeElement.blur()")
            until(lambda: js("!document.querySelector('.st-key-ax_results')"))
            root = call("DOM.getDocument")["root"]["nodeId"]
            node = call("DOM.querySelector",nodeId=root,selector=".st-key-ax_import input[type=file]")["nodeId"]
            source="shaft-design.zip" if drive else "shaft.html"
            call("DOM.setFileInputFiles",nodeId=node,files=[str(folder/source)])
            wait_for("传动轴整包复算一致" if drive else "传动轴核算单复算一致")
            assert no_downloads()
            button("确认并校核传动轴")
            until(lambda: "轴实体 STEP" in js("document.body.innerText"),timeout=40)
            assert js(selector+".value")==("1100" if drive else "65")
            if not drive:
                button("从空白开始设计")
                wait_for("还需补充 20 项")
                send_turn("轴承跨距300mm，轴颈直径20mm，轴颈长18mm，轮毂1位置80mm，轮毂2位置220mm，轮毂宽32mm",
                          "还需补充 14 项",shaft=True)
                send_turn("轴身直径22、24、25、28、30、32、35、38、40mm","还需补充 13 项",shaft=True)
                send_turn("轮毂1侧向力300N，轮毂1向下850N，轮毂2侧向力-400N，轮毂2向下500N，扭矩65Nm",
                          "还需补充 8 项",shaft=True)
                send_turn("弹性模量200GPa，泊松比0.3，密度7850kg/m³，屈服强度200MPa","还需补充 4 项",shaft=True)
                send_turn("安全系数至少2，位移上限0.15mm，扭角上限0.25°","还需补充 1 项",shaft=True)
                send_turn("新增组合1、1、1","9 项 × 1 组",shaft=True)
                button("确认并校核传动轴")
                until(lambda: "轴实体 STEP" in js("document.body.innerText"),timeout=40)
                assert "Ø24 mm" in js("document.querySelector('.st-key-ax_results .j-lead').innerText")
            call("Emulation.setDeviceMetricsOverride",width=390,height=940,deviceScaleFactor=1,mobile=True)
            until(lambda: js("document.documentElement.scrollWidth<=innerWidth"))
            data = base64.b64encode((folder/"shaft.html").read_bytes()).decode()
            navigate("data:text/html;charset=utf-8;base64,"+data)
            until(lambda: js(f"document.querySelectorAll('table').length==={7 if gears else 6 if drive else 5}"))
            assert js("document.documentElement.scrollWidth<=innerWidth")
            call("Emulation.setEmulatedMedia",media="print")
            pdf = base64.b64decode(call("Page.printToPDF",preferCSSPageSize=True,displayHeaderFooter=False)["data"])
            assert pdf.startswith(b"%PDF-")
            print("直齿轮正反转、七项下载、恢复与打印通过。" if gears else "功率平键七项下载、重载、改参、窄屏和打印通过。" if drive else "阶梯轴六项下载、重载、改参、窄屏和打印通过。",flush=True)
            return
        if "--plan-print" in sys.argv:
            from demo import case_example,combined_example
            check_plan_print(optimize(*combined_example()),joint=True)
            check_plan_print(optimize(*case_example()),joint=True)
            for search in (Search(STIFF, 3, widths=(18,20,22), lower=20, upper=40),
                           Search(budget=2), Search(BALANCED, lower=.1, upper=200, step=.1)):
                check_plan_print(generate(EXAMPLE, .5, search))
            for space in (Space(), Space(clearance=1),
                          Space(Search(lower=.1,upper=600,widths=(20,),step=.1,count=20),
                                CARDS[:1],(RECT,),())):
                check_plan_print(optimize(Duty(600,50,.5),space),joint=True)
            return
        if "--cases" in sys.argv or "--combined" in sys.argv:
            from demo import case_example,combined_example
            combined = "--combined" in sys.argv
            if "--local-llm" not in sys.argv and js("!!document.querySelector('.st-key-dialog_ai input:checked')"):
                click("document.querySelector('.st-key-dialog_ai label')")
                until(lambda: js("!document.querySelector('.st-key-dialog_ai input').checked"))
            mouse_click(*stable_point("document.querySelector('.st-key-joint_active label')"))
            wait_for("载入三工况教学示例")
            button("载入同时加载示例" if combined else "载入三工况教学示例")
            wait_for("已载入三个基础工况" if combined else "已载入三个独立工况")
            button("确认并联合选型")
            expected_count = 17 if combined else 45
            until(lambda: js(f"document.body.innerText.includes('本轮共 231 项，{expected_count} 项入围')"),timeout=95)
            if "--local-llm" in sys.argv:
                wait_for("Qwen3-4B 组织解读")
            wait_for("查看项 · 逐工况校核")
            stable_point("document.querySelector('.st-key-j_html button')")
            until(lambda: js("document.querySelector('.j-section img')?.naturalWidth > 0"))
            capture_panel("combined" if combined else "cases","document.querySelector('.st-key-joint_results')")
            if combined:
                send_turn("哪个组合控制设计","最大弯曲正应力来自组合 2",readonly=True)
                send_turn("组合2怎么算的","工况 2 乘 1.1 后贡献下挠",readonly=True)
            else:
                send_turn("哪个工况控制设计","最大弯曲正应力来自工况 2",readonly=True)
            p,i = download("下载联合选型单","joint-selection.html",keep=True)
            assert i==0 and p==optimize(*(combined_example() if combined else case_example()))
            assert download("下载联合选型全表","joint-options.csv").encode("utf-8")==csv_bytes(p)
            navigate()
            wait_for("解析到表单")
            if js("!!document.querySelector('.st-key-dialog_ai input:checked')"):
                click("document.querySelector('.st-key-dialog_ai label')")
                until(lambda: js("!document.querySelector('.st-key-dialog_ai input').checked"))
            load_zip(folder / "joint-selection.html")
            wait_for("联合选型单复算一致")
            until(no_downloads)
            button("确认并联合选型")
            wait_for("查看项 · 逐工况校核")
            assert download("下载联合选型单","joint-selection.html") == (p,0)
            replace_text("document.querySelector('.st-key-lc_at_2 input')","610",submit=False)
            until(no_downloads)
            js("document.activeElement.blur()")
            wait_for("集中力位置超出梁长")
            print("三工况示例、强度校核、下载、重载与失效保护通过。",flush=True)
            return
        if "--portfolio" in sys.argv:
            if "--local-llm" not in sys.argv and js("!!document.querySelector('.st-key-dialog_ai input:checked')"):
                click("document.querySelector('.st-key-dialog_ai label')")
                until(lambda: js("!document.querySelector('.st-key-dialog_ai input').checked"))
            send_turn("联合选型，宽20 mm，高20到40 mm，壁厚1、2、3 mm，质量优先","可以指定材料")
            button("确认并联合选型")
            until(lambda: js("document.body.innerText.includes('本轮共 693 项，111 项入围')"),timeout=95)
            if "--local-llm" in sys.argv:
                wait_for("Qwen3-4B 组织解读")
            stable_point("document.querySelector('.st-key-j_html button')")
            until(lambda: js("!!document.querySelector('.st-key-joint_mesh canvas')"))
            until(lambda: js("document.querySelector('.j-section img')?.naturalWidth > 0"))
            capture_panel("portfolio","document.querySelector('.st-key-joint_results')")
            send_turn("为什么不选铝合金","总排名第 31 名",readonly=True)
            button("精细搜索至 0.1 mm")
            wait_for("6,633 项")
            wait_for("38.9 × t2 mm")
            send_turn("比较第3和第1名","第 3 名",readonly=True)
            wait_for("查看项与")
            plan,selected = download("下载联合选型单","joint-selection.html",keep=True)
            assert plan.total == 693 and len(plan.ranked)==111 and selected==2
            assert download("下载联合选型全表","joint-options.csv").encode("utf-8") == csv_bytes(plan)
            section = plan.ranked[selected].section
            assert download("下载查看项截面 DXF","section-3.dxf").encode("ascii")==dxf(section)
            assert download("下载查看项实体 STL","beam-3.stl").encode("ascii")==stl(section,600)
            print("联合选型、追问与四份下载逐项核对通过。",flush=True)
            navigate()
            wait_for("解析到表单")
            if js("!!document.querySelector('.st-key-dialog_ai input:checked')"):
                click("document.querySelector('.st-key-dialog_ai label')")
                until(lambda: js("!document.querySelector('.st-key-dialog_ai input').checked"))
            load_zip(folder / "joint-selection.html")
            wait_for("联合选型单复算一致")
            until(no_downloads)
            button("确认并联合选型")
            wait_for("查看项与")
            assert download("下载联合选型单","joint-selection.html") == (plan,selected)
            call("Emulation.setDeviceMetricsOverride",width=360,height=740,deviceScaleFactor=1,mobile=True)
            call("Emulation.setTouchEmulationEnabled",enabled=True,maxTouchPoints=1)
            until(lambda: js("innerWidth===360"))
            until(lambda: js("""[...document.querySelectorAll('.j-lead,.st-key-j_html button,.st-key-joint_mesh')]
                .every(el=>el.getBoundingClientRect().right<=innerWidth+1 && el.getBoundingClientRect().left>=0)"""))
            budget = "document.querySelector('.st-key-j_budget input')"
            replace_text(budget,"0.2",submit=False)
            until(no_downloads)
            js("document.activeElement.blur()")
            until(lambda: js("!document.querySelector('.st-key-joint_results')"))
            tap_element("document.querySelector('.st-key-joint_generate button')")
            wait_for("本轮没有满足全部约束的方案")
            assert not js("!!document.querySelector('.st-key-j_stl')")
            print("联合选型单重载、窄屏修改、无解和过期下载检查通过。",flush=True)
            return
        if "--planner" in sys.argv:
            if "--local-llm" not in sys.argv and js("!!document.querySelector('.st-key-dialog_ai input:checked')"):
                click("document.querySelector('.st-key-dialog_ai label')")
                until(lambda: js("!document.querySelector('.st-key-dialog_ai input').checked"))
            button("确认并计算")
            wait_for("打包下载 ZIP")
            send_turn("生成5个方案，宽18、20、22 mm，高20到40 mm，质量不超过3 kg，刚度优先",
                      "已验证 63 项，13 项入围", timeout=95, readonly=True)
            if "--local-llm" in sys.argv:
                wait_for("Qwen3-4B 组织解读")
            wait_for("采用 18 × 35 mm")
            stable_point("document.querySelector('.st-key-plan_html button')")
            capture_panel("planner", "document.querySelector('.st-key-planner').closest('[data-testid=stExpander]')")
            plan = download("下载选型决策单", "design-plan.html", keep=True)
            assert plan.total == 63 and len(plan.ranked) == 13 and plan.winner.size == "18 × 35 mm"
            assert download("下载全部方案 CSV", "design-options.csv").encode("utf-8") == plan_csv(plan)
            assert "最轻方案为 30.0 mm" in download()
            button("采用 18 × 35 mm")
            wait_for("只保留这一项")
            until(no_downloads)
            button("确认以上参数并计算")
            wait_for("推荐高度 35.0 mm")
            wait_for("打包下载 ZIP")
            html, _, _ = download("打包下载 ZIP", "beam-h35.0mm-limit0.5mm.zip")
            assert "多方案第 1 名" in html
            button("撤回上句")
            wait_for("确认以上参数并计算")
            original = js("document.querySelector('.st-key-heights_mm input').value")
            assert [float(n) for n in original.split(",")] == [20, 30, 40]
            assert float(js("document.querySelector('.st-key-width_mm input').value")) == 20
            until(no_downloads)
            navigate()
            wait_for("解析到表单")
            if "--local-llm" not in sys.argv and js("!!document.querySelector('.st-key-dialog_ai input:checked')"):
                click("document.querySelector('.st-key-dialog_ai label')")
                until(lambda: js("!document.querySelector('.st-key-dialog_ai input').checked"))
            load_zip(folder / "design-plan.html")
            wait_for("决策单复算一致")
            until(no_downloads)
            assert js("document.querySelector('.st-key-heights_mm input').value") == ""
            assert js("document.querySelector('.st-key-plan_budget input').value") == "3"
            assert js("document.querySelector('.st-key-plan_widths input').value") == "18, 20, 22"
            button("确认条件并生成方案")
            until(lambda: js("document.body.innerText.includes('采用 18 × 35 mm')"), timeout=90)
            print("刷新后恢复选型决策单并重新生成通过。", flush=True)
            # 直接触摸操作，检查已有下载、无解、重算、采用和正式结果之间不会串用。
            call("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=1, mobile=True)
            call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=1)
            until(lambda: js("innerWidth===360"))
            until(lambda: js("""[...document.querySelectorAll('.plan-summary,.choices,.st-key-plan_use button')]
                .every(el=>el.getBoundingClientRect().right<=innerWidth+1 && el.getBoundingClientRect().left>=0)"""))
            if js("!!document.querySelector('.st-key-dialog_ai input:checked')"):
                tap_element("document.querySelector('.st-key-dialog_ai label')")
                until(lambda: js("!document.querySelector('.st-key-dialog_ai input').checked"))
            budget = "document.querySelector('.st-key-plan_budget input')"
            replace_text(budget, "2", submit=False)
            until(no_downloads)
            js("document.activeElement.blur()")
            until(lambda: js("!document.querySelector('.st-key-plan_results')"))
            tap_element("document.querySelector('.st-key-plan_generate button')")
            wait_for("不推荐任何一项")
            assert not js("!!document.querySelector('.st-key-plan_use button')")
            replace_text(budget, "3")
            until(no_downloads)
            tap_element("document.querySelector('.st-key-plan_generate button')")
            wait_for("采用 18 × 35 mm")
            # 带帮助文字的按钮还包含一个隐藏的提示控件，按实际可见标签点击。
            tap_element("[...document.querySelectorAll('.st-key-plan_use button')].find(b=>b.offsetWidth>0 && b.offsetHeight>0)")
            wait_for("只保留这一项")
            until(no_downloads)
            tap_element("document.querySelector('.st-key-confirm_preview button')")
            wait_for("推荐高度 35.0 mm")
            print("360 像素触屏预算编辑、无解拦截、重新生成与采用复算通过。", flush=True)
            print("多方案生成、排名、决策单和全量 CSV、采用、下载包复算和撤回通过。", flush=True)
            return
        if "--advisor" in sys.argv:
            button("确认并计算")
            wait_for("打包下载 ZIP")
            send_turn("质量不超过 3 kg，怎么减小下挠？", "试算高度 31 mm", timeout=90, readonly=True)
            if "--local-llm" in sys.argv:
                wait_for("Qwen3-4B 组织解读")
            wait_for("推荐高度 30.0 mm")
            assert "最轻方案为 30.0 mm" in download()
            click("[...document.querySelectorAll('summary')].find(e=>e.textContent.includes('设计助手'))")
            wait_for("预算内该步长允许的最高截面")
            until(lambda: js("document.querySelectorAll('.study-bars .measure').length===6"))
            wait_for("超出质量上限")
            if "--trial-screens" in sys.argv:
                # 展开动画和脚本重排后再以最后一个控件定位截图。
                stable_point("document.querySelector('.st-key-study_explain button')")
                time.sleep(.5)
            capture_panel("advisor", "document.querySelector('.st-key-study').closest('[data-testid=stExpander]')")
            button("把 31 mm 加入候选")
            wait_for("新增候选高度 31.0 mm")
            until(no_downloads)
            button("确认以上参数并计算")
            wait_for("共 4 项")
            wait_for("推荐高度 30.0 mm")
            wait_for("打包下载 ZIP")
            html, _, _ = download("打包下载 ZIP", "beam-h30.0mm-limit0.5mm.zip")
            assert "新增 31.0 mm" in html
            print("设计助手、确认后回填和下载复算通过。", flush=True)
            return
        if "--dialogue" in sys.argv:
            button("确认并计算")
            wait_for("打包下载 ZIP")
            send_turn("改成 25 mm", "指哪一项")
            assert js("document.querySelector('.st-key-calculate button').disabled")
            send_turn("宽度", "→ 25.0 mm")
            send_turn("载荷增加 10 N", "→ 60.0 N")
            button("撤回上句")
            until(lambda: js("Number(document.querySelector('.st-key-force_n input').value)===50"))
            if "--local-llm" in sys.argv:
                send_turn("露在夹具外面的那一段改成 55 cm", "Qwen3-4B 辅助识别", timeout=90)
                wait_for("长度 550.0 mm")
                capture_panel("dialogue", "document.querySelector('.st-key-thread_panel')")
                button("撤回上句")
                until(lambda: js("Number(document.querySelector('.st-key-length_mm input').value)===600"))
            send_turn("挠度上限改成 0.2 mm", "→ 0.2 mm")
            button("确认以上参数并计算")
            wait_for("推荐高度 40.0 mm")
            html, _, step = download("打包下载 ZIP", "beam-h40.0mm-limit0.2mm.zip")
            assert "对话第 2 轮" in html and check_step(step, 600, 25, 40) == 600000
            button("新建对话")
            wait_for("请告诉我伸出长度")
            send_turn("65", "用什么单位")
            send_turn("cm", "→ 650.0 mm")
            wait_for("请告诉我水平宽度")
            print("对话修改、撤回、下载复算和新题追问通过。", flush=True)
            return
        if "--local-llm" in sys.argv:
            # 单独选择本机模型验收。标准回归在无模型的干净副本中也能运行。
            wait_for("载入 AI 示例")
            button("载入 AI 示例")
            wait_for("需求已修改")
            assert no_downloads()
            button("本地 AI 解析")
            until(lambda: "Qwen3-4B 本机推理完成" in js("document.body.innerText"), timeout=90)
            wait_for("Qwen3-4B · 模型标注 · 原文 · 60 cm")
            wait_for("长度 600.0 mm")
            assert no_downloads()
            snapshot("local-model")
            button("确认以上参数并计算")
            wait_for("推荐高度 30.0 mm")
            wait_for("打包下载 ZIP")
            html, _, step = download("打包下载 ZIP", "beam-h30.0mm-limit0.5mm.zip")
            assert "最轻方案为 30.0 mm" in html
            assert check_step(step, 600, 20, 30) == 360000
            print("本机模型、来源核对、确认计算与下载复算通过。", flush=True)
            return
        button("解析到表单")
        wait_for("60 cm")
        wait_for("原文")
        until(lambda: js("""(()=>{const img=document.querySelector('.beam-preview img');
            if (!img?.complete || !img.naturalWidth) return false;
            const svg=atob(img.src.split(',')[1]);
            return svg.includes('F = 50.0 N') && svg.includes('h = 20.0 mm')})()"""))
        assert no_downloads()
        capture_panel("review", "document.querySelector('.st-key-review')")
        button("确认并计算")
        wait_for("推荐高度 30.0 mm")
        wait_for("下载 HTML 计算书")
        grid = """document.querySelector('[data-testid="stDataFrame"] canvas')"""
        until(lambda: js(f"!!{grid} && document.querySelectorAll('.js-plotly-plot').length===3"))
        if "--screens" in sys.argv:
            time.sleep(1.5)
        assert js("!document.querySelector('.st-key-restore button').disabled")
        snapshot("comparison")
        step_label = "下载当前查看项 STEP（实验）"
        step30 = download(step_label, "beam-h30.0mm.step")
        assert check_step(step30, 600, 20, 30) == 360000
        plots = "document.querySelectorAll('.js-plotly-plot')"
        def verify_view(height, displacement, overlay=False):
            wait_for(f"当前查看　h = {height}.0 mm")
            until(lambda: js(f"""(()=>{{
                const [chart,model,curve]={plots};
                if (!curve?.data || !model?.data || !chart?.data) return false;
                const [beam,edges,shaft,head,line]=model.data;
                if (!beam?.z || !head?.z || !curve.data[0]?.y || !chart.data[0]?.marker?.size) return false;
                return chart.data[0].marker.size.indexOf(16)==={[20,30,40].index(height)}
                    && Math.max(...beam.z)==={height/2} && Math.min(...beam.z)===-{height/2}
                    && Math.max(...beam.x)===600 && Math.max(...beam.y)===10
                    && shaft.z[1]>shaft.z[0] && head.z[0]==={height/2}
                    && head.x[0]===600 && head.y[0]===0
                    && curve.data[0].y.at(-1)===-{displacement}
                    && (!!line)==={json.dumps(overlay)}
                    && (!line || (Math.abs(line.z.at(-1)+90*{displacement}/1.35)<1e-10 && line.customdata.at(-1)===-{displacement}));
            }})()"""))
        verify_view(30, .4)
        point = f"{plots}[0].querySelectorAll('.points .point')"
        # 读取画布的无障碍表，核对可见顺序和高亮行。只检查标题会漏掉错位。
        def check_grid(order, selected):
            until(lambda: js(f"""(()=>{{
                const rows=Array.from({grid}?.querySelectorAll('tbody tr') ?? []);
                const h=r=>Number(r.cells[0].textContent);
                return rows.map(h).join() === {json.dumps(order)}.join()
                    && rows.filter(r=>r.getAttribute('aria-selected')==='true').map(h).join()==='{selected}';
            }})()"""))

        check_grid([20, 30, 40], 30)
        for arrow in ("↑", "↓"):
            click(grid, 75, 17)
            until(lambda: js(f"{grid}.querySelector('th').innerText.startsWith('{arrow}')"))
        check_grid([40, 30, 20], 30)
        click(grid, 18, 54)
        verify_view(40, .16875)
        check_grid([40, 30, 20], 40)
        sorted_html = download()
        assert "当前查看高度 40.0 mm" in sorted_html and "最轻方案为 30.0 mm" in sorted_html
        sorted_csv = download("下载位移曲线 CSV", "curve-h40.0mm.csv")
        sorted_step = download(step_label, "beam-h40.0mm.step")
        verify(sorted_html, curve=sorted_csv, step=sorted_step)
        assert download("打包下载 ZIP", "beam-h40.0mm-limit0.5mm.zip") == (sorted_html, sorted_csv, sorted_step)
        click(point + "[0]")
        verify_view(20, 1.35)
        check_grid([40, 30, 20], 20)
        # 非中间行排序后，高亮应随高度移位，不能停在原来的屏幕位置。
        click(grid, 75, 17)
        check_grid([20, 30, 40], 20)
        verify_view(20, 1.35)
        wait_for("下载查看项 · h = 20.0 mm（挠度超限，仅供比较）")
        click(grid, 18, 54)
        verify_view(30, .4)
        check_grid([20, 30, 40], 30)
        wait_for("下载查看项 · h = 30.0 mm（挠度达标）")
        click(point + "[0]")
        verify_view(20, 1.35)
        button("返回推荐项")
        verify_view(30, .4)
        check_grid([20, 30, 40], 30)
        print("排序、行高亮、取消选行、散点、返回推荐与四种下载一致", flush=True)
        click(point + "[0]")
        verify_view(20, 1.35)
        wait_for("超出上限")
        assert check_step(download(step_label, "beam-h20.0mm.step"), 600, 20, 20) == 240000
        click("document.querySelector('.st-key-overlay label')")
        verify_view(20, 1.35, True)
        samples = list(csv.reader(download("下载位移曲线 CSV", "curve-h20.0mm.csv").splitlines()))
        assert len(samples) == 102 and samples[-1] == ["20.0", "600.0", "-1.35"]
        assert list(map(float, samples[51])) == [20, 300, -1.35*5/16]
        # 重绘时旧图会短暂消失，此时索引 1 可能指向二维曲线。
        def camera():
            return until(lambda: js(f"{plots}[1]?._fullLayout?.scene?._scene?.getCamera()?.eye"))


        js(f"{plots}[1].scrollIntoView({{block:'center',behavior:'instant'}})")
        before = camera()
        x, y = js(f"""(()=>{{
            const e={plots}[1];
            const r=e.getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2]
        }})()""")
        call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        for n in range(1, 9):
            time.sleep(.04)
            call("Input.dispatchMouseEvent", type="mouseMoved", x=x+n*6, y=y+n*2, button="left", buttons=1)
        call("Input.dispatchMouseEvent", type="mouseReleased", x=x+48, y=y+16, button="left", clickCount=1)
        until(lambda: abs(camera()["x"]-before["x"]) > .01)
        rotated = camera()
        click(grid, 18, 88)
        verify_view(30, .4, True)
        until(lambda: all(abs(camera()[k]-rotated[k]) < .001 for k in "xyz"), timeout=3)
        for enabled in [False, True]:
            click("document.querySelector('.st-key-overlay label')")
            verify_view(30, .4, enabled)
            until(lambda: all(abs(camera()[k]-rotated[k]) < .001 for k in "xyz"), timeout=3)
        print("手动旋转在切换高度和变形中线后保留", flush=True)
        button("正视")
        until(lambda: abs(camera()["x"]) < .001)
        click(grid, 18, 123)
        verify_view(40, .16875, True)
        wait_for("与推荐项相比")
        after = camera()
        assert abs(after["x"]) < .001 and abs(after["z"]) < .001
        button("轴测")
        until(lambda: abs(camera()["x"]-before["x"]) < .001)
        if "--screens" in sys.argv:
            # 展示完整的选中状态和下载栏，避免裁掉页面顶部半行文字。
            main = "document.querySelector('[data-testid=stMain]')"
            height = js(f"{main}.scrollHeight")
            call("Emulation.setDeviceMetricsOverride", width=1560, height=height+10, deviceScaleFactor=1, mobile=False)
            until(lambda: js(f"{main}.scrollTop===0"))
            time.sleep(.6)
            snapshot("overlay")
            call("Emulation.setDeviceMetricsOverride", width=1560, height=1420, deviceScaleFactor=1, mobile=False)
        step40 = download(step_label, "beam-h40.0mm.step")
        assert check_step(step40, 600, 20, 40) == 480000
        report = download()
        curve40 = download("下载位移曲线 CSV", "curve-h40.0mm.csv")
        verify(report, curve=curve40, step=step40)
        assert "当前查看高度 40.0 mm" in report and "最轻方案为 30.0 mm" in report
        assert "原文 · 60 cm" in report
        assert "480000.0 mm³" in report and "−0.16875 mm" in report and "<polyline" in report
        # 在独立 HTML 文档中重新解析实际下载内容，避免外部网络与脚本。
        assert js(f"""(()=>{{
            const doc=new DOMParser().parseFromString({json.dumps(report)},'text/html');
            const points=doc.querySelector('polyline').points;
            return points.length===101 && Math.abs(points[50].y-45.82)<.001 && Math.abs(points[100].y-80.62)<.011
                && doc.querySelectorAll('polyline')[1].points[100].y===150
                && !doc.querySelector('script, [src], [href]') && doc.querySelectorAll('tbody tr').length===3;
        }})()""")
        click(point + "[0]")
        verify_view(20, 1.35, True)
        click(point + "[1]")
        verify_view(30, .4, True)
        click("document.querySelector('.st-key-overlay label')")
        verify_view(30, .4)
        button("截面")
        until(lambda: js(f"{plots}[1]?.data?.[0]?.fill==='toself'"))
        click(point + "[2]")
        wait_for("当前查看　h = 40.0 mm")
        until(lambda: js(f"""(()=>{{
            const section={plots}[1]?.data?.[0];
            return section?.fill==='toself' && Math.max(...section.y)===20 && Math.max(...section.x)===10;
        }})()"""))
        until(lambda: js(f"""(()=>{{
            const layout={plots}[1]._fullLayout;
            return Math.abs(layout.xaxis._m+layout.yaxis._m)<1e-6
               && layout.annotations[0].ay<0 && layout.annotations[0].y===20;
        }})()"""))
        button("轴测")
        verify_view(40, .16875)
        check_edit_guard("document.querySelector('textarea')", "新需求尚未解析", "需求已修改", 0)
        check_edit_guard("document.querySelector('.st-key-width_mm input')", "-3", "有限正数", 1)
        check_edit_guard("document.querySelector('.st-key-force_n input')", "1e-321", "请核对侧栏", 2)
        check_edit_guard("document.querySelector('.st-key-heights_mm input')", "30、30", "不能重复", 3)
        replace_text("document.querySelector('.st-key-force_n input')", "1e-321")
        wait_for("请核对侧栏")
        button("确认并计算")
        wait_for("计算范围")
        assert no_downloads()
        button("恢复上组参数")
        wait_for("已恢复上组参数")
        button("确认并计算")
        wait_for("下载 HTML 计算书")
        verify_view(30, .4)
        assert "上一组 · 原文 · 60 cm" in download()
        print("未提交编辑、四种下载防误触与计算失败恢复通过", flush=True)
        example = Path("docs/model-prompt.txt").read_text(encoding="utf-8").strip()
        reply = Path("docs/model-reply.json").read_text(encoding="utf-8")
        replace_text("document.querySelector('.st-key-request textarea')", example)
        wait_for("需求已修改")
        click("document.querySelector('.st-key-open_tags button')")
        check_suggestion()
        button("确认并计算")
        wait_for("推荐高度 30.0 mm")
        wait_for("下载 HTML 计算书")
        assert "近邻建议（参考「夹具到尖端的距离」）" in download()
        print("近邻建议、人工确认与计算书来源通过", flush=True)
        replay_tags("{}")
        wait_for("模型回复的版本")
        assert no_downloads()
        replay_tags(reply)
        wait_for("标注回复已核对")
        wait_for("模型标注 · 原文 · 60 cm")
        assert no_downloads()
        button("确认并计算")
        wait_for("推荐高度 30.0 mm")
        wait_for("下载 HTML 计算书")
        assert "模型标注 · 原文 · 60 cm" in download()
        print("离线标注错误拦截、回放、重新确认和计算书来源通过", flush=True)
        enter_request(PROMPT.ljust(3000) + "右端也必须固定。")
        wait_for("请将需求精简到 3000 字以内")
        assert js("document.querySelector('textarea').value.endsWith('右端也必须固定。')")
        enter_request(PROMPT + "集中力沿 +Z 方向施加。")
        wait_for("（方向）")
        assert no_downloads()
        assert js("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='确认并计算').disabled")
        enter_request(PROMPT + "右端也固定。")
        wait_for("支承方式")
        assert js("[...document.querySelectorAll('input[type=text]')].every(e=>!e.value)")
        assert js("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='确认并计算').disabled")
        assert no_downloads()
        for limit, expected in [("0.2", "推荐高度 40.0 mm"), ("0.1", "无符合条件的方案"), ("0.4", "推荐高度 30.0 mm")]:
            enter_request(f"把上一组的挠度上限改为 {limit} mm。")
            wait_for(f"改为 {limit} mm。请核对")
            button("确认并计算")
            wait_for(expected)
            wait_for("下载 HTML 计算书")
            if limit == "0.1":
                verify_view(20, 1.35)
                click(point + "[2]")
                verify_view(40, .16875)
                wait_for("无符合条件的方案")
                wait_for("下载查看项 · h = 40.0 mm（挠度超限，仅供比较）")
                check_grid([20, 30, 40], 40)
                until(lambda: js("document.querySelector('[data-testid=stApp]').getAttribute('data-test-script-state')==='notRunning'"))
                click(grid, 18, 123)
                verify_view(20, 1.35)
                check_grid([20, 30, 40], 20)
                click(point + "[2]")
                verify_view(40, .16875)
            elif limit == "0.2":
                verify_view(40, .16875)
            else:
                verify_view(30, .4)
            html = download()
            assert f"δ ≤ {limit} mm" in html and "上一组 · 模型标注 · 原文 · 60 cm" in html
            if limit == "0.1":
                no_solution = html
                assert download("打包下载 ZIP", "beam-h40.0mm-limit0.1mm.zip")[0] == html
                verify(html, curve=curve40, step=step40)
                assert html.count("<polyline") == 1 and "推荐" not in html
                assert "当前查看高度 40.0 mm" in html
                assert "无符合条件的方案" in html and "0.06875 mm" in html
        # 试算只填写上限，必须撤掉旧结果，重新确认后再生成下载。
        expander = """[...document.querySelectorAll('summary')].find(e=>e.textContent.includes('改变挠度上限'))"""
        click(expander)
        wait_for("试用 0.16875 mm")
        until(lambda: js("""document.querySelector('.limit-window [aria-current=true]')?.innerText.includes('30.0 mm')
            && document.querySelectorAll('.limit-window tbody tr').length===4"""))
        stable_point("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='试用 0.16875 mm')")
        capture_panel("limits", "document.querySelector('.limit-window').closest('[data-testid=stExpander]')")
        button("试用 0.16875 mm")
        wait_for("上限从 0.4 mm 改为 0.16875 mm")
        until(no_downloads)
        button("确认以上参数并计算")
        wait_for("推荐高度 40.0 mm")
        wait_for("下载 HTML 计算书")
        trial = download()
        assert "临界上限试算" in trial and "δ ≤ 0.16875 mm" in trial and "最轻方案为 40.0 mm" in trial
        print("临界上限区间、回填、确认及下载通过", flush=True)
        enter_request("我想做个能扛 5 公斤的支架。")
        wait_for("悬挂质量还是指定力值")
        assert js("[...document.querySelectorAll('input[type=text]')].filter(e=>e.value).length===0")
        assert js("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='确认并计算').disabled")
        replace_text("document.querySelector('.st-key-answer input')", "宽2cm，另加一股力")
        button("补入空白项")
        wait_for("载荷类型或数量")
        assert js("document.querySelector('.st-key-width_mm input').value===''")
        replace_text("document.querySelector('.st-key-answer input')", "长60cm，宽2cm，高20、30、40mm，"
                     "集中力50N，E=200GPa，密度7850kg/m³，挠度上限0.5mm")
        until(lambda: "载荷类型或数量" not in js("document.body.innerText"))
        button("补入空白项")
        wait_for("追问补充")
        assert js("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='确认并计算').disabled")
        click("document.querySelector('.st-key-conditions label')")
        until(lambda: js("[...document.querySelectorAll('button')].some(b=>b.innerText.trim()==='确认并计算'&&!b.disabled)"))
        button("确认并计算")
        wait_for("推荐高度 30.0 mm")
        wait_for("下载 HTML 计算书")
        assert "追问补充 · 60cm" in download()
        enter_request("两端简支，中间加载。")
        wait_for("不支持")
        button("恢复手动示例")
        wait_for("来源 · 示例")
        button("确认并计算")
        wait_for("推荐高度 30.0 mm")
        wait_for("下载 HTML 计算书")
        call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        # 容器先变窄，Plotly 随后异步重绘 SVG，等待两者都完成再发触摸事件。
        until(lambda: js(f"""Array.from({plots}).length===3 &&
            Array.from({plots}).every(p=>p._fullLayout?.width>0 && p._fullLayout.width<390 &&
            Math.abs(p._fullLayout.width-p.getBoundingClientRect().width)<2)"""))
        js(f"{plots}[0].scrollIntoView({{block:'center',behavior:'instant'}})")
        x, y = until(lambda: js(f"""(()=>{{
            const r={point}[2]?.getBoundingClientRect();
            if (r?.left>0 && r.right<innerWidth && r.top>0 && r.bottom<innerHeight)
                return [r.x+r.width/2,r.y+r.height/2];
        }})()"""))
        tap(x, y)
        # Plotly 的首次轻点可能只显示提示。再次轻点同一点后必须切换。
        try:
            until(lambda: "当前查看　h = 40.0 mm" in js("document.body.innerText"), timeout=1.5)
        except TimeoutError:
            tap(x, y)
        verify_view(40, .16875)
        for h, tip in [(20, 1.35), (40, .16875)]:
            tap_element(f"[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='{h}.0 mm')")
            verify_view(h, tip)
            check_grid([20, 30, 40], h)
        js(f"{plots}[1].scrollIntoView({{block:'center'}})")
        until(lambda: js(f"""[...{plots}[1].querySelectorAll('.annotation-text')].length>=2 &&
              [...{plots}[1].querySelectorAll('.annotation-text')].every(e=>{{
              const r=e.getBoundingClientRect();return r.left>=0 && r.right<=390 && r.top>=0 && r.bottom<=844}})"""))
        snapshot("mobile-model")
        call("Emulation.setDeviceMetricsOverride", width=1560, height=1420, deviceScaleFactor=1, mobile=False)
        until(lambda: js("document.querySelector('[data-testid=stSidebar]').getBoundingClientRect().left===0"))
        replace_text("document.querySelectorAll('input[type=text]')[1]", "-1")
        wait_for("有限正数")
        until(no_downloads)
        # 非默认小数尺寸，打乱候选顺序，排除只对内置示例有效的联动。
        enter_request(PROMPT.replace("60 cm", "432.5 mm").replace("宽 20", "宽 18.75")
                      .replace("20、30 或 40", "41.5、19 或 33").replace("50 N", "71.5 N"))
        wait_for("来源 · 原文 · 432.5 mm")
        button("确认并计算")
        wait_for("推荐高度 33.0 mm")
        wait_for("下载 HTML 计算书")
        until(lambda: js(f"{point}.length===3"))
        click(point + "[0]")
        wait_for("当前查看　h = 41.5 mm")
        wait_for("71.5 N ↓")
        until(lambda: js(f"""(()=>{{
            const [beam,edges,shaft,head]={plots}[1]?.data ?? [];
            return head?.x[0]===432.5 && head.z[0]===20.75 && head.y[0]===0
                && Math.max(...beam.y)===9.375 && Math.min(...beam.y)===-9.375;
        }})()"""))
        custom_step = download(step_label,"beam-h41.5mm.step")
        volume = check_step(custom_step,432.5,18.75,41.5)
        assert isclose(volume,432.5*18.75*41.5)
        custom_csv = download("下载位移曲线 CSV","curve-h41.5mm.csv")
        actual = list(csv.reader(custom_csv.splitlines()))
        expected = -4*71.5*432.5**3/(200000*18.75*41.5**3)
        assert isclose(float(actual[-1][2]),expected,rel_tol=1e-12)
        assert isclose(float(actual[51][2]),5*expected/16,rel_tol=1e-12)
        custom = download()
        verify(custom, curve=custom_csv, step=custom_step)
        saved_zip = folder / "beam-h41.5mm-limit0.5mm.zip"
        assert download("打包下载 ZIP", saved_zip.name, keep=True) == (custom, custom_csv, custom_step)
        assert "当前查看高度 41.5 mm" in custom and "最轻方案为 33.0 mm" in custom
        assert f"−{actual[-1][2][1:]} mm" in custom and "41.5³" in custom
        # 用键盘改方位角。比较的是渲染后的相机，而非表单存储值。
        button("自定义")
        wait_for("方位角")
        slider = "document.querySelector('[data-testid=stSlider] :is([role=slider],input[type=range])')"
        until(lambda: js(f"!!{slider}"))
        until(lambda: abs(camera()["x"] - 1.174616) < .001)
        js(f"{slider}.focus()")
        for kind in ("keyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=kind, key="ArrowRight", code="ArrowRight", windowsVirtualKeyCode=39)
        until(lambda: camera()["x"] > 1.2)
        saved = camera()
        click(point + "[2]")
        wait_for("当前查看　h = 33.0 mm")
        until(lambda: js(f"Math.max(...({plots}[1]?.data?.[0]?.z ?? []))===16.5"))
        restored = camera()
        assert all(isclose(saved[k], restored[k], abs_tol=1e-6) for k in "xyz")
        button("正视")
        until(lambda: abs(camera()["x"]) < .001)
        button("自定义")
        until(lambda: abs(camera()["x"]-saved["x"]) < .001)
        print("自定义相机角度跨候选、预设视图保持一致", flush=True)
        # 先从当前算例恢复默认值，再测试长列表。确认生成的 ZIP 对应最后一项。
        button("恢复手动示例")
        wait_for("来源 · 示例")
        heights = "，".join(str(i) for i in range(1, 51))
        replace_text("document.querySelector('.st-key-heights_mm input')", heights)
        wait_for("来源 · 手动填写")
        replace_text("document.querySelector('.st-key-max_deflection_mm input')", "０．５")
        until(lambda: js("document.querySelector('.st-key-max_deflection_mm input').value==='０．５'"))
        button("确认并计算")
        wait_for("共 50 项")
        wait_for("当前查看　h = 28.0 mm")
        picker = "document.querySelector('[class*=\"st-key-height_picker_\"] input')"
        until(lambda: js(f"!!{picker}"))
        click(picker)
        call("Input.insertText", text="50.0 mm")
        until(lambda: js("[...document.querySelectorAll('[role=option]')].some(e=>e.innerText.trim()==='50.0 mm')"))
        for kind in ("keyDown", "keyUp"):
            call("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13)
        wait_for("当前查看　h = 50.0 mm")
        until(lambda: js(f"{plots}[0]?.data?.[0]?.marker?.size?.indexOf(16)===49"))
        long_html, long_csv, long_step = download("打包下载 ZIP", "beam-h50.0mm-limit0.5mm.zip")
        assert "最轻方案为 28.0 mm" in long_html and "当前查看高度 50.0 mm" in long_html
        assert long_csv.splitlines()[-1] == "50.0,600.0,-0.0864"
        assert check_step(long_step, 600, 20, 50) == 600000
        button("返回推荐项")
        wait_for("当前查看　h = 28.0 mm")
        print("50 项键盘选高、全角上限、打包与恢复推荐通过", flush=True)
        # 一个真等号、一个显示相等但实际超限。核对网页、散点颜色和下载的结论。
        enter_request(PROMPT.replace("50 N", "4.9 N").replace("0.5 mm", "0.0392 mm"))
        wait_for("来源 · 原文 · 4.9 N")
        button("确认并计算")
        wait_for("推荐高度 30.0 mm")
        wait_for("下挠 0.0392 mm ≤ 0.0392 mm")
        wait_for("下载 HTML 计算书")
        assert "最轻方案为 30.0 mm" in download()
        enter_request(PROMPT.replace("20、30 或 40", "17").replace("0.5 mm", "2.1982495420313453 mm"))
        wait_for("来源 · 原文 · 17 mm")
        button("确认并计算")
        wait_for("无符合条件的方案")
        wait_for("精确值高于上限约 1.1013637e-16 mm")
        wait_for("下载 HTML 计算书")
        until(lambda: js(f"{plots}[0]?.data?.[0]?.marker?.color?.[0]==='#c55a28'"))
        boundary = download()
        assert "无符合条件的方案" in boundary and "临界提示" in boundary
        assert "推荐" not in boundary and "超过上限约 0 mm" not in boundary
        # 强制刷新丢弃当前会话。只读取测试刚刚下载到项目临时目录的文件。
        navigate()
        until(lambda: js("document.querySelector('.st-key-restore button')?.disabled===true"))
        assert "下载 HTML 计算书" not in js("document.body.innerText")
        broken = folder / "broken.zip"
        broken.write_bytes(saved_zip.read_bytes()[:-22])
        load_zip(broken)
        wait_for("未载入下载包")
        assert js("Number(document.querySelector('.st-key-length_mm input').value)===600")
        load_zip(saved_zip)
        wait_for("下载包复算一致")
        assert "未载入下载包" not in js("document.body.innerText")
        assert js("""document.querySelector('textarea').value==='' &&
            document.querySelector('.st-key-restore button').disabled &&
            !document.querySelector('[data-testid=stDownloadButton]') &&
            Number(document.querySelector('.st-key-length_mm input').value)===432.5""")
        # 点击页面空白处关闭弹出层。
        click("document.querySelector('h1')")
        button("确认并计算")
        wait_for("推荐高度 33.0 mm")
        wait_for("当前查看　h = 41.5 mm")
        wait_for("下载 HTML 计算书")
        check_grid([41.5, 19, 33], 41.5)
        restored_html = download()
        verify(restored_html, curve=custom_csv, step=custom_step)
        assert restored_html.count("下载包复算") == 7
        print("刷新、坏包拒绝、原下载包恢复与复算通过", flush=True)
        replace_text("document.querySelector('.st-key-heights_mm input')", "30、1e-7")
        wait_for("来源 · 手动填写")
        until(no_downloads)
        button("确认并计算")
        wait_for("当前查看　h = 30.0 mm")
        button("1e-07 mm")
        wait_for("无法生成 STEP")
        assert "下载当前查看项 STEP" not in js("document.body.innerText")
        tiny_html, _, tiny_step = download("打包下载 ZIP", "beam-h1e-07mm-limit0.5mm.zip")
        assert "当前查看高度 1e-07 mm" in tiny_html and tiny_step is None
        button("返回推荐项")
        wait_for("下载当前查看项 STEP")
        assert check_step(download(step_label, "beam-h30.0mm.step"), 432.5, 18.75, 30) == 432.5*18.75*30
        print("尺寸超出 STEP 导出精度时 ZIP 保留两份文件，切回可导出项通过", flush=True)
        # 直接在窄屏启动，完整走通触屏解析、核对、选项和下载，不依赖已展开的侧栏。
        call("Emulation.setDeviceMetricsOverride", width=360, height=740, deviceScaleFactor=1, mobile=True)
        call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=1)
        navigate()
        wait_for("核对计算条件")
        until(lambda: js("!!document.querySelector('[data-testid=stExpandSidebarButton]')"))
        tap_element("document.querySelector('.st-key-parse button')")
        wait_for("长度 600.0 mm")
        wait_for("弹性模量 200000.0 MPa")
        wait_for("自由端下挠 ≤ 0.5 mm")
        assert js("""(()=>{const box=document.querySelector('.beam-preview img').getBoundingClientRect();
                    return box.width>0 && box.left>=0 && box.right<=innerWidth})()""")
        tap_element("document.querySelector('.st-key-confirm_preview button')")
        wait_for("推荐高度 30.0 mm")
        wait_for("下载 HTML 计算书")
        verify_view(30, .4)
        tap_element("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='40.0 mm')")
        verify_view(40, .16875)
        until(lambda: js("document.querySelector('[data-testid=stApp]').getAttribute('data-test-script-state')==='notRunning'"))
        assert js("""[...document.querySelectorAll('[data-testid=stDownloadButton] button')].every(b=>{
            const r=b.getBoundingClientRect();return r.left>=0 && r.right<=innerWidth
        })""")
        tap_element("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='打包下载 ZIP')")
        narrow = folder / "beam-h40.0mm-limit0.5mm.zip"
        until(narrow.exists)
        narrow_html, narrow_csv, narrow_step = unpack(narrow.read_bytes())
        verify(narrow_html, curve=narrow_csv, step=narrow_step)
        assert narrow_html == sorted_html and narrow_csv == sorted_csv
        print("360 像素窄屏首次加载、触屏核对、选高与 ZIP 下载一致", flush=True)
        tap_element(expander)
        wait_for("试用 1.35 mm")
        assert js("""(()=>{const table=document.querySelector('.limit-window');
                    return table.scrollWidth<=table.clientWidth+1})()""")
        tap_element("[...document.querySelectorAll('button')].find(b=>b.innerText.trim()==='试用 1.35 mm')")
        wait_for("上限从 0.5 mm 改为 1.35 mm")
        until(no_downloads)
        tap_element("document.querySelector('.st-key-confirm_preview button')")
        wait_for("推荐高度 20.0 mm")
        print("360 像素临界值触屏回填和重新确认通过", flush=True)
        replace_text("document.querySelector('.st-key-request textarea')", example)
        wait_for("需求已修改")
        tap_element("document.querySelector('.st-key-open_tags button')")
        check_suggestion(touch=True)
        wait_for("长度 600.0 mm")
        print("360 像素近邻弹层无横向溢出，触屏建议与待确认参数一致", flush=True)
        call("Emulation.setTouchEmulationEnabled", enabled=False)
        check_print(boundary, "临界超限")
        check_print(report, "推荐 30 查看 40")
        check_print(no_solution, "无解查看 40")
        check_print(custom, "小数尺寸")
        check_print(long_html, "50 项", 4)
        print("浏览器交互与下载验证通过")
    except Exception:
        if time.monotonic() <= deadline:
            try:
                print(js("document.querySelector('[data-testid=stApp]')?.outerHTML.slice(0,250)"), [f.name for f in folder.iterdir()])
                print(js("document.body?.innerText"))
                snapshot("debug")
            except (RuntimeError, OSError):
                print("页面已切换或关闭，无法读取调试信息。")
        raise
    finally:
        call("Browser.close")


def main():
    chrome = Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    opener = build_opener(ProxyHandler({}))
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
        folder = Path(temp)
        profile = folder / "profile"
        server = subprocess.Popen([sys.executable, "-E", "-s", "-X", "utf8", "launcher.py",
                                   "web", "--port", str(port)])
        try:
            until(lambda: opener.open(url + "/_stcore/health", timeout=1).read() == b"ok")
            browser = subprocess.Popen([chrome, "--headless=new", "--no-first-run", "--no-default-browser-check",
                                        "--disable-background-networking", "--disable-sync", "--disable-extensions",
                                        "--disable-component-update", "--no-proxy-server",
                                        "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
                                        "--user-data-dir=" + str(profile), "--remote-debugging-port=0",
                                        "about:blank"])
            try:
                debug = until(lambda: (profile / "DevToolsActivePort").read_text().splitlines()[0])
                targets = json.load(opener.open(f"http://127.0.0.1:{debug}/json/list", timeout=3))
                target = next(t for t in targets if t["type"] == "page" and t["url"] == "about:blank")
                with connect(target["webSocketDebuggerUrl"], proxy=None, max_size=10_000_000) as ws:
                    exercise(ws, folder, url)
            finally:
                try:
                    browser.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    browser.terminate()
                    browser.wait(timeout=5)
        finally:
            server.terminate()
            server.wait(timeout=5)


if __name__ == "__main__":
    main()
