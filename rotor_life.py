"""定速分段运行谱，深沟球轴承与旋转轴疲劳初筛。N、mm、MPa、r/min、h。"""
from dataclasses import dataclass
from math import fsum, hypot, inf, isfinite, log10, sqrt

from shaft import _within

DUTY_NOTE = ("各行是定速稳态运行段，按运行时间分配，每转一个弯曲循环。空间载荷固定，"
             "每段扭矩恒定，正反转切换过程、起停冲击和低周塑性未计入。")
BEARING_NOTE = ("按纯径向载荷初选单列深沟球轴承，内圈旋转，脂润滑。分别检查 A、B 单套基本额定寿命，"
                "没有计算轴承组可靠度。最小载荷、润滑、温升、游隙、配合及安装须另核实。")
FATIGUE_NOTE = ("曲线和缺口系数为用户输入或教学假设。按旋转弯曲、恒定扭矩、等效应力、"
                "修正 Goodman 和 Miner 线性累积估算。忽略载荷顺序和过渡循环。超过标定区间需另验。")


@dataclass(frozen=True)
class Schedule:
    rpm: float
    shares: tuple[float, ...]
    hours: float = 12000

    def __post_init__(self):
        _within(self.rpm, .01, 1e6, "运行转速")
        _within(self.hours, .01, 1e8, "目标运行小时")
        if type(self.shares) is not tuple or not 1 <= len(self.shares) <= 8:
            raise ValueError("需提供 1 至 8 个按载荷组合顺序排列的运行时间百分比。")
        for weight in self.shares:
            _within(weight, .000001, 100, "每段运行百分比")
        if abs(fsum(self.shares) - 100) > 1e-8:
            raise ValueError("运行时间占比之和必须为 100%。")

    @property
    def turns(self):
        return self.rpm * 60 * self.hours

    def check(self, spec):
        if len(spec.combos) != len(self.shares):
            raise ValueError("每个载荷组合都须有一项时间占比，顺序与组合一致。")
        if spec.drive and spec.drive.rpm != self.rpm:
            raise ValueError("运行转速必须与功率换算所用转速一致。")


@dataclass(frozen=True)
class Bearing:
    code: str
    bore: float
    od: float
    width: float
    dynamic: float
    static: float
    grease_rpm: float
    shoulder_min: float
    shoulder_max: float

    def __post_init__(self):
        if not isinstance(self.code, str) or not self.code.isascii() or not self.code.isalnum() or len(self.code) > 20:
            raise ValueError("轴承代号限 1 至 20 位英文字母或数字。")
        for value in (self.bore, self.od, self.width, self.shoulder_min, self.shoulder_max):
            _within(value, .01, 1e5, "轴承与挡肩尺寸")
        for value in (self.dynamic, self.static, self.grease_rpm):
            _within(value, .01, 1e10, "轴承额定值与限速")
        if not self.bore < self.shoulder_min <= self.shoulder_max < self.od:
            raise ValueError("请核对轴承孔径、挡肩直径范围和外径。")


# 公开产品页逐项核对的开式型号。只列有尺寸和额定值来源的条目。
CATALOG = (
    Bearing("6003", 17, 35, 10, 6600, 3250, 24000, 19, 21.5),
    Bearing("6203", 17, 40, 12, 10500, 4800, 20000, 21, 23.5),
    Bearing("6004", 20, 42, 12, 10300, 5000, 20000, 24, 25.5),
    Bearing("6204", 20, 47, 14, 14100, 6600, 17000, 25, 26.5),
    Bearing("6304", 20, 52, 15, 17500, 7900, 16000, 26.5, 28),
    Bearing("6205", 25, 52, 15, 15400, 7850, 15000, 30, 32),
    Bearing("6305", 25, 62, 17, 22600, 11200, 13000, 31.5, 36),
    Bearing("6206", 30, 62, 16, 21400, 11300, 12000, 35, 38.5),
    Bearing("6306", 30, 72, 19, 29300, 15000, 11000, 36.5, 42.5),
)
PRODUCT = ("https://www.nsk.com/engineering/products/bearings/ball-bearings/"
           "deep-groove-ball-bearings/single-row-deep-groove-ball-bearings/{}-apn.html")


@dataclass(frozen=True)
class Fit:
    max_od: float = 65
    static_min: float = 1.5
    custom: Bearing | None = None

    def __post_init__(self):
        _within(self.max_od, .1, 1e5, "轴承外径上限")
        _within(self.static_min, .01, 1000, "静载安全系数下限")
        if self.custom is not None:
            if not isinstance(self.custom, Bearing) or self.custom.code in {b.code for b in CATALOG}:
                raise ValueError("自定义轴承请使用不同于内置型号的新代号。")


@dataclass(frozen=True)
class Rating:
    bearing: Bearing
    life_h: float | None
    static_factor: float | None
    failures: tuple[str, ...]


@dataclass(frozen=True)
class Support:
    side: str
    loads: tuple[float, ...]
    equivalent: float
    required_c: float
    required_c0: float
    trials: tuple[Rating, ...]

    @property
    def chosen(self):
        return next((row for row in self.trials if not row.failures), None)


