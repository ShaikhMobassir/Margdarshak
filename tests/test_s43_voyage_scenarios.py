"""Unit coverage for S4.3 direct voyage scenario estimates."""

import math
from pathlib import Path
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend import service
from backend.optimizer import voyage_model


ORIGIN = "Newcastle (Australia)"
DEST = "Paradip"
CARGO_T = 50000.0
AVG_BDI = 1500.0
COST_FIELDS = voyage_model.DIRECT_COST_FIELDS


def _feasible_scenarios(result):
    return [
        scenario
        for scenario in result["scenarios"].values()
        if scenario["feasible"]
    ]


def test_default_scenario_assumptions_populate_feasible_costs():
    result = service.estimate_direct_voyage_scenarios(
        CARGO_T, ORIGIN, DEST, AVG_BDI
    )

    assert result["cost_basis"] == "scenario_assumptions_unverified"
    assert result["cost_basis_label"] == "Scenario Est. (Unverified)"
    assert result["custom_tce_usd_per_day"] is None
    assert set(result["scenarios"]) == {
        "Handysize",
        "Supramax",
        "Panamax",
        "Capesize",
    }

    feasible = _feasible_scenarios(result)
    assert feasible, "Expected at least one feasible class on Newcastle -> Paradip"

    for scenario in feasible:
        assert scenario["cost_basis"] == "scenario_assumptions_unverified"
        assert scenario["tce_usd_per_day"] > 0
        assert scenario["total_cost_usd"] > 0
        assert scenario["landed_freight_usd_per_t"] == pytest.approx(
            scenario["total_cost_usd"] / CARGO_T
        )
        assert scenario["total_cost_usd"] == pytest.approx(
            scenario["charter_hire_usd"]
            + scenario["bunker_cost_usd"]
            + scenario["port_cost_usd"]
            + scenario["demurrage_cost_usd"]
        )


def test_custom_tce_quote_override_recomputes_charter_and_total():
    custom_tce_usd_per_day = 25000.0
    result = service.estimate_direct_voyage_scenarios(
        CARGO_T,
        ORIGIN,
        DEST,
        AVG_BDI,
        custom_tce_usd_per_day=custom_tce_usd_per_day,
    )

    assert (
        result["cost_basis"]
        == "user_tce_quote_with_scenario_voyage_assumptions"
    )
    assert result["cost_basis_label"] == "User TCE + Scenario Ops"
    assert result["custom_tce_usd_per_day"] == custom_tce_usd_per_day

    feasible = _feasible_scenarios(result)
    assert feasible
    for scenario in feasible:
        assert (
            scenario["cost_basis"]
            == "user_tce_quote_with_scenario_voyage_assumptions"
        )
        assert scenario["tce_usd_per_day"] == pytest.approx(
            custom_tce_usd_per_day
        )
        expected_charter = custom_tce_usd_per_day * (
            scenario["sea_days"] + scenario["port_days"]
        )
        expected_total = (
            expected_charter
            + scenario["bunker_cost_usd"]
            + scenario["port_cost_usd"]
            + scenario["demurrage_cost_usd"]
        )
        assert scenario["charter_hire_usd"] == pytest.approx(expected_charter)
        assert scenario["total_cost_usd"] == pytest.approx(expected_total)
        assert scenario["landed_freight_usd_per_t"] == pytest.approx(
            expected_total / CARGO_T
        )


@pytest.mark.parametrize(
    "invalid_tce",
    [0.0, -1.0, float("nan"), float("inf"), True, "25000"],
)
def test_custom_tce_quote_validation_rejects_invalid_values(invalid_tce):
    with pytest.raises(ValueError):
        service.estimate_direct_voyage_scenarios(
            CARGO_T,
            ORIGIN,
            DEST,
            AVG_BDI,
            custom_tce_usd_per_day=invalid_tce,
        )


def test_infeasible_scenarios_keep_none_costs_without_raising():
    result = service.estimate_direct_voyage_scenarios(
        150000.0,
        ORIGIN,
        "Haldia",
        AVG_BDI,
    )

    assert result["cost_basis"] == "scenario_assumptions_unverified"
    assert result["scenarios"]
    for scenario in result["scenarios"].values():
        assert scenario["feasible"] is False
        for field in COST_FIELDS:
            assert scenario[field] is None

    quoted = service.estimate_direct_voyage_scenarios(
        150000.0,
        ORIGIN,
        "Haldia",
        AVG_BDI,
        custom_tce_usd_per_day=25000.0,
    )
    assert (
        quoted["cost_basis"]
        == "user_tce_quote_with_scenario_voyage_assumptions"
    )
    for scenario in quoted["scenarios"].values():
        assert scenario["feasible"] is False
        for field in COST_FIELDS:
            assert scenario[field] is None
