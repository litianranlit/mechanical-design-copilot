"""整机轴系。三维增量接触、材料返回映射、瞬态导热与步内热力迭代。"""
from dataclasses import dataclass, field, replace
from math import sqrt

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu

from rotor_laws import metal, coulomb
from rotor_machine_mesh import build, Refinement
from rotor_solid import elasticity, equivalent, strain_matrix, NATURAL


def scatter(local,dofs,size):
    m = dofs.shape[1]
    rows = np.repeat(dofs,m,axis=1).ravel()
    cols = np.tile(dofs,(1,m)).ravel()
    return sparse.coo_matrix((local.ravel(),(rows,cols)),shape=(size,size)).tocsr()


def sparse_solve(matrix,rhs):
    try:
        order = "COLAMD" if matrix.shape[0]>=5000 else "MMD_AT_PLUS_A"
        value = splu(matrix.tocsc(),permc_spec=order).solve(rhs)
    except RuntimeError as exc:
        raise ArithmeticError("整机切线矩阵奇异。请检查游离部件、支承或传扭能力。") from exc
    if not np.isfinite(value).all():
        raise ArithmeticError("求解结果异常，请核对单位和约束。")
    return value


@dataclass
class History:
    x: np.ndarray
    plastic: np.ndarray
    alpha: np.ndarray
    relative: np.ndarray
    traction: np.ndarray
    temp: np.ndarray


@dataclass
class Response:
    history: History
    vm: np.ndarray
    opening: np.ndarray
    slip: np.ndarray
    friction: np.ndarray
    dissipation: np.ndarray
    residual: float
    iterations: int
    stress: np.ndarray


@dataclass
class Step:
    time: float
    factor: float
    phase: str
    temp: np.ndarray
    displacement: np.ndarray
    vm: np.ndarray
    alpha: np.ndarray
    opening: np.ndarray
    traction: np.ndarray
    slip: np.ndarray
    friction_j: float
    plastic_j: float
    external_j: float
    storage_j: float
    rejected_j: float
    balance: float
    residual: float
    iterations: int
    couplings: int
    reactions: np.ndarray
    torque_nm: np.ndarray
    gauss_alpha: np.ndarray | None = None
    sections: tuple = ()


@dataclass
class Run:
    study: object
    diameter: float
    case: int
    motion: object
    thermal: object
    cycle: object
    model: object
    frames: tuple
    checks: dict = field(default_factory=dict)
    adaptive: object = None

    @property
    def order(self):
        return self.cycle.order


