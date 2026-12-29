"""转子装配横向动力学。双平面一致质量梁、离散轮毂平动与圆柱界面切线刚度。"""
from dataclasses import dataclass
from math import cos, sin, pi, isclose, radians

import numpy as np

from rotor_contact import contacts
from rotor_cad import volumes


def beam_matrices(length, diameter, modulus, rho):
    """局部自由度为 v1, v1', v2, v2'。质量从 kg 转成 N·s²/mm。"""
    l, l2 = length, length**2
    k = modulus*(pi*diameter**4/64)/l**3*np.array([
        [12, 6*l,-12, 6*l], [6*l,4*l2,-6*l,2*l2],
        [-12,-6*l,12,-6*l], [6*l,2*l2,-6*l,4*l2]])
    m = (rho*pi*diameter**2*l/4e12)/420*np.array([
        [156,22*l,54,-13*l], [22*l,4*l2,13*l,-3*l2],
        [54,13*l,156,-22*l], [-13*l,-3*l2,-22*l,4*l2]])
    return k, m


@dataclass
class System:
    x: np.ndarray
    stations: tuple
    free: np.ndarray
    stiffness: np.ndarray
    mass: np.ndarray
    hub_kg: tuple
    shaft_kg: float

    @property
    def size(self):
        return len(self.x)*4+4

    def full(self, reduced):
        result = np.zeros((self.size, *reduced.shape[1:]), dtype=reduced.dtype)
        result[self.free] = reduced
        return result


