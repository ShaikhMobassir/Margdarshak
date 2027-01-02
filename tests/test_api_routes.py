"""API route coverage and fresh-clone forecasting fallback tests."""

import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import backend.forecasting.forecast as forecast
import backend.forecasting.train_model as train_model
from backend.app import app
from backend import service


ORIGIN = "Newcastle (Australia)"
REAL_MODEL_DIR = PROJECT_ROOT / "artifacts"
REAL_MODEL_PATH = REAL_MODEL_DIR / "model_bdi.pkl"
REAL_META_PATH = REAL_MODEL_DIR / "model_bdi.meta.json"


def _fake_fx_risk():
    return {"status": "data_unavailable", "note": "test fixture"}


def _fake_composite_risk(market_risk, seasonal_risk, fx_risk, idle_risk):
    return {
        "composite_score": 0.0,
        "composite_tier": "Low Risk",
        "headline_verdict": "Low Risk",
        "nominal_weights": {
            "market": 0.40,
            "seasonal": 0.30,
            "fx": 0.20,
            "idle": 0.10,
        },
        "effective_weights": {
            "market": 0.50,
            "seasonal": 0.375,
            "idle": 0.125,
        },
        "weight_reallocated": True,
        "disclosure": "test fixture composite risk",
        "criteria": {
            "market": market_risk,
            "seasonal": seasonal_risk,
            "fx": fx_risk,
            "idle": idle_risk,
        },
        "recommendation": "test fixture recommendation",
    }


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    temp_dir = tmp_path_factory.mktemp("api_model_artifacts")
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(forecast, "MODEL_DIR", str(temp_dir))
    if REAL_MODEL_PATH.exists():
        shutil.copy2(REAL_MODEL_PATH, temp_dir / REAL_MODEL_PATH.name)
        if REAL_META_PATH.exists():
            shutil.copy2(REAL_META_PATH, temp_dir / REAL_META_PATH.name)
    else:
        forecast.ensure_model_artifact()
    monkeypatch.setattr(
        service, "compute_fx_risk", _fake_fx_risk, raising=False
    )
    monkeypatch.setattr(
        service, "compute_composite_risk", _fake_composite_risk, raising=False
    )
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        monkeypatch.undo()


