"""Tests for the deterministic S3.2 procurement MILP optimizer."""

import itertools
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import backend.optimizer.milp_solver as milp_solver_module
from backend.optimizer import (
    generate_shipment_options,
    solve_procurement_milp,
)
from backend.optimizer.voyage_model import (
    estimate_direct_voyage,
    estimate_two_port_lightening_voyage,
    load_optimizer_assumptions,
)
from backend.vessel_recommender.recommend import load_reference_data

ORIGIN = "Newcastle (Australia)"
PARADIP = "Paradip"
HALDIA = "Haldia"
DHAMRA = "Dhamra"

ASSUMPTIONS = load_optimizer_assumptions()


def _verify_solution(
    result,
    *,
    period_demand_t,
    period_bdi,
    initial_inventory_t,
    safety_stock_t,
    max_inventory_t,
    holding_cost,
    max_shipments_per_period,
    assumptions,
):
    """Strictly verify schedule, costs, inventory balance, and bounds."""
    assert result["status"] in {"OPTIMAL", "FEASIBLE"}
    assert result["cost_basis"] == "scenario_assumptions_unverified"
    stats = result["solver_stats"]
    assert stats["num_variables"] >= 0
    assert stats["num_constraints"] >= 0
    assert stats["solve_time_seconds"] >= 0.0

    trajectory = result["inventory_trajectory"]
    assert len(trajectory) == len(period_demand_t)

    schedule = result["schedule"]
    delivered_by_period = [0.0] * len(period_demand_t)
    freight_cost_usd = 0.0
    for row in schedule:
        t = row["period"]
        assert isinstance(t, int)
        assert 0 <= t < len(period_demand_t)
        assert isinstance(row["count"], int) and row["count"] >= 1
        assert row["origin"] == ORIGIN
        assert row["vessel_class"] in {"Handysize", "Supramax", "Panamax", "Capesize"}
        assert row["voyage_cost_usd"] > 0.0
        assert row["line_cost_usd"] == pytest.approx(
            row["voyage_cost_usd"] * row["count"], rel=1e-9, abs=1e-6
        )
        assert row["cargo_t"] > 0.0
        if row["voyage_type"] == "direct":
            assert "primary_deep_port" not in row
            assert row["lighten_cargo_t"] == 0.0
            assert row["remaining_cargo_t"] == pytest.approx(
                row["cargo_t"], rel=1e-12
            )
            voyage = estimate_direct_voyage(
                row["origin"],
                row["dest"],
                row["vessel_class"],
                row["cargo_t"],
                period_bdi[t],
                assumptions,
            )
            assert voyage["feasible"] is True
            assert row["voyage_cost_usd"] == pytest.approx(
                voyage["total_cost_usd"], rel=1e-9, abs=1e-6
            )
        elif row["voyage_type"] == "two_port_lightening":
            assert row["primary_deep_port"]
            assert 0.0 < row["lighten_cargo_t"] < row["cargo_t"]
            assert row["lighten_cargo_t"] + row["remaining_cargo_t"] == pytest.approx(
                row["cargo_t"], rel=1e-12
            )
            voyage = estimate_two_port_lightening_voyage(
                row["origin"],
                row["primary_deep_port"],
                row["dest"],
                row["vessel_class"],
                row["cargo_t"],
                row["lighten_cargo_t"],
                period_bdi[t],
                assumptions,
            )
            assert voyage["feasible"] is True
            assert row["voyage_cost_usd"] == pytest.approx(
                voyage["total_cost_usd"], rel=1e-9, abs=1e-6
            )
            assert row["remaining_cargo_t"] == pytest.approx(
                voyage["remaining_cargo_t"], rel=1e-12
            )
        else:
            raise AssertionError(f"Unexpected voyage_type {row['voyage_type']}")

        delivered_by_period[t] += row["count"] * row["cargo_t"]
        freight_cost_usd += row["line_cost_usd"]

    for t in range(len(period_demand_t)):
        counts_in_period = sum(
            row["count"] for row in schedule if row["period"] == t
        )
        assert counts_in_period <= max_shipments_per_period
        assert trajectory[t]["period"] == t
        assert trajectory[t]["demand_t"] == pytest.approx(
            period_demand_t[t], rel=1e-12, abs=1e-9
        )
        assert trajectory[t]["delivered_t"] == pytest.approx(
            delivered_by_period[t], rel=1e-12, abs=1e-6
        )

    previous_inventory_t = initial_inventory_t
    holding_cost_usd = 0.0
    for t, row in enumerate(trajectory):
        expected_inventory_t = (
            previous_inventory_t + delivered_by_period[t] - period_demand_t[t]
        )
        assert row["ending_inventory_t"] == pytest.approx(
            expected_inventory_t, rel=1e-12, abs=1e-6
        )
        assert row["ending_inventory_t"] >= safety_stock_t - 1e-6
        assert row["ending_inventory_t"] <= max_inventory_t + 1e-6
        holding_cost_usd += holding_cost * row["ending_inventory_t"]
        previous_inventory_t = row["ending_inventory_t"]

    total_delivered_t = sum(delivered_by_period)
    assert result["total_delivered_t"] == pytest.approx(
        total_delivered_t, rel=1e-12, abs=1e-6
    )
    assert result["freight_cost_usd"] == pytest.approx(
        freight_cost_usd, rel=1e-9, abs=1e-5
    )
    assert result["holding_cost_usd"] == pytest.approx(
        holding_cost_usd, rel=1e-9, abs=1e-5
    )
    assert result["total_cost_usd"] == pytest.approx(
        freight_cost_usd + holding_cost_usd, rel=1e-9, abs=1e-5
    )
    if total_delivered_t > 0.0:
        assert result["blended_usd_per_t"] == pytest.approx(
            result["total_cost_usd"] / total_delivered_t, rel=1e-9, abs=1e-6
        )
    else:
        assert result["blended_usd_per_t"] is None


