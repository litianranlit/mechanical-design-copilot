"""双支承实心阶梯轴的静力初筛。X 沿轴线，左轴承中心为原点，Z 向上。"""
from dataclasses import dataclass
from fractions import Fraction
from math import isfinite, sqrt, radians, tan

from advisor import exact
from portfolio import PI

LIMITS = ("轮毂位移超限", "相对扭角超限", "弯扭安全系数不足", "轴承径向反力超限", "质量超限",
          "平键剪切超限","平键挤压超限")
KEY_NOTE = ("两轮毂各用一根相同的平头平键，每根独立传递全部扭矩。按键高一半均匀承压。"
            "许用值由用户提供，须已包含设计余量。未计配合、端部载荷集中和开槽削弱。"
            "轴实体与质量均按未开槽毛坯，平键另行导出。")
NOTE = ("静力教学初筛。支承简化为两处无弯矩的理想支点，轮毂载荷集中在中心平面。"
        "只检查两轮毂中心的合位移、相对扭角、外缘名义弯扭应力和可选限制。"
        "未计轴重、轴向力、横向剪切、应力集中、配合与键槽、疲劳、振动、临界转速、轴承寿命。"
        "不能据此判断零件可制造或可安全运行。")
LIGHT, STIFF, STRONG = "质量优先", "轮毂位移最小", "名义安全系数最大"
GOALS = (LIGHT, STIFF, STRONG)
MATE_SIDES = ("+Y","-Y","+Z","-Z")
GEAR_NOTE = ("两只外啮合直齿圆柱齿轮安装在同一中间轴上，每只与另一根轴上的齿轮啮合。"
             "方向从本轴指向对应的配对轮中心。忽略摩擦和损耗，轮 1 和轮 2 上的转矩分别为 +T 和 −T。"
             "仅换算静态载荷，不验证齿面、齿根、啮合几何或干涉，不生成轮齿。")


def _within(value, low, high, title):
    if type(value) not in (float, int) or not low <= value <= high or not isfinite(value):
        raise ValueError(f"{title}须在 {low} 到 {high} 之间。")
    if abs(value) > 0 and abs(value) < 1e-9:
        raise ValueError(f"{title}过小，请核对单位。")


@dataclass(frozen=True)
class Factors:
    first: float = 1
    second: float = 1
    torque: float = 1

    def __post_init__(self):
        for v in (self.first, self.second, self.torque):
            _within(v, -20, 20, "组合系数")
        if not any((self.first, self.second, self.torque)):
            raise ValueError("组合系数不能全为零。")


@dataclass(frozen=True)
class Drive:
    power_kw: float
    rpm: float

    def __post_init__(self):
        _within(self.power_kw,.000001,1e6,"轴上机械功率（kW）")
        _within(self.rpm,.000001,1e7,"转速（r/min）")
        if self.torque_nm>10**8:
            raise ValueError("由功率与转速得到的扭矩超出范围，请核对单位。")

    @property
    def torque_nm(self):
        return 30000*exact(self.power_kw)/(PI*exact(self.rpm))


@dataclass(frozen=True)
class SpurGears:
    pitch1: float
    pitch2: float
    pressure_deg: float
    side1: str
    side2: str

    def __post_init__(self):
        for diameter in (self.pitch1,self.pitch2):
            _within(diameter,.01,1e5,"直齿轮工作节圆直径（mm）")
        _within(self.pressure_deg,1,45,"工作压力角（°）")
        if self.side1 not in MATE_SIDES or self.side2 not in MATE_SIDES:
            raise ValueError("请选择两处配对轮中心相对本轴的方向。")

    @property
    def slope(self):
        # 统一取 15 位有效数字，抑制平台间三角函数末位的差异。
        return Fraction(format(tan(radians(self.pressure_deg)),".15g"))

    def components(self,torque_nmm):
        """力沿离开配对轮的径向与绕 +X 的切向分解。扭矩反向时只有切向反向。"""
        T = exact(torque_nmm)
        slope = self.slope
        for d,side,moment in ((self.pitch1,self.side1,T),(self.pitch2,self.side2,-T)):
            uy,uz = {"+Y":(1,0),"-Y":(-1,0),"+Z":(0,1),"-Z":(0,-1)}[side]
            ft = 2*moment/exact(d)
            fr = abs(ft)*slope
            yield ft,fr,-uy*fr-uz*ft,-uz*fr+uy*ft


@dataclass(frozen=True)
class KeyResult:
    force: Fraction
    shear: Fraction
    pressure: Fraction
    length_needed: Fraction


