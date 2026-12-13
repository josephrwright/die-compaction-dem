"""Post-processing on synthetic data with known answers (no LIGGGHTS run needed)."""
import math
from argparse import Namespace
from pathlib import Path

import numpy as np
import pytest

from diegen.post import contacts as C
from diegen.post.history import loading_curve, metrics, read_history
from diegen.post.report import run_post
from diegen.post.study import aggregate, collect, relative_compressibility
from diegen.sweep import load_sweep, write_study

ROOT = Path(__file__).resolve().parents[1]
TITLE = "# step time[s] z_punch[m] Fz_punch[N] p_punch[Pa] Fz_die[N] rel_density z_bed_top[m]\n"


def kawakita_history(path: Path, a=0.4, b=2e-7, rd0=0.55, pmax=5e7, unload=True, noise=0.0, seed=0):
    """SYNTHETIC punch history following the Kawakita equation C = a b P / (1 + b P)."""
    rng = np.random.default_rng(seed)
    A = math.pi * 0.006 ** 2
    Vs = 1e-3 / 1540 * 1e0 * 1e-3       # 1 g at 1540 kg/m3 -> m3
    P = np.linspace(0, pmax, 400)
    Cc = a * b * P / (1 + b * P)
    rd = rd0 / (1 - Cc)
    z = Vs / (math.pi * 0.006 ** 2 * rd)
    P_obs = P * (1 + noise * rng.standard_normal(len(P)))
    lines = [TITLE]
    step = 0
    for zi, pi, ri in zip(z, P_obs, rd):
        lines.append(f"{step} {step*1e-8:.6e} {zi:.9e} {pi*A:.6e} {pi:.6e} {-pi*A*0.8:.6e} {ri:.6f} {zi:.6e}\n")
        step += 100
    if unload:
        z_end, F_end = z[-1], pmax * A
        for k in range(1, 60):          # linear elastic unloading over a 2 % height recovery
            zi = z_end * (1 + 0.02 * k / 40)
            F = max(F_end * (1 - k / 40), 0.0)
            ri = Vs / (math.pi * 0.006 ** 2 * zi)
            lines.append(f"{step} {step*1e-8:.6e} {zi:.9e} {F:.6e} {F/A:.6e} 0 {ri:.6f} {zi:.6e}\n")
            step += 100
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines))
    return rd0


def test_kawakita_and_springback_recovered(tmp_path):
    p = tmp_path / "post_compact" / "punch_force.txt"
    kawakita_history(p, a=0.4, b=2e-7, rd0=0.55)
    h = read_history(p)
    m = metrics(h)
    assert m["rd_onset"] == pytest.approx(0.55, abs=0.01)   # first sampled point above 0.1 % of p_max
    assert m["kawakita_rd0"] == pytest.approx(0.55, abs=1e-3)
    assert m["kawakita_a"] == pytest.approx(0.4, rel=0.02)
    assert m["kawakita_b"] == pytest.approx(2e-7, rel=0.05)
    assert m["recovery"] == pytest.approx(0.02, rel=0.05)
    rd, pp, _ = loading_curve(h)
    assert np.all(np.diff(rd) > 0)
    # p at a density inside the curve, from the closed form
    t = 0.7
    C_t = 1 - 0.55 / t
    P_t = C_t / (0.4 * 2e-7 - 2e-7 * C_t)
    assert m["p_rd70"] == pytest.approx(P_t, rel=0.01)


def _synthetic_study(tmp_path):
    spec = load_sweep(ROOT / "studies" / "which_mean.yaml")
    spec["replicates"] = 2
    out = tmp_path / "which_mean"
    cases = write_study(spec, out)
    # SYNTHETIC results: monosized powders compact with a lower Kawakita b than the distribution
    b = {"lognormal": 2e-7, "mono_mean_n": 1e-7, "mono_D32": 1.5e-7, "mono_D43": 1.8e-7, "mono_d50v": 1.7e-7}
    for c in cases:
        kawakita_history(out / c.name / "post_compact" / "punch_force.txt", b=b[c.case], noise=0.01, seed=c.rep)
    return out


def test_study_collect_aggregate_and_rc(tmp_path):
    out = _synthetic_study(tmp_path)
    grid = np.arange(0.56, 0.85, 0.01)
    data = collect(out, grid)
    assert len(data["rows"]) == 10 and not data["missing"]
    groups = aggregate(data["rows"], data["curves"])
    assert len(groups) == 5 and all(g["n_rep"] == 2 for g in groups)
    rc = relative_compressibility(data["rows"], data["curves"], {"variant": "lognormal"})
    by_label = {e["label"].split(",")[0]: e for e in rc}
    assert set(by_label) == {"mono_mean_n", "mono_D32", "mono_D43", "mono_d50v"}
    # with identical a and rd0, P scales as 1/b, so RC = b_ref / b_case everywhere
    k = 10
    assert by_label["mono_mean_n"]["rc_mean"][k] == pytest.approx(2.0, rel=0.05)
    assert by_label["mono_D43"]["rc_mean"][k] == pytest.approx(2 / 1.8, rel=0.05)


