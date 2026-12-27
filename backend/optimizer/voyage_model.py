"""Explicit voyage and two-port lightening cost model (S3.1).

All scenario assumptions are loaded from
``data/reference/optimizer_assumptions.json`` and are explicitly marked
unverified. No class TCE multipliers or unit conversions are hardcoded here.

Cost accounting conventions (no double-counting):
- ``charter_hire_usd`` covers ``sea_days + port_days`` at the class TCE.
- ``demurrage_cost_usd`` covers ``congestion_days`` at the class demurrage
  rate.
- Port bunker consumption covers ``port_days + congestion_days``.
"""

import json
import math
from pathlib import Path

from backend.vessel_recommender.recommend import (
    _loaded_draft_m,
    check_feasibility,
    load_reference_data,
    load_routes_data,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ASSUMPTIONS_PATH = (
    PROJECT_ROOT / "data" / "reference" / "optimizer_assumptions.json"
)

COST_BASIS = "scenario_assumptions_unverified"
HOURS_PER_DAY = 24.0

REQUIRED_ASSUMPTION_KEYS = (
    "bdi_to_blended_tce_usd_per_day_factor",
    "bunker_price_usd_per_t",
    "class_tce_factors",
    "class_operating_defaults",
    "ports",
    "two_port_lightening_pairs",
)

REQUIRED_CLASS_OPERATING_KEYS = (
    "speed_knots",
    "fuel_sea_tpd",
    "fuel_port_tpd",
    "demurrage_usd_per_day",
    "load_rate_tpd",
    "discharge_rate_tpd",
)

REQUIRED_PORT_ASSUMPTION_KEYS = (
    "port_call_cost_usd",
    "expected_congestion_days",
)

DIRECT_COST_FIELDS = (
    "tce_usd_per_day",
    "sea_days",
    "load_days",
    "discharge_days",
    "port_days",
    "congestion_days",
    "total_days",
    "charter_hire_usd",
    "bunker_cost_usd",
    "port_cost_usd",
    "demurrage_cost_usd",
    "total_cost_usd",
    "landed_freight_usd_per_t",
)

LIGHTENING_COST_FIELDS = (
    "tce_usd_per_day",
    "sea_days",
    "load_days",
    "primary_discharge_days",
    "final_discharge_days",
    "port_days",
    "congestion_days",
    "total_days",
    "charter_hire_usd",
    "bunker_cost_usd",
    "port_cost_usd",
    "demurrage_cost_usd",
    "lightening_handling_usd",
    "total_cost_usd",
    "landed_freight_usd_per_t",
)


def _validate_assumption_tree(node, context):
    if isinstance(node, dict):
        if "value" in node:
            if (
                not isinstance(node["value"], (int, float))
                or isinstance(node["value"], bool)
            ):
                raise ValueError(
                    f"{context}: assumption value must be numeric"
                )
            for key in ("source", "source_date", "verified"):
                if key not in node:
                    raise ValueError(
                        f"{context}: missing provenance field '{key}'"
                    )
            if not isinstance(node["source"], str) or not node["source"]:
                raise ValueError(f"{context}: source must be non-empty")
            if not isinstance(node["source_date"], str) or not node[
                "source_date"
            ]:
                raise ValueError(f"{context}: source_date must be non-empty")
            if node["verified"] is not False:
                raise ValueError(
                    f"{context}: scenario assumption must have verified=false"
                )
            return
        for key, child in node.items():
            _validate_assumption_tree(child, f"{context}.{key}")
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _validate_assumption_tree(item, f"{context}[{index}]")
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        raise ValueError(
            f"{context}: numeric constant must be inside a provenance envelope"
        )


def load_optimizer_assumptions(path=ASSUMPTIONS_PATH):
    """Load and validate scenario assumptions from JSON."""
    with open(Path(path), "r", encoding="utf-8") as handle:
        assumptions = json.load(handle)

    if not isinstance(assumptions, dict):
        raise ValueError("Optimizer assumptions JSON must be an object")
    for key in REQUIRED_ASSUMPTION_KEYS:
        if key not in assumptions:
            raise ValueError(
                f"Optimizer assumptions missing top-level key '{key}'"
            )

    _validate_assumption_tree(assumptions, "optimizer_assumptions")

    for vessel_class in ("Handysize", "Supramax", "Panamax", "Capesize"):
        if vessel_class not in assumptions["class_tce_factors"]:
            raise ValueError(
                f"Missing class_tce_factors entry for '{vessel_class}'"
            )
        defaults = assumptions["class_operating_defaults"].get(vessel_class)
        if defaults is None:
            raise ValueError(
                "Missing class_operating_defaults entry for "
                f"'{vessel_class}'"
            )
        for field in REQUIRED_CLASS_OPERATING_KEYS:
            if field not in defaults:
                raise ValueError(
                    f"Missing operating default '{field}' for "
                    f"'{vessel_class}'"
                )

    for port_name, port_assumptions in assumptions["ports"].items():
        for field in REQUIRED_PORT_ASSUMPTION_KEYS:
            if field not in port_assumptions:
                raise ValueError(
                    f"Missing '{field}' assumption for port '{port_name}'"
                )

    return assumptions


def _assumption_value(entry, context):
    if not isinstance(entry, dict) or "value" not in entry:
        raise ValueError(f"{context}: missing numeric assumption envelope")
    value = entry["value"]
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ValueError(f"{context}: assumption value must be numeric")
    return float(value)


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


def _class_operating_defaults(assumptions, vessel_class):
    defaults = assumptions.get("class_operating_defaults", {}).get(
        vessel_class
    )
    if defaults is None:
        raise ValueError(f"Unknown vessel class '{vessel_class}'")
    resolved = {}
    for field in REQUIRED_CLASS_OPERATING_KEYS:
        if field not in defaults:
            raise ValueError(
                f"Missing operating default '{field}' for '{vessel_class}'"
            )
        resolved[field] = _assumption_value(
            defaults[field],
            f"class_operating_defaults.{vessel_class}.{field}",
        )
    return resolved


def _port_assumptions(assumptions, port_name):
    ports = assumptions.get("ports", {})
    if port_name not in ports:
        raise ValueError(
            f"No optimizer assumptions configured for port '{port_name}'"
        )
    port_assumptions = ports[port_name]
    resolved = {}
    for field in REQUIRED_PORT_ASSUMPTION_KEYS:
        if field not in port_assumptions:
            raise ValueError(
                f"Missing '{field}' assumption for port '{port_name}'"
            )
        resolved[field] = _assumption_value(
            port_assumptions[field], f"ports.{port_name}.{field}"
        )
    return resolved


def _route_distance_nm(origin_port, dest_port, routes_data):
    origin_routes = routes_data.get(origin_port)
    if not isinstance(origin_routes, dict) or dest_port not in origin_routes:
        raise ValueError(
            "Missing cached route distance for "
            f"'{origin_port}' -> '{dest_port}' in routes.json"
        )
    route_info = origin_routes[dest_port]
    distance_nm = route_info.get("distance_nm")
    if (
        isinstance(distance_nm, bool)
        or not isinstance(distance_nm, (int, float))
        or not math.isfinite(distance_nm)
        or distance_nm <= 0
    ):
        raise ValueError(
            "Invalid cached route distance for "
            f"'{origin_port}' -> '{dest_port}' in routes.json"
        )
    return float(distance_nm)


def _find_lightening_pair(assumptions, primary_deep_port, final_shallow_port):
    matches = [
        pair
        for pair in assumptions.get("two_port_lightening_pairs", [])
        if pair.get("primary_deep_port") == primary_deep_port
        and pair.get("final_shallow_port") == final_shallow_port
    ]
    if not matches:
        raise ValueError(
            "No configured two-port lightening pair for "
            f"'{primary_deep_port}' -> '{final_shallow_port}'"
        )
    if len(matches) > 1:
        raise ValueError(
            "Duplicate two-port lightening pair configuration for "
            f"'{primary_deep_port}' -> '{final_shallow_port}'"
        )
    pair = matches[0]
    coastal_distance_nm = _assumption_value(
        pair.get("coastal_distance_nm"),
        f"two_port_lightening_pairs.{primary_deep_port}->{final_shallow_port}.coastal_distance_nm",
    )
    lightening_handling_usd_per_t = _assumption_value(
        pair.get("lightening_handling_usd_per_t"),
        f"two_port_lightening_pairs.{primary_deep_port}->{final_shallow_port}.lightening_handling_usd_per_t",
    )
    return coastal_distance_nm, lightening_handling_usd_per_t


def _port_rate_tpd(port_data, field, class_default_tpd):
    port_rate = port_data.get(field)
    if (
        isinstance(port_rate, bool)
        or not isinstance(port_rate, (int, float))
        or port_rate <= 0
    ):
        return class_default_tpd
    return float(port_rate)


def _capacity_reasons(vessel_spec, cargo_t):
    reasons = []
    if cargo_t < vessel_spec["dwt_min"]:
        reasons.append(
            f"Cargo ({cargo_t:,.0f}t) is below vessel minimum capacity "
            f"({vessel_spec['dwt_min']:,}t)"
        )
    elif cargo_t > vessel_spec["dwt_max"]:
        reasons.append(
            f"Cargo ({cargo_t:,.0f}t) exceeds vessel maximum capacity "
            f"({vessel_spec['dwt_max']:,}t)"
        )
    return reasons


def bdi_to_class_tce_usd_per_day(
    bdi_index_points, vessel_class, assumptions
):
    """Convert BDI points to an explicit unverified class TCE in USD/day."""
    bdi_index_points = _validate_nonnegative_number(
        bdi_index_points, "bdi_index_points"
    )
    factors = assumptions.get("class_tce_factors", {})
    if vessel_class not in factors:
        raise ValueError(f"Unknown vessel class '{vessel_class}'")

    bdi_factor = _assumption_value(
        assumptions.get("bdi_to_blended_tce_usd_per_day_factor"),
        "bdi_to_blended_tce_usd_per_day_factor",
    )
    class_factor = _assumption_value(
        factors[vessel_class], f"class_tce_factors.{vessel_class}"
    )
    tce_usd_per_day = bdi_index_points * bdi_factor * class_factor
    return {
        "tce_usd_per_day": tce_usd_per_day,
        "cost_basis": COST_BASIS,
    }


def estimate_direct_voyage(
    origin_port,
    dest_port,
    vessel_class,
    cargo_t,
    bdi_index_points,
    assumptions,
):
    """Estimate a direct origin -> destination voyage cost breakdown.

    ``charter_hire_usd`` covers ``sea_days + port_days``;
    ``demurrage_cost_usd`` covers ``congestion_days``; port bunker
    consumption covers ``port_days + congestion_days``.
    """
    cargo_t = _validate_positive_number(cargo_t, "cargo_t")
    bdi_index_points = _validate_nonnegative_number(
        bdi_index_points, "bdi_index_points"
    )

    vessel_specs, origin_ports_data, dest_ports_data = load_reference_data()
    routes_data = load_routes_data()

    if vessel_class not in vessel_specs:
        raise ValueError(f"Unknown vessel class '{vessel_class}'")
    if origin_port not in origin_ports_data:
        raise ValueError(f"Unknown origin port '{origin_port}'")
    if dest_port not in dest_ports_data:
        raise ValueError(f"Unknown destination port '{dest_port}'")

    vessel_spec = vessel_specs[vessel_class]
    class_defaults = _class_operating_defaults(assumptions, vessel_class)
    origin_assumptions = _port_assumptions(assumptions, origin_port)
    dest_assumptions = _port_assumptions(assumptions, dest_port)
    distance_nm = _route_distance_nm(origin_port, dest_port, routes_data)
    tce_usd_per_day = bdi_to_class_tce_usd_per_day(
        bdi_index_points, vessel_class, assumptions
    )["tce_usd_per_day"]
    bunker_price_usd_per_t = _assumption_value(
        assumptions.get("bunker_price_usd_per_t"), "bunker_price_usd_per_t"
    )

    port_feasible, port_reasons = check_feasibility(
        vessel_class,
        vessel_spec,
        origin_port,
        dest_port,
        origin_ports_data,
        dest_ports_data,
        cargo_qty_tonnes=cargo_t,
    )
    reasons = list(port_reasons) + _capacity_reasons(vessel_spec, cargo_t)
    feasible = port_feasible and not _capacity_reasons(
        vessel_spec, cargo_t
    )
    draft_m = _loaded_draft_m(vessel_spec, cargo_t)

    result = {
        "voyage_type": "direct",
        "origin_port": origin_port,
        "dest_port": dest_port,
        "vessel_class": vessel_class,
        "cargo_t": cargo_t,
        "bdi_index_points": bdi_index_points,
        "cost_basis": COST_BASIS,
        "feasible": feasible,
        "reasons": reasons,
        "draft_m": draft_m,
        "distance_nm": distance_nm,
    }
    for field in DIRECT_COST_FIELDS:
        result[field] = None
    if not feasible:
        return result

    speed_knots = class_defaults["speed_knots"]
    sea_days = distance_nm / (speed_knots * HOURS_PER_DAY)

    origin_load_rate_tpd = _port_rate_tpd(
        origin_ports_data[origin_port],
        "load_rate_tpd",
        class_defaults["load_rate_tpd"],
    )
    dest_discharge_rate_tpd = _port_rate_tpd(
        dest_ports_data[dest_port],
        "discharge_rate_tpd",
        class_defaults["discharge_rate_tpd"],
    )
    load_days = cargo_t / origin_load_rate_tpd
    discharge_days = cargo_t / dest_discharge_rate_tpd
    port_days = load_days + discharge_days

    congestion_days = (
        origin_assumptions["expected_congestion_days"]
        + dest_assumptions["expected_congestion_days"]
    )
    total_days = sea_days + port_days + congestion_days

    # Charter hire covers sailing + working port time; congestion is priced
    # separately as demurrage so there is no double-counting.
    charter_hire_usd = tce_usd_per_day * (sea_days + port_days)
    bunker_cost_usd = (
        class_defaults["fuel_sea_tpd"] * sea_days
        + class_defaults["fuel_port_tpd"] * (port_days + congestion_days)
    ) * bunker_price_usd_per_t
    port_cost_usd = (
        origin_assumptions["port_call_cost_usd"]
        + dest_assumptions["port_call_cost_usd"]
    )
    demurrage_cost_usd = (
        class_defaults["demurrage_usd_per_day"] * congestion_days
    )
    total_cost_usd = (
        charter_hire_usd
        + bunker_cost_usd
        + port_cost_usd
        + demurrage_cost_usd
    )

    result.update(
        {
            "tce_usd_per_day": tce_usd_per_day,
            "sea_days": sea_days,
            "load_days": load_days,
            "discharge_days": discharge_days,
            "port_days": port_days,
            "congestion_days": congestion_days,
            "total_days": total_days,
            "charter_hire_usd": charter_hire_usd,
            "bunker_cost_usd": bunker_cost_usd,
            "port_cost_usd": port_cost_usd,
            "demurrage_cost_usd": demurrage_cost_usd,
            "total_cost_usd": total_cost_usd,
            "landed_freight_usd_per_t": total_cost_usd / cargo_t,
        }
    )
    return result


def estimate_two_port_lightening_voyage(
    origin_port,
    primary_deep_port,
    final_shallow_port,
    vessel_class,
    total_cargo_t,
    lighten_cargo_t,
    bdi_index_points,
    assumptions,
):
    """Estimate origin -> deep lightening port -> shallow final port cost.

    Leg 1 checks physical feasibility at full ``total_cargo_t``; leg 2
    checks the deep and shallow ports at
    ``remaining_cargo_t = total_cargo_t - lighten_cargo_t`` using the
    existing partial-load draft interpolation while still enforcing
    LOA/beam/DWT limits. ``charter_hire_usd`` covers
    ``sea_days + port_days``; ``demurrage_cost_usd`` covers
    ``congestion_days``; port bunker consumption covers
    ``port_days + congestion_days``.
    """
    total_cargo_t = _validate_positive_number(total_cargo_t, "total_cargo_t")
    lighten_cargo_t = _validate_positive_number(
        lighten_cargo_t, "lighten_cargo_t"
    )
    if lighten_cargo_t >= total_cargo_t:
        raise ValueError(
            "lighten_cargo_t must be strictly less than total_cargo_t"
        )
    remaining_cargo_t = total_cargo_t - lighten_cargo_t
    bdi_index_points = _validate_nonnegative_number(
        bdi_index_points, "bdi_index_points"
    )

    vessel_specs, origin_ports_data, dest_ports_data = load_reference_data()
    routes_data = load_routes_data()

    if vessel_class not in vessel_specs:
        raise ValueError(f"Unknown vessel class '{vessel_class}'")
    if origin_port not in origin_ports_data:
        raise ValueError(f"Unknown origin port '{origin_port}'")
    if primary_deep_port not in dest_ports_data:
        raise ValueError(
            f"Unknown primary deep port '{primary_deep_port}'"
        )
    if final_shallow_port not in dest_ports_data:
        raise ValueError(
            f"Unknown final shallow port '{final_shallow_port}'"
        )
    if primary_deep_port == final_shallow_port:
        raise ValueError(
            "primary_deep_port and final_shallow_port must be different"
        )

    vessel_spec = vessel_specs[vessel_class]
    class_defaults = _class_operating_defaults(assumptions, vessel_class)

    port_assumption_map = {
        port: _port_assumptions(assumptions, port)
        for port in (origin_port, primary_deep_port, final_shallow_port)
    }
    leg1_distance_nm = _route_distance_nm(
        origin_port, primary_deep_port, routes_data
    )
    (
        coastal_distance_nm,
        lightening_handling_usd_per_t,
    ) = _find_lightening_pair(
        assumptions, primary_deep_port, final_shallow_port
    )
    tce_usd_per_day = bdi_to_class_tce_usd_per_day(
        bdi_index_points, vessel_class, assumptions
    )["tce_usd_per_day"]
    bunker_price_usd_per_t = _assumption_value(
        assumptions.get("bunker_price_usd_per_t"), "bunker_price_usd_per_t"
    )

    leg1_port_feasible, leg1_port_reasons = check_feasibility(
        vessel_class,
        vessel_spec,
        origin_port,
        primary_deep_port,
        origin_ports_data,
        dest_ports_data,
        cargo_qty_tonnes=total_cargo_t,
    )
    leg1_capacity_reasons = _capacity_reasons(vessel_spec, total_cargo_t)
    leg1_reasons = list(leg1_port_reasons) + leg1_capacity_reasons
    leg1_feasible = leg1_port_feasible and not leg1_capacity_reasons

    # Leg 2 involves two destination-side ports. Supply single-port lookup
    # maps so the existing feasibility engine enforces draft/LOA/beam/DWT
    # without applying a minimum-cargo capacity check to part cargo.
    leg2_port_feasible, leg2_reasons = check_feasibility(
        vessel_class,
        vessel_spec,
        primary_deep_port,
        final_shallow_port,
        {primary_deep_port: dest_ports_data[primary_deep_port]},
        {final_shallow_port: dest_ports_data[final_shallow_port]},
        cargo_qty_tonnes=remaining_cargo_t,
    )
    leg2_feasible = leg2_port_feasible
    leg2_reasons = list(leg2_reasons)

    feasible = leg1_feasible and leg2_feasible
    reasons = []
    for reason in leg1_reasons:
        reasons.append(f"Leg 1: {reason}")
    for reason in leg2_reasons:
        reasons.append(f"Leg 2: {reason}")

    speed_knots = class_defaults["speed_knots"]
    leg1_sea_days = leg1_distance_nm / (speed_knots * HOURS_PER_DAY)
    leg2_sea_days = coastal_distance_nm / (speed_knots * HOURS_PER_DAY)

    leg1 = {
        "origin_port": origin_port,
        "dest_port": primary_deep_port,
        "cargo_t": total_cargo_t,
        "feasible": leg1_feasible,
        "reasons": leg1_reasons,
        "draft_m": _loaded_draft_m(vessel_spec, total_cargo_t),
        "distance_nm": leg1_distance_nm,
        "sea_days": leg1_sea_days,
    }
    leg2 = {
        "origin_port": primary_deep_port,
        "dest_port": final_shallow_port,
        "cargo_t": remaining_cargo_t,
        "feasible": leg2_feasible,
        "reasons": leg2_reasons,
        "draft_m": _loaded_draft_m(vessel_spec, remaining_cargo_t),
        "distance_nm": coastal_distance_nm,
        "sea_days": leg2_sea_days,
    }

    result = {
        "voyage_type": "two_port_lightening",
        "origin_port": origin_port,
        "primary_deep_port": primary_deep_port,
        "final_shallow_port": final_shallow_port,
        "vessel_class": vessel_class,
        "total_cargo_t": total_cargo_t,
        "lighten_cargo_t": lighten_cargo_t,
        "remaining_cargo_t": remaining_cargo_t,
        "bdi_index_points": bdi_index_points,
        "cost_basis": COST_BASIS,
        "feasible": feasible,
        "reasons": reasons,
        "coastal_distance_nm": coastal_distance_nm,
        "leg1": leg1,
        "leg2": leg2,
    }
    for field in LIGHTENING_COST_FIELDS:
        result[field] = None
    if not feasible:
        return result

    sea_days = leg1_sea_days + leg2_sea_days

    origin_load_rate_tpd = _port_rate_tpd(
        origin_ports_data[origin_port],
        "load_rate_tpd",
        class_defaults["load_rate_tpd"],
    )
    primary_discharge_rate_tpd = _port_rate_tpd(
        dest_ports_data[primary_deep_port],
        "discharge_rate_tpd",
        class_defaults["discharge_rate_tpd"],
    )
    final_discharge_rate_tpd = _port_rate_tpd(
        dest_ports_data[final_shallow_port],
        "discharge_rate_tpd",
        class_defaults["discharge_rate_tpd"],
    )

    load_days = total_cargo_t / origin_load_rate_tpd
    primary_discharge_days = lighten_cargo_t / primary_discharge_rate_tpd
    final_discharge_days = (
        remaining_cargo_t / final_discharge_rate_tpd
    )
    port_days = load_days + primary_discharge_days + final_discharge_days

    congestion_days = sum(
        port_assumption_map[port]["expected_congestion_days"]
        for port in (origin_port, primary_deep_port, final_shallow_port)
    )
    total_days = sea_days + port_days + congestion_days

    # Charter hire covers sailing + working port time; congestion is priced
    # separately as demurrage so there is no double-counting.
    charter_hire_usd = tce_usd_per_day * (sea_days + port_days)
    bunker_cost_usd = (
        class_defaults["fuel_sea_tpd"] * sea_days
        + class_defaults["fuel_port_tpd"] * (port_days + congestion_days)
    ) * bunker_price_usd_per_t
    port_cost_usd = sum(
        port_assumption_map[port]["port_call_cost_usd"]
        for port in (origin_port, primary_deep_port, final_shallow_port)
    )
    demurrage_cost_usd = (
        class_defaults["demurrage_usd_per_day"] * congestion_days
    )
    lightening_handling_usd = (
        lighten_cargo_t * lightening_handling_usd_per_t
    )
    total_cost_usd = (
        charter_hire_usd
        + bunker_cost_usd
        + port_cost_usd
        + demurrage_cost_usd
        + lightening_handling_usd
    )

    result.update(
        {
            "tce_usd_per_day": tce_usd_per_day,
            "sea_days": sea_days,
            "load_days": load_days,
            "primary_discharge_days": primary_discharge_days,
            "final_discharge_days": final_discharge_days,
            "port_days": port_days,
            "congestion_days": congestion_days,
            "total_days": total_days,
            "charter_hire_usd": charter_hire_usd,
            "bunker_cost_usd": bunker_cost_usd,
            "port_cost_usd": port_cost_usd,
            "demurrage_cost_usd": demurrage_cost_usd,
            "lightening_handling_usd": lightening_handling_usd,
            "total_cost_usd": total_cost_usd,
            "landed_freight_usd_per_t": (
                total_cost_usd / total_cargo_t
            ),
        }
    )
    return result
