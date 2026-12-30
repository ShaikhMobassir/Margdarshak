"""Stochastic p10/p50/p90 procurement MILP (S3.3).

Reuses deterministic shipment option generation and the S3.1 voyage cost
model from ``backend.optimizer.voyage_model``. All cost outputs remain under
the unverified scenario assumption basis.
"""

import math
import time

from ortools.linear_solver import pywraplp

from backend.optimizer.milp_solver import (
    MS_PER_SECOND,
    SOLVED_STATUSES,
    _compute_lead_periods,
    _evaluate_option_total_days,
    _period_calendar_days,
    _status_name,
    _validate_assumptions,
    _validate_bool,
    _validate_in_transit_arrivals,
    _validate_name_sequence,
    _validate_nonnegative_number,
    _validate_positive_int,
    _validate_positive_number,
    _validate_series,
    evaluate_option_voyage,
    generate_shipment_options,
)
from backend.optimizer.voyage_model import COST_BASIS, load_optimizer_assumptions

SCENARIO_NAMES = ("p10", "p50", "p90")
DEFAULT_SCENARIO_WEIGHTS = {"p10": 0.2, "p50": 0.6, "p90": 0.2}
WEIGHT_SUM_TOLERANCE = 1e-9
FORECAST_REQUIRED_KEYS = ("ds", "yhat", "yhat_lower", "yhat_upper")


def _validate_risk_aversion_p90(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not 0.0 <= value <= 1.0
    ):
        raise ValueError("risk_aversion_p90 must be between 0.0 and 1.0")
    return float(value)


def _validate_scenario_weights(scenario_weights):
    if scenario_weights is None:
        raw_weights = dict(DEFAULT_SCENARIO_WEIGHTS)
    else:
        if not isinstance(scenario_weights, dict):
            raise ValueError(
                "scenario_weights must be a dictionary with keys p10, p50, p90"
            )
        if set(scenario_weights.keys()) != set(SCENARIO_NAMES):
            raise ValueError(
                "scenario_weights must have exactly the keys p10, p50, p90"
            )
        raw_weights = scenario_weights

    weights = {}
    for scenario_name in SCENARIO_NAMES:
        weights[scenario_name] = _validate_nonnegative_number(
            raw_weights[scenario_name],
            f"scenario_weights[{scenario_name}]",
        )
    weight_sum = math.fsum(weights.values())
    if abs(weight_sum - 1.0) > WEIGHT_SUM_TOLERANCE:
        raise ValueError("scenario_weights must sum to 1.0 within 1e-9")
    return weights


def _validate_period_bdi_scenarios(period_bdi_scenarios, period_count):
    if not isinstance(period_bdi_scenarios, dict):
        raise ValueError(
            "period_bdi_scenarios must be a dictionary with keys p10, p50, p90"
        )
    if set(period_bdi_scenarios.keys()) != set(SCENARIO_NAMES):
        raise ValueError(
            "period_bdi_scenarios must have exactly the keys p10, p50, p90"
        )
    scenarios = {}
    for scenario_name in SCENARIO_NAMES:
        series = _validate_series(
            period_bdi_scenarios[scenario_name],
            f"period_bdi_scenarios[{scenario_name}]",
        )
        if len(series) != period_count:
            raise ValueError(
                "period_bdi_scenarios must match the length of period_demand_t"
            )
        scenarios[scenario_name] = series

    for period in range(period_count):
        p10 = scenarios["p10"][period]
        p50 = scenarios["p50"][period]
        p90 = scenarios["p90"][period]
        if not (p10 <= p50 <= p90):
            raise ValueError(
                "period_bdi_scenarios must satisfy "
                f"p10 <= p50 <= p90 at period {period}"
            )
    return scenarios


def _weighted_scenario_value(values_by_scenario, weights):
    # Anchoring at p50 keeps equal-scenario values exact while remaining
    # algebraically identical to the full weighted sum.
    p50_value = values_by_scenario["p50"]
    weight_sum = math.fsum(weights[name] for name in SCENARIO_NAMES)
    return (
        p50_value
        + weights["p10"] * (values_by_scenario["p10"] - p50_value)
        + weights["p90"] * (values_by_scenario["p90"] - p50_value)
        + (weight_sum - 1.0) * p50_value
    )


