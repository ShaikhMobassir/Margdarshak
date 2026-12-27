import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.optimizer import (
    aggregate_forecast_to_periods,
    compare_optimizer_vs_baseline,
    solve_stochastic_procurement_milp,
)
from backend.optimizer.milp_solver import solve_procurement_milp

ORIGIN = ("Newcastle (Australia)",)


def _row(day, lower, mid, upper):
    return {
        "ds": f"2026-01-{day:02d}",
        "yhat_lower": lower,
        "yhat": mid,
        "yhat_upper": upper,
    }


def test_aggregate_forecast_to_periods_exact_arithmetic():
    rows = [
        _row(5, 100, 120, 150),
        _row(6, 110, 130, 160),
        _row(7, 120, 140, 170),
        _row(8, 200, 220, 250),
        _row(9, 210, 230, 260),
        _row(12, 220, 240, 270),
        _row(13, 999, 999, 999),
    ]

    result = aggregate_forecast_to_periods(
        rows, n_periods=2, trading_days_per_period=3
    )

    assert result["p10"] == pytest.approx([110.0, 210.0])
    assert result["p50"] == pytest.approx([130.0, 230.0])
    assert result["p90"] == pytest.approx([160.0, 260.0])
    assert result["period_date_ranges"] == [
        {"period": 0, "start_ds": "2026-01-05", "end_ds": "2026-01-07"},
        {"period": 1, "start_ds": "2026-01-08", "end_ds": "2026-01-12"},
    ]


@pytest.mark.parametrize(
    "forecast_rows,n_periods,trading_days",
    [
        ([_row(5, 1, 2, 3)] * 5, 2, 3),
        ([_row(5, 1, 2, 3)] * 5, 0, 3),
        ([_row(5, 1, 2, 3)] * 6, 2, 0),
        ([_row(5, 1, 2, 3)] * 6, True, 3),
        ([_row(5, 1, 2, 3)] * 6, 2, 2.5),
        (None, 2, 3),
        ("not rows", 2, 3),
    ],
)
def test_aggregate_forecast_rejects_bad_shape(
    forecast_rows, n_periods, trading_days
):
    with pytest.raises(ValueError):
        aggregate_forecast_to_periods(
            forecast_rows,
            n_periods=n_periods,
            trading_days_per_period=trading_days,
        )


@pytest.mark.parametrize(
    "bad_row",
    [
        {"ds": "2026-01-05", "yhat": 2, "yhat_lower": 1},
        {"ds": "2026-01-05", "yhat": 2, "yhat_lower": 1, "yhat_upper": 3, "yhat": float("nan")},
        {"ds": "2026-01-05", "yhat": 2, "yhat_lower": 1, "yhat_upper": float("inf")},
        {"ds": "2026-01-05", "yhat": 2, "yhat_lower": -1, "yhat_upper": 3},
        {"ds": "2026-01-05", "yhat": 2, "yhat_lower": 2.5, "yhat_upper": 3},
        {"ds": "2026-01-05", "yhat": 4, "yhat_lower": 1, "yhat_upper": 3},
        {"ds": "", "yhat": 2, "yhat_lower": 1, "yhat_upper": 3},
        "not a dict",
    ],
)
def test_aggregate_forecast_rejects_malformed_row(bad_row):
    with pytest.raises(ValueError):
        aggregate_forecast_to_periods(
            [bad_row, _row(6, 1, 2, 3)],
            n_periods=1,
            trading_days_per_period=2,
        )


