"""复用装配中轴实体的名义几何，以直边十节点四面体求解带键槽轴。"""
from dataclasses import dataclass
from math import isclose, sqrt
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from scipy import sparse

from rotor import assess, parts
from rotor_cad import _model, volumes
from rotor_input import encode
from rotor_solid import elasticity, solve_grid, strain_from_grad

NOTE = ("装配轴单体，槽位固定在 +Z。直边十节点四面体，按截面节点拟合轴线运动，"
        "不含键与轮毂接触、轴承接触和预紧。仅代表当前角位置。"
        "槽端与轴肩尖角未倒圆，局部应力受网格影响，不能直接用于疲劳定寿。")
EDGES = np.array(((0,1), (1,2), (2,0), (0,3), (1,3), (2,3)))
CORNERS = np.array(((-1., -1., -1.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)))
GAUSS = np.eye(4)/sqrt(5)+(1-1/sqrt(5))/4
FACES = ((0, 2, 1, 6, 5, 4), (0, 1, 3, 4, 8, 7), (0, 3, 2, 7, 9, 6), (1, 2, 3, 5, 9, 8))


@dataclass
class Tetra:
    xyz: np.ndarray
    cells: np.ndarray
    planes: tuple
    level: int

    def triangles(self):
        skin = {}
        for i, cell in enumerate(self.cells.tolist()):
            for face in FACES:
                item = tuple(cell[j] for j in face)
                key = tuple(sorted(item[:3]))
                if key in skin:
                    del skin[key]
                else:
                    skin[key] = (i, item)
        for i, (a, b, c, d, e, f) in skin.values():
            for tri in ((a,d,f), (b,e,d), (c,f,e), (d,e,f)):
                yield i, tri


def elevate(xyz, cells, xs, level):
    """共享边中点。VTK_QUADRATIC_TETRA 的边顺序为 01、12、20、03、13、23。"""
    edges = np.sort(cells[:, EDGES].reshape(-1, 2), axis=1)
    pairs, index = np.unique(edges, axis=0, return_inverse=True)
    second = np.column_stack((cells, index.reshape(-1, 6)+len(xyz))).astype(np.int32)
    points = np.vstack((xyz, xyz[pairs].mean(axis=1)))
    if len(points) > 15000 or len(cells) > 9800:
        raise ValueError("带槽四面体网格超过本机模式上限，请选粗网格或减小长径比。")
    planes = tuple(np.flatnonzero(np.abs(points[:, 0]-x) < 1e-7) for x in xs)
    if min(map(len, planes)) < 6:
        raise ArithmeticError("四面体网格缺少完整的载荷或支承截面。")
    return Tetra(points, second, planes, level)


def linear_mesh(gmsh, study, row, level):
    """在四处作用平面分割实体，确保载荷不会吸附到最近一排节点。"""
    s, d = study.plan.spec, row.diameter
    gmsh.clear()
    gmsh.model.add("shaft")
    occ = gmsh.model.occ
    entity = _model(gmsh, study, row, shaft_only=True)["shaft"]
    xs = (0, s.x1, s.x2, s.span)
    cuts = [(2, occ.addDisk(x, 0, 0, d, d, zAxis=[1,0,0])) for x in xs]
    frags, _ = occ.fragment([entity], cuts)
    occ.synchronize()
    split = [tag for dim, tag in frags if dim == 3]
    target = volumes(study, row)["shaft"]
    if len(split) != 5 or not isclose(sum(occ.getMass(3, t) for t in split), target, rel_tol=2e-7):
        raise ArithmeticError("截面分割改变了轴实体净体积。")
    outer = [(dim, tag) for dim, tag in gmsh.model.getEntities(2)
             if not len(gmsh.model.getAdjacencies(dim, tag)[0])]
    if outer:
        occ.remove(outer, recursive=True)
        occ.synchronize()
    size = min(d/4.25, s.journal/2.6) if level == 1 else min(d/5.5, s.journal/3.25)
    gmsh.option.setNumber("Mesh.MeshSizeMin", size)
    gmsh.option.setNumber("Mesh.MeshSizeMax", size)
    gmsh.option.setNumber("Mesh.ElementOrder", 1)
    gmsh.model.mesh.generate(3)
    ids, coords, _ = gmsh.model.mesh.getNodes()
    _, element_nodes = gmsh.model.mesh.getElementsByType(4)
    used, index = np.unique(element_nodes, return_inverse=True)
    order = np.argsort(ids)
    points = coords.reshape(-1, 3)[order[np.searchsorted(ids[order], used)]]
    return points, index.reshape(-1, 4).astype(np.int32)


