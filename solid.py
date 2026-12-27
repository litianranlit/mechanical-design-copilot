"""矩形梁的共用几何和实验性 STEP 导出。坐标单位为 mm。"""
from datetime import datetime, timezone
from fractions import Fraction
from sys import float_info

from beam import Beam, Result, positive

STEP_PRECISION_MM = 1e-7


def can_export(beam: Beam, row: Result) -> bool:
    positive("height_mm", row.height_mm)
    dims = beam.length_mm, beam.width_mm, row.height_mm
    if min(dims) <= STEP_PRECISION_MM:
        return False
    # 导出时保证本项目的体积核对接口也能返回有限值。
    length, width, height = map(Fraction, dims)
    return length * width * height <= float_info.max


# 从实体外侧看，每个面的四个顶点逆时针排列。依次为 -X、+X、-Z、+Y、+Z、-Y。
FACES = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))


def corners(beam: Beam, row: Result):
    b, h = beam.width_mm / 2, row.height_mm / 2
    return [(x, y, z) for x in (0, beam.length_mm)
            for y, z in ((-b, -h), (b, -h), (b, h), (-b, h))]


def _real(value):
    # STEP 实数的小数点必填，即使数值以科学计数法表示。
    mantissa, marker, exponent = repr(float(value)).upper().partition("E")
    if "." not in mantissa:
        mantissa += "."
    return mantissa + marker + exponent


def step_model(beam: Beam, row: Result, created: datetime) -> bytes:
    """用六个平面和十二条共享直边描述当前查看项的未变形实体。"""
    if not can_export(beam, row):
        raise ValueError("尺寸必须大于 STEP 导出精度，且体积不能超出核对范围")
    return brep("beam", "Rectangular cantilever", "Rectangular beam in mm", created,
                lambda *args: _box_faces(corners(beam, row), *args))


def brep(name, title, description, created, make_faces):
    """共用 AP214 的产品信息、毫米单位和闭壳。文本参数仅使用内部固定名称。"""
    records = []

    def add(entity):
        ref = f"#{len(records) + 1}"
        records.append(f"{ref}={entity};")
        return ref

    def point(xyz):
        return add(f"CARTESIAN_POINT('',({','.join(map(_real, xyz))}))")

    def direction(xyz):
        return add(f"DIRECTION('',({','.join(map(_real, xyz))}))")

    def placement(origin, normal, axis):
        return add(f"AXIS2_PLACEMENT_3D('',{origin},{normal},{axis})")

    context = add("APPLICATION_CONTEXT('automotive design')")
    add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{context})")
    mechanical = add(f"PRODUCT_CONTEXT('',{context},'mechanical')")
    product = add(f"PRODUCT('{name}','{title}','',({mechanical}))")
    version = add(f"PRODUCT_DEFINITION_FORMATION('1','',{product})")
    design = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{context},'design')")
    part = add(f"PRODUCT_DEFINITION('design','',{version},{design})")
    shape = add(f"PRODUCT_DEFINITION_SHAPE('','',{part})")
    mm = add("(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.))")
    rad = add("(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.))")
    sr = add("(NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT())")
    precision = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE({_real(STEP_PRECISION_MM)}),{mm},'distance_accuracy_value','')")
    space = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({precision})) "
                f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({mm},{rad},{sr})) REPRESENTATION_CONTEXT('','3D'))")
    frame = placement(point((0, 0, 0)), direction((0, 0, 1)), direction((1, 0, 0)))
    faces = make_faces(add,point,direction,placement)
    shell = add(f"CLOSED_SHELL('',({','.join(faces)}))")
    solid = add(f"MANIFOLD_SOLID_BREP('{name.title()}',{shell})")
    rep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({frame},{solid}),{space})")
    add(f"SHAPE_DEFINITION_REPRESENTATION({shape},{rep})")
    stamp = created.astimezone(timezone.utc).isoformat(timespec="seconds")
    header = [
        "ISO-10303-21;", "HEADER;", f"FILE_DESCRIPTION(('{description}'),'2;1');",
        f"FILE_NAME('{name}.step','{stamp}',(''),(''),'Mechanical Design Copilot','Python','');",
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));", "ENDSEC;", "DATA;",
    ]
    return "\n".join([*header, *records, "ENDSEC;", "END-ISO-10303-21;", ""]).encode("ascii")


def _box_faces(coords,add,point,direction,placement):
    points = [point(xyz) for xyz in coords]
    vertices = [add(f"VERTEX_POINT('',{p})") for p in points]
    edges = {}

    def along(i, j):
        return tuple((b > a) - (b < a) for a, b in zip(coords[i], coords[j]))

    def oriented_edge(i, j):
        a, b = sorted((i, j))
        if (a, b) not in edges:
            vector = add(f"VECTOR('',{direction(along(a, b))},1.)")
            line = add(f"LINE('',{points[a]},{vector})")
            edges[a, b] = add(f"EDGE_CURVE('',{vertices[a]},{vertices[b]},{line},.T.)")
        sense = ".T." if i == a else ".F."
        return add(f"ORIENTED_EDGE('',*,*,{edges[a, b]},{sense})")

    faces = []
    for indices in FACES:
        boundary = [oriented_edge(i, j) for i, j in zip(indices, indices[1:] + indices[:1])]
        loop = add(f"EDGE_LOOP('',({','.join(boundary)}))")
        bound = add(f"FACE_OUTER_BOUND('',{loop},.T.)")
        a, b, _, d = indices
        u, v = along(a, b), along(a, d)
        normal = tuple(u[i-2]*v[i-1] - u[i-1]*v[i-2] for i in range(3))
        local = placement(points[a], direction(normal), direction(u))
        plane = add(f"PLANE('',{local})")
        faces.append(add(f"ADVANCED_FACE('',({bound}),{plane},.T.)"))
    return faces
