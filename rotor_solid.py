"""可选三维线弹性求解。扫掠六面体，截面分布耦合，未开槽轴毛坯。N、mm、MPa。"""
from dataclasses import dataclass
from math import ceil, pi, sqrt
from io import StringIO

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu

SOLID_NOTE = ("三维线弹性独立对照。未开槽轴毛坯，载荷和支承耦合到截面平均运动，"
              "不模拟轴承接触、键槽、圆角与预紧。直角轴肩附近的峰值依赖网格。"
              "单元中心应力仅供查看，不替代名义应力筛选。")
LEVELS = (2, 4, 6)
NATURAL = np.array([(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
                    (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)], dtype=float)
FACES = ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))


@dataclass
class Mesh:
    xyz: np.ndarray
    cells: np.ndarray
    planes: tuple
    spans: tuple
    level: int

    def triangles(self):
        for i, (a, b, c, d) in self.surface():
            yield i, (a, b, c)
            yield i, (a, c, d)

    def surface(self):
        """提取只出现一次的外表面，保留单元编号用于绘制应力。"""
        skin = {}
        for i, cell in enumerate(self.cells.tolist()):
            for face in FACES:
                row = tuple(cell[j] for j in face)
                key = tuple(sorted(row))
                if key in skin:
                    del skin[key]
                else:
                    skin[key] = (i, row)
        return tuple(skin.values())


