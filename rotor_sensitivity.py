"""定速工况占比预演。查看同一轴径和原轴承的余量，同时单独报告重新选型结果。"""
from dataclasses import dataclass, replace

from advisor import exact, num
from rotor import assess
from rotor_life import fatigue, support


def redistribute(duty, case, percent):
    """其余组合按原比例分摊。最大余数法将过长的小数限制在百万分之一百分点。"""
    weights = duty.shares
    if len(weights) < 2 or type(case) is not int or not 1 <= case <= len(weights):
        raise ValueError("占比预演需要至少两组工况，请选择已有组合。")
    if type(percent) not in (int, float) or not 0 < percent < 100:
        raise ValueError("预演占比须大于 0% 且小于 100%。")
    scale = 10**6
    ticks = exact(percent)*scale
    if ticks.denominator != 1:
        raise ValueError("预演占比最多 6 位小数。")
    if percent == weights[case-1]:
        return duty
    remaining = 100*scale-int(ticks)
    others = {i:exact(v) for i, v in enumerate(weights) if i != case-1}
    total = sum(others.values())
    target = {i:v*remaining/total for i,v in others.items()}
    integers = {i:int(v) for i,v in target.items()}
    rest = remaining-sum(integers.values())
    for i in sorted(target, key=lambda k: integers[k]-target[k])[:rest]:
        integers[i] += 1
    if not min(integers.values()):
        raise ValueError("其余工况的分配结果过小，请直接调整全部占比。")
    integers[case-1] = int(ticks)
    return replace(duty, shares=tuple(integers[i]/scale for i in range(len(weights))))


def original_rating(previous, trial):
    """固定原型号，避免把重新选出的更大轴承误当成原轴承的寿命改善。"""
    if not previous.chosen:
        return None
    return next(r for r in trial.trials if r.bearing == previous.chosen.bearing)


def preview(study, case, percent):
    cfg = study.settings
    changed = redistribute(cfg.duty, case, percent)
    return assess(study.plan.spec, replace(cfg, duty=changed))


def describe(study, row, trial):
    before = study.settings.duty
    after = trial.settings.duty
    alternative = trial.select(row.diameter)
    values = "、".join(num(v) for v in after.shares)
    lines = [f"只做预演。组合占比调整为 {values}%，其余组合按原比例分配，目标仍为 {num(before.hours)} h。"]
    for old, new in zip(row.supports, alternative.supports, strict=True):
        keep = original_rating(old, new)
        prefix = f"{old.side} 端"
        if keep:
            prefix += f"保留 {keep.bearing.code} 时，L10h 从 {old.chosen.life_h:.7g} 变为 {keep.life_h:.7g} h，"
            if keep.failures:
                prefix += "、".join(keep.failures)+"，"
        lines.append(prefix+(f"重新初选 {new.chosen.bearing.code}。" if new.chosen else "无匹配项。"))
    first, last = row.fatigue.worst, alternative.fatigue.worst
    if last.damage and first.damage:
        lines.append(f"Ø{num(row.diameter)} mm 的最大 D 从 {first.damage:.6g} 变为 {last.damage:.6g}，"
                     f"预演中由{last.label}控制。"+("含低应力外推。" if alternative.fatigue.extrapolated else ""))
    else:
        lines.append(alternative.fatigue.issue+"。")
    if trial.preferred:
        lines.append(f"按原目标重新联算，首选 Ø{num(trial.preferred.diameter)} mm。")
    else:
        lines.append("按原目标重新联算后没有入围项。")
    return "".join(lines)


@dataclass(frozen=True)
class Point:
    percent: int
    left: float
    right: float
    damage: float

    @property
    def passed(self):
        return max(self.left, self.right, self.damage) <= 1


def sweep(study, row, case):
    """其余约束不随运行占比改变，检查原轴承和轴的寿命消耗，逐个百分点枚举。"""
    if row.failures or study.select(row.diameter) != row:
        raise ValueError("请先选择本轮入围项再查看原轴承寿命变化。")
    s, cfg = study.plan.spec, study.settings
    points = []
    for x in range(1,100):
        duty = redistribute(cfg.duty, case, x)
        rates = []
        for i, prev in enumerate(row.supports):
            new = support(s, row.option, duty, cfg.fit, i)
            rating = original_rating(prev, new)
            rates.append(duty.hours/rating.life_h)
        damage = fatigue(s, row.option, duty, cfg.curve).worst.damage
        points.append(Point(x, *rates, damage))
    return tuple(points)
