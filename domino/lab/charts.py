"""Local Plotly figures. All plotted points carry an observation or graph reference."""
from collections import defaultdict
from graphlib import TopologicalSorter
from html import escape
from math import cos, sin

import plotly.graph_objects as go

from domino.schemas.approval import Reviews
from .workspace import amount

TITANIUM, COPPER, GREEN, RED, AMBER = "#A8B0B6", "#E57835", "#4ADE80", "#F87171", "#FFB477"
STATE = {"approved": GREEN, "rejected": RED, "pending": AMBER, "revoked": "#A8B0B6"}
COLORS = {"PASS": GREEN, "FAIL": RED, "INVALID": AMBER, "INCOMPLETE": TITANIUM}
GRID = "rgba(168,176,182,.23)"


def label(name):
    return "AOV" if name == "aov" else escape(name.replace("_", " ").capitalize())


def style(fig, height=448):
    fig.update_layout(template="none", height=height, paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="#171B1E", margin=dict(l=12, t=36, b=12, r=16),
        font=dict(color="#E9ECEF", size=13), hoverlabel=dict(bgcolor="#171B1E", font_color="white"),
        legend=dict(orientation="h", y=-.04, x=0), uirevision="lab")
    fig.update_xaxes(gridcolor=GRID, automargin=True)
    fig.update_yaxes(gridcolor=GRID, automargin=True)
    return fig


def scene(fig, titles):
    axes = {a+"axis": dict(title=t, visible=bool(t), gridcolor=GRID, showbackground=False,
                           zerolinecolor=GRID, tickfont_size=11) for a, t in zip("xyz", titles)}
    if titles[0] == "Causal depth":
        axes["xaxis"].update(dtick=1, showgrid=True, showline=True, linecolor="#788085")
    else:
        for ax in axes.values():
            ax.update(nticks=5)
    fig.update_layout(scene=dict(**axes, dragmode="orbit", aspectmode="manual",
        aspectratio=dict(x=1.32, y=.85, z=.76), camera_eye=dict(x=.5, y=-2.14, z=.68),
        camera_center=dict(x=0, y=0, z=-.12)))
    return style(fig, 464)


def depths(proposal):
    parents = {"decision": set()}
    for edge in proposal.links:
        parents.setdefault(edge.effect, set()).add(edge.cause)
    result = {}
    for node in TopologicalSorter(parents).static_order():
        result[node] = max((result[p]+1 for p in parents[node]), default=0)
    return result


