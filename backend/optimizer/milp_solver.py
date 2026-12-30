"""Deterministic procurement MILP using OR-Tools CBC (S3.2).

All voyage feasibility checks and voyage cost calculations are delegated to
``backend.optimizer.voyage_model`` (S3.1). This module adds candidate-option
generation, the multi-period shipment/inventory MILP, and structured output
extraction; it does not duplicate voyage physics or cost formulas.
"""

import math
import time

from ortools.linear_solver import pywraplp

from backend.optimizer.voyage_model import (
    COST_BASIS,
    estimate_direct_voyage,
    estimate_two_port_lightening_voyage,
    load_optimizer_assumptions,
)
from backend.vessel_recommender.recommend import load_reference_data

MS_PER_SECOND = 1000
DEFAULT_LIGHTEN_FRACTIONS = (0.25, 0.35, 0.50)
SOLVED_STATUSES = ("OPTIMAL", "FEASIBLE")


def _validate_nonnegative_number(value, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{name} must be a non-negative finite number")
    return float(value)


def _validate_positive_number(value, name):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be a positive finite number")
    return float(value)


def _validate_bool(value, name):
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean")
    return value


def _validate_positive_int(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _validate_in_transit_arrivals(in_transit_arrivals_t, period_count):
    if in_transit_arrivals_t is None:
        return [0.0] * period_count
    if isinstance(in_transit_arrivals_t, (str, bytes)):
        raise ValueError("in_transit_arrivals_t must be a numeric sequence")
    try:
        items = list(in_transit_arrivals_t)
    except TypeError as exc:
        raise ValueError(
            "in_transit_arrivals_t must be a numeric sequence"
        ) from exc
    if len(items) != period_count:
        raise ValueError(
            "in_transit_arrivals_t must match the length of period_demand_t"
        )
    return [
        _validate_nonnegative_number(
            item, f"in_transit_arrivals_t[{index}]"
        )
        for index, item in enumerate(items)
    ]


def _period_calendar_days(trading_days_per_period):
    return trading_days_per_period * 7.0 / 5.0


def _compute_lead_periods(
    total_days_by_option, enforce_lead_time, period_calendar_days
):
    if not enforce_lead_time:
        return [0] * len(total_days_by_option)
    return [
        max(1, int(math.ceil(total_days / period_calendar_days)))
        for total_days in total_days_by_option
    ]


def _validate_name_sequence(values, name):
    if isinstance(values, (str, bytes)) or values is None:
        raise ValueError(f"{name} must be a non-empty sequence of strings")
    try:
        items = list(values)
    except TypeError as exc:
        raise ValueError(
            f"{name} must be a non-empty sequence of strings"
        ) from exc
    if not items:
        raise ValueError(f"{name} must not be empty")
    for index, item in enumerate(items):
        if not isinstance(item, str) or not item:
            raise ValueError(
                f"{name}[{index}] must be a non-empty string"
            )
    return items


def _validate_series(values, name):
    if isinstance(values, (str, bytes)) or values is None:
        raise ValueError(f"{name} must be a non-empty numeric sequence")
    try:
        items = list(values)
    except TypeError as exc:
        raise ValueError(
            f"{name} must be a non-empty numeric sequence"
        ) from exc
    if not items:
        raise ValueError(f"{name} must not be empty")
    return [
        _validate_nonnegative_number(item, f"{name}[{index}]")
        for index, item in enumerate(items)
    ]


def _validate_lighten_fractions(lighten_fractions):
    if isinstance(lighten_fractions, (str, bytes)) or lighten_fractions is None:
        raise ValueError(
            "lighten_fractions must be a non-empty sequence of fractions"
        )
    try:
        fractions = list(lighten_fractions)
    except TypeError as exc:
        raise ValueError(
            "lighten_fractions must be a non-empty sequence of fractions"
        ) from exc
    if not fractions:
        raise ValueError("lighten_fractions must not be empty")
    validated = []
    for index, fraction in enumerate(fractions):
        if (
            isinstance(fraction, bool)
            or not isinstance(fraction, (int, float))
            or not math.isfinite(fraction)
            or not 0.0 < fraction < 1.0
        ):
            raise ValueError(
                f"lighten_fractions[{index}] must be strictly between 0 and 1"
            )
        validated.append(float(fraction))
    return validated


def _validate_assumptions(assumptions):
    if not isinstance(assumptions, dict):
        raise ValueError("assumptions must be a dictionary")
    return assumptions


def _resolve_vessel_classes(vessel_classes, vessel_specs):
    if vessel_classes is None:
        return list(vessel_specs.keys())
    classes = _validate_name_sequence(vessel_classes, "vessel_classes")
    for vessel_class in classes:
        if vessel_class not in vessel_specs:
            raise ValueError(f"Unknown vessel class '{vessel_class}'")
    return classes


def _parcel_grid(vessel_spec):
    """Build a deterministic, deduplicated dwt_min/midpoint/dwt_max grid."""
    dwt_min = float(vessel_spec["dwt_min"])
    dwt_max = float(vessel_spec["dwt_max"])
    midpoint = (dwt_min + dwt_max) / 2.0
    grid = []
    for cargo_t in (dwt_min, midpoint, dwt_max):
        if cargo_t not in grid:
            grid.append(cargo_t)
    return grid


def generate_shipment_options(
    origin_ports,
    dest_port,
    assumptions,
    allow_lightening=True,
    vessel_classes=None,
    lighten_fractions=DEFAULT_LIGHTEN_FRACTIONS,
):
    """Generate deterministic feasible direct and two-port lightening options.

    Feasibility is evaluated through S3.1 voyage_model functions at BDI 0.0;
    BDI-dependent costs are evaluated per period in the MILP solver so no
    cost formulas are duplicated here.
    """
    origin_list = _validate_name_sequence(origin_ports, "origin_ports")
    if not isinstance(dest_port, str) or not dest_port:
        raise ValueError("dest_port must be a non-empty string")
    assumptions = _validate_assumptions(assumptions)
    fractions = _validate_lighten_fractions(lighten_fractions)
    vessel_specs, _, _ = load_reference_data()
    classes = _resolve_vessel_classes(vessel_classes, vessel_specs)

    options = []

    # Direct voyages: origin -> destination for the deterministic parcel grid.
    for origin_port in origin_list:
        for vessel_class in classes:
            for cargo_t in _parcel_grid(vessel_specs[vessel_class]):
                voyage = estimate_direct_voyage(
                    origin_port,
                    dest_port,
                    vessel_class,
                    cargo_t,
                    0.0,
                    assumptions,
                )
                if voyage["feasible"]:
                    options.append(
                        {
                            "voyage_type": "direct",
                            "origin_port": origin_port,
                            "dest_port": dest_port,
                            "vessel_class": vessel_class,
                            "cargo_t": float(voyage["cargo_t"]),
                            "lighten_cargo_t": 0.0,
                            "remaining_cargo_t": float(voyage["cargo_t"]),
                        }
                    )

    if allow_lightening:
        pairs = assumptions.get("two_port_lightening_pairs", [])
        if not isinstance(pairs, list):
            raise ValueError(
                "two_port_lightening_pairs must be a list in assumptions"
            )
        for origin_port in origin_list:
            for vessel_class in classes:
                for pair in pairs:
                    if not isinstance(pair, dict):
                        raise ValueError(
                            "Each two-port lightening pair must be a dictionary"
                        )
                    if pair.get("final_shallow_port") != dest_port:
                        continue
                    primary_deep_port = pair.get("primary_deep_port")
                    if not isinstance(primary_deep_port, str) or not primary_deep_port:
                        raise ValueError(
                            "Two-port lightening pair missing primary_deep_port"
                        )
                    if primary_deep_port == origin_port:
                        # No leg 1 exists when the origin is the deep port.
                        continue
                    for total_cargo_t in _parcel_grid(vessel_specs[vessel_class]):
                        for fraction in fractions:
                            lighten_cargo_t = total_cargo_t * fraction
                            voyage = estimate_two_port_lightening_voyage(
                                origin_port,
                                primary_deep_port,
                                dest_port,
                                vessel_class,
                                total_cargo_t,
                                lighten_cargo_t,
                                0.0,
                                assumptions,
                            )
                            if voyage["feasible"]:
                                options.append(
                                    {
                                        "voyage_type": "two_port_lightening",
                                        "origin_port": origin_port,
                                        "dest_port": dest_port,
                                        "primary_deep_port": primary_deep_port,
                                        "vessel_class": vessel_class,
                                        "cargo_t": float(voyage["total_cargo_t"]),
                                        "lighten_cargo_t": float(
                                            voyage["lighten_cargo_t"]
                                        ),
                                        "remaining_cargo_t": float(
                                            voyage["remaining_cargo_t"]
                                        ),
                                    }
                                )

    return options


def _status_name(status_code):
    for name in (
        "OPTIMAL",
        "FEASIBLE",
        "INFEASIBLE",
        "UNBOUNDED",
        "ABNORMAL",
        "NOT_SOLVED",
        "MODEL_INVALID",
    ):
        value = getattr(pywraplp.Solver, name, None)
        if value is not None and status_code == value:
            return name
    return "UNKNOWN"


def _empty_result(
    status,
    solver_stats,
    enforce_lead_time=False,
    total_in_transit_t=0.0,
):
    return {
        "status": status,
        "cost_basis": COST_BASIS,
        "total_cost_usd": None,
        "freight_cost_usd": None,
        "holding_cost_usd": None,
        "total_delivered_t": None,
        "total_in_transit_t": float(total_in_transit_t),
        "blended_usd_per_t": None,
        "enforce_lead_time": bool(enforce_lead_time),
        "schedule": [],
        "inventory_trajectory": [],
        "solver_stats": solver_stats,
    }


def evaluate_option_voyage(option, bdi_index_points, assumptions):
    """Evaluate one shipment option with the S3.1 voyage cost model."""
    if option["voyage_type"] == "direct":
        voyage = estimate_direct_voyage(
            option["origin_port"],
            option["dest_port"],
            option["vessel_class"],
            option["cargo_t"],
            bdi_index_points,
            assumptions,
        )
    else:
        voyage = estimate_two_port_lightening_voyage(
            option["origin_port"],
            option["primary_deep_port"],
            option["dest_port"],
            option["vessel_class"],
            option["cargo_t"],
            option["lighten_cargo_t"],
            bdi_index_points,
            assumptions,
        )
    if not voyage["feasible"] or voyage["total_cost_usd"] is None:
        raise RuntimeError(
            "Option feasibility changed when re-evaluating voyage cost"
        )
    return voyage


def _evaluate_option_costs(options, period_bdi, assumptions):
    costs = []
    for option in options:
        option_costs = []
        for bdi_index_points in period_bdi:
            voyage = evaluate_option_voyage(
                option, bdi_index_points, assumptions
            )
            option_costs.append(float(voyage["total_cost_usd"]))
        costs.append(option_costs)
    return costs


def _evaluate_option_total_days(options, assumptions):
    # Voyage total_days is BDI-independent; evaluate feasibility/cost fields
    # once per option at a fixed BDI to extract transit time.
    return [
        float(
            evaluate_option_voyage(option, 0.0, assumptions)["total_days"]
        )
        for option in options
    ]


def solve_procurement_milp(
    origin_ports,
    dest_port,
    period_demand_t,
    period_bdi,
    initial_inventory_t,
    safety_stock_t,
    max_inventory_t,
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
    """Solve deterministic multi-period procurement with CBC.

    For two-port lightening options, total owned cargo ``cargo_t`` (equal to
    ``total_cargo_t``) feeds the buyer's inventory balance; ``lighten_cargo_t``
    and ``remaining_cargo_t`` are reported separately in the schedule.
    """
    origin_list = _validate_name_sequence(origin_ports, "origin_ports")
    if not isinstance(dest_port, str) or not dest_port:
        raise ValueError("dest_port must be a non-empty string")
    demand_t = _validate_series(period_demand_t, "period_demand_t")
    bdi_points = _validate_series(period_bdi, "period_bdi")
    if len(demand_t) != len(bdi_points):
        raise ValueError(
            "period_demand_t and period_bdi must have the same length"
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
    costs = _evaluate_option_costs(options, bdi_points, assumptions)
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
            objective.SetCoefficient(shipment_var, costs[k][t])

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
        return _empty_result(
            status,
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
    freight_cost_usd = 0.0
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
            voyage_cost_usd = costs[k][t]
            line_cost_usd = voyage_cost_usd * count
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
                "voyage_cost_usd": float(voyage_cost_usd),
                "line_cost_usd": float(line_cost_usd),
            }
            if option["voyage_type"] == "two_port_lightening":
                row["primary_deep_port"] = option["primary_deep_port"]
            schedule.append(row)
            scheduled_arrivals_by_period[arrival_period] += (
                count * float(option["cargo_t"])
            )
            freight_cost_usd += line_cost_usd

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
    total_cost_usd = float(freight_cost_usd + holding_cost_usd)
    solver_objective = solver.Objective().Value()
    if abs(solver_objective - total_cost_usd) > 1e-4 * max(
        1.0, abs(total_cost_usd)
    ):
        raise RuntimeError("MILP objective and extracted schedules disagree")
    blended_usd_per_t = (
        total_cost_usd / total_delivered_t
        if total_delivered_t > 0.0
        else None
    )

    return {
        "status": status,
        "cost_basis": COST_BASIS,
        "total_cost_usd": total_cost_usd,
        "freight_cost_usd": float(freight_cost_usd),
        "holding_cost_usd": float(holding_cost_usd),
        "total_delivered_t": total_delivered_t,
        "total_in_transit_t": float(sum(in_transit_arrivals)),
        "blended_usd_per_t": blended_usd_per_t,
        "enforce_lead_time": bool(enforce_lead_time),
        "schedule": schedule,
        "inventory_trajectory": inventory_trajectory,
        "solver_stats": solver_stats,
    }
