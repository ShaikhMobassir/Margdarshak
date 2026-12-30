"""Tests for voyage transit lead-time modeling in the procurement MILPs."""

import math
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.optimizer import (
    compare_optimizer_vs_baseline,
    solve_procurement_milp,
    solve_stochastic_procurement_milp,
)
from backend.optimizer.milp_solver import (
    evaluate_option_voyage,
    generate_shipment_options,
)
from backend.optimizer.voyage_model import (
    estimate_direct_voyage,
    estimate_two_port_lightening_voyage,
    load_optimizer_assumptions,
)

NEWCASTLE = "Newcastle (Australia)"
PARADIP = "Paradip"
HAMPTON = "Hampton Roads (USA)"
TANJUNG = "Tanjung Bara (Indonesia)"
ASSUMPTIONS = load_optimizer_assumptions()


def _row_total_days(row):
    if row["voyage_type"] == "direct":
        voyage = estimate_direct_voyage(
            row["origin"],
            row["dest"],
            row["vessel_class"],
            row["cargo_t"],
            0.0,
            ASSUMPTIONS,
        )
    else:
        voyage = estimate_two_port_lightening_voyage(
            row["origin"],
            row["primary_deep_port"],
            row["dest"],
            row["vessel_class"],
            row["cargo_t"],
            row["lighten_cargo_t"],
            0.0,
            ASSUMPTIONS,
        )
    assert voyage["feasible"] is True
    return float(voyage["total_days"])


def _verify_lead_time_result(
    result,
    *,
    period_demand_t,
    initial_inventory_t,
    in_transit_arrivals_t,
    enforce_lead_time,
    trading_days_per_period=20,
):
    assert result["enforce_lead_time"] is enforce_lead_time
    assert result["total_in_transit_t"] == pytest.approx(
        float(sum(in_transit_arrivals_t)), rel=1e-12, abs=1e-9
    )
    period_count = len(period_demand_t)
    period_calendar_days = trading_days_per_period * 7.0 / 5.0

    scheduled_arrivals = [0.0] * period_count
    for row in result["schedule"]:
        charter_period = row["charter_period"]
        assert charter_period == row["period"]
        lead_periods = row["lead_periods"]
        if enforce_lead_time:
            assert isinstance(lead_periods, int) and lead_periods >= 1
        else:
            assert lead_periods == 0
        assert row["arrival_period"] == charter_period + lead_periods
        assert 0 <= row["arrival_period"] < period_count
        total_days = _row_total_days(row)
        assert row["voyage_total_days"] == pytest.approx(
            round(total_days, 2), abs=1e-9
        )
        expected_lead = (
            max(1, int(math.ceil(total_days / period_calendar_days)))
            if enforce_lead_time
            else 0
        )
        assert lead_periods == expected_lead
        scheduled_arrivals[row["arrival_period"]] += (
            row["count"] * row["cargo_t"]
        )

    trajectory = result["inventory_trajectory"]
    assert len(trajectory) == period_count
    previous_inventory_t = initial_inventory_t
    for t, row in enumerate(trajectory):
        assert row["period"] == t
        assert row["scheduled_arrivals_t"] == pytest.approx(
            scheduled_arrivals[t], rel=1e-12, abs=1e-6
        )
        assert row["in_transit_arrivals_t"] == pytest.approx(
            in_transit_arrivals_t[t], rel=1e-12, abs=1e-9
        )
        assert row["delivered_t"] == pytest.approx(
            row["scheduled_arrivals_t"] + row["in_transit_arrivals_t"],
            rel=1e-12,
            abs=1e-6,
        )
        expected_ending_t = (
            previous_inventory_t + row["delivered_t"] - period_demand_t[t]
        )
        assert row["ending_inventory_t"] == pytest.approx(
            expected_ending_t, rel=1e-12, abs=1e-6
        )
        previous_inventory_t = row["ending_inventory_t"]

    total_scheduled_t = float(sum(scheduled_arrivals))
    assert result["total_delivered_t"] == pytest.approx(
        total_scheduled_t, rel=1e-12, abs=1e-6
    )
    if total_scheduled_t > 0.0 and "blended_usd_per_t" in result:
        assert result["blended_usd_per_t"] == pytest.approx(
            result["total_cost_usd"] / total_scheduled_t,
            rel=1e-9,
            abs=1e-6,
        )


