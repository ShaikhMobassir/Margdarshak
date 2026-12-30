"""Lead-time enforcement coverage for the service layer and /api/optimize."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend import service
from backend.app import app


ORIGIN = "Newcastle (Australia)"

BASE_SERVICE_KWARGS = {
    "origin_ports": [ORIGIN],
    "dest_port": "Paradip",
    "period_demand_t": [70000.0, 70000.0, 70000.0],
    "initial_inventory_t": 10000.0,
    "safety_stock_t": 5000.0,
    "max_inventory_t": 200000.0,
    "time_limit_seconds": 10.0,
}

BASE_API_PAYLOAD = {
    "origin_ports": [ORIGIN],
    "dest_port": "Paradip",
    "period_demand_t": [70000.0, 70000.0, 70000.0],
    "initial_inventory_t": 10000.0,
    "safety_stock_t": 5000.0,
    "max_inventory_t": 200000.0,
    "time_limit_seconds": 10.0,
}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_service_lead_time_without_in_transit_is_infeasible():
    result = service.optimize_procurement_schedule(
        **BASE_SERVICE_KWARGS,
        enforce_lead_time=True,
    )

    assert result["optimizer"]["status"] == "INFEASIBLE"
    assert result["inputs"]["enforce_lead_time"] is True
    assert result["inputs"]["in_transit_arrivals_t"] == [0.0, 0.0, 0.0]


def test_service_lead_time_with_in_transit_optimal():
    result = service.optimize_procurement_schedule(
        **BASE_SERVICE_KWARGS,
        enforce_lead_time=True,
        in_transit_arrivals_t=[70000.0, 0.0, 0.0],
    )

    assert result["optimizer"]["status"] == "OPTIMAL"
    assert result["inputs"]["enforce_lead_time"] is True
    assert result["inputs"]["in_transit_arrivals_t"] == [70000.0, 0.0, 0.0]
    schedule = result["optimizer"]["schedule"]
    assert schedule
    for row in schedule:
        assert row["lead_periods"] >= 1
        assert row["arrival_period"] == (
            row["charter_period"] + row["lead_periods"]
        )


def test_api_optimize_lead_time_with_in_transit_optimal(client):
    response = client.post(
        "/api/optimize",
        json={
            **BASE_API_PAYLOAD,
            "enforce_lead_time": True,
            "in_transit_arrivals_t": [70000.0, 0.0, 0.0],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["optimizer"]["status"] == "OPTIMAL"
    assert body["inputs"]["enforce_lead_time"] is True
    assert body["inputs"]["in_transit_arrivals_t"] == [70000.0, 0.0, 0.0]


@pytest.mark.parametrize(
    "in_transit_arrivals_t",
    [
        [70000.0, 0.0],
        [-1.0, 0.0, 0.0],
    ],
)
def test_api_optimize_rejects_invalid_in_transit_arrivals(
    client, in_transit_arrivals_t
):
    response = client.post(
        "/api/optimize",
        json={
            **BASE_API_PAYLOAD,
            "enforce_lead_time": True,
            "in_transit_arrivals_t": in_transit_arrivals_t,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"]


def test_api_optimize_rejects_nonfinite_in_transit_arrivals(client):
    response = client.post(
        "/api/optimize",
        content=(
            '{"origin_ports": ["Newcastle (Australia)"], '
            '"dest_port": "Paradip", '
            '"period_demand_t": [70000.0, 70000.0, 70000.0], '
            '"initial_inventory_t": 10000.0, '
            '"safety_stock_t": 5000.0, '
            '"max_inventory_t": 200000.0, '
            '"enforce_lead_time": true, '
            '"in_transit_arrivals_t": [Infinity, 0.0, 0.0]}'
        ),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422


def test_api_optimize_default_preserves_backward_compatibility(client):
    response = client.post("/api/optimize", json=BASE_API_PAYLOAD)

    assert response.status_code == 200
    body = response.json()
    assert body["optimizer"]["status"] == "OPTIMAL"
    assert body["inputs"]["enforce_lead_time"] is False
    assert body["inputs"]["in_transit_arrivals_t"] == [0.0, 0.0, 0.0]
