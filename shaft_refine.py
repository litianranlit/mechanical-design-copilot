"""在候选直径范围内按 0.1 mm 找到所有满足限制的档位及三个目标各自的最优值。"""
from dataclasses import dataclass,replace
from functools import lru_cache
from math import ceil, floor

from advisor import exact
from shaft import design, Option, LIGHT, STIFF, STRONG


@dataclass(frozen=True)
class Interval:
    total: int
    probes: int
    first: Option | None = None
    last: Option | None = None
    preferred: Option | None = None

    @property
    def count(self):
        if not self.first:
            return 0
        return int(10*(exact(self.last.diameter)-exact(self.first.diameter)))+1


def _minimum(lo,hi,value):
    """对单峰序列找最左侧最小值。"""
    while lo<hi:
        mid = (lo+hi)//2
        if value(mid)<=value(mid+1):
            hi = mid
        else:
            lo = mid+1
    return lo


def _boundary(lo,hi,condition):
    """返回第一个条件为真的整数，调用方保证右端为真。"""
    while lo<hi:
        mid = (lo+hi)//2
        if condition(mid):
            hi = mid
        else:
            lo = mid+1
    return lo


def refine(spec):
    lo = ceil(exact(min(spec.diameters))*10)
    hi = floor(exact(max(spec.diameters))*10)
    total = hi-lo+1
    if total<=0:
        return Interval(0,0)

    @lru_cache(None)
    def trial(tick):
        return design(replace(spec,diameters=(tick/10,))).options[0]

    def ratio(tick):
        # 令 z = 1/D⁴。各位移分量都是 z 的仿射函数，平方和为凸函数。
        # 应力平方随 z 的 3/2 次幂或保持常量，扭角平方随 z²，
        # 质量为常量加正数乘 z^(-1/2)。取各限制归一值的最大值仍为凸函数。
        o = trial(tick)
        values = [o.motion.move2/exact(spec.displacement)**2,
                  (o.rotation.twist/exact(spec.twist_deg))**2,
                  exact(spec.required)**2/o.strength.factor2]
        if spec.bearing_cap is not None:
            values.append(max(r.reaction2 for r in o.results)/exact(spec.bearing_cap)**2)
        if spec.mass_cap is not None:
            values.append(o.mass/exact(spec.mass_cap))
        if spec.key:
            # 平键所需长度随 1/D 变化，四次方为 z 的线性函数，判定边界仍是 1。
            values.append((o.rotation.key.length_needed/exact(spec.key.length))**4)
        return max(values)

    best = _minimum(lo,hi,ratio)
    if trial(best).failures:
        return Interval(total,trial.cache_info().currsize)
    first = _boundary(lo,best,lambda i:not trial(i).failures)
    last = -_boundary(-hi,-best,lambda i:not trial(-i).failures)
    if spec.goal==LIGHT:
        selected = first
    elif spec.goal==STIFF:
        selected = _minimum(first,last,lambda i:trial(i).motion.move2)
    elif spec.goal==STRONG:
        selected = _minimum(first,last,lambda i:-trial(i).strength.factor2)
    start,end,preferred = map(trial,(first,last,selected))
    if any(o.failures for o in (start,end,preferred)):
        raise ValueError("轴径细化结果未通过复算，请核对参数。")
    return Interval(total,trial.cache_info().currsize,start,end,preferred)