def _bruteforce_direct_optimum(
    *,
    origin_ports,
    dest_port,
    period_demand_t,
    period_bdi,
    initial_inventory_t,
    safety_stock_t,
    max_inventory_t,
    holding_cost,
    assumptions,
):
    """Enumerate all valid schedules for max_shipments_per_period == 1."""
    options = generate_shipment_options(
        origin_ports,
        dest_port,
        assumptions,
        allow_lightening=False,
        vessel_classes=["Handysize"],
    )
    assert options
    costs = []
    for option in options:
        period_costs = []
        for bdi in period_bdi:
            voyage = estimate_direct_voyage(
                option["origin_port"],
                option["dest_port"],
                option["vessel_class"],
                option["cargo_t"],
                bdi,
                assumptions,
            )
            assert voyage["feasible"] is True
            period_costs.append(voyage["total_cost_usd"])
        costs.append(period_costs)

    choices = [None] + list(range(len(options)))
    best_cost = None
    for assignment in itertools.product(choices, repeat=len(period_demand_t)):
        inventory_t = initial_inventory_t
        trajectory = []
        freight_cost_usd = 0.0
        feasible = True
        for t, choice in enumerate(assignment):
            delivered_t = 0.0
            if choice is not None:
                delivered_t = options[choice]["cargo_t"]
                freight_cost_usd += costs[choice][t]
            inventory_t = (
                inventory_t + delivered_t - period_demand_t[t]
            )
            if (
                inventory_t < safety_stock_t - 1e-9
                or inventory_t > max_inventory_t + 1e-9
            ):
                feasible = False
                break
            trajectory.append(inventory_t)
        if not feasible:
            continue
        total_cost = freight_cost_usd + holding_cost * sum(trajectory)
        if best_cost is None or total_cost < best_cost:
            best_cost = total_cost
    return best_cost