def aggregate_forecast_to_periods(
    forecast_rows, n_periods, trading_days_per_period=20
):
    """Aggregate Stage 2 forecast rows into contiguous period buckets.

    Stage 2 ARIMA forecast bounds ``yhat_lower``/``yhat_upper`` form an 80%
    prediction interval, so they map to the 10th (``p10``) and 90th
    (``p90``) percentiles respectively; ``yhat`` maps to ``p50``. Each
    bucket uses the first ``n_periods * trading_days_per_period`` rows and
    computes arithmetic means of those columns.
    """
    n_periods = _validate_positive_int(n_periods, "n_periods")
    trading_days_per_period = _validate_positive_int(
        trading_days_per_period, "trading_days_per_period"
    )
    if isinstance(forecast_rows, (str, bytes)) or forecast_rows is None:
        raise ValueError("forecast_rows must be a sequence of dictionaries")
    try:
        rows = list(forecast_rows)
    except TypeError as exc:
        raise ValueError(
            "forecast_rows must be a sequence of dictionaries"
        ) from exc
    required_row_count = n_periods * trading_days_per_period
    if len(rows) < required_row_count:
        raise ValueError(
            "forecast_rows must contain at least "
            f"{required_row_count} rows (got {len(rows)})"
        )

    validated_rows = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"forecast_rows[{index}] must be a dictionary")
        for key in FORECAST_REQUIRED_KEYS:
            if key not in row:
                raise ValueError(
                    f"forecast_rows[{index}] missing required key '{key}'"
                )
        ds = row["ds"]
        if not isinstance(ds, str) or not ds:
            raise ValueError(
                f"forecast_rows[{index}].ds must be a non-empty string"
            )
        validated_rows.append(
            {
                "ds": ds,
                "yhat_lower": _validate_nonnegative_number(
                    row["yhat_lower"],
                    f"forecast_rows[{index}].yhat_lower",
                ),
                "yhat": _validate_nonnegative_number(
                    row["yhat"], f"forecast_rows[{index}].yhat"
                ),
                "yhat_upper": _validate_nonnegative_number(
                    row["yhat_upper"],
                    f"forecast_rows[{index}].yhat_upper",
                ),
            }
        )
        if not (
            validated_rows[-1]["yhat_lower"]
            <= validated_rows[-1]["yhat"]
            <= validated_rows[-1]["yhat_upper"]
        ):
            raise ValueError(
                f"forecast_rows[{index}] must satisfy "
                "yhat_lower <= yhat <= yhat_upper"
            )

    result = {
        "p10": [],
        "p50": [],
        "p90": [],
        "period_date_ranges": [],
    }
    for period in range(n_periods):
        start = period * trading_days_per_period
        end = start + trading_days_per_period
        bucket = validated_rows[start:end]
        result["p10"].append(
            math.fsum(row["yhat_lower"] for row in bucket)
            / trading_days_per_period
        )
        result["p50"].append(
            math.fsum(row["yhat"] for row in bucket)
            / trading_days_per_period
        )
        result["p90"].append(
            math.fsum(row["yhat_upper"] for row in bucket)
            / trading_days_per_period
        )
        result["period_date_ranges"].append(
            {
                "period": period,
                "start_ds": bucket[0]["ds"],
                "end_ds": bucket[-1]["ds"],
            }
        )
    return result


def _evaluate_scenario_option_costs(options, scenarios_bdi, assumptions):
    costs = {name: [] for name in SCENARIO_NAMES}
    demurrage = {name: [] for name in SCENARIO_NAMES}
    for scenario_name in SCENARIO_NAMES:
        for option in options:
            option_costs = []
            option_demurrage = []
            for bdi_index_points in scenarios_bdi[scenario_name]:
                voyage = evaluate_option_voyage(
                    option, bdi_index_points, assumptions
                )
                option_costs.append(float(voyage["total_cost_usd"]))
                option_demurrage.append(
                    float(voyage["demurrage_cost_usd"])
                )
            costs[scenario_name].append(option_costs)
            demurrage[scenario_name].append(option_demurrage)
    return costs, demurrage


