"""Contact-network analysis of LIGGGHTS contact snapshots (force chains, load sharing).

Inputs per snapshot (written by in.compact_die when output.contacts.enabled):
  contacts_<step>.local       one row per particle-particle contact, 17 columns:
                              x_i y_i z_i x_j y_j z_j id_i id_j periodic f(3) f_n(3) area overlap
                              (f = force on particle i from j)
  cparticles_<step>.liggghts  id type radius x y z

Measures (all on compressive particle-particle contacts):
  coordination   mean contacts per particle, overall and by size class; rattlers (< 2 contacts)
  load share     fraction of the total normal force carried by each class pair (e.g. coarse-fine)
  strong network contacts with normal force above the mean (Radjai et al. 1998): their share
                 of contacts and of load, and which class pairs carry it
  fabric         second-order contact-normal fabric along the loading axis z, as
                 a_z = 7.5 (F_zz - 1/3); also force-weighted
  force chains   Peters et al. (2005): particles whose major principal stress exceeds the mean,
                 linked where both particles' major principal directions lie within
                 `angle` of the branch vector joining them; chains = linked groups of >= 3
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

CONTACT_COLS = 17


def read_dump_local(path: str | Path) -> Tuple[int, np.ndarray]:
    with open(path) as fh:
        lines = fh.read().splitlines()
    step = int(lines[lines.index("ITEM: TIMESTEP") + 1].split()[0])
    k = next(i for i, l in enumerate(lines) if l.startswith("ITEM: ENTRIES"))
    rows = [list(map(float, l.split())) for l in lines[k + 1:] if l.strip()]
    arr = np.array(rows, dtype=float) if rows else np.zeros((0, CONTACT_COLS))
    return step, arr


def read_dump_atoms(path: str | Path) -> Tuple[int, Dict[str, np.ndarray]]:
    with open(path) as fh:
        lines = fh.read().splitlines()
    step = int(lines[lines.index("ITEM: TIMESTEP") + 1].split()[0])
    k = next(i for i, l in enumerate(lines) if l.startswith("ITEM: ATOMS"))
    names = lines[k].split()[2:]
    arr = np.array([list(map(float, l.split())) for l in lines[k + 1:] if l.strip()], dtype=float)
    return step, {n: arr[:, i] for i, n in enumerate(names)}


def _step_of(p: Path) -> int:
    m = re.findall(r"(\d+)", p.stem)
    return int(m[-1]) if m else -1


def snapshot_pairs(case_dir: str | Path) -> List[Tuple[int, Path, Path]]:
    post = Path(case_dir) / "post_compact"
    con = {_step_of(p): p for p in post.glob("contacts_*.local")}
    par = {_step_of(p): p for p in post.glob("cparticles_*.liggghts")}
    return [(s, con[s], par[s]) for s in sorted(set(con) & set(par))]


def classify(radius: np.ndarray, class_radii: Optional[Sequence[float]] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Size class index per particle (0 = finest). Uses the known class radii when given,
    otherwise the distinct radii present (rounded to 1e-6 relative)."""
    if class_radii is None or len(class_radii) == 0:
        r = np.unique(np.round(radius / radius.max(), 6)) * radius.max()
    else:
        r = np.sort(np.asarray(class_radii, dtype=float))
    idx = np.abs(radius[:, None] - r[None, :]).argmin(axis=1)
    return idx, r


