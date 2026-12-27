"""可选的外部 CAD 回读。只在本机已安装 gmsh Python 包时运行。"""
from math import pi, isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse

from shaft import Spec,drive_example
from shaft_geometry import step,key_step


def check_model(gmsh,path,s,D,*,mesh=False):
    gmsh.clear()
    gmsh.model.add("shaft")
    occ = gmsh.model.occ
    solids = occ.importShapes(str(path))
    occ.synchronize()
    if len(solids)!=1 or solids[0][0]!=3:
        raise ValueError("需要恰好一个三维实体。")
    tag = solids[0][1]
    L,b,d = s.span,s.seat,s.journal
    volume = pi/4*(D**2*(L-b)+2*b*d**2)
    area = pi*(D*(L-b)+2*d*b+D**2/2)
    bounds = (-b/2,-D/2,-D/2,L+b/2,D/2,D/2)
    def close(a,b):
        if not isclose(a,b,rel_tol=1e-8,abs_tol=2e-6):
            raise ValueError(f"实体复核不一致，实测 {a}，预期 {b}")
    close(occ.getMass(3,tag),volume)
    for x,y in zip(occ.getCenterOfMass(3,tag),(L/2,0,0),strict=True):
        close(x,y)
    for x,y in zip(occ.getBoundingBox(3,tag),bounds,strict=True):
        close(x,y)
    faces = gmsh.model.getBoundary(solids,oriented=False)
    close(sum(occ.getMass(dim,i) for dim,i in faces),area)
    if gmsh.model.getBoundary(faces,combined=True,oriented=False):
        raise ValueError("实体表面存在未闭合边。")
    if mesh:
        gmsh.option.setNumber("Mesh.MeshSizeMax",d/3)
        gmsh.model.mesh.generate(3)
        if not sum(map(len,gmsh.model.mesh.getElements(3,tag)[1])):
            raise ValueError("无法生成体网格。")


def run(cases,gmsh,example=None):
    from shaft_audit import sample
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal",0)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"shaft.step"
            if example is not None:
                check_model(gmsh,example,Spec(),28,mesh=True)
            for i in range(cases):
                s = sample(7127000+i) if i else Spec()
                D = s.diameters[i%len(s.diameters)] if i else 28
                path.write_bytes(step(s,D))
                check_model(gmsh,path,s,D,mesh=(i==0))
            key=drive_example().key
            path.write_bytes(key_step(key))
            gmsh.clear()
            gmsh.model.add("parallel-key")
            occ=gmsh.model.occ
            [(dim,tag)]=occ.importShapes(str(path))
            occ.synchronize()
            if dim!=3 or not isclose(occ.getMass(dim,tag),key.width*key.height*key.length):
                raise ValueError("平键实体或体积错误。")
        print(f"Gmsh {gmsh.__version__} 回读 {cases} 个阶梯轴，实体、体积、表面积、形心与包围盒通过，示例能生成体网格。另已核对平键实体与体积。")
    finally:
        gmsh.finalize()


if __name__=="__main__":
    import gmsh
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases",type=int,default=20)
    parser.add_argument("--example",type=Path)
    args = parser.parse_args()
    if args.cases<=0:
        parser.error("检查数量必须为正数。")
    run(args.cases,gmsh,args.example)
