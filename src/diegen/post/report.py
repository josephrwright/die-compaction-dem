"""`diegen post`: CSV tables and an HTML report for a study or a single case."""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Dict, List

import numpy as np

from ..config import CaseConfig
from ..psd import summarize
from .contacts import analyze_case
from .history import read_history
from .study import HIST, aggregate, collect, parse_selector, relative_compressibility, write_csv

BLUES = ["#257de0", "#f47230", "#00b894", "#8c5cd6", "#e8b000", "#d14b8f", "#4a5568", "#3aa6b9"]


def _grid(text: str) -> np.ndarray:
    lo, hi, step = (float(x) for x in text.split(":"))
    return np.round(np.arange(lo, hi + step / 2, step), 6)


def _fmt(v):
    if isinstance(v, float):
        if math.isnan(v):
            return ""
        return f"{v:.4g}"
    return str(v)


def run_post(a) -> int:
    root = Path(a.path)
    if not root.exists():
        print(f"{root} does not exist")
        return 1
    rd_grid = _grid(a.rd)
    data = collect(root, rd_grid)
    rows, curves = data["rows"], data["curves"]
    out = root / "post"
    out.mkdir(exist_ok=True)
    if data["missing"]:
        print(f"{len(data['missing'])} case(s) have no {HIST} yet: {', '.join(data['missing'][:8])}"
              + (" ..." if len(data["missing"]) > 8 else ""))
    if not rows:
        print("nothing to post-process yet")
        return 1
    groups = aggregate(rows, curves)
    write_csv(out / "results.csv", rows)
    write_csv(out / "groups.csv", groups)
    with open(out / "curves.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["rel_density"] + [f"{g['_label']} p_mean[Pa]" for g in groups]
                   + [f"{g['_label']} p_std[Pa]" for g in groups])
        for k, rd in enumerate(rd_grid):
            w.writerow([rd] + [_fmt(float(g["curve_mean"][k])) for g in groups]
                       + [_fmt(float(g["curve_std"][k])) for g in groups])

    rc = []
    if a.rc_ref:
        by = [b.strip() for b in a.rc_by.split(",")] if a.rc_by else []
        by = [b for b in by if b != "rep"]
        rc = relative_compressibility(rows, curves, parse_selector(a.rc_ref), by)
        with open(out / "rc.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["case_group", *by, "n", "rel_density", "rc_mean", "rc_std"])
            for e in rc:
                for k, rd in enumerate(rd_grid):
                    w.writerow([e["label"], *[e["by"][b] for b in by], e["n"], rd,
                                _fmt(float(e["rc_mean"][k])), _fmt(float(e["rc_std"][k]))])

    con_rows: List[Dict] = []
    if a.contacts:
        case_dirs = [root / r["case"] for r in rows] if (root / "manifest.csv").exists() else [root]
        for r, d in zip(rows, case_dirs):
            radii = None
            if (d / "case.yaml").exists():
                radii = [c.radius for c in summarize(CaseConfig.load(d / "case.yaml").powder).classes]
            h = read_history(d / HIST)
            for cr in analyze_case(d, radii, a.chain_angle, h):
                con_rows.append({"case": r["case"], "_label": r["_label"], **cr})
        if con_rows:
            write_csv(out / "contacts.csv", [{k: v for k, v in c.items() if k != "_label"} for c in con_rows])
        else:
            print("no contact snapshots found (enable output.contacts in the case config)")

    html = _html(root, rows, groups, rd_grid, rc, con_rows, a)
    if html:
        (out / "report.html").write_text(html)
    print(f"wrote {out}/  (results.csv, groups.csv, curves.csv"
          + (", rc.csv" if rc else "") + (", contacts.csv" if con_rows else "")
          + (", report.html" if html else "") + ")")
    return 0


def _html(root, rows, groups, rd_grid, rc, con_rows, a) -> str:
    try:
        import plotly.graph_objects as go
        from plotly.io import to_html
    except ImportError:
        print("plotly not installed: skipping report.html (pip install plotly)")
        return ""
    figs = []
    color_of = {g["_label"]: BLUES[k % len(BLUES)] for k, g in enumerate(groups)}
    font = dict(family="Inter, Segoe UI, Helvetica, Arial, sans-serif", size=12, color="#191919")

    def layout(fig, title, x, y, logy=False, height=460):
        fig.update_layout(title=dict(text=title, x=0), height=height, font=font, paper_bgcolor="white",
                          plot_bgcolor="white", legend=dict(orientation="h", y=-0.2),
                          margin=dict(l=60, r=20, t=50, b=40), hovermode="closest")
        fig.update_xaxes(title=x, showgrid=False, linecolor="#9c9c9c", ticks="outside")
        fig.update_yaxes(title=y, gridcolor="#e6e6e6", type="log" if logy else "linear", zeroline=False)
        return fig

    # compressibility
    fig = go.Figure()
    for g in groups:
        col = color_of[g["_label"]]
        m, s = g["curve_mean"] / 1e6, g["curve_std"] / 1e6
        ok = np.isfinite(m) & (m > 0)
        x = rd_grid[ok]
        if g["n_rep"] > 1:
            fig.add_trace(go.Scatter(x=np.r_[x, x[::-1]], y=np.r_[(m + s)[ok], np.clip(m - s, 1e-9, None)[ok][::-1]],
                                     fill="toself", fillcolor=col, opacity=0.18, line=dict(width=0),
                                     hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=x, y=m[ok], mode="lines", name=f"{g['_label']} (n={g['n_rep']})",
                                 line=dict(color=col, width=2),
                                 hovertemplate="RD %{x:.3f}<br>%{y:.3g} MPa<extra>" + g["_label"] + "</extra>"))
    figs.append(layout(fig, "Compressibility (replicate mean ± 1 s.d.)", "Relative density",
                       "Punch pressure [MPa]", logy=True))

    # RC
    if rc:
        xcol = a.rc_x
        if xcol and all(_isnum(e["row"].get(xcol)) for e in rc):
            xs = sorted({float(e["row"][xcol]) for e in rc})
            Z = np.full((len(rd_grid), len(xs)), np.nan)
            for e in rc:
                Z[:, xs.index(float(e["row"][xcol]))] = e["rc_mean"]
            with np.errstate(all="ignore"):
                fig = go.Figure(go.Contour(x=xs, y=rd_grid, z=np.log10(Z), colorscale="RdBu", zmid=0,
                                           colorbar=dict(title="log10 RC"),
                                           hovertemplate=f"{xcol} %{{x}}<br>RD %{{y:.3f}}<br>log10 RC %{{z:.3f}}<extra></extra>"))
            figs.append(layout(fig, "Relative compressibility RC = P(case) / P(reference)", xcol, "Relative density"))
        else:
            fig = go.Figure()
            fig.add_hline(y=1, line=dict(color="#9c9c9c", dash="dot"))
            for e in rc:
                col = color_of.get(e["label"], "#666666")
                ok = np.isfinite(e["rc_mean"])
                fig.add_trace(go.Scatter(x=rd_grid[ok], y=e["rc_mean"][ok], mode="lines", name=e["label"],
                                         line=dict(color=col, width=2),
                                         error_y=dict(type="data", array=e["rc_std"][ok], visible=e["n"] > 1,
                                                      thickness=1, width=0, color=col),
                                         hovertemplate="RD %{x:.3f}<br>RC %{y:.3f}<extra>" + e["label"] + "</extra>"))
            figs.append(layout(fig, "Relative compressibility RC = P(case) / P(reference)", "Relative density",
                               "RC [-]", logy=True))

    # contacts
    if con_rows:
        for key, title in [("Z_mean", "Mean coordination number"),
                           ("strong_load_fraction", "Load carried by the strong network"),
                           ("chain_particle_fraction", "Particles in force chains"),
                           ("fabric_az_strong", "Strong-network fabric anisotropy along z")]:
            fig = go.Figure()
            labels = list(dict.fromkeys(c["_label"] for c in con_rows))
            for lab in labels:
                pts = sorted((c.get("rd", math.nan), c.get(key, math.nan)) for c in con_rows if c["_label"] == lab)
                fig.add_trace(go.Scatter(x=[p[0] for p in pts], y=[p[1] for p in pts], mode="markers",
                                         marker=dict(size=8, color=color_of.get(lab, "#666666"),
                                                     line=dict(color="white", width=1)), name=lab))
            figs.append(layout(fig, title, "Relative density", key, height=380))

    # metrics table (pressures in MPa)
    cols = [("_label", "case", 1), ("n_rep", "n", 1), ("rd_onset", "RD onset", 1), ("p_rd60", "P @ RD 0.60 [MPa]", 1e-6),
            ("p_rd70", "P @ RD 0.70 [MPa]", 1e-6), ("p_rd80", "P @ RD 0.80 [MPa]", 1e-6),
            ("kawakita_a", "Kawakita a", 1), ("kawakita_b", "Kawakita b [1/MPa]", 1e6),
            ("heckel_Py", "Heckel Py [MPa]", 1e-6), ("recovery", "elastic recovery", 1),
            ("D32", "D32 [µm]", 1e6), ("span", "span", 1)]

    def cell(g, c, sc):
        v = g.get(c, "")
        if not _isnum(v) or isinstance(v, str) and c == "_label":
            return str(v)
        txt = _fmt(float(v) * sc)
        sd = g.get(c + "_std")
        if _isnum(sd) and not math.isnan(float(sd)) and float(sd) > 0:
            txt += f" ± {_fmt(float(sd) * sc)}"
        return txt
    head = "".join(f"<th>{h}</th>" for _, h, _ in cols)
    body = "".join("<tr>" + "".join(f"<td>{cell(g, c, sc)}</td>" for c, _, sc in cols) + "</tr>" for g in groups)
    table = f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    parts = [to_html(f, include_plotlyjs=(i == 0), full_html=False) for i, f in enumerate(figs)]
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>diegen report: {root.name}</title>"
            "<style>body{font-family:Inter,Segoe UI,Helvetica,Arial,sans-serif;margin:24px;color:#191919}"
            "table{border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}"
            "td,th{border-bottom:1px solid #e3e3e0;padding:4px 8px;text-align:left}th{color:#666}</style></head>"
            f"<body><h1>{root.name}</h1><p>{len(rows)} run(s) in {len(groups)} group(s). "
            "± is one standard deviation over replicates.</p>" + table + "".join(parts) + "</body></html>")


def _isnum(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False
