"""轴系网页绘图。图形始终从当前查看项、同一份物料清单和当前求解结果构造。"""
from math import asin, atan2, cos, pi, sin

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from rotor import parts


def _ring(radius, slot=None):
    """截面轮廓，缺口与正 Z 轴对齐。"""
    delta = asin(slot[0]/radius) if slot else 0
    start = pi/2+delta
    angles = [start + 2*(pi-delta)*i/96 for i in range(97 if slot else 96)]
    points = [(radius*cos(a), radius*sin(a)) for a in angles]
    if slot:
        points.extend(((slot[0], slot[1]), (-slot[0], slot[1])))
    return points


def _sweep(x, length, outer, inner=None):
    n = len(outer)
    xyz = [(u, y, z) for loop in (outer, inner or []) for u in (x, x+length) for y, z in loop]
    faces = []
    if not inner:
        xyz.extend(((x, 0., 0.), (x+length, 0., 0.)))
    for i in range(n):
        j = (i+1) % n
        faces.extend(((i, j, j+n), (i, j+n, i+n)))
        if inner:
            a, b = i+2*n, j+2*n
            faces.extend(((a, b+n, b), (a, a+n, b+n), (i, a, b), (i, b, j),
                          (i+n, j+n, b+n), (i+n, b+n, a+n)))
        else:
            faces.extend(((2*n, j, i), (2*n+1, i+n, j+n)))
    return xyz, faces


def _surface(points, faces, label, color, **style):
    x, y, z = zip(*points)
    i, j, k = zip(*faces)
    return go.Mesh3d(x=x, y=y, z=z, i=i, j=j, k=k, color=color, name=label,
                     hovertemplate=label+"<br>X %{x:.4g} · Y %{y:.4g} · Z %{z:.4g} mm<extra></extra>",
                     flatshading=True, lighting=dict(ambient=.72, diffuse=.63, specular=.2),
                     **style)


def _scene(figure, key):
    figure.update_layout(height=405, margin=dict(l=2, r=2, t=5, b=0),
                         legend=dict(orientation="h", y=0, yanchor="top"), uirevision=key,
                         scene=dict(aspectmode="data", bgcolor="#f1f6f8",
                                    xaxis=dict(title="X · mm", showbackground=False),
                                    yaxis=dict(title="Y", showbackground=False, showticklabels=False, nticks=3),
                                    zaxis=dict(title="Z", showbackground=False, nticks=4),
                                    camera=dict(eye=dict(x=1.0, y=-2.15, z=1.03),
                                                projection=dict(type="orthographic"))))
    return figure


def assembly(study, row, exploded=False):
    items = parts(study, row)
    s = study.plan.spec
    d, r = row.diameter, row.diameter/2
    figure = go.Figure()
    edge = s.seat/2
    journal = _ring(s.journal/2)
    hub = _ring(r)
    intervals = [(-edge, edge, journal)]
    last = edge
    if s.key:
        shaft_cut = _ring(r, (s.key.width/2, r-s.key.height/2))
        hub = _ring(r, (s.key.width/2, r+s.key.height/2))
        for part in items:
            if part.tag.startswith("key"):
                intervals.extend(((last, part.start, _ring(r)), (part.start, part.end, shaft_cut)))
                last = part.end
    intervals.extend(((last, s.span-edge, _ring(r)), (s.span-edge, s.span+edge, journal)))
    for i, (a, b, loop) in enumerate(intervals):
        if b > a:
            figure.add_trace(_surface(*_sweep(a, b-a, loop), "阶梯轴", "#9cb0be",
                                      legendgroup="shaft", showlegend=i == 0))
    gap = max(8, s.hub_width*.4)
    for p in items[1:]:
        left = p.tag.endswith(("A", "1"))
        start = p.start
        if p.tag.startswith("key"):
            half, height = s.key.width/2, s.key.height/2
            zm = r+(study.settings.layout.hub_od*.9 if exploded else 0)
            loop = [(-half, -height), (half, -height), (half, height), (-half, height)]
            xyz, faces = _sweep(start, p.length, loop)
            coords = [(x, y, z+zm) for x, y, z in xyz]
            figure.add_trace(_surface(coords, faces, p.label, "#ec9829", showlegend=True))
            continue
        if p.tag.startswith("hub"):
            hole, color, distance = hub, "#168582", gap
        elif p.tag.startswith("bearing"):
            hole, color, distance = _ring(p.bore/2), "#355b9b", s.hub_width+3*gap+edge
        else:
            hole, color, distance = _ring(p.bore/2), "#c97b4e", s.hub_width+2*gap
        angles = [atan2(z, y) for y, z in hole]
        outside = [(p.od*cos(a)/2, p.od*sin(a)/2) for a in angles]
        if exploded:
            start = -edge-distance-p.length if left else s.span+edge+distance
        label = p.label + (" · "+p.note.split()[0] if p.tag.startswith("bearing") else "")
        figure.add_trace(_surface(*_sweep(start, p.length, outside, hole), label, color, showlegend=True))
    return _scene(figure, f"assembly-{exploded}")


