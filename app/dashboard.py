"""diegen dashboard (Dash): set up a die fill + compaction case and download the LIGGGHTS files.

Run:  python app/dashboard.py [--port 8501] [--host 127.0.0.1]
"""
from __future__ import annotations

import argparse
import base64
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional

import yaml
from dash import Dash, Input, Output, State, ctx, dash_table, dcc, html, no_update

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from diegen import __version__  # noqa: E402
from diegen.config import CaseConfig, SizeBin  # noqa: E402
from diegen.generate import case_zip, render  # noqa: E402
from diegen.plan import core_hours, make_plan  # noqa: E402
import figures as F  # noqa: E402

CONFIG_DIR = ROOT / "configs"
DEFAULT_CASE = CONFIG_DIR / "reference_normal_300mg.yaml"
END_DEFAULTS = {"relative_density": 0.7, "thickness": 0.001, "max_pressure": 1e5, "max_force": 30.0}


# --------------------------------------------------------------------------
# Field specification: one entry per control, mapped to a config path
# --------------------------------------------------------------------------
def _get(cfg, path):
    obj = cfg
    for k in path.split("."):
        obj = getattr(obj, k)
    return obj


def _set(cfg, path, value):
    keys = path.split(".")
    obj = cfg
    for k in keys[:-1]:
        obj = getattr(obj, k)
    setattr(obj, keys[-1], value)


@dataclass
class Field:
    id: str
    label: str
    path: Optional[str] = None
    kind: str = "num"                 # num | int | text | radio | select | check | multi
    scale: float = 1.0                # displayed = SI * scale
    options: Optional[list] = None    # [(value, label)]
    show: Optional[Callable[[CaseConfig], bool]] = None
    get: Optional[Callable[[CaseConfig], Any]] = None
    put: Optional[Callable[[CaseConfig, Any], None]] = None
    help: Optional[str] = None
    step: Any = "any"

    def value_of(self, cfg):
        if self.get:
            return self.get(cfg)
        v = _get(cfg, self.path)
        if self.kind == "num":
            return None if v is None else round(float(v) * self.scale, 12)
        if self.kind == "check":
            return ["on"] if v else []
        return v

    def apply(self, cfg, v):
        if self.put:
            return self.put(cfg, v)
        if self.kind == "num":
            if v is None:
                return
            _set(cfg, self.path, _si(float(v) / self.scale))
        elif self.kind == "int":
            if v is None:
                return
            _set(cfg, self.path, int(v))
        elif self.kind == "check":
            _set(cfg, self.path, bool(v))
        else:
            _set(cfg, self.path, v)


def _si(x: float) -> float:
    """Round a unit conversion to 15 significant digits (9.8 mm -> 0.0098 m exactly)."""
    return float(f"{x:.15g}")


def _is(path, *vals):
    return lambda c: _get(c, path) in vals


def _end_field(kind, label, scale):
    def get(c):
        v = c.compaction.end.value if c.compaction.end.kind == kind else END_DEFAULTS[kind]
        return round(v * scale, 12)

    def put(c, v):
        if c.compaction.end.kind == kind and v is not None:
            c.compaction.end.value = _si(float(v) / scale)
    return Field(f"end_{kind}", label, kind="num", get=get, put=put, show=_is("compaction.end.kind", kind))


def _put_gap(c, v):
    c.compaction.approach_gap = _si(float(v) / 1e3) if v else None


def _put_fields(c, v):
    c.output.compact_dump.fields = list(v or [])
    c.output.fill_dump.fields = [f for f in c.output.compact_dump.fields if not f.startswith("f")] or \
        ["id", "x", "y", "z", "radius"]


DUMP_FIELDS = ["id", "type", "x", "y", "z", "vx", "vy", "vz", "fx", "fy", "fz", "omegax", "omegay", "omegaz",
               "radius", "mass"]
force = _is("compaction.control", "force")
disp = _is("compaction.control", "displacement")

