import math
import re
from pathlib import Path

import pytest

from diegen.config import CaseConfig, MatchConfig, SizeConfig
from diegen.generate import render
from diegen.psd import FREE_PARAMS, LOCATIONS, describe, resolve
from diegen.sweep import expand, load_sweep, write_study

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = ["normal", "lognormal", "weibull", "skewnormal", "uniform", "bimodal"]


@pytest.mark.parametrize("kind", FAMILIES)
@pytest.mark.parametrize("n_bins", [3, 5, 9, 17])
def test_exact_location_and_span(kind, n_bins):
    cfg = SizeConfig(kind=kind, n_bins=n_bins, sigma=40e-6,
                     match=MatchConfig(location="d50_v", value=300e-6, span=0.8))
    try:
        cls, _ = resolve(cfg)
    except ValueError as e:              # e.g. two narrow modes in 3 classes cannot be that narrow
        assert kind == "bimodal" and n_bins <= 5 and "out of reach" in str(e)
        return
    d = describe(cls)
    assert d.d50_v == pytest.approx(300e-6, rel=1e-9)
    assert d.span == pytest.approx(0.8, rel=1e-8)
    assert sum(c.number_fraction for c in cls) == pytest.approx(1)
    assert sum(c.mass_fraction for c in cls) == pytest.approx(1)


@pytest.mark.parametrize("loc", LOCATIONS)
def test_every_location_descriptor(loc):
    cfg = SizeConfig(kind="lognormal", sigma_g=1.4, match=MatchConfig(location=loc, value=250e-6))
    assert describe(resolve(cfg)[0]).get(loc) == pytest.approx(250e-6, rel=1e-12)


def test_scaling_keeps_shape():
    """Location matching is a pure rescale: fractions and span unchanged."""
    a = resolve(SizeConfig(kind="weibull", weibull_k=3))[0]
    b = resolve(SizeConfig(kind="weibull", weibull_k=3, match=MatchConfig(location="D32", value=123e-6)))[0]
    assert [c.mass_fraction for c in a] == pytest.approx([c.mass_fraction for c in b])
    assert describe(a).span == pytest.approx(describe(b).span)


def test_bimodal_free_parameters():
    for free in FREE_PARAMS["bimodal"]:
        cfg = SizeConfig(kind="bimodal", n_bins=24, sigma_g=1.1, mode_ratio=4.0,
                         match=MatchConfig(location="D32", value=300e-6, span=2.0, free=free))
        try:
            d = describe(resolve(cfg)[0])
        except ValueError as e:
            assert "out of reach" in str(e) or "jump" in str(e)
            continue
        assert d.span == pytest.approx(2.0, rel=1e-6)


def test_unreachable_span_is_reported():
    cfg = SizeConfig(kind="bimodal", n_bins=2, match=MatchConfig(span=1.0))
    with pytest.raises(ValueError, match="out of reach"):
        resolve(cfg)


def test_skew_sign():
    pos = describe(resolve(SizeConfig(kind="skewnormal", sigma=60e-6, skew_alpha=5, basis="number"))[0])
    neg = describe(resolve(SizeConfig(kind="skewnormal", sigma=60e-6, skew_alpha=-5, basis="number"))[0])
    assert pos.skew_n > 0 > neg.skew_n


def test_measured_csv(tmp_path):
    f = tmp_path / "psd.csv"
    # a log-uniform cumulative curve between 100 and 400 um (by volume)
    rows = ["d_um,cum_pct"] + [f"{100 * 4 ** (k / 10):.4f},{k * 10}" for k in range(11)]
    f.write_text("\n".join(rows))
    cls, _ = resolve(SizeConfig(kind="measured", measured_file=str(f), n_bins=10))
    d = describe(cls)
    assert d.d50_v == pytest.approx(200e-6, rel=0.02)      # geometric midpoint
    assert len(cls) == 10


def test_sweep_equivalents_and_manifest(tmp_path):
    spec = load_sweep(ROOT / "studies" / "which_mean.yaml")
    spec["replicates"] = 2
    cases = expand(spec)
    assert len(cases) == 10 and not any(c.error for c in cases)
    logn = next(c for c in cases if c.case == "lognormal" and c.rep == 1)
    d = logn.plan.powder.desc
    for c in cases:
        if c.case.startswith("mono_") and c.rep == 1:
            by = c.params["equivalent_by"]
            assert c.cfg.powder.size.kind == "mono"
            assert c.cfg.powder.size.d50 == pytest.approx(d.get(by))
    seeds = {c.cfg.fill.seed for c in cases}
    assert len(seeds) == 2                                # one seed per replicate, shared across variants
    out = write_study(spec, tmp_path / "s")
    assert (out := tmp_path / "s").joinpath("manifest.csv").is_file()
    assert (out / "run_all.sh").stat().st_mode & 0o111
    lines = [l for l in (out / "cases.txt").read_text().splitlines() if not l.startswith("#")]
    assert len(lines) == 10 and all((out / l / "in.compact_die").is_file() for l in lines)


def test_sweep_grid_names_and_errors(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text(f"""
name: t
base: {ROOT / 'studies' / '_common_12mm.yaml'}
set: {{powder.size.kind: bimodal, powder.size.match.span: 1.0}}
grid: {{powder.size.n_bins: [2, 9]}}
""")
    cases = expand(load_sweep(p))
    names = [c.name for c in cases]
    assert names == ["n_bins-2", "n_bins-9"]
    assert "out of reach" in cases[0].error and not cases[1].error


def test_sweep_rejects_unknown_paths(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("name: t\nset: {powder.size.colour: red}\n")
    with pytest.raises(KeyError):
        expand(load_sweep(p))


@pytest.mark.parametrize("path", sorted((ROOT / "studies").glob("[!_]*.yaml")), ids=lambda p: p.stem)
def test_example_studies_expand_without_errors(path):
    cases = expand(load_sweep(path))
    assert cases and not [c.error for c in cases if c.error]


def test_cohesion_and_contacts_in_scripts():
    cfg = CaseConfig.load(ROOT / "configs" / "lognormal_matched_cohesive.yaml")
    s = render(cfg)
    comp = s["in.compact_die"]
    assert "pair_style      gran model hertz tangential history cohesion sjkr" in comp
    assert re.search(r"wall/gran model hertz tangential history cohesion sjkr mesh", comp)
    assert "cohesionEnergyDensity peratomtypepair 2 100000 0 0 0" in comp
    assert "compute         cpairs all pair/gran/local pos id force force_normal contactArea delta" in comp
    cols = re.findall(r"c_cpairs\[(\d+)\]", comp)
    assert [int(c) for c in cols] == list(range(1, 18))   # 6 pos + 3 id + 3 force + 3 normal + area + overlap
    assert "cparticles_*.liggghts id type radius x y z" in comp
    assert "cohesion sjkr" in s["in.powder_fill_die"]


def test_history_has_step_column():
    comp = render(CaseConfig())["in.compact_die"]
    assert '"${stepNow} ${tNow} ${zPunch}' in comp and 'title "# step time[s]' in comp
