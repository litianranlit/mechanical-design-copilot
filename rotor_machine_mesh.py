"""整根轴与四个独立环体的三维六面体网格。X 沿轴，圆周从 +Y 指向 +Z。"""
from dataclasses import dataclass
from math import ceil, pi

import numpy as np
from scipy import sparse

from rotor_contact import contacts
from rotor_solid import Mesh, _section, coupling


@dataclass(frozen=True)
class Refinement:
    planes: tuple = ()  # 新增轴向坐标，轴和套圈同步切分
    layers: tuple = ()  # (环带编号, 带内径向比例)
    extra: int = 0  # 每象限增加的分段数，保留轴向分段与径向环带


@dataclass
class Joint:
    label: str
    inner: np.ndarray
    outer: np.ndarray
    normal: np.ndarray
    area: np.ndarray
    offset: float
    radius: float
    block: slice


@dataclass
class Machine:
    grid: Mesh
    regions: np.ndarray
    joints: tuple
    map: object
    supports: np.ndarray
    compliance: np.ndarray
    keys: np.ndarray
    key_stiffness: np.ndarray
    preload: np.ndarray
    load: np.ndarray
    watts: np.ndarray
    convection: np.ndarray
    labels: tuple
    radial: np.ndarray
    volumes: np.ndarray | None = None
    weights: np.ndarray | None = None
    gauss_xyz: np.ndarray | None = None


def mapping(joints,nodes):
    a = np.concatenate([j.inner for j in joints])
    b = np.concatenate([j.outer for j in joints])
    y,z = np.vstack([j.normal for j in joints]).T
    ix = np.column_stack((3*a,3*a+1,3*a+2,3*b,3*b+1,3*b+2))
    R = np.zeros((len(a),3,3))
    R[:,0,1],R[:,0,2] = y,z
    R[:,1,0] = 1
    R[:,2,1],R[:,2,2] = -z,y
    mat = sparse.coo_matrix((np.concatenate((R,-R),axis=2).ravel(),
                            (np.arange(3*len(a)).repeat(6),np.repeat(ix,3,axis=0).ravel())),
                            shape=(3*len(a),3*nodes)).tocsr()
    mat.eliminate_zeros()
    return mat


