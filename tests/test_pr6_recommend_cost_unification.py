"""Regression tests for PR6 recommendation voyage-cost unification."""

import math
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import backend.forecasting.forecast as forecast
import backend.optimizer.voyage_model as voyage_model
import backend.service as service
from backend.app import app
from backend.vessel_recommender.recommend import (
    recommend_vessel,
    recommend_vessels,
)

ORIGIN = "Newcastle (Australia)"
DEST = "Gangavaram"
CARGO_T = 95000
REAL_MODEL_DIR = PROJECT_ROOT / "artifacts"
REAL_MODEL_PATH = REAL_MODEL_DIR / "model_bdi.pkl"
REAL_META_PATH = REAL_MODEL_DIR / "model_bdi.meta.json"


@pytest.fixture(scope="module")
def api_client(tmp_path_factory):
    temp_dir = tmp_path_factory.mktemp("pr6_api_model_artifacts")
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(forecast, "MODEL_DIR", str(temp_dir))
    if REAL_MODEL_PATH.exists():
        shutil.copy2(REAL_MODEL_PATH, temp_dir / REAL_MODEL_PATH.name)
        if REAL_META_PATH.exists():
            shutil.copy2(REAL_META_PATH, temp_dir / REAL_META_PATH.name)
    else:
        forecast.ensure_model_artifact()
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        monkeypatch.undo()


def _feasible(result):
    return [v for v in result["vessel_recommendations"] if v["feasible"]]


def test_recommend_voyage_populates_costs_and_sorted_order():
    result = service.recommend_voyage(
        CARGO_T, ORIGIN, DEST, horizon_days=90
    )
    feasible = _feasible(result)
    assert len(feasible) >= 2

    for vessel in feasible:
        assert isinstance(vessel["total_cost"], (int, float))
        assert math.isfinite(vessel["total_cost"])
        assert vessel["total_cost"] > 0
        assert isinstance(vessel["daily_charter_rate"], (int, float))
        assert vessel["daily_charter_rate"] > 0
        assert isinstance(vessel["rate_per_tonne"], (int, float))
        assert vessel["rate_per_tonne"] > 0

    costs = [vessel["total_cost"] for vessel in feasible]
    assert costs == sorted(costs)
    assert len(set(costs)) == len(costs)

    metadata = result["metadata"]
    assert metadata["rate_lookup"]["bdi"] > 0
    for key in ("capesize", "panamax", "supramax", "handysize"):
        assert metadata["rate_lookup"][key] is not None
        assert metadata["rate_lookup"][key] > 0
    assert "scenario_assumptions_unverified" in metadata["cost_basis"]
    rate_source = metadata["rate_source"].lower()
    assert "bdi" in rate_source
    assert "assumption" in rate_source
    assert "live" in rate_source


def test_recommend_voyage_speeds_days_and_costs_match_voyage_model():
    assumptions = voyage_model.load_optimizer_assumptions()
    result = service.recommend_voyage(
        CARGO_T, ORIGIN, DEST, horizon_days=90
    )
    avg_bdi = result["metadata"]["avg_bdi_forecast"]
    feasible = _feasible(result)
    assert feasible

    for vessel in feasible:
        vessel_class = vessel["vessel_class"]
        expected_speed_knots = assumptions["class_operating_defaults"][
            vessel_class
        ]["speed_knots"]["value"]
        assert vessel["speed_knots"] == pytest.approx(expected_speed_knots)
        assert vessel["speed_knots"] != pytest.approx(13.0)

        estimate = voyage_model.estimate_direct_voyage(
            ORIGIN,
            DEST,
            vessel_class,
            CARGO_T,
            avg_bdi,
            assumptions,
        )
        assert vessel["sea_days"] == round(estimate["sea_days"], 1)
        assert vessel["voyage_days"] == round(estimate["sea_days"], 1)
        assert vessel["load_days"] == round(estimate["load_days"], 1)
        assert vessel["discharge_days"] == round(
            estimate["discharge_days"], 1
        )
        assert vessel["berth_days"] == round(estimate["port_days"], 1)
        assert vessel["congestion_days"] == round(
            estimate["congestion_days"], 1
        )
        assert vessel["total_voyage_days"] == round(estimate["total_days"], 1)
        assert vessel["total_cost"] == round(estimate["total_cost_usd"], 2)
        assert vessel["daily_charter_rate"] == round(
            estimate["tce_usd_per_day"], 2
        )
        assert vessel["rate_per_tonne"] == round(
            estimate["landed_freight_usd_per_t"], 2
        )


def test_recommend_voyage_rounding_and_infeasible_total_days():
    result = service.recommend_voyage(
        CARGO_T, ORIGIN, DEST, horizon_days=90
    )
    day_fields = (
        "sea_days",
        "voyage_days",
        "load_days",
        "discharge_days",
        "berth_days",
        "congestion_days",
        "total_voyage_days",
    )
    money_fields = ("daily_charter_rate", "total_cost", "rate_per_tonne")

    for vessel in result["vessel_recommendations"]:
        for field in day_fields:
            value = vessel.get(field)
            if value is not None:
                assert value == round(value, 1), (
                    vessel["vessel_class"],
                    field,
                    value,
                )
        for field in money_fields:
            value = vessel.get(field)
            if value is not None:
                assert value == round(value, 2), (
                    vessel["vessel_class"],
                    field,
                    value,
                )
        assert vessel["cost_basis"] == result["metadata"]["cost_basis"]

    infeasible = [
        vessel
        for vessel in result["vessel_recommendations"]
        if not vessel["feasible"]
    ]
    assert infeasible
    for vessel in infeasible:
        expected_total = round(
            vessel["sea_days"]
            + float(vessel.get("berth_days") or 0.0)
            + float(vessel.get("congestion_days") or 0.0),
            1,
        )
        assert vessel["total_voyage_days"] == expected_total

    metadata = result["metadata"]
    assert metadata["scenario_cost_basis"]
    for rate in metadata["rate_lookup"].values():
        assert rate is not None
        assert rate == round(rate, 2)


def test_api_recommend_exposes_unified_costs_and_provenance(api_client):
    response = api_client.get(
        "/api/recommend",
        params={
            "cargo_qty": CARGO_T,
            "origin": ORIGIN,
            "destination": DEST,
            "horizon_days": 90,
        },
    )
    assert response.status_code == 200
    body = response.json()
    feasible = _feasible(body)
    assert len(feasible) >= 2
    for vessel in feasible:
        assert vessel["total_cost"] is not None
        assert vessel["daily_charter_rate"] is not None
        assert vessel["rate_per_tonne"] is not None
    costs = [vessel["total_cost"] for vessel in feasible]
    assert costs == sorted(costs)
    metadata = body["metadata"]
    assert all(
        rate is not None and rate > 0
        for rate in metadata["rate_lookup"].values()
    )
    assert metadata["cost_basis"]
    assert metadata["rate_source"]


def test_direct_recommend_vessel_none_rate_lookup_fallback():
    results = recommend_vessels(CARGO_T, ORIGIN, DEST, rate_lookup=None)
    assert results
    assert any(vessel["feasible"] for vessel in results)


def test_direct_recommend_vessel_custom_rate_lookup_still_works():
    results = recommend_vessel(
        CARGO_T,
        ORIGIN,
        DEST,
        {"panamax": 22000.0, "capesize": 28000.0, "bdi": 18000.0},
    )
    feasible = [vessel for vessel in results if vessel["feasible"]]
    assert feasible
    assert all(
        vessel["daily_charter_rate"] is not None for vessel in feasible
    )
    assert all(vessel["total_cost"] is not None for vessel in feasible)
