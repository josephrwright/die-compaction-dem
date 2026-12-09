"""Headless smoke test of the Streamlit dashboard (skipped when streamlit is not installed)."""
from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
APP = str(Path(__file__).resolve().parents[1] / "app" / "dashboard.py")


def _run():
    at = st_testing.AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def test_dashboard_loads_reference_case():
    at = _run()
    assert at.title[0].value == "reference_normal_300mg"
    assert any(m.label == "Particles" for m in at.metric)


@pytest.mark.parametrize("control", ["displacement", "force"])
def test_dashboard_switch_control(control):
    at = _run()
    radio = [r for r in at.radio if r.label == "Control"][0]
    radio.set_value(control).run()
    assert not at.exception, at.exception


@pytest.mark.parametrize("kind", ["mono", "normal", "lognormal", "bins"])
def test_dashboard_switch_distribution(kind):
    at = _run()
    radio = [r for r in at.radio if r.label == "Size distribution"][0]
    radio.set_value(kind).run()
    assert not at.exception, at.exception
