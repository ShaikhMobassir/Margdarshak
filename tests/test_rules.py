import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.rules.idle_time import check_idle_time_risk


VESSEL_SPEC = {"dwt_max": 100_000}


def _forecast(values):
    return [
        {
            "ds": f"2026-09-{index + 1:02d}",
            "yhat": value,
            "yhat_lower": value,
            "yhat_upper": value,
        }
        for index, value in enumerate(values)
    ]


def _market_message(values, market_type):
    flags = check_idle_time_risk(
        VESSEL_SPEC, 100_000, _forecast(values)
    )
    return next(
        flag["message"] for flag in flags if flag["type"] == market_type
    ).upper()


def test_falling_forecast_favors_spot_fixtures():
    message = _market_message([2000, 2000, 1000, 1000], "declining_market")

    assert "SPOT" in message
    assert not re.search(r"\bCOA\b", message)


def test_rising_forecast_favors_long_term_contracts():
    message = _market_message([1000, 1000, 2000, 2000], "rising_market")

    assert "COA" in message
    assert not re.search(r"\bSPOT\b", message)


def test_flat_forecast_has_no_market_contract_advice():
    flags = check_idle_time_risk(
        VESSEL_SPEC, 100_000, _forecast([2000, 2000, 2000, 2000])
    )

    assert not {
        "declining_market", "rising_market"
    }.intersection(flag["type"] for flag in flags)
