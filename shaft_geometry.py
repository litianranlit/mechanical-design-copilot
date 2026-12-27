"""同一阶梯轴轮廓驱动 STEP 解析面、DXF 轴截面和预览网格。长度单位 mm。"""
from datetime import datetime, timezone
from math import cos,sin,tau

from profile_geometry import mesh_stl
from solid import brep, _real, _box_faces

SEGMENTS = 128


def profile(s,D):
    if D not in s.diameters:
        raise ValueError("当前候选中没有这个直径。")
    L,e,d = s.span,s.seat/2,s.journal/2
    return ((-e,d),(e,d),(e,D/2),(L-e,D/2),(L-e,d),(L+e,d))


def mesh(s,D):
    rings = profile(s,D)
    points = [(x,r*cos(tau*i/SEGMENTS),r*sin(tau*i/SEGMENTS))
              for x,r in rings for i in range(SEGMENTS)]
    count = len(points)
    points.extend([(rings[0][0],0.,0.),(rings[-1][0],0.,0.)])
    faces = []
    for i in range(SEGMENTS):
        j = (i+1)%SEGMENTS
        for start in range(0,count-SEGMENTS,SEGMENTS):
            a,b = start+i,start+j
            faces.extend(((a,b,b+SEGMENTS),(a,b+SEGMENTS,a+SEGMENTS)))
        last = count-SEGMENTS
        faces.extend(((count,j,i),(count+1,last+i,last+j)))
    return points,faces


def stl(s,D):
    return mesh_stl(*mesh(s,D),"shaft_mm")


def key_step(key,created=None):
    """单根平头平键，不含倒角。轴向为 X，宽度沿 Y，高度沿 Z。"""
    w,h = key.width/2,key.height/2
    points = [(x,y,z) for x in (0,key.length) for y,z in ((-w,-h),(w,-h),(w,h),(-w,h))]
    return brep("key","Parallel key","Straight ended key in mm",
                created or datetime.now(timezone.utc),lambda *args:_box_faces(points,*args))


def dxf(s,D):
    rings = profile(s,D)
    outline = (*rings,*((x,-r) for x,r in reversed(rings)))
    data = [0,"SECTION",2,"HEADER",9,"$ACADVER",1,"AC1015",9,"$INSUNITS",70,4,0,"ENDSEC",
            0,"SECTION",2,"ENTITIES",0,"LWPOLYLINE",100,"AcDbEntity",8,"PROFILE",100,
            "AcDbPolyline",90,len(outline),70,1]
    for x,y in outline:
        data.extend((10,x,20,y))
    data.extend((0,"ENDSEC",0,"EOF"))
    return ("\r\n".join(map(str,data))+"\r\n").encode("ascii")


def step(s,D,created=None):
    """用两个半圆柱面表示每段外圆。相邻面复用同一条拓扑边。"""
    rings = profile(s,D)
    def shape(add,point,direction,placement):
        x_axis,y_axis = direction((1,0,0)),direction((0,1,0))
        reverse = direction((-1,0,0))
        vertices,arcs,centres,points = [],[],[],[]
        def edge(a,b,curve):
            return add(f"EDGE_CURVE('',{a},{b},{curve},.T.)")

        def orient(e,positive):
            sign = ".T." if positive else ".F."
            return add(f"ORIENTED_EDGE('',*,*,{e},{sign})")

        def bound(edges,outer=True):
            loop = add(f"EDGE_LOOP('',({','.join(edges)}))")
            kind = "FACE_OUTER_BOUND" if outer else "FACE_BOUND"
            return add(f"{kind}('',{loop},.T.)")

        for x,r in rings:
            centre = point((x,0,0))
            centres.append(centre)
            frame = placement(centre,x_axis,y_axis)
            c = add(f"CIRCLE('',{frame},{_real(r)})")
            pts = [point((x,y,0)) for y in (r,-r)]
            points.append(pts)
            a,b = [add(f"VERTEX_POINT('',{p})") for p in pts]
            vertices.append((a,b))
            arcs.append((edge(a,b,c),edge(b,a,c)))
        faces = []
        for i in (0,2,4):
            frame = placement(centres[i],x_axis,y_axis)
            surf = add(f"CYLINDRICAL_SURFACE('',{frame},{_real(rings[i][1])})")
            lines = []
            for k in (0,1):
                vector = add(f"VECTOR('',{x_axis},1.)")
                line = add(f"LINE('',{points[i][k]},{vector})")
                lines.append(edge(vertices[i][k],vertices[i+1][k],line))
            for k in (0,1):
                border = bound([orient(arcs[i][k],True),orient(lines[1-k],True),
                                orient(arcs[i+1][k],False),orient(lines[k],False)])
                faces.append(add(f"ADVANCED_FACE('',({border}),{surf},.T.)"))
        for rim,hole,forward in ((0,None,False),(2,1,False),(3,4,True),(5,None,True)):
            plane = placement(centres[rim],x_axis if forward else reverse,y_axis)
            surf = add(f"PLANE('',{plane})")
            bounds = [bound([orient(e,forward) for e in arcs[rim]])]
            if hole is not None:
                bounds.append(bound([orient(e,not forward) for e in arcs[hole]],False))
            faces.append(add(f"ADVANCED_FACE('',({','.join(bounds)}),{surf},.T.)"))
        return faces

    return brep("shaft","Stepped shaft","Solid stepped shaft in mm",
                created or datetime.now(timezone.utc),shape)