def test_stochastic_matches_deterministic_when_scenarios_equal():
    demand = [70000.0, 70000.0, 70000.0]
    bdi = [1200.0, 1300.0, 1100.0]
    scenario_bdi = {
        "p10": list(bdi),
        "p50": list(bdi),
        "p90": list(bdi),
    }
    common = {
        "origin_ports": ORIGIN,
        "dest_port": "Paradip",
        "period_demand_t": demand,
        "initial_inventory_t": 10000.0,
        "safety_stock_t": 5000.0,
        "max_inventory_t": 200000.0,
        "inventory_holding_usd_per_t_per_period": 1.5,
        "max_shipments_per_period": 2,
        "allow_lightening": True,
    }

    deterministic = solve_procurement_milp(
        period_bdi=bdi,
        **common,
    )
    stochastic = solve_stochastic_procurement_milp(
        period_bdi_scenarios=scenario_bdi,
        **common,
    )

    assert deterministic["status"] == "OPTIMAL"
    assert stochastic["status"] == "OPTIMAL"
    assert stochastic["expected_cost_usd"] == pytest.approx(
        deterministic["total_cost_usd"], rel=1e-9, abs=1e-6
    )
    assert stochastic["objective_usd"] == pytest.approx(
        deterministic["total_cost_usd"], rel=1e-9, abs=1e-6
    )
    assert stochastic["expected_freight_cost_usd"] == pytest.approx(
        deterministic["freight_cost_usd"], rel=1e-9, abs=1e-6
    )
    assert stochastic["holding_cost_usd"] == pytest.approx(
        deterministic["holding_cost_usd"], rel=1e-9, abs=1e-6
    )
    assert stochastic["total_delivered_t"] == pytest.approx(
        deterministic["total_delivered_t"], rel=1e-12, abs=1e-9
    )
    assert stochastic["expected_blended_usd_per_t"] == pytest.approx(
        deterministic["blended_usd_per_t"], rel=1e-9, abs=1e-9
    )

    assert len(stochastic["schedule"]) == len(deterministic["schedule"]) > 0
    for srow, drow in zip(stochastic["schedule"], deterministic["schedule"]):
        for key in (
            "period",
            "origin",
            "dest",
            "vessel_class",
            "voyage_type",
            "count",
            "cargo_t",
            "lighten_cargo_t",
            "remaining_cargo_t",
        ):
            assert srow[key] == drow[key]
        assert srow["voyage_cost_usd"] == pytest.approx(
            drow["voyage_cost_usd"], rel=1e-12, abs=1e-9
        )
        assert srow["line_cost_usd"] == pytest.approx(
            drow["line_cost_usd"], rel=1e-12, abs=1e-9
        )
        assert srow["expected_voyage_cost_usd"] == pytest.approx(
            drow["voyage_cost_usd"], rel=1e-12, abs=1e-9
        )
        for scenario_name in ("p10", "p50", "p90"):
            assert srow["scenario_voyage_costs_usd"][
                scenario_name
            ] == pytest.approx(
                drow["voyage_cost_usd"], rel=1e-12, abs=1e-9
            )

    assert stochastic["inventory_trajectory"] == deterministic[
        "inventory_trajectory"
    ] or all(
        s["period"] == d["period"]
        and s["demand_t"] == pytest.approx(d["demand_t"])
        and s["delivered_t"] == pytest.approx(d["delivered_t"])
        and s["ending_inventory_t"]
        == pytest.approx(d["ending_inventory_t"], abs=1e-6)
        for s, d in zip(
            stochastic["inventory_trajectory"],
            deterministic["inventory_trajectory"],
        )
    )
    for scenario_name in ("p10", "p50", "p90"):
        assert stochastic["scenario_costs"][scenario_name][
            "total_cost_usd"
        ] == pytest.approx(
            deterministic["total_cost_usd"], rel=1e-9, abs=1e-6
        )


def _risk_spike_case(risk_aversion_p90):
    return solve_stochastic_procurement_milp(
        origin_ports=ORIGIN,
        dest_port="Paradip",
        period_demand_t=[99999.0, 99999.0, 99999.0],
        period_bdi_scenarios={
            "p10": [1000.0, 1000.0, 1000.0],
            "p50": [1000.0, 1000.0, 1000.0],
            "p90": [1000.0, 2500.0, 1000.0],
        },
        initial_inventory_t=0.0,
        safety_stock_t=0.0,
        max_inventory_t=250000.0,
        risk_aversion_p90=risk_aversion_p90,
        inventory_holding_usd_per_t_per_period=1.5,
        max_shipments_per_period=2,
        allow_lightening=False,
        vessel_classes=("Panamax",),
    )


def test_risk_aversion_hedges_p90_spike():
    risk_neutral = _risk_spike_case(0.0)
    risk_averse = _risk_spike_case(1.0)

    assert risk_neutral["status"] == "OPTIMAL"
    assert risk_averse["status"] == "OPTIMAL"
    assert risk_averse["scenario_costs"]["p90"][
        "total_cost_usd"
    ] < risk_neutral["scenario_costs"]["p90"]["total_cost_usd"]


