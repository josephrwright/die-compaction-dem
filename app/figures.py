"""Figures for the dashboard: die geometry, PSD histogram, virtual micrograph, compaction plan.

Pure functions of a CaseConfig / CasePlan, so they can be tested without a browser.
"""
from __future__ import annotations

import base64
import math
import random
from typing import List, Tuple

import plotly.graph_objects as go

from diegen.config import CaseConfig
from diegen.generate import mesh_triangles
from diegen.plan import CasePlan
from diegen.psd import sample_diameters as _psd_sample

# Reference categorical slots 1-3 (validated together) + neutrals
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
GREY, INK, INK2, GRID = "#9c9c9c", "#191919", "#666666", "#e6e6e6"
FONT = dict(family="Inter, Segoe UI, Helvetica, Arial, sans-serif", size=12, color=INK)


def _base_layout(fig: go.Figure, height: int):
    fig.update_layout(height=height, font=FONT, paper_bgcolor="white", plot_bgcolor="white",
                      margin=dict(l=10, r=10, t=36, b=10), hoverlabel=dict(font=FONT, bgcolor="white"))
    return fig


# --------------------------------------------------------------------------
# Die geometry (3D)
# --------------------------------------------------------------------------
def _mesh_trace(tris, name, color, opacity, dz=0.0):
    xs, ys, zs, I, J, K = [], [], [], [], [], []
    for n, t in enumerate(tris):
        for v in t:
            xs.append(v[0] * 1e3); ys.append(v[1] * 1e3); zs.append((v[2] + dz) * 1e3)
        I.append(3 * n); J.append(3 * n + 1); K.append(3 * n + 2)
    return go.Mesh3d(x=xs, y=ys, z=zs, i=I, j=J, k=K, name=name, color=color, opacity=opacity,
                     flatshading=True, showlegend=True, hoverinfo="name")


def _cyl_trace(r, z0, z1, name, color, opacity, n=48):
    th = [2 * math.pi * i / n for i in range(n)]
    xs = [r * math.cos(t) * 1e3 for t in th] * 2 + [0, 0]
    ys = [r * math.sin(t) * 1e3 for t in th] * 2 + [0, 0]
    zs = [z0 * 1e3] * n + [z1 * 1e3] * n + [z0 * 1e3, z1 * 1e3]
    I, J, K = [], [], []
    for i in range(n):
        a, b = i, (i + 1) % n
        I += [a, a, 2 * n, 2 * n + 1]; J += [b, b + n, b, b + n]; K += [b + n, a + n, a, a + n]
    return go.Mesh3d(x=xs, y=ys, z=zs, i=I, j=J, k=K, name=name, color=color, opacity=opacity,
                     showlegend=True, hovertemplate=f"{name}<br>z {z0*1e3:.2f}–{z1*1e3:.2f} mm<extra></extra>")


def die_figure(cfg: CaseConfig, plan: CasePlan, height: int = 520) -> go.Figure:
    die_t, punch_t = mesh_triangles(cfg)
    traces = [
        _mesh_trace(die_t, "Die", GREY, 0.18),
        _cyl_trace(plan.fill_radius, plan.fill_z_lo, plan.fill_z_hi, "Insertion region", ORANGE, 0.25),
        _cyl_trace(cfg.die.radius * 0.999, 0, plan.bed_height_est, "Settled bed (est.)", AQUA, 0.55),
        _mesh_trace(punch_t, "Punch at start", BLUE, 0.9, dz=plan.z_start_est),
    ]
    fig = go.Figure(traces)
    if plan.z_final is not None:
        fz = plan.z_final * 1e3
        th = [2 * math.pi * i / 60 for i in range(61)]
        fig.add_trace(go.Scatter3d(x=[cfg.punch.radius * 1e3 * math.cos(t) for t in th],
                                   y=[cfg.punch.radius * 1e3 * math.sin(t) for t in th], z=[fz] * 61,
                                   mode="lines", line=dict(color=BLUE, width=4, dash="dash"), name="Punch at end",
                                   hovertemplate=f"Punch end z = {fz:.3f} mm<extra></extra>"))
    _base_layout(fig, height)
    fig.update_layout(title=dict(text="Die geometry", x=0, font=dict(size=14)),
                      margin=dict(l=0, r=0, t=36, b=0), legend=dict(orientation="h", y=-0.02, x=0),
                      scene=dict(aspectmode="data", xaxis_title="x [mm]", yaxis_title="y [mm]", zaxis_title="z [mm]",
                                 camera=dict(eye=dict(x=1.9, y=1.9, z=0.75), center=dict(x=0, y=0, z=-0.12))))
    return fig