def _deterministic_kwargs():
    return {
        "origin_ports": [NEWCASTLE],
        "dest_port": PARADIP,
        "period_demand_t": [70000.0, 70000.0, 70000.0],
        "period_bdi": [1200.0, 1300.0, 1100.0],
        "initial_inventory_t": 10000.0,
        "safety_stock_t": 5000.0,
        "max_inventory_t": 200000.0,
        "inventory_holding_usd_per_t_per_period": 1.5,
        "max_shipments_per_period": 2,
        "assumptions": ASSUMPTIONS,
    }


def _stochastic_kwargs():
    return {
        "origin_ports": [NEWCASTLE],
        "dest_port": PARADIP,
        "period_demand_t": [70000.0, 70000.0, 70000.0],
        "period_bdi_scenarios": {
            "p10": [1000.0, 1100.0, 1050.0],
            "p50": [1200.0, 1300.0, 1250.0],
            "p90": [1500.0, 1700.0, 1600.0],
        },
        "initial_inventory_t": 10000.0,
        "safety_stock_t": 5000.0,
        "max_inventory_t": 200000.0,
        "inventory_holding_usd_per_t_per_period": 1.5,
        "max_shipments_per_period": 2,
        "assumptions": ASSUMPTIONS,
    }


def test_default_enforce_lead_time_false_preserves_prior_behavior():
    kwargs = _deterministic_kwargs()
    default_result = solve_procurement_milp(**kwargs)
    explicit_result = solve_procurement_milp(
        **kwargs, enforce_lead_time=False
    )

    assert default_result["status"] == "OPTIMAL"
    assert explicit_result["status"] == "OPTIMAL"
    assert default_result["total_cost_usd"] == pytest.approx(
        explicit_result["total_cost_usd"], rel=1e-9, abs=1e-6
    )
    assert default_result["enforce_lead_time"] is False
    assert default_result["total_in_transit_t"] == pytest.approx(0.0)
    assert default_result["schedule"]
    for row in default_result["schedule"]:
        assert row["lead_periods"] == 0
        assert row["charter_period"] == row["period"]
        assert row["arrival_period"] == row["charter_period"]
        assert row["voyage_total_days"] > 0.0
    _verify_lead_time_result(
        default_result,
        period_demand_t=kwargs["period_demand_t"],
        initial_inventory_t=kwargs["initial_inventory_t"],
        in_transit_arrivals_t=[0.0, 0.0, 0.0],
        enforce_lead_time=False,
    )


def test_enforce_lead_time_infeasible_without_in_transit_cargo():
    result = solve_procurement_milp(
        **_deterministic_kwargs(), enforce_lead_time=True
    )

    assert result["status"] == "INFEASIBLE"
    assert result["schedule"] == []
    assert result["inventory_trajectory"] == []
    assert result["total_cost_usd"] is None
    assert result["total_delivered_t"] is None
    assert result["enforce_lead_time"] is True
    assert result["total_in_transit_t"] == pytest.approx(0.0)


def test_enforce_lead_time_with_in_transit_arrivals_is_feasible_and_balances():
    kwargs = _deterministic_kwargs()
    in_transit = [70000.0, 0.0, 0.0]
    result = solve_procurement_milp(
        **kwargs,
        enforce_lead_time=True,
        in_transit_arrivals_t=in_transit,
    )

    assert result["status"] == "OPTIMAL"
    assert result["schedule"]
    for row in result["schedule"]:
        assert row["lead_periods"] >= 1
        assert row["arrival_period"] == (
            row["charter_period"] + row["lead_periods"]
        )
        assert row["arrival_period"] < 3
    _verify_lead_time_result(
        result,
        period_demand_t=kwargs["period_demand_t"],
        initial_inventory_t=kwargs["initial_inventory_t"],
        in_transit_arrivals_t=in_transit,
        enforce_lead_time=True,
    )
    assert result["total_delivered_t"] == pytest.approx(
        sum(row["count"] * row["cargo_t"] for row in result["schedule"]),
        rel=1e-12,
        abs=1e-6,
    )
    assert result["total_delivered_t"] < sum(kwargs["period_demand_t"])


