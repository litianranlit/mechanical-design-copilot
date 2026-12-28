"""轴承目录、旋转疲劳、多零件、弹性支承和逐档选型的独立参照。"""
from dataclasses import replace
from math import hypot, sqrt, pi, inf

import pytest
from pytest import approx

from rotor import assess, example_settings, Layout, mounting, parts, refine
from rotor_cad import volumes
from rotor_fem import simulate, Boundary, beam_vtk
from rotor_life import Schedule, Curve, Fit, CATALOG, Bearing, support
from shaft import Spec, Factors, gear_example, drive_example, STIFF, STRONG


@pytest.fixture(scope="module")
def demo():
    s = gear_example()
    return assess(s, example_settings(s))


def test_joint_ranking(demo):
    assert [r.diameter for r in demo.accepted] == [30, 32, 35, 38, 40]
    assert demo.select(30) is demo.preferred
    assert "疲劳累积损伤超过 1" in demo.select(28).failures
    assert demo.preferred.peak_pair[1] == approx(.11681080432656)
    for goal in (STIFF, STRONG):
        switched = assess(replace(demo.plan.spec, goal=goal), demo.settings)
        if goal == STIFF:
            assert switched.preferred.diameter == 40
        else:
            assert switched.preferred.option.strength.factor2 == max(r.option.strength.factor2 for r in switched.accepted)
    with pytest.raises(ValueError):
        demo.select(29)


def test_trials_by_support_and_duty(demo):
    left, right = demo.preferred.supports
    assert left.chosen.bearing.code == "6204" and right.chosen.bearing.code == "6004"
    assert left.trials[0].failures == ("L10h 不足",)
    assert left.trials[0].life_h == approx(9611.238884)
    assert right.chosen.life_h == approx(15976.45573)
    for side in (left, right):
        p1, p2, p3 = side.loads
        cube = .7*p1**3 + .2*p2**3 + .1*p3**3
        assert side.equivalent**3 == approx(cube)
        assert side.required_c**3 == approx(792*cube)
        assert side.required_c0 == approx(1.5*max(side.loads))
        assert side.chosen.static_factor == approx(side.chosen.bearing.static/max(side.loads))
        assert side.chosen.life_h == approx(1e6 * side.chosen.bearing.dynamic**3/(66000*cube))
    cfg = replace(demo.settings, duty=replace(demo.settings.duty, hours=18000))
    other = assess(demo.plan.spec, cfg).preferred
    assert other.supports[1].chosen.bearing.code == "6204"
    assert other.fatigue.worst.damage == approx(demo.preferred.fatigue.worst.damage*1.5)
    assert other.fatigue.worst.life_h == approx(demo.preferred.fatigue.worst.life_h)


@pytest.mark.parametrize("x", (0, -1, float("inf"), float("nan"), True))
def test_invalid_inputs(x):
    for factory in (lambda: Schedule(x, (100,)), lambda: Schedule(100, (100,), x), lambda: Fit(x),
                    lambda: Curve(bending=x), lambda: Boundary(left=x), lambda: Layout(hub_od=x)):
        with pytest.raises(ValueError):
            factory()


@pytest.mark.parametrize("shares", ((), [100], (50,), (0, 100), (120, -20), (10,)*10, (70, 20, 10.0001)))
def test_shares(shares):
    with pytest.raises(ValueError):
        Schedule(1100, shares)


def test_inconsistent_config(demo):
    for duty in (Schedule(1200, (70, 20, 10)), Schedule(1100, (50, 50))):
        with pytest.raises(ValueError):
            assess(demo.plan.spec, replace(demo.settings, duty=duty))
    with pytest.raises(ValueError, match="抗拉强度"):
        assess(replace(demo.plan.spec, yield_mpa=600), demo.settings)
    with pytest.raises(ValueError):
        Boundary(3)