def test_exact_optimality_against_bruteforce():
    period_demand_t = [12000.0, 12000.0]
    period_bdi = [1500.0, 2500.0]
    initial_inventory_t = 0.0
    safety_stock_t = 0.0
    max_inventory_t = 60000.0
    holding_cost = 1.5

    best_cost = _bruteforce_direct_optimum(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=period_demand_t,
        period_bdi=period_bdi,
        initial_inventory_t=initial_inventory_t,
        safety_stock_t=safety_stock_t,
        max_inventory_t=max_inventory_t,
        holding_cost=holding_cost,
        assumptions=ASSUMPTIONS,
    )
    assert best_cost is not None

    result = solve_procurement_milp(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=period_demand_t,
        period_bdi=period_bdi,
        initial_inventory_t=initial_inventory_t,
        safety_stock_t=safety_stock_t,
        max_inventory_t=max_inventory_t,
        inventory_holding_usd_per_t_per_period=holding_cost,
        max_shipments_per_period=1,
        allow_lightening=False,
        vessel_classes=["Handysize"],
        assumptions=ASSUMPTIONS,
    )
    assert result["status"] == "OPTIMAL"
    assert result["total_cost_usd"] == pytest.approx(
        best_cost, rel=1e-9, abs=1e-5
    )
    assert result["schedule"]
    _verify_solution(
        result,
        period_demand_t=period_demand_t,
        period_bdi=period_bdi,
        initial_inventory_t=initial_inventory_t,
        safety_stock_t=safety_stock_t,
        max_inventory_t=max_inventory_t,
        holding_cost=holding_cost,
        max_shipments_per_period=1,
        assumptions=ASSUMPTIONS,
    )


def test_generate_shipment_options_contract_and_dedup(monkeypatch):
    direct_options = generate_shipment_options(
        [ORIGIN],
        PARADIP,
        ASSUMPTIONS,
        allow_lightening=False,
        vessel_classes=["Handysize"],
    )
    assert [option["cargo_t"] for option in direct_options] == pytest.approx(
        [15000.0, 27499.5, 39999.0]
    )
    assert all(
        option["voyage_type"] == "direct"
        and option["dest_port"] == PARADIP
        and option["vessel_class"] == "Handysize"
        for option in direct_options
    )

    lightening_options = generate_shipment_options(
        [ORIGIN],
        HALDIA,
        ASSUMPTIONS,
        allow_lightening=True,
        vessel_classes=["Handysize"],
        lighten_fractions=(0.25, 0.50),
    )
    dhamra_options = [
        option
        for option in lightening_options
        if option.get("primary_deep_port") == DHAMRA
    ]
    assert dhamra_options
    for option in dhamra_options:
        assert option["dest_port"] == HALDIA
        assert option["lighten_cargo_t"] + option["remaining_cargo_t"] == pytest.approx(
            option["cargo_t"], rel=1e-12
        )
        assert 0.0 < option["lighten_cargo_t"] < option["cargo_t"]

    signatures = [
        (
            option["voyage_type"],
            option["origin_port"],
            option["dest_port"],
            option.get("primary_deep_port"),
            option["vessel_class"],
            option["cargo_t"],
            option["lighten_cargo_t"],
        )
        for option in lightening_options
    ]
    assert len(signatures) == len(set(signatures))

    vessel_specs, origin_ports_data, dest_ports_data = load_reference_data()
    patched_specs = {
        name: dict(spec) for name, spec in vessel_specs.items()
    }
    patched_specs["Handysize"]["dwt_min"] = 15000
    patched_specs["Handysize"]["dwt_max"] = 15000
    monkeypatch.setattr(
        milp_solver_module,
        "load_reference_data",
        lambda: (patched_specs, origin_ports_data, dest_ports_data),
    )
    deduped_options = generate_shipment_options(
        [ORIGIN],
        PARADIP,
        ASSUMPTIONS,
        allow_lightening=False,
        vessel_classes=["Handysize"],
    )
    assert len(deduped_options) == 1
    assert deduped_options[0]["cargo_t"] == 15000.0