@pytest.mark.parametrize("risk_aversion_p90", [0.0, 0.25, 0.5, 0.75, 1.0])
def test_holding_cost_term_matches_inventory_times_holding_rate(
    risk_aversion_p90,
):
    holding_rate = 2.0
    result = solve_stochastic_procurement_milp(
        origin_ports=ORIGIN,
        dest_port="Paradip",
        period_demand_t=[8000.0, 8000.0, 8000.0],
        period_bdi_scenarios={
            "p10": [900.0, 1000.0, 950.0],
            "p50": [1100.0, 1200.0, 1150.0],
            "p90": [1500.0, 1700.0, 1600.0],
        },
        initial_inventory_t=10000.0,
        safety_stock_t=1000.0,
        max_inventory_t=120000.0,
        risk_aversion_p90=risk_aversion_p90,
        inventory_holding_usd_per_t_per_period=holding_rate,
        max_shipments_per_period=2,
        allow_lightening=False,
        vessel_classes=("Panamax",),
    )

    assert result["status"] == "OPTIMAL"
    expected_holding = holding_rate * sum(
        row["ending_inventory_t"] for row in result["inventory_trajectory"]
    )
    assert result["holding_cost_usd"] == pytest.approx(expected_holding)
    for scenario_name in ("p10", "p50", "p90"):
        scenario = result["scenario_costs"][scenario_name]
        assert scenario["holding_cost_usd"] == pytest.approx(expected_holding)
        assert scenario["total_cost_usd"] == pytest.approx(
            scenario["freight_cost_usd"] + expected_holding
        )
    assert result["objective_usd"] == pytest.approx(
        (1.0 - risk_aversion_p90) * result["expected_cost_usd"]
        + risk_aversion_p90
        * result["scenario_costs"]["p90"]["total_cost_usd"]
    )


def test_compare_on_panamax_feasible_port():
    result = compare_optimizer_vs_baseline(
        origin_ports=ORIGIN,
        dest_port="Paradip",
        period_demand_t=[70000.0, 70000.0, 70000.0],
        period_bdi_scenarios={
            "p10": [1000.0, 1100.0, 1050.0],
            "p50": [1200.0, 1300.0, 1250.0],
            "p90": [1500.0, 1700.0, 1600.0],
        },
        initial_inventory_t=10000.0,
        safety_stock_t=5000.0,
        max_inventory_t=200000.0,
        inventory_holding_usd_per_t_per_period=1.5,
        max_shipments_per_period=2,
    )

    optimizer = result["optimizer"]
    baseline = result["baseline"]
    comparison = result["comparison"]

    assert optimizer["status"] == "OPTIMAL"
    assert baseline["status"] == "OPTIMAL"
    assert comparison["optimizer_status"] == "OPTIMAL"
    assert comparison["baseline_status"] == "OPTIMAL"
    assert comparison["feasibility_unlocked"] is False

    expected_savings = (
        baseline["expected_cost_usd"] - optimizer["expected_cost_usd"]
    )
    assert expected_savings >= 0.0
    assert comparison["expected_cost_savings_usd"] == pytest.approx(
        expected_savings
    )
    assert comparison["expected_cost_savings_pct"] == pytest.approx(
        expected_savings / baseline["expected_cost_usd"] * 100.0
    )

    p90_savings = (
        baseline["scenario_costs"]["p90"]["total_cost_usd"]
        - optimizer["scenario_costs"]["p90"]["total_cost_usd"]
    )
    assert comparison["p90_cost_savings_usd"] == pytest.approx(p90_savings)
    assert comparison["p90_cost_savings_pct"] == pytest.approx(
        p90_savings
        / baseline["scenario_costs"]["p90"]["total_cost_usd"]
        * 100.0
    )
    assert comparison["demurrage_delta_usd"] == pytest.approx(
        optimizer["expected_demurrage_cost_usd"]
        - baseline["expected_demurrage_cost_usd"]
    )


def test_compare_on_haldia_unlocks_lightening_feasibility():
    result = compare_optimizer_vs_baseline(
        origin_ports=ORIGIN,
        dest_port="Haldia",
        period_demand_t=[40000.0, 40000.0, 40000.0],
        period_bdi_scenarios={
            "p10": [1000.0, 1100.0, 1050.0],
            "p50": [1200.0, 1300.0, 1250.0],
            "p90": [1500.0, 1700.0, 1600.0],
        },
        initial_inventory_t=10000.0,
        safety_stock_t=5000.0,
        max_inventory_t=150000.0,
        inventory_holding_usd_per_t_per_period=1.5,
        max_shipments_per_period=2,
    )

    optimizer = result["optimizer"]
    baseline = result["baseline"]
    comparison = result["comparison"]

    assert optimizer["status"] == "OPTIMAL"
    assert baseline["status"] == "INFEASIBLE"
    assert comparison["optimizer_status"] == "OPTIMAL"
    assert comparison["baseline_status"] == "INFEASIBLE"
    assert comparison["feasibility_unlocked"] is True
    assert baseline["schedule"] == []
    assert baseline["expected_cost_usd"] is None
    for key in (
        "expected_cost_savings_usd",
        "expected_cost_savings_pct",
        "p90_cost_savings_usd",
        "p90_cost_savings_pct",
        "demurrage_delta_usd",
    ):
        assert comparison[key] is None