def test_catalog_and_custom_bearing(demo):
    assert len({b.code for b in CATALOG}) == 9
    cfg = demo.settings
    s = replace(demo.plan.spec, journal=21)
    assert not assess(s, cfg).accepted
    b = Bearing("Lab21X", 21, 44, 18, 20000, 11000, 10000, 26, 30)
    p = assess(s, replace(cfg, fit=Fit(custom=b)))
    assert p.preferred.diameter == 30 and p.preferred.supports[0].chosen.bearing == b
    assert all(not v.tag.startswith("spacer") for v in parts(p, p.preferred))
    assert not p.select(32).supports[1].chosen
    for kw in (dict(code="=BAD"), dict(code="A/B"), dict(code=""), dict(shoulder_min=31),
               dict(bore=26), dict(shoulder_max=44), dict(dynamic=0)):
        with pytest.raises(ValueError):
            replace(b, **kw)
    with pytest.raises(ValueError):
        Fit(custom=CATALOG[0])


@pytest.mark.parametrize("key,limit,failure", [
    ("od", 42, "外径超限"), ("static", 9, "静载余量不足"),
    ("seat", 13, "轴颈长度不足"), ("seat", 14, "直接贴肩直径过大"),
    ("seat", 14.9, "隔圈厚度不足 0.5 mm"), ("rpm", 17001, "超过脂润滑限速")])
def test_bearing_reject(demo, key, limit, failure):
    s = Spec(seat=limit if key == "seat" else 18)
    fit = Fit(limit if key == "od" else 65, limit if key == "static" else 1.5)
    cycle = Schedule(limit if key == "rpm" else 1100, (70, 20, 10))
    p = assess(s, replace(demo.settings, duty=cycle, fit=fit))
    assert failure in p.select(30).supports[0].trials[1].failures
    with pytest.raises(ValueError):
        support(s, p.select(30).option, cycle, fit, -1)


def test_curve_and_same_section(demo):
    curve = Curve()
    assert curve.cycles(0) == inf
    assert curve.cycles(320) == approx(1e3)
    assert curve.cycles(sqrt(320*160)) == approx(10**4.5)
    assert curve.cycles(160) == approx(1e6)
    assert curve.cycles(80) == approx(1e9)
    assert curve.cycles(321) is curve.cycles(-1) is None
    with pytest.raises(ValueError):
        Curve(at_1m=320)
    fatigue = demo.preferred.fatigue
    assert len(fatigue.stations) == 4
    assert fatigue.worst.x == 80 and fatigue.worst.controlling.number == 2
    assert fatigue.worst.damage == approx(.1596930807)
    assert fatigue.extrapolated and not fatigue.issue
    for i, station in enumerate(fatigue.stations):
        assert station.damage == approx(sum(b.turns/b.cycles for b in station.blocks))
        for j, block in enumerate(station.blocks):
            data = demo.preferred.option.results[j].stations[i]
            assert block.turns == demo.settings.duty.turns*(.7, .2, .1)[j]
            assert block.corrected == approx(1.5*sqrt(data.sigma2)/(1-sqrt(3)*1.25*float(data.tau)/520))


def test_missing_radial_load_and_local_yield(demo):
    s = Spec(fy1=0, fz1=0, fy2=0, fz2=0)
    p = assess(s, example_settings(s))
    assert not p.accepted
    assert all(a.chosen is None and a.trials[0].life_h is None for a in p.select(30).supports)
    assert "无弯曲" in p.select(30).fatigue.issue
    for curve, reason in ((Curve(torsion=80), "平均"), (Curve(bending=5), "屈服"),
                          (Curve(at_1k=60, at_1m=30), "标定"), (Curve(at_1m=319.99), "外推")):
        row = assess(demo.plan.spec, replace(demo.settings, curve=curve)).select(30)
        assert row.fatigue.worst.damage is None and reason in row.fatigue.issue