def _empty_scenario_cost():
    return {
        "freight_cost_usd": None,
        "holding_cost_usd": None,
        "demurrage_cost_usd": None,
        "total_cost_usd": None,
        "blended_usd_per_t": None,
    }


def _empty_stochastic_result(
    status,
    scenario_weights,
    risk_aversion_p90,
    solver_stats,
    enforce_lead_time=False,
    total_in_transit_t=0.0,
):
    return {
        "status": status,
        "cost_basis": COST_BASIS,
        "risk_aversion_p90": risk_aversion_p90,
        "scenario_weights": dict(scenario_weights),
        "objective_usd": None,
        "expected_cost_usd": None,
        "expected_freight_cost_usd": None,
        "holding_cost_usd": None,
        "expected_demurrage_cost_usd": None,
        "total_delivered_t": None,
        "total_in_transit_t": float(total_in_transit_t),
        "expected_blended_usd_per_t": None,
        "enforce_lead_time": bool(enforce_lead_time),
        "scenario_costs": {
            name: _empty_scenario_cost() for name in SCENARIO_NAMES
        },
        "schedule": [],
        "inventory_trajectory": [],
        "solver_stats": solver_stats,
    }


def solve_stochastic_procurement_milp(
    origin_ports,
    dest_port,
    period_demand_t,
    period_bdi_scenarios,
    initial_inventory_t,
    safety_stock_t,
    max_inventory_t,
    scenario_weights=None,
    risk_aversion_p90=0.25,
    inventory_holding_usd_per_t_per_period=1.5,
    max_shipments_per_period=2,
    allow_lightening=True,
    vessel_classes=None,
    assumptions=None,
    time_limit_seconds=10.0,
    enforce_lead_time=False,
    trading_days_per_period=20,
    in_transit_arrivals_t=None,
):
    """Solve a single-stage risk-weighted multi-period procurement MILP with CBC.

    Shipment counts and ending inventories are shared across deterministic
    p10/p50/p90 BDI bands; there are no second-stage recourse variables. The
    objective is ``(1 - risk_aversion_p90) * E[cost] + risk_aversion_p90 *
    cost_p90`` where each scenario cost includes voyage freight plus holding
    cost.
    """
    weights = _validate_scenario_weights(scenario_weights)
    risk_aversion_p90 = _validate_risk_aversion_p90(risk_aversion_p90)

    origin_list = _validate_name_sequence(origin_ports, "origin_ports")
    if not isinstance(dest_port, str) or not dest_port:
        raise ValueError("dest_port must be a non-empty string")
    demand_t = _validate_series(period_demand_t, "period_demand_t")
    scenarios_bdi = _validate_period_bdi_scenarios(
        period_bdi_scenarios, len(demand_t)
    )
    enforce_lead_time = _validate_bool(
        enforce_lead_time, "enforce_lead_time"
    )
    trading_days_per_period = _validate_positive_int(
        trading_days_per_period, "trading_days_per_period"
    )
    in_transit_arrivals = _validate_in_transit_arrivals(
        in_transit_arrivals_t, len(demand_t)
    )
    initial_inventory_t = _validate_nonnegative_number(
        initial_inventory_t, "initial_inventory_t"
    )
    safety_stock_t = _validate_nonnegative_number(
        safety_stock_t, "safety_stock_t"
    )
    max_inventory_t = _validate_nonnegative_number(
        max_inventory_t, "max_inventory_t"
    )
    if safety_stock_t > max_inventory_t:
        raise ValueError(
            "safety_stock_t must be less than or equal to max_inventory_t"
        )
    holding_cost = _validate_nonnegative_number(
        inventory_holding_usd_per_t_per_period,
        "inventory_holding_usd_per_t_per_period",
    )
    if (
        isinstance(max_shipments_per_period, bool)
        or not isinstance(max_shipments_per_period, int)
        or max_shipments_per_period < 0
    ):
        raise ValueError(
            "max_shipments_per_period must be a non-negative integer"
        )
    time_limit_seconds = _validate_positive_number(
        time_limit_seconds, "time_limit_seconds"
    )
    if vessel_classes is not None:
        vessel_classes = _validate_name_sequence(
            vessel_classes, "vessel_classes"
        )
    if assumptions is None:
        assumptions = load_optimizer_assumptions()
    else:
        assumptions = _validate_assumptions(assumptions)

    options = generate_shipment_options(
        origin_list,
        dest_port,
        assumptions,
        allow_lightening=allow_lightening,
        vessel_classes=vessel_classes,
    )
    scenario_costs_matrix, scenario_demurrage_matrix = (
        _evaluate_scenario_option_costs(options, scenarios_bdi, assumptions)
    )
    total_days_by_option = _evaluate_option_total_days(
        options, assumptions
    )
    lead_periods = _compute_lead_periods(
        total_days_by_option,
        enforce_lead_time,
        _period_calendar_days(trading_days_per_period),
    )

    period_count = len(demand_t)
    solver = pywraplp.Solver.CreateSolver("CBC")
    if solver is None:
        raise RuntimeError("OR-Tools CBC solver backend is not available")
    time_limit_ms = max(
        1, int(round(time_limit_seconds * MS_PER_SECOND))
    )
    solver.SetTimeLimit(time_limit_ms)

    objective = solver.Objective()
    objective.SetMinimization()

    inventory_vars = []
    for t in range(period_count):
        inventory_var = solver.NumVar(
            safety_stock_t,
            max_inventory_t,
            f"inventory_{t}",
        )
        inventory_vars.append(inventory_var)
        # Holding cost is scenario-invariant and therefore retains its own
        # coefficient regardless of risk_aversion_p90.
        objective.SetCoefficient(inventory_var, holding_cost)

    shipment_vars = {}
    for k in range(len(options)):
        for t in range(period_count):
            upper_bound = (
                float(max_shipments_per_period)
                if t + lead_periods[k] < period_count
                else 0.0
            )
            shipment_var = solver.IntVar(
                0.0,
                upper_bound,
                f"shipments_{k}_{t}",
            )
            shipment_vars[(k, t)] = shipment_var
            scenario_values = {
                name: scenario_costs_matrix[name][k][t]
                for name in SCENARIO_NAMES
            }
            expected_voyage_cost = _weighted_scenario_value(
                scenario_values, weights
            )
            objective_coefficient = (
                (1.0 - risk_aversion_p90) * expected_voyage_cost
                + risk_aversion_p90 * scenario_values["p90"]
            )
            objective.SetCoefficient(shipment_var, objective_coefficient)

    for t in range(period_count):
        rhs = (
            (initial_inventory_t if t == 0 else 0.0)
            + in_transit_arrivals[t]
            - demand_t[t]
        )
        balance = solver.Constraint(rhs, rhs)
        balance.SetCoefficient(inventory_vars[t], 1.0)
        if t > 0:
            balance.SetCoefficient(inventory_vars[t - 1], -1.0)
        for k, option in enumerate(options):
            charter_period = t - lead_periods[k]
            if 0 <= charter_period < period_count:
                balance.SetCoefficient(
                    shipment_vars[(k, charter_period)],
                    -float(option["cargo_t"]),
                )

    if options:
        for t in range(period_count):
            cadence = solver.Constraint(
                0.0, float(max_shipments_per_period)
            )
            for k in range(len(options)):
                cadence.SetCoefficient(shipment_vars[(k, t)], 1.0)

    num_variables = int(solver.NumVariables())
    num_constraints = int(solver.NumConstraints())
    solve_start = time.perf_counter()
    status_code = solver.Solve()
    solve_time_seconds = time.perf_counter() - solve_start
    solver_stats = {
        "num_variables": num_variables,
        "num_constraints": num_constraints,
        "solve_time_seconds": float(solve_time_seconds),
    }
    status = _status_name(status_code)

    if status not in SOLVED_STATUSES:
        return _empty_stochastic_result(
            status,
            weights,
            risk_aversion_p90,
            solver_stats,
            enforce_lead_time=enforce_lead_time,
            total_in_transit_t=float(sum(in_transit_arrivals)),
        )

    counts = {}
    for k in range(len(options)):
        for t in range(period_count):
            value = shipment_vars[(k, t)].solution_value()
            rounded = int(round(value))
            if abs(value - rounded) > 1e-5:
                raise RuntimeError(
                    f"Non-integral MILP shipment count for option {k}, period {t}"
                )
            if rounded < 0 or rounded > max_shipments_per_period:
                raise RuntimeError(
                    f"MILP shipment count out of bounds for option {k}, period {t}"
                )
            counts[(k, t)] = rounded

    schedule = []
    scheduled_arrivals_by_period = [0.0] * period_count
    scenario_freight = {name: 0.0 for name in SCENARIO_NAMES}
    scenario_demurrage = {name: 0.0 for name in SCENARIO_NAMES}
    for t in range(period_count):
        for k, option in enumerate(options):
            count = counts[(k, t)]
            if count == 0:
                continue
            arrival_period = t + lead_periods[k]
            if arrival_period >= period_count:
                raise RuntimeError(
                    "MILP scheduled a voyage arriving past the planning horizon"
                )
            voyage_costs_by_scenario = {
                name: float(scenario_costs_matrix[name][k][t])
                for name in SCENARIO_NAMES
            }
            demurrage_by_scenario = {
                name: float(scenario_demurrage_matrix[name][k][t])
                for name in SCENARIO_NAMES
            }
            expected_voyage_cost = _weighted_scenario_value(
                voyage_costs_by_scenario, weights
            )
            expected_demurrage_cost = _weighted_scenario_value(
                demurrage_by_scenario, weights
            )
            expected_line_cost = expected_voyage_cost * count
            row = {
                "period": t,
                "charter_period": t,
                "arrival_period": arrival_period,
                "lead_periods": lead_periods[k],
                "voyage_total_days": round(
                    total_days_by_option[k], 2
                ),
                "origin": option["origin_port"],
                "dest": option["dest_port"],
                "vessel_class": option["vessel_class"],
                "voyage_type": option["voyage_type"],
                "count": count,
                "cargo_t": float(option["cargo_t"]),
                "lighten_cargo_t": float(option["lighten_cargo_t"]),
                "remaining_cargo_t": float(option["remaining_cargo_t"]),
                "voyage_cost_usd": float(expected_voyage_cost),
                "line_cost_usd": float(expected_line_cost),
                "expected_voyage_cost_usd": float(expected_voyage_cost),
                "expected_line_cost_usd": float(expected_line_cost),
                "scenario_voyage_costs_usd": voyage_costs_by_scenario,
                "scenario_line_costs_usd": {
                    name: voyage_costs_by_scenario[name] * count
                    for name in SCENARIO_NAMES
                },
                "demurrage_cost_usd": float(expected_demurrage_cost),
                "expected_demurrage_cost_usd": float(
                    expected_demurrage_cost
                ),
                "expected_line_demurrage_usd": float(
                    expected_demurrage_cost * count
                ),
                "scenario_demurrage_costs_usd": demurrage_by_scenario,
                "scenario_line_demurrage_costs_usd": {
                    name: demurrage_by_scenario[name] * count
                    for name in SCENARIO_NAMES
                },
            }
            if option["voyage_type"] == "two_port_lightening":
                row["primary_deep_port"] = option["primary_deep_port"]
            schedule.append(row)
            scheduled_arrivals_by_period[arrival_period] += (
                count * float(option["cargo_t"])
            )
            for name in SCENARIO_NAMES:
                scenario_freight[name] += (
                    voyage_costs_by_scenario[name] * count
                )
                scenario_demurrage[name] += (
                    demurrage_by_scenario[name] * count
                )

    inventory_trajectory = []
    holding_cost_usd = 0.0
    previous_inventory_t = initial_inventory_t
    for t in range(period_count):
        scheduled_arrivals_t = scheduled_arrivals_by_period[t]
        in_transit_arrivals_t_value = in_transit_arrivals[t]
        delivered_t = (
            scheduled_arrivals_t + in_transit_arrivals_t_value
        )
        ending_inventory_t = (
            previous_inventory_t + delivered_t - demand_t[t]
        )
        solver_inventory_t = inventory_vars[t].solution_value()
        if abs(solver_inventory_t - ending_inventory_t) > 1e-4 * max(
            1.0, abs(ending_inventory_t)
        ):
            raise RuntimeError(
                f"MILP inventory balance mismatch at period {t}"
            )
        if (
            ending_inventory_t < safety_stock_t - 1e-6
            or ending_inventory_t > max_inventory_t + 1e-6
        ):
            raise RuntimeError(
                f"MILP inventory bounds violation at period {t}"
            )
        inventory_trajectory.append(
            {
                "period": t,
                "demand_t": float(demand_t[t]),
                "scheduled_arrivals_t": float(scheduled_arrivals_t),
                "in_transit_arrivals_t": float(
                    in_transit_arrivals_t_value
                ),
                "delivered_t": float(delivered_t),
                "ending_inventory_t": float(ending_inventory_t),
            }
        )
        holding_cost_usd += holding_cost * ending_inventory_t
        previous_inventory_t = ending_inventory_t

    total_delivered_t = float(sum(scheduled_arrivals_by_period))
    scenario_costs = {}
    for name in SCENARIO_NAMES:
        total_scenario_cost = (
            scenario_freight[name] + holding_cost_usd
        )
        scenario_costs[name] = {
            "freight_cost_usd": float(scenario_freight[name]),
            "holding_cost_usd": float(holding_cost_usd),
            "demurrage_cost_usd": float(scenario_demurrage[name]),
            "total_cost_usd": float(total_scenario_cost),
            "blended_usd_per_t": (
                float(total_scenario_cost / total_delivered_t)
                if total_delivered_t > 0.0
                else None
            ),
        }

    scenario_totals = {
        name: scenario_costs[name]["total_cost_usd"]
        for name in SCENARIO_NAMES
    }
    scenario_freight_expected = {
        name: scenario_costs[name]["freight_cost_usd"]
        for name in SCENARIO_NAMES
    }
    scenario_demurrage_expected = {
        name: scenario_costs[name]["demurrage_cost_usd"]
        for name in SCENARIO_NAMES
    }
    expected_cost_usd = _weighted_scenario_value(
        scenario_totals, weights
    )
    expected_freight_cost_usd = _weighted_scenario_value(
        scenario_freight_expected, weights
    )
    expected_demurrage_cost_usd = _weighted_scenario_value(
        scenario_demurrage_expected, weights
    )
    objective_usd = (
        (1.0 - risk_aversion_p90) * expected_cost_usd
        + risk_aversion_p90 * scenario_totals["p90"]
    )
    solver_objective = solver.Objective().Value()
    if abs(solver_objective - objective_usd) > 1e-4 * max(
        1.0, abs(objective_usd)
    ):
        raise RuntimeError(
            "Stochastic MILP objective and extracted schedules disagree"
        )
    expected_blended_usd_per_t = (
        float(expected_cost_usd / total_delivered_t)
        if total_delivered_t > 0.0
        else None
    )

    return {
        "status": status,
        "cost_basis": COST_BASIS,
        "risk_aversion_p90": float(risk_aversion_p90),
        "scenario_weights": dict(weights),
        "objective_usd": float(objective_usd),
        "expected_cost_usd": float(expected_cost_usd),
        "expected_freight_cost_usd": float(expected_freight_cost_usd),
        "holding_cost_usd": float(holding_cost_usd),
        "expected_demurrage_cost_usd": float(expected_demurrage_cost_usd),
        "total_delivered_t": total_delivered_t,
        "total_in_transit_t": float(sum(in_transit_arrivals)),
        "expected_blended_usd_per_t": expected_blended_usd_per_t,
        "enforce_lead_time": bool(enforce_lead_time),
        "scenario_costs": scenario_costs,
        "schedule": schedule,
        "inventory_trajectory": inventory_trajectory,
        "solver_stats": solver_stats,
    }


