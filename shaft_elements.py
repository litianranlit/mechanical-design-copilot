"""用双平面 Euler–Bernoulli 梁单元和扭转单元独立复核所选传动轴。

只读取几何、物性和组合系数，采用 m、N、Pa。组装刚度时不调用选型求解器、
单位力法、反力公式或精细搜索。仅在最后生成对照表时读取原计算结果。
"""
from dataclasses import dataclass
from fractions import Fraction
from math import sqrt


def q(v):
    return Fraction(str(v))


PI = q("3.14159265358979323846264338327950288419716939937510582097494459")


def _mul(mat,vec):
    return [sum(a*b for a,b in zip(row,vec,strict=True)) for row in mat]


def _constrained(elements,force,restrained):
    """按单元自由度累加。约束处为零，解自由节点，再用完整矩阵回算约束力。"""
    size = len(force)
    K = [[Fraction(0)]*size for _ in range(size)]
    for ids,k in elements:
        for i,a in enumerate(ids):
            for j,b in enumerate(ids):
                K[a][b]+=k[i][j]
    free = [i for i in range(size) if i not in restrained]
    A = [[K[i][j] for j in free]+[force[i]] for i in free]
    # 约束刚体运动后为对称正定矩阵，用有理数直接消元。
    for i,row in enumerate(A):
        if row[i]<=0:
            raise ArithmeticError("复核模型缺少约束或单元刚度无效。")
        for target in A[i+1:]:
            if not target[i]:
                continue
            multiple = target[i]/row[i]
            for j in range(i,len(row)):
                target[j]-=multiple*row[j]
    u = [Fraction(0)]*size
    for i in reversed(range(len(free))):
        tail = sum(A[i][j]*u[free[j]] for j in range(i+1,len(free)))
        u[free[i]] = (A[i][-1]-tail)/A[i][i]
    residual = [a-b for a,b in zip(_mul(K,u),force,strict=True)]
    if any(residual[i] for i in free):
        raise ArithmeticError("复核模型的自由节点不平衡。")
    end_forces = [_mul(k,[u[i] for i in ids]) for ids,k in elements]
    return u,residual,end_forces


def _matrices(nodes,radii,E,G):
    bending,twisting = [],[]
    for i,r in enumerate(radii):
        L=nodes[i+1]-nodes[i]
        I=PI*r**4/4
        scale=E*I/L**3
        coeffs=((12,6*L,-12,6*L),(6*L,4*L*L,-6*L,2*L*L),
                (-12,-6*L,12,-6*L),(6*L,2*L*L,-6*L,4*L*L))
        bending.append((range(2*i,2*i+4),[[scale*v for v in row] for row in coeffs]))
        k=2*G*I/L
        twisting.append(((i,i+1),((k,-k),(-k,k))))
    return bending,twisting


@dataclass(frozen=True)
class Solution:
    reactions: tuple
    movements: tuple
    twist_deg: Fraction
    equivalent2_mpa: Fraction


def solve(spec,D,number):
    if D not in spec.diameters or type(number) is not int or not 1<=number<=len(spec.combos):
        raise ValueError("请核对候选直径和组合编号。")
    L,a,b = (q(v)/1000 for v in (spec.span,spec.x1,spec.x2))
    end=q(spec.seat)/2000
    nodes=(0,end,a,b,L-end,L)
    radii=[q(d)/2000 for d in (spec.journal,D,D,D,spec.journal)]
    E=q(spec.e_mpa)*10**6
    G=E/(2+2*q(spec.poisson))
    bend,twist=_matrices(nodes,radii,E,G)
    case=spec.combos[number-1]

    def plane(f1,f2):
        loads=[0]*12
        loads[4]=f1
        loads[6]=f2
        return _constrained(bend,loads,{0,10})

    if spec.drive:
        power=q(spec.drive.power_kw)*1000
        speed=q(spec.drive.rpm)/60
        base=power/(2*PI*speed)
    else:
        base=q(spec.torque_nm)
    T=q(case.torque)*base
    if spec.gears:
        # 在每个节圆的接触点独立列绕轴力矩和径向平衡方程，长度单位 m。
        def gear_force(moment,diameter,side):
            radius=q(diameter)/2000
            ft=moment/radius
            fr=abs(ft)*spec.gears.slope
            return {"+Y":(-fr,ft),"-Y":(fr,-ft),"+Z":(-ft,-fr),"-Z":(ft,fr)}[side]
        g=spec.gears
        y1,z1=gear_force(T,g.pitch1,g.side1)
        y2,z2=gear_force(-T,g.pitch2,g.side2)
    else:
        y1,z1=(q(case.first)*q(x) for x in (spec.fy1,spec.fz1))
        y2,z2=(q(case.second)*q(x) for x in (spec.fy2,spec.fz2))
    uy,ry,my=plane(y1,y2)
    uz,rz,mz=plane(z1,z2)
    # 角位移零点只用于消除自由刚体转动，不可产生净约束扭矩。
    phi,torque_reaction,torques=_constrained(twist,[0,0,T,-T,0,0],{0})
    if any(torque_reaction):
        raise ArithmeticError("扭矩对未平衡。")
    max_vm2=0
    for i,r in enumerate(radii):
        W=PI*r**3/4
        for side in (0,1):
            idx=1+2*side
            normal2=(my[i][idx]**2+mz[i][idx]**2)/W**2
            shear=torques[i][side]/(2*W)
            max_vm2=max(max_vm2,normal2+3*shear*shear)
    return Solution(tuple((ry[i],rz[i]) for i in (0,10)),
                    tuple((uy[i]*1000,uz[i]*1000) for i in (4,6)),
                    (phi[2]-phi[3])*180/PI,max_vm2/10**12)


def compare(s,option,result):
    other=solve(s,option.diameter,result.number)
    rows=[]
    for kind,labels,unit,actual,reference in (
        ("轴承",("A","B"),"N",result.reactions,other.reactions),
        ("轮毂",("1","2"),"mm",result.moves,other.movements)):
        for label,uv,xy in zip(labels,actual,reference,strict=True):
            for direction,v,value in zip(("Y","Z"),uv,xy,strict=True):
                rows.append((f"{kind} {label} · {direction} ({unit})",v,value))
    rows.append(("相对扭角 (°)",result.twist,other.twist_deg))
    rows.append(("峰值等效应力 (MPa)",sqrt(result.equivalent2),sqrt(other.equivalent2_mpa)))
    return rows


def matching(a,b):
    return abs(a-b)<=max(abs(a),abs(b),1)*1e-12


def verify_rows(spec,option,result):
    rows = compare(spec,option,result)
    for label,a,b in rows:
        if not matching(a,b):
            raise ValueError(f"{label} 的梁单元复核存在差异，请检查模型。")
    return rows


if __name__=="__main__":
    from pathlib import Path
    import argparse
    from shaft_report import verify
    parser=argparse.ArgumentParser(description="复算核算单并用梁单元独立逐项复核所有直径与组合")
    parser.add_argument("file",type=Path)
    args=parser.parse_args()
    try:
        with args.file.open("rb") as f:
            p,_,_=verify(f.read(1024*1024+1))
        count=sum(len(verify_rows(p.spec,o,r)) for o in p.options for r in o.results)
        print(f"梁单元复核通过，共 {count} 个数值。")
    except (ValueError,OSError,ArithmeticError) as exc:
        parser.error(str(exc))