SECTIONS: List[tuple] = [
    ("Die and punch", False, [
        Field("dieR", "Die radius [mm]", "die.radius", scale=1e3),
        Field("dieH", "Die height [mm]", "die.height", scale=1e3),
        Field("punchR", "Punch radius [mm]", "punch.radius", scale=1e3,
              help="Clearance to the die should be smaller than the finest particle."),
        Field("nth", "Facets around circumference", "die.n_theta", kind="int"),
    ]),
    ("Powder", True, [
        Field("mass", "Target mass [mg]", "powder.target_mass_mg"),
        Field("rho", "True density [kg/m³]", "powder.density"),
        Field("kind", "Size distribution", "powder.size.kind", kind="radio",
              options=[("mono", "Monosized"), ("normal", "Normal"), ("lognormal", "Log-normal"),
                       ("weibull", "Weibull"), ("skewnormal", "Skew-normal"), ("uniform", "Uniform"),
                       ("bimodal", "Bimodal"), ("bins", "Custom bins"), ("measured", "Measured (CSV)")]),
        Field("d50", "Diameter (mono) / location d50 [µm]", "powder.size.d50", scale=1e6,
              show=lambda c: c.powder.size.kind not in ("bins", "measured")),
        Field("sig", "Scale σ [µm]", "powder.size.sigma", scale=1e6, show=_is("powder.size.kind", "normal", "skewnormal")),
        Field("sigg", "Geometric std σg [-]", "powder.size.sigma_g", show=_is("powder.size.kind", "lognormal", "bimodal")),
        Field("wk", "Weibull shape k (larger = narrower)", "powder.size.weibull_k", show=_is("powder.size.kind", "weibull")),
        Field("alpha", "Skewness parameter α (>0 coarse tail)", "powder.size.skew_alpha",
              show=_is("powder.size.kind", "skewnormal")),
        Field("hw", "Half-width (fraction of d50)", "powder.size.half_width", show=_is("powder.size.kind", "uniform")),
        Field("mratio", "Coarse/fine mode ratio", "powder.size.mode_ratio", show=_is("powder.size.kind", "bimodal")),
        Field("cfrac", "Coarse-mode fraction", "powder.size.coarse_fraction", show=_is("powder.size.kind", "bimodal")),
        Field("mfile", "Measured CSV (columns d_um, cum_pct)", "powder.size.measured_file", kind="text",
              get=lambda c: c.powder.size.measured_file or "",
              put=lambda c, v: setattr(c.powder.size, "measured_file", (v or "").strip() or None),
              show=_is("powder.size.kind", "measured")),
        Field("basis", "Parameters / fractions describe the", "powder.size.basis", kind="radio",
              options=[("volume", "volume (mass) distribution"), ("number", "number distribution")],
              show=lambda c: c.powder.size.kind != "mono"),
        Field("nb", "Size classes", "powder.size.n_bins", kind="int",
              show=lambda c: c.powder.size.kind not in ("mono", "bins")),
        Field("spacing", "Class spacing", "powder.size.spacing", kind="radio",
              options=[("auto", "auto"), ("linear", "linear"), ("log", "log")],
              show=lambda c: c.powder.size.kind not in ("mono", "bins")),
        Field("nsig", "Truncate at ± n σ", "powder.size.n_sigma",
              show=_is("powder.size.kind", "normal", "lognormal", "bimodal")),
        Field("tail", "Tail probability dropped (each side)", "powder.size.tail",
              show=_is("powder.size.kind", "weibull", "skewnormal")),
        Field("mloc", "Hold exactly: location", kind="select",
              options=[("none", "(none)"), ("d50_v", "d50 (volume)"), ("mean_n", "D[1,0] number mean"),
                       ("D32", "D[3,2] Sauter mean"), ("D43", "D[4,3] volume mean"), ("d10_v", "d10 (volume)"),
                       ("d90_v", "d90 (volume)"), ("d50_n", "d50 (number)")],
              get=lambda c: c.powder.size.match.location or "none",
              put=lambda c, v: setattr(c.powder.size.match, "location", None if v in (None, "none") else v)),
        Field("mval", "…at value [µm]", "powder.size.match.value", scale=1e6,
              show=lambda c: c.powder.size.match.location is not None),
        Field("mspan", "Hold exactly: volume span (0 = off)", kind="num",
              get=lambda c: c.powder.size.match.span or 0.0,
              put=lambda c, v: setattr(c.powder.size.match, "span", float(v) if v else None),
              show=lambda c: c.powder.size.kind in ("normal", "lognormal", "weibull", "skewnormal", "uniform", "bimodal")),
        Field("mfree", "…by adjusting (bimodal)", kind="select",
              options=[("mode_ratio", "mode ratio"), ("sigma_g", "mode width σg"), ("coarse_fraction", "coarse fraction")],
              get=lambda c: c.powder.size.match.free or "mode_ratio",
              put=lambda c, v: setattr(c.powder.size.match, "free", v if c.powder.size.kind == "bimodal" else None),
              show=lambda c: c.powder.size.kind == "bimodal" and bool(c.powder.size.match.span)),
    ]),
    ("Compaction", True, [
        Field("ctrl", "Control", "compaction.control", kind="radio",
              options=[("displacement", "Displacement"), ("force", "Force (servo)")]),
        Field("vp", "Punch speed [mm/s]", "compaction.displacement.speed", scale=1e3, show=disp),
        Field("rate", "Loading rate [N/s] (0 = step load)", "compaction.force.rate", show=force),
        Field("vmax", "Servo max speed [mm/s]", "compaction.force.vel_max", scale=1e3, show=force),
        Field("kp", "Servo kp", "compaction.force.kp", show=force),
        Field("ki", "Servo ki", "compaction.force.ki", show=force),
        Field("kd", "Servo kd", "compaction.force.kd", show=force),
        Field("endk", "End condition", "compaction.end.kind", kind="select",
              options=[("relative_density", "Relative density"), ("thickness", "Thickness"),
                       ("max_pressure", "Max pressure"), ("max_force", "Max force")]),
        _end_field("relative_density", "Target relative density [-]", 1.0),
        _end_field("thickness", "Target thickness [mm]", 1e3),
        _end_field("max_pressure", "Max punch pressure [kPa]", 1e-3),
        _end_field("max_force", "Max punch force [N]", 1.0),
        Field("fcap", "Force cap [N]", "compaction.force.max_force",
              show=lambda c: c.compaction.control == "force" and c.compaction.end.kind in ("relative_density", "thickness")),
        Field("gap", "Start gap above bed [mm] (0 = 5 × d_max)", kind="num",
              get=lambda c: round((c.compaction.approach_gap or 0) * 1e3, 9), put=_put_gap),
        Field("dwell", "Dwell time [ms]", "compaction.dwell.time", scale=1e3),
        Field("dm", "During dwell", "compaction.dwell.mode", kind="radio",
              options=[("hold_position", "Hold position"), ("hold_force", "Hold force (creep)")], show=force),
        Field("ul", "Unload afterwards (springback)", "compaction.unload.enabled", kind="check"),
        Field("ulv", "Retraction speed [mm/s]", "compaction.unload.speed", scale=1e3,
              show=lambda c: c.compaction.unload.enabled and c.compaction.control == "displacement"),
        Field("ulr", "Unloading rate [N/s]", "compaction.unload.rate",
              show=lambda c: c.compaction.unload.enabled and c.compaction.control == "force"),
    ]),
    ("Material and contact", False, [
        Field("Ep", "Particle E [MPa]", "material.particle.youngs_modulus", scale=1e-6, help="dt ∝ 1/√E"),
        Field("nup", "Particle ν", "material.particle.poisson_ratio"),
        Field("Ew", "Wall E [MPa]", "material.wall.youngs_modulus", scale=1e-6),
        Field("nuw", "Wall ν", "material.wall.poisson_ratio"),
        Field("mupp", "Friction particle-particle", "material.friction.particle_particle"),
        Field("mupw", "Friction particle-wall", "material.friction.particle_wall"),
        Field("epp", "Restitution particle-particle", "material.restitution.particle_particle"),
        Field("epw", "Restitution particle-wall", "material.restitution.particle_wall"),
        Field("rf", "Rolling friction (epsd2)", "material.rolling_friction_enabled", kind="check"),
        Field("rpp", "Rolling friction particle-particle", "material.rolling_friction.particle_particle",
              show=lambda c: c.material.rolling_friction_enabled),
        Field("rpw", "Rolling friction particle-wall", "material.rolling_friction.particle_wall",
              show=lambda c: c.material.rolling_friction_enabled),
        Field("coh", "Cohesion", "material.cohesion.model", kind="radio",
              options=[("none", "none"), ("sjkr", "SJKR"), ("sjkr2", "SJKR2")]),
        Field("cpp", "Cohesion energy density particle-particle [kJ/m³]", "material.cohesion.energy_density.particle_particle",
              scale=1e-3, show=lambda c: c.material.cohesion.model != "none"),
        Field("cpw", "Cohesion energy density particle-wall [kJ/m³]", "material.cohesion.energy_density.particle_wall",
              scale=1e-3, show=lambda c: c.material.cohesion.model != "none"),
    ]),
    ("Filling and settling", False, [
        Field("phi", "Solid fraction in insertion region", "fill.insertion_packing"),
        Field("trel", "Minimum settling time [s]", "fill.t_relax_min"),
        Field("vrest", "At-rest speed [mm/s]", "fill.v_rest", scale=1e3),
        Field("seed", "Random seed", "fill.seed", kind="int"),
    ]),
    ("Numerics", False, [
        Field("dtf", "Time step / Rayleigh time", "numerics.dt_fraction"),
        Field("skin", "Neighbor skin / r_min", "numerics.skin_factor"),
        Field("chk", "Steps between end checks", "compaction.check_every", kind="int"),
    ]),
    ("Output", False, [
        Field("th", "Thermo every [steps]", "output.thermo_every", kind="int"),
        Field("hist", "Force history every [steps]", "output.history_every", kind="int"),
        Field("fde", "Particle dumps while filling", "output.fill_dump.enabled", kind="check"),
        Field("fdn", "Filling dump every [steps]", "output.fill_dump.every", kind="int",
              show=lambda c: c.output.fill_dump.enabled),
        Field("fdf", "Filling dump format", "output.fill_dump.format", kind="radio",
              options=[("custom", "text"), ("vtk", "VTK")], show=lambda c: c.output.fill_dump.enabled),
        Field("cde", "Particle dumps while compacting", "output.compact_dump.enabled", kind="check"),
        Field("cdn", "Compaction dump every [steps]", "output.compact_dump.every", kind="int",
              show=lambda c: c.output.compact_dump.enabled),
        Field("cdf", "Compaction dump format", "output.compact_dump.format", kind="radio",
              options=[("vtk", "VTK"), ("custom", "text")], show=lambda c: c.output.compact_dump.enabled,
              help="VTK needs LIGGGHTS built with VTK."),
        Field("fields", "Per-particle fields", kind="multi", options=[(f, f) for f in DUMP_FIELDS],
              get=lambda c: [f for f in c.output.compact_dump.fields if f in DUMP_FIELDS], put=_put_fields),
        Field("mvtk", "Mesh VTK with wall stresses", "output.mesh_vtk", kind="check"),
        Field("mvn", "Mesh VTK every [steps]", "output.mesh_vtk_every", kind="int", show=lambda c: c.output.mesh_vtk),
        Field("rst", "Periodic restarts every [steps] (0 = off)", "output.restart_every", kind="int"),
        Field("con", "Contact forces for force-chain analysis", "output.contacts.enabled", kind="check"),
        Field("conn", "Contact snapshots every [steps]", "output.contacts.every", kind="int",
              show=lambda c: c.output.contacts.enabled),
    ]),
]
FIELDS = [f for _, _, fs in SECTIONS for f in fs]