def _savings_pct(savings_usd, baseline_cost_usd):
    if baseline_cost_usd == 0.0:
        return None
    return float(savings_usd / baseline_cost_usd * 100.0)


def compare_optimizer_vs_baseline(
    origin_ports,
    dest_port,
    period_demand_t,
    period_bdi_scenarios,
    initial_inventory_t,
    safety_stock_t,
    max_inventory_t,
    scenario_weights=None,
    risk_aversion_p90=0.25,
    inventory_holding_usd_per_t_per_period=1.5,
    max_shipments_per_period=2,
    baseline_vessel_classes=("Panamax",),
    vessel_classes=None,
    assumptions=None,
    time_limit_seconds=10.0,
    enforce_lead_time=False,
    trading_days_per_period=20,
    in_transit_arrivals_t=None,
):
    """Compare full optimizer against a rigid direct-only Panamax baseline.

    ``demurrage_delta_usd`` is
    ``optimizer.expected_demurrage_cost_usd - baseline.expected_demurrage_cost_usd``.
    Savings fields are ``baseline - optimizer``; all cost deltas/savings are
    ``None`` whenever either side is not solved.
    """
    baseline_classes = _validate_name_sequence(
        baseline_vessel_classes, "baseline_vessel_classes"
    )
    if in_transit_arrivals_t is not None and not isinstance(
        in_transit_arrivals_t, (str, bytes)
    ):
        try:
            in_transit_arrivals_t = list(in_transit_arrivals_t)
        except TypeError:
            pass
    shared_kwargs = {
        "origin_ports": origin_ports,
        "dest_port": dest_port,
        "period_demand_t": period_demand_t,
        "period_bdi_scenarios": period_bdi_scenarios,
        "initial_inventory_t": initial_inventory_t,
        "safety_stock_t": safety_stock_t,
        "max_inventory_t": max_inventory_t,
        "scenario_weights": scenario_weights,
        "risk_aversion_p90": risk_aversion_p90,
        "inventory_holding_usd_per_t_per_period": (
            inventory_holding_usd_per_t_per_period
        ),
        "max_shipments_per_period": max_shipments_per_period,
        "assumptions": assumptions,
        "time_limit_seconds": time_limit_seconds,
        "enforce_lead_time": enforce_lead_time,
        "trading_days_per_period": trading_days_per_period,
        "in_transit_arrivals_t": in_transit_arrivals_t,
    }
    optimizer_result = solve_stochastic_procurement_milp(
        **shared_kwargs,
        allow_lightening=True,
        vessel_classes=vessel_classes,
    )
    baseline_result = solve_stochastic_procurement_milp(
        **shared_kwargs,
        allow_lightening=False,
        vessel_classes=baseline_classes,
    )

    optimizer_solved = optimizer_result["status"] in SOLVED_STATUSES
    baseline_solved = baseline_result["status"] in SOLVED_STATUSES
    feasibility_unlocked = bool(optimizer_solved and not baseline_solved)

    if optimizer_solved and baseline_solved:
        baseline_expected = baseline_result["expected_cost_usd"]
        optimizer_expected = optimizer_result["expected_cost_usd"]
        expected_savings = baseline_expected - optimizer_expected
        baseline_p90 = baseline_result["scenario_costs"]["p90"][
            "total_cost_usd"
        ]
        optimizer_p90 = optimizer_result["scenario_costs"]["p90"][
            "total_cost_usd"
        ]
        p90_savings = baseline_p90 - optimizer_p90
        comparison_costs = {
            "expected_cost_savings_usd": float(expected_savings),
            "expected_cost_savings_pct": _savings_pct(
                expected_savings, baseline_expected
            ),
            "p90_cost_savings_usd": float(p90_savings),
            "p90_cost_savings_pct": _savings_pct(
                p90_savings, baseline_p90
            ),
            "demurrage_delta_usd": float(
                optimizer_result["expected_demurrage_cost_usd"]
                - baseline_result["expected_demurrage_cost_usd"]
            ),
        }
    else:
        comparison_costs = {
            "expected_cost_savings_usd": None,
            "expected_cost_savings_pct": None,
            "p90_cost_savings_usd": None,
            "p90_cost_savings_pct": None,
            "demurrage_delta_usd": None,
        }

    comparison = {
        "optimizer_status": optimizer_result["status"],
        "baseline_status": baseline_result["status"],
        "feasibility_unlocked": feasibility_unlocked,
        **comparison_costs,
    }
    return {
        "optimizer": optimizer_result,
        "baseline": baseline_result,
        "comparison": comparison,
    }


