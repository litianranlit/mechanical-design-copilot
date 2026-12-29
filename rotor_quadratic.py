"""带精确圆弧的有理二次六面体。局部坐标依次为径向、周向和轴向。"""
from dataclasses import replace
from itertools import product
from math import cos,pi,sin

import numpy as np

from rotor_solid import NATURAL, strain_from_grad


# 先保留八个角点，后接共边、共面和体内节点。
NODES = np.array([*map(tuple,NATURAL),*(p for p in product((-1,0,1),repeat=3) if 0 in p)])
INDEX = {tuple(q):i for i,q in enumerate(NODES)}
CHILDREN = np.array([[INDEX[tuple((p+q)/2)] for q in NATURAL] for p in NATURAL])
GAUSS,WEIGHT = np.polynomial.legendre.leggauss(3)
RULE = tuple((GAUSS[list(ix)],float(WEIGHT[list(ix)].prod())) for ix in product(range(3),repeat=3))


def lagrange(t):
    return np.array([t*(t-1)/2,1-t*t,t*(t+1)/2])


def basis(q,weights):
    """二次张量积形函数的有理化与商法则导数，权重按单元和节点排列。"""
    ix = (NODES+1).astype(int)
    l = np.stack([lagrange(t)[ix[:,k]] for k,t in enumerate(q)],axis=1)
    d = np.stack([np.array([t-.5,-2*t,t+.5])[ix[:,k]] for k,t in enumerate(q)],axis=1)
    numer = weights*l.prod(axis=1)
    grad = weights[:,:,None]*(d*l[:,[1,2,0]]*l[:,[2,0,1]])
    total = numer.sum(axis=1,keepdims=True)
    if not np.all(total>0):
        raise ArithmeticError("二次几何映射的权重异常。")
    shape = numer/total
    return shape,(grad-shape[:,:,None]*grad.sum(axis=1,keepdims=True))/total[:,:,None]


def integrate(model):
    g = model.grid
    points,weights = g.xyz[g.cells],model.weights[g.cells]
    B,volumes,values,locations = [],[],[],[]
    for q,w in RULE:
        shape,dn = basis(q,weights)
        jac = points.transpose(0,2,1)@dn
        det = np.linalg.det(jac)
        if not np.all(np.isfinite(det)) or not np.all(det>0):
            raise ArithmeticError("二次单元出现无效映射，请检查截面比例和网格。")
        B.append(strain_from_grad(dn@np.linalg.inv(jac)))
        values.append(shape)
        volumes.append(w*det)
        locations.append(np.einsum("ei,eij->ej",shape,points))
    model.gauss_xyz = np.stack(locations)
    return np.stack(B),np.stack(volumes),np.stack(values)


def enrich(grid,radial,ring):
    """从原八节点拓扑构造二次节点。共享面以角点编号识别，配合面保留双侧节点。"""
    if len(grid.cells)>2600:
        raise ValueError("二次网格超过 2600 单元预算。请减少加密轮数。")
    xyz = list(grid.xyz)
    weights = [1.]*len(xyz)
    shared = {}
    cells = np.empty((len(grid.cells),27),dtype=np.int32)
    cells[:,:8] = grid.cells
    h = pi/ring
    mid_weight = (1+cos(h))/2
    # b=0 时的圆弧中点在圆上。投影前的齐次权重为 (1+cos(h))/2。
    # 两个同心弧之间作齐次线性插值，方芯边界保留直线及单位权重。
    for k,(a,b,c) in enumerate(NODES[8:],8):
        ix = np.flatnonzero(np.all((NATURAL==NODES[k])|(NODES[k]==0),axis=1))
        ids = grid.cells[:,ix]
        pts = grid.xyz[ids]
        loc = pts.mean(axis=1)
        w = np.ones(len(ids))
        if b==0:
            sides = (-1,1) if a==0 else (a,)
            homogeneous = np.zeros_like(loc)
            den = np.zeros_like(w)
            for side in sides:
                middle = pts[:,NATURAL[ix,0]==side].mean(axis=1)
                tag = radial[:,0]
                fraction = radial[:,1 if side==-1 else 2]
                curved = (tag>0)|((tag==0)&(fraction==1.))
                middle[curved,1:] /= cos(h)
                sw = np.where(curved,mid_weight,1.)
                homogeneous += middle*sw[:,None]
                den += sw
            loc,w = homogeneous/den[:,None],den/len(sides)
        for i,key in enumerate(map(tuple,np.sort(ids,axis=1))):
            j = shared.get(key)
            if j is None:
                j = shared[key] = len(xyz)
                xyz.append(loc[i])
                weights.append(w[i])
            elif abs(weights[j]-w[i])>1.e-12 or np.max(abs(xyz[j]-loc[i]))>1.e-8:
                raise ArithmeticError("二次网格共用边或面的几何不一致。")
            cells[i,k] = j
    if len(xyz)>23200:
        raise ValueError("二次网格超过 23200 节点预算，请减少加密轮数。")
    return replace(grid,xyz=np.asarray(xyz),cells=cells),np.asarray(weights),shared


