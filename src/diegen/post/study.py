"""Collect results across a study: metrics per case, replicate statistics, relative compressibility."""
from __future__ import annotations

import csv
import math
import warnings
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .history import loading_curve, metrics, p_at, read_history

HIST = Path("post_compact") / "punch_force.txt"
# manifest columns that describe a run rather than the case's physics
RUN_COLS = {"case", "rep", "seed", "status", "error", "n_particles", "n_classes", "mass_mg", "dt",
            "core_hours_est", "n_warnings"}
DESC_COLS = {"mean_n", "D32", "D43", "d10_v", "d50_v", "d90_v", "span", "cv_n", "skew_n", "kurt_n", "d_min", "d_max"}


def read_manifest(study: Path) -> List[Dict[str, str]]:
    with open(study / "manifest.csv", newline="") as fh:
        return list(csv.DictReader(fh))


def group_columns(rows: List[Dict[str, str]]) -> List[str]:
    """Columns that identify a physical case (everything except run bookkeeping and descriptors,
    which can differ slightly between replicates only through rounding)."""
    if not rows:
        return []
    return [k for k in rows[0] if k not in RUN_COLS and k not in DESC_COLS]


def group_key(row: Dict[str, str], cols: Sequence[str]) -> Tuple[str, ...]:
    return tuple(str(row.get(c, "")) for c in cols)


def _short(v: str) -> str:
    try:
        f = float(v)
        return f"{f:.4g}"
    except (TypeError, ValueError):
        return str(v)


def label(row: Dict[str, str], cols: Sequence[str]) -> str:
    parts = []
    for c in cols:
        v = row.get(c, "")
        if v in ("", None):
            continue
        parts.append(str(v) if c == "variant" else f"{c.split('.')[-1]}={_short(v)}")
    return ", ".join(parts) or row.get("case", "")


def varying_columns(rows: List[Dict[str, str]], cols: Sequence[str]) -> List[str]:
    """Group columns whose value differs between rows (the ones worth showing in a label);
    a column determined by the variant name is dropped when 'variant' already varies."""
    vary = [c for c in cols if len({str(r.get(c, "")) for r in rows}) > 1]
    if "variant" in vary:
        by_variant = {}
        for r in rows:
            by_variant.setdefault(r.get("variant", ""), set()).add(tuple(str(r.get(c, "")) for c in vary))
        if all(len(v) == 1 for v in by_variant.values()):
            return ["variant"]
    return vary or list(cols)[:1]


def collect(study: Path, rd_grid: np.ndarray) -> Dict[str, object]:
    """Per-case metrics and curves for a study directory (with manifest) or a single case."""
    if (study / "manifest.csv").exists():
        rows = [r for r in read_manifest(study) if r.get("status", "ok") == "ok"]
        dirs = [study / r["case"] for r in rows]
    else:
        rows = [{"case": study.name, "rep": "1"}]
        dirs = [study]
    gcols = group_columns(rows) if (study / "manifest.csv").exists() else []
    lcols = varying_columns(rows, gcols) if gcols else []
    results, curves, missing = [], {}, []
    for r, d in zip(rows, dirs):
        hp = d / HIST
        if not hp.exists():
            missing.append(r["case"])
            continue
        h = read_history(hp)
        m = metrics(h)
        rd, p, _ = loading_curve(h)
        curves[r["case"]] = p_at(rd, p, rd_grid)
        results.append({**r, **m, "_group": group_key(r, gcols), "_label": label(r, lcols)})
    return {"rows": results, "curves": curves, "group_cols": gcols, "missing": missing}


def aggregate(results: List[Dict], curves: Dict[str, np.ndarray]):
    """Replicate mean/std per group, for curves and for numeric metrics."""
    groups: Dict[Tuple, List[Dict]] = {}
    for r in results:
        groups.setdefault(r["_group"], []).append(r)
    out = []
    for key, members in groups.items():
        C = np.array([curves[m["case"]] for m in members])
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            mean = np.nanmean(C, axis=0) if len(C) else np.array([])
            std = np.nanstd(C, axis=0, ddof=1) if len(C) > 1 else np.zeros_like(mean)
        g = {"_group": key, "_label": members[0]["_label"], "n_rep": len(members),
             "curve_mean": mean, "curve_std": std, "members": [m["case"] for m in members]}
        for c in members[0]:
            if c.startswith("_"):
                continue
            vals = []
            for m in members:
                try:
                    vals.append(float(m[c]))
                except (TypeError, ValueError):
                    vals = None
                    break
            if vals is None:
                g[c] = members[0][c]
            else:
                arr = np.array(vals, float)
                g[c] = float(np.nanmean(arr)) if np.isfinite(arr).any() else math.nan
                if len(arr) > 1 and c not in RUN_COLS:
                    g[c + "_std"] = float(np.nanstd(arr, ddof=1)) if np.isfinite(arr).sum() > 1 else math.nan
        out.append(g)
    return out


def parse_selector(text: Optional[str]) -> Dict[str, str]:
    """'variant=lognormal;powder.size.kind=mono' -> dict."""
    sel = {}
    if not text:
        return sel
    for part in text.replace(",", ";").split(";"):
        if part.strip():
            k, _, v = part.partition("=")
            sel[k.strip()] = v.strip()
    return sel


def _matches(row: Dict, sel: Dict[str, str]) -> bool:
    return all(str(row.get(k, "")) == v for k, v in sel.items())


def relative_compressibility(results: List[Dict], curves: Dict[str, np.ndarray], ref: Dict[str, str],
                             by: Sequence[str] = ()) -> List[Dict]:
    """RC(RD) = P_case(RD) / P_reference(RD) (as in the manuscript, with the distribution as
    reference and the monosized powder as case). Cases pair with the reference that shares the
    values of `by`; replicates pair by `rep` when both sides have it, else group means are used."""
    refs = [r for r in results if _matches(r, ref)]
    if not refs:
        raise ValueError(f"no reference cases match {ref}")
    others = [r for r in results if not _matches(r, ref)]
    pairs: Dict[Tuple, Dict] = {}
    for o in others:
        cands = [r for r in refs if all(str(r.get(b, "")) == str(o.get(b, "")) for b in by)]
        if not cands:
            continue
        same_rep = [r for r in cands if str(r.get("rep")) == str(o.get("rep"))]
        rr = same_rep or cands
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            Pr = np.nanmean(np.array([curves[r["case"]] for r in rr]), axis=0)
        with np.errstate(all="ignore"):
            rc = curves[o["case"]] / Pr
        key = (o["_group"], tuple(str(o.get(b, "")) for b in by))
        e = pairs.setdefault(key, {"label": o["_label"], "by": {b: o.get(b, "") for b in by},
                                   "row": o, "rc": []})
        e["rc"].append(rc)
    out = []
    for e in pairs.values():
        R = np.array(e["rc"])
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            e["rc_mean"] = np.nanmean(R, axis=0)
            e["rc_std"] = np.nanstd(R, axis=0, ddof=1) if len(R) > 1 else np.zeros(R.shape[1])
        e["n"] = len(R)
        out.append(e)
    return out


def write_csv(path: Path, rows: List[Dict], drop_private: bool = True):
    if not rows:
        return
    cols = list(dict.fromkeys(k for r in rows for k in r if not (drop_private and k.startswith("_"))))
    cols = [c for c in cols if not isinstance(rows[0].get(c), (np.ndarray, list))]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