@pytest.mark.parametrize("example,qty", [(Spec, 7), (drive_example, 9), (gear_example, 9)])
def test_assembly_and_volume(example, qty):
    s = example()
    p = assess(s, example_settings(s))
    items = {v.tag: v for v in parts(p, p.preferred)}
    net = volumes(p, p.preferred)
    assert len(items) == qty and set(items) == set(net)
    assert items["bearingA"].end == items["spacerA"].start
    assert items["spacerA"].end == s.seat/2
    assert items["bearingB"].start == items["spacerB"].end
    assert items["spacerB"].start == s.span-s.seat/2
    assert (items["shaft"].start, items["shaft"].end) == (-s.seat/2, s.span+s.seat/2)
    shaft = float(p.preferred.option.mass)*1e9/s.density
    hubs = 2*s.hub_width*pi/4*(p.settings.layout.hub_od**2-p.preferred.diameter**2)
    if s.key:
        assert net["shaft"] < shaft and net["hub1"] < hubs/2
        gap = (s.hub_width-s.key.length)*(hubs/2-net["hub1"])/s.hub_width
        assert net["shaft"]+2*(net["key1"]+net["hub1"]+gap) == approx(shaft+hubs)
    else:
        assert net["shaft"] == approx(shaft)
    with pytest.raises(ValueError):
        parts(p, p.select(22))


def test_assembly_limits_and_spring_limit(demo):
    s = demo.plan.spec
    assert demo.preferred.mounting.clearances == (55, 108, 55)
    for layout, phrase in ((Layout(gap=56), "间距"), (Layout(40), "壁厚"), (Layout(120), "节圆")):
        assert phrase in "".join(mounting(s, 30, layout).failures)
        assert not assess(s, replace(demo.settings, layout=layout)).accepted
    assert "底角" in "".join(mounting(replace(s, key=replace(s.key, width=20, height=1)), 30, Layout()).failures)
    soft = assess(s, replace(demo.settings, boundary=Boundary(4, 20000, 20000)))
    assert "支承柔度" in "".join(soft.select(30).failures)
    assert soft.select(30).supports == demo.preferred.supports


@pytest.mark.parametrize("n", (1, 2, 4, 8))
@pytest.mark.parametrize("left,right", ((None, None), (100000, None), (30000, 120000)))
def test_beam_energy_and_supports(demo, n, left, right):
    s = demo.plan.spec
    o = demo.preferred.option
    r = o.results[-1]
    f = simulate(s, o, r, Boundary(n, left, right))
    assert len(f.nodes) == 5*n+1 and len(f.elements) == 5*n
    assert (f.nodes[0].x, f.nodes[-1].x) == (0, s.span)
    assert f.reactions == r.reactions
    assert f.strain_energy+f.support_energy == approx(f.external_half_work)
    assert f.stress == approx(sqrt(r.equivalent2))
    assert f.nodes[2*n].twist_deg-f.nodes[3*n].twist_deg == approx(float(r.twist))
    for k, node, forces in zip((left, right), (f.nodes[0], f.nodes[-1]), f.reactions):
        assert node.displacement == approx(hypot(*forces)/k if k else 0)
    assert f.support_energy == approx(sum(hypot(*forces)**2/(2*k) for k, forces in zip((left, right), f.reactions) if k))
    vtk = beam_vtk(f).decode()
    assert f"POINT_DATA {5*n+1}" in vtk and f"CELLS {5*n} {15*n}" in vtk
    assert "twist_deg" in vtk and "end_vm_MPa" in vtk


def test_grid(demo):
    result = refine(demo)
    assert (len(result.rows), result.count, result.preferred.diameter) == (181, 117, 28.4)
    assert result.rows[62].diameter == 28.2 and result.rows[62].fatigue.issue
    assert result.preferred.fatigue.worst.damage == approx(.96340253346)
    s = replace(demo.plan.spec, diameters=(28.35, 28.75))
    assert [r.diameter for r in refine(assess(s, demo.settings)).rows] == [28.4, 28.5, 28.6, 28.7]
    assert refine(assess(replace(s, diameters=(28.31,)), demo.settings)).preferred is None
    with pytest.raises(ValueError, match="1,200"):
        refine(assess(Spec(diameters=(25, 160)), demo.settings))