@dataclass(frozen=True)
class ParallelKey:
    width: float
    height: float
    length: float
    shear_limit: float
    pressure_limit: float

    def __post_init__(self):
        for value in (self.width,self.height,self.length):
            _within(value,.01,1e5,"平键尺寸（mm）")
        for value in (self.shear_limit,self.pressure_limit):
            _within(value,1e-6,1e6,"平键许用应力（MPa）")

    def check(self,diameter,torque_nmm):
        force = 2*abs(exact(torque_nmm))/exact(diameter)
        width,height,length = map(exact,(self.width,self.height,self.length))
        needed = max(force/(width*exact(self.shear_limit)),2*force/(height*exact(self.pressure_limit)))
        return KeyResult(force,force/(width*length),2*force/(height*length),needed)


@dataclass(frozen=True)
class Spec:
    # 两个轴颈等径等长，轴承中心位于各自轴颈中点。
    span: float = 300
    journal: float = 20
    seat: float = 18
    diameters: tuple[float, ...] = (22, 24, 25, 28, 30, 32, 35, 38, 40)
    x1: float = 80
    x2: float = 220
    hub_width: float = 32
    fy1: float | None = 300
    fz1: float | None = -850
    fy2: float | None = -400
    fz2: float | None = -500
    torque_nm: float | None = 65
    e_mpa: float = 200000
    poisson: float = .3
    density: float = 7850
    yield_mpa: float = 200
    required: float = 2
    displacement: float = .15
    twist_deg: float = .25
    bearing_cap: float | None = None
    mass_cap: float | None = None
    combos: tuple[Factors, ...] = (Factors(), Factors(1.5,1.2,1.8), Factors(.4,1.6,-1))
    goal: str = LIGHT
    drive: Drive | None = None
    key: ParallelKey | None = None
    gears: SpurGears | None = None

    def __post_init__(self):
        for v in (self.span,self.journal,self.seat,self.x1,self.x2,self.hub_width):
            _within(v, .01, 1e5, "轴与安装尺寸（mm）")
        if type(self.diameters) is not tuple or not 1 <= len(self.diameters) <= 60:
            raise ValueError("请指定 1 至 60 个轴身直径。")
        for d in self.diameters:
            _within(d,.01,1e5,"轴身直径（mm）")
            if exact(d)-exact(self.journal) < exact(.001):
                raise ValueError("轴身直径必须大于轴颈直径，最小差值 0.001 mm。")
        if len(set(self.diameters)) != len(self.diameters):
            raise ValueError("轴身直径不能重复。")
        s, seat, w, a, b = map(exact,(self.span,self.seat,self.hub_width,self.x1,self.x2))
        if b-a < w:
            raise ValueError("轮毂 1 应在轮毂 2 左侧，两个轮毂不能重叠。")
        if min(a,s-b)*2 < seat+w:
            raise ValueError("轮毂超出轴身，侵入轴肩或轴颈。位置从左轴承中心量起。")
        if self.drive is None:
            _within(self.torque_nm,-1e8,1e8,"扭矩（N·m）")
        elif not isinstance(self.drive,Drive) or self.torque_nm is not None:
            raise ValueError("请只选直接输入扭矩或功率与转速换算中的一种。")
        if self.key is not None:
            if not isinstance(self.key,ParallelKey):
                raise ValueError("平键参数有误。")
            if self.key.length>self.hub_width:
                raise ValueError("平键有效长度不能超过轮毂宽度。")
            if max(self.key.width,self.key.height)>=min(self.diameters):
                raise ValueError("平键宽和高都应小于最小候选轴身直径。")
        manual=(self.fy1,self.fz1,self.fy2,self.fz2)
        if self.gears is None:
            for x in manual:
                _within(x,-1e8,1e8,"力（N）或扭矩（N·m）")
        else:
            if not isinstance(self.gears,SpurGears) or any(x is not None for x in manual):
                raise ValueError("直齿轮换算与手填轮毂力不能同时使用。")
            if max(self.diameters)>=min(self.gears.pitch1,self.gears.pitch2):
                raise ValueError("所有候选轴径必须小于两只齿轮的工作节圆直径。")
            if not self.base_torque:
                raise ValueError("齿轮传动的基础扭矩不能为零。")
        for name,value in (("弹性模量",self.e_mpa),("密度",self.density),("屈服强度",self.yield_mpa),
                           ("轮毂位移上限",self.displacement),("相对扭角上限",self.twist_deg)):
            _within(value,1e-9,1e9,name)
        _within(self.poisson,0,.49999,"泊松比")
        _within(self.required,1,1e5,"要求的安全系数")
        for name,v in (("单个轴承径向反力上限",self.bearing_cap),("质量上限",self.mass_cap)):
            if v is not None:
                _within(v,1e-9,1e12,name)
        if type(self.combos) is not tuple or not 1 <= len(self.combos) <= 8:
            raise ValueError("请设置 1 至 8 组载荷组合。")
        for i, item in enumerate(self.combos,1):
            if not isinstance(item,Factors) or not any(self.actions(item)):
                raise ValueError(f"请核对组合 {i}，实际载荷不能全为零。")
        if len(set(self.combos)) != len(self.combos):
            raise ValueError("载荷组合系数不能重复。")
        if self.goal not in GOALS:
            raise ValueError("未知的传动轴排序目标。")

    def actions(self, combo):
        k,h,t = map(exact,(combo.first,combo.second,combo.torque))
        if self.gears:
            if k or h:
                raise ValueError("直齿轮模式只允许设置扭矩倍率，不能独立指定轮毂力系数。")
            T = t*self.base_torque*1000
            (_,_,y,z),(_,_,u,v) = self.gears.components(T)
            return y,z,u,v,T
        return (k*exact(self.fy1),k*exact(self.fz1),h*exact(self.fy2),h*exact(self.fz2),
                t*self.base_torque*1000)

    @property
    def base_torque(self):
        return self.drive.torque_nm if self.drive else exact(self.torque_nm)

    @property
    def length(self):
        return exact(self.span) + exact(self.seat)

    @property
    def shear(self):
        return exact(self.e_mpa)/(2*(1+exact(self.poisson)))


