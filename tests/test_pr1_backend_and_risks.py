"""Tests for PR1 backend concurrency, FX volatility, and seasonal calendar span."""

import inspect
import sys
from pathlib import Path

import pandas as pd
import pytest
import requests
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import backend.app as app_module
import backend.rules.fx_risk as fx_risk
from backend.rules.seasonal_risk import (
    compute_seasonal_risk,
    get_spanned_months,
)


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def _clear_fx_cache():
    clear = getattr(fx_risk, "clear_fx_cache", None)
    assert callable(clear), "backend.rules.fx_risk.clear_fx_cache must exist"
    clear()


def test_fx_volatility_ignores_weekend_gaps():
    dates = pd.bdate_range("2026-01-05", periods=45)
    rates = [
        83.0 + 0.04 * i + (i % 7) * 0.03
        for i in range(len(dates))
    ]
    rates_dict = {
        d.strftime("%Y-%m-%d"): {"INR": rate}
        for d, rate in zip(dates, rates)
    }
    expected = round(
        float(
            pd.Series(rates).pct_change().dropna().tail(30).std() * 100
        ),
        3,
    )

    result = fx_risk.compute_fx_risk(rates_dict=rates_dict)

    assert result["status"] == "available"
    assert result["rolling_30d_volatility_pct"] == expected


def test_fx_live_fetch_caches_success_within_ttl(monkeypatch):
    _clear_fx_cache()
    calls = []
    payload = {
        "rates": {
            "2026-01-02": {"INR": 83.0},
            "2026-01-05": {"INR": 83.2},
        }
    }

    def fake_get(url, params=None, timeout=None):
        calls.append((url, params, timeout))
        return _FakeResponse(payload)

    monkeypatch.setattr(fx_risk.requests, "get", fake_get)
    try:
        first = fx_risk.fetch_recent_usd_inr(days=60, timeout=10)
        second = fx_risk.fetch_recent_usd_inr(days=60, timeout=10)

        assert first == payload["rates"]
        assert second == payload["rates"]
        assert len(calls) == 1
    finally:
        _clear_fx_cache()


def test_fx_live_fetch_does_not_cache_failures(monkeypatch):
    _clear_fx_cache()
    attempts = []
    payload = {"rates": {"2026-01-02": {"INR": 83.0}}}

    def failing_get(url, params=None, timeout=None):
        attempts.append("fail")
        raise requests.RequestException("network down")

    monkeypatch.setattr(fx_risk.requests, "get", failing_get)
    try:
        with pytest.raises(requests.RequestException):
            fx_risk.fetch_recent_usd_inr(days=60, timeout=10)
        assert attempts == ["fail"]

        def success_get(url, params=None, timeout=None):
            attempts.append("success")
            return _FakeResponse(payload)

        monkeypatch.setattr(fx_risk.requests, "get", success_get)
        result = fx_risk.fetch_recent_usd_inr(days=60, timeout=10)

        assert result == payload["rates"]
        assert attempts == ["fail", "success"]
    finally:
        _clear_fx_cache()


def test_fx_live_fetch_does_not_cache_empty_response(monkeypatch):
    _clear_fx_cache()
    payloads = [
        {"rates": {}},
        {"rates": {"2026-01-02": {"INR": 83.0}}},
    ]
    calls = []

    def fake_get(url, params=None, timeout=None):
        response = _FakeResponse(payloads[len(calls)])
        calls.append(response)
        return response

    monkeypatch.setattr(fx_risk.requests, "get", fake_get)
    try:
        first = fx_risk.fetch_recent_usd_inr(days=60, timeout=10)
        second = fx_risk.fetch_recent_usd_inr(days=60, timeout=10)

        assert first == {}
        assert second == payloads[1]["rates"]
        assert len(calls) == 2
    finally:
        _clear_fx_cache()


def test_get_spanned_months_uses_optional_end_date():
    assert get_spanned_months("2026-06-22", 90) == [6, 7, 8, 9]
    assert get_spanned_months(
        "2026-06-22", 90, "2026-10-23"
    ) == [6, 7, 8, 9, 10]
    assert get_spanned_months(
        "2026-06-22", 90, end_date="2026-10-23"
    ) == [6, 7, 8, 9, 10]


def test_seasonal_risk_uses_forecast_end_date_for_calendar_span():
    legacy = compute_seasonal_risk("Paradip", "2026-06-22", 90)
    extended = compute_seasonal_risk(
        "Paradip",
        "2026-06-22",
        90,
        forecast_end_date="2026-10-23",
    )

    assert legacy["spanned_months"] == [6, 7, 8, 9]
    assert legacy["overlaps_peak"] is False
    assert legacy["tier"] == "Moderate"

    assert extended["spanned_months"] == [6, 7, 8, 9, 10]
    assert extended["overlaps_peak"] is True
    assert extended["tier"] == "High"


def test_health_returns_updated_service_name():
    with TestClient(app_module.app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["service"] == "margdarshak-freight-api"


def test_heavy_endpoints_are_sync_functions():
    assert not inspect.iscoroutinefunction(app_module.recommend)
    assert not inspect.iscoroutinefunction(app_module.optimize_procurement)


def test_cors_middleware_disallows_credentials():
    cors_entries = [
        middleware
        for middleware in app_module.app.user_middleware
        if middleware.cls is CORSMiddleware
    ]
    assert len(cors_entries) == 1
    assert cors_entries[0].kwargs.get("allow_credentials") is False


def test_optimize_missing_dataset_detail_matches_recommend(monkeypatch):
    def raise_missing(**kwargs):
        raise FileNotFoundError("missing bdi_clean.csv")

    monkeypatch.setattr(
        app_module, "optimize_procurement_schedule", raise_missing
    )
    payload = {
        "origin_ports": ["Newcastle (Australia)"],
        "dest_port": "Paradip",
        "period_demand_t": [70000.0],
        "initial_inventory_t": 0.0,
        "safety_stock_t": 0.0,
        "max_inventory_t": 200000.0,
    }
    with TestClient(app_module.app) as client:
        response = client.post("/api/optimize", json=payload)

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert "data/processed/bdi_clean.csv" in detail
    assert detail == (
        "Processed BDI dataset not found. Run data/clean.py to "
        "generate data/processed/bdi_clean.csv."
    )