def causal(proposal, statuses, focus, three=True, metrics=()):
    levels = depths(proposal)
    bands = defaultdict(list)
    for node, d in levels.items():
        bands[d].append(node)
    coords = {}
    for d, nodes in bands.items():
        for j, n in enumerate(nodes):
            coords[n] = (d, j - (len(nodes)-1)/2 + .22*sin(d*2), .34 if len(nodes)>1 and j else .34*cos(d*1.6+j))
    small = len(coords) == 2
    if small:
        coords = {n:(d, 0, .12 - .24*d) for n,d in levels.items()}
    fig = go.Figure()
    for e in proposal.links:
        a, b = coords[e.cause], coords[e.effect]
        color = STATE[statuses[e.identifier]]
        line = dict(x=[a[0], b[0]], y=[a[1], b[1]], mode="lines", showlegend=False,
                    line=dict(color=color, width=4 if three else 2),
                    hovertemplate=escape(e.reasoning)+"<extra></extra>")
        if three:
            fig.add_trace(go.Scatter3d(**line, z=[a[2], b[2]]))
            x, y, z = [u+.72*(v-u) for u, v in zip(a, b)]
            fig.add_trace(go.Cone(x=[x], y=[y], z=[z], u=[b[0]-a[0]], v=[b[1]-a[1]], w=[b[2]-a[2]],
                sizemode="absolute", sizeref=.055 if small else .14, showscale=False, colorscale=[color, color],
                hoverinfo="skip", showlegend=False))
        else:
            fig.add_trace(go.Scatter(**line))
            fig.add_annotation(ax=a[0], ay=a[1], x=b[0], y=b[1], axref="x", ayref="y",
                arrowcolor=color, arrowhead=2, arrowsize=1.6, standoff=14, text="")
    known = set()
    for node, (x, y, z) in coords.items():
        kind, color = (("Decision", COPPER) if node == "decision" else
                       ("Event", TITANIUM) if node in proposal.events else
                       ("Unknown", "#959FA6") if node in proposal.gaps else
                       ("Metric", "#E9ECEF") if node in metrics else ("Input", "#C6CDD1"))
        title = label(node)
        short = title if len(title) <= 19 else title[:16]+"…"
        incoming = [f"{e.direction} · {statuses[e.identifier]}" for e in proposal.links if e.effect == node]
        args = dict(x=[x], y=[y], name=kind, showlegend=kind not in known, mode="markers+text",
                    text=[short], textposition="top center" if small else "middle right" if three and node in {"delivery_burden", "aov"} else
                    "bottom center" if node in {"orders","aov","delivery_burden"} else "top center",
                    marker=dict(color=color, size=(10 if three else 20) + 2*(focus == node),
                                line=dict(width=2, color="white" if focus == node else color)),
                    hovertemplate=f"{title} · depth {x}<br>"+"<br>".join(incoming)+"<extra></extra>")
        known.add(kind)
        fig.add_trace(go.Scatter3d(**args, z=[z]) if three else go.Scatter(**args))
    if three:
        scene(fig, ("Causal depth", "", ""))
        # An explicit volume keeps a single edge and its arrow out of autorange heuristics.
        for axis, values, minimum in zip("xyz", zip(*coords.values()), (.4, .35, .14)):
            low, high = min(values), max(values)
            pad = max(minimum, (high-low)*.16)
            fig.layout.scene[axis+"axis"].range = [low-pad, high+pad]
        fig.update_layout(uirevision=Reviews.fingerprint(proposal),
                          scene_camera_center=dict(x=0, y=0, z=-.04))
        if small:
            fig.update_layout(scene_aspectratio=dict(x=1.42, y=.6, z=.52),
                              scene_camera_eye=dict(x=.22, y=-2.1, z=.46))
        return fig
    spread = max(1.4, max(abs(y) for _,y,_ in coords.values())+.5)
    fig.update_yaxes(visible=False, range=[-spread, spread])
    fig.update_xaxes(title="Causal depth", dtick=1, range=[-.65, max(levels.values())+.85])
    return style(fig, 400).update_layout(legend_y=-.23)


def unit(axis):
    return f"{label(axis.variable)} · {escape(axis.unit)}"


def landscape(envs, axes, rule, three=True, domain=(), focus=None):
    units = {a.variable: escape(a.unit) for a in domain or axes}
    x, y = axes
    fig = go.Figure()
    title = f"Margin · {escape(rule.unit)}"
    for status, color in COLORS.items():
        points = [(i, e, e.original.tests[rule.identifier]) for i, e in enumerate(envs)
                  if e.original.tests[rule.identifier].status == status]
        if not points:
            continue
        unavailable = status in ("INVALID", "INCOMPLETE")
        args = dict(x=[float(e.inputs[x.variable]) for _, e, _ in points],
                    y=[float(e.inputs[y.variable]) for _, e, _ in points],
                    mode="markers", name=status, marker=dict(color=color, size=5 if three else 9,
                        symbol="x" if unavailable else "circle", opacity=.86),
                    customdata=[i for i, _, _ in points],
                    text=[f"Assignment {i+1} · {status}<br>" + "<br>".join(
                          f"{label(k)} {v} {units.get(k, '')}" for k, v in e.inputs.items()) +
                          f"<br>{title} {t.margin if t.margin is not None else 'unavailable'}"
                          for i, e, t in points], hovertemplate="%{text}<extra></extra>")
        if focus is not None:
            if any(i == focus for i, _, _ in points) and not (three and unavailable):
                point = envs[focus]
                tip = dict(x=float(point.inputs[x.variable]), y=float(point.inputs[y.variable]),
                           text=f"#{focus+1}", arrowcolor=COPPER, arrowwidth=2, ax=35, ay=-32,
                           bgcolor=COPPER, font=dict(color="#171B1E"), borderpad=3)
                if three:
                    tip["z"] = float(point.original.tests[rule.identifier].margin)
                    fig.update_layout(scene_annotations=[tip])
                else:
                    fig.add_annotation(**tip)
            args["marker"]["size"] = [10 if i == focus else (5 if three else 9) for i, _, _ in points]
        # Missing margins cannot be plotted at an invented z coordinate.
        if three and unavailable:
            continue
        fig.add_trace(go.Scatter3d(**args, z=[float(t.margin) for _, _, t in points])
                      if three else go.Scatter(**args))
    if three:
        return scene(fig, (unit(x), unit(y), title))
    fig.update_layout(xaxis_title=unit(x), yaxis_title=unit(y))
    return style(fig)


