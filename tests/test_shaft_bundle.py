from dataclasses import replace
from datetime import timedelta,timezone
from io import BytesIO
import csv
from zipfile import ZipFile,ZIP_DEFLATED

import pytest

from design_examples import STAMP
from shaft import Spec,drive_example,gear_example,design
from shaft_bundle import MAX_SIZE,build,verify_zip,DOCS
from shaft_geometry import step,dxf,stl,key_step
from shaft_report import html_bytes,csv_bytes


@pytest.mark.parametrize("seed",range(4))
def test_with_and_without_optional_parts(seed):
    from design_invariants import bundle
    report=bundle(11226000+seed)
    assert report["files"]==7+(seed<2)+seed%2


def test_direction_diagram_follows_torque():
    from xml.etree import ElementTree as ET
    from shaft_diagram import gear_forces
    p=design(gear_example())
    def arrows(i):
        img=ET.fromstring(gear_forces(p.spec,p.best.results[i]))
        assert f"组合 {i+1}" in img.attrib["aria-label"]
        return [node.attrib["d"] for node in img.iter() if node.get("stroke-width")=="4"]
    a,b=arrows(1),arrows(2)
    assert len(a)==len(b)==4
    assert a[1::2]==b[1::2] and a[0]!=b[0] and a[2]!=b[2]


@pytest.mark.parametrize("s",[Spec(),drive_example(),gear_example(),replace(gear_example(),mass_cap=.01)])
@pytest.mark.parametrize("i,j",[(0,1),(8,2)])
def test_pack_matches_all_downloads_and_no_match(s,i,j):
    plan=design(s)
    files,raw=build(plan,i,j,STAMP)
    assert verify_zip(raw)==(plan,i,j)
    assert build(plan,i,j,(STAMP+timedelta(seconds=1)).astimezone(timezone(timedelta(hours=8))))==(files,raw)
    o=plan.options[i]
    with ZipFile(BytesIO(raw)) as z:
        assert z.namelist()==list(DOCS)+(["key.step"] if s.key else [])+(["gear-forces.svg"] if s.gears else [])
        assert all(z.read(name)==value for name,value in files.items())
        assert z.read("shaft.step")==step(s,o.diameter,STAMP)
        assert z.read("shaft.dxf")==dxf(s,o.diameter)
        assert z.read("shaft.stl")==stl(s,o.diameter)
        assert z.read("shaft.html")==html_bytes(plan,i,j)
        assert z.read("shaft.csv")==csv_bytes(plan)
        rows=list(csv.DictReader(z.read("beam-check.csv").decode("utf-8-sig").splitlines()))
        assert len(rows)==30 and {int(r["组合"]) for r in rows}=={1,2,3}
        assert all(r["复核"]=="一致" and float(r["轴身直径_mm"])==o.diameter for r in rows)
        if not plan.best:
            assert "没有满足全部限制" in z.read("readme.txt").decode("utf-8-sig")
        if s.key:
            assert z.read("key.step")==key_step(s.key,STAMP)


def test_mixed_diameter_and_changed_selection():
    p=design(gear_example())
    files,raw=build(p,0,0,STAMP)
    alternate,_=build(p,1,2,STAMP)
    for name in ("shaft.step","shaft.html","beam-check.csv","shaft.dxf","shaft.stl"):
        out=BytesIO()
        with ZipFile(BytesIO(raw)) as src,ZipFile(out,"w") as z:
            for entry in src.infolist():
                z.writestr(entry,alternate[name] if name==entry.filename else files[entry.filename])
        with pytest.raises(ValueError,match="整包复算不一致"):
            verify_zip(out.getvalue())


def test_memory_only_verification_rejects_modified_archives():
    files,raw=build(design(Spec()),0,0,STAMP)
    for data in (None,b"",b"not zip",raw+b"x",raw[:-30],b"xyz"+raw,raw[:20]+raw[22:],b"0"*(MAX_SIZE+1)):
        with pytest.raises(ValueError):
            verify_zip(data)
    for names,method in ((DOCS[:-1],0),(DOCS+("extra.txt",),0),(DOCS,ZIP_DEFLATED),(DOCS[::-1],0)):
        out=BytesIO()
        with ZipFile(out,"w",compression=method) as z:
            for name in names:
                z.writestr(name,files.get(name,b"unused"))
        with pytest.raises(ValueError):
            verify_zip(out.getvalue())
    for date in (STAMP.replace(tzinfo=None),STAMP.replace(year=1979),STAMP.replace(year=2108)):
        with pytest.raises(ValueError):
            build(design(Spec()),0,0,date)


def test_full_size_gear_pack():
    from shaft import Factors
    s=replace(gear_example(),diameters=tuple(21+i*.5 for i in range(60)),
              combos=tuple(Factors(0,0,k) for k in (-2,-1.5,-1,-.5,.5,1,1.5,2)))
    p=design(s)
    files,raw=build(p,59,7,STAMP)
    assert len(raw)<MAX_SIZE
    assert len(files["shaft.csv"].splitlines())==481
    assert len(files["beam-check.csv"].splitlines())==81
    assert verify_zip(raw)==(p,59,7)