def test_stochastic_infeasible_has_no_silent_fallback():
    result = solve_stochastic_procurement_milp(
        origin_ports=ORIGIN,
        dest_port="Paradip",
        period_demand_t=[100000.0],
        period_bdi_scenarios={
            "p10": [1000.0],
            "p50": [1200.0],
            "p90": [1400.0],
        },
        initial_inventory_t=0.0,
        safety_stock_t=0.0,
        max_inventory_t=100000.0,
        max_shipments_per_period=0,
    )

    assert result["status"] == "INFEASIBLE"
    assert result["objective_usd"] is None
    assert result["expected_cost_usd"] is None
    assert result["expected_freight_cost_usd"] is None
    assert result["holding_cost_usd"] is None
    assert result["expected_demurrage_cost_usd"] is None
    assert result["total_delivered_t"] is None
    assert result["expected_blended_usd_per_t"] is None
    assert result["schedule"] == []
    assert result["inventory_trajectory"] == []
    assert set(result["scenario_costs"]) == {"p10", "p50", "p90"}
    for scenario in result["scenario_costs"].values():
        assert scenario["freight_cost_usd"] is None
        assert scenario["holding_cost_usd"] is None
        assert scenario["demurrage_cost_usd"] is None
        assert scenario["total_cost_usd"] is None
        assert scenario["blended_usd_per_t"] is None
    assert isinstance(result["solver_stats"], dict)


def _base_stochastic_kwargs():
    return {
        "origin_ports": ORIGIN,
        "dest_port": "Paradip",
        "period_demand_t": [1000.0],
        "period_bdi_scenarios": {
            "p10": [1000.0],
            "p50": [1200.0],
            "p90": [1400.0],
        },
        "initial_inventory_t": 1000.0,
        "safety_stock_t": 0.0,
        "max_inventory_t": 10000.0,
    }


@pytest.mark.parametrize(
    "bad_weights",
    [
        {"p10": 0.2, "p50": 0.8},
        {"p10": 0.2, "p50": 0.6, "p90": 0.2, "extra": 0.0},
        {"p10": 0.2, "p50": 0.6, "p90": 0.3},
        {"p10": -0.2, "p50": 0.8, "p90": 0.4},
        {"p10": float("nan"), "p50": 0.6, "p90": 0.4},
        {"p10": float("inf"), "p50": 0.6, "p90": 0.4},
        {"p10": True, "p50": 0.6, "p90": 0.2},
        [],
    ],
)
def test_invalid_scenario_weights_raise(bad_weights):
    kwargs = _base_stochastic_kwargs()
    with pytest.raises(ValueError):
        solve_stochastic_procurement_milp(
            **kwargs, scenario_weights=bad_weights
        )


@pytest.mark.parametrize(
    "bad_risk",
    [-0.01, 1.01, float("nan"), float("inf"), True, "0.5"],
)
def test_invalid_risk_aversion_raises(bad_risk):
    kwargs = _base_stochastic_kwargs()
    with pytest.raises(ValueError):
        solve_stochastic_procurement_milp(
            **kwargs, risk_aversion_p90=bad_risk
        )


@pytest.mark.parametrize(
    "bad_scenarios",
    [
        {"p10": [1000.0], "p50": [1200.0]},
        {
            "p10": [1000.0],
            "p50": [1200.0],
            "p90": [1400.0],
            "extra": [1500.0],
        },
        {"p10": [1000.0, 1100.0], "p50": [1200.0], "p90": [1400.0]},
        {"p10": [1300.0], "p50": [1200.0], "p90": [1400.0]},
        {"p10": [1000.0], "p50": [1500.0], "p90": [1400.0]},
        {"p10": [-1.0], "p50": [1200.0], "p90": [1400.0]},
        {"p10": [1000.0], "p50": [float("nan")], "p90": [1400.0]},
        ["p10", "p50", "p90"],
    ],
)
def test_invalid_bdi_scenarios_raise(bad_scenarios):
    kwargs = _base_stochastic_kwargs()
    kwargs["period_bdi_scenarios"] = bad_scenarios
    with pytest.raises(ValueError):
        solve_stochastic_procurement_milp(**kwargs)
