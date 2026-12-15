"""Smoke tests for the Streamlit-free backend service facade."""

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import backend.service as service


def test_service_imports_without_streamlit():
    code = """
import builtins

real_import = builtins.__import__

def block_streamlit(name, *args, **kwargs):
    if name == "streamlit" or name.startswith("streamlit."):
        raise ImportError("Streamlit import blocked by test")
    return real_import(name, *args, **kwargs)

builtins.__import__ = block_streamlit
import backend.service
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_get_forecast_passthrough(monkeypatch):
    forecast_data = [{
        "ds": "2026-12-15",
        "yhat": 2000.0,
        "yhat_lower": 1800.0,
        "yhat_upper": 2200.0,
    }]
    calls = []

    def fake_get_forecast(vessel_class="bdi", horizon_days=90):
        calls.append((vessel_class, horizon_days))
        return forecast_data

    monkeypatch.setattr(service._forecast, "get_forecast", fake_get_forecast)

    assert service.get_forecast("bpi", 30) is forecast_data
    assert calls == [("bpi", 30)]


def test_recommend_vessel_passthrough(monkeypatch):
    recommendations = [{
        "vessel_class": "Panamax",
        "feasible": True,
        "reasons": [],
        "total_cost": 100000,
        "rate_per_tonne": 2.0,
    }]
    rates = {"panamax": 22.1}
    calls = []

    def fake_recommend_vessel(cargo_qty_tonnes, origin_port, dest_port, rate_lookup):
        calls.append((cargo_qty_tonnes, origin_port, dest_port, rate_lookup))
        return recommendations

    monkeypatch.setattr(service._recommend, "recommend_vessel", fake_recommend_vessel)

    result = service.recommend_vessel(50000, "Origin", "Destination", rates)

    assert result is recommendations
    assert calls == [(50000, "Origin", "Destination", rates)]


def test_check_idle_time_risk_passthrough(monkeypatch):
    vessel = {"dwt_max": 100000}
    forecast_data = [{"ds": "2026-12-15", "yhat": 2000.0}]
    flags = [{
        "type": "under_utilization",
        "utilization_pct": 50.0,
        "message": "Consider a smaller vessel class or splitting cargo across voyages.",
    }]
    calls = []

    def fake_check_idle_time_risk(recommended_vessel_spec, cargo_qty_tonnes, forecast):
        calls.append((recommended_vessel_spec, cargo_qty_tonnes, forecast))
        return flags

    monkeypatch.setattr(service._idle_time, "check_idle_time_risk", fake_check_idle_time_risk)

    assert service.check_idle_time_risk(vessel, 50000, forecast_data) is flags
    assert calls == [(vessel, 50000, forecast_data)]
