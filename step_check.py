"""开发检查，限本项目生成的矩形梁 STEP。与导出器独立，供 pytest 和浏览器复测共用。"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from itertools import product
from math import isfinite
from fractions import Fraction
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re


def _records(data):
    """只接受本项目的单段 STEP 文件。先隔离头尾，避免跳过额外数据。"""
    header, separator, body = data.partition("DATA;\n")
    assert separator and data.isascii() and body.endswith("ENDSEC;\nEND-ISO-10303-21;\n")
    first, section, description, filename, schema, end = header.splitlines()
    assert (first, section, end) == ("ISO-10303-21;", "HEADER;", "ENDSEC;")
    assert description == "FILE_DESCRIPTION(('Rectangular beam in mm'),'2;1');"
    assert schema == "FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));"
    match = re.fullmatch(
        r"FILE_NAME\('beam\.step','([^']+)',\(''\),\(''\),'Mechanical Design Copilot','Python',''\);",
        filename,
    )
    assert match
    stamp = datetime.fromisoformat(match[1])
    assert stamp.tzinfo == timezone.utc and stamp.isoformat(timespec="seconds") == match[1]
    lines = body.splitlines()[:-2]
    entities = {}
    for line in lines:
        key, value = line.split("=", 1)
        assert re.fullmatch(r"#[1-9]\d*", key) and key not in entities
        assert value.endswith(");") and value.count(";") == 1
        entities[key] = value
    return entities


def _check_references(entities, roots, refs):
    """所有记录须能从形状关联或应用协议沿引用到达。"""
    pending = list(roots)
    seen = set()
    while pending:
        key = pending.pop()
        assert key in entities, "存在无效的 STEP 引用"
        if key not in seen:
            seen.add(key)
            pending.extend(refs(key))
    assert seen == entities.keys(), "STEP 含未关联的额外记录"


def check_step(data: str, length: float, width: float, height: float) -> float:
    """按引用重建面的有向边界，返回以 mm³ 表示的有向体积。"""
    if not __debug__:
        raise RuntimeError("请勿使用 -O，检查需要启用 assert")
    assert all(isfinite(value) and value > 1e-7 for value in (length, width, height))
    entities = _records(data)

    def refs(key):
        return re.findall(r"#\d+", entities[key])

    def find(kind):
        return [key for key, item in entities.items() if item.startswith(kind + "(")]

    def xyz(key):
        assert entities[key].startswith(("CARTESIAN_POINT(", "DIRECTION("))
        values = entities[key].split("',(")[1].split(")")[0].split(",")
        assert len(values) == 3 and all("." in value for value in values)
        coords = tuple(map(float, values))
        try:
            assert all(isfinite(v) and Decimal(str(v)) == Decimal(raw)
                       for v, raw in zip(coords, values, strict=True))
        except InvalidOperation as exc:
            raise ValueError("STEP 坐标格式错误") from exc
        return coords

    assert len(find("VERTEX_POINT")) == 8 and len(find("EDGE_CURVE")) == 12
    solid, = find("MANIFOLD_SOLID_BREP")
    rep, = find("ADVANCED_BREP_SHAPE_REPRESENTATION")
    link, = find("SHAPE_DEFINITION_REPRESENTATION")
    protocol, = find("APPLICATION_PROTOCOL_DEFINITION")
    _check_references(entities, (link, protocol), refs)
    context, = find("APPLICATION_CONTEXT")
    assert entities[context] == "APPLICATION_CONTEXT('automotive design');"
    assert entities[protocol] == (
        f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{context});"
    )
    shape, representation = refs(link)
    assert representation == rep and [shape] == find("PRODUCT_DEFINITION_SHAPE")
    part, = refs(shape)
    assert [part] == find("PRODUCT_DEFINITION")
    version, design = refs(part)
    assert [version] == find("PRODUCT_DEFINITION_FORMATION")
    assert [design] == find("PRODUCT_DEFINITION_CONTEXT")
    product_id, = refs(version)
    assert [product_id] == find("PRODUCT")
    mechanical, = refs(product_id)
    assert [mechanical] == find("PRODUCT_CONTEXT")
    assert refs(mechanical) == refs(design) == [context]
    frame, represented, space = refs(rep)
    assert entities[frame].startswith("AXIS2_PLACEMENT_3D(")
    assert represented == solid and "GLOBAL_UNIT_ASSIGNED_CONTEXT" in entities[space]
    precision, mm, rad, sr = refs(space)
    assert "GEOMETRIC_REPRESENTATION_CONTEXT(3)" in entities[space]
    assert f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({precision}))" in entities[space]
    assert f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({mm},{rad},{sr}))" in entities[space]
    assert entities[mm] == "(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));"
    assert entities[rad] == "(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.));"
    assert entities[sr] == "(NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT());"
    assert refs(precision) == [mm] and re.search(r"LENGTH_MEASURE\(1\.E-0?7\)", entities[precision])
    assert [entities[key].split("(")[0] for key in refs(frame)] == ["CARTESIAN_POINT", "DIRECTION", "DIRECTION"]
    assert list(map(xyz, refs(frame))) == [(0, 0, 0), (0, 0, 1), (1, 0, 0)]
    shell, = refs(solid)
    assert [shell] == find("CLOSED_SHELL")
    assert refs(shell) == find("ADVANCED_FACE") and len(refs(shell)) == 6
    points = {k: xyz(refs(k)[0]) for k in find("VERTEX_POINT")}
    assert len(set(points.values())) == 8
    extents = [(min(axis), max(axis)) for axis in zip(*points.values())]
    actual = [hi-lo for lo, hi in extents]
    assert extents == [(0, length), (-width/2, width/2), (-height/2, height/2)], (
        f"实际外形 X × Y × Z 为 {actual[0]} × {actual[1]} × {actual[2]} mm，请检查尺寸和原点。"
    )
    assert set(points.values()) == set(product(*extents))
    assert all(entities[refs(k)[0]].startswith("CARTESIAN_POINT(") for k in points)
    uses = Counter()
    sides = set()
    volume = 0
    for face in refs(shell):
        bound, plane = refs(face)
        assert entities[face].endswith(".T.);") and entities[bound].endswith(".T.);")
        assert entities[bound].startswith("FACE_OUTER_BOUND(")
        assert entities[plane].startswith("PLANE(")
        assert entities[refs(plane)[0]].startswith("AXIS2_PLACEMENT_3D(")
        local, = refs(plane)
        assert [entities[key].split("(")[0] for key in refs(local)] == ["CARTESIAN_POINT", "DIRECTION", "DIRECTION"]
        origin, normal, axis = map(xyz, refs(local))
        loop, = refs(bound)
        assert entities[loop].startswith("EDGE_LOOP(")
        segments = []
        for oriented in refs(loop):
            assert entities[oriented].startswith("ORIENTED_EDGE(")
            edge, = refs(oriented)
            assert entities[edge].startswith("EDGE_CURVE(")
            assert entities[oriented].endswith((".T.);", ".F.);"))
            assert entities[edge].endswith(".T.);")
            i, j, line = refs(edge)
            assert entities[line].startswith("LINE(")
            start, vector = refs(line)
            assert entities[vector].startswith("VECTOR(") and entities[vector].endswith(",1.);")
            assert entities[refs(vector)[0]].startswith("DIRECTION(")
            assert [start] == refs(i) and xyz(start) == points[i]
            delta = [b-a for a, b in zip(points[i], points[j])]
            assert sum(d != 0 for d in delta) == 1
            assert xyz(refs(vector)[0]) == tuple(d/max(map(abs, delta)) for d in delta)
            forward = entities[oriented].endswith(".T.);")
            uses[edge, forward] += 1
            segments.append((i, j) if forward else (j, i))
        assert len(segments) == 4
        assert all(end == following[0] for (_, end), following in zip(segments, segments[1:] + segments[:1]))
        corners = [points[i] for i, _ in segments]
        assert origin == corners[0] and len(set(corners)) == 4
        fixed, = [i for i in range(3) if len({p[i] for p in corners}) == 1]
        sides.add((fixed, origin[fixed]))
        outward = 1 if origin[fixed] == extents[fixed][1] else -1
        assert normal[fixed] == outward
        # 先用分数计算叉积，避免面面积中间溢出。保留原文件解析后的二进制坐标。
        u, v = [[Fraction(b)-Fraction(a) for a, b in zip(origin, q)] for q in (corners[1], corners[-1])]
        cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
        area = max(map(abs, cross))
        assert normal == tuple(c/area for c in cross)
        assert axis == tuple(c/max(map(abs, u)) for c in u)
        volume += sum(Fraction(x)*n for x, n in zip(origin, cross))/3
    assert len(uses) == 24 and set(uses.values()) == {1}
    assert len(sides) == 6
    assert volume > 0 and volume == Fraction(length) * Fraction(width) * Fraction(height)
    return float(volume)


def main():
    parser = argparse.ArgumentParser(description="仅检查本项目生成的矩形梁 STEP，尺寸按 X、Y、Z 顺序填写，单位 mm")
    parser.add_argument("file", type=Path)
    parser.add_argument("length", type=float)
    parser.add_argument("width", type=float)
    parser.add_argument("height", type=float)
    args = parser.parse_args()
    try:
        volume = check_step(args.file.read_text(encoding="ascii"), args.length, args.width, args.height)
    except (OSError, ValueError, AssertionError, IndexError, KeyError, ArithmeticError, RuntimeError) as exc:
        parser.error(f"检查失败，请核对文件、长度、水平宽度和竖直高度。{exc}")
    print(f"通过。单个闭合实体，体积 {volume:.12g} mm³")


if __name__ == "__main__":
    main()
