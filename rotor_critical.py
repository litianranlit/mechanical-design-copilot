"""带轮毂盘陀螺矩阵的临界转速。约定 X 为轴向，正向涡动从 +Y 到 +Z。"""
from dataclasses import dataclass
from math import pi

import numpy as np

from rotor_contact import contacts
from rotor_dynamics import assemble, solve_modes, excitation, amplitude


@dataclass
class Rotor:
    system: object
    mass: np.ndarray
    gyro: np.ndarray
    omega: np.ndarray
    basis: np.ndarray
    modal_gyro: np.ndarray


@dataclass
class Crossing:
    rpm: float
    whirl: str
    residual: float


@dataclass
class Critical:
    rpm: np.ndarray
    hz: np.ndarray
    roots: tuple
    nearest: Crossing
    separation: float
    current: float
    limit: float
    amplitudes: tuple
    rest: tuple


def build_rotor(study,row,motion,fits):
    spec = study.plan.spec
    system = assemble(study,row,motion,fits,study.settings.boundary.divisions)
    mass = system.mass.copy()
    gyro = np.zeros_like(mass)
    # 轮毂的横移由接触连接，倾角跟随轴斜率。键、附加质量随同一等效圆环。
    for node,kg in zip(system.stations,system.hub_kg,strict=True):
        R, r = study.settings.layout.hub_od/2, row.diameter/2
        polar = kg*(R**2+r**2)/2000
        diametral = polar/2+kg*spec.hub_width**2/12000
        y,z = np.searchsorted(system.free,[node*4+1,node*4+3])
        mass[y,y] += diametral
        mass[z,z] += diametral
        gyro[y,z],gyro[z,y] = polar,-polar
    omega, basis, _ = solve_modes(system.stiffness,mass)
    projected = basis.T@gyro@basis
    return Rotor(system,mass,gyro,omega,basis,(projected-projected.T)/2)


def whirl(shape):
    """用两轮毂轨迹有向面积判别方向，退化或混合时保留不确定性。"""
    yz = shape[-4:].reshape(2,2)
    power = np.sum(abs(yz)**2,axis=1)
    marker = -2*np.imag(yz[:,0].conj()*yz[:,1])
    signs = set(np.sign(marker[abs(marker)>max(power)*1e-6]))
    return "正向" if signs=={1} else "反向" if signs=={-1} else "混合或直线"


def crossings(rotor):
    # 同步条件 ω=Ω。D²a=Ω²(I−iGm)a。以 Da 为未知量解厄米特特征问题，避免求非正定质量逆。
    d = rotor.omega
    scaled = (np.eye(len(d))-1j*rotor.modal_gyro)/d[:,None]/d[None,:]
    values,vectors = np.linalg.eigh(scaled)
    roots = []
    for value,vector in zip(values[::-1],vectors.T[::-1]):
        if value <= 0:
            break
        omega = 1/np.sqrt(value)
        q = rotor.basis@(vector/d)
        kq = rotor.system.stiffness@q
        mq = omega**2*((rotor.mass-1j*rotor.gyro)@q)
        residual = np.linalg.norm(kq-mq)/max(1.e-20,np.linalg.norm(mq))
        if not np.isfinite(residual) or residual>1e-4:
            raise ArithmeticError("临界转速方程残差过大，请调整网格或核对支承。")
        roots.append(Crossing(float(omega*30/pi),whirl(rotor.system.full(q)),float(residual)))
        if len(roots)==8:
            break
    if len(roots)<8:
        raise ArithmeticError("缺少足够的正临界转速。")
    return tuple(roots)


def frequencies(rotor,rpm):
    """厄米特状态矩阵 i[[0,D],[-D,-ΩGm]] 的正特征值，按频率升序。"""
    n = len(rotor.omega)
    if rpm==0:
        return rotor.omega[:8]/(2*pi)
    # 直接组装其逆，最大正特征值对应最低频率，减轻高频引起的舍入误差。
    inv = 1/rotor.omega
    H = np.zeros((2*n,2*n),dtype=complex)
    H[:n,:n] = 1j*(rpm*pi/30)*inv[:,None]*rotor.modal_gyro*inv[None,:]
    idx = np.arange(n)
    H[idx,n+idx] = 1j*inv
    H[n+idx,idx] = -1j*inv
    values = np.linalg.eigvalsh(H)[-8:][::-1]
    if not np.isfinite(values).all() or values.min()<=0:
        raise ArithmeticError("涡动频率求解失败。")
    return 1/(2*pi*values)


def forced(rotor,motion,rpm):
    w = rpm*pi/30
    d = rotor.omega
    left = np.diag(d*d-w*w+2j*motion.damping*w*d) + 1j*w*w*rotor.modal_gyro
    right = rotor.basis.T@excitation(rotor.system,motion)*w*w
    try:
        sol = np.linalg.solve(left,right)
    except np.linalg.LinAlgError as exc:
        raise ArithmeticError("工作点响应求解失败。") from exc
    if not np.isfinite(sol).all() or np.linalg.norm(left@sol-right)>1.e-7*max(1,np.linalg.norm(right)):
        raise ArithmeticError("工作点响应残差过大。")
    u = rotor.system.full(rotor.basis@sol)[-4:].reshape(2,2)
    return tuple(float(amplitude(v)*1000) for v in u)


def critical(study,row,case,motion,*,curve=True):
    fits,ends = contacts(study,row,case,motion)
    if any(c.compression<=0 for c in ends) or any(f.transverse<=0 for f in fits):
        raise ValueError("端面失去夹紧或轮毂游离，暂停临界转速分析。")
    work = study.settings.duty.rpm
    if motion.stop_rpm<work:
        raise ValueError("扫描终点须不低于工作转速。")
    rotor = build_rotor(study,row,motion,fits)
    roots = crossings(rotor)
    nearest = min(roots,key=lambda h:abs(h.rpm-work))
    if work>=roots[-1].rpm:
        raise ValueError("工作转速已达到或超过第八个交点，需扩大模态范围。")
    margin = 100*abs(nearest.rpm-work)/work
    limit = min(side.chosen.bearing.grease_rpm for side in row.supports)
    points = [work]
    if curve:
        points += list(np.linspace(0,motion.stop_rpm,41))
        points.extend(h.rpm for h in roots if h.rpm<=motion.stop_rpm)
    rpm = np.unique(points)
    hz = np.array([frequencies(rotor,v) for v in rpm]) if curve else np.empty((0,8))
    return Critical(rpm,hz,roots,nearest,margin,work,limit,forced(rotor,motion,work),
                    tuple(rotor.omega[:8]/(2*pi)))