# --------------------------------------------------------------------------
# PSD histogram with cumulative curve
# --------------------------------------------------------------------------
def psd_figure(plan: CasePlan, basis: str = "volume", height: int = 520) -> go.Figure:
    ps = plan.powder
    cls = sorted(ps.classes, key=lambda c: c.diameter)
    d_um = [c.diameter * 1e6 for c in cls]
    lo = [(c.lo if c.hi > c.lo else c.diameter * 0.98) * 1e6 for c in cls]
    hi = [(c.hi if c.hi > c.lo else c.diameter * 1.02) * 1e6 for c in cls]
    edges = [lo[0]] + hi
    widths = [b - a for a, b in zip(lo, hi)]
    centers = [0.5 * (a + b) for a, b in zip(lo, hi)]
    frac = [100 * (c.mass_fraction if basis == "volume" else c.number_fraction) for c in cls]
    counts = [ps.n_particles * c.number_fraction for c in cls]
    cum = [0.0]
    for f in frac:
        cum.append(cum[-1] + f)
    basis_word = "volume" if basis == "volume" else "number"

    log_x = edges[-1] / edges[0] > 4
    fig = go.Figure()
    # bars as filled rectangles in data coordinates (correct on linear and log axes),
    # with a small gap and an invisible hover marker at each bar centre
    xs, ys = [], []
    for a, b, f in zip(lo, hi, frac):
        if log_x:
            g = (b / a) ** 0.04
            a2, b2 = a * g, b / g
        else:
            g = 0.04 * (b - a)
            a2, b2 = a + g, b - g
        xs += [a2, a2, b2, b2, a2, None]
        ys += [0, f, f, 0, 0, None]
    fig.add_trace(go.Scatter(x=xs, y=ys, fill="toself", fillcolor=BLUE, mode="lines", line=dict(width=0),
                             name=f"Frequency (% by {basis_word})", hoverinfo="skip"))
    mids = [math.sqrt(a * b) if log_x else 0.5 * (a + b) for a, b in zip(lo, hi)]
    fig.add_trace(go.Scatter(
        x=mids, y=frac, mode="markers", marker=dict(size=14, opacity=0), showlegend=False,
        customdata=list(zip(d_um, counts, lo, hi)),
        hovertemplate=("d = %{customdata[0]:.1f} µm (%{customdata[2]:.1f}–%{customdata[3]:.1f})<br>"
                       f"%{{y:.2f}} % by {basis_word}<br>~%{{customdata[1]:,.0f}} particles<extra></extra>"),
    ))
    fig.add_trace(go.Scatter(
        x=edges, y=cum, name="Cumulative undersize (%)", yaxis="y2", mode="lines+markers",
        line=dict(color=ORANGE, width=2), marker=dict(size=8, color=ORANGE, line=dict(color="white", width=2)),
        hovertemplate="%{y:.1f} % finer than %{x:.1f} µm<extra></extra>",
    ))
    if basis == "volume":
        for q, d in (("d10", ps.d10_v), ("d50", ps.d50_v), ("d90", ps.d90_v)):
            xv = d * 1e6
            fig.add_shape(type="line", x0=xv, x1=xv, y0=0, y1=1, yref="paper",
                          line=dict(color=INK2, width=1, dash="dot"))
            fig.add_annotation(x=math.log10(xv) if log_x else xv, y=1.0, yref="paper", text=q, showarrow=False,
                               yanchor="bottom", font=dict(size=11, color=INK2))
    _base_layout(fig, height)
    fmax = max(frac) if frac else 1
    fig.update_layout(
        title=dict(text="Particle size distribution", x=0, font=dict(size=14)),
        showlegend=True, legend=dict(orientation="h", y=-0.18, x=0),
        xaxis=dict(title="Diameter [µm]", showgrid=False, linecolor=GREY, ticks="outside", tickcolor=GREY,
                   type="log" if log_x else "linear"),
        yaxis=dict(title=f"Frequency [% by {basis_word}]", gridcolor=GRID, zeroline=False,
                   range=[0, fmax * 1.15]),
        yaxis2=dict(title="Cumulative [%]", overlaying="y", side="right", range=[0, 105], showgrid=False,
                    zeroline=False, tickvals=[0, 25, 50, 75, 100]),
        hovermode="closest", margin=dict(l=10, r=10, t=50, b=10),
    )
    return fig


