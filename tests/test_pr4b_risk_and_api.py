import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import OptimizeRequest, optimize_procurement, recommend
from backend.rules import fx_risk
from backend.rules.composite_risk import (
    compute_composite_risk,
    evaluate_idle_time_risk,
)
from backend.rules.seasonal_risk import get_spanned_months


def _optimize_request_kwargs():
    return {
        "origin_ports": ["Rizhao"],
        "dest_port": "Paradip",
        "period_demand_t": [1000.0],
        "initial_inventory_t": 0.0,
        "safety_stock_t": 0.0,
        "max_inventory_t": 500.0,
        "trading_days_per_period": 20,
        "time_limit_seconds": 10.0,
    }


def test_idle_risk_without_feasible_vessel_is_severe_not_optimal():
    result = evaluate_idle_time_risk([], 50000.0, None)

    assert result["tier"] == "Severe"
    assert result["score"] == 100.0
    assert result["utilization_pct"] is None
    assert "Optimal capacity utilization" not in result["message"]


@pytest.mark.parametrize("tier,score", [("High", 75.0), ("Severe", 100.0)])
def test_composite_low_never_claims_all_dimensions_low_when_one_is_elevated(
    tier, score
):
    market_risk = {
        "overall_verdict": "Low",
        "pct_days_flagged": 0.0,
    }
    seasonal_risk = {
        "tier": "Low",
        "score": 25.0,
        "message": "Low seasonal risk",
    }
    fx_risk_data = {
        "status": "available",
        "tier": "Low",
        "score": 25.0,
        "message": "Low FX risk",
    }
    idle_risk = {
        "tier": tier,
        "score": score,
        "message": "Elevated idle risk",
    }

    result = compute_composite_risk(
        market_risk, seasonal_risk, fx_risk_data, idle_risk
    )

    assert result["composite_tier"] == "Low"
    assert "Low composite risk" in result["recommendation"]
    assert "across all evaluated dimensions" not in result["recommendation"]


def test_seasonal_default_end_date_is_inclusive_horizon_span():
    assert get_spanned_months("2026-01-01", 31) == [1]
    assert get_spanned_months("2026-01-31", 1) == [1]
    assert get_spanned_months("2026-12-02", 30) == [12]
    assert get_spanned_months("2026-01-01", 30) == [1]


def test_seasonal_explicit_end_date_still_inclusive():
    assert get_spanned_months(
        "2026-01-31", 30, end_date="2026-02-01"
    ) == [1, 2]


def test_fx_docs_correct_annualized_threshold_and_keep_060_threshold():
    assert fx_risk.THRESHOLD_MODERATE_MAX == 0.60

    module_doc = fx_risk.__doc__ or ""
    assert "> 10%" not in module_doc
    assert ">10%" not in module_doc
    assert "9.5%" in module_doc

    high_doc = fx_risk.THRESHOLDS_DOC["high"]
    assert "> 10%" not in high_doc
    assert ">10%" not in high_doc
    assert "9.5%" in high_doc


@pytest.mark.parametrize(
    "field,value",
    [
        ("period_demand_t", [1000.0] * 25),
        ("trading_days_per_period", 61),
        ("time_limit_seconds", 60.5),
    ],
)
def test_optimize_request_rejects_values_above_upper_bounds(field, value):
    kwargs = _optimize_request_kwargs()
    kwargs[field] = value

    with pytest.raises(ValidationError):
        OptimizeRequest(**kwargs)


def test_optimize_request_accepts_exact_upper_bounds():
    kwargs = _optimize_request_kwargs()
    kwargs["period_demand_t"] = [1000.0] * 24
    kwargs["trading_days_per_period"] = 60
    kwargs["time_limit_seconds"] = 60.0

    request = OptimizeRequest(**kwargs)

    assert len(request.period_demand_t) == 24
    assert request.trading_days_per_period == 60
    assert request.time_limit_seconds == 60.0


def test_recommend_file_not_found_detail_includes_actual_error(monkeypatch):
    def raise_missing(*args, **kwargs):
        raise FileNotFoundError("custom missing reference file")

    monkeypatch.setattr("backend.app.recommend_voyage", raise_missing)

    with pytest.raises(HTTPException) as exc_info:
        recommend(
            cargo_qty=1000.0,
            origin="Rizhao",
            destination="Paradip",
            horizon_days=90,
        )

    assert exc_info.value.status_code == 500
    assert "custom missing reference file" in exc_info.value.detail


def test_optimize_file_not_found_detail_includes_actual_error(monkeypatch):
    def raise_missing(*args, **kwargs):
        raise FileNotFoundError("custom missing optimizer file")

    monkeypatch.setattr(
        "backend.app.optimize_procurement_schedule", raise_missing
    )
    request = OptimizeRequest(**_optimize_request_kwargs())

    with pytest.raises(HTTPException) as exc_info:
        optimize_procurement(request)

    assert exc_info.value.status_code == 500
    assert "custom missing optimizer file" in exc_info.value.detail