def test_health_route(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_ports_route(client):
    response = client.get("/api/ports")
    assert response.status_code == 200
    ports = response.json()
    assert isinstance(ports, dict)
    for name in (
        "Paradip",
        "Visakhapatnam",
        "Gangavaram",
        "Dhamra",
        "Gopalpur",
        "Haldia",
    ):
        assert name in ports


def test_origin_ports_route(client):
    response = client.get("/api/origin-ports")
    assert response.status_code == 200
    origins = response.json()
    assert isinstance(origins, dict)
    assert ORIGIN in origins
    assert "Paradip" not in origins


def test_routes_route(client):
    response = client.get("/api/routes")
    assert response.status_code == 200
    assert isinstance(response.json(), dict)


@pytest.mark.parametrize("destination", ["Paradip", "Visakhapatnam"])
def test_recommend_deep_water_feasible(client, destination):
    response = client.get(
        "/api/recommend",
        params={
            "cargo_qty": 50000,
            "origin": ORIGIN,
            "destination": destination,
            "horizon_days": 90,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["forecast"]) == 90
    assert body["vessel_recommendations"]
    assert any(v["feasible"] for v in body["vessel_recommendations"])
    assert "risk_analysis" in body
    assert "risk_flags" in body
    assert "idle_time_flags" in body
    assert "market_timing" in body
    metadata = body["metadata"]
    assert metadata["forecast_engine"].upper() == "ARIMA"
    assert isinstance(metadata["rate_lookup"], dict)
    assert metadata["rate_lookup"]
    assert all(
        isinstance(rate, (int, float)) and rate > 0
        for rate in metadata["rate_lookup"].values()
    )


def test_recommend_haldia_infeasible_single_vessel_returns_200(client):
    response = client.get(
        "/api/recommend",
        params={
            "cargo_qty": 150000,
            "origin": ORIGIN,
            "destination": "Haldia",
            "horizon_days": 90,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["forecast"]) == 90
    assert body["vessel_recommendations"]
    assert all(not v["feasible"] for v in body["vessel_recommendations"])
    assert body["idle_time_flags"] == []
    rate_lookup = body["metadata"]["rate_lookup"]
    assert set(rate_lookup) == {
        "bdi",
        "capesize",
        "panamax",
        "supramax",
        "handysize",
    }
    assert all(
        isinstance(rate, (int, float)) and rate > 0
        for rate in rate_lookup.values()
    )


@pytest.mark.parametrize(
    "params, expected_status",
    [
        (
            {
                "cargo_qty": 50000,
                "origin": "Atlantis",
                "destination": "Paradip",
            },
            400,
        ),
        (
            {
                "cargo_qty": 50000,
                "origin": ORIGIN,
                "destination": "Atlantis",
            },
            400,
        ),
        (
            {
                "cargo_qty": 50000,
                "origin": "Paradip",
                "destination": "Visakhapatnam",
            },
            400,
        ),
        (
            {
                "cargo_qty": 0,
                "origin": ORIGIN,
                "destination": "Paradip",
            },
            422,
        ),
        (
            {
                "cargo_qty": -1,
                "origin": ORIGIN,
                "destination": "Paradip",
            },
            422,
        ),
        (
            {
                "cargo_qty": "not-a-number",
                "origin": ORIGIN,
                "destination": "Paradip",
            },
            422,
        ),
        (
            {
                "cargo_qty": "inf",
                "origin": ORIGIN,
                "destination": "Paradip",
            },
            422,
        ),
        (
            {
                "cargo_qty": 50000,
                "origin": ORIGIN,
                "destination": "Paradip",
                "horizon_days": 6,
            },
            422,
        ),
        (
            {
                "cargo_qty": 50000,
                "origin": ORIGIN,
                "destination": "Paradip",
                "horizon_days": 366,
            },
            422,
        ),
    ],
)
def test_recommend_validation_errors(client, params, expected_status):
    response = client.get("/api/recommend", params=params)
    assert response.status_code == expected_status
    assert response.json()["detail"]


def test_optimize_route_smoke_parity_with_service(client):
    payload = {
        "origin_ports": [ORIGIN],
        "dest_port": "Paradip",
        "period_demand_t": [70000.0],
        "initial_inventory_t": 0.0,
        "safety_stock_t": 0.0,
        "max_inventory_t": 200000.0,
        "allow_lightening": False,
        "time_limit_seconds": 5.0,
    }
    response = client.post("/api/optimize", json=payload)
    assert response.status_code == 200
    body = response.json()
    direct = service.optimize_procurement_schedule(**payload)

    assert body["cost_basis"] == direct["cost_basis"]
    assert body["inputs"] == direct["inputs"]
    assert body["forecast_periods"] == direct["forecast_periods"]
    assert body["optimizer"]["status"] == direct["optimizer"]["status"]
    assert body["baseline"]["status"] == direct["baseline"]["status"]
    assert body["comparison"] == direct["comparison"]


def test_missing_artifact_auto_trains_in_isolated_temp_dir(tmp_path, monkeypatch):
    real_model_before = (
        REAL_MODEL_PATH.read_bytes() if REAL_MODEL_PATH.exists() else None
    )
    artifact_dir = tmp_path / "artifacts"
    monkeypatch.setattr(forecast, "MODEL_DIR", str(artifact_dir))
    monkeypatch.setattr(
        forecast, "DATA_PATH", str(PROJECT_ROOT / "data/processed/bdi_clean.csv")
    )

    assert not (artifact_dir / "model_bdi.pkl").exists()
    rows = forecast.get_forecast("bdi", 7)
    assert len(rows) == 7
    assert (artifact_dir / "model_bdi.pkl").exists()
    assert (artifact_dir / "model_bdi.meta.json").exists()
    assert sorted(path.name for path in artifact_dir.iterdir()) == [
        "model_bdi.meta.json",
        "model_bdi.pkl",
    ]

    real_model_after = (
        REAL_MODEL_PATH.read_bytes() if REAL_MODEL_PATH.exists() else None
    )
    assert real_model_after == real_model_before

    def fail_if_retrained(*args, **kwargs):
        raise AssertionError("cached artifact should not retrain")

    monkeypatch.setattr(train_model, "train", fail_if_retrained)
    assert forecast.get_forecast("bdi", 7) == rows


def test_missing_artifact_and_missing_csv_raises_file_not_found(
    tmp_path, monkeypatch
):
    artifact_dir = tmp_path / "artifacts"
    missing_csv = tmp_path / "missing_bdi_clean.csv"
    monkeypatch.setattr(forecast, "MODEL_DIR", str(artifact_dir))
    monkeypatch.setattr(forecast, "DATA_PATH", str(missing_csv))

    with pytest.raises(FileNotFoundError):
        forecast.get_forecast("bdi", 7)
    assert not (artifact_dir / "model_bdi.pkl").exists()
