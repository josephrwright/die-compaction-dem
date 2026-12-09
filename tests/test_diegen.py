import math
import re
from pathlib import Path

import pytest

from diegen.config import CaseConfig, SizeBin
from diegen.generate import CaseError, primes_from, render, write_case
from diegen.geometry import bounds, die_mesh, normal, punch_mesh, read_ascii_stl
from diegen.plan import make_plan, rayleigh_time
from diegen.psd import size_classes, summarize

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = sorted((ROOT / "configs").glob("*.yaml"))


# ---------------------------------------------------------------- config
def test_roundtrip_yaml(tmp_path):
    cfg = CaseConfig()
    cfg.compaction.control = "force"
    cfg.powder.size.bins = [SizeBin(3e-4, 0.5), SizeBin(2e-4, 0.5)]
    p = tmp_path / "c.yaml"
    cfg.save(p)
    assert CaseConfig.load(p) == cfg


def test_unknown_key_rejected():
    with pytest.raises(KeyError, match="unknown key"):
        CaseConfig.from_dict({"powder": {"densty": 1500}})


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.stem)
def test_example_configs_generate(path, tmp_path):
    cfg = CaseConfig.load(path)
    plan = make_plan(cfg)
    assert plan.ok, plan.errors
    out = write_case(cfg, tmp_path / cfg.case_name)
    for f in ["in.powder_fill_die", "in.compact_die", "meshes/die.stl", "meshes/punch.stl", "case.yaml"]:
        assert (out / f).is_file()
    # the config written into the case reproduces the same case
    assert CaseConfig.load(out / "case.yaml") == cfg


# ---------------------------------------------------------------- PSD
def test_mono():
    cfg = CaseConfig()
    ps = summarize(cfg.powder)
    m1 = cfg.powder.density * math.pi / 6 * cfg.powder.size.d50 ** 3
    assert ps.n_particles == round(300e-6 / m1)
    assert ps.d10_v == ps.d50_v == ps.d90_v == cfg.powder.size.d50


@pytest.mark.parametrize("kind", ["normal", "lognormal"])
def test_continuous_fractions_sum_to_one(kind):
    cfg = CaseConfig()
    cfg.powder.size.kind = kind
    cfg.powder.size.sigma = 40e-6
    cls = size_classes(cfg.powder.size)
    assert len(cls) == cfg.powder.size.n_bins
    assert math.isclose(sum(c.number_fraction for c in cls), 1.0)
    assert math.isclose(sum(c.mass_fraction for c in cls), 1.0)
    # volume basis: the mass-weighted median is near d50
    ps = summarize(cfg.powder)
    assert abs(ps.d50_v - 300e-6) / 300e-6 < 0.05


def test_number_vs_mass_basis():
    """Same bins, number basis -> fine particles dominate the count, not the mass."""
    cfg = CaseConfig()
    cfg.powder.size.kind = "bins"
    cfg.powder.size.basis = "number"
    cfg.powder.size.bins = [SizeBin(400e-6, 0.5), SizeBin(100e-6, 0.5)]
    cls = {round(c.diameter * 1e6): c for c in size_classes(cfg.powder.size)}
    assert math.isclose(cls[100].number_fraction, 0.5)
    assert math.isclose(cls[400].mass_fraction, 64 / 65)


def test_reference_case_matches_original():
    """configs/reference_normal_300mg.yaml reproduces the uploaded script's PSD block."""
    cfg = CaseConfig.load(ROOT / "configs" / "reference_normal_300mg.yaml")
    ps = summarize(cfg.powder)
    assert abs(ps.n_particles - 13781) <= 2
    assert abs(ps.expected_mass * 1e6 - 300.01) < 0.1
    assert abs(ps.d50_v * 1e6 - 300.0) < 0.1
    txt = render(cfg)["in.powder_fill_die"]
    assert "radius constant 1.51082024e-04" in txt and "radius constant 1.48915019e-04" in txt


# ---------------------------------------------------------------- geometry
def test_die_mesh_bounds_and_normals():
    tris = die_mesh(0.01, 0.04, 48, 0.002, 0.0025)
    b = bounds(tris)
    assert math.isclose(b["rmax"], 0.01, rel_tol=1e-9)
    assert b["zmin"] == 0 and math.isclose(b["zmax"], 0.04)
    for t in tris:
        n = normal(t)
        cz = sum(v[2] for v in t) / 3
        cx, cy = (sum(v[0] for v in t) / 3, sum(v[1] for v in t) / 3)
        if abs(n[2]) > 0.5:      # bottom faces down
            assert n[2] < 0 and cz == 0
        else:                    # wall faces out
            assert n[0] * cx + n[1] * cy > 0


def test_punch_faces_down():
    assert all(normal(t)[2] < -0.99 for t in punch_mesh(0.0098))