def test_temporal_arbitrage_rising_bdi_shifts_procurement_earlier():
    period_demand_t = [0.0, 15000.0]
    initial_inventory_t = 0.0
    safety_stock_t = 0.0
    max_inventory_t = 50000.0
    holding_cost = 1.5

    rising = solve_procurement_milp(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=period_demand_t,
        period_bdi=[1000.0, 3000.0],
        initial_inventory_t=initial_inventory_t,
        safety_stock_t=safety_stock_t,
        max_inventory_t=max_inventory_t,
        inventory_holding_usd_per_t_per_period=holding_cost,
        max_shipments_per_period=1,
        allow_lightening=False,
        vessel_classes=["Handysize"],
        assumptions=ASSUMPTIONS,
    )
    flat = solve_procurement_milp(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=period_demand_t,
        period_bdi=[2000.0, 2000.0],
        initial_inventory_t=initial_inventory_t,
        safety_stock_t=safety_stock_t,
        max_inventory_t=max_inventory_t,
        inventory_holding_usd_per_t_per_period=holding_cost,
        max_shipments_per_period=1,
        allow_lightening=False,
        vessel_classes=["Handysize"],
        assumptions=ASSUMPTIONS,
    )
    falling = solve_procurement_milp(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=period_demand_t,
        period_bdi=[3000.0, 1000.0],
        initial_inventory_t=initial_inventory_t,
        safety_stock_t=safety_stock_t,
        max_inventory_t=max_inventory_t,
        inventory_holding_usd_per_t_per_period=holding_cost,
        max_shipments_per_period=1,
        allow_lightening=False,
        vessel_classes=["Handysize"],
        assumptions=ASSUMPTIONS,
    )

    for result, bdi in (
        (rising, [1000.0, 3000.0]),
        (flat, [2000.0, 2000.0]),
        (falling, [3000.0, 1000.0]),
    ):
        assert result["status"] == "OPTIMAL"
        _verify_solution(
            result,
            period_demand_t=period_demand_t,
            period_bdi=bdi,
            initial_inventory_t=initial_inventory_t,
            safety_stock_t=safety_stock_t,
            max_inventory_t=max_inventory_t,
            holding_cost=holding_cost,
            max_shipments_per_period=1,
            assumptions=ASSUMPTIONS,
        )

    assert {row["period"] for row in rising["schedule"]} == {0}
    assert rising["holding_cost_usd"] > 0.0
    assert {row["period"] for row in flat["schedule"]} == {1}
    assert flat["holding_cost_usd"] == pytest.approx(0.0, abs=1e-9)
    assert {row["period"] for row in falling["schedule"]} == {1}
    assert falling["holding_cost_usd"] == pytest.approx(0.0, abs=1e-9)
    assert rising["total_cost_usd"] < flat["total_cost_usd"]
    assert falling["total_cost_usd"] < flat["total_cost_usd"]


