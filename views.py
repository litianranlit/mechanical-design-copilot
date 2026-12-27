"""几何、变形曲线和离线计算书，所有尺寸均为 mm。"""

from decimal import Decimal
from math import cos, radians, sin

import plotly.graph_objects as go

from beam import Beam, Result
from report import centerline, curve_csv, curve_svg, report, shortfall
from solid import FACES, corners


def limit_table(steps, limit):
    """只使用计算后的数值，区间与表单可表示的十进制上限一致。"""
    data = [(0, None), *steps]
    body = []
    for i, (lo, row) in enumerate(data):
        hi = data[i + 1][0] if i + 1 < len(data) else None
        current = lo <= limit and (hi is None or limit < hi)
        left = f"{lo} ≤ d" if lo else "0 < d"
        interval = left + (f" < {hi}" if hi is not None else "")
        label = f"{row.height_mm} mm" if row else "无解"
        mass = f"{row.mass_kg} kg" if row else "—"
        mark = '<span class="limit-now">当前</span>' if current else ""
        body.append(f'<tr aria-current="{str(current).lower()}"><td>{interval.replace("<", "&lt;")} {mark}</td>'
                    f'<td>{label}</td><td>{mass}</td></tr>')
    return ('<div class="limit-window"><table aria-label="挠度上限与最轻截面">'
            '<thead><tr><th>上限 d（mm）</th><th>推荐高度</th><th>质量</th></tr></thead>'
            '<tbody>' + "".join(body) + '</tbody></table></div>')


def curve(beam: Beam, row: Result, best: Result | None = None):
    fig = go.Figure()
    compare = best is not None and row != best
    for candidate, label, color, dash in [
        (row, "查看", "#087970", "solid"),
        (best if compare else None, "推荐", "#64778d", "dash"),
    ]:
        if candidate is None:
            continue
        x, z = centerline(beam, candidate)
        fig.add_scatter(x=x, y=z, mode="lines+markers",
                        name=f"{label} {candidate.height_mm} mm",
                        line=dict(color=color, dash=dash, width=3 if label == "查看" else 2),
                        marker=dict(size=[0]*100 + [9], color=color),
                        hovertemplate="x = %{x:.5g} mm<br>竖向位移 %{y:.8g} mm<extra>%{fullData.name}</extra>")
    fig.add_hline(y=0, line_dash="dot", line_color="#8999a5")
    fig.update_layout(xaxis_title="距固定端 x / mm", yaxis_title="竖向位移 / mm",
                      hovermode="x unified", showlegend=compare,
                      legend=dict(orientation="h", y=1.02, yanchor="bottom"),
                      height=310, margin=dict(t=24, b=30, l=10, r=20))
    return fig


def camera_eye(front=False, angles=None):
    """正视从 −Y 看向原点。正方位角使相机向 +X 移动，正仰角使相机上升。"""
    if front:
        return dict(x=0, y=-2.5, z=0)
    if angles is None:
        return dict(x=0.95, y=-2.1, z=1.05)
    azimuth, elevation = map(radians, angles)
    radius = 2.5 * cos(elevation)
    return dict(x=radius*sin(azimuth), y=-radius*cos(azimuth), z=2.5*sin(elevation))