@dataclass(frozen=True)
class Station:
    label: str
    x: Fraction
    diameter: Fraction
    bending: tuple[Fraction,Fraction]
    torque: Fraction

    @property
    def sigma2(self):
        return squared(self.bending)*(32/(PI*self.diameter**3))**2

    @property
    def tau(self):
        return abs(self.torque)*16/(PI*self.diameter**3)

    @property
    def equivalent2(self):
        return self.sigma2 + 3*self.tau**2


def squared(vector):
    return sum(x*x for x in vector)


@dataclass(frozen=True)
class Result:
    number: int
    actions: tuple
    reactions: tuple
    stations: tuple[Station,...]
    moves: tuple
    twist: Fraction
    equivalent2: Fraction
    factor2: Fraction
    failures: tuple[str,...]
    key: KeyResult | None = None

    @property
    def critical(self):
        return max(self.stations,key=lambda s:s.equivalent2)

    @property
    def move2(self):
        return max(map(squared,self.moves))

    @property
    def reaction2(self):
        return max(map(squared,self.reactions))


@dataclass(frozen=True)
class Option:
    diameter: float
    mass: Fraction
    results: tuple[Result,...]
    failures: tuple[str,...]

    @property
    def strength(self):
        return min(self.results,key=lambda r:r.factor2)

    @property
    def factor(self):
        return sqrt(self.strength.factor2)

    @property
    def motion(self):
        return max(self.results,key=lambda r:r.move2)

    @property
    def rotation(self):
        return max(self.results,key=lambda r:abs(r.twist))


@dataclass(frozen=True)
class LimitCheck:
    label: str
    number: int | None
    value2: Fraction
    cap: Fraction
    unit: str

    @property
    def usage2(self):
        # 比较和排序保留未舍入值。平方量适用于合位移、合反力和等效应力。
        return self.value2/self.cap**2

    @property
    def source(self):
        return f"组合 {self.number}" if self.number else "与载荷无关"

    @property
    def verdict(self):
        return "超限" if self.usage2>1 else "恰达上限" if self.usage2==1 else "满足"


def limits(spec,option):
    """逐项取最不利的同一组合，附加项只在给出相应限制时列出。"""
    m,t,r = option.motion,option.rotation,option.strength
    yield LimitCheck("轮毂合位移",m.number,m.move2,exact(spec.displacement),"mm")
    yield LimitCheck("相对扭角幅值",t.number,t.twist**2,exact(spec.twist_deg),"°")
    yield LimitCheck("名义等效应力",r.number,r.equivalent2,exact(spec.yield_mpa)/exact(spec.required),"MPa")
    if spec.bearing_cap is not None:
        b = max(option.results,key=lambda q:q.reaction2)
        yield LimitCheck("轴承径向反力",b.number,b.reaction2,exact(spec.bearing_cap),"N")
    if spec.mass_cap is not None:
        yield LimitCheck("轴质量",None,option.mass**2,exact(spec.mass_cap),"kg")
    if spec.key:
        yield LimitCheck("平键剪应力",t.number,t.key.shear**2,exact(spec.key.shear_limit),"MPa")
        yield LimitCheck("平键挤压应力",t.number,t.key.pressure**2,exact(spec.key.pressure_limit),"MPa")


@dataclass(frozen=True)
class Plan:
    spec: Spec
    options: tuple[Option,...]

    @property
    def feasible(self):
        return tuple(o for o in self.options if not o.failures)

    @property
    def best(self):
        return next(iter(self.feasible),None)


def _moment(x, span, position):
    """载荷同向的单位弯矩图。两支点之外没有横向载荷。"""
    return min(x,position)*(span-max(x,position))/span


