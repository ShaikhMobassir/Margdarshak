"""Streamlit-free facade for backend orchestration used by the frontend."""

import csv
import math
import os
from datetime import date

import backend.forecasting.forecast as _forecast
import backend.optimizer.scenarios as _scenarios
import backend.optimizer.voyage_model as _voyage_model
import backend.rules.idle_time as _idle_time
import backend.vessel_recommender.recommend as _recommend
from backend.rules.composite_risk import (
    compute_composite_risk,
    evaluate_idle_time_risk,
)
from backend.rules.fx_risk import compute_fx_risk
from backend.rules.market_timing import find_optimal_entry_window
from backend.rules.risk_flags import compute_risk_flags
from backend.rules.seasonal_risk import compute_seasonal_risk


RECOMMEND_COST_BASIS = "bdi_calibrated_scenario_assumptions_unverified"
RECOMMEND_RATE_SOURCE = (
    "BDI-calibrated assumption-based estimates from "
    "data/reference/optimizer_assumptions.json; not live charter quotes "
    "or Baltic sub-indices"
)


def _assumption_float(entry):
    if isinstance(entry, dict) and "value" in entry:
        return float(entry["value"])
    return float(entry)


def _apply_voyage_model_estimates(
    vessel_recommendations,
    cargo_qty_tonnes,
    origin,
    destination,
    avg_bdi,
    assumptions,
):
    """Unify recommendation economics with the optimizer voyage model."""
    for vessel in vessel_recommendations:
        vessel_class = vessel["vessel_class"]
        class_defaults = assumptions["class_operating_defaults"][vessel_class]
        speed_knots = _assumption_float(class_defaults["speed_knots"])
        vessel["speed_knots"] = speed_knots
        vessel["cost_basis"] = RECOMMEND_COST_BASIS
        vessel["rate_source"] = RECOMMEND_RATE_SOURCE

        estimate = _voyage_model.estimate_direct_voyage(
            origin,
            destination,
            vessel_class,
            cargo_qty_tonnes,
            avg_bdi,
            assumptions,
        )
        if estimate.get("distance_nm") is not None:
            vessel["distance_nm"] = estimate["distance_nm"]

        if estimate["feasible"]:
            vessel["sea_days"] = round(estimate["sea_days"], 1)
            vessel["voyage_days"] = round(estimate["sea_days"], 1)
            vessel["load_days"] = round(estimate["load_days"], 1)
            vessel["discharge_days"] = round(estimate["discharge_days"], 1)
            vessel["berth_days"] = round(estimate["port_days"], 1)
            vessel["congestion_days"] = round(
                estimate["congestion_days"], 1
            )
            vessel["total_voyage_days"] = round(estimate["total_days"], 1)
            vessel["daily_charter_rate"] = round(
                estimate["tce_usd_per_day"], 2
            )
            vessel["total_cost"] = round(estimate["total_cost_usd"], 2)
            vessel["rate_per_tonne"] = round(
                estimate["landed_freight_usd_per_t"], 2
            )
        else:
            vessel["daily_charter_rate"] = None
            vessel["total_cost"] = None
            vessel["rate_per_tonne"] = None
            for day_field in (
                "load_days",
                "discharge_days",
                "berth_days",
                "congestion_days",
            ):
                if vessel.get(day_field) is not None:
                    vessel[day_field] = round(
                        float(vessel[day_field]), 1
                    )
            adjusted_distance_nm = vessel.get("adjusted_distance_nm")
            if adjusted_distance_nm is not None and speed_knots:
                vessel["sea_days"] = round(
                    adjusted_distance_nm / (speed_knots * 24.0), 1
                )
                vessel["voyage_days"] = vessel["sea_days"]
            else:
                if vessel.get("sea_days") is not None:
                    vessel["sea_days"] = round(
                        float(vessel["sea_days"]), 1
                    )
                if vessel.get("voyage_days") is not None:
                    vessel["voyage_days"] = round(
                        float(vessel["voyage_days"]), 1
                    )
            vessel["total_voyage_days"] = round(
                float(vessel.get("sea_days") or 0.0)
                + float(vessel.get("berth_days") or 0.0)
                + float(vessel.get("congestion_days") or 0.0),
                1,
            )

    feasible_vessels = sorted(
        [v for v in vessel_recommendations if v["feasible"]],
        key=lambda v: (
            v["total_cost"] is None,
            v["total_cost"] if v["total_cost"] is not None else float("inf"),
        ),
    )
    infeasible_vessels = [
        v for v in vessel_recommendations if not v["feasible"]
    ]
    return feasible_vessels + infeasible_vessels