def cfg_from_values(base: CaseConfig, name: str, values: list, bins_rows: list | None) -> CaseConfig:
    cfg = base.copy()
    cfg.case_name = (name or "case").strip() or "case"
    # apply selectors first so value fields know which variant is active
    order = sorted(range(len(FIELDS)), key=lambda i: FIELDS[i].kind not in ("radio", "select", "check"))
    for i in order:
        FIELDS[i].apply(cfg, values[i])
    cfg.punch.n_theta = cfg.die.n_theta
    if cfg.powder.size.kind == "bins" and bins_rows is not None:
        cfg.powder.size.bins = [SizeBin(_si(float(r["d"]) * 1e-6), float(r["frac"])) for r in bins_rows
                                if r.get("d") not in (None, "") and r.get("frac") not in (None, "")]
    return cfg


def bins_rows_of(cfg: CaseConfig):
    return [{"d": round(b.diameter * 1e6, 6), "frac": b.fraction} for b in cfg.powder.size.bins] or \
        [{"d": 300.0, "frac": 1.0}]


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------
def control(f: Field, cfg: CaseConfig):
    v = f.value_of(cfg)
    if f.kind in ("num", "int"):
        c = dcc.Input(id=f.id, type="number", value=v, step=1 if f.kind == "int" else f.step,
                      debounce=True, className="num")
    elif f.kind == "text":
        c = dcc.Input(id=f.id, type="text", value=v, debounce=True)
    elif f.kind == "radio":
        c = dcc.RadioItems(id=f.id, value=v, options=[{"value": a, "label": b} for a, b in f.options],
                           className="radio", inline=True)
    elif f.kind == "select":
        c = dcc.Dropdown(id=f.id, value=v, options=[{"value": a, "label": b} for a, b in f.options], clearable=False)
    elif f.kind == "check":
        c = dcc.Checklist(id=f.id, value=v, options=[{"value": "on", "label": f.label}], className="check")
    else:
        c = dcc.Dropdown(id=f.id, value=v, multi=True, options=[{"value": a, "label": b} for a, b in f.options])
    label = [] if f.kind == "check" else [html.Label(f.label, htmlFor=f.id, title=f.help or "")]
    return html.Div(label + [c], id=f"wrap-{f.id}", className="field")


