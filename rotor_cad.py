"""可选 Gmsh/OpenCASCADE 多实体装配。只接受本程序定义的数值参数。"""
from math import asin, isclose, pi, sqrt
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from rotor import parts, assess
from rotor_input import decode, encode

ASSEMBLY_NOTE = ("轴承仅为环形外包络，轮毂不含齿形。键与槽按名义尺寸、半键高、零间隙建模，"
                 "未设计轴向锁紧、圆角、公差与装拆工艺。装配体仅用于空间布置核对。")


def volumes(study, row):
    """用圆弓积分独立求每个实体的净体积，计入轴键槽和轮毂贯通槽。"""
    s = study.plan.spec
    removed = recess = 0
    if s.key:
        a, r, h = s.key.width/2, row.diameter/2, s.key.height/2
        area = a*sqrt(r*r-a*a)+r*r*asin(a/r)-2*a*(r-h)
        removed = 2*area*s.key.length
        recess = (s.key.width*s.key.height-area)*s.hub_width
    result = {}
    for part in parts(study, row):
        if part.tag == "shaft":
            volume = pi/4*(2*s.seat*s.journal**2 + (s.span-s.seat)*row.diameter**2)-removed
        elif part.tag.startswith("key"):
            volume = part.length*s.key.height*s.key.width
        else:
            volume = pi/4 * (part.od**2-part.bore**2)*part.length
            if part.tag.startswith("hub"):
                volume -= recess
        result[part.tag] = volume
    return result


def _model(gmsh, study, row, *, shaft_only=False):
    occ = gmsh.model.occ
    s, d = study.plan.spec, row.diameter
    members = parts(study, row)

    def cylinder(x, length, diameter):
        return [(3, occ.addCylinder(x, 0, 0, length, 0, 0, diameter/2))]

    def key(x, width):
        k = s.key
        return [(3, occ.addBox(x, -k.width/2, (d-k.height)/2, width, k.width, k.height))]

    result = {}
    for p in members:
        if shaft_only and p.tag != "shaft":
            continue
        if p.tag == "shaft":
            body = cylinder(s.seat/2, s.span-s.seat, d)
            ends = cylinder(-s.seat/2, s.seat, s.journal) + cylinder(s.span-s.seat/2, s.seat, s.journal)
            shape, _ = occ.fuse(body, ends)
            if s.key:
                slots = [key(k.start, k.length)[0] for k in members if k.tag.startswith("key")]
                shape, _ = occ.cut(shape, slots)
        elif p.tag.startswith("key"):
            shape = key(p.start, p.length)
        else:
            shape, _ = occ.cut(cylinder(p.start, p.length, p.od), cylinder(p.start, p.length, p.bore))
            if p.tag.startswith("hub") and s.key:
                shape, _ = occ.cut(shape, key(p.start, p.length))
        if len(shape) != 1 or shape[0][0] != 3:
            raise ArithmeticError("装配零件布尔运算失败。")
        result[p.tag] = shape[0]
    occ.synchronize()
    for label, entity in result.items():
        gmsh.model.setEntityName(*entity, label)
    return result


def _verify(gmsh, expected, entities):
    occ = gmsh.model.occ
    items = [item for item in entities if item[0] == 3]
    if len(items) != len(expected):
        raise ArithmeticError("实体数与物料清单不一致。")
    actual = []
    for dim, tag in items:
        actual.append(occ.getMass(dim, tag))
        faces = gmsh.model.getBoundary([(dim, tag)], oriented=False)
        if not faces or gmsh.model.getBoundary(faces, combined=True, oriented=False):
            raise ArithmeticError("装配零件存在非闭合边。")
    for a, b in zip(sorted(actual), sorted(expected.values()), strict=True):
        if not isclose(a, b, rel_tol=2e-7, abs_tol=1e-5):
            raise ArithmeticError(f"实体净体积不符 {a:.9g} / {b:.9g} mm³。")


def build(gmsh, study, row, filename, check_mesh=False):
    """导出前后各检一次，回读后分割全部接触面并检查正体积重叠。"""
    expected = volumes(study, row)
    gmsh.clear()
    gmsh.model.add("rotor")
    made = _model(gmsh, study, row)
    _verify(gmsh, expected, made.values())
    gmsh.write(str(filename))
    gmsh.clear()
    gmsh.model.add("readback")
    occ = gmsh.model.occ
    imported = occ.importShapes(str(filename), highestDimOnly=True)
    occ.synchronize()
    _verify(gmsh, expected, imported)
    fragments, _ = occ.fragment(imported[:1], imported[1:])
    occ.synchronize()
    union = sum(occ.getMass(dim, tag) for dim, tag in fragments if dim == 3)
    if not isclose(union, sum(expected.values()), rel_tol=3e-8, abs_tol=1e-5):
        raise ArithmeticError("装配存在正体积重叠。")
    if check_mesh:
        gmsh.option.setNumber("Mesh.MeshSizeMax", study.plan.spec.journal/3)
        gmsh.model.mesh.generate(3)
        for dim, tag in gmsh.model.getEntities(3):
            if not sum(map(len, gmsh.model.mesh.getElements(dim, tag)[1])):
                raise ArithmeticError("实体未生成体网格。")
    return len(made)


def assembly_step(study, row):
    """Gmsh 使用全局模型，网页会话间以独立子进程隔离，失败时不留下可下载的旧文件。"""
    parts(study, row)
    raw = encode(study.plan.spec, study.settings, row.diameter, 1)
    with TemporaryDirectory() as folder:
        try:
            run = subprocess.run([sys.executable, "-E", "-s", "-X", "utf8", str(Path(__file__).resolve()), "--worker"],
                                 input=raw, cwd=folder, capture_output=True, timeout=100)
            target = Path(folder, "rotor.step")
            if run.returncode == 3:
                raise ValueError("需安装 Gmsh，请查看 requirements-simulation.txt。")
            if run.returncode or not target.is_file():
                raise ValueError("装配布尔运算或 STEP 回读未通过，请检查尺寸和依赖。")
            return target.read_bytes()
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("装配导出进程不可用或超时，请检查工作目录与 Gmsh 安装。") from exc


if __name__ == "__main__":
    if sys.argv[1:] != ["--worker"]:
        raise SystemExit("请使用 run.cmd rotor --help。")
    try:
        import gmsh
    except (ImportError, OSError):
        raise SystemExit(3)
    from rotor_input import MAX_INPUT
    spec, cfg, diameter, _ = decode(sys.stdin.buffer.read(MAX_INPUT+1))
    study = assess(spec, cfg)
    path = Path("rotor.step")
    if path.exists():
        raise SystemExit("输出文件已存在。")
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        build(gmsh, study, study.select(diameter), path)
    finally:
        gmsh.finalize()
