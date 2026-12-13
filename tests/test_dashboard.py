"""Headless tests of the Dash dashboard: figures, callbacks and the served page."""
import math
import random
import sys
from pathlib import Path

import pytest

pytest.importorskip("dash")
APP_DIR = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP_DIR))

import dashboard as D  # noqa: E402
import figures as F  # noqa: E402
from diegen.config import CaseConfig  # noqa: E402
from diegen.plan import make_plan  # noqa: E402

CONFIGS = sorted((APP_DIR.parent / "configs").glob("*.yaml"))


def _values(cfg):
    return [f.value_of(cfg) for f in D.FIELDS]


def _update(cfg, basis="volume"):
    return D.update(*_values(cfg), D.bins_rows_of(cfg), cfg.case_name, basis, 0, cfg.to_yaml())


def test_page_serves():
    client = D.app.server.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/_dash-layout").status_code == 200


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.stem)
def test_fields_roundtrip(path):
    """Loading a config into the controls and reading it back gives the same config."""
    cfg = CaseConfig.load(path)
    back = D.cfg_from_values(cfg, cfg.case_name, _values(cfg), D.bins_rows_of(cfg))
    assert back == cfg


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.stem)
@pytest.mark.parametrize("basis", ["volume", "number"])
def test_update_callback(path, basis):
    out = _update(CaseConfig.load(path), basis)
    title, kpis, alerts, die, psd, micro = out[:6]
    assert title == CaseConfig.load(path).case_name
    assert len(kpis) == 6
    assert micro.startswith("data:image/svg+xml;base64,")
    assert len(out) == 10 + len(D.FIELDS) + 1


def test_switching_control_and_end_condition():
    cfg = CaseConfig.load(CONFIGS[0])
    vals = _values(cfg)
    ids = [f.id for f in D.FIELDS]
    vals[ids.index("ctrl")] = "force"
    vals[ids.index("endk")] = "max_pressure"
    vals[ids.index("end_max_pressure")] = 80.0          # kPa
    new = D.cfg_from_values(cfg, "x", vals, D.bins_rows_of(cfg))
    assert new.compaction.control == "force"
    assert new.compaction.end.kind == "max_pressure" and math.isclose(new.compaction.end.value, 8e4)


def test_psd_cumulative_reaches_100():
    for path in CONFIGS:
        plan = make_plan(CaseConfig.load(path))
        for basis in ("volume", "number"):
            fig = F.psd_figure(plan, basis)
            cum = fig.data[2].y
            assert cum[0] == 0 and math.isclose(cum[-1], 100.0, rel_tol=1e-9)
            assert fig.data[2].yaxis == "y2"


def test_micrograph_particles_do_not_overlap():
    cfg = CaseConfig.load(APP_DIR.parent / "configs" / "lognormal_force_ramp.yaml")
    plan = make_plan(cfg)
    rng = random.Random(3)
    W, placed = F.place_particles(F.sample_diameters(plan, 160, rng), 0.42, rng)
    assert len(placed) > 120
    for i, (x1, y1, d1) in enumerate(placed):
        for x2, y2, d2 in placed[i + 1:]:
            assert math.hypot(x1 - x2, y1 - y2) >= (d1 + d2) / 2 * 0.9999


def test_micrograph_sizes_follow_number_distribution():
    cfg = CaseConfig.load(APP_DIR.parent / "configs" / "lognormal_force_ramp.yaml")
    plan = make_plan(cfg)
    ds = F.sample_diameters(plan, 20000, random.Random(0))
    mean = sum(ds) / len(ds)
    assert abs(mean - plan.powder.d_mean_n) / plan.powder.d_mean_n < 0.03


def test_psd_log_axis_shapes_use_data_coordinates():
    """On a log axis, vertical marker lines are in data units and annotations in log10 units."""
    cfg = CaseConfig.load(APP_DIR.parent / "configs" / "lognormal_matched_cohesive.yaml")
    cfg.powder.size.kind = "bimodal"
    plan = make_plan(cfg)
    fig = F.psd_figure(plan, "volume")
    assert fig.layout.xaxis.type == "log"
    d50 = plan.powder.d50_v * 1e6
    assert any(abs(sh.x0 - d50) < 1e-9 for sh in fig.layout.shapes)
    assert any(abs(an.x - math.log10(d50)) < 1e-9 for an in fig.layout.annotations)