def build_layout(cfg: CaseConfig):
    sections = []
    for title, open_, fields in SECTIONS:
        body = [control(f, cfg) for f in fields]
        if title == "Powder":
            body.append(html.Div([
                html.Label("Size classes (diameter µm, fraction)"),
                dash_table.DataTable(
                    id="bins", data=bins_rows_of(cfg), editable=True, row_deletable=True,
                    columns=[{"name": "d [µm]", "id": "d", "type": "numeric"},
                             {"name": "fraction", "id": "frac", "type": "numeric"}],
                    style_cell={"fontFamily": "inherit", "fontSize": 13, "padding": "4px 8px"},
                    style_header={"fontWeight": 600, "background": "#f4f4f4"}),
                html.Button("+ row", id="add-row", className="small"),
            ], id="wrap-bins", className="field"))
        sections.append(html.Details([html.Summary(title)] + body, open=open_, className="section"))

    examples = sorted(p.stem for p in CONFIG_DIR.glob("*.yaml"))
    sidebar = html.Aside([
        html.H2("diegen"), html.Div(f"v{__version__} · LIGGGHTS die fill + compaction", className="muted"),
        html.Details([
            html.Summary("Load config"),
            dcc.Dropdown(id="example", options=examples, placeholder="Load an example…"),
            dcc.Upload(id="upload", children=html.Div(["Drop or ", html.A("choose a case.yaml")]), className="upload"),
            html.Div(id="load-msg", className="muted"),
        ], className="section"),
        html.Div([html.Label("Case name", htmlFor="name"),
                  dcc.Input(id="name", type="text", value=cfg.case_name, debounce=True)], className="field"),
        *sections,
    ], className="sidebar")

    main = html.Main([
        html.H1(id="title"),
        html.Div(id="kpis", className="kpis"),
        html.Div(id="alerts"),
        html.Div([
            html.Div(dcc.Graph(id="die", config={"displaylogo": False}), className="card die"),
            html.Div([
                dcc.Graph(id="psd", config={"displaylogo": False}),
                dcc.RadioItems(id="psd-basis", value="volume", inline=True, className="radio",
                               options=[{"value": "volume", "label": "Volume (mass) basis"},
                                        {"value": "number", "label": "Number basis"}]),
            ], className="card psd"),
            html.Div([
                html.Div([html.Span("Virtual micrograph", className="card-title"),
                          html.Button("Resample", id="resample", className="small")], className="card-head"),
                html.Img(id="micro", className="micro", alt="Simulated micrograph of particles drawn from the PSD"),
                html.Div("Number-weighted random draw from the size classes, shown as a 2D field. "
                         "Not a measurement.", className="muted"),
            ], className="card micro-card"),
        ], className="row"),
        dcc.Tabs([
            dcc.Tab(label="Compaction plan", children=[dcc.Graph(id="plan", config={"displaylogo": False}),
                                                       html.Div(id="plan-note", className="muted")]),
            dcc.Tab(label="Geometry and powder summary", children=[html.Div(id="summary", className="summary")]),
            dcc.Tab(label="Files", children=[
                html.Div([html.Button("Download case (.zip)", id="dl-zip", className="primary"),
                          html.Button("Download case.yaml", id="dl-yaml")], className="buttons"),
                dcc.RadioItems(id="preview", value="in.powder_fill_die", inline=True, className="radio",
                               options=["in.powder_fill_die", "in.compact_die", "case.yaml", "README.txt"]),
                html.Pre(id="file-text", className="code"),
            ]),
        ], className="tabs"),
        dcc.Store(id="cfg-yaml"), dcc.Store(id="base-yaml", data=cfg.to_yaml()),
        dcc.Download(id="download"),
    ], className="main")
    return html.Div([sidebar, main], className="app")