def bins(envs, spec, x, y):
    def groups(axis):
        idx = spec.axes.index(axis)
        end = axis.lattice[3]
        width = max(1, (end+12)//12)
        labels = []
        for start in range(0, end+1, width):
            lo, hi = amount(axis, start), amount(axis, min(end, start+width-1))
            labels.append(str(lo) if lo == hi else f"{lo}–{hi}")
        return labels, idx, width
    xs, i, dx = groups(x)
    ys, j, dy = groups(y)
    cells = defaultdict(list)
    for n, e in enumerate(envs):
        cells[e.ticks[j]//dy, e.ticks[i]//dx].append(n)
    return xs, ys, cells


def heat(envs, rule, xs, ys, cells, focus=None):
    z, hover, counts = [], [], []
    for j in range(len(ys)):
        line, tips, numbers = [], [], []
        for i in range(len(xs)):
            states = [envs[n].original.tests[rule.identifier].status for n in cells.get((j, i), ())]
            fail, passed = states.count("FAIL"), states.count("PASS")
            usable = fail + passed
            line.append(fail/usable if usable else None)
            numbers.append(f"{fail}/{usable}" if usable else "N/A" if states else "·")
            tips.append("<br>".join(f"{s} {states.count(s)}" for s in COLORS) if states else "Unevaluated")
        z.append(line)
        hover.append(tips)
        counts.append(numbers)
    fig = go.Figure(go.Heatmap(x=xs, y=ys, z=z, text=counts, texttemplate="%{text}",
        textfont=dict(color="#E9ECEF", size=11), customdata=hover, xgap=3, ygap=3,
        hovertemplate="%{x} / %{y}<br>%{customdata}<extra></extra>", zsmooth=False,
        colorscale=[[0, "#174632"], [.5, "#41494E"], [1, "#872F34"]],
        zmin=0, zmax=1, colorbar=dict(tickformat=".0%", thickness=10, title="Failed")))
    if focus in cells:
        j, i = focus
        fig.add_shape(type="rect", x0=i-.49, x1=i+.49, y0=j-.49, y1=j+.49,
                      line=dict(color=COPPER, width=3))
    fig.update_xaxes(type="category", tickangle=-40)
    fig.update_yaxes(type="category")
    return style(fig, 485)


def battle(report, alt):
    fig = go.Figure()
    for name, stats, color in (("Original", report.original, TITANIUM), ("Alternative", alt.summary, COPPER)):
        fig.add_bar(x=list(stats.counts), y=list(stats.counts.values()), name=name,
                    marker_color=color, text=list(stats.counts.values()), textposition="outside", cliponaxis=False)
    fig.update_layout(barmode="group", margin_t=48, yaxis_title="Assignments")
    return style(fig, 320)


def timeline(versions, selected, focus, markers=None):
    fig = go.Figure()
    positions = {v.identifier: (int(v.mutation is not None), -i) for i, v in enumerate(versions)}
    positions[versions[0].identifier] = (0, -len(versions)/2)
    for v in versions:
        x, y = positions[v.identifier]
        if v.mutation:
            px, py = positions[v.mutation.parent]
            fig.add_scatter(x=[px, .38, .62, x], y=[py, py, y, y], mode="lines",
                line=dict(shape="hv", color="#788085", width=2), hoverinfo="skip")
        title = "Original" if not v.mutation else " · ".join(
            f"{label(k)} {pair[1]}" for k, pair in v.mutation.changes.items())
        if v == selected:
            title += " · Selected"
        tags = (markers or {}).get(v.identifier, "")
        fig.add_scatter(x=[x], y=[y], text=[title + tags], mode="markers+text",
            marker=dict(size=18 if focus == v else 11, color=COPPER if focus == v else TITANIUM, symbol="diamond" if v.mutation else "square"),
            textposition="middle right" if x else "top center",
            hovertemplate=escape(v.identifier[:14])+"<extra></extra>")
    fig.update_xaxes(visible=False, range=[-.32, 2.15])
    fig.update_yaxes(visible=False)
    fig.update_layout(showlegend=False)
    return style(fig, min(780, max(260, len(versions)*52)))
