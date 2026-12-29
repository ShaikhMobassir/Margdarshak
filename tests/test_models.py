import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.forecasting.benchmark import (
    NaivePersistenceModel,
    evaluate_models,
    run_benchmark,
)
from backend.forecasting.models import (
    ARIMAModelAdapter,
    ETSModelAdapter,
    ProphetModelAdapter,
    _prediction_frame,
)

PREDICTION_COLUMNS = ["ds", "yhat", "yhat_lower", "yhat_upper"]
ADAPTERS = [ETSModelAdapter, ARIMAModelAdapter, ProphetModelAdapter]
FITTING_ADAPTERS = [
    ETSModelAdapter,
    ARIMAModelAdapter,
    pytest.param(
        ProphetModelAdapter,
        marks=pytest.mark.skipif(
            importlib.util.find_spec("prophet") is None,
            reason="Optional dependency prophet not installed",
        ),
    ),
]


def _synthetic_train(periods=260):
    rng = np.random.default_rng(42)
    steps = np.arange(periods, dtype=float)
    values = (
        1000.0
        + 1.5 * steps
        + 25.0 * np.sin(2.0 * np.pi * steps / 252.0)
        + 5.0 * np.cos(2.0 * np.pi * steps / 21.0)
        + rng.normal(0.0, 3.0, periods)
    )
    return pd.DataFrame(
        {
            "ds": pd.bdate_range("2020-01-01", periods=periods),
            "y": values,
        }
    )


@pytest.mark.parametrize("adapter_cls", FITTING_ADAPTERS)
def test_adapter_fit_predict_contract(adapter_cls):
    train_df = _synthetic_train()
    original = train_df.copy(deep=True)
    model = adapter_cls()

    fitted = model.fit(train_df)
    assert fitted is model
    pd.testing.assert_frame_equal(train_df, original)

    prediction = model.predict(12)

    assert prediction.columns.tolist() == PREDICTION_COLUMNS
    assert len(prediction) == 12
    dates = pd.to_datetime(prediction["ds"])
    assert dates.is_monotonic_increasing
    assert dates.is_unique
    assert (dates.dt.dayofweek < 5).all()
    assert dates.iloc[0] > original["ds"].iloc[-1]

    yhat = prediction["yhat"].to_numpy(dtype=float)
    lower = prediction["yhat_lower"].to_numpy(dtype=float)
    upper = prediction["yhat_upper"].to_numpy(dtype=float)
    assert np.all(np.isfinite(yhat))
    assert np.all(np.isfinite(lower))
    assert np.all(np.isfinite(upper))
    assert np.all(yhat >= 0.0)
    assert np.all(lower <= yhat)
    assert np.all(yhat <= upper)
    assert np.all(upper > lower)


@pytest.mark.parametrize("adapter_cls", ADAPTERS)
def test_adapter_predict_before_fit_raises(adapter_cls):
    with pytest.raises(RuntimeError):
        adapter_cls().predict(5)


@pytest.mark.parametrize("adapter_cls", FITTING_ADAPTERS)
def test_adapter_integrates_with_evaluate_models(adapter_cls):
    df = _synthetic_train(periods=260)

    result = evaluate_models(
        df,
        adapter_cls,
        horizons=(5, 10),
        n_splits=1,
        step=60,
        min_train_rows=100,
    )

    assert len(result["per_split"]) == 2
    assert result["aggregated"]["horizon"].tolist() == [5, 10]
    assert result["aggregated"]["n_splits"].tolist() == [1, 1]
    for metric in ("mae", "rmse", "mase", "interval_mean_width"):
        values = result["aggregated"][metric].to_numpy(dtype=float)
        assert np.all(np.isfinite(values))


def test_prediction_frame_validates_without_clipping():
    dates = pd.bdate_range("2024-01-01", periods=2)

    with pytest.raises(ValueError, match="non-negative"):
        _prediction_frame(dates, [-1.0, 5.0], [-2.0, 4.0], [0.0, 6.0])
    with pytest.raises(ValueError, match="finite"):
        _prediction_frame(dates, [1.0, np.nan], [0.0, 0.0], [2.0, 2.0])
    with pytest.raises(ValueError, match="yhat_lower <= yhat <= yhat_upper"):
        _prediction_frame(dates, [5.0, 5.0], [6.0, 4.0], [7.0, 6.0])
    with pytest.raises(ValueError, match="lower bounds"):
        _prediction_frame(dates, [5.0, 5.0], [7.0, 4.0], [6.0, 6.0])


def test_arima_raises_when_no_order_converges(monkeypatch):
    import backend.forecasting.models as models_module

    class FailingARIMA:
        def __init__(self, *args, **kwargs):
            pass

        def fit(self, *args, **kwargs):
            raise ValueError("forced failure")

    monkeypatch.setattr(models_module, "ARIMA", FailingARIMA)

    with pytest.raises(RuntimeError, match="ARIMA"):
        ARIMAModelAdapter().fit(_synthetic_train(periods=60))


def test_run_benchmark_returns_named_results_and_runtime():
    df = _synthetic_train(periods=260)

    results = run_benchmark(
        df,
        {"naive": NaivePersistenceModel},
        horizons=(5, 10),
        n_splits=1,
        step=60,
        min_train_rows=100,
    )

    assert set(results) == {"naive"}
    assert results["naive"]["runtime_seconds"] >= 0.0
    assert len(results["naive"]["per_split"]) == 2
    assert results["naive"]["aggregated"]["horizon"].tolist() == [5, 10]