app = Dash(__name__, title="diegen", assets_folder=str(Path(__file__).parent / "assets"))
app.layout = build_layout(CaseConfig.load(DEFAULT_CASE))
VALUE_IDS = [f.id for f in FIELDS]


# --------------------------------------------------------------------------
# Callbacks
# --------------------------------------------------------------------------
@app.callback(
    [Output(i, "value") for i in VALUE_IDS] + [Output("bins", "data"), Output("name", "value"), Output("load-msg", "children"),
                                                         Output("base-yaml", "data")],
    Input("example", "value"), Input("upload", "contents"), Input("add-row", "n_clicks"),
    State("bins", "data"), State("upload", "filename"), prevent_initial_call=True)
def load_config(example, contents, _add, bins, filename):
    keep = [no_update] * len(VALUE_IDS)
    if ctx.triggered_id == "add-row":
        return keep + [(bins or []) + [{"d": None, "frac": None}], no_update, no_update, no_update]
    try:
        if ctx.triggered_id == "example" and example:
            cfg, msg = CaseConfig.load(CONFIG_DIR / f"{example}.yaml"), f"Loaded example {example}."
        elif ctx.triggered_id == "upload" and contents:
            raw = base64.b64decode(contents.split(",", 1)[1])
            cfg, msg = CaseConfig.from_dict(yaml.safe_load(raw)), f"Loaded {filename}."
        else:
            return keep + [no_update] * 4
    except Exception as e:
        return keep + [no_update, no_update, f"Could not read config: {e}", no_update]
    return [f.value_of(cfg) for f in FIELDS] + [bins_rows_of(cfg), cfg.case_name, msg, cfg.to_yaml()]


