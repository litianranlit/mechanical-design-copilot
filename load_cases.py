"""等截面悬臂梁的基础静载与同时加载组合。"""
from dataclasses import dataclass, replace
from fractions import Fraction

from advisor import exact, num
from beam import positive, _normal

POINT = "集中力"
UNIFORM = "全长均布载荷"
STRENGTH = "弯曲安全系数不足"
MAX_EXTRA = 5
MAX_COMBOS = 4
LIMITATIONS = ("仅作教学初筛。左端固支，各工况单独施加竖直向下的静载荷，"
               "按等截面线弹性小挠度计算，忽略自重、剪切变形与圆角。"
               "未校核局部应力、屈曲、疲劳、连接、冲击或制造条件。不能据此判定工程安全。")


@dataclass(frozen=True)
class Load:
    kind: str
    value: float
    limit: float
    position: float | None = None

    def __post_init__(self):
        if self.kind not in (POINT, UNIFORM):
            raise ValueError("工况只支持竖直向下集中力或全长均布载荷。")
        positive("载荷（N）" if self.kind == POINT else "均布载荷（N/mm）", self.value)
        positive("该工况的下挠上限（mm）", self.limit)
        if self.position is not None:
            if self.kind != POINT:
                raise ValueError("全长均布载荷不能指定集中力位置。")
            positive("距固定端的位置（mm）", self.position)

    @property
    def label(self):
        if self.kind == UNIFORM:
            return f"全长均布 {num(self.value)} N/mm"
        where = "自由端" if self.position is None else f"距固定端 {num(self.position)} mm"
        return f"{where} 向下 {num(self.value)} N"

    def terms(self, length):
        """返回根部弯矩和自由端挠度乘 EI，位置从固定端量起。"""
        positive("梁长（mm）", length)
        L, load = exact(length), exact(self.value)
        if self.kind == UNIFORM:
            return load * L**2 / 2, load * L**4 / 8
        a = L if self.position is None else exact(self.position)
        if a > L:
            raise ValueError("集中力位置超出梁长，请从固定端量起。")
        return load*a, load*a*a*(3*L-a)/6


@dataclass(frozen=True)
class Combination:
    """仅对基础工况加权。限定非负系数，保持所有载荷竖直向下。"""
    weights: tuple[float,...]
    limit: float

    def __post_init__(self):
        if (type(self.weights) is not tuple or not 1<=len(self.weights)<=1+MAX_EXTRA
                or any(type(v) not in (int,float) or not 0<=v<=20 for v in self.weights)
                or not any(self.weights)):
            raise ValueError("组合系数须为 0 至 20 的非负数，且不能全为零。")
        positive("组合下挠上限（mm）",self.limit)

    @property
    def label(self):
        return " + ".join(f"{num(v)} × 工况{i}" for i,v in enumerate(self.weights,1) if v)

    def combine(self,base):
        # 只线性叠加载荷引起的 M 和 EIδ，单项限值、安全系数都不叠加。
        weights = tuple(map(exact,self.weights))
        return tuple(sum(w*term[k] for w,term in zip(weights,base,strict=True)) for k in (0,1))