def _format_usd(value):
    if value is None:
        return "N/A"
    return f"${value:,.2f}"


def _format_pct(value):
    if value is None:
        return "N/A"
    return f"{value:,.2f}%"


def main():
    from backend.forecasting.forecast import get_forecast

    forecast_rows = get_forecast("bdi", horizon_days=60)
    periods = aggregate_forecast_to_periods(
        forecast_rows, n_periods=3, trading_days_per_period=20
    )
    print("Stage 2 BDI forecast aggregated to 3 periods x 20 trading days")
    print(
        f"{'Period':<8}{'Date range':<25}{'p10':>10}"
        f"{'p50':>10}{'p90':>10}"
    )
    for date_range in periods["period_date_ranges"]:
        period = date_range["period"]
        date_label = f"{date_range['start_ds']} to {date_range['end_ds']}"
        print(
            f"{period:<8}{date_label:<25}"
            f"{periods['p10'][period]:>10.2f}"
            f"{periods['p50'][period]:>10.2f}"
            f"{periods['p90'][period]:>10.2f}"
        )

    period_bdi_scenarios = {
        "p10": periods["p10"],
        "p50": periods["p50"],
        "p90": periods["p90"],
    }
    demo_cases = (
        (
            "Paradip",
            [70000.0, 70000.0, 70000.0],
            200000.0,
        ),
        (
            "Haldia",
            [40000.0, 40000.0, 40000.0],
            150000.0,
        ),
    )
    for dest_port, demand_t, max_inventory_t in demo_cases:
        result = compare_optimizer_vs_baseline(
            origin_ports=("Newcastle (Australia)",),
            dest_port=dest_port,
            period_demand_t=demand_t,
            period_bdi_scenarios=period_bdi_scenarios,
            initial_inventory_t=10000.0,
            safety_stock_t=5000.0,
            max_inventory_t=max_inventory_t,
            risk_aversion_p90=0.25,
            inventory_holding_usd_per_t_per_period=1.5,
            max_shipments_per_period=2,
        )
        optimizer = result["optimizer"]
        baseline = result["baseline"]
        comparison = result["comparison"]
        print()
        print(
            f"=== {dest_port}: optimizer vs Panamax direct-only baseline ==="
        )
        print(f"{'Metric':<38}{'Optimizer':<20}{'Baseline':<20}")
        print(
            f"{'Status':<38}{optimizer['status']:<20}"
            f"{baseline['status']:<20}"
        )
        print(
            f"{'Expected cost (USD)':<38}"
            f"{_format_usd(optimizer['expected_cost_usd']):<20}"
            f"{_format_usd(baseline['expected_cost_usd']):<20}"
        )
        print(
            f"{'p90 cost (USD)':<38}"
            f"{_format_usd(optimizer['scenario_costs']['p90']['total_cost_usd']):<20}"
            f"{_format_usd(baseline['scenario_costs']['p90']['total_cost_usd']):<20}"
        )
        print(
            f"{'Expected demurrage (USD)':<38}"
            f"{_format_usd(optimizer['expected_demurrage_cost_usd']):<20}"
            f"{_format_usd(baseline['expected_demurrage_cost_usd']):<20}"
        )
        print()
        print(
            "Feasibility unlocked: "
            f"{'YES' if comparison['feasibility_unlocked'] else 'NO'}"
        )
        print(
            "Expected cost savings: "
            f"{_format_usd(comparison['expected_cost_savings_usd'])} "
            f"({_format_pct(comparison['expected_cost_savings_pct'])})"
        )
        print(
            "p90 cost savings: "
            f"{_format_usd(comparison['p90_cost_savings_usd'])} "
            f"({_format_pct(comparison['p90_cost_savings_pct'])})"
        )
        print(
            "Demurrage delta (optimizer - baseline): "
            f"{_format_usd(comparison['demurrage_delta_usd'])}"
        )


if __name__ == "__main__":
    main()