def kpi(label, value, hint=None):
    return html.Div([html.Div(label, className="kpi-label"), html.Div(value, className="kpi-value")],
                    className="kpi", title=hint or "")


def table(rows):
    return html.Table([html.Tbody([html.Tr([html.Td(a), html.Td(b)]) for a, b in rows])], className="tbl")


@app.callback(
    [Output("title", "children"), Output("kpis", "children"), Output("alerts", "children"),
     Output("die", "figure"), Output("psd", "figure"), Output("micro", "src"),
     Output("plan", "figure"), Output("plan-note", "children"), Output("summary", "children"),
     Output("cfg-yaml", "data")]
    + [Output(f"wrap-{i}", "style") for i in VALUE_IDS] + [Output("wrap-bins", "style")],
    [Input(i, "value") for i in VALUE_IDS] + [Input("bins", "data"), Input("name", "value"),
                                              Input("psd-basis", "value"), Input("resample", "n_clicks"),
                                              Input("base-yaml", "data")],
)
def update(*args):
    n = len(VALUE_IDS)
    values, bins, name, basis, resample, base_yaml = list(args[:n]), *args[n:n + 5]
    base = CaseConfig.from_dict(yaml.safe_load(base_yaml)) if base_yaml else CaseConfig.load(DEFAULT_CASE)
    try:
        cfg = cfg_from_values(base, name, values, bins)
        styles = [None if (f.show is None or f.show(cfg)) else {"display": "none"} for f in FIELDS]
        styles.append(None if cfg.powder.size.kind == "bins" else {"display": "none"})
        plan = make_plan(cfg)
    except Exception as e:
        err = html.Div(f"Configuration problem: {e}", className="alert error")
        empty = F.go.Figure()
        return (name, [], err, empty, empty, None, empty, "", "", no_update, *([no_update] * (n + 1)))
    ps = plan.powder
    kpis = [kpi("Particles", f"{ps.n_particles:,}"), kpi("Expected mass", f"{ps.expected_mass*1e6:.1f} mg"),
            kpi("D32 · span", f"{ps.desc.D32*1e6:.0f} µm · {ps.span:.2f}"), kpi("Time step", f"{plan.dt:.2e} s"),
            kpi("Bed height (est.)", f"{plan.bed_height_est*1e3:.2f} mm"),
            kpi("Cost (rough)", f"{core_hours(plan):.1f} core-h", "Assumes ~3e5 particle-steps per core-second")]
    alerts = [html.Div(["⛔ ", e], className="alert error") for e in plan.errors] + \
             [html.Div(["⚠ ", w], className="alert warn") for w in plan.warnings]
    die = F.die_figure(cfg, plan)
    psd = F.psd_figure(plan, basis)
    micro = F.svg_data_uri(F.micrograph_svg(plan, seed=cfg.fill.seed + (resample or 0)))
    pfig, note = F.plan_figure(cfg, plan)
    est = plan.compaction_steps_est
    note = " ".join(x for x in [note, f"Filling ≥ {plan.fill_steps_min:,} steps; compaction ~{est:,} steps (estimate)."
                                if est else ""] if x)
    summary = html.Div([
        html.Div([html.H3("Geometry"), table([
            ("Die radius × height", f"{cfg.die.radius*1e3:.3f} × {cfg.die.height*1e3:.1f} mm"),
            ("Punch radius / clearance", f"{cfg.punch.radius*1e3:.3f} mm / {(cfg.die.radius-cfg.punch.radius)*1e6:.0f} µm"),
            ("Die / largest particle", f"{2*cfg.die.radius/ps.d_max:.1f}"),
            ("Insertion region", f"r {plan.fill_radius*1e3:.2f} mm, z {plan.fill_z_lo*1e3:.2f}–{plan.fill_z_hi*1e3:.2f} mm"),
            ("Settled bed (est., φ = 0.60)", f"{plan.bed_height_est*1e3:.3f} mm"),
            ("Punch start (est.)", f"{plan.z_start_est*1e3:.3f} mm"),
            ("Punch end", f"{plan.z_final*1e3:.3f} mm" if plan.z_final is not None else "set by load"),
            ("Safety floor", f"{plan.min_thickness*1e3:.3f} mm")])]),
        html.Div([html.H3("Powder"), table([
            ("Size classes", f"{len(ps.classes)}"), ("d_min – d_max", f"{ps.d_min*1e6:.1f} – {ps.d_max*1e6:.1f} µm"),
            ("d10 / d50 / d90 (volume)", f"{ps.d10_v*1e6:.1f} / {ps.d50_v*1e6:.1f} / {ps.d90_v*1e6:.1f} µm"),
            ("Span (volume)", f"{ps.span:.4f}"),
            ("D[1,0] / D[3,2] / D[4,3]", f"{ps.desc.mean_n*1e6:.2f} / {ps.desc.D32*1e6:.2f} / {ps.desc.D43*1e6:.2f} µm"),
            ("Polydispersity σ/mean, skewness (number)", f"{ps.desc.cv_n:.3f}, {ps.desc.skew_n:+.2f}"),
            ("Particles", f"{ps.n_particles:,}"), ("Expected mass", f"{ps.expected_mass*1e6:.2f} mg")])]),
        html.Div([html.H3("Size classes"), html.Table(
            [html.Thead(html.Tr([html.Th(h) for h in ["d [µm]", "number %", "mass %", "expected count"]]))] +
            [html.Tbody([html.Tr([html.Td(f"{c.diameter*1e6:.2f}"), html.Td(f"{c.number_fraction*100:.3f}"),
                                  html.Td(f"{c.mass_fraction*100:.3f}"),
                                  html.Td(f"{ps.n_particles*c.number_fraction:,.0f}")])
                         for c in sorted(ps.classes, key=lambda c: c.diameter)])], className="tbl")]),
    ], className="summary-grid")
    return (cfg.case_name, kpis, alerts, die, psd, micro, pfig, note, summary, cfg.to_yaml(), *styles)