def _load_historical_bdi():
    """Load observed BDI prices oldest-to-newest from the processed CSV."""
    data_path = getattr(_forecast, "DATA_PATH", None)
    if not data_path:
        data_path = os.path.join(
            _forecast.PROJECT_ROOT, "data", "processed", "bdi_clean.csv"
        )
    if not os.path.exists(data_path):
        return None

    try:
        rows = []
        with open(data_path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            for raw_row in reader:
                row = {
                    str(key).strip().lower(): value
                    for key, value in raw_row.items()
                    if key is not None
                }
                date_value = row.get("date")
                bdi_value = row.get("bdi")
                try:
                    price = float(bdi_value)
                except (TypeError, ValueError):
                    continue
                if date_value and math.isfinite(price) and price > 0:
                    rows.append((str(date_value), price))
    except (OSError, csv.Error):
        return None

    if not rows:
        return None
    rows.sort(key=lambda item: item[0])
    return [price for _, price in rows]


def _using_synthetic_data():
    project_root = _forecast.PROJECT_ROOT
    candidate_paths = [
        os.path.join(
            project_root,
            "data",
            "raw",
            "Baltic_Dry_Index_Historical_Data.csv",
        ),
        os.path.join(
            project_root,
            "data",
            "raw",
            "Baltic Dry Index Historical Data.csv",
        ),
        os.path.join(project_root, "data", "processed", "bdi_clean.csv"),
    ]
    return not any(os.path.exists(path) for path in candidate_paths)


def load_reference_data():
    """Return vessel specs, origin ports, and destination ports."""
    return _recommend.load_reference_data()


def load_routes_data():
    """Return precomputed route distances and voyage metrics."""
    return _recommend.load_routes_data()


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


def _validate_custom_tce_usd_per_day(custom_tce_usd_per_day):
    if custom_tce_usd_per_day is None:
        return None
    if (
        isinstance(custom_tce_usd_per_day, bool)
        or not isinstance(custom_tce_usd_per_day, (int, float))
        or not math.isfinite(custom_tce_usd_per_day)
        or custom_tce_usd_per_day <= 0
    ):
        raise ValueError(
            "custom_tce_usd_per_day must be a positive finite number"
        )
    return float(custom_tce_usd_per_day)


def estimate_direct_voyage_scenarios(
    cargo_qty_tonnes,
    origin,
    destination,
    avg_bdi,
    custom_tce_usd_per_day=None,
):
    """Estimate direct voyage costs using scenario assumptions or a user TCE."""
    custom_tce = _validate_custom_tce_usd_per_day(custom_tce_usd_per_day)
    assumptions = _voyage_model.load_optimizer_assumptions()
    if custom_tce is None:
        cost_basis = _voyage_model.COST_BASIS
        cost_basis_label = "Scenario Est. (Unverified)"
    else:
        cost_basis = "user_tce_quote_with_scenario_voyage_assumptions"
        cost_basis_label = "User TCE + Scenario Ops"

    scenarios = {}
    for vessel_class in ("Handysize", "Supramax", "Panamax", "Capesize"):
        scenario = _voyage_model.estimate_direct_voyage(
            origin,
            destination,
            vessel_class,
            cargo_qty_tonnes,
            avg_bdi,
            assumptions,
        )
        scenario = dict(scenario)
        scenario["cost_basis"] = cost_basis
        if custom_tce is not None and scenario["feasible"]:
            charter_hire_usd = custom_tce * (
                scenario["sea_days"] + scenario["port_days"]
            )
            total_cost_usd = (
                charter_hire_usd
                + scenario["bunker_cost_usd"]
                + scenario["port_cost_usd"]
                + scenario["demurrage_cost_usd"]
            )
            scenario["tce_usd_per_day"] = custom_tce
            scenario["charter_hire_usd"] = charter_hire_usd
            scenario["total_cost_usd"] = total_cost_usd
            scenario["landed_freight_usd_per_t"] = (
                total_cost_usd / scenario["cargo_t"]
            )
        scenarios[vessel_class] = scenario

    return {
        "cost_basis": cost_basis,
        "cost_basis_label": cost_basis_label,
        "custom_tce_usd_per_day": custom_tce,
        "bdi_index_points": float(avg_bdi),
        "assumptions_source": "data/reference/optimizer_assumptions.json",
        "scenarios": scenarios,
    }


def check_idle_time_risk(recommended_vessel_spec, cargo_qty_tonnes, forecast_data):
    """Return the existing idle-time and contracting advice without modification."""
    return _idle_time.check_idle_time_risk(
        recommended_vessel_spec,
        cargo_qty_tonnes,
        forecast_data,
    )


def recommend_voyage(
    cargo_qty_tonnes,
    origin,
    destination,
    horizon_days=90,
):
    """Build the full recommendation response for a voyage request."""
    vessel_specs, origin_ports, dest_ports = load_reference_data()

    if origin not in origin_ports:
        raise ValueError(
            f"Origin port '{origin}' not found. Available overseas ports: "
            f"{list(origin_ports.keys())}"
        )
    if destination not in dest_ports:
        raise ValueError(
            f"Destination port '{destination}' not found. Available Indian ports: "
            f"{list(dest_ports.keys())}"
        )

    # Step 1: Get composite BDI forecast (used for the chart and as fallback).
    forecast_data = get_forecast("bdi", horizon_days)
    data_freshness = _forecast.get_data_freshness()

    # Step 2: Build per-vessel-class BDI-calibrated assumption rate lookup
    # via the optimizer voyage model (single source of truth for costs and
    # per-class speeds).
    assumptions = _voyage_model.load_optimizer_assumptions()
    sub_index_map = {
        "capesize": "bci",
        "panamax": "bpi",
        "supramax": "bsi",
        "handysize": "bhsi",
    }
    avg_bdi = sum(point["yhat"] for point in forecast_data) / len(forecast_data)
    avg_bdi_calibrated = round(avg_bdi, 2)
    bdi_tce_factor = _assumption_float(
        assumptions["bdi_to_blended_tce_usd_per_day_factor"]
    )
    rate_lookup_usd_per_day = {
        "bdi": round(avg_bdi_calibrated * bdi_tce_factor, 2),
    }
    sub_index_rates = {}

    for vessel_class, index_name in sub_index_map.items():
        try:
            sub_forecast = get_forecast(index_name, horizon_days)
            avg_sub = sum(point["yhat"] for point in sub_forecast) / len(
                sub_forecast
            )
            sub_index_rates[index_name.upper()] = round(avg_sub, 2)
        except FileNotFoundError:
            sub_index_rates[index_name.upper()] = None

    for vessel_class in ("Handysize", "Supramax", "Panamax", "Capesize"):
        rate_lookup_usd_per_day[vessel_class.lower()] = round(
            _voyage_model.bdi_to_class_tce_usd_per_day(
                avg_bdi_calibrated, vessel_class, assumptions
            )["tce_usd_per_day"],
            2,
        )

    # Step 3: Vessel recommendation using the unified voyage_model costs,
    # speeds, and transit durations.
    vessel_recommendations = recommend_vessel(
        cargo_qty_tonnes,
        origin,
        destination,
        rate_lookup_usd_per_day,
    )
    vessel_recommendations = _apply_voyage_model_estimates(
        vessel_recommendations,
        cargo_qty_tonnes,
        origin,
        destination,
        avg_bdi_calibrated,
        assumptions,
    )

    # Step 4: Idle-time flags for the top feasible vessel, if any.
    idle_time_flags = []
    feasible_vessels = [
        vessel for vessel in vessel_recommendations if vessel["feasible"]
    ]
    top_spec = None
    if feasible_vessels:
        top_spec = vessel_specs.get(feasible_vessels[0]["vessel_class"])
        if top_spec:
            idle_time_flags = check_idle_time_risk(
                top_spec,
                cargo_qty_tonnes,
                forecast_data,
            )

    # Step 5: Multi-criteria risk assessment and composite score.
    historical_bdi = _load_historical_bdi()
    market_risk = compute_risk_flags(
        forecast_data, historical_bdi=historical_bdi
    )
    forecast_start_date = (
        forecast_data[0]["ds"] if forecast_data else None
    )
    forecast_end_date = (
        forecast_data[-1]["ds"] if forecast_data else None
    )
    seasonal_risk = compute_seasonal_risk(
        destination,
        forecast_start_date,
        horizon_days,
        forecast_end_date=forecast_end_date,
    )
    fx_risk = compute_fx_risk()
    idle_risk = evaluate_idle_time_risk(
        idle_time_flags,
        cargo_qty_tonnes,
        top_spec,
    )
    composite_risk = compute_composite_risk(
        market_risk,
        seasonal_risk,
        fx_risk,
        idle_risk,
    )

    risk_analysis = {
        "overall_verdict": composite_risk["composite_tier"],
        "market_verdict": market_risk["overall_verdict"],
        "pct_days_flagged": market_risk["pct_days_flagged"],
        "peak_volatility": market_risk["peak_volatility"],
        "first_moderate_date": market_risk["first_moderate_date"],
        "volatility_trend": market_risk["volatility_trend"],
        "volatility_trend_slope": market_risk["volatility_trend_slope"],
        "volatility_basis": market_risk["volatility_basis"],
        "realized_volatility_30d_pct": market_risk[
            "realized_volatility_30d_pct"
        ],
        "realized_annualized_volatility_pct": market_risk[
            "realized_annualized_volatility_pct"
        ],
        "recommendation": composite_risk["recommendation"],
        "market_recommendation": market_risk["recommendation"],
        "daily_volatility": market_risk["daily_volatility"],
        "daily_flags": market_risk["daily_flags"],
        "composite_score": composite_risk["composite_score"],
        "composite_tier": composite_risk["composite_tier"],
        "headline_verdict": composite_risk["headline_verdict"],
        "nominal_weights": composite_risk["nominal_weights"],
        "effective_weights": composite_risk["effective_weights"],
        "weight_reallocated": composite_risk["weight_reallocated"],
        "disclosure": composite_risk["disclosure"],
        "criteria": composite_risk["criteria"],
        "market_risk": market_risk,
        "seasonal_risk": seasonal_risk,
        "fx_risk": fx_risk,
        "idle_risk": idle_risk,
    }

    first_vessel = vessel_recommendations[0] if vessel_recommendations else {}
    using_synthetic = _using_synthetic_data()
    forecast_engine = _forecast.get_model_engine("bdi")

    metadata = {
        "data_source": "synthetic" if using_synthetic else "real",
        "forecast_engine": forecast_engine,
        "horizon_days": horizon_days,
        "avg_bdi_forecast": avg_bdi_calibrated,
        "rate_lookup": rate_lookup_usd_per_day,
        "cost_basis": RECOMMEND_COST_BASIS,
        "cost_basis_label": (
            "BDI-Calibrated Assumption Estimate (Unverified, not live quotes)"
        ),
        "scenario_cost_basis": _voyage_model.COST_BASIS,
        "rate_source": RECOMMEND_RATE_SOURCE,
        "assumptions_source": "data/reference/optimizer_assumptions.json",
        "sub_index_averages": sub_index_rates,
        "route_type": "international",
        "origin_country": origin_ports[origin].get("country", "Unknown"),
        "route_distance_nm": first_vessel.get("distance_nm"),
        "route_adjusted_distance_nm": first_vessel.get(
            "adjusted_distance_nm"
        ),
        "route_adjustment_factor": first_vessel.get(
            "adjustment_factor", 1.10
        ),
        "route_speed_knots": first_vessel.get("speed_knots"),
        "route_sea_days": first_vessel.get("sea_days"),
        "berth_days": first_vessel.get("berth_days"),
        "congestion_days": first_vessel.get("congestion_days"),
        "total_voyage_days": first_vessel.get("total_voyage_days"),
        "destination_max_vessel_dwt": dest_ports[destination].get(
            "max_vessel_dwt"
        ),
        "destination_dwt_verified": dest_ports[destination].get(
            "dwt_verified", True
        ),
        "destination_draft_verified": dest_ports[destination].get(
            "draft_verified", True
        ),
        "destination_dwt_source": dest_ports[destination].get("dwt_source"),
        "disclosure": (
            "Max vessel DWT capacity is officially verified for all 6 Indian "
            "destination ports. Beam limits and cargo handling rates are "
            "illustrative estimates, not sourced from official port authority "
            "data (this level of detail typically requires port pilot handbooks "
            "not publicly accessible). Draft/LOA figures for verified ports and "
            "route distances are independently sourced/calculated and carry "
            "higher confidence than beam/handling-rate figures."
        ),
        "congestion_disclosure": (
            "Port congestion estimates (days) are demonstration figures for "
            "modeling turnaround time, not measured real-time telemetry."
        ),
        "data_freshness": data_freshness,
    }

    port_warnings = []
    if not origin_ports[origin].get("verified", True):
        port_warnings.append(
            f"Port draft/LOA data for {origin} is illustrative and pending "
            f"verification. ({origin_ports[origin].get('notes', '')})"
        )

    if destination == "Paradip":
        port_warnings.append(
            "Paradip Port capacity disclosure: Max vessel size ~155,000 DWT "
            "Capesize is officially verified (Paradip Port infrastructure "
            "page); berth draft is ~16-16.5m. Disclosed operational tension: "
            "Official max_vessel_dwt (155,000 DWT, Capesize-range) implies "
            "deeper effective access than cited berth draft alone would "
            "suggest (Capesize typically requires ~18m draft), reflecting "
            "additional channel/anchorage arrangements not captured by a "
            "single berth-draft figure."
        )
    elif destination == "Gopalpur":
        port_warnings.append(
            "Gopalpur Port capacity disclosure: Max vessel size 200,000 DWT "
            "Capesize ceiling is officially verified (Gopalpur Ports berthing "
            "policy 2024). Note: The draft figure (13.5m placeholder) is "
            "provisional and flagged as needing further hydrographic "
            "precision given the verified 200,000 DWT capability."
        )
    elif destination == "Haldia":
        port_warnings.append(
            "Haldia Port capacity disclosure: Max vessel size ~75,000 DWT "
            "dry-bulk berth ceiling is officially verified (Shipping Ministry "
            "/ HDC administrative report). Note: Navigable river draft (9.0m "
            "placeholder) reflects Hooghly river constraints and is flagged as "
            "needing further precision rather than guessing an unverified "
            "draft."
        )
    elif not dest_ports[destination].get("verified", True):
        port_warnings.append(
            f"Port draft/LOA data for {destination} is illustrative and "
            "pending verification."
        )

    if port_warnings:
        metadata["port_warnings"] = port_warnings

    if using_synthetic:
        metadata["data_warning"] = (
            "Using SYNTHETIC freight data -- replace "
            "data/raw/bdi_historical.csv with a real export from "
            "balticdryindex.com or macromicro.me before using this for "
            "anything beyond a demo."
        )

    market_timing = find_optimal_entry_window(
        forecast_data,
        window_days=7,
        is_stale=data_freshness["is_stale"],
        as_of_date=date.today(),
        last_observation_date=data_freshness["last_observation_date"],
    )

    return {
        "forecast": forecast_data,
        "vessel_recommendations": vessel_recommendations,
        "risk_analysis": risk_analysis,
        "risk_flags": risk_analysis["daily_flags"],
        "idle_time_flags": idle_time_flags,
        "market_timing": market_timing,
        "metadata": metadata,
    }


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
    enforce_lead_time=False,
    in_transit_arrivals_t=None,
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
        "enforce_lead_time": enforce_lead_time,
        "trading_days_per_period": trading_days_per_period,
        "in_transit_arrivals_t": in_transit_arrivals_t,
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
        "enforce_lead_time": bool(enforce_lead_time),
        "in_transit_arrivals_t": (
            [0.0] * len(demand_t)
            if in_transit_arrivals_t is None
            else [float(value) for value in in_transit_arrivals_t]
        ),
    }
    return {
        "cost_basis": _voyage_model.COST_BASIS,
        "inputs": inputs,
        "forecast_periods": forecast_periods,
        "optimizer": comparison_result["optimizer"],
        "baseline": comparison_result["baseline"],
        "comparison": comparison_result["comparison"],
        "data_freshness": _forecast.get_data_freshness(),
    }