def _section(d, D, n, *, fractions=None):
    # 中央正方形和圆环共用边界节点。轴肩的两侧复用整个小端网格。
    if D/d > 4 or D/d < 1.005:
        raise ValueError("三维网格要求轴身与轴颈直径比在 1.005 至 4 之间。")
    axis = np.linspace(-.225*d, .225*d, n+1)
    points = [(y, z) for z in axis for y in axis]
    quads = []
    for j in range(n):
        for i in range(n):
            k = j*(n+1)+i
            quads.append((k, k+1, k+n+2, k+n+1))
    last = n*(n+2)
    ring = ([i for i in range(n)] + [n+i*(n+1) for i in range(n)] +
            [last-i for i in range(n)] + [(n-i)*(n+1) for i in range(n)])
    angle = np.arange(4*n)*pi/(2*n)-3*pi/4
    unit = np.column_stack((np.cos(angle), np.sin(angle)))
    inner = np.array(points)[ring]
    if fractions is None:
        size = ceil(n*(D/d-1)/2)
        fractions = (np.arange(n//2+1)/(n//2),np.arange(size+1)/size)
    for a,b,layers in ((inner,unit*d/2,fractions[0]),(unit*d/2,unit*D/2,fractions[1])):
        for fraction in layers[1:]:
            outer = list(range(len(points), len(points)+len(ring)))
            points.extend(a+(b-a)*fraction)
            for i in range(len(ring)):
                k = (i+1) % len(ring)
                quads.append((ring[i], outer[i], outer[k], ring[k]))
            ring = outer
        if a is inner:
            journal = len(points), len(quads)
    return np.asarray(points), np.asarray(quads, dtype=np.int32), journal


def mesh(spec, diameter, level):
    if type(level) is not int or level not in LEVELS or diameter not in spec.diameters:
        raise ValueError("请选择当前候选直径和可用三维网格等级。")
    if spec.poisson >= .46:
        raise ValueError("当前实体单元不适用于近不可压缩材料，请核对泊松比。")
    d, edge, length = spec.journal, spec.seat/2, spec.span
    section, quads, (small, core) = _section(d, diameter, level)
    knots = (-edge, 0, edge, spec.x1, spec.x2, length-edge, length, length+edge)
    counts = [ceil((v-u)*level/d) for u, v in zip(knots, knots[1:])]
    if not min(counts) or min(b-a for a, b in zip(knots, knots[1:])) < d/200:
        raise ValueError("相邻分段过短，无法可靠生成三维网格。")
    nodes = len(section)  # 左端小截面加上左轴肩处才出现的外环
    cells = 0
    for i, count in enumerate(counts):
        nodes += count*(len(section) if 2 <= i <= 4 else small)
        cells += count*(len(quads) if 2 <= i <= 4 else core)
    if nodes > 19000 or cells > 16500:
        raise ValueError("三维网格超过本机模式的 19,000 节点或 16,500 单元上限，请降低网格等级。")
    points, elements, planes, spans = [], [], [], []
    offset = 0
    prev = None
    for i, count in enumerate(counts):
        face = quads if 2 <= i <= 4 else quads[:core]
        begin = len(elements)
        for j in range(0 if i == 0 else 1, count+1):
            x = knots[i]+(knots[i+1]-knots[i])*j/count
            full = 2 <= i <= 4 or (i == 1 and j == count)
            yz = section if full else section[:small]
            cur = np.arange(offset, offset+len(yz), dtype=np.int32)
            offset += len(cur)
            points.append(np.column_stack((np.full(len(yz), x), yz)))
            if prev is not None:
                elements.append(np.column_stack((prev[face], cur[face])))
            prev = cur
        planes.append(cur)
        spans.append((begin, count, len(face)))
    xyz = np.vstack(points)
    connectivity = np.vstack(elements)
    if len(xyz) != nodes or len(connectivity) != cells:
        raise ArithmeticError("轴向网格计数错误。")
    return Mesh(xyz, connectivity, tuple(planes[i] for i in (0, 2, 3, 5)), tuple(spans), level)


def elasticity(E, nu):
    g = E/(2*(1+nu))
    matrix = np.diag([2*g]*3+[g]*3)
    matrix[:3, :3] += 2*g*nu/(1-2*nu)
    return matrix


def strain_matrix(points, natural):
    """八节点三线性位移，工程剪应变顺序 xy、yz、zx。"""
    vals = (1+NATURAL*natural)
    dn = NATURAL * vals[:, [1, 2, 0]] * vals[:, [2, 0, 1]] / 8
    jacobian = points.transpose(0, 2, 1) @ dn
    det = np.linalg.det(jacobian)
    if not np.all(np.isfinite(det)) or np.any(det <= 0):
        raise ArithmeticError("出现无效或反向六面体单元。")
    grad = dn @ np.linalg.inv(jacobian)
    return strain_from_grad(grad), det


def strain_from_grad(grad):
    B = np.zeros((len(grad), 6, 3*grad.shape[1]))
    for i in range(3):
        j = (i+1) % 3
        B[:, i, i::3] = grad[:, :, i]
        B[:, 3+i, i::3] = grad[:, :, j]
        B[:, 3+i, j::3] = grad[:, :, i]
    return B


def element_stiffness(points, material):
    k = np.zeros((len(points), 24, 24))
    volume = np.zeros(len(points))
    for loc in NATURAL/sqrt(3):
        B, det = strain_matrix(points, loc)
        k += ((B.transpose(0, 2, 1) @ material) @ B)*det[:, None, None]
        volume += det
    return k, volume


def assemble(grid, material):
    # 同一轴向段的横截面与层厚恒定，等刚度单元复用高斯积分。
    nd = 3*len(grid.xyz)
    stiffness = sparse.csr_matrix((nd, nd))
    volume = 0.
    index = 0
    for _, count, width in grid.spans:
        cells = grid.cells[index:index+width*count]
        local = grid.xyz[cells[:width]]
        k, v = element_stiffness(local, material)
        volume += v.sum()*count
        for start in range(0, count, 12):
            chunk = cells[start*width:(start+12)*width]
            dofs = (chunk[:, :, None]*3+np.arange(3, dtype=np.int32)).reshape(-1, 24)
            rows = np.repeat(dofs, 24, axis=1).ravel()
            cols = np.tile(dofs, (1, 24)).ravel()
            values = np.tile(k.ravel(), len(chunk)//width)
            stiffness += sparse.coo_matrix((values, (rows, cols)), shape=(nd, nd)).tocsr()
        index += len(cells)
    return stiffness, float(volume)


def coupling(grid, ids):
    """截面平均平动和绕轴的最小二乘转角。转置映射保留外力合量及力矩。"""
    yz = grid.xyz[ids, 1:]
    center = yz.mean(axis=0)
    yz = yz - center
    target = np.zeros((4, 3*len(grid.xyz)))
    for j in range(3):
        target[j, ids*3+j] = 1/len(ids)
    polar = (yz*yz).sum()
    target[3, ids*3+1] = -yz[:, 1]/polar
    target[3, ids*3+2] = yz[:, 0]/polar
    # 非均匀网格和有槽截面的节点形心可能偏心，将最小二乘平动移回轴线。
    if np.any(np.abs(center) > 1e-12):
        target[1] += center[1]*target[3]
        target[2] -= center[0]*target[3]
    return target


def equivalent(stress):
    x, y, z, xy, yz, zx = stress.T
    return np.sqrt(.5*((x-y)**2+(y-z)**2+(z-x)**2)+3*(xy**2+yz**2+zx**2))


@dataclass
class Solid:
    grid: Mesh
    disp: np.ndarray
    vm: np.ndarray
    volume: float
    energy: float
    reactions: np.ndarray
    hubs: np.ndarray
    twist: float
    residual: float

    @property
    def motion(self):
        return float(np.linalg.norm(self.hubs, axis=1).max())

    def vtk(self):
        text = StringIO()
        n, m = len(self.grid.xyz), len(self.grid.cells)
        text.write(f"# vtk DataFile Version 3.0\nShaft solid mm N MPa\nASCII\nDATASET UNSTRUCTURED_GRID\nPOINTS {n} double\n")
        np.savetxt(text, self.grid.xyz, "%.12g")
        count = self.grid.cells.shape[1]
        kind = {8:12, 10:24}[count]
        text.write(f"CELLS {m} {(count+1)*m}\n")
        np.savetxt(text, self.grid.cells, str(count)+" "+" ".join(["%d"]*count))
        text.write(f"CELL_TYPES {m}\n"+f"{kind}\n"*m)
        text.write(f"POINT_DATA {n}\nVECTORS displacement_mm double\n")
        np.savetxt(text, self.disp, "%.12g")
        text.write(f"CELL_DATA {m}\nSCALARS center_vm_MPa double\nLOOKUP_TABLE default\n")
        np.savetxt(text, self.vm, "%.12g")
        return text.getvalue().encode("ascii")


def simulate_solid(spec, option, result, boundary, level=4):
    return simulate_cases(spec, option, boundary, level, (result,))[0]


def simulate_cases(spec, option, boundary, level=4, results=None):
    """同轴径的各组合共用刚度矩阵与稀疏分解，逐组独立复核反力、位移与外力功。"""
    rows = option.results if results is None else tuple(results)
    if not rows or any(r not in option.results or not 1 <= r.number <= len(spec.combos) or
                       r.actions != spec.actions(spec.combos[r.number-1]) for r in rows):
        raise ValueError("请使用同一方案对应的载荷组合。")
    grid = mesh(spec, option.diameter, level)
    mat = elasticity(spec.e_mpa, spec.poisson)
    K, volume = assemble(grid, mat)
    return solve_grid(spec, rows, boundary, grid, mat, K, volume,
                      lambda points: strain_matrix(points, np.zeros(3))[0])


def solve_grid(spec, rows, boundary, grid, mat, K, volume, center_strain):
    """共用支承条件。以截面拟合的轴线平移与扭转作为力、力矩的功共轭量。"""
    left, h1, h2, right = [coupling(grid, ids) for ids in grid.planes]
    # 4 个径向支承自由度。另以左端平均轴向位移和平均扭角为零消除刚体运动。
    A = np.vstack((left[1:3], right[1:3], left[0], spec.journal*left[3]))
    scale = spec.e_mpa*spec.journal
    C = np.array([1/k if k else 0 for k in boundary.stiffness for _ in range(2)]+[0, 0], dtype=float)
    B = sparse.csr_matrix(A*scale)
    system = sparse.bmat([[K, B.T], [B, -sparse.diags(C*scale**2)]], format="csc")
    try:
        lu = splu(system, permc_spec="MMD_AT_PLUS_A")
    except RuntimeError as exc:
        raise ArithmeticError("三维刚度矩阵无法分解。请复核几何与支承刚度。") from exc

    def solve(result):
        fy, fz, gy, gz, t = map(float, result.actions)
        f = h1.T @ [0, fy, fz, t] + h2.T @ [0, gy, gz, -t]
        rhs = np.concatenate((f, np.zeros(len(C))))
        solution = lu.solve(rhs)
        u, force = solution[:-6], solution[-6:]*scale
        resid = float(np.linalg.norm(system@solution-rhs)/np.linalg.norm(f))
        if not np.isfinite(solution).all() or not np.isfinite(resid) or resid > 1e-6:
            raise ArithmeticError("三维求解残差过大，请核对几何比例、支承刚度和单位。")
        expected = np.array(result.reactions, dtype=float)
        reactions = -force[:4].reshape(2, 2)
        tol = max(1., np.max(np.abs(f)))*1e-6
        if not np.allclose(reactions, expected, atol=tol, rtol=1e-6) or max(abs(force[-2:])) > tol:
            raise ArithmeticError("三维支承反力或刚体约束复核不一致。")
        energy = float(u @ (K @ u))/2
        if energy <= 0 or not np.isclose(2*energy + C @ (force**2), u @ f, rtol=1e-6, atol=1e-10):
            raise ArithmeticError("三维单元应变能与外力功不一致。")
        disp = u.reshape(-1, 3)
        vm = []
        for start in range(0, len(grid.cells), 1024):
            cells = grid.cells[start:start+1024]
            strain = center_strain(grid.xyz[cells])
            stress = (mat @ (strain @ disp[cells].reshape(len(cells), -1, 1)))[:, :, 0]
            if not np.isfinite(stress).all():
                raise ArithmeticError("请核对输入，单元应力不是有限值。")
            vm.append(equivalent(stress))
        p, q = h1 @ u, h2 @ u
        return Solid(grid, disp, np.concatenate(vm), volume, energy, reactions, np.array([p[1:3], q[1:3]]),
                     float((p[3]-q[3])*180/pi), resid)

    return tuple(solve(result) for result in rows)
