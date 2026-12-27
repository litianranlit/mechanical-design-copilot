"""轴向安装位置图与内力、位移曲线数据。"""
from math import hypot
from advisor import num,exact
from shaft import compliance
from shaft_geometry import profile


def layout(spec,D):
    """X 向按长度比例定位，径向放大。固定文字区独立于两轮毂间距。"""
    s = spec
    scale = 816/float(s.length)
    def X(x):
        return 52+(x+s.seat/2)*scale
    a,b = X(0),X(s.span)
    ring = profile(s,D)
    pts = " ".join(f"{X(x):.4f},{142-31*r/(D/2):.4f}"
                   for x,r in (*ring,*((x,-r) for x,r in reversed(ring))))
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 294" role="img" '
             'aria-label="双支承传动轴轴向安装位置示意，尺寸单位毫米">',
             '<defs><pattern id="seat" patternUnits="userSpaceOnUse" width="6" height="6">'
             '<path d="M0 6L6 0" stroke="#579487" stroke-width="1.6"/></pattern></defs>',
             '<rect width="920" height="294" rx="12" fill="#f2f7f9"/>',
             '<g font-family="Segoe UI, Microsoft YaHei, sans-serif" font-size="15" fill="#143e54">',
             f'<polygon points="{pts}" fill="#c7dce4" stroke="#214b60" stroke-width="2"/>',
             '<path d="M28 142H892" stroke="#608193" stroke-dasharray="15 6 3 6"/>']
    for tag,x,txt,align in (("A",a,32,"start"),("B",b,888,"end")):
        w = scale*s.seat
        parts.extend([f'<rect x="{x-w/2}" y="95" width="{w}" height="94" fill="url(#seat)" '
                      'stroke="#198473" stroke-width="1.5"/>',
                      f'<path d="M{x-9} 202l9 -12 9 12Z" fill="#198473"/>',
                      f'<text x="{txt}" y="30" text-anchor="{align}" font-weight="600" '
                      f'fill="#136e5e">轴承 {tag}</text>',
                      f'<path d="M{txt+(24 if tag=="A" else -24)} 40L{x} 91" stroke="#198473"/>'])
    for i,x,anchor in ((1,s.x1,300),(2,s.x2,620)):
        w = s.hub_width*scale
        parts.extend([f'<rect x="{X(x)-w/2}" y="85" width="{w}" height="114" rx="3" '
                      'fill="#d87a20" fill-opacity=".22" stroke="#bb6418" stroke-width="1.8"/>',
                      f'<text x="{anchor}" y="30" text-anchor="middle" font-weight="600" fill="#974d09">'
                      f'轮毂 {i} · x = {num(x)}</text>',
                      f'<path d="M{anchor} 40L{X(x)} 85V199" fill="none" stroke="#b25c12" stroke-dasharray="5 3"/>'])
    parts.extend([f'<text x="460" y="70" font-size="14" font-weight="600" text-anchor="middle">轴身 Ø{num(D)}</text>',
                  f'<path d="M{a} 209v25m0 -12H{b}m0 -13v25" stroke="#39647b" fill="none"/>',
                  f'<text x="460" y="216" font-size="14" text-anchor="middle">跨距 {num(s.span)}</text>',
                  '<path d="M52 242v24m0 -12H868m0 -12v24" stroke="#39647b" fill="none"/>',
                  f'<text x="460" y="248" font-size="14" text-anchor="middle">总长 {s.length:.10g}</text>',
                  f'<text x="460" y="281" text-anchor="middle" fill="#46697c" font-size="14">'
                  f'轴颈 Ø{num(s.journal)} × {num(s.seat)}　·　轮毂宽 {num(s.hub_width)}　·　mm　·　径向示意</text>',
                  '</g></svg>'])
    return "".join(parts)


def curves(s,o,r):
    """弯矩与位移的采样只供画图，筛选使用解析截面和轮毂中心计算值。"""
    a,b,L = map(exact,(s.x1,s.x2,s.span))
    knots = sorted({a,b,exact(s.seat)/2,L-exact(s.seat)/2,*(L*i/80 for i in range(81))})
    x,y,z,h,m = [],[],[],[],[]
    left = r.reactions[0]
    u,v = r.actions[:2],r.actions[2:4]
    for p in knots:
        ca = compliance(s,o.diameter,a,p)
        cb = compliance(s,o.diameter,b,p)
        vy,vz = (ca*f+cb*g for f,g in zip(u,v))
        moment = [-R*p-f*max(p-a,0)-g*max(p-b,0) for R,f,g in zip(left,u,v)]
        x.append(float(p))
        y.append(float(vy))
        z.append(float(vz))
        h.append(hypot(vy,vz))
        m.append(hypot(*moment)/1000)
    return x,y,z,h,m