def field_chart(field, spec):
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.12)
    xs = [n.x for n in field.nodes]
    for label, ys, color in (("合位移", [n.displacement for n in field.nodes], "#007672"),
                             ("Y 分量", [n.y for n in field.nodes], "#4b69a8"),
                             ("Z 分量", [n.z for n in field.nodes], "#cf7131")):
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines+markers", marker_size=5, name=label,
                                 line_color=color), row=1, col=1)
    fig.add_trace(go.Scatter(x=[x for a, b in zip(xs, xs[1:]) for x in (a, b)],
                             y=[v for e in field.elements for v in (e.stress_left, e.stress_right)],
                             name="端点等效应力", mode="lines+markers", marker_size=4, line_color="#673d80"),
                  row=2, col=1)
    for x in (spec.x1, spec.x2):
        fig.add_vline(x=x, line_dash="dot", line_color="#a7b3ba")
    fig.update_yaxes(title="位移 mm", row=1, col=1)
    fig.update_yaxes(title="应力 MPa", row=2, col=1)
    fig.update_xaxes(title="轴向位置 X（mm）", row=2, col=1)
    fig.update_layout(height=445, margin=dict(t=15, b=5, l=5, r=8), legend_orientation="h")
    return fig


def damage_chart(row):
    fig = go.Figure()
    stations = row.fatigue.stations
    for i in range(len(stations[0].blocks)):
        fig.add_bar(name=f"组合 {i+1}", x=[s.label for s in stations],
                    y=[s.blocks[i].damage for s in stations])
    fig.update_layout(height=300, barmode="stack", margin=dict(l=5, r=8, t=20, b=8),
                      colorway=["#137b79", "#d9832a", "#4664ab", "#865b8c", "#65964a", "#8d4029", "#223e50", "#3d94ab"],
                      legend_orientation="h", yaxis_title="目标运行时间内的损伤 D")
    return fig


def sensitivity_chart(points, row, case, share, percent):
    fig = go.Figure()
    a, b = (s.chosen.bearing.code for s in row.supports)
    for key, name, color in (("left", "A 端 "+a, "#116b8c"), ("right", "B 端 "+b, "#bc561a"),
                             ("damage", "轴疲劳损伤 D", "#127b62")):
        fig.add_scatter(x=[p.percent for p in points], y=[getattr(p, key) for p in points],
                        mode="lines", name=name, line=dict(width=2.5, color=color),
                        hovertemplate="%{y:.5g}<extra>"+name+"</extra>")
    fig.add_hline(y=1, line_dash="dot", line_color="#ae373a")
    fig.add_vline(x=share, line_dash="dash", line_color="#506176")
    fig.add_vline(x=percent, line_dash="solid", line_color="#26344c")
    fig.update_layout(height=340, hovermode="x unified", margin=dict(l=10,r=12,t=25,b=15),
                      xaxis_title=f"组合 {case} 运行占比（%） · 虚线为原值，实线为预演",
                      yaxis_title="寿命消耗比例", yaxis_rangemode="tozero", legend_orientation="h")
    return fig


def solid_plot(field, scale, stress=True):
    points = field.grid.xyz + scale*field.disp
    triangles, values = [], []
    for index, triangle in field.grid.triangles():
        triangles.append(triangle)
        values.append(field.vm[index])
    label = "单元中心 MPa" if stress else "位移 mm"
    if not stress:
        values = (field.disp**2).sum(axis=1)**.5
    fig = go.Figure(_surface(points, triangles, label, None, intensity=values,
                             intensitymode="cell" if stress else "vertex", colorscale="Viridis",
                             colorbar=dict(title=label, orientation="h", thickness=12, len=.7, y=-.07)))
    fig.data[0].hovertemplate = label+" · %{intensity:.5g}<extra></extra>"
    return _scene(fig, "solid")
