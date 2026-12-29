"""轴系寿命与仿真。示例、选型、梁网格和联算包仅使用标准库。"""
import argparse
from dataclasses import replace
from pathlib import Path
import sys

from advisor import num
from rotor import assess, example_settings, parts, refine
from rotor_assist import answer, modify, summary, explain, damage_text, bearing_text
from rotor_fem import simulate
from rotor_input import decode
from rotor_report import NOTICE, MAX_BUNDLE, restore, build
from rotor_review import compare, comparison_csv, findings, scan, REVIEW_NOTE, LEVEL, TETRA
from shaft_cli import EXAMPLES, previous, preview
from shaft_request import edit, number


def load(args):
    if args.previous:
        with args.previous.open("rb") as source:
            raw = source.read(MAX_BUNDLE+1)
        if args.previous.suffix.lower() == ".json":
            return decode(raw)
        if args.previous.suffix.lower() != ".zip":
            raise ValueError("请使用原始联算 ZIP 或 input.json。")
        study, diameter, case = restore(raw)
        print("原始联算包复算一致。")
        return study.plan.spec, study.settings, diameter, case
    if args.shaft:
        p, i, j = previous(args.shaft)
        print("原传动轴静力核算单复算一致。寿命参数为新增教学假设。")
        return p.spec, example_settings(p.spec), p.options[i].diameter, j+1
    s = EXAMPLES[args.example or "gears"]()
    print("从教学示例开始，请核实所有假设。")
    return s, example_settings(s), None, None


