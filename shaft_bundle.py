"""传动轴整套下载与复算。仅在内存读取原始核算单，按相同输入重建所有文件。"""
import argparse
import csv
from datetime import datetime,timezone
from io import BytesIO,StringIO
from pathlib import Path
import struct
from zipfile import ZipFile,ZipInfo,BadZipFile,ZIP_STORED

from advisor import num
from shaft import NOTE,KEY_NOTE,GEAR_NOTE
from shaft_request import summary
from shaft_report import html_bytes,csv_bytes,verify
from shaft_elements import verify_rows
from shaft_geometry import step,dxf,stl,key_step
from shaft_diagram import gear_forces


MAX_SIZE=2*1024**2
DOCS=("readme.txt","shaft.html","shaft.csv","beam-check.csv","shaft.step","shaft.dxf","shaft.stl")


def check_csv(p,index):
    data=StringIO(newline="")
    writer=csv.writer(data)
    writer.writerow(("轴身直径_mm","组合","检查项","选型值","梁单元解","绝对差","复核"))
    o=p.options[index]
    for case in o.results:
        for label,a,b in verify_rows(p.spec,o,case):
            writer.writerow((num(o.diameter),case.number,label,f"{a:.12g}",f"{b:.12g}",f"{abs(a-b):.7g}","一致"))
    return data.getvalue().encode("utf-8-sig")


def notes(p,index,combo,stamp):
    o=p.options[index]
    lines=["阶梯传动轴静力初筛","确认时间（UTC） "+stamp.isoformat(timespec="seconds"),
           "导出查看项 "+summary(o),f"核算单当前显示组合 {combo+1}。",
           "本轮推荐 "+summary(p.best) if p.best else "本轮没有满足全部限制的候选。",
           "", "shaft.html  载荷、限制和结论。可用浏览器离线打开。",
           "shaft.csv  所有候选直径的各组结果。",
           "beam-check.csv  当前直径每个组合的梁单元独立复核。判定使用未舍入数值。",
           "shaft.step  未开槽轴毛坯。shaft.stl 是同一毛坯的三角网格，shaft.dxf 是轴向剖面。尺寸为 mm。"]
    if p.spec.key:
        lines.append("key.step  单根平键。"+KEY_NOTE)
    if p.spec.gears:
        lines.append("gear-forces.svg  当前组合的齿轮力方向，箭头仅表示方向。")
        lines.append(GEAR_NOTE)
    lines.extend(["",NOTE,"在阶梯传动轴设计页载入原 ZIP 或其中的 shaft.html，从输入重新计算。"
                  "整包复算检查导出一致性，无法证明作者身份或实际设计安全性。"])
    return ("\r\n".join(lines)+"\r\n").encode("utf-8-sig")


def build(p,index,combo,created):
    """以 ZIP 可表示的两秒精度冻结 UTC 时间戳，单文件和整包复用相同内容。"""
    html=html_bytes(p,index,combo)
    if created.utcoffset() is None:
        raise ValueError("请提供带时区的确认时间。")
    stamp=created.astimezone(timezone.utc).replace(microsecond=0)
    stamp=stamp.replace(second=stamp.second//2*2)
    if not 1980<=stamp.year<=2107:
        raise ValueError("确认时间超出 ZIP 可用范围。")
    s=p.spec
    D=p.options[index].diameter
    files={"readme.txt":notes(p,index,combo,stamp),"shaft.html":html,"shaft.csv":csv_bytes(p),
           "beam-check.csv":check_csv(p,index),"shaft.step":step(s,D,stamp),
           "shaft.dxf":dxf(s,D),"shaft.stl":stl(s,D)}
    if s.key:
        files["key.step"]=key_step(s.key,stamp)
    if s.gears:
        files["gear-forces.svg"]=gear_forces(s,p.options[index].results[combo]).encode("utf-8")
    output=BytesIO()
    with ZipFile(output,"w") as archive:
        for name,raw in files.items():
            entry=ZipInfo(name,stamp.timetuple()[:6])
            entry.create_system=0
            archive.writestr(entry,raw)
    if output.tell()>MAX_SIZE:
        raise ValueError("整套文件超过 2 MiB。")
    return files,output.getvalue()


def verify_zip(raw):
    """拒绝额外条目、压缩、加密与改写。整个过程不向磁盘解包。"""
    if type(raw) is not bytes or not 0<len(raw)<=MAX_SIZE:
        raise ValueError("请使用不超过 2 MiB 的原始传动轴 ZIP。")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            names=tuple(archive.namelist())
            if names not in (DOCS,DOCS+("key.step",),DOCS+("gear-forces.svg",),DOCS+("key.step","gear-forces.svg")):
                raise ValueError
            for item in archive.infolist():
                if (item.orig_filename!=item.filename or item.compress_type!=ZIP_STORED or
                    item.flag_bits or item.file_size!=item.compress_size or not 0<item.file_size<=MAX_SIZE):
                    raise ValueError
            stamp=datetime(*archive.getinfo("shaft.html").date_time,tzinfo=timezone.utc)
            p,i,j=verify(archive.read("shaft.html"))
        _,expected=build(p,i,j,stamp)
    except (ValueError,BadZipFile,RuntimeError,EOFError,ArithmeticError,struct.error,IndexError,KeyError):
        raise ValueError("无法复算传动轴 ZIP，请载入本程序导出的原始文件。") from None
    if raw!=expected:
        raise ValueError("整包复算不一致，可能混入了其他尺寸的文件或压缩包被修改。")
    return p,i,j


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    args=parser.parse_args()
    try:
        with args.file.open("rb") as f:
            p,i,j=verify_zip(f.read(MAX_SIZE+1))
        print(f"整包复算通过，查看组合 {j+1}，"+summary(p.options[i]))
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
