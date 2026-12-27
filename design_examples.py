"""生成或复核配套示例文件。使用固定 STEP 时间戳，让相同输入可逐字节比较。"""
from datetime import datetime,timezone
from pathlib import Path
import argparse

from demo import combined_example
from portfolio import optimize
import portfolio_report as beam_report
from shaft import Spec,drive_example,gear_example,design
from shaft_geometry import stl,step,dxf,key_step
import shaft_report
import shaft_bundle
from shaft_diagram import gear_forces

ROOT = Path(__file__).resolve().parent/"docs"
STAMP = datetime(2026,12,27,14,35,tzinfo=timezone.utc)


def files():
    joint = optimize(*combined_example())
    yield "combined231.html",beam_report.html_bytes(joint)
    yield "combined231.csv",beam_report.csv_bytes(joint)
    gears=design(gear_example())
    yield "gears30.html",shaft_report.html_bytes(gears,0,1)
    yield "gears30.csv",shaft_report.csv_bytes(gears)
    yield "gear-kit.zip",shaft_bundle.build(gears,0,1,STAMP)[1]
    yield "gear-forward.svg",gear_forces(gears.spec,gears.best.results[1]).encode("utf-8")
    yield "gear-reverse.svg",gear_forces(gears.spec,gears.best.results[2]).encode("utf-8")
    for name,s in (("shaft28",Spec()),("drive32",drive_example())):
        p = design(s)
        D = p.best.diameter
        yield name+".html",shaft_report.html_bytes(p,0,1)
        yield name+".csv",shaft_report.csv_bytes(p)
        yield name+".step",step(s,D,STAMP)
        if s.key:
            yield "key8.step",key_step(s.key,STAMP)
        else:
            yield name+".dxf",dxf(s,D)
            yield name+".stl",stl(s,D)


def check(create=False):
    count=0
    for name,data in files():
        path=ROOT/name
        if create and not path.exists():
            with path.open("xb") as f:
                f.write(data)
        if path.read_bytes()!=data:
            raise ValueError(f"配套示例与当前复算结果不符，未覆盖。{name}")
        count+=1
    return count


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--create",action="store_true",help="只补建缺少的示例文件")
    print("逐字节核对通过",check(parser.parse_args().create),"个示例文件。")
