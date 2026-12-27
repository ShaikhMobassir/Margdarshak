import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from backend.app import app
from backend.service import optimize_procurement_schedule

ORIGIN = "Newcastle (Australia)"


def _paradip_payload():
    return {
        "origin_ports": [ORIGIN],
        "dest_port": "Paradip",
        "period_demand_t": [70000.0, 70000.0, 70000.0],
        "initial_inventory_t": 10000.0,
        "safety_stock_t": 5000.0,
        "max_inventory_t": 200000.0,
    }


def _haldia_payload():
    return {
        "origin_ports": [ORIGIN],
        "dest_port": "Haldia",
        "period_demand_t": [40000.0, 40000.0, 40000.0],
        "initial_inventory_t": 10000.0,
        "safety_stock_t": 5000.0,
        "max_inventory_t": 150000.0,
    }


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_service_deduplicates_origins_and_attaches_forecast_periods():
    result = optimize_procurement_schedule(
        origin_ports=[ORIGIN, ORIGIN],
        dest_port="Paradip",
        period_demand_t=[70000.0, 70000.0, 70000.0],
        initial_inventory_t=10000.0,
        safety_stock_t=5000.0,
        max_inventory_t=200000.0,
    )

    assert result["inputs"]["origin_ports"] == [ORIGIN]
    assert result["cost_basis"] == "scenario_assumptions_unverified"

    forecast_periods = result["forecast_periods"]
    assert len(forecast_periods["p10"]) == 3
    assert len(forecast_periods["p50"]) == 3
    assert len(forecast_periods["p90"]) == 3
    assert len(forecast_periods["period_date_ranges"]) == 3
    for period in range(3):
        assert (
            forecast_periods["p10"][period]
            <= forecast_periods["p50"][period]
            <= forecast_periods["p90"][period]
        )

    json.dumps(result)


def test_api_optimize_paradip_success(client):
    response = client.post("/api/optimize", json=_paradip_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["cost_basis"] == "scenario_assumptions_unverified"
    assert body["optimizer"]["status"] == "OPTIMAL"
    assert body["baseline"]["status"] == "OPTIMAL"
    assert body["comparison"]["expected_cost_savings_usd"] >= 0.0
    assert body["optimizer"]["schedule"]
    assert len(body["optimizer"]["inventory_trajectory"]) == 3

    first_row = body["optimizer"]["schedule"][0]
    for key in (
        "period",
        "origin",
        "dest",
        "vessel_class",
        "count",
        "cargo_t",
        "line_cost_usd",
    ):
        assert key in first_row


def test_api_optimize_haldia_feasibility_unlocked(client):
    response = client.post("/api/optimize", json=_haldia_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["optimizer"]["status"] == "OPTIMAL"
    assert body["baseline"]["status"] == "INFEASIBLE"
    comparison = body["comparison"]
    assert comparison["feasibility_unlocked"] is True
    assert comparison["expected_cost_savings_usd"] is None
    assert comparison["expected_cost_savings_pct"] is None
    assert comparison["p90_cost_savings_usd"] is None
    assert comparison["p90_cost_savings_pct"] is None
    assert comparison["demurrage_delta_usd"] is None


def test_api_optimize_haldia_without_lightening_infeasible(client):
    payload = _haldia_payload()
    payload["allow_lightening"] = False
    # Direct Handysize calls alone cannot cover 70,000t per period.
    payload["period_demand_t"] = [70000.0, 70000.0, 70000.0]
    response = client.post("/api/optimize", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["optimizer"]["status"] == "INFEASIBLE"
    assert body["comparison"]["feasibility_unlocked"] is False
    assert set(body["comparison"]) == {
        "optimizer_status",
        "baseline_status",
        "feasibility_unlocked",
        "expected_cost_savings_usd",
        "expected_cost_savings_pct",
        "p90_cost_savings_usd",
        "p90_cost_savings_pct",
        "demurrage_delta_usd",
    }
    assert body["comparison"]["expected_cost_savings_usd"] is None
    assert body["comparison"]["expected_cost_savings_pct"] is None
    assert body["comparison"]["p90_cost_savings_usd"] is None
    assert body["comparison"]["p90_cost_savings_pct"] is None
    assert body["comparison"]["demurrage_delta_usd"] is None


def test_api_optimize_infeasible_demand_returns_clean_result(client):
    payload = _paradip_payload()
    payload["period_demand_t"] = [1000000.0, 1000000.0, 1000000.0]
    payload["initial_inventory_t"] = 0.0
    payload["safety_stock_t"] = 0.0
    payload["max_inventory_t"] = 500000.0
    response = client.post("/api/optimize", json=payload)

    assert response.status_code == 200
    body = response.json()
    optimizer = body["optimizer"]
    assert optimizer["status"] == "INFEASIBLE"
    assert optimizer["expected_cost_usd"] is None
    assert optimizer["objective_usd"] is None
    assert optimizer["holding_cost_usd"] is None
    assert optimizer["expected_freight_cost_usd"] is None
    assert optimizer["expected_demurrage_cost_usd"] is None
    assert optimizer["schedule"] == []
    assert optimizer["inventory_trajectory"] == []


@pytest.mark.parametrize(
    "mutator",
    [
        lambda payload: payload.update(dest_port="Atlantis"),
        lambda payload: payload.update(origin_ports=["Atlantis"]),
        lambda payload: payload.update(safety_stock_t=300000.0),
        lambda payload: payload.update(risk_aversion_p90=1.01),
        lambda payload: payload.update(period_demand_t=[]),
    ],
)
def test_api_optimize_validation_errors(client, mutator):
    payload = _paradip_payload()
    mutator(payload)
    response = client.post("/api/optimize", json=payload)

    assert response.status_code in (400, 422)
    assert response.json()["detail"]


def test_api_optimize_rejects_non_finite_values(client):
    payload = _paradip_payload()
    payload["risk_aversion_p90"] = float("nan")
    response = client.post(
        "/api/optimize",
        content=json.dumps(payload, allow_nan=True),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]

    payload = _paradip_payload()
    payload["period_demand_t"] = [float("inf"), 1.0, 1.0]
    response = client.post(
        "/api/optimize",
        content=json.dumps(payload, allow_nan=True),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]


def test_api_optimize_forbids_extra_fields(client):
    payload = _paradip_payload()
    payload["unexpected_field"] = True
    response = client.post("/api/optimize", json=payload)

    assert response.status_code == 422
    assert response.json()["detail"]


def test_existing_routes_still_work(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"

    ports = client.get("/api/ports")
    assert ports.status_code == 200
    assert "Paradip" in ports.json()
