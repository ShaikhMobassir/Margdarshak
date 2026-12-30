"""Tests for PR1 realized market volatility verdict logic."""

import sys
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.forecasting import forecast as forecast_module
from backend.rules.risk_flags import compute_risk_flags


BDI_CSV = PROJECT_ROOT / "data" / "processed" / "bdi_clean.csv"


def _wide_forecast(horizon_days=90):
    dates = pd.bdate_range("2026-09-02", periods=horizon_days)
    return [
        {
            "ds": day.strftime("%Y-%m-%d"),
            "yhat": 2000.0,
            "yhat_lower": 1600.0,
            "yhat_upper": 2400.0,
        }
        for day in dates
    ]


def _synthetic_bdi(target_daily_std_pct, observations=95):
    """Build positive prices whose trailing daily returns have ~target std."""
    step = target_daily_std_pct / 100.0
    prices = [1000.0]
    for index in range(observations - 1):
        return_decimal = step if index % 2 == 0 else -step
        prices.append(prices[-1] * (1.0 + return_decimal))
    return prices


def _historical_bdi_until(cutoff):
    frame = pd.read_csv(BDI_CSV, parse_dates=["date"])
    frame = frame.sort_values("date")
    return frame.loc[frame["date"] <= pd.Timestamp(cutoff), "bdi"].tolist()


@pytest.mark.parametrize(
    "target_daily_std_pct, expected_verdict",
    [
        (1.0, "Low"),
        (2.6, "Moderate"),
        (4.2, "High"),
        (6.0, "Severe"),
    ],
)
def test_realized_volatility_maps_synthetic_regimes_despite_wide_band(
    target_daily_std_pct, expected_verdict
):
    forecast = _wide_forecast(90)
    history = _synthetic_bdi(target_daily_std_pct)

    result = compute_risk_flags(forecast, historical_bdi=history)

    assert result["overall_verdict"] == expected_verdict
    assert result["volatility_basis"] == "realized_30d_bdi_returns"
    assert result["realized_volatility_30d_pct"] == pytest.approx(
        target_daily_std_pct, rel=0.05
    )
    assert result["realized_annualized_volatility_pct"] == pytest.approx(
        result["realized_volatility_30d_pct"] * (252 ** 0.5), rel=0.01
    )


def test_real_bdi_verdict_is_horizon_invariant_at_latest_cutoff():
    history = _historical_bdi_until("2026-09-01")

    for horizon in (7, 30, 90):
        forecast = forecast_module.get_forecast("bdi", horizon)
        result = compute_risk_flags(forecast, historical_bdi=history)

        assert result["overall_verdict"] == "Moderate"
        assert result["volatility_basis"] == "realized_30d_bdi_returns"
        assert result["realized_volatility_30d_pct"] == pytest.approx(
            2.06, abs=0.02
        )


def test_real_bdi_verdict_varies_across_historical_cutoffs():
    forecast = _wide_forecast(30)

    severe_history = _historical_bdi_until("2020-06-26")
    moderate_history = _historical_bdi_until("2026-09-01")

    severe_result = compute_risk_flags(
        forecast, historical_bdi=severe_history
    )
    moderate_result = compute_risk_flags(
        forecast, historical_bdi=moderate_history
    )

    assert severe_result["overall_verdict"] == "Severe"
    assert moderate_result["overall_verdict"] == "Moderate"


def test_compute_risk_flags_without_history_falls_back_to_forecast_band():
    result = compute_risk_flags(_wide_forecast(30))

    assert result["volatility_basis"] == "forecast_interval_spread"
    assert result["realized_volatility_30d_pct"] is None
    assert result["realized_annualized_volatility_pct"] is None
    for key in (
        "pct_days_flagged",
        "peak_volatility",
        "first_moderate_date",
        "volatility_trend",
        "volatility_trend_slope",
        "daily_volatility",
        "daily_flags",
    ):
        assert key in result