def test_two_port_lightening_enables_haldia_delivery():
    period_demand_t = [35000.0]
    period_bdi = [1500.0]
    common = dict(
        origin_ports=[ORIGIN],
        dest_port=HALDIA,
        period_demand_t=period_demand_t,
        period_bdi=period_bdi,
        initial_inventory_t=0.0,
        safety_stock_t=0.0,
        max_inventory_t=50000.0,
        inventory_holding_usd_per_t_per_period=1.5,
        max_shipments_per_period=1,
        vessel_classes=["Handysize"],
        assumptions=ASSUMPTIONS,
    )

    without_lightening = solve_procurement_milp(
        allow_lightening=False, **common
    )
    assert without_lightening["status"] == "INFEASIBLE"
    assert without_lightening["schedule"] == []
    assert without_lightening["inventory_trajectory"] == []
    assert without_lightening["total_cost_usd"] is None
    assert without_lightening["freight_cost_usd"] is None
    assert without_lightening["holding_cost_usd"] is None
    assert without_lightening["total_delivered_t"] is None
    assert without_lightening["blended_usd_per_t"] is None

    with_lightening = solve_procurement_milp(
        allow_lightening=True, **common
    )
    assert with_lightening["status"] == "OPTIMAL"
    assert len(with_lightening["schedule"]) == 1
    row = with_lightening["schedule"][0]
    assert row["period"] == 0
    assert row["voyage_type"] == "two_port_lightening"
    assert row["primary_deep_port"] == DHAMRA
    assert row["dest"] == HALDIA
    assert row["cargo_t"] == pytest.approx(39999.0)
    assert row["count"] == 1
    _verify_solution(
        with_lightening,
        period_demand_t=period_demand_t,
        period_bdi=period_bdi,
        initial_inventory_t=0.0,
        safety_stock_t=0.0,
        max_inventory_t=50000.0,
        holding_cost=1.5,
        max_shipments_per_period=1,
        assumptions=ASSUMPTIONS,
    )


@pytest.mark.parametrize(
    "case_kwargs",
    [
        {
            "period_demand_t": [50000.0],
            "max_inventory_t": 100000.0,
            "max_shipments_per_period": 1,
        },
        {
            "period_demand_t": [10000.0],
            "max_inventory_t": 1000.0,
            "max_shipments_per_period": 2,
        },
    ],
    ids=["demand_exceeds_cadence_capacity", "max_inventory_overshoot"],
)
def test_strict_infeasibility_no_silent_relaxation(case_kwargs):
    kwargs = dict(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=[15000.0],
        period_bdi=[1500.0],
        initial_inventory_t=0.0,
        safety_stock_t=0.0,
        max_inventory_t=30000.0,
        inventory_holding_usd_per_t_per_period=1.5,
        max_shipments_per_period=2,
        allow_lightening=False,
        vessel_classes=["Handysize"],
        assumptions=ASSUMPTIONS,
    )
    kwargs.update(case_kwargs)
    result = solve_procurement_milp(**kwargs)
    assert result["status"] == "INFEASIBLE"
    assert result["schedule"] == []
    assert result["inventory_trajectory"] == []
    assert result["total_cost_usd"] is None
    assert result["freight_cost_usd"] is None
    assert result["holding_cost_usd"] is None
    assert result["total_delivered_t"] is None
    assert result["blended_usd_per_t"] is None
    assert result["cost_basis"] == "scenario_assumptions_unverified"
    assert result["solver_stats"]["num_variables"] > 0


def test_empty_candidate_options_uses_inventory_only_model():
    period_demand_t = [1000.0, 1000.0]
    period_bdi = [1000.0, 1000.0]
    result = solve_procurement_milp(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=period_demand_t,
        period_bdi=period_bdi,
        initial_inventory_t=5000.0,
        safety_stock_t=1000.0,
        max_inventory_t=10000.0,
        inventory_holding_usd_per_t_per_period=1.5,
        max_shipments_per_period=1,
        allow_lightening=False,
        vessel_classes=["Capesize"],
        assumptions=ASSUMPTIONS,
    )
    assert result["status"] == "OPTIMAL"
    assert result["schedule"] == []
    assert result["freight_cost_usd"] == pytest.approx(0.0, abs=1e-9)
    assert result["holding_cost_usd"] == pytest.approx(10500.0)
    assert result["total_cost_usd"] == pytest.approx(10500.0)
    assert result["total_delivered_t"] == pytest.approx(0.0, abs=1e-9)
    assert result["blended_usd_per_t"] is None
    _verify_solution(
        result,
        period_demand_t=period_demand_t,
        period_bdi=period_bdi,
        initial_inventory_t=5000.0,
        safety_stock_t=1000.0,
        max_inventory_t=10000.0,
        holding_cost=1.5,
        max_shipments_per_period=1,
        assumptions=ASSUMPTIONS,
    )

    infeasible = solve_procurement_milp(
        origin_ports=[ORIGIN],
        dest_port=PARADIP,
        period_demand_t=[6000.0, 1000.0],
        period_bdi=period_bdi,
        initial_inventory_t=5000.0,
        safety_stock_t=1000.0,
        max_inventory_t=10000.0,
        inventory_holding_usd_per_t_per_period=1.5,
        max_shipments_per_period=1,
        allow_lightening=False,
        vessel_classes=["Capesize"],
        assumptions=ASSUMPTIONS,
    )
    assert infeasible["status"] == "INFEASIBLE"
    assert infeasible["schedule"] == []
    assert infeasible["total_cost_usd"] is None


