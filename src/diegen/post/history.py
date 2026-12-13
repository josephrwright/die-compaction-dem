"""Punch history (post_compact/punch_force.txt) -> compressibility curve and scalar metrics."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Dict, Optional, Sequence

import numpy as np

_ALIASES = {"time[s]": "time", "z_punch[m]": "z", "Fz_punch[N]": "F", "p_punch[Pa]": "p", "Fz_die[N]": "F_die",
            "rel_density": "rd", "z_bed_top[m]": "z_bed", "F_target[N]": "F_target", "step": "step"}


def read_history(path: str | Path) -> Dict[str, np.ndarray]:
    """Columns of a punch_force.txt written by in.compact_die, keyed step/time/z/F/p/F_die/rd/z_bed/F_target."""
    path = Path(path)
    names = None
    rows = []
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            if s.startswith("#"):
                if names is None:
                    names = [_ALIASES.get(t, re.sub(r"\[.*\]", "", t)) for t in s.lstrip("#").split()]
                continue
            try:
                rows.append([float(x) for x in s.split()])
            except ValueError:
                continue
    if names is None:
        raise ValueError(f"{path}: no title line")
    if not rows:
        raise ValueError(f"{path}: no data rows")
    arr = np.array([r for r in rows if len(r) == len(names)], dtype=float)
    return {n: arr[:, i] for i, n in enumerate(names)}


def loading_curve(h: Dict[str, np.ndarray], smooth: int = 1):
    """Loading branch as a monotone curve: rows where relative density reaches a new maximum,
    up to the global maximum. Returns (rd, p, index into the history)."""
    rd, p = h["rd"], h["p"]
    if len(rd) == 0:
        return rd, p, np.array([], dtype=int)
    i_max = int(np.argmax(rd))
    keep, best = [], -np.inf
    for i in range(i_max + 1):
        if rd[i] > best:
            keep.append(i)
            best = rd[i]
    idx = np.array(keep, dtype=int)
    pp = p[idx].copy()
    if smooth > 1 and len(pp) >= smooth:
        k = smooth // 2
        pp = np.array([np.median(pp[max(0, j - k): j + k + 1]) for j in range(len(pp))])
    return rd[idx], pp, idx


def p_at(rd: np.ndarray, p: np.ndarray, targets: Sequence[float]) -> np.ndarray:
    """Pressure at the given relative densities (linear interpolation; NaN outside the curve)."""
    out = np.full(len(targets), np.nan)
    if len(rd) < 2:
        return out
    for k, t in enumerate(targets):
        if rd[0] <= t <= rd[-1]:
            out[k] = float(np.interp(t, rd, p))
    return out


def _linfit(x, y):
    if len(x) < 3:
        return math.nan, math.nan, math.nan
    A = np.vstack([x, np.ones_like(x)]).T
    (m, c), *_ = np.linalg.lstsq(A, y, rcond=None)
    yhat = m * x + c
    ss = np.sum((y - np.mean(y)) ** 2)
    r2 = 1 - np.sum((y - yhat) ** 2) / ss if ss > 0 else math.nan
    return float(m), float(c), float(r2)


def metrics(h: Dict[str, np.ndarray], rd_targets: Sequence[float] = (0.6, 0.65, 0.7, 0.75, 0.8, 0.85),
            onset_fraction: float = 1e-3, heckel_range=(0.2, 0.8)) -> Dict[str, float]:
    """Scalar descriptors of one compaction:

    rd_onset   relative density when the punch first carries load (p > onset_fraction * p_max)
    rd_max, p_max
    p_rdXX     punch pressure [Pa] at relative density XX
    kawakita_a, kawakita_b [1/Pa], kawakita_rd0: P/C = P/a + 1/(a b), C = 1 - rd0/rd (volume
               reduction); rd0 is fitted (within 0.1 below rd_onset) for the straightest line
    heckel_K [1/Pa], heckel_Py [Pa] = 1/K: ln(1/(1-rd)) = K P + A over heckel_range of p_max
    work_J     punch work during loading
    recovery   (z_release - z_end)/z_end after unloading (NaN without unloading)
    """
    out: Dict[str, float] = {}
    rd, p, idx = loading_curve(h)
    if len(rd) < 3:
        return {"n_points": float(len(rd))}
    pmax = float(np.max(p))
    out["n_points"] = float(len(rd))
    out["p_max"] = pmax
    out["rd_max"] = float(rd[-1])
    on = np.nonzero(p > onset_fraction * pmax)[0]
    i_on = int(on[0]) if len(on) else 0
    rd0 = float(rd[i_on])
    out["rd_onset"] = rd0
    for t, v in zip(rd_targets, p_at(rd, p, rd_targets)):
        out[f"p_rd{int(round(t * 100)):02d}"] = v
    # Kawakita, with the initial density rd0 fitted (the straightest P/C-vs-P line), because the
    # first loaded sample sits slightly past the true start of compaction
    def kaw(r0):
        C = 1.0 - r0 / rd
        m = (np.arange(len(rd)) >= i_on) & (C > 1e-3) & (p > 0)
        if m.sum() < 3:
            return (math.nan,) * 3
        return _linfit(p[m], p[m] / C[m])

    lo_r, hi_r = max(rd0 - 0.1, 1e-3), rd0
    g = (math.sqrt(5) - 1) / 2
    x1, x2 = hi_r - g * (hi_r - lo_r), lo_r + g * (hi_r - lo_r)
    f = lambda r: -(kaw(r)[2]) if kaw(r)[2] == kaw(r)[2] else 1.0  # noqa: E731
    f1, f2 = f(x1), f(x2)
    for _ in range(60):
        if f1 < f2:
            hi_r, x2, f2 = x2, x1, f1
            x1 = hi_r - g * (hi_r - lo_r)
            f1 = f(x1)
        else:
            lo_r, x1, f1 = x1, x2, f2
            x2 = lo_r + g * (hi_r - lo_r)
            f2 = f(x2)
    r0 = 0.5 * (lo_r + hi_r)
    s, c, r2 = kaw(r0)
    out["kawakita_rd0"] = r0
    out["kawakita_a"] = 1.0 / s if s and s == s else math.nan
    out["kawakita_b"] = s / c if c and c == c and s == s else math.nan
    out["kawakita_r2"] = r2
    # Heckel
    m = (p >= heckel_range[0] * pmax) & (p <= heckel_range[1] * pmax) & (rd < 1)
    K, A, r2 = _linfit(p[m], -np.log(1 - rd[m])) if m.sum() >= 3 else (math.nan,) * 3
    out["heckel_K"] = K
    out["heckel_Py"] = 1.0 / K if K and K == K and K > 0 else math.nan
    out["heckel_r2"] = r2
    # work during loading (force x displacement); z decreases while loading
    z, F = h["z"][idx], h["F"][idx]
    out["work_J"] = float(np.sum(0.5 * (F[1:] + F[:-1]) * -(np.diff(z)))) if len(z) > 1 else math.nan
    # springback
    i_peak = int(np.argmax(h["rd"]))
    zr = h["z"]
    after = np.arange(len(zr)) > i_peak
    Fpk = float(np.max(h["F"]))
    z_end = float(np.min(zr[: i_peak + 1]))
    rel = np.nonzero(after & (h["F"] <= 0.01 * Fpk) & (zr > z_end * (1 + 1e-9)))[0]
    out["recovery"] = float((zr[rel[0]] - z_end) / z_end) if len(rel) else math.nan
    return out


def step_to_rd(h: Dict[str, np.ndarray], step: float) -> Optional[float]:
    if "step" not in h or len(h["step"]) == 0:
        return None
    i = int(np.argmin(np.abs(h["step"] - step)))
    return float(h["rd"][i])