def patch(corners,grid,shared,radius):
    """周向周期、轴向非均匀的二次圆柱面。对弧长积分，对轴向使用辛普森权重。"""
    count,ring = corners.shape
    ids = np.empty((count*2-1,2*ring),dtype=np.int32)
    ids[::2,::2] = corners
    for i in range(count):
        for j in range(ring):
            a,b = corners[i,j],corners[i,(j+1)%ring]
            ids[2*i,2*j+1] = shared[tuple(sorted((a,b)))]
            if i+1<count:
                c,d = corners[i+1,j],corners[i+1,(j+1)%ring]
                ids[2*i+1,2*j] = shared[tuple(sorted((a,c)))]
                ids[2*i+1,2*j+1] = shared[tuple(sorted((a,b,c,d)))]
    x = grid.xyz[corners[:,0],0]
    h = np.diff(x)
    axial = np.empty(len(ids))
    axial[::2] = (np.r_[0.,h]+np.r_[h,0.])/6
    axial[1::2] = 2*h/3
    half = pi/ring
    w = np.array([1.,(1+cos(half))/2,1.])
    arc = np.zeros(3)
    for t,v in zip(*np.polynomial.legendre.leggauss(8)):
        num = lagrange(t)*w
        arc += v*num*sin(half)/(num.sum()**2)
    periodic = radius*np.tile([arc[0]+arc[2],arc[1]],ring)
    area = (axial[:,None]*periodic).ravel()
    if np.min(area)<=0 or not np.isclose(area.sum(),2*pi*radius*(x[-1]-x[0]),rtol=1.e-11):
        raise ArithmeticError("二次接触面积积分失败。")
    return ids.ravel(),area


def section(grid,weights,corner_ids):
    """按截面面积耦合平移和转角。转置把合力与扭矩分配到全部二次截面节点。"""
    cells = grid.cells
    for side,ix in ((-1,slice(0,4)),(1,slice(4,8))):
        ids = cells[np.isin(cells[:,ix],corner_ids).all(axis=1)]
        if len(ids):
            break
    else:
        raise ArithmeticError("未能定位二次载荷截面。")
    points = grid.xyz[ids]
    w = weights[ids]
    mass = np.zeros_like(w)
    first = np.zeros((*w.shape,2))
    for a,wa in zip(GAUSS,WEIGHT,strict=True):
        for b,wb in zip(GAUSS,WEIGHT,strict=True):
            N,dN = basis((a,b,side),w)
            jac = points[:,:,1:].transpose(0,2,1)@dN[:,:,:2]
            area = wa*wb*np.linalg.det(jac)
            if np.min(area)<=0:
                raise ArithmeticError("二次耦合截面出现无效面积。")
            yz = np.einsum("ei,eij->ej",N,points[:,:,1:])
            mass += N*area[:,None]
            first += (N*area[:,None])[:,:,None]*yz[:,None,:]
    n = len(grid.xyz)
    def assemble(values):
        return np.bincount(ids.ravel(),values.ravel(),minlength=n)
    result = np.zeros((4,3*n))
    avg = assemble(mass)/mass.sum()
    for j in range(3):
        result[j,j::3] = avg
    y,z = assemble(first[:,:,0]),assemble(first[:,:,1])
    polar = y@grid.xyz[:,1]+z@grid.xyz[:,2]
    result[3,1::3],result[3,2::3] = -z/polar,y/polar
    return result


def linearized(grid):
    """用于三维预览和普通 VTK 阅读器。每个父单元按其 27 个节点显示八个子六面体。"""
    return replace(grid,cells=grid.cells[:,CHILDREN].reshape(-1,8))