VALID_SOLVER_KWARGS = dict(
    origin_ports=[ORIGIN],
    dest_port=PARADIP,
    period_demand_t=[15000.0],
    period_bdi=[1000.0],
    initial_inventory_t=0.0,
    safety_stock_t=0.0,
    max_inventory_t=30000.0,
    inventory_holding_usd_per_t_per_period=1.5,
    max_shipments_per_period=2,
    allow_lightening=False,
    vessel_classes=["Handysize"],
    assumptions=ASSUMPTIONS,
)


@pytest.mark.parametrize(
    "overrides",
    [
        {"origin_ports": []},
        {"origin_ports": [""]},
        {"origin_ports": ORIGIN},
        {"origin_ports": [123]},
        {"dest_port": ""},
        {"period_demand_t": [], "period_bdi": []},
        {"period_demand_t": [15000.0, 15000.0]},
        {"period_demand_t": [-1.0]},
        {"period_demand_t": [float("nan")]},
        {"period_demand_t": [float("inf")]},
        {"period_demand_t": [True]},
        {"period_bdi": [-1.0]},
        {"period_bdi": [float("nan")]},
        {"period_bdi": [float("inf")]},
        {"initial_inventory_t": -1.0},
        {"initial_inventory_t": float("nan")},
        {"safety_stock_t": -1.0},
        {"max_inventory_t": -1.0},
        {"safety_stock_t": 5000.0, "max_inventory_t": 4000.0},
        {"inventory_holding_usd_per_t_per_period": -0.1},
        {"max_shipments_per_period": -1},
        {"max_shipments_per_period": 1.5},
        {"max_shipments_per_period": True},
        {"time_limit_seconds": 0.0},
        {"time_limit_seconds": -1.0},
        {"time_limit_seconds": float("inf")},
        {"vessel_classes": []},
        {"vessel_classes": ["UnknownClass"]},
        {"assumptions": "not-a-dict"},
    ],
)
def test_solver_validation_raises_value_error(overrides):
    kwargs = dict(VALID_SOLVER_KWARGS)
    kwargs.update(overrides)
    with pytest.raises(ValueError):
        solve_procurement_milp(**kwargs)


@pytest.mark.parametrize(
    "fraction", [0.0, 1.0, -0.25, 1.5, float("nan")]
)
def test_generator_validation_raises_value_error(fraction):
    with pytest.raises(ValueError):
        generate_shipment_options(
            [ORIGIN],
            PARADIP,
            ASSUMPTIONS,
            allow_lightening=True,
            vessel_classes=["Handysize"],
            lighten_fractions=(fraction,),
        )
    with pytest.raises(ValueError):
        generate_shipment_options(
            [],
            PARADIP,
            ASSUMPTIONS,
            allow_lightening=False,
            vessel_classes=["Handysize"],
        )
    with pytest.raises(ValueError):
        generate_shipment_options(
            [ORIGIN],
            "",
            ASSUMPTIONS,
            allow_lightening=False,
            vessel_classes=["Handysize"],
        )
