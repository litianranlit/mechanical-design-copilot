"""只求两个端点的 0.1 mm 网格搜索。各族随高度单调，可按上下约束分别二分。"""
from dataclasses import dataclass, replace
from functools import lru_cache

from advisor import exact
from load_cases import STRENGTH
from planner import _height, DEEP, LARGE, LIGHT, STIFF, MASS, TIP
from portfolio import CIRCULAR, HOLLOW, WIDTH, BORE, Trial, Space, optimize


@dataclass(frozen=True)
class Fine:
    total: int
    valid: int
    evaluated: int
    light: Trial | None
    stiff: Trial | None


def singleton(space, material, kind, b, h, t):
    """固定一个方案以便在独立结果页复算、检查、导出。"""
    s = replace(space.search, widths=() if kind in CIRCULAR else (b,), lower=h, upper=h, step=.1)
    return Space(s, (material,), (kind,), (t,) if t else (), space.clearance, bore=space.bore,
                 checks=space.checks.subset((material.name,)))


def isolate(p, d):
    k = d.section
    return singleton(p.space,d.stock,k.kind,k.b,k.h,k.t)


def _first(n, fails):
    """二分寻找首个不再失败的整数点；全部失败则返回 n。"""
    lo,hi = 0,n
    while lo < hi:
        mid = (lo+hi)//2
        if fails(mid):
            lo = mid+1
        else:
            hi = mid
    return lo


def refine(p):
    """每组固定材料、形式、非圆外宽、壁厚，仅加密高度或直径。保留所有原始限制。"""
    space = p.space
    s = space.search
    low = exact(s.lower)
    ticks = (exact(s.upper) - low) // exact(.1) + 1
    if ticks > 1_000_000 or space.size // space.ticks > 600:
        raise ValueError("精细搜索限 600 个截面与材料组合、每组 100 万档尺寸，请缩小范围。")
    if low.denominator > 10**9 or s.upper > 1e6:
        raise ValueError("精细搜索需要能稳定保留 0.1 mm 增量的常规尺寸。请核对下界精度与单位。")
    total = valid = probes = 0
    lights,stiffs = [],[]

    def scan(m,kind,b,t):
        nonlocal total,valid,probes
        total += ticks

        @lru_cache(maxsize=96)
        def test(i):
            nonlocal probes
            probes += 1
            h = _height(low + exact(.1)*i)
            sample = optimize(p.duty,singleton(space,m,kind,b,h,t))
            if sample.invalid:
                return None
            return sample.winner or sample.rejected[0]

        def too_small(i):
            d = test(i)
            return d is None or any(r in d.reasons for r in (TIP, LARGE, BORE, STRENGTH))

        def not_too_large(i):
            d = test(i)
            return d is None or not any(reason in d.reasons for reason in (MASS,WIDTH,DEEP))

        first = _first(ticks,too_small)
        if first == ticks or test(first).reasons:
            return
        last = _first(ticks,not_too_large)-1
        if last < first or test(last).reasons:
            raise ValueError("精细搜索边界未通过复算，已停止推荐。")
        valid += last-first+1
        lights.append(test(first))
        stiffs.append(test(last))

    for kind in space.shapes:
        for b in ((None,) if kind in CIRCULAR else sorted(s.widths)):
            for t in (sorted(space.walls) if kind in HOLLOW else (None,)):
                for m in space.materials:
                    if space.allows(m,kind):
                        scan(m,kind,b,t)
    light = min(lights,key=lambda d:(d.mass,d.tip,d.width,d.section.h),default=None)
    stiff = min(stiffs,key=lambda d:(d.tip,d.mass,d.width,d.section.h),default=None)
    if p.winner:
        choices = p.alternatives()
        if not light or light.mass > choices[LIGHT].mass or stiff.tip > choices[STIFF].tip:
            raise ValueError("精细结果未覆盖原始可行尺寸，请核对尺寸精度。")
    return Fine(total,valid,probes,light,stiff)
