"""可选依赖的实体单元补丁试验、整轴验证和 STEP 回读。"""
import csv
from dataclasses import replace
from math import pi, sin, sqrt

import pytest

from rotor import assess, example_settings
from rotor_fem import Boundary
from rotor_review import Check, compare, findings, comparison_csv
from shaft import gear_example, Spec, Factors, design


def test_check_both_signs():
    a = Check(30, 4, 2, .1, .15, .15, .2, -.25, .25)
    assert not a.issue
    b = replace(a, level=6, solid=.15001, solid_angle=-.251)
    assert b.issue == "位移超限、扭角超限"
    assert "网格判定有差异" in next(findings((a, b)))
    data = list(csv.reader(comparison_csv((a, b)).decode("utf-8-sig").splitlines()))
    assert len(data) == 3 and data[-1][-1] == b.issue


@pytest.fixture(scope="module")
def solid():
    pytest.importorskip("scipy")
    import rotor_solid
    return rotor_solid


def test_hex_patch_and_rigid_modes(solid):
    import numpy as np
    nodes = (solid.NATURAL @ np.array([[1, .1, 0], [0, 3, .25], [0, 0, 2]]))[None]+[17, -4, 23]
    grad = np.array([[.11, -.3, .1], [.04, -.09, 0], [.06, .4, -.05]])
    displacement = nodes @ grad + [3, 9, -7]
    wanted = np.array([.11, -.09, -.05, -.26, .4, .16])
    mat = solid.elasticity(200000, .3)
    for loc in solid.NATURAL/sqrt(3):
        B, det = solid.strain_matrix(nodes, loc)
        assert det[0] == pytest.approx(6)
        assert np.allclose(B[0] @ displacement.ravel(), wanted)
    stiffness, volume = solid.element_stiffness(nodes, mat)
    assert volume[0] == pytest.approx(48)
    K = stiffness[0]
    assert np.allclose(K, K.T)
    eigen = np.linalg.eigvalsh(K)
    assert np.abs(eigen[:6]).max() < 1e-8 and eigen[6] > 1
    u = displacement.ravel()
    assert u @ K @ u == pytest.approx(48*(wanted @ mat @ wanted))
    with pytest.raises(ArithmeticError):
        solid.element_stiffness(-nodes, mat)
    assert solid.equivalent(np.array([[0,0,0,3,0,0], [5,5,5,0,0,0], [4,0,0,0,0,0]])) == pytest.approx([sqrt(27),0,4])


def test_batch_reuses_matrix_and_checks_every_case(solid, monkeypatch):
    import numpy as np
    s = gear_example()
    p = assess(s, example_settings(s))
    lu, calls = solid.splu, []
    def counted(*a, **kw):
        calls.append(1)
        return lu(*a, **kw)
    monkeypatch.setattr(solid, "splu", counted)
    fields, reviews = compare(p, p.preferred, 2)
    assert calls == [1] and len(fields) == len(s.combos)
    assert all(f.grid is fields[0].grid for f in fields)
    assert fields[1].motion == pytest.approx(.13703579, rel=1e-5)
    assert all(not c.issue for c in reviews)
    o = p.preferred.option
    angle = pi/4
    for field, r in zip(fields, o.results):
        assert field.volume == pytest.approx(float(o.mass)*1e9/s.density*sin(angle)/angle)
        assert np.allclose(field.reactions, np.asarray(r.reactions, float))
        work = np.dot(np.asarray(r.actions[:4], float), field.hubs.ravel()) + float(r.actions[4])*field.twist*pi/180
        assert 2*field.energy == pytest.approx(work)
        assert field.residual < 1e-7
    assert np.allclose(fields[1].disp, 1.6*fields[0].disp)
    assert fields[2].twist == pytest.approx(-fields[1].twist)
    single = solid.simulate_solid(s, o, o.results[2], Boundary(), 2)
    assert np.allclose(single.disp, fields[2].disp)
    vtk = single.vtk().decode()
    assert f"POINT_DATA {len(single.grid.xyz)}" in vtk and "CELL_DATA 648" in vtk and "center_vm_MPa" in vtk


def test_load_reversal_and_radial_supports(solid):
    import numpy as np
    s = Spec(diameters=(30,), combos=(Factors(), Factors(-1, -1, -1)))
    o, = design(s).options
    a, b = solid.simulate_cases(s, o, Boundary(left=100000, right=123000), 2)
    assert np.allclose(a.disp, -b.disp) and np.allclose(a.vm, b.vm)
    assert a.energy == pytest.approx(b.energy)
    for ids, load, k in zip((a.grid.planes[0], a.grid.planes[-1]), a.reactions, (100000,123000)):
        assert np.allclose(a.disp[ids,1:].mean(axis=0), -load/k)
    assert len(a.grid.surface()) > 0