@app.callback(Output("file-text", "children"), Input("preview", "value"), Input("cfg-yaml", "data"))
def preview(name, cfg_yaml):
    if not cfg_yaml:
        return ""
    cfg = CaseConfig.from_dict(yaml.safe_load(cfg_yaml))
    plan = make_plan(cfg)
    if plan.errors:
        return "Fix the errors above to generate the files."
    return render(cfg, plan)[name]


@app.callback(Output("download", "data"), Input("dl-zip", "n_clicks"), Input("dl-yaml", "n_clicks"),
              State("cfg-yaml", "data"), prevent_initial_call=True)
def download(_z, _y, cfg_yaml):
    cfg = CaseConfig.from_dict(yaml.safe_load(cfg_yaml))
    if ctx.triggered_id == "dl-yaml":
        return dict(content=cfg_yaml, filename=f"{cfg.case_name}.yaml")
    if make_plan(cfg).errors:
        return no_update
    return dcc.send_bytes(case_zip(cfg), f"{cfg.case_name}.zip")


# --------------------------------------------------------------------------
def main(argv=None):
    from diegen import localcfg
    local = localcfg.load()
    ap = argparse.ArgumentParser(description="diegen dashboard (defaults from local.cfg)")
    ap.add_argument("--port", type=int, default=int(local.get("PORT") or 8501))
    ap.add_argument("--host", default=local.get("HOST") or "127.0.0.1")
    a = ap.parse_args(argv)
    print(f"diegen dashboard: http://localhost:{a.port}  (Ctrl+C to stop)", flush=True)
    try:
        import logging

        from waitress import serve
        logging.getLogger("waitress").setLevel(logging.ERROR)
        serve(app.server, host=a.host, port=a.port, threads=4)
    except ImportError:
        app.run(host=a.host, port=a.port, debug=False)


if __name__ == "__main__":
    main()