def assemble(study, row, cfg, fits, divisions):
    """力和位移单位 N、mm。轮毂各有独立 Y、Z 平动，以接触切线耦合到轴节点。"""
    if type(divisions) is not int or divisions not in (1,2,4,8):
        raise ValueError("轴系每段可选 1、2、4、8 个单元。")
    s = study.plan.spec
    d = row.diameter
    net = volumes(study,row)
    knots = (-s.seat/2, 0, s.seat/2, s.x1, s.x2, s.span-s.seat/2, s.span, s.span+s.seat/2)
    x = np.concatenate([np.linspace(a,b,divisions,endpoint=False) for a,b in zip(knots, knots[1:])]
                       + [np.array([knots[-1]])])
    n = len(x)*4+4
    K, M = np.zeros((n,n)), np.zeros((n,n))
    density = s.density
    body = pi*d**2*(s.span-s.seat)/4
    net_body = net["shaft"]-pi*s.journal**2*s.seat/2
    if net_body <= 0:
        raise ValueError("轴身净体积无效。")
    for i, length in enumerate(np.diff(x)):
        main = 2*divisions <= i < 5*divisions
        k,m = beam_matrices(length, d if main else s.journal, s.e_mpa, density*(net_body/body if main else 1))
        for direction in (0,2):
            ix = 4*i+direction+np.array([0,1,4,5])
            K[np.ix_(ix,ix)] += k
            M[np.ix_(ix,ix)] += m
    fixed = []
    for node, stiffness in zip((divisions, 6*divisions), study.settings.boundary.stiffness):
        for i in (4*node,4*node+2):
            if stiffness is None:
                fixed.append(i)
            else:
                K[i,i] += stiffness
    stations = (3*divisions,4*divisions)
    masses = []
    for j, (node, fit, extra) in enumerate(zip(stations, fits, (cfg.mass1,cfg.mass2), strict=True)):
        tag = str(j+1)
        mass = (net["hub"+tag]+net.get("key"+tag,0))*density/1e9+extra
        masses.append(mass)
        i = n-4+2*j
        M[i,i] = M[i+1,i+1] = mass/1000
        direction = np.array([cos(fit.angle),sin(fit.angle)])
        tangent = (fit.transverse*np.eye(2)+(fit.parallel-fit.transverse)*np.outer(direction,direction))
        a = np.array([4*node,4*node+2])
        b = np.array([i,i+1])
        for ii,jj,factor in ((a,a,1),(b,b,1),(a,b,-1),(b,a,-1)):
            K[np.ix_(ii,jj)] += factor*tangent
    shaft_mass = net["shaft"]*density/1e9
    for axis in (0,2):
        shift = np.zeros(n)
        shift[axis:n-4:4] = 1
        shift[n-4+axis//2::2] = 1
        if not isclose(1000*(shift @ M @ shift), shaft_mass+sum(masses), rel_tol=1e-10):
            raise ArithmeticError("动力学质量与装配净体积不一致。")
    free = np.delete(np.arange(n),fixed)
    return System(x, stations, free, K[np.ix_(free,free)], M[np.ix_(free,free)], tuple(masses), shaft_mass)


def solve_modes(K, M):
    """对刚度、质量 Cholesky 因子组成的矩阵做 SVD，避免显式构造平方条件数问题。"""
    try:
        L = np.linalg.cholesky(K)
        Q, singular, _ = np.linalg.svd(np.linalg.solve(L,np.linalg.cholesky(M)))
        if np.min(singular) <= 0:
            raise ArithmeticError("质量或刚度矩阵病态，请核对尺寸、支承和接触参数。")
        omega = 1/singular
        phi = np.linalg.solve(L.T,Q)*omega
    except np.linalg.LinAlgError as exc:
        raise ArithmeticError("模态求解失败，请检查约束、刚度与网格。") from exc
    # 同时核对质量正交、刚度与运动方程。符号取最大平动分量为正。
    v = phi[:,:8]
    lhs = K @ v
    rhs = (M @ v)*omega[:8]**2
    residual = np.linalg.norm(lhs-rhs,axis=0)/np.maximum(np.linalg.norm(rhs,axis=0),1e-20)
    if (not np.isfinite(omega).all() or not np.isfinite(residual).all() or residual.max() > 1e-4 or
            not np.allclose(phi.T @ M @ phi, np.eye(len(omega)), rtol=1e-6, atol=2e-6)):
        raise ArithmeticError("模态残差或质量正交检查未通过，请核对网格、支承和材料单位。")
    phi *= np.sign(phi[np.argmax(abs(phi),axis=0),np.arange(len(omega))])
    return omega, phi, float(residual.max())


def excitation(system,cfg):
    """每单位角速度平方的复数力，g·mm 转 kg·m。正转从 Y 指向 Z。"""
    out = np.zeros(system.size,dtype=complex)
    for j, (value, angle) in enumerate(((cfg.unbalance1,0.),(cfg.unbalance2,cfg.phase))):
        force = 1e-6*value*np.exp(1j*radians(angle))
        i = system.size-4+2*j
        out[i:i+2] = (force,-1j*force)
    return out[system.free]


def response(system, omega, phi, cfg, rpm):
    """求解全部模态的复响应。没有对低阶模态截断。"""
    w = np.asarray(rpm)*pi/30
    denominator = omega[:,None]**2-w**2+2j*cfg.damping*omega[:,None]*w
    modal = (phi.T @ excitation(system,cfg))[:,None]*w**2/denominator
    u = system.full(phi @ modal)
    if not np.isfinite(u).all():
        raise ArithmeticError("振动结果无效。")
    return u


def amplitude(pair):
    """二维复位移的轨迹长半轴，等于周期内真实最大合位移。"""
    return np.sqrt((np.sum(abs(pair)**2,axis=0)+abs(np.sum(pair**2,axis=0)))/2)


@dataclass
class Spectrum:
    system: System
    hz: np.ndarray
    modes: np.ndarray
    residual: float
    rpm: np.ndarray
    orbit: np.ndarray
    relative: np.ndarray
    current: int
    peak: int
    speed_limit: float
    refinement: np.ndarray

    @property
    def amplitudes(self):
        return np.array([amplitude(h) for h in self.orbit])

    @property
    def limited_peak(self):
        """仅在实际扫描且未超过轴承目录限速的采样点中取峰值。"""
        end = np.searchsorted(self.rpm, self.speed_limit, side="right")
        return int(np.argmax(self.amplitudes[:, :end].max(axis=0)))


@dataclass
class Analysis:
    cfg: object
    diameter: float
    case: int
    fits: tuple
    clamps: tuple
    spectrum: Spectrum | None
    blocked: str

    def issues(self):
        for i,f in enumerate(self.fits,1):
            if f.friction_nm < f.torque_nm:
                yield f"轮毂 {i} 的摩擦传矩估算不足，需另核平键或其他传扭结构。"
        if self.blocked:
            yield self.blocked
            return
        sp = self.spectrum
        if sp.rpm[-1] > sp.speed_limit:
            yield f"扫频包含高于轴承目录限速 {sp.speed_limit:g} r/min 的理论区间，不可据此试车。"
        for i,fit in enumerate(self.fits):
            if fit.half_arc < pi:
                yield f"轮毂 {i+1} 为局部或零压接触，振动只按当前切线线性化，未模拟开合冲击。"
            elif max(sp.relative[i]) >= self.cfg.fit_um/2000-fit.offset:
                yield f"轮毂 {i+1} 在扫频范围内可能局部卸载，请复核非线性接触。"
        if sp.refinement.max() > .02:
            yield "前四阶频率在相邻网格间的变化超过 2%，请继续核对离散误差。"


def analyze(study,row,case,cfg):
    fits, ends = contacts(study,row,case,cfg)
    reason = []
    for end in ends:
        if not end.compression:
            reason.append(f"{end.side} 端无剩余夹紧力")
    if any(f.transverse <= 0 for f in fits):
        reason.append("存在游离轮毂")
    if reason:
        return Analysis(cfg,row.diameter,case,fits,ends,None,"，".join(reason)+"，暂停模态与振动计算。")
    speed = study.settings.duty.rpm
    if cfg.stop_rpm < speed:
        raise ValueError("扫频终点须不低于当前工作转速。")
    n = study.settings.boundary.divisions
    system = assemble(study,row,cfg,fits,n)
    omega, phi, residual = solve_modes(system.stiffness,system.mass)
    hz = omega/(2*pi)
    other = assemble(study,row,cfg,fits,n*2 if n < 8 else 4)
    test = solve_modes(other.stiffness,other.mass)[0]
    change = abs(omega[:4]/test[:4]-1)
    # 等间隔扫频再补上工作点、同步交点与阻尼带附近的样本点。
    limit = min(side.chosen.bearing.grease_rpm for side in row.supports)
    rpm = list(np.linspace(0,cfg.stop_rpm,401))+[speed, min(limit, cfg.stop_rpm)]
    for center in hz*60:
        if center > cfg.stop_rpm*1.1:
            break
        rpm.extend(x for x in center*(1+cfg.damping*np.linspace(-2,2,41)) if 0 < x <= cfg.stop_rpm)
    rpm = np.unique(rpm)
    u = response(system,omega,phi,cfg,rpm)
    orbit = u[-4:].reshape(2,2,-1)
    relative = np.array([amplitude(orbit[j]-u[[4*ix,4*ix+2]]) for j,ix in enumerate(system.stations)])
    peak = int(np.argmax(np.max([amplitude(h) for h in orbit],axis=0)))
    sweep = Spectrum(system,hz,system.full(phi[:,:8]),residual,rpm,orbit,relative,
                     int(np.searchsorted(rpm,speed)),peak,limit,change)
    return Analysis(cfg,row.diameter,case,fits,ends,sweep,"")
