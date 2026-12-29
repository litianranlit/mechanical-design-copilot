"""两实体轴毂局部模型。稳态导热、热应变、仅压法向弹性接触。N / mm / MPa / W / °C。"""
from dataclasses import dataclass
from io import StringIO
from math import pi, sqrt

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu

from rotor import parts
from rotor_solid import (_section, NATURAL, elasticity, strain_matrix, equivalent,
                         Mesh, assemble, coupling)


@dataclass
class Pair:
    grid: Mesh
    core: np.ndarray
    sleeve: np.ndarray
    inside: np.ndarray
    outside: np.ndarray
    skin: np.ndarray
    normals: np.ndarray
    area: np.ndarray
    radius: float
    width: float
    od: float
    shaft_cells: int

    @property
    def count(self):
        return len(self.area)


def pair_mesh(d, od, width, level):
    """两个独立节点集。圆柱面节点一一配对，端部节点分摊半个轴向条带。"""
    if type(level) is not int or level not in (2,4,6):
        raise ValueError("接触网格可选 2、4、6。")
    if not 1.005 <= od/d <= 4 or not .1 <= width/d <= 8:
        raise ValueError("局部网格要求轮毂外径与内径之比在 1.005 至 4、宽径比在 0.1 至 8。")
    n = level
    points, quads, (small, count) = _section(d,od,n)
    theta = np.arange(4*n)*pi/(2*n)-3*pi/4
    unit = np.column_stack((np.cos(theta), np.sin(theta)))
    ring = 4*n
    nr = n//2
    wall = np.vstack([unit*r for r in np.linspace(d/2,od/2,nr+1)])
    cells = []
    for j in range(nr):
        for i in range(ring):
            a = j*ring+i
            b = j*ring+(i+1)%ring
            cells.append([a,a+ring,b+ring,b])
    def build(yz, face, start):
        x = np.linspace(-width/2,width/2,n+1)
        ids = start+np.arange(len(yz)*(n+1),dtype=np.int32).reshape(n+1,-1)
        xyz = np.column_stack((np.repeat(x,len(yz)),np.tile(yz,(n+1,1))))
        elements = np.vstack([np.column_stack((a[face],b[face])) for a,b in zip(ids,ids[1:])])
        return ids, xyz, elements
    core, p, a = build(points[:small],quads[:count],0)
    sleeve, q, b = build(wall,np.asarray(cells),len(p))
    grid = Mesh(np.vstack((p,q)),np.vstack((a,b)),(),((0,n,count),(len(a),n,len(cells))),n)
    inside, outside = core[:,-ring:].ravel(), sleeve[:,:ring].ravel()
    if not np.allclose(grid.xyz[inside],grid.xyz[outside],atol=1e-10):
        raise ArithmeticError("轴与轮毂接触配对错误。")
    weights = np.ones(n+1)
    weights[[0,-1]] = .5
    area = np.repeat(weights,ring)*pi*d*width/(ring*n)
    return Pair(grid,core,sleeve,inside,outside,sleeve[:,-ring:].ravel(),
                np.tile(unit,(n+1,1)),area,d/2,width,od,len(a))


def _factor(A):
    try:
        return splu(A.tocsc(),permc_spec="MMD_AT_PLUS_A")
    except RuntimeError as exc:
        raise ArithmeticError("局部矩阵分解失败，请复核几何尺寸和材料。") from exc


def thermal(pair, cfg, power):
    """体内八点高斯积分。两端轴截面恒温，轮毂外圆均匀发热、对流，配合面等效热导恒定。"""
    g = pair.grid
    nodes = len(g.xyz)
    ids = g.cells
    kt = np.zeros((len(ids),8,8))
    for local in NATURAL/sqrt(3):
        B,det = strain_matrix(g.xyz[ids],local)
        grad = np.stack([B[:,i,i::3] for i in range(3)],axis=1)
        kt += (grad.transpose(0,2,1)@grad)*det[:,None,None]*(cfg.conductivity/1000)
    A = sparse.coo_matrix((kt.ravel(),(np.repeat(ids,8,axis=1).ravel(),
                           np.tile(ids,(1,8)).ravel())),shape=(nodes,nodes)).tocsr()
    r = np.arange(pair.count)
    joint = sparse.coo_matrix((np.r_[np.ones(pair.count),-np.ones(pair.count)],
                              (np.r_[r,r],np.r_[pair.inside,pair.outside])),shape=(pair.count,nodes))
    A += joint.T @ sparse.diags(pair.area*cfg.transfer/1e6) @ joint
    ext = pair.area*pair.od/(2*pair.radius)
    h = np.zeros(nodes)
    h[pair.skin] = ext*cfg.film/1e6
    A += sparse.diags(h)
    heat = np.zeros(nodes)
    heat[pair.skin] = power*ext/ext.sum()
    fixed = pair.core[[0,-1]].ravel()
    free = np.setdiff1d(np.arange(nodes),fixed)
    rise = np.zeros(nodes)
    rise[free] = _factor(A[free][:,free]).solve(heat[free])
    error = A@rise-heat
    end = float(-error[fixed].sum())
    air = float(h@rise)
    if (not np.isfinite(rise).all() or rise.min() < -1.e-5 or
            np.linalg.norm(error[free]) > 1e-7*max(1,power) or
            abs(end+air-power)>1e-7*max(1,power)):
        raise ArithmeticError("节点热平衡或进出热量检查失败。")
    return cfg.ambient+rise, end, air


