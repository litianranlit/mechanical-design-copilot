"""交叉验证热接触和旋转系统。独立使用节点力、相似律、广义特征方程和直接频域求解。"""
import argparse
from collections import Counter
from dataclasses import replace
from math import pi
from random import Random

import numpy as np
from scipy.linalg import eigh

from rotor import assess, example_settings
from rotor_contact import Setup, contacts
from rotor_critical import build_rotor, crossings, forced, frequencies
from rotor_dynamics import excitation
from rotor_options import Options
from rotor_thermal import LocalModel
from shaft import Spec, drive_example, gear_example


def same(x,y,name,atol=1e-7,rtol=2e-5):
    if not np.allclose(x,y,atol=atol,rtol=rtol):
        raise ArithmeticError(name)


def check_heat(seed,level):
    rng = Random(seed)
    d = rng.choice([28,30,32,35,38,40])
    s = Spec(hub_width=rng.choice([28,30,32,36]))
    cfg = Options(level=level,ambient=rng.uniform(10,40),expansion=rng.uniform(5,20),
                  transfer=rng.uniform(800,8000),conductivity=rng.uniform(25,65))
    k = 10**rng.uniform(2.5,4.5)
    model = LocalModel(s,d,60,cfg,k)
    power = rng.uniform(0,120)
    loads = np.array([rng.uniform(-2200,2200),rng.uniform(-2200,2200)])
    fit = rng.uniform(-50,40)
    h = model.solve(loads,fit,power)
    p = h.pair
    same(p.area.sum(),pi*d*s.hub_width,"节点总面积")
    same(h.ends+h.convection,power,"能量")
    same(p.normals.T@(p.area*h.pressure),-loads,"合力")
    diff = h.displacement[p.inside,1:]-h.displacement[p.outside,1:]
    delta = np.sum(diff*p.normals,axis=1)+fit/2000
    same(k*np.maximum(delta,0),h.pressure,"压强",atol=2e-6)
    same(np.maximum(-delta,0),h.opening,"间隙")
    # 长度乘 2，法向刚度密度与膜系数减半，发热量乘 2，合力乘 4。
    other = LocalModel(replace(s,hub_width=s.hub_width*2),2*d,120,
                       replace(cfg,transfer=cfg.transfer/2,film=cfg.film/2),k/2)
    result = other.solve(4*loads,2*fit,power*2)
    for x,y,name in ((h.temperature,result.temperature,"温度场"),(h.pressure,result.pressure,"压力场"),
                     (h.displacement*2,result.displacement,"三维位移"),(h.stress,result.stress,"三维应力")):
        same(x,y,name,atol=1.e-6)
    # 热源、几何和材料对于 X 轴的 90 度旋转对称。
    turned = model.solve((-loads[1],loads[0]),fit,power)
    rotated = np.roll(h.pressure.reshape(-1,4*level),level,axis=1)
    same(rotated.ravel(),turned.pressure,"四分之一转压强",atol=2e-6)
    return Counter(fields=3,node_pairs=3*p.count,partial=int(h.fraction<.999999))


def check_spin(seed,level):
    rng = Random(seed)
    s = rng.choice((gear_example,drive_example,Spec))()
    settings = example_settings(s)
    boundary = replace(settings.boundary,divisions=level,left=rng.choice([None,150000]),right=rng.choice([None,120000]))
    study = assess(s,replace(settings,boundary=boundary))
    row = rng.choice(study.accepted)
    cfg = Setup(fit_um=rng.uniform(-50,35),phase=rng.uniform(-180,180),
                mass1=rng.uniform(0,3),mass2=rng.uniform(0,3),damping=rng.uniform(.003,.1))
    fits,_ = contacts(study,row,rng.randint(1,len(s.combos)),cfg)
    rotor = build_rotor(study,row,cfg,fits)
    K,M,G = rotor.system.stiffness,rotor.mass,rotor.gyro
    same(G,-G.T,"反对称")
    roots = crossings(rotor)
    # 原坐标，直接求 (M−iG)q = λ Kq，与模态投影的交点逐一对照。
    inverse = eigh(M-1j*G,K,eigvals_only=True,driver="gvd")[-8:][::-1]
    same([v.rpm for v in roots],30/pi/np.sqrt(inverse),"正同步交点",rtol=2.e-5)
    hit = rng.choice(roots[:4])
    values = frequencies(rotor,hit.rpm)
    same(min(abs(values*60-hit.rpm))/hit.rpm,0.,"坎贝尔交点",atol=1.e-7)
    # 工作点和交点各复核一次，用真实周期位移椭圆的奇异值取幅值。
    V = M@rotor.basis
    C = (V*(2*cfg.damping*rotor.omega))@V.T
    for speed in (settings.duty.rpm,hit.rpm):
        w = speed*pi/30
        u = np.linalg.solve(K-w*w*M+1j*w*(C+w*G),excitation(rotor.system,cfg)*w*w)
        orbits = u[-4:].reshape(2,2)
        direct = [np.linalg.svd(np.column_stack([v.real,v.imag]),compute_uv=False)[0]*1000 for v in orbits]
        same(direct,forced(rotor,cfg,speed),"直接刚度响应",rtol=1.e-4,atol=1.e-6)
    return Counter(roots=8,orbits=4,intersections=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=("heat","spin"))
    ap.add_argument("--level",type=int,default=4)
    ap.add_argument("--seed",type=int,default=172000000)
    ap.add_argument("--cases",type=int,default=10)
    args = ap.parse_args()
    heat = args.mode=="heat"
    if args.level not in ((2,4,6) if heat else (1,2,4,8)) or args.cases<1:
        ap.error("请检查网格等级和样本数。")
    total = Counter()
    for i in range(args.cases):
        seed = args.seed+i
        try:
            total.update((check_heat if heat else check_spin)(seed,args.level))
        except Exception as exc:
            raise ArithmeticError(f"复现 {args.mode} --level {args.level} --seed {seed} --cases 1") from exc
        if i%250==249:
            print(i+1,total,flush=True)
    print(args.mode,args.level,args.seed,args.cases,"核对通过",total,flush=True)


if __name__=="__main__":
    main()