@dataclass(frozen=True)
class Checks:
    extra: tuple[Load, ...] = ()
    factor: float | None = None
    yields: tuple[tuple[str, float], ...] = ()
    combinations: tuple[Combination,...] = ()

    def __post_init__(self):
        if (type(self.extra) is not tuple or len(self.extra) > MAX_EXTRA
                or not all(isinstance(x, Load) for x in self.extra)):
            raise ValueError(f"最多添加 {MAX_EXTRA} 个独立工况。")
        if self.factor is not None:
            positive("要求的安全系数", self.factor)
            if self.factor < 1:
                raise ValueError("要求的安全系数不得小于 1。")
        if type(self.yields) is not tuple or len(self.yields) > 4:
            raise ValueError("请核对屈服强度清单。")
        names = set()
        for pair in self.yields:
            if type(pair) is not tuple or len(pair) != 2 or type(pair[0]) is not str or pair[0] in names:
                raise ValueError("每种材料只能填写一个屈服强度。")
            positive("屈服强度（MPa）", pair[1])
            names.add(pair[0])
        if self.factor is None and names:
            raise ValueError("请同时提供要求的安全系数。")
        if (type(self.combinations) is not tuple or len(self.combinations)>MAX_COMBOS or
                any(not isinstance(item,Combination) for item in self.combinations)):
            raise ValueError(f"最多添加 {MAX_COMBOS} 组同时加载。")
        for i,c in enumerate(self.combinations,1):
            if len(c.weights)!=self.base_count:
                raise ValueError(f"组合 {i} 须按当前 {self.base_count} 个基础工况依次填写系数。"
                                 "更改工况数时请同步调整组合，或先清空组合。")
        if len(set(self.combinations))!=len(self.combinations):
            raise ValueError("相同系数和限值的组合重复。")

    @property
    def base_count(self):
        return 1+len(self.extra)

    def label(self,i):
        return f"组合 {i-self.base_count}" if i>self.base_count else str(i)

    @property
    def enabled(self):
        return bool(self.extra or self.factor is not None or self.combinations)

    def validate(self, names):
        names = set(names)
        given = set(dict(self.yields))
        if self.factor is not None and names - given:
            raise ValueError("请补充以下材料的屈服强度（MPa）：" + "、".join(sorted(names-given)))
        if given - names:
            raise ValueError("屈服强度清单中含未选材料，请核对。")

    def subset(self, names):
        return replace(self, yields=tuple(pair for pair in self.yields if pair[0] in names))

    def loads(self, duty):
        return (Load(POINT, duty.force, duty.limit), *self.extra, *self.combinations)

    def prepare(self, duty, search):
        cases = []
        for i, load in enumerate(self.loads(duty), 1):
            try:
                if isinstance(load,Combination):
                    moment,flex = load.combine(cases[:self.base_count])
                else:
                    moment, flex = load.terms(duty.length)
                target = search.target(load.limit)
                _normal("下挠目标", target)
                _normal("固定端弯矩", moment)
            except ValueError as exc:
                title = f"工况 {i}" if i<=self.base_count else self.label(i)
                raise ValueError(f"{title}，{exc}") from exc
            cases.append((moment, flex, target))
        return tuple(cases)

    @classmethod
    def restore(cls, values):
        if type(values) is not dict or set(values)-{"combinations"} != {"extra", "factor", "yields"}:
            raise ValueError("校核条件有误。")
        if type(values["extra"]) is not list or type(values["yields"]) is not list:
            raise ValueError("工况与材料强度应为列表。")
        combos = values.get("combinations",[])
        if (type(combos) is not list or len(combos)>MAX_COMBOS or
                any(type(c) is not dict or set(c)!={"weights","limit"} or type(c["weights"]) is not list for c in combos)):
            raise ValueError("载荷组合格式有误。")
        return cls(tuple(Load(**x) for x in values["extra"]), values["factor"],
                   tuple(tuple(x) for x in values["yields"]),
                   tuple(Combination(tuple(c["weights"]),c["limit"]) for c in combos))


@dataclass(frozen=True)
class Response:
    index: int
    tip: Fraction
    target: Fraction
    stress: Fraction
    factor: Fraction | None
    strength_failed: bool
    combo: int = 0

    @property
    def title(self):
        return f"组合 {self.combo}" if self.combo else f"工况 {self.index}"

    @property
    def status(self):
        failures = []
        if self.tip > self.target:
            failures.append("下挠超限")
        if self.strength_failed:
            failures.append(STRENGTH)
        return "、".join(failures) if failures else ("两项满足" if self.factor is not None else "下挠满足")


def evaluate(terms, height, inertia, modulus, strength=None, required=None,base_count=None):
    """每行保留未舍入结果，分别判断基础工况和组合。"""
    z = 2 * inertia / exact(height)
    ei = exact(modulus) * inertia
    rows = []
    for i, (moment, flex, target) in enumerate(terms, 1):
        stress, tip = moment / z, flex / ei
        _normal("最大弯曲正应力", stress)
        _normal("端部下挠", tip)
        factor = None if strength is None else exact(strength) / stress
        failed = factor is not None and factor < exact(required)
        combo = max(0,i-base_count) if base_count is not None else 0
        rows.append(Response(i, tip, target, stress, factor, failed,combo))
    return tuple(rows)


def governing(rows):
    """最大挠度利用率与最大弯曲正应力可以来自不同工况。"""
    return (max(rows, key=lambda x: x.tip/x.target), max(rows, key=lambda x: x.stress))


def explain_combination(checks,rows,number):
    if not 1<=number<=len(checks.combinations):
        raise ValueError("请核对组合编号。当前只可追问已添加的组合。")
    item = checks.combinations[number-1]
    components = []
    for i,w in enumerate(item.weights):
        if w:
            source = rows[i]
            components.append(f"工况 {i+1} 乘 {num(w)} 后贡献下挠 {source.tip*exact(w):.6g} mm、"
                              f"应力 {source.stress*exact(w):.6g} MPa")
    total = rows[checks.base_count+number-1]
    line = (f"组合 {number} 同时加载。" + "。".join(components) + "。"
            f"合计下挠 {total.tip:.7g} mm，上限 {total.target:.7g} mm，名义弯曲应力 {total.stress:.7g} MPa。")
    if total.factor is not None:
        line += f"按合计应力重新计算的安全系数为 {total.factor:.7g}。"
    return line


def summary(rows):
    deflection, bending = governing(rows)
    ratio = deflection.tip / deflection.target
    line = (f"下挠利用率最高的是{deflection.title}（{100*ratio:.6g}%），"
            f"最大弯曲正应力来自{bending.title}（{bending.stress:.7g} MPa）。")
    if bending.factor is not None:
        line += f"最低弯曲屈服安全系数约 {bending.factor:.7g}。"
    return line
