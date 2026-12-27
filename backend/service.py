"""Streamlit-free facade for backend orchestration used by the frontend."""

import backend.forecasting.forecast as _forecast
import backend.optimizer.scenarios as _scenarios
import backend.optimizer.voyage_model as _voyage_model
import backend.rules.idle_time as _idle_time
import backend.vessel_recommender.recommend as _recommend


def get_forecast(vessel_class="bdi", horizon_days=90):
    """Return the existing forecast result without modification."""
    return _forecast.get_forecast(vessel_class, horizon_days)


def recommend_vessel(cargo_qty_tonnes, origin_port, dest_port, rate_lookup):
    """Return the existing vessel recommendations without modification."""
    return _recommend.recommend_vessel(
        cargo_qty_tonnes,
        origin_port,
        dest_port,
        rate_lookup,
    )


def check_idle_time_risk(recommended_vessel_spec, cargo_qty_tonnes, forecast_data):
    """Return the existing idle-time and contracting advice without modification."""
    return _idle_time.check_idle_time_risk(
        recommended_vessel_spec,
        cargo_qty_tonnes,
        forecast_data,
    )


def _normalize_name_sequence(values, name):
    if values is None or isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be a non-empty sequence of strings")
    try:
        items = list(values)
    except TypeError as exc:
        raise ValueError(
            f"{name} must be a non-empty sequence of strings"
        ) from exc
    if not items:
        raise ValueError(f"{name} must be a non-empty sequence of strings")
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{name} must contain non-empty strings")
    return items


def _deduplicate_origin_ports(origin_ports):
    origins = _normalize_name_sequence(origin_ports, "origin_ports")
    return list(dict.fromkeys(origins))


def _normalize_demand(period_demand_t):
    if period_demand_t is None or isinstance(period_demand_t, (str, bytes)):
        raise ValueError("period_demand_t must be a non-empty sequence")
    try:
        demand = list(period_demand_t)
    except TypeError as exc:
        raise ValueError(
            "period_demand_t must be a non-empty sequence"
        ) from exc
    if not demand:
        raise ValueError("period_demand_t must be a non-empty sequence")
    return demand


def _savings_pct(savings_usd, baseline_cost_usd):
    if baseline_cost_usd == 0.0:
        return None
    return float(savings_usd / baseline_cost_usd * 100.0)


def _build_comparison(optimizer_result, baseline_result):
    solved_statuses = _scenarios.SOLVED_STATUSES
    optimizer_solved = optimizer_result["status"] in solved_statuses
    baseline_solved = baseline_result["status"] in solved_statuses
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

    return {
        "optimizer_status": optimizer_result["status"],
        "baseline_status": baseline_result["status"],
        "feasibility_unlocked": feasibility_unlocked,
        **comparison_costs,
    }


def optimize_procurement_schedule(
    origin_ports,
    dest_port,
    period_demand_t,
    initial_inventory_t,
    safety_stock_t,
    max_inventory_t,
    trading_days_per_period=20,
    risk_aversion_p90=0.25,
    inventory_holding_usd_per_t_per_period=1.5,
    max_shipments_per_period=2,
    allow_lightening=True,
    vessel_classes=None,
    baseline_vessel_classes=("Panamax",),
    scenario_weights=None,
    time_limit_seconds=10.0,
):
    """Orchestrate Stage 2 forecast aggregation and S3.3 optimization."""
    origins = _deduplicate_origin_ports(origin_ports)
    demand_t = _normalize_demand(period_demand_t)
    if (
        isinstance(trading_days_per_period, bool)
        or not isinstance(trading_days_per_period, int)
        or trading_days_per_period <= 0
    ):
        raise ValueError("trading_days_per_period must be a positive integer")

    baseline_classes = _normalize_name_sequence(
        baseline_vessel_classes, "baseline_vessel_classes"
    )
    normalized_vessel_classes = (
        None
        if vessel_classes is None
        else _normalize_name_sequence(vessel_classes, "vessel_classes")
    )

    horizon_days = len(demand_t) * trading_days_per_period
    forecast_rows = _forecast.get_forecast("bdi", horizon_days)
    forecast_periods = _scenarios.aggregate_forecast_to_periods(
        forecast_rows,
        len(demand_t),
        trading_days_per_period,
    )
    period_bdi_scenarios = {
        name: forecast_periods[name] for name in ("p10", "p50", "p90")
    }

    solver_kwargs = {
        "origin_ports": origins,
        "dest_port": dest_port,
        "period_demand_t": demand_t,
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
        "assumptions": None,
        "time_limit_seconds": time_limit_seconds,
    }
    if allow_lightening:
        comparison_result = _scenarios.compare_optimizer_vs_baseline(
            **solver_kwargs,
            baseline_vessel_classes=baseline_classes,
            vessel_classes=normalized_vessel_classes,
        )
    else:
        optimizer_result = _scenarios.solve_stochastic_procurement_milp(
            **solver_kwargs,
            allow_lightening=False,
            vessel_classes=normalized_vessel_classes,
        )
        baseline_result = _scenarios.solve_stochastic_procurement_milp(
            **solver_kwargs,
            allow_lightening=False,
            vessel_classes=baseline_classes,
        )
        comparison_result = {
            "optimizer": optimizer_result,
            "baseline": baseline_result,
            "comparison": _build_comparison(
                optimizer_result, baseline_result
            ),
        }

    inputs = {
        "origin_ports": origins,
        "dest_port": dest_port,
        "period_demand_t": demand_t,
        "initial_inventory_t": initial_inventory_t,
        "safety_stock_t": safety_stock_t,
        "max_inventory_t": max_inventory_t,
        "trading_days_per_period": trading_days_per_period,
        "risk_aversion_p90": risk_aversion_p90,
        "inventory_holding_usd_per_t_per_period": (
            inventory_holding_usd_per_t_per_period
        ),
        "max_shipments_per_period": max_shipments_per_period,
        "allow_lightening": allow_lightening,
        "vessel_classes": normalized_vessel_classes,
        "baseline_vessel_classes": baseline_classes,
        "scenario_weights": dict(
            comparison_result["optimizer"]["scenario_weights"]
        ),
        "time_limit_seconds": time_limit_seconds,
    }
    return {
        "cost_basis": _voyage_model.COST_BASIS,
        "inputs": inputs,
        "forecast_periods": forecast_periods,
        "optimizer": comparison_result["optimizer"],
        "baseline": comparison_result["baseline"],
        "comparison": comparison_result["comparison"],
    }