def test_matches_uploaded_die(tmp_path):
    ref = read_ascii_stl(ROOT / "reference" / "original" / "die.stl")
    gen = die_mesh(0.01, 0.04, 48, 0.002, 0.0025)
    assert bounds(ref) == pytest.approx(bounds(gen), abs=1e-9)


# ---------------------------------------------------------------- numerics / checks
def test_rayleigh_time_matches_original_formula():
    # original part-1 formula with r = 0.5 mm, rho = 1500, E = 5e6, nu = 0.45
    G = 5e6 / (2 * 1.45)
    expect = math.pi * 5e-4 / (0.1631 * 0.45 + 0.8766) * math.sqrt(1500 / G)
    assert math.isclose(rayleigh_time(5e-4, 1500, 5e6, 0.45), expect)


def test_dt_uses_smallest_particle():
    cfg = CaseConfig()
    cfg.powder.size.kind = "bins"
    cfg.powder.size.bins = [SizeBin(400e-6, 0.5), SizeBin(100e-6, 0.5)]
    plan = make_plan(cfg)
    assert math.isclose(plan.dt, 0.05 * rayleigh_time(50e-6, 1540, 5e6, 0.45))


def test_servo_velocity_limit_is_checked():
    cfg = CaseConfig()
    cfg.compaction.control = "force"
    cfg.compaction.end.kind = "max_force"
    cfg.compaction.end.value = 10
    cfg.compaction.force.vel_max = 1e3
    plan = make_plan(cfg)
    assert any("skin/(2 dt)" in e for e in plan.errors)
    with pytest.raises(CaseError):
        render(cfg)


def test_force_geometric_end_needs_cap():
    cfg = CaseConfig()
    cfg.compaction.control = "force"
    assert any("max_force" in e for e in make_plan(cfg).errors)


def test_fill_too_tall_is_an_error():
    cfg = CaseConfig()
    cfg.powder.target_mass_mg = 20000
    assert any("insertion region" in e for e in make_plan(cfg).errors)


def test_primes():
    ps = primes_from(15485863, 3)
    assert ps == [15485863, 15485867, 15485917]


# ---------------------------------------------------------------- script content
def _scripts(**over):
    cfg = CaseConfig()
    for path, val in over.items():
        obj = cfg
        keys = path.split("__")
        for k in keys[:-1]:
            obj = getattr(obj, k)
        setattr(obj, keys[-1], val)
    return render(cfg)


def test_distribution_is_massbased_and_weights_sum_to_one():
    cfg = CaseConfig()
    cfg.powder.size.kind = "lognormal"
    txt = render(cfg)["in.powder_fill_die"]
    block = txt.split("particledistribution/discrete", 1)[1].split("region", 1)[0]
    w = [float(x) for x in re.findall(r"pts\d+ ([0-9.]+)", block)]
    assert len(w) == 9 and math.isclose(sum(w), 1.0, rel_tol=1e-8)


def test_displacement_geometric_uses_exact_stroke():
    s = _scripts()["in.compact_die"]
    assert "run             ${nStroke}" in s and "move/mesh mesh punch linear 0. 0. -${vLoad}" in s
    assert "servo" not in s.split("Meshes")[1].split("Integration")[0]


def test_displacement_pressure_loop():
    s = _scripts(compaction__end__kind="max_pressure", compaction__end__value=1e5)["in.compact_die"]
    assert 'if              "${Fz} >= ${Fcap}" then "jump SELF load_done"' in s
    assert "label           load_done" in s


def test_force_control_script():
    s = _scripts(compaction__control="force", compaction__end__kind="max_force",
                 compaction__end__value=20.0)["in.compact_die"]
    assert "mesh/surface/stress/servo" in s
    assert "target_val v_Fset" in s and "axis 0. 0. -1." in s
    assert "move/mesh" not in s            # servo cannot be combined with move/mesh
    assert "f_punch[9]" in s


def test_unload_displacement():
    s = _scripts(compaction__unload__enabled=True)["in.compact_die"]
    assert "linear 0. 0. ${vUnload}" in s and "powder_unloaded.restart" in s


def test_no_unsupported_syntax():
    """LIGGGHTS 3.8 (LAMMPS 2013): no $( ) immediate expressions, no 'quit N', no min()/max()."""
    for over in [{}, dict(compaction__control="force", compaction__force__max_force=10.0)]:
        for name, txt in _scripts(**over).items():
            if not name.startswith("in."):
                continue
            assert "$(" not in txt
            assert not re.search(r"^\s*quit\s+\d", txt, re.M)
            code = "\n".join(line.split("#", 1)[0] for line in txt.splitlines())
            assert not re.search(r"\b(min|max)\(", code)
            # every ${var} used is defined by a variable command or is a loop/label-safe builtin
            defined = set(re.findall(r"^\s*variable\s+(\w+)", txt, re.M))
            used = set(re.findall(r"\$\{(\w+)\}", txt))
            assert used <= defined, (name, used - defined)
            for v in re.findall(r"\bv_(\w+)", txt):
                assert v in defined, (name, v)