def compliance(spec, diameter, point, probe):
    """分段积分 M_point M_probe/(E I)，两单位力的弯矩图在每段内都是一次函数。"""
    L, edge, d, D = map(exact,(spec.span,spec.seat,spec.journal,diameter))
    edge /= 2
    p, q = exact(point),exact(probe)
    if not 0 <= p <= L or not 0 <= q <= L:
        raise ValueError("位移计算点应位于两轴承中心之间。")
    knots = sorted({0,edge,p,q,L-edge,L})
    total = 0
    for left,right in zip(knots,knots[1:]):
        a,b = (_moment(x,L,p) for x in (left,right))
        c,e = (_moment(x,L,q) for x in (left,right))
        # 一次函数乘积的解析积分。
        section = d if right<=edge or left>=L-edge else D
        total += (right-left)*(2*a*c+a*e+b*c+2*b*e)/(6*section**4)
    return total*64/(PI*exact(spec.e_mpa))


def response(s, diameter, index, flexibility):
    L,d,D,a,b = map(exact,(s.span,s.journal,diameter,s.x1,s.x2))
    edge = exact(s.seat)/2
    loads = s.actions(s.combos[index-1])
    f1,f2,T = loads[:2],loads[2:4],loads[4]
    right = tuple(-(u*a+v*b)/L for u,v in zip(f1,f2))
    left = tuple(-u-v-r for u,v,r in zip(f1,f2,right))
    moves = tuple(tuple(m*u+n*v for u,v in zip(f1,f2)) for m,n in flexibility)
    twist = T*(b-a)*32*180/(s.shear*PI**2*D**4)
    # 分段内两平面弯矩分量均为一次函数，模长为凸函数。扭矩仅存在于两轮毂之间。
    # 轴肩处检查较小直径侧，轮毂处检查有扭矩侧，覆盖每段两端的较大应力。
    stations = tuple(Station(name,x,size,tuple(_moment(x,L,a)*u+_moment(x,L,b)*v
                                                 for u,v in zip(f1,f2)),torque)
                     for name,x,size,torque in (("左轴肩",edge,d,0),("轮毂 1",a,D,T),
                                                ("轮毂 2",b,D,T),("右轴肩",L-edge,d,0)))
    peak = max(st.equivalent2 for st in stations)
    factor2 = exact(s.yield_mpa)**2/peak
    checks = (max(map(squared,moves))>exact(s.displacement)**2,
              abs(twist)>exact(s.twist_deg),factor2<exact(s.required)**2,
              s.bearing_cap is not None and max(map(squared,(left,right)))>exact(s.bearing_cap)**2)
    key = s.key.check(D,T) if s.key else None
    failures = [label for label,fail in zip(LIMITS,checks) if fail]
    if key:
        if key.shear>exact(s.key.shear_limit):
            failures.append(LIMITS[5])
        if key.pressure>exact(s.key.pressure_limit):
            failures.append(LIMITS[6])
    return Result(index,loads,(left,right),stations,moves,twist,peak,factor2,tuple(failures),key)


def drive_example():
    """使用假设许用应力，演示连接限制如何影响选型。"""
    return Spec(torque_nm=None,drive=Drive(7.5,1100),key=ParallelKey(8,7,24,50,90))


def gear_example():
    return Spec(torque_nm=None,drive=Drive(7.5,1100),key=ParallelKey(8,7,24,50,90),
                fy1=None,fz1=None,fy2=None,fz2=None,gears=SpurGears(120,160,20,"+Z","+Y"),
                combos=tuple(Factors(0,0,k) for k in (1,1.6,-1.6)))


def design(spec):
    """筛选与排序使用十进制输入的精确分数，开方只用于展示。"""
    if not isinstance(spec,Spec):
        raise ValueError("传动轴设计条件有误。")
    options = []
    length,seat,d = map(exact,(spec.span,spec.seat,spec.journal))
    for diameter in spec.diameters:
        D = exact(diameter)
        volume = PI*(2*seat*d**2+(length-seat)*D**2)/4
        mass = volume*exact(spec.density)/10**9
        cross = compliance(spec,D,spec.x1,spec.x2)
        flex = ((compliance(spec,D,spec.x1,spec.x1),cross),
                (cross,compliance(spec,D,spec.x2,spec.x2)))
        cases = tuple(response(spec,D,i,flex) for i in range(1,len(spec.combos)+1))
        reasons = tuple(name for name in LIMITS if any(name in r.failures for r in cases))
        if spec.mass_cap is not None and mass > exact(spec.mass_cap):
            reasons += (LIMITS[4],)
        options.append(Option(diameter,mass,cases,reasons))

    def key(o):
        goal = {LIGHT:o.mass, STIFF:o.motion.move2, STRONG:-o.strength.factor2}[spec.goal]
        return bool(o.failures),goal,o.mass

    return Plan(spec,tuple(sorted(options,key=key)))