def geometry(beam: Beam, row: Result, *, overlay=False, candidates=None, front=False, angles=None):
    length, b, h = beam.length_mm, beam.width_mm, row.height_mm
    vertices = corners(beam, row)
    x, y, z = zip(*vertices)
    triangles = [tri for a, c, d, e in FACES for tri in [(a,c,d), (a,d,e)]]
    i, j, k = zip(*triangles)
    fig = go.Figure(go.Mesh3d(x=x, y=y, z=z, i=i, j=j, k=k, flatshading=True,
                               facecolor=["#263c50"]*2 + ["#39aca2"]*6 + ["#8ddbd0"]*2 + ["#269d94"]*2,
                               opacity=0.45 if overlay else 1, hoverinfo="skip"))
    # 显示真实棱线，省去三角剖分的对角线。
    edges = sorted({tuple(sorted((a, c))) for face in FACES
                    for a, c in zip(face, face[1:] + face[:1])})
    path = [pt for a, c in edges for pt in (vertices[a], vertices[c], (None,)*3)]
    ex, ey, ez = zip(*path)
    fig.add_scatter3d(x=ex, y=ey, z=ez, mode="lines", line=dict(width=2, color="#20465b"),
                      hoverinfo="skip")
    # 同组候选共用视域与变形倍率，选行时能直接比较截面和变形。
    group = candidates or [row]
    tallest = max(r.height_mm for r in group)
    span = max(length, b, tallest)
    size = span * 0.15
    tip = h/2
    orange = "#df6526"
    fig.add_scatter3d(x=[length]*2, y=[0]*2, z=[tip, tip+size],
                      line=dict(width=6, color=orange), mode="lines", hoverinfo="skip")
    # 箭头四棱锥的尖端落在自由端上缘中点。底面用同一 mm 坐标系构造。
    r = size / 10
    fig.add_mesh3d(x=[length, length-r, length+r, length+r, length-r],
                   y=[0, -r, -r, r, r], z=[tip] + [tip+size/3]*4,
                   i=[0,0,0,0,1,1], j=[2,3,4,1,2,3], k=[1,2,3,4,3,4],
                   color=orange, flatshading=True, hoverinfo="skip")
    low = -tallest/2
    if overlay:
        positions, offsets = centerline(beam, row)
        maximum = max(r.deflection_mm for r in group)
        scale = Decimal(str(size)) / Decimal(str(maximum))
        # 先归一化再缩放，保留悬臂梁形状，真实位移另存供悬停读取。
        displayed = [size * (v / maximum) for v in offsets]
        low = min(low, -size)
        fig.add_scatter3d(x=positions, y=[0]*len(positions), z=displayed, customdata=offsets,
                          mode="lines", line=dict(width=6, color="#a23d83"),
                          name=f"位移 ×{scale:.6g}",
                          hovertemplate="x = %{x:.5g} mm<br>实际位移 %{customdata:.8g} mm<extra>%{fullData.name}</extra>")
    # 明确每轴范围和相同比例的留白，避免自动范围改变长宽高比例。
    pad = span * 0.04
    bounds = [(0, length+r), (-max(b/2,r), max(b/2,r)), (low, tallest/2+size)]
    ranges = [[lo-pad, hi+pad] for lo, hi in bounds]
    spans = [hi-lo for lo, hi in ranges]
    aspect = {axis: 2.25 * (extent / max(spans)) for axis, extent in zip("xyz", spans)}
    fig.update_layout(showlegend=False, height=310, margin=dict(t=0,b=0,l=0,r=0),
                      scene=dict(aspectmode="manual", aspectratio=aspect,
                                 camera=dict(eye=camera_eye(front, angles),
                                             projection=dict(type="orthographic")),
                                 xaxis=dict(title="X / mm", range=ranges[0], nticks=5),
                                 yaxis=dict(visible=False, range=ranges[1]),
                                 zaxis=dict(visible=False, range=ranges[2]),
                                 annotations=[dict(x=0,y=0,z=tip,text="固定端",showarrow=False,yshift=20),
                                              dict(x=length,y=0,z=tip+size,text=f"{beam.force_n} N ↓", yshift=14,
                                                   showarrow=False)]))
    return fig


def section(beam: Beam, row: Result):
    """从自由端沿 −X 观察。正 Y 向右，正 Z 向上。"""
    b, h = beam.width_mm, row.height_mm
    fig = go.Figure(go.Scatter(x=[-b/2,b/2,b/2,-b/2,-b/2], y=[-h/2,-h/2,h/2,h/2,-h/2],
                               fill="toself", fillcolor="#8ddbd0", mode="lines",
                               line=dict(color="#20465b"), hoverinfo="skip"))
    fig.add_annotation(x=0, y=h/2, text=f"{beam.force_n} N", ax=0, ay=-44,
                       arrowhead=2, arrowwidth=3, arrowcolor="#df6526")
    fig.update_layout(height=310, margin=dict(t=12, b=20, l=10, r=10),
                      xaxis=dict(title="水平 Y / mm", range=[-.65*b,.65*b], constrain="domain"),
                      yaxis=dict(title="竖直 Z / mm", range=[-.62*h,.95*h], scaleanchor="x", scaleratio=1,
                                 constrain="domain"))
    return fig