# --------------------------------------------------------------------------
# Virtual micrograph
# --------------------------------------------------------------------------
def sample_diameters(plan: CasePlan, n: int, rng: random.Random) -> List[float]:
    """Draw n diameters by number fraction, spread uniformly within each class's bin."""
    return _psd_sample(plan.powder.classes, n, rng)


def place_particles(diams: List[float], coverage: float, rng: random.Random,
                    tries: int = 300) -> Tuple[float, List[Tuple[float, float, float]]]:
    """Random sequential placement without overlap in a square field. Returns (field width, [(x, y, d)])."""
    area = sum(math.pi * d * d / 4 for d in diams)
    W = math.sqrt(area / coverage)
    placed: List[Tuple[float, float, float]] = []
    for d in sorted(diams, reverse=True):
        r = d / 2
        for _ in range(tries):
            # allow particles to be cut by the field edge, like a real micrograph
            x, y = rng.uniform(-0.3 * r, W + 0.3 * r), rng.uniform(-0.3 * r, W + 0.3 * r)
            if all((x - px) ** 2 + (y - py) ** 2 >= (r + pd / 2) ** 2 * 1.0004 for px, py, pd in placed):
                placed.append((x, y, d))
                break
    return W, placed


def _nice_scale(W_um: float) -> float:
    target = W_um / 5
    k = 10 ** math.floor(math.log10(target))
    for m in (5, 2, 1):
        if m * k <= target:
            return m * k
    return k


def micrograph_svg(plan: CasePlan, seed: int = 1, n: int = 160, coverage: float = 0.42, px: int = 520) -> str:
    """SEM-like greyscale field of particles drawn from the PSD (number-weighted)."""
    rng = random.Random(seed)
    diams = sample_diameters(plan, n, rng)
    W, placed = place_particles(diams, coverage, rng)
    s = px / W                         # px per metre
    W_um = W * 1e6
    bar_um = _nice_scale(W_um)
    bar_px = bar_um * 1e-6 * s
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {px} {px}" width="{px}" height="{px}" '
             f'font-family="Helvetica, Arial, sans-serif">',
             '<defs>',
             '<radialGradient id="g" cx="38%" cy="32%" r="75%">'
             '<stop offset="0" stop-color="#f2f2f2"/><stop offset="0.55" stop-color="#a8a8a8"/>'
             '<stop offset="0.9" stop-color="#5a5a5a"/><stop offset="1" stop-color="#2b2b2b"/></radialGradient>',
             '<filter id="n"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="3"/>'
             '<feColorMatrix values="0 0 0 0 0.5  0 0 0 0 0.5  0 0 0 0 0.5  0 0 0 0.10 0"/></filter>',
             '<clipPath id="c"><rect width="100%" height="100%"/></clipPath>',
             '</defs>',
             f'<rect width="{px}" height="{px}" fill="#151515"/>',
             '<g clip-path="url(#c)">']
    for x, y, d in placed:
        r = d / 2 * s
        cx, cy = x * s, y * s
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy + r*0.08:.1f}" r="{r*1.02:.1f}" fill="#000" opacity="0.45"/>')
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="url(#g)"/>')
    parts.append('</g>')
    parts.append(f'<rect width="{px}" height="{px}" filter="url(#n)"/>')
    # scale bar + info band
    band = 50
    parts.append(f'<rect x="0" y="{px-band}" width="{px}" height="{band}" fill="#000" opacity="0.72"/>')
    x0 = px - 18 - bar_px
    parts.append(f'<rect x="{x0:.1f}" y="{px-band/2+4:.1f}" width="{bar_px:.1f}" height="6" fill="#fff"/>')
    label = f"{bar_um:g} µm" if bar_um < 1000 else f"{bar_um/1000:g} mm"
    parts.append(f'<text x="{x0 + bar_px/2:.1f}" y="{px-band/2-2:.1f}" fill="#fff" font-size="18" '
                 f'text-anchor="middle">{label}</text>')
    parts.append(f'<text x="14" y="{px-band/2+6:.1f}" fill="#ddd" font-size="17">'
                 f'SIMULATED · {len(placed)} particles from PSD</text>')
    parts.append('</svg>')
    return "".join(parts)