def thermal_force(pair, cfg, mat, temp):
    ids = pair.grid.cells
    local = np.zeros((len(ids),24))
    for loc in NATURAL/sqrt(3):
        B,det = strain_matrix(pair.grid.xyz[ids],loc)
        shape = np.prod(1+NATURAL*loc,axis=1)/8
        strain = (temp[ids]@shape-cfg.reference)*cfg.expansion*1e-6
        local += ((mat[:,:3].sum(axis=1) @ B)*det[:,None])*strain[:,None]
    force = np.zeros(3*len(temp))
    np.add.at(force,(ids[:,:,None]*3+np.arange(3)).reshape(-1,24),local)
    return force


def _mapping(pair):
    # B u 为轴表面向外位移减去轮毂孔向外位移。
    ix = np.column_stack((3*pair.inside+1,3*pair.inside+2,3*pair.outside+1,3*pair.outside+2))
    return sparse.coo_matrix((np.column_stack((pair.normals,-pair.normals)).ravel(),
                              (np.arange(pair.count).repeat(4),ix.ravel())),
                             shape=(pair.count,3*len(pair.grid.xyz))).tocsr()


def _constraints(pair):
    # 局部轴段两端横向均值固定。轮毂先消去两个横向平移，在接触平衡中作为未知量回代。
    rows = []
    for ids in (pair.core, pair.sleeve):
        left = coupling(pair.grid,ids[0])
        right = coupling(pair.grid,ids[-1])
        mid = coupling(pair.grid,ids[len(ids)//2])
        rows.extend((left[1],left[2],right[1],right[2],mid[0],pair.radius*mid[3]))
    return np.array(rows)


def contact_qp(C, b, N, force):
    """最小互补能。q ≥ 0，Nᵀq = -F，g = Cq + Nt − b ≥ 0，q·g = 0。"""
    if not np.any(force) and b.max() <= 0:
        return np.zeros_like(b), np.zeros(2), -b, 0
    # 从满足合力的正压力场起步。每步精确解当前受压区，触及零压力即移出，负间隙点重新加入。
    q = N @ np.linalg.solve(N.T@N,-force)
    q += max(1.,-q.min()+1.)
    active = np.ones(len(b),dtype=bool)
    scale = np.median(np.diag(C))
    for it in range(1,6*len(q)+10):
        ids = np.flatnonzero(active)
        normals = N[ids]
        if len(ids)<2 or np.linalg.matrix_rank(normals)<2:
            raise ArithmeticError("接触点不足以限制两向平动，请加密圆周网格。")
        block = np.block([[C[np.ix_(ids,ids)]/scale,normals],
                          [normals.T,np.zeros((2,2))]])
        try:
            result = np.linalg.solve(block,np.r_[b[ids]/scale,-force])
        except np.linalg.LinAlgError as exc:
            raise ArithmeticError("接触切线奇异，请核对载荷及配合。") from exc
        test = result[:-2]
        neg = test < -1e-9
        if neg.any():
            old = q[ids]
            alpha = np.ones(len(ids))
            alpha[neg] = old[neg]/(old[neg]-test[neg])
            j = int(alpha.argmin())
            q[ids] = np.maximum(0,old+alpha[j]*(test-old))
            active[ids[j]] = False
            q[ids[j]] = 0
            continue
        q[ids] = np.maximum(0,test)
        move = result[-2:]*scale
        gap = C@q+N@move-b
        if gap.min() >= -1.e-10:
            return q, move, np.maximum(0,gap), it
        active[gap.argmin()] = True
    raise ArithmeticError("接触活动集未收敛，未采用最后一步。")



@dataclass
class Field:
    pair: Pair
    temperature: np.ndarray
    displacement: np.ndarray
    pressure: np.ndarray
    opening: np.ndarray
    stress: np.ndarray
    power: float
    ends: float
    convection: float
    force: np.ndarray
    residual: float
    steps: int
    center: float

    @property
    def fraction(self):
        return float(self.pair.area[self.pressure>1e-8].sum()/self.pair.area.sum())

    def vtk(self):
        p = self.pair
        text = StringIO()
        nodes, cells = len(p.grid.xyz),len(p.grid.cells)
        text.write(f"# vtk DataFile Version 3.0\nLocal hub and shaft\nASCII\nDATASET UNSTRUCTURED_GRID\nPOINTS {nodes} double\n")
        np.savetxt(text,p.grid.xyz+[self.center,0,0],"%.12g")
        text.write(f"CELLS {cells} {9*cells}\n")
        np.savetxt(text,p.grid.cells,"8 "+" ".join(["%d"]*8))
        text.write(f"CELL_TYPES {cells}\n"+"12\n"*cells)
        def scalar(name, array):
            text.write(f"SCALARS {name} double\nLOOKUP_TABLE default\n")
            np.savetxt(text,array,"%.12g")
        text.write(f"POINT_DATA {nodes}\nVECTORS displacement_mm double\n")
        np.savetxt(text,self.displacement,"%.12g")
        scalar("temperature_C",self.temperature)
        for label,data in (("pressure_MPa",self.pressure),("opening_mm",self.opening)):
            values = np.zeros(nodes)
            values[p.inside] = values[p.outside] = data
            scalar(label,values)
        text.write(f"CELL_DATA {cells}\n")
        scalar("von_Mises_MPa",self.stress)
        scalar("part_id",1+(np.arange(cells)>=p.shaft_cells))
        return text.getvalue().encode("ascii")


class LocalModel:
    def __init__(self, spec, d, od, cfg, radial):
        if spec.poisson >= .46:
            raise ValueError("接触单元不适用于近不可压缩材料。")
        self.pair = p = pair_mesh(d,od,spec.hub_width,cfg.level)
        self.mat = elasticity(spec.e_mpa,spec.poisson)
        self.cfg = cfg
        self.radial = radial
        K,_ = assemble(p.grid,self.mat)
        self.size = K.shape[0]
        self.A = sparse.csr_matrix(_constraints(p)*spec.e_mpa*d)
        self.load = (coupling(p.grid,p.sleeve[0])[1:3]+coupling(p.grid,p.sleeve[-1])[1:3])/2
        self.system = sparse.bmat([[K,self.A.T],[self.A,None]],format="csc")
        self.lu = _factor(self.system)
        self.B = _mapping(p)
        self.C = np.diag(1/(radial*p.area))
        for start in range(0,p.count,16):
            rows = self.B[start:start+16]
            x = self.lu.solve(np.vstack((rows.T.toarray(),np.zeros((12,rows.shape[0])))))
            self.C[:,start:start+rows.shape[0]] += self.B@x[:self.size]
        if not np.allclose(self.C,self.C.T,atol=1e-12,rtol=1e-7):
            raise ArithmeticError("局部柔度互等性检查失败。")
        self.C = (self.C+self.C.T)/2
        self._heat = {}

    def solve(self, forces, fit_um, power, center=0.):
        p, cfg = self.pair, self.cfg
        f = np.asarray(forces,dtype=float)
        if power not in self._heat:
            temp, end, air = thermal(p,cfg,power)
            if max(abs(temp-cfg.reference))*cfg.expansion*1e-6 > .01 or max(temp)>600:
                raise ValueError("温升或热应变超出本模型范围，请检查发热、散热和材料。")
            self._heat[power] = temp,end,air,thermal_force(p,cfg,self.mat,temp)
        temp,end,air,force = self._heat[power]
        force = force.copy()
        # 与两端截面平均横移功共轭的载荷。接触平衡后轮毂不再有横向合反力。
        force += self.load.T@f
        base = self.lu.solve(np.r_[force,np.zeros(12)])
        b = fit_um/2000+self.B@base[:self.size]
        q,t,gap,steps = contact_qp(self.C,b,p.normals,f)
        rhs = np.r_[force-self.B.T@q,np.zeros(12)]
        solution = self.lu.solve(rhs)
        residual = float(np.linalg.norm(self.system@solution-rhs)/max(1.,np.linalg.norm(rhs)))
        disp = solution[:self.size].reshape(-1,3).copy()
        disp[p.sleeve.ravel(),1:] += t
        actual = fit_um/2000+self.B@disp.ravel()
        if (not np.isfinite(disp).all() or not np.isfinite(residual) or residual>1e-7 or
                np.linalg.norm(p.normals.T@q+f)>1.e-6*max(1.,np.linalg.norm(f)) or
                not np.allclose(actual,q/(self.radial*p.area)-gap,atol=1e-8,rtol=1e-6) or
                np.max(abs(q*gap))>1e-6 or np.min(q)<0 or np.min(gap)<0):
            raise ArithmeticError("接触合力、开闭互补或结构残差检查未通过。")
        ids = p.grid.cells
        B,_ = strain_matrix(p.grid.xyz[ids],np.zeros(3))
        eps = (B@disp[ids].reshape(len(ids),24,1))[:,:,0]
        eps[:,:3] -= (temp[ids].mean(axis=1)-cfg.reference)[:,None]*cfg.expansion*1e-6
        vm = equivalent(eps@self.mat.T)
        if not np.isfinite(vm).all():
            raise ArithmeticError("热应力计算异常。")
        return Field(p,temp,disp,q/p.area,gap,vm,power,end,air,f,residual,steps,center)


def analyze_pair(study,row,case,motion,cfg,model=None):
    parts(study,row)
    s = study.plan.spec
    if type(case) is not int or not 1 <= case <= len(s.combos):
        raise ValueError("请选择已有载荷组合。")
    if model is None:
        model = LocalModel(s,row.diameter,study.settings.layout.hub_od,cfg,motion.radial)
    u,v,w,x,_ = row.option.results[case-1].actions
    return (model.solve((u,v),motion.fit_um,cfg.watts1,s.x1),
            model.solve((w,x),motion.fit_um,cfg.watts2,s.x2))
