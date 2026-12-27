"""联合选型的几何输出。梁轴沿 X，截面宽、高分别沿 Y、Z。"""
from collections import Counter
from html import escape
from math import cos, sin, tau, hypot

from beam import positive
from portfolio import RECT, BOX, ROUND, PIPE, CIRCULAR, I, num

SEGMENTS = 128


def _check(s, length=None):
    if s.invalid:
        raise ValueError(s.invalid)
    dims = [s.b, s.h]
    if s.t:
        dims.extend((s.t, s.h-2*s.t))
        if s.kind == I:
            dims.append((s.b-s.t)/2)
        elif s.kind == BOX:
            dims.append(s.b-2*s.t)
    if length is not None:
        positive("梁长",length)
        dims.append(length)
    if min(dims) < 1e-6 or max(dims) > 1e8 or max(dims) / min(dims) > 1e10:
        raise ValueError("尺寸或长宽比超出几何输出精度，请核对单位。")


def _box(b, h):
    return [(-b,-h), (b,-h), (b,h), (-b,h)]


def _paths(s):
    """矩形和工字形的无圆角边界，圆形返回半径。"""
    y, z, t = s.b/2, s.h/2, s.t or 0
    if s.kind in CIRCULAR:
        return [z, z-t] if t else [z]
    if s.kind == I:
        d, w = z-t, t/2
        return [[(-y,-z),(y,-z),(y,-d),(w,-d),(w,d),(y,d),
                 (y,z),(-y,z),(-y,d),(-w,d),(-w,-d),(-y,-d)]]
    loops = [_box(y,z)]
    if t:
        loops.append(_box(y-t,z-t)[::-1])
    return loops


def diagram(s):
    _check(s)
    scale = 138 / max(s.b, s.h)
    paths = []
    for path in _paths(s):
        if s.kind in CIRCULAR:
            r = path*scale
            paths.append(f"M {-r} 0 A {r} {r} 0 1 0 {r} 0 A {r} {r} 0 1 0 {-r} 0 Z")
        else:
            paths.append("M " + " L ".join(f"{x*scale} {-y*scale}" for x,y in path) + " Z")
    b, h = s.b*scale/2, s.h*scale/2
    name = escape(s.kind + " " + s.size)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{name}" '
            'viewBox="-135 -104 270 220" style="max-width:340px;width:100%;display:block;margin:auto">'
            f'<title>{name}</title><rect x="-135" y="-104" width="270" height="220" rx="9" fill="#eff6f6"/>'
            f'<path d="{" ".join(paths)}" fill-rule="evenodd" fill="#137f79" stroke="#095357" stroke-width=".65"/>'
            '<path d="M-83 0 H83 M0 -80 V80" stroke="#418d94" stroke-dasharray="5 3" stroke-width=".8"/>'
            f'<path d="M{-b} 82 H{b} M{-b} 78 V86 M{b} 78 V86 M87 {-h} V{h} M83 {-h} H91 M83 {h} H91" '
            'stroke="#477184" stroke-width=".9" fill="none"/>'
            '<g font-size="11" text-anchor="middle" font-family="system-ui" fill="#194455">'
            f'<text y="99">{num(s.b)} mm</text><text transform="translate(104 0) rotate(-90)">{num(s.h)} mm</text>'
            f'<text y="-84">{escape(s.kind)}' + (f'　t = {num(s.t)} mm' if s.t else '') + '</text></g></svg>')


def dxf(s):
    """截面轮廓独立闭合，圆和圆环保留解析圆，图纸单位为毫米。"""
    _check(s)
    parts = [0,"SECTION",2,"HEADER",9,"$ACADVER",1,"AC1015",9,"$INSUNITS",70,4,0,"ENDSEC",
             0,"SECTION",2,"ENTITIES"]
    for i,path in enumerate(_paths(s)):
        layer = "BORE" if i else "PROFILE"
        if s.kind in CIRCULAR:
            parts.extend([0,"CIRCLE",100,"AcDbEntity",8,layer,100,"AcDbCircle",10,0,20,0,30,0,40,path])
        else:
            parts.extend([0,"LWPOLYLINE",100,"AcDbEntity",8,layer,100,"AcDbPolyline",90,len(path),70,1])
            for x,y in path:
                parts.extend([10,x,20,y])
    parts += [0,"ENDSEC",0,"EOF"]
    return ("\r\n".join(map(str,parts)) + "\r\n").encode("ascii")


def _cap(s):
    """端面三角片逆时针排列，等厚工字形与矩形管采用同一组分割线。"""
    y, z, t = s.b/2, s.h/2, s.t or 0
    if s.kind in CIRCULAR:
        angles = [tau*i/SEGMENTS for i in range(SEGMENTS)]
        def ring(r):
            return [(r*cos(a),r*sin(a)) for a in angles]
        outer, inner = ring(z), ring(z-t)
        for i in range(SEGMENTS):
            a, b = outer[i-1], outer[i]
            if s.kind == ROUND:
                yield (0.,0.), a, b
            else:
                yield inner[i-1], a, b
                yield inner[i-1], b, inner[i]
        return
    w = t/2 if s.kind == I else y-t
    ys, zs = ([-y,-w,w,y], [-z,t-z,z-t,z]) if t else ([-y,y],[-z,z])
    for i,(a,b) in enumerate(zip(ys,ys[1:])):
        for j,(c,d) in enumerate(zip(zs,zs[1:])):
            if j == 1 and ((s.kind == BOX and i == 1) or (s.kind == I and i != 1)):
                continue
            yield (a,c), (b,c), (b,d)
            yield (a,c), (b,d), (a,d)


def mesh(s, length):
    _check(s, length)
    points, faces, index = [], [], {}
    edges = Counter()

    def vertex(x, yz):
        pt = (x,*yz)
        if pt not in index:
            index[pt] = len(points)
            points.append(pt)
        return index[pt]

    for a,b,c in _cap(s):
        faces.extend([tuple(vertex(0,pt) for pt in (c,b,a)),
                      tuple(vertex(length,pt) for pt in (a,b,c))])
        edges.update(((a,b),(b,c),(c,a)))
    # 内部相邻单元的共享边抵消，余边（包括内孔）沿梁长形成侧壁。
    for a,b in edges:
        if (b,a) not in edges:
            i,j,k,m = vertex(0,a), vertex(0,b), vertex(length,b), vertex(length,a)
            faces.extend(((i,j,k),(i,k,m)))
    return points, faces


def stl(s, length):
    pts, faces = mesh(s,length)
    return mesh_stl(pts,faces,"beam_mm")


def mesh_stl(pts,faces,name):
    def xyz(p):
        return " ".join(format(v,".17g") for v in p)
    out = ["solid "+name]
    for indices in faces:
        a,b,c = [pts[i] for i in indices]
        u = [b[i]-a[i] for i in range(3)]
        v = [c[i]-a[i] for i in range(3)]
        n = [u[i-2]*v[i-1] - u[i-1]*v[i-2] for i in range(3)]
        norm = hypot(*n)
        if not norm:
            raise ValueError("模型含退化三角形，无法导出。")
        out.append("  facet normal " + xyz(x/norm for x in n))
        out.append("    outer loop")
        out.extend("      vertex " + xyz(pt) for pt in (a,b,c))
        out.extend(("    endloop","  endfacet"))
    out.append("endsolid "+name)
    return ("\n".join(out)+"\n").encode("ascii")