def run(args):
    from rotor_contact import Setup
    from rotor_motion import read_setup, package, question, summary as motion_text
    from rotor_advanced import review, heat_text, spin_text, search_text, issues, question as advanced_question
    from rotor_advanced import package as advanced_package
    from rotor_options import Options, read_options, NOTE as ADVANCED_NOTE
    advanced = None
    from rotor_cycle import Schedule, AdaptOptions, read_cycle, NOTE as MACHINE_NOTE
    import rotor_cycle_report as machine_report
    machine = None
    changes11 = dict(steps=args.steps,scale=args.load_scale,level=args.machine_grid,order=args.order,
                     duration=args.duration,cooling=args.cooling,hardening=args.hardening)
    adaptive = None
    if (args.adapt or args.adapt_directions or args.adapt_rounds is not None or args.adapt_tol is not None
            or args.adapt_angle or args.adapt_sectors):
        adaptive = AdaptOptions(3 if args.adapt_rounds is None else args.adapt_rounds,
                                5. if args.adapt_tol is None else args.adapt_tol,
                                args.adapt_angle or args.adapt_sectors is not None,args.adapt_sectors or 24)
    transient = (args.machine or args.machine_zip or args.machine_check or args.cycle_json or adaptive
                 or any(v is not None for v in changes11.values()))
    if transient:
        cycle = Schedule()
        if args.cycle_json:
            with args.cycle_json.open("rb") as src:
                cycle = read_cycle(src.read(8193))
        cycle = replace(cycle,**{k:v for k,v in changes11.items() if v is not None})
        if args.adapt_directions and cycle.order!=2:
            raise ValueError("分方向复核需要二次曲面单元，请追加 --quadratic。")
        if adaptive and adaptive.cross:
            allowed = (12,16) if cycle.order==2 else (24,32)
            if args.adapt_sectors and args.adapt_sectors not in allowed:
                raise ValueError(f"当前阶次的周向复核上限可选 {allowed[0]} 或 {allowed[1]} 段。")
            adaptive = replace(adaptive,max_sectors=args.adapt_sectors or (16 if cycle.order==2 else 24))
        print("整机瞬态输入",cycle)
        if cycle.order==2:
            print("采用 27 节点有理二次六面体，解析圆柱边界。较大网格可能需要数分钟。")
        if adaptive:
            print("自适应复核",adaptive,"，每轮从初装重新求解。")
        if args.machine_check:
            print("整机对照",args.machine_check,"，各档将从初装独立复算。")
    overrides = dict(watts1=args.watts1,watts2=args.watts2,ambient=args.ambient,
                     goal=args.goal,rounds=args.rounds,level=args.contact_grid)
    extended = (args.advanced or args.advanced_zip or args.advanced_json or args.optimize
                or any(v is not None for v in overrides.values()))
    if extended or transient:
        options = Options()
        if args.advanced_json:
            with args.advanced_json.open("rb") as src:
                options = read_options(src.read(8193))
        options = replace(options,**{k:v for k,v in overrides.items() if v is not None})
        print("进阶复核参数（教学假设）",options)
    analysis = None
    motion = args.dynamics or args.motion_json or args.motion_zip or any(x is not None for x in
              (args.fit_um,args.preload,args.pull_a,args.pull_b,args.stop_rpm,args.damping))
    if motion or extended or transient:
        config = Setup()
        if args.motion_json:
            with args.motion_json.open("rb") as src:
                config = read_setup(src.read(8193))
        changes = dict(fit_um=args.fit_um, preload=args.preload, separate_a=args.pull_a,
                       separate_b=args.pull_b, stop_rpm=args.stop_rpm, damping=args.damping)
        config = replace(config,**{k:v for k,v in changes.items() if v is not None})
        print("接触与振动输入（教学假设）", config)
    args.scan = args.scan or args.scan_assembly
    s, cfg, d, case = load(args)
    for text in args.edit:
        changed = modify(cfg, text)
        if changed is None:
            before = s
            s = edit(s, text)
            if s.drive:
                cfg = replace(cfg, duty=replace(cfg.duty, rpm=s.drive.rpm))
            if before.combos != s.combos and len(s.combos) != len(before.combos) and not args.shares:
                raise ValueError("载荷组数变化，请用 --shares 重新指定各组运行占比。")
        else:
            cfg = changed
        d = case = None
    duty = cfg.duty
    if args.shares:
        duty = replace(duty, shares=tuple(number(x) for x in args.shares.split(",")))
    if args.hours is not None:
        duty = replace(duty, hours=number(args.hours))
    cfg = replace(cfg, duty=duty)
    duty.check(s)
    preview(s)
    print(f"轴系联算另设 {duty.rpm:g} r/min，运行占比 {duty.shares} %，目标 {duty.hours:g} h。")
    print(f"轴承最大外径 {cfg.fit.max_od:g} mm，最小静载系数 {cfg.fit.static_min:g}。"
          f"轮毂外径 {cfg.layout.hub_od:g} mm，最小壁厚 {cfg.layout.min_wall:g} mm，间距至少 {cfg.layout.gap:g} mm。")
    print(f"抗拉强度 {cfg.curve.ultimate:g} MPa，10³、10⁶ 次应力幅 {cfg.curve.at_1k:g}、{cfg.curve.at_1m:g} MPa，"
          f"弯曲、扭转系数 {cfg.curve.bending:g}、{cfg.curve.torsion:g}。")
    print("支承刚度 "+" / ".join(f"{k:g} N/mm" if k else "刚性" for k in cfg.boundary.stiffness)+
          f"，梁网格 {cfg.boundary.divisions*5} 个单元。"+NOTICE)
    if not args.confirm:
        if any((args.output, args.step, args.vtk, args.solid is not None, args.ask, args.ai, args.fine,
                args.view is not None, args.case is not None, args.scan, args.comparison, args.tetra,args.motion_zip,
                args.advanced_zip,args.machine_zip)):
            raise ValueError("查看、追问、求解和导出前请先核对输入，加 --confirm。")
        print("仅预览。核对后加 --confirm 进行轴系联算。")
        return
    if args.vtk and not (args.solid or args.tetra):
        raise ValueError("导出实体网格时请指定 --solid 或 --tetra。")
    if args.comparison and not (args.solid or args.scan or args.tetra):
        raise ValueError("导出三维对照表需指定 --solid、--tetra 或 --scan。")
    outputs = [(path, suffix) for path, suffix in ((args.output, ".zip"), (args.step, ".step"),
                                                  (args.vtk, ".vtk"), (args.comparison, ".csv"),(args.motion_zip,".zip"),
                                                  (args.advanced_zip,".zip"),(args.machine_zip,".zip"))
               if path is not None]
    if len({p.resolve() for p,_ in outputs}) != len(outputs):
        raise ValueError("不同导出文件不能使用相同路径。")
    for path, suffix in outputs:
        if path.suffix.lower() != suffix or path.exists() or not path.parent.is_dir():
            raise ValueError(f"请在已有目录中指定新的 {suffix} 文件，不能覆盖旧文件。")
    study = assess(s, cfg)
    if args.view is not None:
        d = number(args.view)
    row = study.select(d) if d is not None else study.candidates[0]
    case = args.case if args.case is not None else (case or row.option.strength.number)
    if not 1 <= case <= len(s.combos):
        raise ValueError("组合编号超出范围。")
    msg = explain(study, use_ai=args.ai)
    print(msg.origin, *msg.paragraphs, sep="\n")
    print(f"查看组合 {case}，"+summary(row))
    print("".join(map(bearing_text, row.supports))+damage_text(row))
    if not row.failures:
        print("装配零件", len(parts(study, row)), "件。")
    result = row.option.results[case-1]
    field = simulate(s, row.option, result, cfg.boundary)
    print(f"组合 {case} 轮毂最大合位移 {row.peak_pair[case-1]:.7g} mm，"
          f"梁网格节点最大合位移 {field.peak.displacement:.7g} mm，位于 X = {field.peak.x:g} mm。")
    checks = ()
    if args.fine or args.scan:
        grid = refine(study)
        print(f"联算 0.1 mm 网格共 {len(grid.rows)} 档，{grid.count} 档入围。")
        if grid.preferred:
            print("联算细化建议 "+summary(grid.preferred)+damage_text(grid.preferred))
        print("细化不更改原始输入或导出直径。")
        if args.scan and not grid.preferred:
            raise ValueError("细化范围内没有入围项，无法进行三维对照。")
    if args.solid or args.scan:
        from rotor_solid import SOLID_NOTE
        print(SOLID_NOTE, REVIEW_NOTE)
    if args.tetra or args.scan_assembly:
        from rotor_tetra import NOTE
        print(NOTE, REVIEW_NOTE)
    if args.scan:
        if args.scan_assembly:
            print("最多复核前六档，遇到首个四档网格均未超限项即停。", flush=True)
        else:
            print("复核细化入围项中的前三档，分别求解毛坯中、细网格。", flush=True)
        checks = scan(study, grid, args.scan_assembly, lambda msg: print(msg, flush=True))
    if args.solid or args.tetra:
        level = args.solid or TETRA[args.tetra]
        fields, current = compare(study, row, level)
        checks = tuple(dict.fromkeys((*checks, *current)))
        solid = fields[case-1]
        kind = "十节点四面体" if args.tetra else "六面体"
        print(f"查看 Ø{row.diameter:g} mm 组合 {case}，{LEVEL[level]}网格。")
        print(f"{len(solid.grid.cells)} 个{kind}，{len(solid.grid.xyz)} 个节点。"
              f"轮毂最大合位移 {solid.motion:.7g} mm，扭角 {solid.twist:.7g}°，相对残差 {solid.residual:.3g}。")
    if checks:
        print(*findings(checks), sep="\n")
    if motion and (not transient or args.dynamics or args.motion_zip):
        from rotor_dynamics import analyze
        from rotor_contact import NOTE
        analysis = analyze(study,row,case,config)
        print(motion_text(analysis),NOTE)
    if extended and (not transient or args.advanced or args.optimize or args.advanced_zip):
        advanced = review(study,row,case,config,options,search=args.optimize,use_ai=args.ai,progress=print)
        print(heat_text(advanced),spin_text(advanced),ADVANCED_NOTE)
        print(*issues(advanced),sep="\n")
        if advanced.search:
            print(search_text(advanced.search))
    if transient:
        from rotor_machine import solve
        machine = solve(study,row,case,config,options,cycle,progress=print)
        print(machine_report.summary(machine),MACHINE_NOTE)
        if machine.order==2:
            from rotor_hotspots import explain as local_stress
            print(local_stress(machine))
        if args.machine_check:
            for kind in ("time","mesh"):
                if args.machine_check in (kind,"both"):
                    check = machine_report.compare(machine,kind,progress=print)
                    print(check.message)
                    if check.angles:
                        from rotor_hotspots import ANGLE_HEAD
                        print(*ANGLE_HEAD,sep="\t")
                        for values in machine_report.pretty(check.angles):
                            print(*values,sep="\t")
                    print(*machine_report.CHECK,sep="\t")
                    for values in machine_report.pretty(check.rows):
                        print(*values,sep="\t")
            print(machine_report.CHECK_NOTE)
        if adaptive:
            from rotor_adaptive import adapt,check_directions,HEAD,DIRECTIONS,WINDOW
            report = adapt(machine,adaptive,progress=print)
            print(report.summary())
            print(*HEAD,sep="\t")
            for values in machine_report.pretty(report.rows()):
                print(*values,sep="\t")
            if report.readings[0].window:
                print(*WINDOW,sep="\t")
                for values in machine_report.pretty(report.window_rows()):
                    print(*values,sep="\t")
            if args.adapt_directions:
                try:
                    report = check_directions(machine,progress=print)
                except (ValueError,ArithmeticError) as exc:
                    print(f"分方向复核未完成，保留常规加密结果。{exc}")
                else:
                    print(report.direction_note())
                    print(*DIRECTIONS,sep="\t")
                    for values in machine_report.pretty(report.direction_rows()):
                        print(*values,sep="\t")
    for text in args.ask:
        reply = (machine_report.question(machine,text) or advanced_question(advanced,text)
                 or question(analysis,text) or answer(study, row, text, checks))
        if reply is None:
            raise ValueError("未识别追问。修改参数请用 --edit。")
        print(reply)
    payloads = {}
    if args.machine_zip:
        payloads[args.machine_zip] = machine_report.package(machine)
    if args.advanced_zip:
        payloads[args.advanced_zip] = advanced_package(advanced)
    if args.motion_zip:
        payloads[args.motion_zip] = package(study,row,analysis)
    if args.comparison:
        payloads[args.comparison] = comparison_csv(checks)
    if args.step:
        from rotor_cad import assembly_step
        payloads[args.step] = assembly_step(study, row)
    if args.vtk:
        payloads[args.vtk] = solid.vtk()
    if args.output:
        _, data = build(study, row, case)
        restore(data)
        payloads[args.output] = data
    for path, data in payloads.items():
        with path.open("xb") as f:
            f.write(data)
        print(f"已写入 {path}，查看直径 Ø{num(row.diameter)} mm。")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, prog="run.cmd rotor")
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--example", choices=EXAMPLES, help="教学示例，默认 gears")
    source.add_argument("--previous", type=Path, help="原始联算 ZIP 或输入 JSON")
    source.add_argument("--shaft", type=Path, help="旧版传动轴 HTML 或 ZIP")
    ap.add_argument("--edit", action="append", default=[], help="中文修改，可重复")
    ap.add_argument("--hours", help="目标运行小时")
    ap.add_argument("--shares", help="各组时间百分比，如 70,20,10")
    ap.add_argument("--view", help="查看直径 mm")
    ap.add_argument("--case", type=int, help="查看组合编号")
    ap.add_argument("--ask", action="append", default=[], help="只读追问，可重复")
    ap.add_argument("--ai", action="store_true", help="尝试本机 Qwen 整理推荐依据")
    ap.add_argument("--fine", action="store_true", help="按 0.1 mm 逐档联算，不改变查看项")
    ap.add_argument("--confirm", action="store_true", help="确认并计算")
    ap.add_argument("--zip", type=Path, dest="output", help="保存可复算的联算包")
    mesh = ap.add_mutually_exclusive_group()
    mesh.add_argument("--solid", type=int, choices=(2, 4, 6), help="毛坯六面体网格，计算全部载荷组合，需 NumPy、SciPy")
    mesh.add_argument("--tetra", type=int, choices=(1, 2), help="入围项的装配轴单体，含已有键槽，需 Gmsh、NumPy、SciPy")
    ap.add_argument("--scan", action="store_true", help="0.1 mm 联算后对前三档入围项做中、细网格对照")
    ap.add_argument("--scan-assembly", action="store_true", help="逐档复核毛坯及装配轴四档网格，最多六个入围尺寸")
    ap.add_argument("--comparison", type=Path, help="导出各组合的实体对照 CSV，需 --solid、--tetra 或 --scan")
    ap.add_argument("--vtk", type=Path, help="保存三维结果，需 --solid 或 --tetra")
    ap.add_argument("--step", type=Path, help="保存装配 STEP，需 Gmsh")
    ap.add_argument("--dynamics",action="store_true",help="接触、预紧、模态及振动，需 NumPy")
    ap.add_argument("--motion-json",type=Path,help="载入动力学参数 motion.json")
    ap.add_argument("--motion-zip",type=Path,help="保存独立动力学报告 ZIP")
    from rotor_options import GOALS
    ap.add_argument("--advanced",action="store_true",help="三维热接触和临界转速，需 NumPy、SciPy")
    ap.add_argument("--machine",action="store_true",help="整机摩擦接触、瞬态热力与弹塑性")
    ap.add_argument("--machine-zip",type=Path,help="导出整机瞬态报告、历程与 VTK")
    ap.add_argument("--cycle-json",type=Path,help="载入整机瞬态参数 cycle.json")
    ap.add_argument("--steps",type=int,help="加载时间步数")
    ap.add_argument("--duration",type=float,help="加热加载时长 s")
    ap.add_argument("--cooling",type=float,help="卸载散热时长 s")
    ap.add_argument("--load-scale",type=float,help="机械载荷倍率，默认 1")
    ap.add_argument("--hardening",type=float,help="等向硬化模量 MPa")
    ap.add_argument("--machine-grid",type=int,choices=(2,4),help="整机网格等级")
    order = ap.add_mutually_exclusive_group()
    order.add_argument("--quadratic",dest="order",action="store_const",const=2,help="27 节点二次曲面整机与局部应力集中分析")
    order.add_argument("--linear",dest="order",action="store_const",const=1,help="按八节点一次单元复算")
    ap.add_argument("--machine-check",choices=("time","mesh","both"),help="按原历程对照半步、另一档网格或分别进行两项复算")
    ap.add_argument("--adapt",action="store_true",help="按塑性区或应力集中区自适应加密并检查收敛趋势")
    ap.add_argument("--adapt-rounds",type=int,help="最多加密 1 到 5 轮，默认 3 轮")
    ap.add_argument("--adapt-tol",type=float,help="相邻轮变化阈值 0.1 到 20，单位为百分数，默认 5")
    ap.add_argument("--adapt-angle",action="store_true",help="加密后单独增加周向分段，可能需要数分钟")
    ap.add_argument("--adapt-directions",action="store_true",help="在二次网格上分别重放末轮轴向、径向加密位置")
    ap.add_argument("--adapt-sectors",type=int,choices=(12,16,24,32),help="周向复核上限。一次可选 24、32，二次可选 12、16")
    ap.add_argument("--advanced-zip",type=Path,help="导出进阶复核 ZIP，含两个局部 VTK")
    ap.add_argument("--advanced-json",type=Path,help="载入进阶参数 advanced.json")
    ap.add_argument("--contact-grid",type=int,choices=(2,4,6),help="局部接触网格等级")
    ap.add_argument("--watts1",type=float,help="轮毂 1 外圆总发热 W")
    ap.add_argument("--watts2",type=float,help="轮毂 2 外圆总发热 W")
    ap.add_argument("--ambient",type=float,help="环境及轴端温度 °C")
    ap.add_argument("--optimize",action="store_true",help="全组合自动迭代，可加 --ai 让本机 Qwen 参与选点")
    ap.add_argument("--goal",choices=GOALS,help="迭代目标，与 --optimize 一起用")
    ap.add_argument("--rounds",type=int,help="迭代预算 1 到 12，与 --optimize 一起用")
    for flag,label in (("fit-um","直径过盈量 μm"),("preload","每端初装预紧力 N"),
                       ("pull-a","A 端分离载荷 N"),("pull-b","B 端分离载荷 N"),
                       ("stop-rpm","扫频终点 r/min"),("damping","模态阻尼比")):
        ap.add_argument("--"+flag,type=float,help=label)
    args = ap.parse_args(argv)
    try:
        run(args)
    except ImportError:
        print("请先安装 requirements-simulation.txt 中的可选依赖。", file=sys.stderr)
        return 2
    except (ValueError, ArithmeticError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
