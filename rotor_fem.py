"""可加密的梁有限元仿真。以 mm、N、MPa 组装刚度，两个方向共用径向支承刚度。"""
from dataclasses import dataclass
from math import hypot, sqrt

from shaft import _within
from shaft_elements import PI, q, _matrices, _constrained, _mul, matching


@dataclass(frozen=True)
class Boundary:
    divisions: int = 4
    left: float | None = None
    right: float | None = None

    def __post_init__(self):
        if type(self.divisions) is not int or self.divisions not in (1, 2, 4, 8):
            raise ValueError("梁网格每段仅支持 1、2、4、8 个单元。")
        for k in (self.left, self.right):
            if k is not None:
                _within(k, .001, 1e12, "支承径向刚度 N/mm")

    @property
    def stiffness(self):
        return self.left, self.right


def hub_moves(spec, result, boundary):
    """静定两支点梁的刚体平移及转动修正，用于候选初筛及有限元独立对照。"""
    ends = tuple(tuple(-v / q(k) if k else 0 for v in reaction)
                 for k, reaction in zip(boundary.stiffness, result.reactions, strict=True))
    return tuple(tuple(m[j] + ends[0][j] + (ends[1][j] - ends[0][j]) * q(x) / q(spec.span)
                       for j in (0, 1)) for x, m in zip((spec.x1, spec.x2), result.moves, strict=True))


@dataclass(frozen=True)
class Node:
    x: float
    y: float
    z: float
    slope_y: float
    slope_z: float
    twist_deg: float

    @property
    def displacement(self):
        return hypot(self.y, self.z)


@dataclass(frozen=True)
class Element:
    diameter: float
    stress_left: float
    stress_right: float
    energy: float


@dataclass(frozen=True)
class Field:
    number: int
    nodes: tuple[Node, ...]
    elements: tuple[Element, ...]
    reactions: tuple
    support_energy: float
    external_half_work: float

    @property
    def strain_energy(self):
        return sum(e.energy for e in self.elements)

    @property
    def peak(self):
        return max(self.nodes, key=lambda n: n.displacement)

    @property
    def stress(self):
        return max(max(e.stress_left, e.stress_right) for e in self.elements)


def _energy(elements, u):
    for ids, stiffness in elements:
        dof = [u[j] for j in ids]
        yield sum(a*b for a, b in zip(dof, _mul(stiffness, dof), strict=True)) / 2


def simulate(spec, option, result, boundary):
    """两平面弯曲 + 圣维南扭转。外伸无载轴颈不参与跨内变形计算。"""
    if option.diameter not in spec.diameters or result not in option.results:
        raise ValueError("请从当前候选中选择轴径与工况。")
    n = boundary.divisions
    end, length = q(spec.seat) / 2, q(spec.span)
    knots = (0, end, q(spec.x1), q(spec.x2), length-end, length)
    points = [x + (y-x)*i/n for x, y in zip(knots, knots[1:]) for i in range(n)] + [length]
    radii = [q(d) / 2 for d in (spec.journal, option.diameter, option.diameter,
                                option.diameter, spec.journal) for _ in range(n)]
    a, b = 2*n, 3*n
    bend, twist = _matrices(points, radii, q(spec.e_mpa), spec.shear)
    count = len(points)
    restrained = set()
    springs = []
    for i, k in zip((0, 2*(count-1)), boundary.stiffness, strict=True):
        if k is None:
            restrained.add(i)
        else:
            springs.append(((i,), ((q(k),),)))
    loads = spec.actions(spec.combos[result.number-1])

    def plane(u, v):
        f = [0]*(count*2)
        f[a*2], f[b*2] = u, v
        disp, residual, forces = _constrained(bend+springs, f, restrained)
        reaction = tuple(residual[j] if k is None else -q(k)*disp[j]
                         for j, k in zip((0, 2*(count-1)), boundary.stiffness, strict=True))
        return disp, reaction, forces

    y, ry, fy = plane(loads[0], loads[2])
    z, rz, fz = plane(loads[1], loads[3])
    torque = [0]*count
    torque[a], torque[b] = loads[4], -loads[4]
    phi, residual, ft = _constrained(twist, torque, {0})
    reactions = tuple(zip(ry, rz))
    expected = hub_moves(spec, result, boundary)
    if (any(residual) or result.reactions != reactions or
            any(not matching(v[2*i], want[j]) for i, want in zip((a, b), expected)
                for j, v in enumerate((y, z))) or
            not matching((phi[a]-phi[b])*180/PI, result.twist)):
        raise ArithmeticError("有限元反力、轮毂位移或扭角复核不一致。")
    energy = list(map(sum, zip(_energy(bend, y), _energy(bend, z), _energy(twist, phi), strict=True)))
    spring_energy = sum(_energy(springs, y)) + sum(_energy(springs, z))
    work = (loads[0]*y[2*a] + loads[1]*z[2*a] + loads[2]*y[2*b] +
            loads[3]*z[2*b] + loads[4]*(phi[a]-phi[b]))/2
    if work != sum(energy)+spring_energy:
        raise ArithmeticError("有限元能量复核不一致。")

    def stress(i, j):
        r = radii[i]
        return sqrt((fy[i][2*j+1]**2 + fz[i][2*j+1]**2) * (4/(PI*r**3))**2
                    + 3*(2*ft[i][j]/(PI*r**3))**2)

    nodes = tuple(Node(float(x), float(y[2*i]), float(z[2*i]), float(y[2*i+1]),
                       float(z[2*i+1]), float(phi[i]*180/PI)) for i, x in enumerate(points))
    elements = tuple(Element(float(2*r), stress(i, 0), stress(i, 1), float(energy[i]))
                     for i, r in enumerate(radii))
    field = Field(result.number, nodes, elements, reactions, float(spring_energy), float(work))
    if not matching(field.stress, sqrt(result.equivalent2)):
        raise ArithmeticError("有限元名义应力复核不一致。")
    return field


def beam_vtk(field):
    """VTK 线单元。坐标与平移均为 mm，应力为端点较大值。"""
    n = len(field.nodes)
    lines = ["# vtk DataFile Version 3.0", "Shaft beam, mm N MPa", "ASCII", "DATASET UNSTRUCTURED_GRID",
             f"POINTS {n} double", *(f"{p.x:.14g} 0 0" for p in field.nodes),
             f"CELLS {n-1} {3*(n-1)}", *(f"2 {i} {i+1}" for i in range(n-1)),
             f"CELL_TYPES {n-1}", *(["3"]*(n-1)), f"POINT_DATA {n}", "VECTORS displacement_mm double",
             *(f"0 {p.y:.14g} {p.z:.14g}" for p in field.nodes),
             "SCALARS twist_deg double", "LOOKUP_TABLE default", *(f"{p.twist_deg:.14g}" for p in field.nodes),
             f"CELL_DATA {n-1}", "SCALARS end_vm_MPa double", "LOOKUP_TABLE default",
             *(f"{max(e.stress_left,e.stress_right):.14g}" for e in field.elements)]
    return ("\n".join(lines)+"\n").encode("ascii")
