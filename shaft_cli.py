"""仅用 Python 标准库预览、校核、追问或复算阶梯轴设计。"""
import argparse
from datetime import datetime,timezone
from pathlib import Path

from advisor import num
from shaft import NOTE,GEAR_NOTE,KEY_NOTE,Spec,design,drive_example,gear_example
from shaft_bundle import build,MAX_SIZE,verify_zip
from shaft_elements import verify_rows
from shaft_refine import refine
from shaft_report import verify
from shaft_request import edit,number,query,summary,control


EXAMPLES={"shaft":Spec,"drive":drive_example,"gears":gear_example}


def previous(path):
    ext=path.suffix.lower()
    if ext not in (".zip",".html"):
        raise ValueError("请指定原始传动轴 ZIP 或核算单 HTML。")
    with path.open("rb") as f:
        data=f.read(MAX_SIZE+1)
    return (verify_zip if ext==".zip" else verify)(data)


def preview(s):
    print(f"轴承跨距 {num(s.span)} mm，轴颈 Ø{num(s.journal)} × {num(s.seat)} mm。"
          f"轮毂位置 {num(s.x1)} / {num(s.x2)} mm，宽度 {num(s.hub_width)} mm。")
    print("候选直径（mm） "+"、".join(map(num,s.diameters))+"。"+s.goal+"。")
    print(f"弹性模量 {num(s.e_mpa)} MPa，泊松比 {num(s.poisson)}，密度 {num(s.density)} kg/m³，"
          f"屈服强度 {num(s.yield_mpa)} MPa。")
    print(f"安全系数 ≥ {num(s.required)}，轮毂位移 ≤ {num(s.displacement)} mm，扭角 ≤ {num(s.twist_deg)}°。")
    if s.bearing_cap is not None:
        print(f"单支点径向反力上限 {num(s.bearing_cap)} N。")
    if s.mass_cap is not None:
        print(f"质量上限 {num(s.mass_cap)} kg。")
    if s.drive:
        print(f"轴上功率 {num(s.drive.power_kw)} kW，转速 {num(s.drive.rpm)} r/min。")
    if s.gears:
        g=s.gears
        print(f"工作节圆 {num(g.pitch1)} / {num(g.pitch2)} mm，配对轮方向 {g.side1} / {g.side2}，"
              f"工作压力角 {num(g.pressure_deg)}°。"+GEAR_NOTE)
    if s.key:
        k=s.key
        print(f"平键 {num(k.width)} × {num(k.height)} × {num(k.length)} mm，"
              f"许用剪应力 {num(k.shear_limit)} MPa，许用挤压应力 {num(k.pressure_limit)} MPa。"+KEY_NOTE)
    print(f"基础扭矩 {s.base_torque:.8g} N·m。以下各组的轮毂力按 (Fy, Fz) 排列，Z 向上。")
    for i,k in enumerate(s.combos,1):
        a,b,c,d,t=s.actions(k)
        factors=num(k.torque) if s.gears else " / ".join(map(num,(k.first,k.second,k.torque)))
        print(f"组合 {i}　系数 {factors}　({a:.7g}, {b:.7g}) N　({c:.7g}, {d:.7g}) N　{t/1000:.7g} N·m")
    print(NOTE)


def run(args):
    view=case=None
    if args.previous:
        p,i,j=previous(args.previous)
        s=p.spec
        view,case=p.options[i].diameter,j+1
        print(f"原文件复算一致。原查看项 Ø{num(view)} mm，组合 {case}。")
    else:
        s=EXAMPLES[args.example or "shaft"]()
        print("从教学示例开始。未修改的尺寸、载荷、材料与限制沿用示例。")
    for text in args.edit:
        s=edit(s,text)
        view=case=None
    preview(s)
    if not args.confirm:
        if args.output or args.ask or args.fine or args.view is not None or args.case is not None:
            raise ValueError("查看、追问、细化或写入文件需先核对输入，再加 --confirm。")
        print("仅预览。请核对以上参数，再以相同指令加 --confirm 计算。")
        return
    p=design(s)
    if args.view is not None:
        view=number(args.view)
    if args.case is not None:
        case=args.case
    if view is None:
        view=p.options[0].diameter
    if view not in s.diameters:
        raise ValueError("查看直径须在本轮候选中。")
    i=next(i for i,o in enumerate(p.options) if o.diameter==view)
    o=p.options[i]
    if case is None:
        case=o.strength.number
    if not 1<=case<=len(s.combos):
        raise ValueError("请核对组合编号。")
    print(f"候选 {len(p.options)} 项，入围 {len(p.feasible)} 项。")
    print("本轮推荐 "+summary(p.best) if p.best else "本轮无解，保留未入围项用于核对。")
    print(f"查看组合 {case}，"+summary(o)+control(o))
    rows=verify_rows(s,o,o.results[case-1])
    print(f"当前组合梁单元复核通过 {len(rows)} 项。")
    for text in args.ask:
        reply=query(p,view,text)
        if reply is None:
            raise ValueError("无法识别追问。修改条件请使用 --edit。")
        print(reply)
    if args.fine:
        f=refine(s)
        print(f"0.1 mm 网格 {f.total} 项，入围 {f.count} 项。"+
              ("细化建议 "+summary(f.preferred) if f.preferred else "没有可行网格尺寸。"))
        print("细化建议仅供对照，查看项和导出直径保持不变。")
    if args.output:
        if args.output.suffix.lower()!=".zip":
            raise ValueError("--zip 请指定新的 .zip 文件。")
        _,raw=build(p,i,case-1,datetime.now(timezone.utc))
        if verify_zip(raw)!=(p,i,case-1):
            raise ValueError("下载包与查看项不一致。")
        try:
            with args.output.open("xb") as f:
                f.write(raw)
        except FileExistsError:
            raise ValueError("目标文件已存在，请换用新文件名。") from None
        print("整包复算一致，已写入",args.output)


def main(argv=None):
    parser=argparse.ArgumentParser(prog="run.cmd shaft",description=__doc__,allow_abbrev=False)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--example",choices=tuple(EXAMPLES),help="普通轴、功率平键或直齿轮，默认 shaft")
    group.add_argument("--previous",type=Path,help="从原始传动轴核算单 HTML 或 ZIP 复算")
    parser.add_argument("--edit",action="append",default=[],help="中文修改，可重复，按给定顺序生效")
    parser.add_argument("--confirm",action="store_true",help="核对后确认计算")
    parser.add_argument("--view",help="查看某个候选直径，单位 mm")
    parser.add_argument("--case",type=int,help="查看组合，编号从 1 开始")
    parser.add_argument("--ask",action="append",default=[],help="中文追问，可重复")
    parser.add_argument("--fine",action="store_true",help="在原候选范围内试算 0.1 mm 档位")
    parser.add_argument("--zip",dest="output",type=Path,help="写入新的传动轴整包文件")
    try:
        run(parser.parse_args(argv))
    except (ValueError,OSError,ArithmeticError) as exc:
        parser.error(str(exc))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