class Solver:
    def __init__(self,study,row,case,motion,thermal,cycle,*,refinement=Refinement()):
        self.spec = s = study.plan.spec
        self.diameter = row.diameter
        self.motion,self.thermal,self.cycle = motion,thermal,cycle
        self.model = m = build(study,row,case,motion,thermal,cycle,refinement=refinement)
        ids = m.grid.cells
        self.nn = len(m.grid.xyz)
        self.nd = self.nn*3
        self.width = ids.shape[1]*3
        self.dofs = (3*ids[:,:,None]+np.arange(3,dtype=np.int32)).reshape(-1,self.width)
        self.area = np.concatenate([j.area for j in m.joints])
        self.offset = np.concatenate([np.full(len(j.area),j.offset) for j in m.joints])
        self.a = np.concatenate([j.inner for j in m.joints])
        self.b = np.concatenate([j.outer for j in m.joints])
        self.pairs = np.column_stack((self.a,self.b))
        self.scale = s.e_mpa*s.journal
        self.constraints = sparse.csr_matrix(m.supports*self.scale)
        self.flex = -sparse.diags(m.compliance*self.scale**2)
        self.key = sparse.csr_matrix(m.keys)
        C = elasticity(s.e_mpa,s.poisson)
        # 每个积分点独立保留材料历史。热容按一致质量矩阵行和集中。
        if cycle.order==2:
            from rotor_quadratic import integrate
            self.B,self.det,self.shape = integrate(m)
        else:
            self.shape = np.prod(1+NATURAL[None,:,:]*(NATURAL[:,None,:]/sqrt(3)),axis=2)/8
            B,det = zip(*(strain_matrix(m.grid.xyz[ids],xi) for xi in NATURAL/sqrt(3)))
            self.B,self.det = np.stack(B),np.stack(det)
        m.volumes = self.det
        stiff = np.zeros((len(ids),self.width,self.width))
        cond = np.zeros((len(ids),ids.shape[1],ids.shape[1]))
        for b,vol in zip(self.B,self.det,strict=True):
            stiff += ((b.transpose(0,2,1)@C)@b)*vol[:,None,None]
            grad = np.stack([b[:,i,i::3] for i in range(3)],axis=1)
            cond += (grad.transpose(0,2,1)@grad)*vol[:,None,None]*(thermal.conductivity/1000)
        self.K = scatter(stiff,self.dofs,self.nd)
        if len(m.keys):
            self.K += self.key.T@sparse.diags(m.key_stiffness)@self.key
        self.cond = scatter(cond,ids,self.nn)+sparse.diags(m.convection)
        self.capacity = self.nodal(self.det)*s.density*cycle.specific/1.e9
        if np.min(self.capacity)<=0:
            raise ArithmeticError("热容积分异常。")

    def nodal(self,gauss):
        local = gauss.T@self.shape if self.shape.ndim==2 else np.einsum("ge,gei->ei",gauss,self.shape)
        return np.bincount(self.model.grid.cells.ravel(),local.ravel(),minlength=self.nn)

    def fresh(self):
        n = len(self.area)
        return History(np.zeros(self.nd+len(self.model.supports)),np.zeros((self.det.size,6)),
                       np.zeros(self.det.size),np.zeros((n,3)),np.zeros((n,3)),
                       np.full(self.nn,float(self.thermal.ambient)))

    def materials(self,u,temp,old):
        s = self.spec
        strain = (self.B@u[self.dofs][None,:,:,None])[:,:,:,0]
        local = temp[self.model.grid.cells]-self.thermal.reference
        th = self.shape@local.T if self.shape.ndim==2 else np.einsum("gei,ei->ge",self.shape,local)
        strain[:,:,:3] -= th[:,:,None]*(self.thermal.expansion*1.e-6)
        return metal(strain.reshape(-1,6),old.plastic,old.alpha,s.e_mpa,s.poisson,
                     s.yield_mpa,self.cycle.hardening)

    def mechanics(self,old,temp,factor,guess,*,install=False):
        m = self.model
        f = m.preload+factor*m.load
        x = guess.copy()
        denom = max(1.,np.linalg.norm(f))
        B = self.B.reshape(-1,6,self.width)
        vol = self.det.ravel()
        motion = self.motion
        # 卸载后游离轮毂的刚体平移和倾角不唯一。只对牛顿增量正则化，
        # 收敛仍用原始平衡方程，不能用虚构的支承反力平衡外力。
        offset = self.offset
        temp_fix = None
        if factor==0:
            blocks = []
            for j in m.joints[2:]:
                J = m.map[3*j.block.start:3*j.block.stop:3]
                xx = m.grid.xyz[j.inner,0]
                for v in j.normal.T:
                    blocks.append(np.asarray(J.T@v)/len(v))
                    blocks.append(np.asarray(J.T@(v*(xx-xx.mean())/np.ptp(xx)))/len(v))
                if not self.spec.key:
                    blocks.append(np.asarray(m.map[3*j.block.start+2:3*j.block.stop:3].mean(axis=0)).ravel())
            center = sparse.csr_matrix(np.array(blocks))
            temp_fix = (center.T@center)*(self.scale*1.e-5)
        def state(y):
            u,lam = y[:self.nd],y[self.nd:]
            stress,plastic,alpha,active,correction = self.materials(u,temp,old)
            rel = (m.map@u).reshape(-1,3)
            t,D,slip,work = coulomb(rel,offset,old.relative[:,1:],old.traction[:,1:],
                                    motion.radial,self.cycle.tangent,motion.friction)
            internal = (stress[:,None,:]@B)[:,0,:]*vol[:,None]
            block = internal.reshape(*self.det.shape,self.width).sum(axis=0)
            r = np.bincount(self.dofs.ravel(),block.ravel(),minlength=self.nd)-f
            r += m.map.T@(t*self.area[:,None]).ravel()+self.constraints.T@lam
            if len(m.keys):
                r += self.key.T@(m.key_stiffness*(self.key@u))
            residual = np.r_[r,self.constraints@u+self.flex@lam]
            return residual,stress,plastic,alpha,active,correction,rel,t,D,slip,work

        current = state(x)
        for it in range(41):
            r,stress,plastic,alpha,active,corr,rel,t,D,slip,work = current
            error = np.linalg.norm(r)/denom
            if error<1.e-7:
                if (np.min(t[:,0])<0 or np.max(np.linalg.norm(t[:,1:],axis=1)-motion.friction*t[:,0])>1e-7
                        or np.min(work)<-1e-9 or np.min(alpha-old.alpha)<-1e-12):
                    raise ArithmeticError("摩擦锥或耗散检查未通过。")
                if np.max(alpha)>.08 or np.max(abs(rel))>self.spec.journal*.05:
                    raise ArithmeticError("塑性应变或相对位移超出小变形范围，请减小载荷或检查传扭能力。")
                plastic_j = ((self.spec.yield_mpa+self.cycle.hardening*alpha)*(alpha-old.alpha)
                             *vol*self.cycle.conversion/1000).reshape(self.det.shape)
                vm = equivalent(stress).reshape(self.det.shape).max(axis=0)
                history = History(x,plastic,alpha,rel,t,temp)
                return Response(history,vm,np.maximum(-rel[:,0]-offset,0.),slip,
                                np.maximum(work,0)*self.area/1000,plastic_j,float(error),it,stress)
            if it==40:
                break
            weighted = sparse.bsr_matrix((D*self.area[:,None,None],np.arange(len(D)),
                                          np.arange(len(D)+1)),shape=(3*len(D),)*2)
            tangent = self.K + m.map.T@weighted@m.map
            if temp_fix is not None:
                tangent += temp_fix
            if len(active):
                here = B[active]
                dk = ((here.transpose(0,2,1)@corr)@here)*vol[active,None,None]
                tangent += scatter(dk,self.dofs[active%len(self.dofs)],self.nd)
            matrix = sparse.bmat([[tangent,self.constraints.T],[self.constraints,self.flex]],format="csc")
            dx = sparse_solve(matrix,-r)
            if np.max(abs(dx[:self.nd]))>1.e3:
                raise ArithmeticError("整机存在自由运动，请核对是否游离或超过摩擦传扭能力。")
            trial = 1.
            for _ in range(10):
                candidate = state(x+trial*dx)
                if np.linalg.norm(candidate[0]) < np.linalg.norm(r)*(1.-1.e-4*trial):
                    break
                trial *= .5
            else:
                raise ArithmeticError("整机平衡迭代未下降，请增加时间步数、核对配合或减小载荷。")
            x = x+trial*dx
            current = candidate
        raise ArithmeticError("整机非线性平衡未收敛，未输出未平衡结果。")

    def heat(self,old,dt,power,traction,friction,dissipation):
        # 热导随接触压强平滑增加。开缝保留 5% 等效间隙传热。
        h = self.thermal.transfer*(.05+.95*np.minimum(traction[:,0]/5,1))*self.area/1e6
        contact = scatter(h[:,None,None]*np.array([[1.,-1.],[-1.,1.]]),self.pairs,self.nn)
        A = self.cond+contact+sparse.diags(self.capacity/dt)
        extra = self.nodal(dissipation)
        for idx in (self.a,self.b):
            np.add.at(extra,idx,friction/2)
        T0 = self.thermal.ambient
        rhs = self.capacity*(old.temp-T0)/dt + power + extra/dt
        temp = T0+sparse_solve(A,rhs)
        if (np.min(temp)<T0-1.e-4 or np.max(temp)>600 or
                np.max(abs(temp-self.thermal.reference))*self.thermal.expansion*1e-6>.01):
            raise ArithmeticError("温度或热应变超出模型范围，请检查热源、材料和散热边界。")
        return temp

    def frame(self,result,time,factor,phase,dt,power,outer):
        m = self.model
        h = result.history
        u = h.x[:self.nd]
        lam = h.x[self.nd:]*self.scale
        reactions = -lam[[2,3,6,7]].reshape(2,2)
        key = m.key_stiffness*(m.keys@u)/1000
        frame = Step(time,factor,phase,h.temp,u.reshape(-1,3),result.vm,h.alpha.reshape(self.det.shape).max(axis=0),
                    result.opening,h.traction,result.slip if dt else np.zeros_like(result.slip),
                    float(result.friction.sum()) if dt else 0.,float(result.dissipation.sum()) if dt else 0.,
                    float(power.sum()*dt),float(self.capacity@(h.temp-self.thermal.ambient)),
                    float(m.convection@(h.temp-self.thermal.ambient))*dt,
                    0.,result.residual,result.iterations,outer,reactions,key)
        if m.weights is not None:
            from rotor_hotspots import sections
            frame.sections = sections(m,self.spec,self.diameter,result.stress,h.alpha,loaded=factor>0)
        return frame

    def run(self,progress=None,*,half_step=False):
        m = self.model
        old = self.fresh()
        if progress:
            progress("求解初装过盈、夹紧和参考状态")
        result = self.mechanics(old,old.temp,0.,old.x,install=True)
        old = result.history
        steps = [self.frame(result,0.,0.,"初装",0.,m.watts,0)]
        time = 0.
        for i,(dt,factor,hot) in enumerate(self.cycle.timeline(half_step=half_step),1):
            phase = "加载与加热" if hot else "卸载与散热"
            time += dt
            if progress:
                progress(f"第 {i} 步 · {time:.5g} s · {phase}")
            power = m.watts if hot else np.zeros(self.nn)
            guess = old.x.copy()
            if factor==0 and self.motion.fit_um<0 and steps[-1].factor>0:
                # 卸载后回到间隙内的中性预测位置，材料与界面历史仍从上一步读取。
                guess[:] = 0.
            if self.motion.fit_um<=0 and i==1 and factor>0:
                from rotor_contact import interface
                for j in m.joints[2:]:
                    f = m.load.reshape(-1,3)
                    # 由轮毂所属单元识别整只轮毂节点并估计首步接触方向。
                    ids = np.unique(m.grid.cells[m.regions==m.labels.index(j.label)])
                    y,z = f[ids,1:].sum(axis=0)*factor
                    fit = interface(j.radius*2,self.spec.hub_width,y,z,0,self.motion)
                    if fit.load:
                        # 首次预测多覆盖相邻圆周节点，避免单条母线承载时的奇异切线。
                        guess[:self.nd].reshape(-1,3)[ids,1:] += 1.45*fit.offset*np.array([y,z])/fit.load
            temp = self.heat(old,dt,power,old.traction,np.zeros(len(self.area)),np.zeros_like(self.det))
            for outer in range(1,13):
                result = self.mechanics(old,temp,factor,guess)
                h = result.history
                updated = self.heat(old,dt,power,h.traction,result.friction,result.dissipation)
                err = float(np.max(abs(updated-temp)))
                balance = (self.capacity@(temp-old.temp)+m.convection@(temp-self.thermal.ambient)*dt-
                           power.sum()*dt-result.friction.sum()-result.dissipation.sum())
                if err<1.e-5 and abs(balance)<1.e-9*max(1,dt*power.sum(),abs(self.capacity@(temp-old.temp))):
                    break
                guess,temp = h.x,updated
            else:
                raise ArithmeticError("热力步内迭代未收敛，请增加时间步数。")
            current = self.frame(result,time,factor,phase,dt,power,outer)
            transverse = (m.load.reshape(-1,3).sum(axis=0)[1:])*factor
            if not np.allclose(current.reactions.sum(axis=0)+transverse,0,atol=1.e-3):
                raise ArithmeticError("整机支承合力复核失败。")
            current.balance = float(balance)
            steps.append(current)
            old = h
        steps[-1].gauss_alpha = old.alpha.reshape(self.det.shape)
        return tuple(steps)


def solve(study,row,case,motion,thermal,cycle,progress=None,*,refinement=Refinement()):
    model = Solver(study,row,case,motion,thermal,cycle,refinement=refinement)
    frames = model.run(progress)
    return Run(study,row.diameter,case,motion,thermal,cycle,model.model,frames)


def rerun(run,kind,progress=None):
    """从初装状态独立复算。两种对照都使用原算例，避免同时改变两个变量。"""
    cycle = run.cycle
    refinement = Refinement()
    if kind=="mesh" and run.order==2:
        refinement = Refinement(extra=1)
    elif kind=="mesh":
        cycle = replace(cycle,level=4 if cycle.level==2 else 2)
    elif kind!="time":
        raise ValueError("请选择时间步或网格对照。")
    row = run.study.select(run.diameter)
    solver = Solver(run.study,row,run.case,run.motion,run.thermal,cycle,refinement=refinement)
    return solver.run(progress,half_step=kind=="time")