def support(spec, option, cycle, fit, index):
    """按相同轴颈筛选。载荷变化按转数取三次方平均，静载逐组看峰值。"""
    cycle.check(spec)
    if type(index) is not int or index not in (0, 1):
        raise ValueError("轴承位置应为 A 或 B。")
    loads = tuple(hypot(*row.reactions[index]) for row in option.results)
    cube = fsum(p**3 * w / 100 for p, w in zip(loads, cycle.shares, strict=True))
    p_eq = cube ** (1 / 3)
    peak = max(loads)
    trials = []
    source = CATALOG + ((fit.custom,) if fit.custom else ())
    for b in sorted(source, key=lambda item: (item.od, item.width, item.code)):
        if b.bore != spec.journal:
            continue
        hours = 1e6 * b.dynamic**3 / (60 * cycle.rpm * cube) if cube else None
        factor = b.static / peak if peak else None
        fail = []
        if b.od > fit.max_od:
            fail.append("外径超限")
        if b.width > spec.seat:
            fail.append("轴颈长度不足")
        # 轴承中心与支点重合，内侧空隙用独立隔圈填平。若贴肩，直接检查轴肩直径。
        if option.diameter < b.shoulder_min:
            fail.append("轴肩直径不足")
        if b.width == spec.seat and option.diameter > b.shoulder_max:
            fail.append("直接贴肩直径过大")
        if 0 < spec.seat - b.width < 1:
            fail.append("隔圈厚度不足 0.5 mm")
        if cycle.rpm > b.grease_rpm:
            fail.append("超过脂润滑限速")
        if not all(loads):
            fail.append("存在零反力段，需另核最小载荷")
        if hours is not None and hours < cycle.hours:
            fail.append("L10h 不足")
        if factor is not None and factor < fit.static_min:
            fail.append("静载余量不足")
        trials.append(Rating(b, hours, factor, tuple(fail)))
    return Support("AB"[index], loads, p_eq, (cube * cycle.turns / 1e6) ** (1/3),
                   peak * fit.static_min, tuple(trials))


@dataclass(frozen=True)
class Curve:
    ultimate: float = 520
    at_1k: float = 320
    at_1m: float = 160
    bending: float = 1.5
    torsion: float = 1.25

    def __post_init__(self):
        for x in (self.ultimate, self.at_1k, self.at_1m):
            _within(x, .1, 1e6, "抗拉强度与曲线应力幅")
        if not self.at_1m < self.at_1k <= self.ultimate:
            raise ValueError("须满足 10⁶ 次应力幅 < 10³ 次应力幅 ≤ 抗拉强度。")
        for k in (self.bending, self.torsion):
            _within(k, 1, 100, "缺口系数")

    def cycles(self, amplitude):
        """双对数直线，向低应力端延伸。超出高应力标定段不给出低周预测。"""
        if not isfinite(amplitude) or amplitude < 0 or amplitude > self.at_1k:
            return None
        if not amplitude:
            return inf
        exponent = 3 + 3 * log10(amplitude / self.at_1k) / log10(self.at_1m / self.at_1k)
        return 10.0**exponent if exponent < 300 else inf


@dataclass(frozen=True)
class Block:
    number: int
    turns: float
    alternating: float
    mean: float
    corrected: float | None
    cycles: float | None
    damage: float | None
    issue: str


@dataclass(frozen=True)
class StationLife:
    label: str
    x: float
    blocks: tuple[Block, ...]
    damage: float | None
    life_h: float | None

    @property
    def controlling(self):
        return max(self.blocks, key=lambda b: inf if b.damage is None else b.damage)


@dataclass(frozen=True)
class Fatigue:
    stations: tuple[StationLife, ...]

    @property
    def worst(self):
        return max(self.stations, key=lambda r: inf if r.damage is None else r.damage)

    @property
    def issue(self):
        if self.worst.damage is None:
            return self.worst.controlling.issue
        if not self.worst.damage:
            return "无弯曲交变分量，不能据此判断扭转疲劳"
        if self.worst.damage > 1:
            return "疲劳累积损伤超过 1"
        return ""

    @property
    def extrapolated(self):
        return any(b.cycles and isfinite(b.cycles) and b.cycles > 1e6
                   for row in self.stations for b in row.blocks)


def fatigue(spec, option, cycle, curve):
    """每个固定截面独立累加，禁止拼接不同截面的最大应力。"""
    cycle.check(spec)
    if curve.ultimate < spec.yield_mpa:
        raise ValueError("抗拉强度不能低于静力输入的屈服强度。")
    rows = []
    for stations in zip(*(r.stations for r in option.results), strict=True):
        blocks = []
        for i, (st, w) in enumerate(zip(stations, cycle.shares, strict=True), 1):
            alt = curve.bending * sqrt(st.sigma2)
            mean = sqrt(3) * curve.torsion * float(st.tau)
            corrected = alt / (1 - mean / curve.ultimate) if mean < curve.ultimate else None
            cycles = curve.cycles(corrected) if corrected is not None else None
            issue = ""
            if mean >= curve.ultimate:
                issue = "平均等效应力达到抗拉强度"
            elif hypot(alt, mean) >= spec.yield_mpa:
                issue = "局部等效应力达到屈服，弹性疲劳模型不适用"
            elif cycles is None:
                issue = "修正应力超出高应力标定端"
            elif alt and not isfinite(cycles):
                issue = "外推超出数值范围，需补充 S-N 数据"
            turns = cycle.turns * w / 100
            blocks.append(Block(i, turns, alt, mean, corrected, None if issue else cycles,
                                None if issue else turns / cycles, issue))
        total = None if any(b.issue for b in blocks) else fsum(b.damage for b in blocks)
        life = cycle.hours / total if total else None
        rows.append(StationLife(stations[0].label, float(stations[0].x), tuple(blocks), total, life))
    return Fatigue(tuple(rows))
