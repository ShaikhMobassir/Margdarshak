"""Regression tests for BDI forecast dates, units, and evaluation metadata."""

import json
import math
from pathlib import Path
import sys

import pandas as pd
import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.forecasting.forecast import get_forecast


DATA_PATH = PROJECT_ROOT / "data" / "processed" / "bdi_clean.csv"
METADATA_PATH = PROJECT_ROOT / "artifacts" / "model_bdi.meta.json"
FORECAST_HORIZONS = (30, 90)


@pytest.fixture(scope="module")
def bdi_forecasts():
    return {
        horizon_days: get_forecast("bdi", horizon_days=horizon_days)
        for horizon_days in FORECAST_HORIZONS
    }


@pytest.mark.parametrize("horizon_days", FORECAST_HORIZONS)
def test_forecast_contains_only_business_days_after_data_end(
    bdi_forecasts, horizon_days
):
    forecast = bdi_forecasts[horizon_days]
    assert len(forecast) == horizon_days

    source_dates = pd.to_datetime(pd.read_csv(DATA_PATH)["date"])
    data_end = source_dates.max()
    assert data_end == pd.Timestamp("2026-09-01")

    dates = [pd.Timestamp(row["ds"]) for row in forecast]
    assert min(dates) > data_end
    assert dates[0] == pd.Timestamp("2026-09-02")
    assert sum(date.weekday() >= 5 for date in dates) == 0
    assert dates == sorted(set(dates))


@pytest.mark.parametrize("horizon_days", FORECAST_HORIZONS)
def test_forecast_values_are_finite_ordered_bdi_index_points(
    bdi_forecasts, horizon_days
):
    for row in bdi_forecasts[horizon_days]:
        assert set(row) == {"ds", "yhat", "yhat_lower", "yhat_upper"}
        values = [row["yhat"], row["yhat_lower"], row["yhat_upper"]]
        assert all(isinstance(value, (int, float)) for value in values)
        assert all(math.isfinite(value) for value in values)
        assert 0 <= row["yhat_lower"] <= row["yhat"] <= row["yhat_upper"]


def test_metadata_has_arima_production_engine_and_full_series_fit():
    metadata = json.loads(METADATA_PATH.read_text())
    source_dates = pd.to_datetime(pd.read_csv(DATA_PATH)["date"])
    data_start = source_dates.min()
    data_end = source_dates.max()

    assert metadata["engine"] == "arima"
    assert metadata["interval_width"] == 0.80
    assert metadata["benchmark_reference"] == "docs/STAGE2_BENCHMARK.md"

    selected_order = metadata["selected_order"]
    assert isinstance(selected_order, list)
    assert len(selected_order) == 3
    assert all(isinstance(value, int) for value in selected_order)
    assert selected_order[0] in (0, 1, 2)
    assert selected_order[1] == 1
    assert selected_order[2] in (0, 1, 2)

    train_start = pd.Timestamp(metadata["train_start"])
    train_end = pd.Timestamp(metadata["train_end"])
    final_fit_start = pd.Timestamp(metadata["final_fit_start"])
    final_fit_end = pd.Timestamp(metadata["final_fit_end"])
    assert pd.Timestamp(metadata["training_window_start"]) == data_start
    assert pd.Timestamp(metadata["data_end"]) == data_end
    assert train_start == data_start
    assert train_start <= train_end < final_fit_end
    assert final_fit_start == data_start
    assert final_fit_end == data_end
    assert metadata["row_count"] > 0

    evaluation = metadata["evaluation"]
    assert evaluation["method"] == "fixed_origin_holdout"
    assert 30 <= evaluation["holdout_trading_days"] <= 60
    assert metadata["row_count"] == (
        evaluation["train_row_count"] + evaluation["test_row_count"]
    )
    assert evaluation["test_row_count"] == evaluation["holdout_trading_days"]

    evaluation_train_start = pd.Timestamp(evaluation["train_start"])
    evaluation_train_end = pd.Timestamp(evaluation["train_end"])
    test_start = pd.Timestamp(evaluation["test_start"])
    test_end = pd.Timestamp(evaluation["test_end"])
    assert evaluation_train_start == train_start
    assert evaluation_train_end == train_end
    assert evaluation_train_start <= evaluation_train_end < test_start <= test_end == data_end

    metric_names = ("mae_index_points", "rmse_index_points", "mape_pct")
    for result in (evaluation["model"], evaluation["naive_last_value_baseline"]):
        for name in metric_names:
            assert isinstance(result[name], (int, float))
            assert math.isfinite(result[name])
            assert result[name] >= 0

    baseline_value = evaluation["naive_last_value_baseline"]["last_value_index_points"]
    assert isinstance(baseline_value, (int, float))
    assert math.isfinite(baseline_value)
    assert baseline_value >= 0