def build(study,row,case,motion,thermal,cycle,*,refinement=Refinement()):
    order = cycle.order
    _,clamps = contacts(study,row,case,motion)
    if any(c.compression<=0 for c in clamps):
        raise ValueError("端面失去夹紧。请先恢复两端夹紧再进行整机复核。")
    s = study.plan.spec
    if s.poisson>=.46:
        raise ValueError("实体网格不支持近不可压缩材料。")
    n = cycle.level
    d,D = s.journal,row.diameter
    w,e = s.hub_width,s.seat/2
    od = study.settings.layout.hub_od
    if not 1.005<=od/D<=4 or not .1<=w/D<=8:
        raise ValueError("请核对轮毂壁厚、外径和宽径比。")
    if type(refinement.extra) is not int or refinement.extra not in (0,1,2,4,6) or n+refinement.extra>8:
        raise ValueError("周向复核最多 32 段。")
    angular = n+refinement.extra
    ring = 4*angular
    angle = np.arange(ring)*pi/(2*angular)-3*pi/4
    unit = np.column_stack((np.cos(angle),np.sin(angle)))
    if not 1.005<=D/d<=4:
        raise ValueError("整机网格要求轴身与轴颈直径比在 1.005 至 4 之间。")
    sizes = (n//2,ceil(n*(D/d-1)/2),n//2,n//2,n//2,n//2)
    base = [set(np.arange(k+1)/k) for k in sizes]
    layers = [set(v) for v in base]
    for band,ratio in refinement.layers:
        if band not in range(6) or not 0<ratio<1:
            raise ValueError("径向加密位置超出环带。")
        layers[band].add(ratio)
    layers = [sorted(v) for v in layers]
    section,quad,(small,core) = _section(d,D,angular,fractions=layers[:2])
    # 一次单元在旧截面节点施加载荷、平键和支承。二次单元在整个截面上积分。
    retained = [True]*(angular+1)**2
    for band in (0,1):
        for v in layers[band][1:]:
            retained.extend([v in base[band]]*ring)
    def original(ids):
        return ids[retained[:len(ids)]]

    def tags(band):
        return [(band,a,b) for a,b in zip(layers[band],layers[band][1:]) for _ in range(ring)]
    shaft_tags = [(-1,0.,1.)]*(angular*angular)+tags(0)+tags(1)
    left,right = (side.chosen.bearing for side in row.supports)
    # 轴肩处分段。轮毂、轴承沿轴向各 n 层，保留轴承与轮毂中心截面。
    groups = [(0.,left.width,d,left.shoulder_min),(s.span,right.width,d,right.shoulder_min),
              (s.x1,w,D,od),(s.x2,w,D,od)]
    cuts = [-e,e,s.span-e,s.span+e]
    bands = []
    for x,width,_,_ in groups:
        band = list(np.linspace(x-width/2,x+width/2,n+1))
        bands.append(band)
        cuts.extend(band)
    cuts = sorted(set(cuts))
    stations = []
    for x,t in zip(cuts,cuts[1:]):
        if t-x < d/5000:
            raise ValueError("装配分段过短，请复核轴肩、隔圈与轮毂间距。")
        k = 1 if any(x in band and t in band for band in bands) else max(1,ceil((t-x)*n/D))
        if (len(stations)+k)*len(section)>12800:
            raise ValueError("整机网格过长，请降低等级或缩短模型。")
        stations.extend(np.linspace(x,t,k,endpoint=False))
    stations.append(cuts[-1])
    mids = [band[n//2] for band in bands]
    if refinement.planes:
        if any(not cuts[0]<x<cuts[-1] for x in refinement.planes):
            raise ValueError("轴向加密位置超出装配。")
        stations = sorted(set(stations).union(refinement.planes))
        if min(np.diff(stations))<d/5000:
            raise ValueError("轴向单元已达到最小长度。")
        bands = [[x for x in stations if band[0]<=x<=band[-1]] for band in bands]
    points,cells,regions=[],[],[]
    radial = []
    count = 0

    def plane(x, yz):
        nonlocal count
        ids = np.arange(count,count+len(yz),dtype=np.int32)
        count += len(yz)
        points.append(np.column_stack((np.full(len(yz),x),yz)))
        return ids

    def layer(prev,cur,face,tag,info):
        cells.append(np.column_stack((prev[face],cur[face])))
        regions.extend([tag]*len(face))
        radial.extend(info[:len(face)])

    shaft = {}
    for i,x in enumerate(stations):
        body = e<=x<=s.span-e
        ids = plane(x,section if body else section[:small])
        if i:
            prev = shaft[stations[i-1]]
            layer(prev,ids,quad if min(len(prev),len(ids))>small else quad[:core],0,shaft_tags)
        shaft[x] = ids
    sleeves,joints,labels = [],[],["阶梯轴","A 内圈","B 内圈","轮毂 1","轮毂 2","A 隔圈","B 隔圈"]
    start = 0
    sleeve_mask = []
    for j,(x,width,bore,outer) in enumerate(groups):
        if outer<=bore:
            raise ValueError("内圈等效外径必须大于轴颈。")
        fractions = layers[j+2]
        sleeve_mask.append(np.repeat([v in base[j+2] for v in fractions],ring))
        face = []
        for k in range(len(fractions)-1):
            for i in range(ring):
                a,b = k*ring+i,k*ring+(i+1)%ring
                face.append([a,a+ring,b+ring,b])
        face = np.asarray(face)
        wall = np.vstack([unit*((bore+(outer-bore)*v)/2) for v in fractions])
        band = bands[j]
        axial = band.copy()
        if j==0 and band[-1]<e:
            axial.extend(xx for xx in stations if band[-1]<xx<=e and (xx==e or xx in refinement.planes))
        if j==1 and band[0]>s.span-e:
            axial = [xx for xx in stations if s.span-e<=xx<band[0] and (xx==s.span-e or xx in refinement.planes)]+axial
        stack = {xx:plane(xx,wall) for xx in axial}
        for a,b in zip(axial,axial[1:]):
            layer(stack[a],stack[b],face,j+1 if a in band and b in band else j+5,tags(j+2))
        sleeves.append(stack)
        end = small if j<2 else len(section)
        inside = np.concatenate([shaft[xx][end-ring:end] for xx in band])
        outside = np.concatenate([stack[xx][:ring] for xx in band])
        if len(band)==n+1:
            weights = np.ones(n+1)
            weights[[0,-1]] = .5
            area = np.repeat(weights,ring)*pi*bore*width/(ring*n)
        else:
            h = np.diff(band)
            weights = (np.r_[0.,h]+np.r_[h,0.])/2
            area = np.repeat(weights,ring)*pi*bore/ring
        off = (cycle.bearing_fit if j<2 else motion.fit_um)/2000
        joints.append(Joint(labels[j+1],inside,outside,np.tile(unit,(len(band),1)),area,
                            off,bore/2,slice(start,start+len(area))))
        start += len(area)
    grid = Mesh(np.vstack(points),np.vstack(cells),(),(),n)
    if refinement!=Refinement() and (len(grid.cells)>10000 or count>11500):
        raise ValueError("加密超过 10000 单元或 11500 节点的本机预算，请减少加密轮数。")
    if len(grid.cells)>12500 or count>15000:
        raise ValueError("整机网格超出当前计算规模，请降低网格等级。")
    nodal_weights = None
    if order==2:
        from rotor_quadratic import enrich,patch,section as high_section
        grid,nodal_weights,shared = enrich(grid,np.asarray(radial),ring)
        count = len(grid.xyz)
        start = 0
        for joint in joints:
            joint.inner,joint.area = patch(joint.inner.reshape(-1,ring),grid,shared,joint.radius)
            joint.outer,_ = patch(joint.outer.reshape(-1,ring),grid,shared,joint.radius)
            joint.normal = grid.xyz[joint.inner,1:]/joint.radius
            joint.block = slice(start,start+len(joint.area))
            start += len(joint.area)
    for joint in joints:
        if not np.allclose(grid.xyz[joint.inner],grid.xyz[joint.outer],atol=1e-9):
            raise ArithmeticError("装配接触面位置不匹配。")
    A,compliance,keys,stiffness = [],[],[],[]
    preload = np.zeros(3*count)
    load = preload.copy()
    watts = np.zeros(count)
    conv = np.zeros(count)
    fy,fz,gy,gz,torque = map(float,row.option.results[case-1].actions)
    if not s.key and torque and not motion.friction:
        raise ValueError("无平键且摩擦为零，无法传递扭矩。")
    for j,((x,width,bore,outer),stack,joint) in enumerate(zip(groups,sleeves,joints,strict=True)):
        mid = mids[j]
        if order==2:
            collar = high_section(grid,nodal_weights,stack[mid])
            center = high_section(grid,nodal_weights,shaft[mid])
        else:
            collar = coupling(grid,stack[mid][sleeve_mask[j]])
            center = coupling(grid,original(shaft[mid]))
        diff = collar-center
        # 轴向定位，内圈周向锁定。径向位移由接触与两端支承共同决定。
        A.append(diff[0])
        compliance.append(0.)
        if j<2:
            k = study.settings.boundary.stiffness[j]
            A.extend((diff[3]*bore,collar[1],collar[2]))
            compliance.extend((0.,1/k if k else 0.,1/k if k else 0.))
            for sign,xx in ((1,min(stack)),(-1,max(stack))):
                if order==2:
                    preload += sign*clamps[j].compression*high_section(grid,nodal_weights,stack[xx])[0]
                else:
                    end_ids = stack[xx][sleeve_mask[j]]
                    preload[3*end_ids] += sign*clamps[j].compression/len(end_ids)
        else:
            load += collar.T @ ([0,fy,fz,torque] if j==2 else [0,gy,gz,-torque])
            if s.key:
                keys.append(diff[3])
                G = s.e_mpa/(2*(1+s.poisson))
                stiffness.append(G*s.key.length*s.key.width/s.key.height*(D/2)**2)
        skin = np.concatenate([stack[xx][-ring:] for xx in bands[j]])
        area = joint.area*outer/bore
        if order==2:
            skin,area = patch(skin.reshape(-1,ring),grid,shared,outer/2)
        conv[skin] = area*(thermal.film if j>=2 else thermal.transfer)/1e6
        if j>=2:
            watts[skin] = (thermal.watts1 if j==2 else thermal.watts2)*area/area.sum()
    # 未覆盖的轴身外圆对流。轮毂带和隔圈覆盖区域绝热或由配合面导热。
    for a,b in zip(stations,stations[1:]):
        if a>=e and b<=s.span-e and not any(t[0]<=a and b<=t[-1] for t in bands[2:]):
            if order==2:
                skin,area = patch(np.array([shaft[xx][-ring:] for xx in (a,b)]),grid,shared,D/2)
                conv[skin] += area*thermal.film/1e6
            else:
                for xx in (a,b):
                    conv[shaft[xx][-ring:]] += pi*D*(b-a)/(2*ring)*thermal.film/1e6
    anchor = (high_section(grid,nodal_weights,shaft[mids[0]]) if order==2
              else coupling(grid,original(shaft[mids[0]])))
    A.extend((anchor[0],d*anchor[3]))
    compliance.extend((0.,0.))
    return Machine(grid,np.asarray(regions),tuple(joints),mapping(joints,count),np.array(A),
                   np.array(compliance),np.array(keys).reshape(-1,3*count),np.array(stiffness),
                   preload,load,watts,conv,tuple(labels),np.asarray(radial),weights=nodal_weights)