def test_multi_origin_lead_time_periods():
    demand = [0.0, 70000.0, 70000.0]
    common = {
        "dest_port": PARADIP,
        "period_demand_t": demand,
        "period_bdi": [1200.0, 1300.0, 1100.0],
        "initial_inventory_t": 0.0,
        "safety_stock_t": 0.0,
        "max_inventory_t": 200000.0,
        "inventory_holding_usd_per_t_per_period": 1.5,
        "max_shipments_per_period": 2,
        "enforce_lead_time": True,
        "assumptions": ASSUMPTIONS,
    }

    hampton_options = generate_shipment_options(
        [HAMPTON], PARADIP, ASSUMPTIONS, allow_lightening=False
    )
    assert hampton_options
    for option in hampton_options:
        total_days = evaluate_option_voyage(
            option, 0.0, ASSUMPTIONS
        )["total_days"]
        assert max(1, int(math.ceil(total_days / 28.0))) == 2

    hampton_only = solve_procurement_milp(
        origin_ports=[HAMPTON], **common
    )
    assert hampton_only["status"] == "INFEASIBLE"
    assert hampton_only["enforce_lead_time"] is True

    combined = solve_procurement_milp(
        origin_ports=[HAMPTON, TANJUNG], **common
    )
    assert combined["status"] == "OPTIMAL"
    indonesia_rows = [
        row for row in combined["schedule"] if row["origin"] == TANJUNG
    ]
    assert indonesia_rows
    assert any(
        row["charter_period"] == 0
        and row["arrival_period"] == 1
        and row["lead_periods"] == 1
        for row in indonesia_rows
    )
    for row in combined["schedule"]:
        if row["origin"] == HAMPTON:
            assert row["lead_periods"] == 2
        elif row["origin"] == TANJUNG:
            assert row["lead_periods"] == 1
    _verify_lead_time_result(
        combined,
        period_demand_t=demand,
        initial_inventory_t=0.0,
        in_transit_arrivals_t=[0.0, 0.0, 0.0],
        enforce_lead_time=True,
    )


def test_stochastic_enforces_lead_time_and_in_transit_arrivals():
    kwargs = _stochastic_kwargs()
    infeasible = solve_stochastic_procurement_milp(
        **kwargs, enforce_lead_time=True
    )
    assert infeasible["status"] == "INFEASIBLE"
    assert infeasible["schedule"] == []
    assert infeasible["inventory_trajectory"] == []
    assert infeasible["enforce_lead_time"] is True
    assert infeasible["total_in_transit_t"] == pytest.approx(0.0)

    in_transit = [70000.0, 0.0, 0.0]
    feasible = solve_stochastic_procurement_milp(
        **kwargs,
        enforce_lead_time=True,
        in_transit_arrivals_t=in_transit,
    )
    assert feasible["status"] == "OPTIMAL"
    assert feasible["enforce_lead_time"] is True
    assert feasible["total_in_transit_t"] == pytest.approx(70000.0)
    assert feasible["schedule"]
    _verify_lead_time_result(
        feasible,
        period_demand_t=kwargs["period_demand_t"],
        initial_inventory_t=kwargs["initial_inventory_t"],
        in_transit_arrivals_t=in_transit,
        enforce_lead_time=True,
    )
    assert feasible["total_delivered_t"] == pytest.approx(
        sum(row["count"] * row["cargo_t"] for row in feasible["schedule"]),
        rel=1e-12,
        abs=1e-6,
    )
    for scenario in feasible["scenario_costs"].values():
        if feasible["total_delivered_t"] > 0.0:
            assert scenario["blended_usd_per_t"] == pytest.approx(
                scenario["total_cost_usd"] / feasible["total_delivered_t"],
                rel=1e-9,
                abs=1e-6,
            )

    equal_bdi = [1200.0, 1300.0, 1100.0]
    deterministic = solve_procurement_milp(
        origin_ports=[NEWCASTLE],
        dest_port=PARADIP,
        period_demand_t=kwargs["period_demand_t"],
        period_bdi=equal_bdi,
        initial_inventory_t=kwargs["initial_inventory_t"],
        safety_stock_t=kwargs["safety_stock_t"],
        max_inventory_t=kwargs["max_inventory_t"],
        inventory_holding_usd_per_t_per_period=(
            kwargs["inventory_holding_usd_per_t_per_period"]
        ),
        max_shipments_per_period=kwargs["max_shipments_per_period"],
        assumptions=ASSUMPTIONS,
        enforce_lead_time=True,
        in_transit_arrivals_t=in_transit,
    )
    stochastic_equal = solve_stochastic_procurement_milp(
        **{
            **kwargs,
            "period_bdi_scenarios": {
                "p10": list(equal_bdi),
                "p50": list(equal_bdi),
                "p90": list(equal_bdi),
            },
        },
        enforce_lead_time=True,
        in_transit_arrivals_t=in_transit,
    )
    assert deterministic["status"] == "OPTIMAL"
    assert stochastic_equal["status"] == "OPTIMAL"
    assert stochastic_equal["expected_cost_usd"] == pytest.approx(
        deterministic["total_cost_usd"], rel=1e-9, abs=1e-6
    )
    assert stochastic_equal["total_delivered_t"] == pytest.approx(
        deterministic["total_delivered_t"], rel=1e-12, abs=1e-6
    )
    assert len(stochastic_equal["schedule"]) == len(
        deterministic["schedule"]
    )
    for srow, drow in zip(
        stochastic_equal["schedule"], deterministic["schedule"]
    ):
        for key in (
            "period",
            "charter_period",
            "arrival_period",
            "lead_periods",
            "voyage_total_days",
            "origin",
            "count",
        ):
            assert srow[key] == drow[key]