def test_post_cli_writes_tables_and_report(tmp_path):
    out = _synthetic_study(tmp_path)
    a = Namespace(path=str(out), rc_ref="variant=lognormal", rc_by=None, rc_x=None, rd="0.56:0.84:0.01",
                  contacts=False, chain_angle=45.0)
    assert run_post(a) == 0
    for f in ["results.csv", "groups.csv", "curves.csv", "rc.csv", "report.html"]:
        assert (out / "post" / f).is_file()
    assert "Relative compressibility" in (out / "post" / "report.html").read_text()


# ---------------------------------------------------------------- contacts
def lattice_snapshot(nx=4, ny=4, nz=8, r=1e-4, fv=10.0, fh=1.0, big_every=0):
    """SYNTHETIC simple-cubic packing under vertical load: every vertical contact carries fv,
    every horizontal contact fh (compressive)."""
    gap = 2 * r * 0.999
    ids, X, R = [], [], []
    k = 1
    for iz in range(nz):
        for iy in range(ny):
            for ix in range(nx):
                ids.append(k)
                X.append((ix * gap, iy * gap, iz * gap))
                R.append(r * (1.2 if big_every and (ix + iy) % big_every == 0 else 1.0))
                k += 1
    X = np.array(X)
    idx = {(ix, iy, iz): (iz * ny + iy) * nx + ix for iz in range(nz) for iy in range(ny) for ix in range(nx)}
    rows = []
    for (ix, iy, iz), i in idx.items():
        for d, f in (((1, 0, 0), fh), ((0, 1, 0), fh), ((0, 0, 1), fv)):
            j = idx.get((ix + d[0], iy + d[1], iz + d[2]))
            if j is None:
                continue
            n = np.array(d, float)
            fi = -f * n                       # force on i pushes it away from j (compression)
            rows.append([*X[i], *X[j], ids[i], ids[j], 0, *fi, *fi, 1e-9, 1e-7])
    atoms = {"id": np.array(ids, float), "type": np.ones(len(ids)), "radius": np.array(R),
             "x": X[:, 0], "y": X[:, 1], "z": X[:, 2]}
    return np.array(rows), atoms


def test_contacts_lattice_forces_and_chains():
    con, atoms = lattice_snapshot()
    m = C.analyze(con, atoms)
    nx, ny, nz = 4, 4, 8
    n_v = nx * ny * (nz - 1)
    n_h = 2 * (nx - 1) * ny * nz
    assert m["n_contacts"] == n_v + n_h
    assert m["Z_mean"] == pytest.approx(2 * (n_v + n_h) / (nx * ny * nz))
    assert m["strong_contact_fraction"] == pytest.approx(n_v / (n_v + n_h))
    assert m["strong_load_fraction"] == pytest.approx(10 * n_v / (10 * n_v + n_h))
    assert m["fabric_az_strong"] == pytest.approx(7.5 * (1 - 1 / 3))
    # every vertical column is a force chain (interior particles share the same stress)
    assert m["n_chains"] >= 1
    assert m["chain_vertical_alignment"] == pytest.approx(1.0, abs=1e-6)
    assert m["chain_len_max"] >= nz - 2


def test_contacts_size_classes_and_load_share():
    con, atoms = lattice_snapshot(big_every=2)
    m = C.analyze(con, atoms)
    assert m["n_classes"] == 2
    share = m["load_c0c0"] + m["load_c0c1"] + m["load_c1c1"]
    assert share == pytest.approx(1.0)


def test_dump_readers_roundtrip(tmp_path):
    con, atoms = lattice_snapshot(nx=2, ny=2, nz=2)
    post = tmp_path / "post_compact"
    post.mkdir()
    with open(post / "contacts_5000.local", "w") as fh:
        fh.write(f"ITEM: TIMESTEP\n5000\nITEM: NUMBER OF ENTRIES\n{len(con)}\nITEM: BOX BOUNDS ff ff ff\n"
                 "0 1\n0 1\n0 1\nITEM: ENTRIES " + " ".join(f"c_cpairs[{k}]" for k in range(1, 18)) + "\n")
        for r in con:
            fh.write(" ".join(f"{v:.9g}" for v in r) + "\n")
    with open(post / "cparticles_5000.liggghts", "w") as fh:
        fh.write(f"ITEM: TIMESTEP\n5000\nITEM: NUMBER OF ATOMS\n{len(atoms['id'])}\nITEM: BOX BOUNDS ff ff ff\n"
                 "0 1\n0 1\n0 1\nITEM: ATOMS id type radius x y z\n")
        for k in range(len(atoms["id"])):
            fh.write(f"{int(atoms['id'][k])} 1 {atoms['radius'][k]} {atoms['x'][k]} {atoms['y'][k]} {atoms['z'][k]}\n")
    pairs = C.snapshot_pairs(tmp_path)
    assert [p[0] for p in pairs] == [5000]
    rows = C.analyze_case(tmp_path)
    assert rows[0]["n_contacts"] == len(con)
