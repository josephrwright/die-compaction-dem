"""diegen dashboard: set up a die fill + compaction case and download the LIGGGHTS files.

Run:  streamlit run app/dashboard.py
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from diegen import __version__  # noqa: E402
from diegen.config import CaseConfig, SizeBin  # noqa: E402
from diegen.generate import case_zip, mesh_triangles, render  # noqa: E402
from diegen.plan import core_hours, make_plan  # noqa: E402

# Palette: reference categorical slots 1-3 + neutrals (validated as a 3-slot set)
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
GREY, INK2 = "#9c9c9c", "#666666"
CONFIG_DIR = Path(__file__).resolve().parents[1] / "configs"

st.set_page_config(page_title="diegen - die compaction setup", layout="wide")


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------
def _load_into_state(cfg: CaseConfig):
    st.session_state.cfg = cfg
    st.session_state.gen = st.session_state.get("gen", 0) + 1  # new widget keys -> widgets pick up new values


if "cfg" not in st.session_state:
    _load_into_state(CaseConfig.load(CONFIG_DIR / "reference_normal_300mg.yaml"))

cfg: CaseConfig = st.session_state.cfg.copy()
K = f"g{st.session_state.gen}_"


def num(label, value, key, *, scale=1.0, fmt="%.4g", step=None, min_value=None, help=None, container=st):
    """number_input showing value*scale (e.g. m -> mm) and returning SI."""
    shown = container.number_input(label, value=float(value) * scale, key=K + key, format=fmt,
                                   step=step, min_value=min_value, help=help)
    return shown / scale


def integer(label, value, key, min_value=1, help=None):
    return int(st.number_input(label, value=int(value), key=K + key, min_value=min_value, step=1, help=help))


# --------------------------------------------------------------------------
# Sidebar: every parameter
# --------------------------------------------------------------------------
sb = st.sidebar
sb.title("diegen")
sb.caption(f"v{__version__} · LIGGGHTS die fill + compaction")

with sb.expander("Load / save config", expanded=False):
    examples = sorted(p.stem for p in CONFIG_DIR.glob("*.yaml"))
    ex = st.selectbox("Example", examples, index=None, placeholder="Choose an example…", key="example")
    if st.button("Load example", disabled=ex is None):
        _load_into_state(CaseConfig.load(CONFIG_DIR / f"{ex}.yaml"))
        st.rerun()
    up = st.file_uploader("Load case.yaml", type=["yaml", "yml"])
    if up is not None and st.button("Use uploaded file"):
        try:
            _load_into_state(CaseConfig.from_dict(yaml.safe_load(up.getvalue())))
            st.rerun()
        except Exception as e:  # show config errors instead of crashing
            st.error(f"Could not read config: {e}")

cfg.case_name = sb.text_input("Case name", cfg.case_name, key=K + "name").strip() or "case"

with sb.expander("Die and punch", expanded=False):
    cfg.die.radius = num("Die radius [mm]", cfg.die.radius, "dieR", scale=1e3)
    cfg.die.height = num("Die height [mm]", cfg.die.height, "dieH", scale=1e3)
    cfg.punch.radius = num("Punch radius [mm]", cfg.punch.radius, "punchR", scale=1e3,
                           help="Clearance to the die should be smaller than the finest particle.")
    cfg.die.n_theta = integer("Facets around circumference", cfg.die.n_theta, "nth", min_value=8)
    cfg.punch.n_theta = cfg.die.n_theta

with sb.expander("Powder", expanded=True):
    p = cfg.powder
    p.target_mass_mg = num("Target mass [mg]", p.target_mass_mg, "mass", min_value=0.001)
    p.density = num("True density [kg/m³]", p.density, "rho", min_value=1.0)
    s = p.size
    kinds = ["mono", "normal", "lognormal", "bins"]
    s.kind = st.radio("Size distribution", kinds, index=kinds.index(s.kind), horizontal=True, key=K + "kind",
                      format_func={"mono": "Monosized", "normal": "Normal", "lognormal": "Log-normal",
                                   "bins": "Custom bins"}.get)
    if s.kind != "bins":
        s.d50 = num("Diameter (mono) / d50 [µm]", s.d50, "d50", scale=1e6, min_value=0.1)
    if s.kind == "normal":
        s.sigma = num("Std deviation σ [µm]", s.sigma, "sig", scale=1e6, min_value=0.0)
    if s.kind == "lognormal":
        s.sigma_g = num("Geometric std σg [-]", s.sigma_g, "sigg", min_value=1.0, step=0.05)
    if s.kind in ("normal", "lognormal"):
        s.basis = st.radio("d50 / σ describe the", ["volume", "number"], index=["volume", "number"].index(
            "volume" if s.basis == "mass" else s.basis), horizontal=True, key=K + "basis",
            format_func=lambda b: f"{b} distribution")
        s.n_bins = integer("Size classes", s.n_bins, "nb")
        s.n_sigma = num("Truncate at ± n σ", s.n_sigma, "nsig", min_value=0.5, step=0.5)
    if s.kind == "bins":
        s.basis = st.radio("Fractions are", ["number", "volume"], index=["number", "volume"].index(
            "volume" if s.basis == "mass" else s.basis), horizontal=True, key=K + "bbasis",
            format_func=lambda b: f"{b} fractions")
        rows = [{"diameter_um": b.diameter * 1e6, "fraction": b.fraction} for b in s.bins] or \
               [{"diameter_um": 300.0, "fraction": 1.0}]
        ed = st.data_editor(rows, num_rows="dynamic", key=K + "bins", width="stretch",
                            column_config={"diameter_um": st.column_config.NumberColumn("Diameter [µm]", min_value=0.01),
                                           "fraction": st.column_config.NumberColumn("Fraction", min_value=0.0)})
        s.bins = [SizeBin(float(r["diameter_um"]) * 1e-6, float(r["fraction"]))
                  for r in ed if r.get("diameter_um") and r.get("fraction") is not None]

with sb.expander("Material and contact", expanded=False):
    m = cfg.material
    m.particle.youngs_modulus = num("Particle E [MPa]", m.particle.youngs_modulus, "Ep", scale=1e-6,
                                    help="Sets the time step: dt ∝ 1/√E.")
    m.particle.poisson_ratio = num("Particle ν", m.particle.poisson_ratio, "nup", step=0.01)
    m.wall.youngs_modulus = num("Wall E [MPa]", m.wall.youngs_modulus, "Ew", scale=1e-6)
    m.wall.poisson_ratio = num("Wall ν", m.wall.poisson_ratio, "nuw", step=0.01)
    c1, c2 = st.columns(2)
    m.friction.particle_particle = num("μ particle-particle", m.friction.particle_particle, "mupp", step=0.05, container=c1)
    m.friction.particle_wall = num("μ particle-wall", m.friction.particle_wall, "mupw", step=0.05, container=c2)
    m.restitution.particle_particle = num("e particle-particle", m.restitution.particle_particle, "epp", step=0.05, container=c1)
    m.restitution.particle_wall = num("e particle-wall", m.restitution.particle_wall, "epw", step=0.05, container=c2)
    m.rolling_friction_enabled = st.checkbox("Rolling friction (epsd2)", m.rolling_friction_enabled, key=K + "rf")
    if m.rolling_friction_enabled:
        m.rolling_friction.particle_particle = num("μr particle-particle", m.rolling_friction.particle_particle, "rpp", step=0.01, container=c1)
        m.rolling_friction.particle_wall = num("μr particle-wall", m.rolling_friction.particle_wall, "rpw", step=0.01, container=c2)

with sb.expander("Compaction", expanded=True):
    cc = cfg.compaction
    cc.control = st.radio("Control", ["displacement", "force"], index=["displacement", "force"].index(cc.control),
                          horizontal=True, key=K + "ctrl",
                          format_func={"displacement": "Displacement (punch speed)", "force": "Force (servo ramp)"}.get)
    if cc.control == "displacement":
        cc.displacement.speed = num("Punch speed [mm/s]", cc.displacement.speed, "vp", scale=1e3, min_value=0.0)
    else:
        f = cc.force
        f.rate = num("Loading rate [N/s] (0 = step load)", f.rate, "rate", min_value=0.0)
        f.vel_max = num("Servo max speed [mm/s]", f.vel_max, "vmax", scale=1e3, min_value=0.001)
        c1, c2, c3 = st.columns(3)
        f.kp = num("kp", f.kp, "kp", container=c1)
        f.ki = num("ki", f.ki, "ki", container=c2)
        f.kd = num("kd", f.kd, "kd", container=c3)
    ends = ["relative_density", "thickness", "max_pressure", "max_force"]
    end_names = {"relative_density": "Relative density", "thickness": "Thickness", "max_pressure": "Max pressure",
                 "max_force": "Max force"}
    old_kind = cc.end.kind
    cc.end.kind = st.selectbox("End condition", ends, index=ends.index(cc.end.kind), key=K + "endk",
                               format_func=end_names.get)
    defaults = {"relative_density": 0.7, "thickness": 0.001, "max_pressure": 1e5, "max_force": 30.0}
    val = cc.end.value if cc.end.kind == old_kind else defaults[cc.end.kind]
    if cc.end.kind == "relative_density":
        cc.end.value = num("Target relative density [-]", val, "endv_rd", step=0.01)
    elif cc.end.kind == "thickness":
        cc.end.value = num("Target thickness [mm]", val, "endv_th", scale=1e3)
    elif cc.end.kind == "max_pressure":
        cc.end.value = num("Max punch pressure [kPa]", val, "endv_p", scale=1e-3)
    else:
        cc.end.value = num("Max punch force [N]", val, "endv_f")
    if cc.control == "force" and cc.end.kind in ("relative_density", "thickness"):
        cc.force.max_force = num("Force cap [N]", cc.force.max_force or 50.0, "fcap", min_value=0.0)
    gap_default = cc.approach_gap if cc.approach_gap is not None else 0.0
    g = num("Start gap above bed [mm] (0 = 5 × d_max)", gap_default, "gap", scale=1e3, min_value=0.0)
    cc.approach_gap = g if g > 0 else None
    cc.dwell.time = num("Dwell time [ms]", cc.dwell.time, "dwell", scale=1e3, min_value=0.0)
    if cc.control == "force":
        cc.dwell.mode = st.radio("During dwell", ["hold_position", "hold_force"],
                                 index=["hold_position", "hold_force"].index(cc.dwell.mode), horizontal=True,
                                 key=K + "dm", format_func={"hold_position": "Hold position",
                                                            "hold_force": "Hold force (creep)"}.get)
    cc.unload.enabled = st.checkbox("Unload afterwards (springback)", cc.unload.enabled, key=K + "ul")
    if cc.unload.enabled:
        if cc.control == "displacement":
            cc.unload.speed = num("Retraction speed [mm/s]", cc.unload.speed, "ulv", scale=1e3, min_value=0.001)
        else:
            cc.unload.rate = num("Unloading rate [N/s]", cc.unload.rate, "ulr", min_value=0.001)

with sb.expander("Filling and settling", expanded=False):
    fl = cfg.fill
    fl.insertion_packing = num("Solid fraction in insertion region", fl.insertion_packing, "phi", step=0.01)
    fl.t_relax_min = num("Minimum settling time [s]", fl.t_relax_min, "trel", step=0.05)
    fl.v_rest = num("At-rest speed [mm/s]", fl.v_rest, "vrest", scale=1e3)
    fl.seed = integer("Random seed (prime > 10000 is derived)", fl.seed, "seed", min_value=10007)

with sb.expander("Numerics", expanded=False):
    nm = cfg.numerics
    nm.dt_fraction = num("Time step / Rayleigh time", nm.dt_fraction, "dtf", step=0.01)
    nm.skin_factor = num("Neighbor skin / r_min", nm.skin_factor, "skin", step=0.1)
    cfg.compaction.check_every = integer("Steps between end checks", cfg.compaction.check_every, "chk")

with sb.expander("Output", expanded=False):
    o = cfg.output
    o.thermo_every = integer("Thermo every [steps]", o.thermo_every, "th")
    o.history_every = integer("Force history every [steps]", o.history_every, "hist")
    st.markdown("**Filling dump**")
    o.fill_dump.enabled = st.checkbox("Write particle dumps while filling", o.fill_dump.enabled, key=K + "fde")
    o.fill_dump.every = integer("…every [steps]", o.fill_dump.every, "fdn")
    o.fill_dump.format = st.radio("…format", ["custom", "vtk"], index=["custom", "vtk"].index(o.fill_dump.format),
                                  horizontal=True, key=K + "fdf")
    st.markdown("**Compaction dump**")
    o.compact_dump.enabled = st.checkbox("Write particle dumps while compacting", o.compact_dump.enabled, key=K + "cde")
    o.compact_dump.every = integer("…every [steps] ", o.compact_dump.every, "cdn")
    o.compact_dump.format = st.radio("…format ", ["vtk", "custom"], index=["vtk", "custom"].index(o.compact_dump.format),
                                     horizontal=True, key=K + "cdf", help="vtk needs LIGGGHTS built with VTK.")
    all_fields = ["id", "type", "x", "y", "z", "vx", "vy", "vz", "fx", "fy", "fz", "omegax", "omegay", "omegaz", "radius", "mass"]
    o.compact_dump.fields = st.multiselect("Per-particle fields", all_fields,
                                           [f for f in o.compact_dump.fields if f in all_fields], key=K + "fields")
    o.fill_dump.fields = [f for f in o.compact_dump.fields if not f.startswith("f")] or ["id", "x", "y", "z", "radius"]
    o.mesh_vtk = st.checkbox("Mesh VTK with wall stresses", o.mesh_vtk, key=K + "mvtk")
    o.mesh_vtk_every = integer("…every [steps]  ", o.mesh_vtk_every, "mvn")
    o.restart_every = integer("Periodic restarts every [steps] (0 = off)", o.restart_every, "rst", min_value=0)

st.session_state.cfg = cfg

# --------------------------------------------------------------------------
# Main panel
# --------------------------------------------------------------------------
st.title(cfg.case_name)
try:
    plan = make_plan(cfg)
except Exception as e:
    st.error(f"Configuration problem: {e}")
    st.stop()
ps = plan.powder

k = st.columns(6)
k[0].metric("Particles", f"{ps.n_particles:,}")
k[1].metric("Expected mass", f"{ps.expected_mass*1e6:.1f} mg")
k[2].metric("d50 (volume)", f"{ps.d50_v*1e6:.0f} µm")
k[3].metric("Time step", f"{plan.dt:.2e} s")
k[4].metric("Bed height (est.)", f"{plan.bed_height_est*1e3:.2f} mm")
k[5].metric("Cost (rough)", f"{core_hours(plan):.1f} core-h",
            help="Assumes ~3e5 particle-steps per core-second; only for comparing setups.")

for e in plan.errors:
    st.error(e, icon="⛔")
for w in plan.warnings:
    st.warning(w, icon="⚠️")

tab_geo, tab_psd, tab_plan, tab_files = st.tabs(["Die geometry", "Size distribution", "Compaction plan", "Files"])


def _mesh_trace(tris, name, color, opacity):
    xs, ys, zs, I, J, Kk = [], [], [], [], [], []
    for n, t in enumerate(tris):
        for v in t:
            xs.append(v[0] * 1e3); ys.append(v[1] * 1e3); zs.append(v[2] * 1e3)
        I.append(3 * n); J.append(3 * n + 1); Kk.append(3 * n + 2)
    return go.Mesh3d(x=xs, y=ys, z=zs, i=I, j=J, k=Kk, name=name, color=color, opacity=opacity,
                     flatshading=True, showlegend=True, hoverinfo="name")


def _cyl_trace(r, z0, z1, name, color, opacity, n=48):
    th = [2 * math.pi * i / n for i in range(n)]
    xs = [r * math.cos(t) * 1e3 for t in th] * 2 + [0, 0]
    ys = [r * math.sin(t) * 1e3 for t in th] * 2 + [0, 0]
    zs = [z0 * 1e3] * n + [z1 * 1e3] * n + [z0 * 1e3, z1 * 1e3]
    I, J, Kk = [], [], []
    for i in range(n):
        a, b = i, (i + 1) % n
        I += [a, a, 2 * n, 2 * n + 1]; J += [b, b + n, b, b + n]; Kk += [b + n, a + n, a, a + n]
    return go.Mesh3d(x=xs, y=ys, z=zs, i=I, j=J, k=Kk, name=name, color=color, opacity=opacity,
                     showlegend=True, hovertemplate=f"{name}<br>z {z0*1e3:.2f}–{z1*1e3:.2f} mm<extra></extra>")


with tab_geo:
    left, right = st.columns([3, 2])
    with left:
        try:
            die_t, punch_t = mesh_triangles(cfg)
        except Exception as e:
            st.error(f"Could not build meshes: {e}")
            die_t, punch_t = [], []
        z_punch = plan.z_start_est
        punch_t = [tuple((v[0], v[1], v[2] + z_punch) for v in t) for t in punch_t]
        fig = go.Figure([
            _mesh_trace(die_t, "Die", GREY, 0.18),
            _cyl_trace(plan.fill_radius, plan.fill_z_lo, plan.fill_z_hi, "Insertion region", ORANGE, 0.25),
            _cyl_trace(cfg.die.radius * 0.999, 0, plan.bed_height_est, "Settled bed (est.)", AQUA, 0.55),
            _mesh_trace(punch_t, "Punch at start", BLUE, 0.9),
        ])
        if plan.z_final is not None:
            fz = plan.z_final * 1e3
            th = [2 * math.pi * i / 60 for i in range(61)]
            fig.add_trace(go.Scatter3d(x=[cfg.punch.radius * 1e3 * math.cos(t) for t in th],
                                       y=[cfg.punch.radius * 1e3 * math.sin(t) for t in th], z=[fz] * 61,
                                       mode="lines", line=dict(color=BLUE, width=4, dash="dash"),
                                       name="Punch at end", hovertemplate=f"Punch end z = {fz:.3f} mm<extra></extra>"))
        R = cfg.die.radius * 1e3
        fig.update_layout(height=560, margin=dict(l=0, r=0, t=10, b=0),
                          legend=dict(orientation="h", y=1.02, x=0),
                          scene=dict(aspectmode="data", xaxis_title="x [mm]", yaxis_title="y [mm]", zaxis_title="z [mm]",
                                     camera=dict(eye=dict(x=1.6, y=1.6, z=0.9))))
        st.plotly_chart(fig, width="stretch")
    with right:
        st.subheader("Geometry")
        rows = [
            ("Die radius × height", f"{cfg.die.radius*1e3:.3f} × {cfg.die.height*1e3:.1f} mm"),
            ("Punch radius / clearance", f"{cfg.punch.radius*1e3:.3f} mm / {(cfg.die.radius-cfg.punch.radius)*1e6:.0f} µm"),
            ("Die / largest particle", f"{2*cfg.die.radius/ps.d_max:.1f}"),
            ("Insertion region", f"r {plan.fill_radius*1e3:.2f} mm, z {plan.fill_z_lo*1e3:.2f}–{plan.fill_z_hi*1e3:.2f} mm"),
            ("Settled bed (est., φ = 0.60)", f"{plan.bed_height_est*1e3:.3f} mm"),
            ("Punch start (est.)", f"{plan.z_start_est*1e3:.3f} mm"),
            ("Punch end", f"{plan.z_final*1e3:.3f} mm" if plan.z_final is not None else "set by load"),
            ("Safety floor", f"{plan.min_thickness*1e3:.3f} mm"),
        ]
        st.table({"Quantity": [r[0] for r in rows], "Value": [r[1] for r in rows]})
        st.caption("Bed and punch-start heights are estimates; the compaction script measures the real bed "
                   "from the restart file.")

with tab_psd:
    d_um = [c.diameter * 1e6 for c in sorted(ps.classes, key=lambda c: c.diameter)]
    cls_sorted = sorted(ps.classes, key=lambda c: c.diameter)
    nfrac = [c.number_fraction * 100 for c in cls_sorted]
    mfrac = [c.mass_fraction * 100 for c in cls_sorted]
    counts = [ps.n_particles * c.number_fraction for c in cls_sorted]
    c1, c2 = st.columns([3, 2])
    with c1:
        labels = [f"{d:.1f}" for d in d_um]
        fig = go.Figure([
            go.Bar(x=labels, y=nfrac, name="Number %", marker_color=BLUE,
                   customdata=counts, hovertemplate="d = %{x} µm<br>%{y:.2f} % by number (~%{customdata:,.0f})<extra></extra>"),
            go.Bar(x=labels, y=mfrac, name="Mass %", marker_color=ORANGE,
                   hovertemplate="d = %{x} µm<br>%{y:.2f} % by mass<extra></extra>"),
        ])
        fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.05, height=420,
                          margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=1.08, x=0),
                          xaxis_title="Diameter [µm]", yaxis_title="Fraction [%]", hovermode="closest")
        fig.update_traces(marker_line_width=0)
        st.plotly_chart(fig, width="stretch")
        st.caption("LIGGGHTS' particledistribution/discrete takes the mass fractions; the generator writes those.")
    with c2:
        st.subheader("Summary")
        st.table({
            "Quantity": ["Size classes", "d_min – d_max", "d10 / d50 / d90 (volume)", "Span", "Number-mean d",
                         "Particles", "Expected mass"],
            "Value": [f"{len(ps.classes)}", f"{ps.d_min*1e6:.1f} – {ps.d_max*1e6:.1f} µm",
                      f"{ps.d10_v*1e6:.1f} / {ps.d50_v*1e6:.1f} / {ps.d90_v*1e6:.1f} µm", f"{ps.span:.3f}",
                      f"{ps.d_mean_n*1e6:.1f} µm", f"{ps.n_particles:,}", f"{ps.expected_mass*1e6:.2f} mg"],
        })
        with st.expander("Class table"):
            st.dataframe({"d [µm]": [round(d, 3) for d in d_um], "number %": [round(x, 3) for x in nfrac],
                          "mass %": [round(x, 3) for x in mfrac], "expected count": [round(x) for x in counts]},
                         hide_index=True, width="stretch")

with tab_plan:
    cc = cfg.compaction
    dt = plan.dt
    st.markdown(f"**{cc.control.capitalize()} control**, end on **{end_names[cc.end.kind].lower()}**, "
                f"check every {cc.check_every} steps ({cc.check_every*dt*1e6:.0f} µs).")
    if cc.control == "displacement":
        v = cc.displacement.speed
        z0 = plan.z_start_est
        z1 = plan.z_final if plan.z_final is not None else max(plan.min_thickness, 0.7 * plan.bed_height_est)
        t1 = (z0 - z1) / v if v > 0 else 0
        t2 = t1 + cc.dwell.time
        ts, zs = [0, t1, t2], [z0, z1, z1]
        if cc.unload.enabled and cc.unload.speed > 0:
            ts.append(t2 + (z0 - z1) / cc.unload.speed); zs.append(z0)
        fig = go.Figure(go.Scatter(x=[t * 1e3 for t in ts], y=[z * 1e3 for z in zs], mode="lines+markers",
                                   line=dict(color=BLUE, width=2), marker=dict(size=8),
                                   hovertemplate="t = %{x:.2f} ms<br>z = %{y:.3f} mm<extra></extra>", name="Punch"))
        fig.update_layout(yaxis_title="Punch face z [mm]")
        note = ("End point is a guess (load-controlled end): the punch stops when the load is reached."
                if plan.z_final is None else "")
    else:
        f = cc.force
        Fcap = cc.end.value * math.pi * cfg.punch.radius ** 2 if cc.end.kind == "max_pressure" else (
            cc.end.value if cc.end.kind == "max_force" else f.max_force)
        t_app = plan.approach_gap / f.vel_max if f.vel_max > 0 else 0
        t1 = Fcap / f.rate if f.rate > 0 else 0
        t2 = t1 + cc.dwell.time
        ts, Fs = [0, t1, t2], [0, Fcap, Fcap]
        if cc.unload.enabled and cc.unload.rate > 0:
            ts.append(t2 + Fcap * (1 - cc.unload.residual_fraction) / cc.unload.rate)
            Fs.append(Fcap * cc.unload.residual_fraction)
        fig = go.Figure(go.Scatter(x=[t * 1e3 for t in ts], y=Fs, mode="lines+markers", line=dict(color=BLUE, width=2),
                                   marker=dict(size=8), name="Target force",
                                   hovertemplate="t = %{x:.2f} ms<br>F = %{y:.2f} N<extra></extra>"))
        fig.update_layout(yaxis_title="Servo target force [N]")
        note = (f"Approach at vel_max takes ~{t_app*1e3:.1f} ms; the ramp starts with the run, so the punch "
                f"may meet the bed partway up the ramp. Max servo speed allowed: {plan.skin/(2*dt):.2f} m/s.")
    fig.update_layout(height=380, margin=dict(l=10, r=10, t=10, b=10), xaxis_title="Time [ms]", showlegend=False,
                      yaxis_rangemode="tozero")
    st.plotly_chart(fig, width="stretch")
    if note:
        st.caption(note)
    est = plan.compaction_steps_est
    st.caption(f"Filling: ≥ {plan.fill_steps_min:,} steps. Compaction: ~{est:,} steps (estimate)." if est else "")

with tab_files:
    if plan.errors:
        st.info("Fix the errors above to generate the files.")
    else:
        files = render(cfg, plan)
        c1, c2 = st.columns(2)
        c1.download_button("Download case (.zip)", case_zip(cfg), file_name=f"{cfg.case_name}.zip",
                           mime="application/zip", type="primary", width="stretch")
        c2.download_button("Download case.yaml", cfg.to_yaml(), file_name=f"{cfg.case_name}.yaml",
                           mime="text/yaml", width="stretch")
        name = st.radio("Preview", ["in.powder_fill_die", "in.compact_die", "case.yaml", "README.txt"],
                        horizontal=True)
        st.code(files[name], language="yaml" if name.endswith("yaml") else "bash", line_numbers=True)