def svg_data_uri(svg: str) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


# --------------------------------------------------------------------------
# Compaction plan
# --------------------------------------------------------------------------
def plan_figure(cfg: CaseConfig, plan: CasePlan, height: int = 360) -> Tuple[go.Figure, str]:
    cc = cfg.compaction
    if cc.control == "displacement":
        v = cc.displacement.speed
        z0 = plan.z_start_est
        z1 = plan.z_final if plan.z_final is not None else max(plan.min_thickness, 0.7 * plan.bed_height_est)
        t1 = (z0 - z1) / v if v > 0 else 0
        t2 = t1 + cc.dwell.time
        ts, ys = [0, t1, t2], [z0, z1, z1]
        if cc.unload.enabled and cc.unload.speed > 0:
            ts.append(t2 + (z0 - z1) / cc.unload.speed); ys.append(z0)
        ys = [y * 1e3 for y in ys]
        ytitle, hov = "Punch face z [mm]", "t = %{x:.2f} ms<br>z = %{y:.3f} mm<extra></extra>"
        note = ("End point is a guess: with a load end condition the punch stops when the load is reached."
                if plan.z_final is None else "")
    else:
        f = cc.force
        A = math.pi * cfg.punch.radius ** 2
        Fcap = cc.end.value * A if cc.end.kind == "max_pressure" else (
            cc.end.value if cc.end.kind == "max_force" else f.max_force)
        t1 = Fcap / f.rate if f.rate > 0 else 0
        t2 = t1 + cc.dwell.time
        ts, ys = [0, t1, t2], [0, Fcap, Fcap]
        if cc.unload.enabled and cc.unload.rate > 0:
            ts.append(t2 + Fcap * (1 - cc.unload.residual_fraction) / cc.unload.rate)
            ys.append(Fcap * cc.unload.residual_fraction)
        ytitle, hov = "Servo target force [N]", "t = %{x:.2f} ms<br>F = %{y:.2f} N<extra></extra>"
        t_app = plan.approach_gap / f.vel_max if f.vel_max > 0 else 0
        note = (f"Approach at vel_max takes ~{t_app*1e3:.1f} ms; the punch may meet the bed partway up the ramp. "
                f"Max servo speed allowed: {plan.skin/(2*plan.dt):.2f} m/s.")
    fig = go.Figure(go.Scatter(x=[t * 1e3 for t in ts], y=ys, mode="lines+markers",
                               line=dict(color=BLUE, width=2),
                               marker=dict(size=8, color=BLUE, line=dict(color="white", width=2)),
                               hovertemplate=hov, name=""))
    _base_layout(fig, height)
    fig.update_layout(showlegend=False, xaxis=dict(title="Time [ms]", showgrid=False, linecolor=GREY),
                      yaxis=dict(title=ytitle, gridcolor=GRID, rangemode="tozero", zeroline=False))
    return fig, note
