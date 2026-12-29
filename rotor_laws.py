"""小变形 J2 等向硬化与三维界面库仑返回映射。剪应变采用工程分量。"""
import numpy as np

from rotor_solid import elasticity, equivalent


def metal(strain, previous, accumulated, E, nu, yield_mpa, hardening):
    """从步初历史计算试状态。返回应力、塑性应变、累积塑性应变和仅屈服点切线修正。"""
    C = elasticity(E,nu)
    G = E/(2*(1+nu))
    stress = (strain-previous)@C.T
    q = equivalent(stress)
    over = q-(yield_mpa+hardening*accumulated)
    ids = np.flatnonzero(over>0.)
    if not len(ids):
        return stress,previous,accumulated,ids,None
    value = q[ids]
    unit = stress[ids].copy()
    unit[:,:3] -= unit[:,:3].mean(axis=1)[:,None]
    unit /= value[:,None]
    step = over[ids]/(3*G+hardening)
    stress[ids] -= 3*G*step[:,None]*unit
    plastic, alpha = previous.copy(), accumulated.copy()
    plastic[ids] += (1.5*step[:,None])*unit*np.array([1,1,1,2,2,2])
    alpha[ids] += step
    dev = C.copy()
    dev[:3,:3] -= E/(3*(1-2*nu))
    a = 3*G*step/value
    correction = (-a[:,None,None]*dev
                  + (3*G*(a-3*G/(3*G+hardening)))[:,None,None]*unit[:,:,None]*unit[:,None,:])
    return stress,plastic,alpha,ids,correction


def coulomb(local, offset, previous, traction, normal, tangential, mu):
    """每个配对点按径向闭合、轴向相对位移、周向相对位移排列。"""
    delta = local[:,0]+offset
    p = normal*np.maximum(delta,0.)
    trial = traction+tangential*(local[:,1:]-previous)
    radius = np.linalg.norm(trial,axis=1)
    limit = mu*p
    slide = radius>limit
    ratio = np.ones(len(p))
    ratio[slide] = limit[slide]/radius[slide]
    shear = ratio[:,None]*trial
    slip = (trial-shear)/tangential
    slip[p==0] = 0.
    work = np.sum(shear*slip,axis=1)
    D = np.zeros((len(p),3,3))
    active = delta>0
    D[active,0,0] = normal
    D[active,1,1] = D[active,2,2] = tangential
    moving = slide & active
    unit = trial[moving]/radius[moving,None]
    D[moving,1:,0] = mu*normal*unit
    D[moving,1:,1:] = (tangential*ratio[moving,None,None])*(
        np.eye(2)-unit[:,:,None]*unit[:,None,:])
    return np.column_stack((p,shear)),D,np.linalg.norm(slip,axis=1),work