def analyze(contacts: np.ndarray, atoms: Dict[str, np.ndarray], class_radii=None,
            angle_deg: float = 45.0, min_chain: int = 3) -> Dict[str, float]:
    ids = atoms["id"].astype(np.int64)
    rad = atoms["radius"]
    X = np.stack([atoms["x"], atoms["y"], atoms["z"]], axis=1)
    N = len(ids)
    pos = {int(t): k for k, t in enumerate(ids)}
    cls, cr = classify(rad, class_radii)
    nc = len(cr)
    out: Dict[str, float] = {"n_particles": float(N), "n_classes": float(nc)}

    if contacts.shape[0] == 0:
        out.update({"n_contacts": 0.0, "Z_mean": 0.0})
        return out
    ii = np.array([pos.get(int(t), -1) for t in contacts[:, 6]])
    jj = np.array([pos.get(int(t), -1) for t in contacts[:, 7]])
    ok = (ii >= 0) & (jj >= 0) & (ii != jj)
    c = contacts[ok]
    ii, jj = ii[ok], jj[ok]
    xi, xj = c[:, 0:3], c[:, 3:6]
    branch = xj - xi
    L = np.linalg.norm(branch, axis=1)
    L[L == 0] = 1e-30
    n = branch / L[:, None]                       # unit normal from i to j
    f_i = c[:, 9:12]                              # force on i
    fn = -np.einsum("ij,ij->i", f_i, n)           # > 0: compressive (j pushes i away)
    comp = fn > 0
    ii, jj, n, fn, f_i = ii[comp], jj[comp], n[comp], fn[comp], f_i[comp]
    M = len(fn)
    out["n_contacts"] = float(M)

    # ---- coordination
    Z = np.bincount(ii, minlength=N) + np.bincount(jj, minlength=N)
    out["Z_mean"] = float(Z.mean())
    out["rattler_fraction"] = float(np.mean(Z < 2))
    for k in range(nc):
        sel = cls == k
        out[f"Z_c{k}"] = float(Z[sel].mean()) if sel.any() else math.nan

    # ---- load share by class pair
    ci, cj = np.minimum(cls[ii], cls[jj]), np.maximum(cls[ii], cls[jj])
    total = fn.sum()
    fmean = fn.mean()
    strong = fn > fmean
    out["f_mean"] = float(fmean)
    out["strong_contact_fraction"] = float(strong.mean())
    out["strong_load_fraction"] = float(fn[strong].sum() / total)
    for a in range(nc):
        for b in range(a, nc):
            sel = (ci == a) & (cj == b)
            out[f"load_c{a}c{b}"] = float(fn[sel].sum() / total)
            out[f"strong_c{a}c{b}"] = float(strong[sel].sum() / max(strong.sum(), 1))
    q = np.quantile(fn / fmean, [0.5, 0.9, 0.99])
    out["f_over_mean_p50"], out["f_over_mean_p90"], out["f_over_mean_p99"] = map(float, q)

    # ---- fabric along z
    Fzz = float(np.mean(n[:, 2] ** 2))
    Fzz_w = float(np.sum(fn * n[:, 2] ** 2) / total)
    out["fabric_az"] = 7.5 * (Fzz - 1.0 / 3.0)
    out["fabric_az_force"] = 7.5 * (Fzz_w - 1.0 / 3.0)
    out["fabric_az_strong"] = 7.5 * (float(np.mean(n[strong, 2] ** 2)) - 1.0 / 3.0) if strong.any() else math.nan

    # ---- particle stress tensors (compression positive): sigma_p = (1/V_p) sum_c f_c (x) b_c
    # for particle i: force from j is f_i, branch to the contact point b = r_i n
    # for particle j: force from i is -f_i, branch b = -r_j n   -> both give r * (f (x) n) terms
    V = 4.0 / 3.0 * np.pi * rad ** 3
    S = np.zeros((N, 3, 3))
    outer = np.einsum("ci,cj->cij", -f_i, n)      # (-f_i) (x) n  (compressive positive)
    outer = 0.5 * (outer + outer.transpose(0, 2, 1))
    np.add.at(S, ii, outer * rad[ii][:, None, None])
    np.add.at(S, jj, outer * rad[jj][:, None, None])
    S /= V[:, None, None]
    w, vec = np.linalg.eigh(S)
    s1 = w[:, -1]                                 # major principal stress
    v1 = vec[:, :, -1]
    has = Z > 0
    s1_mean = float(s1[has].mean()) if has.any() else 0.0
    hi = (s1 > s1_mean) & has
    out["stressed_fraction"] = float(hi[has].mean()) if has.any() else math.nan

    # ---- force chains (Peters et al. 2005)
    cos_t = math.cos(math.radians(angle_deg))
    a_i = np.abs(np.einsum("ij,ij->i", v1[ii], n)) >= cos_t
    a_j = np.abs(np.einsum("ij,ij->i", v1[jj], n)) >= cos_t
    link = hi[ii] & hi[jj] & a_i & a_j
    parent = np.arange(N)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in zip(ii[link], jj[link]):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    linked = np.zeros(N, bool)
    linked[ii[link]] = True
    linked[jj[link]] = True
    roots = np.array([find(k) for k in range(N)])
    labels, sizes = np.unique(roots[linked], return_counts=True)
    chain_roots = set(labels[sizes >= min_chain].tolist())
    in_chain = np.array([linked[k] and roots[k] in chain_roots for k in range(N)])
    lengths = sizes[sizes >= min_chain]
    out["n_chains"] = float(len(lengths))
    out["chain_len_mean"] = float(lengths.mean()) if len(lengths) else 0.0
    out["chain_len_max"] = float(lengths.max()) if len(lengths) else 0.0
    out["chain_particle_fraction"] = float(in_chain.mean())
    out["chain_vertical_alignment"] = float(np.mean(np.abs(v1[in_chain, 2]))) if in_chain.any() else math.nan
    num_frac = np.bincount(cls, minlength=nc) / N
    for k in range(nc):
        frac_in = float(np.mean(cls[in_chain] == k)) if in_chain.any() else math.nan
        out[f"chain_enrich_c{k}"] = frac_in / num_frac[k] if num_frac[k] > 0 else math.nan
    return out


def analyze_case(case_dir: str | Path, class_radii=None, angle_deg: float = 45.0,
                 history=None) -> List[Dict[str, float]]:
    from .history import step_to_rd
    rows = []
    for step, cpath, ppath in snapshot_pairs(case_dir):
        _, con = read_dump_local(cpath)
        _, atoms = read_dump_atoms(ppath)
        r = {"step": float(step)}
        if history is not None:
            rd = step_to_rd(history, step)
            r["rd"] = rd if rd is not None else math.nan
        r.update(analyze(con, atoms, class_radii, angle_deg))
        rows.append(r)
    return rows