def test_reject_invalid_mesh_and_stale_case(solid):
    s = Spec(diameters=(30,))
    o, = design(s).options
    with pytest.raises(ValueError):
        solid.simulate_solid(replace(s, torque_nm=40), o, o.results[0], Boundary(), 2)
    for item, d, level in ((s, 30, 5), (s, 29, 4), (replace(s, poisson=.49), 30, 4),
                           (replace(s, span=1e4), 30, 2), (replace(s, diameters=(20.03,)), 20.03, 2)):
        with pytest.raises(ValueError):
            solid.mesh(item, d, level)


def test_eccentric_plane_conserves_moment(solid):
    import numpy as np
    from types import SimpleNamespace
    coords = np.array([[4., -4, -3], [4, -1, 2], [4, 1, -2], [4, 3, 1], [4, 3, -2]])
    matrix = solid.coupling(SimpleNamespace(xyz=coords), np.arange(len(coords)))
    loads = (matrix.T @ [0., 500, -320, 700]).reshape(-1, 3)
    assert loads.sum(axis=0) == pytest.approx([0, 500, -320])
    assert np.cross(coords, loads).sum(axis=0) == pytest.approx([700, 1280, 2000])
    displacement = [0, 1, 3] + np.cross([.05, 0, 0], coords)
    assert matrix @ displacement.ravel() == pytest.approx([0, 1, 3, .05])


def test_quadratic_tetra_patch(solid):
    import numpy as np
    import rotor_tetra as tet
    points = np.array([[1., 2, 0], [3, 3, 0], [1, 5, .5], [1, 2, 4]])
    nodes = np.vstack((points, points[tet.EDGES].mean(axis=1)))
    material = solid.elasticity(210000, .3)
    grad, v = tet.geometry(nodes[None])
    assert v[0] == pytest.approx(4)
    x, y, z = nodes.T
    u = np.column_stack((x*x+y, 3*y*z, -z*z+2*x))
    integral = 0.
    for loc in tet.GAUSS:
        a, b, c = loc @ points
        exact = np.array([2*a, 3*c, -2*c, 1, 3*b, 2])
        assert (tet.strain(grad, loc)[0] @ u.ravel()) == pytest.approx(exact)
        integral += exact @ material @ exact
    K, _ = tet.stiffness(nodes[None], material)
    assert u.ravel() @ K[0] @ u.ravel() == pytest.approx(integral)
    eigen = np.linalg.eigvalsh(K[0])
    assert np.abs(eigen[:6]).max() < 1e-7 and eigen[6] > 1
    with pytest.raises(ArithmeticError):
        tet.geometry(-nodes[None])


def test_keyseat_with_quadratic_tetrahedra(solid):
    pytest.importorskip("gmsh")
    import numpy as np
    from rotor_review import TETRA
    from rotor_cad import volumes
    from rotor_tetra import simulate
    s = gear_example()
    p = assess(s, example_settings(s))
    r = p.preferred
    with pytest.raises(ValueError):
        simulate(p, p.select(28))
    fields, checks = compare(p, r, TETRA[1])
    assert len(fields) == len(checks) == 3 and not any(c.issue for c in checks)
    f = fields[1]
    assert .95 < f.volume/volumes(p,r)["shaft"] < 1
    assert np.allclose(f.disp, 1.6*fields[0].disp)
    assert .115 < f.motion < .135 and .135 < f.twist < .16 and f.residual < 1e-7
    assert len(list(f.grid.triangles())) > 1000
    assert b"\n24\n24\n" in f.vtk()
    for center in (s.x1, s.x2):
        x, y, z = f.grid.xyz.T
        inside = ((abs(x-center) < s.key.length/2-.001) & (abs(y) < s.key.width/2-.001) &
                  (z > (r.diameter-s.key.height)/2+.001))
        assert not np.any(inside)


def test_step_readback_and_meshing(tmp_path):
    gmsh = pytest.importorskip("gmsh")
    from rotor_cad import build
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.NumThreads",1)
        gmsh.option.setNumber("General.Terminal",0)
        for s, n in ((Spec(),7), (gear_example(),9)):
            p = assess(s, example_settings(s))
            path = tmp_path/f"checked{n}.step"
            assert build(gmsh, p, p.preferred, path, True) == n
            assert len(gmsh.model.getEntities(3)) == n
            assert path.read_bytes().startswith(b"ISO-10303-21;")
    finally:
        gmsh.finalize()


def test_optional_cli(tmp_path, solid, capsys):
    pytest.importorskip("gmsh")
    from rotor_cli import main
    table, step, vtk = [tmp_path/("model."+suffix) for suffix in ("csv","step","vtk")]
    assert main(["--confirm", "--case", "3", "--solid", "2", "--comparison", str(table),
                 "--step", str(step), "--vtk", str(vtk)]) == 0
    assert len(table.read_text(encoding="utf-8-sig").splitlines()) == 4
    assert b"MANIFOLD_SOLID_BREP" in step.read_bytes() and b"center_vm_MPa" in vtk.read_bytes()
    assert "组合 3" in capsys.readouterr().out
