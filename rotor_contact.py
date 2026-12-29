"""装配降阶模型。长、力、时间分别用 mm、N、s，配合量与沉降输入使用 μm。"""
from dataclasses import dataclass
from math import acos, atan2, cos, degrees, hypot, isclose, pi, sin

from rotor import parts
from shaft import _within


@dataclass(frozen=True)
class Setup:
    fit_um: float = 16
    radial: float = 2200
    friction: float = .12
    preload: float = 3000
    separate_a: float = 1800
    separate_b: float = 1000
    bolt: float = 220000
    face: float = 20000
    settlement_um: float = 3
    mass1: float = .6
    mass2: float = .9
    unbalance1: float = 15
    unbalance2: float = 10
    phase: float = 120
    damping: float = .025
    stop_rpm: float = 60000

    def __post_init__(self):
        for key, lower, upper, name in LIMITS:
            _within(getattr(self, key), lower, upper, name)
        if not (self.unbalance1 or self.unbalance2):
            raise ValueError("两处不平衡量至少一处应大于零。")


LIMITS = (
    ("fit_um", -200, 200, "直径过盈量 μm（负数为间隙）"),
    ("radial", 1, 1e6, "径向接触刚度密度 N/mm³"),
    ("friction", 0, 1, "摩擦系数"),
    ("preload", 0, 1e7, "每端初装预紧力 N"),
    ("separate_a", 0, 1e7, "A 端分离载荷 N"),
    ("separate_b", 0, 1e7, "B 端分离载荷 N"),
    ("bolt", 1, 1e9, "紧固件轴向刚度 N/mm"),
    ("face", 1, 1e8, "单个端面刚度密度 N/mm³"),
    ("settlement_um", 0, 1000, "每端总沉降 μm"),
    ("mass1", 0, 10000, "轮毂 1 附加质量 kg"),
    ("mass2", 0, 10000, "轮毂 2 附加质量 kg"),
    ("unbalance1", 0, 1e6, "轮毂 1 不平衡量 g·mm"),
    ("unbalance2", 0, 1e6, "轮毂 2 不平衡量 g·mm"),
    ("phase", -360, 360, "轮毂 2 相对相位 °"),
    ("damping", .0001, .5, "模态阻尼比"),
    ("stop_rpm", 10, 1e6, "扫频终点 r/min"),
)
NOTE = ("仅供教学。圆柱接触忽略键槽和端部效应。两端各假定一个轴向紧固件，"
        "预紧力是夹紧轴承内圈的装配力，不是滚动体内部预载。"
        "振动为静态接触点附近的横向线性响应，不计陀螺、齿轮啮合与冲击。")


@dataclass(frozen=True)
class Interface:
    load: float
    angle: float
    offset: float
    half_arc: float
    p_max: float
    p_min: float
    normal: float
    friction_nm: float
    torque_nm: float
    parallel: float
    transverse: float

    @property
    def arc(self):
        return degrees(2*self.half_arc)

    @property
    def state(self):
        if not self.load and not self.p_max:
            return "游离" if self.half_arc == 0 else "零压接触"
        if self.half_arc == 0:
            return "游离"
        return "整周" if self.half_arc == pi else "局部"

    def pressure(self, theta, cfg):
        """θ 为轴表面外法向从 +Y 向 +Z 的弧度。受压侧在轮毂位移反方向。"""
        return cfg.radial*max(0., cfg.fit_um/2000-self.offset*cos(theta-self.angle))


def interface(diameter, width, fy, fz, torque, cfg):
    """压力只压不拉。对受压圆弧解析积分，再以二分法解中心相对位移。"""
    radius = diameter/2
    scale = cfg.radial*radius*width
    delta = cfg.fit_um/2000
    load = hypot(fy, fz)
    angle = atan2(fz, fy)
    if not load and delta <= 0:
        arc, u = (pi/2 if delta == 0 else 0), 0.
    elif load <= pi*scale*delta:
        arc, u = pi, load/(pi*scale)
    elif not delta:
        arc, u = pi/2, 2*load/(pi*scale)
    else:
        # 对负过盈，半周积分给出 F/(kRL) ≥ πu/2 − 2|δ|。
        lo, hi = abs(delta), 2*(load/scale+2*abs(delta))/pi
        for _ in range(72):
            u = (lo+hi)/2
            arc = acos(max(-1., min(1., -delta/u)))
            if scale*u*(arc-sin(arc)*cos(arc)) < load:
                lo = u
            else:
                hi = u
    sc = sin(arc)*cos(arc)
    parallel = scale*(arc+sc)
    transverse = scale*(arc-sc)
    normal = 2*scale*(delta*arc+u*sin(arc))
    if not isclose(transverse*u, load, rel_tol=1e-8, abs_tol=1e-7):
        raise ArithmeticError("接触压力积分与轮毂载荷不一致，请核对配合和单位。")
    return Interface(load, angle, u, arc, cfg.radial*max(0., delta+u),
                     cfg.radial*max(0., delta-u), normal, cfg.friction*radius*normal/1000,
                     abs(float(torque))/1000, parallel, transverse)


@dataclass(frozen=True)
class Clamp:
    side: str
    faces: int
    area: float
    stiffness: float
    retained: float
    pull: float
    bolt_force: float
    compression: float
    threshold: float
    gap: float

    @property
    def pressure(self):
        return self.compression/self.area

    @property
    def state(self):
        if self.compression > 0:
            return "夹紧"
        return "已分离" if self.gap > 0 else "零压紧力"


def clamp(s, row, side, pull, cfg):
    """串联内圈、可选隔圈和接触端面。紧固件与被夹件变形协调，开缝后只剩紧固件。"""
    b = side.chosen.bearing
    spacer = (s.seat-b.width)/2
    od = b.shoulder_min if spacer else row.diameter
    area = pi*(od**2-s.journal**2)/4
    faces = 3 if spacer else 2
    member = area/((b.width+spacer)/s.e_mpa + faces/cfg.face)
    compliance = 1/cfg.bolt + 1/member
    closure = cfg.preload*compliance-cfg.settlement_um/1000
    retained = max(0., closure/compliance)
    threshold = max(0., cfg.bolt*closure)
    compression = max(0., (threshold-pull)/(cfg.bolt*compliance))
    gap = max(0., (pull-cfg.bolt*closure)/cfg.bolt)
    return Clamp(side.side, faces, area, member, retained, pull, pull+compression,
                 compression, threshold, gap)


def contacts(study, row, case, cfg):
    parts(study, row)
    s = study.plan.spec
    if type(case) is not int or not 1 <= case <= len(s.combos):
        raise ValueError("请选择已有载荷组合。")
    a, b, c, d, torque = row.option.results[case-1].actions
    fits = tuple(interface(row.diameter, s.hub_width, y, z, torque, cfg) for y,z in ((a,b), (c,d)))
    ends = tuple(clamp(s, row, side, pull, cfg) for side, pull in
                 zip(row.supports, (cfg.separate_a, cfg.separate_b), strict=True))
    return fits, ends