def test_compare_honors_lead_time_and_in_transit_on_both_sides():
    kwargs = _stochastic_kwargs()
    infeasible = compare_optimizer_vs_baseline(
        **kwargs, enforce_lead_time=True
    )
    assert infeasible["optimizer"]["status"] == "INFEASIBLE"
    assert infeasible["baseline"]["status"] == "INFEASIBLE"
    assert infeasible["optimizer"]["enforce_lead_time"] is True
    assert infeasible["baseline"]["enforce_lead_time"] is True
    assert infeasible["optimizer"]["total_in_transit_t"] == pytest.approx(
        0.0
    )
    assert infeasible["baseline"]["total_in_transit_t"] == pytest.approx(0.0)
    assert infeasible["comparison"]["feasibility_unlocked"] is False

    in_transit = [70000.0, 0.0, 0.0]
    feasible = compare_optimizer_vs_baseline(
        **kwargs,
        enforce_lead_time=True,
        in_transit_arrivals_t=in_transit,
    )
    for side in ("optimizer", "baseline"):
        result = feasible[side]
        assert result["status"] == "OPTIMAL"
        assert result["enforce_lead_time"] is True
        assert result["total_in_transit_t"] == pytest.approx(70000.0)
        assert result["schedule"]
        for row in result["schedule"]:
            assert row["lead_periods"] >= 1
            assert row["arrival_period"] == (
                row["charter_period"] + row["lead_periods"]
            )
            assert row["arrival_period"] < 3
        _verify_lead_time_result(
            result,
            period_demand_t=kwargs["period_demand_t"],
            initial_inventory_t=kwargs["initial_inventory_t"],
            in_transit_arrivals_t=in_transit,
            enforce_lead_time=True,
        )
    assert (
        feasible["comparison"]["expected_cost_savings_usd"] is not None
    )


@pytest.mark.parametrize(
    "bad_in_transit",
    [
        [-1.0, 0.0, 0.0],
        [0.0, float("nan"), 0.0],
        [0.0, float("inf"), 0.0],
        [0.0, 0.0],
        [0.0, 0.0, 0.0, 0.0],
        [0.0, True, 0.0],
        "not-a-sequence",
    ],
)
def test_invalid_in_transit_arrivals_raise_for_all_solvers(bad_in_transit):
    with pytest.raises(ValueError):
        solve_procurement_milp(
            **_deterministic_kwargs(),
            in_transit_arrivals_t=bad_in_transit,
        )
    with pytest.raises(ValueError):
        solve_stochastic_procurement_milp(
            **_stochastic_kwargs(),
            in_transit_arrivals_t=bad_in_transit,
        )
    with pytest.raises(ValueError):
        compare_optimizer_vs_baseline(
            **_stochastic_kwargs(),
            in_transit_arrivals_t=bad_in_transit,
        )


@pytest.mark.parametrize(
    "bad_enforce", [0, 1, "true", None, 1.0]
)
def test_non_bool_enforce_lead_time_raises_for_all_solvers(bad_enforce):
    with pytest.raises(ValueError):
        solve_procurement_milp(
            **_deterministic_kwargs(),
            enforce_lead_time=bad_enforce,
        )
    with pytest.raises(ValueError):
        solve_stochastic_procurement_milp(
            **_stochastic_kwargs(),
            enforce_lead_time=bad_enforce,
        )
    with pytest.raises(ValueError):
        compare_optimizer_vs_baseline(
            **_stochastic_kwargs(),
            enforce_lead_time=bad_enforce,
        )


@pytest.mark.parametrize(
    "bad_trading_days", [0, -5, True, False, 2.5, "20", None]
)
def test_invalid_trading_days_per_period_raises_for_all_solvers(
    bad_trading_days,
):
    with pytest.raises(ValueError):
        solve_procurement_milp(
            **_deterministic_kwargs(),
            trading_days_per_period=bad_trading_days,
        )
    with pytest.raises(ValueError):
        solve_stochastic_procurement_milp(
            **_stochastic_kwargs(),
            trading_days_per_period=bad_trading_days,
        )
    with pytest.raises(ValueError):
        compare_optimizer_vs_baseline(
            **_stochastic_kwargs(),
            trading_days_per_period=bad_trading_days,
        )