def mesh(study, row, level):
    parts(study, row)
    s = study.plan.spec
    if type(level) is not int or level not in (1, 2):
        raise ValueError("请选择 1 或 2 档四面体网格。")
    if (s.poisson >= .46 or row.diameter > 2.2*s.journal or row.diameter < 1.03*s.journal or
            s.span > 18*s.journal or s.seat < .25*s.journal or s.seat > 2*s.journal or s.journal < 1):
        raise ValueError("当前四面体模式适用普通比例的阶梯轴，请核对长径比、轴肩和泊松比。")
    data = encode(s, study.settings, row.diameter, 1)
    with TemporaryDirectory() as folder:
        try:
            proc = subprocess.run([sys.executable, "-E", "-s", "-X", "utf8", str(Path(__file__).resolve()),
                                   "--mesh", str(level)], cwd=folder, input=data, capture_output=True, timeout=60)
            if proc.returncode == 3:
                raise ValueError("请安装 requirements-simulation.txt 中的 Gmsh。")
            if proc.returncode:
                raise ArithmeticError("无法对装配轴进行截面分割或剖分，请复核键槽和轴肩尺寸。")
            with np.load(Path(folder, "tet.npz"), allow_pickle=False) as raw:
                return elevate(raw["xyz"], raw["cells"], (0, s.x1, s.x2, s.span), level)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("网格子进程不可用或已超时。") from exc


def geometry(points):
    mat = points[:, 1:4, :]-points[:, :1, :]
    det = np.linalg.det(mat)
    if not np.all(np.isfinite(det)) or np.any(det <= 0):
        raise ArithmeticError("存在体积非正的四面体。")
    return CORNERS @ np.linalg.inv(mat).transpose(0, 2, 1), det/6


def strain(grad, loc):
    a, b = EDGES.T
    vertex = grad*(4*loc-1)[:, None]
    mid = 4*(loc[a, None]*grad[:, b]+loc[b, None]*grad[:, a])
    return strain_from_grad(np.concatenate((vertex, mid), axis=1))


def stiffness(points, material):
    grad, volume = geometry(points)
    K = np.zeros((len(points), 30, 30))
    for loc in GAUSS:
        B = strain(grad, loc)
        K += B.transpose(0, 2, 1) @ material @ B
    return K*(volume/4)[:, None, None], volume


def assemble(grid, material):
    n = 3*len(grid.xyz)
    K = sparse.csr_matrix((n, n))
    volume = 0.
    for start in range(0, len(grid.cells), 640):
        cells = grid.cells[start:start+640]
        k, v = stiffness(grid.xyz[cells], material)
        volume += v.sum()
        dofs = (cells[:, :, None]*3+np.arange(3, dtype=np.int32)).reshape(-1, 30)
        rows = np.repeat(dofs, 30, axis=1).ravel()
        cols = np.tile(dofs, (1, 30)).ravel()
        K += sparse.coo_matrix((k.ravel(), (rows, cols)), shape=(n, n)).tocsr()
    return K, float(volume)


def simulate(study, row, level=1):
    grid = mesh(study, row, level)
    s = study.plan.spec
    mat = elasticity(s.e_mpa, s.poisson)
    K, volume = assemble(grid, mat)
    target = volumes(study, row)["shaft"]
    if abs(volume/target-1) > .05:
        raise ArithmeticError("四面体体积与装配净体积相差超过 5%，请细化网格。")
    return solve_grid(s, row.option.results, study.settings.boundary, grid, mat, K, volume,
                      lambda points: strain(geometry(points)[0], np.full(4, .25)))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--mesh" or sys.argv[2] not in ("1","2"):
        raise SystemExit("请使用 run.cmd rotor --help。")
    from rotor_input import decode, MAX_INPUT
    try:
        import gmsh
    except (ImportError, OSError):
        raise SystemExit(3)
    spec, cfg, diameter, _ = decode(sys.stdin.buffer.read(MAX_INPUT+1))
    test = assess(spec, cfg)
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        xyz, ids = linear_mesh(gmsh, test, test.select(diameter), int(sys.argv[2]))
        with Path("tet.npz").open("xb") as out:
            np.savez(out, xyz=xyz, cells=ids)
    finally:
        gmsh.finalize()
