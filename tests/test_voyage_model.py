"""S3.1 tests for the explicit voyage & two-port lightening cost model."""

import copy
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import backend.optimizer.voyage_model as voyage_model
from backend.optimizer.voyage_model import (
    bdi_to_class_tce_usd_per_day,
    estimate_direct_voyage,
    estimate_two_port_lightening_voyage,
    load_optimizer_assumptions,
)

ASSUMPTIONS_PATH = (
    PROJECT_ROOT / "data" / "reference" / "optimizer_assumptions.json"
)


def _iter_envelopes(node):
    if isinstance(node, dict):
        if "value" in node:
            yield node
        else:
            for value in node.values():
                yield from _iter_envelopes(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_envelopes(item)


def _iter_raw_numbers(node):
    if isinstance(node, dict):
        if "value" in node:
            return
        for value in node.values():
            yield from _iter_raw_numbers(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_raw_numbers(item)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield node


def test_optimizer_assumptions_provenance_and_coverage():
    with open(ASSUMPTIONS_PATH, "r", encoding="utf-8") as handle:
        data = json.load(handle)

    envelopes = list(_iter_envelopes(data))
    assert envelopes, "No numeric assumption envelopes found"
    for envelope in envelopes:
        assert isinstance(envelope["value"], (int, float))
        assert not isinstance(envelope["value"], bool)
        assert isinstance(envelope["source"], str) and envelope["source"]
        assert envelope["source_date"] == "2026-12-27"
        assert envelope["verified"] is False

    assert list(_iter_raw_numbers(data)) == [], (
        "Every numeric constant must live inside a provenance envelope"
    )

    origin_ports = json.loads(
        (PROJECT_ROOT / "data" / "reference" / "origin_ports.json").read_text(
            encoding="utf-8"
        )
    )
    dest_ports = json.loads(
        (PROJECT_ROOT / "data" / "reference" / "ports.json").read_text(
            encoding="utf-8"
        )
    )
    for port_name in list(origin_ports) + list(dest_ports):
        assert port_name in data["ports"]
        assert "port_call_cost_usd" in data["ports"][port_name]
        assert "expected_congestion_days" in data["ports"][port_name]

    for vessel_class in ("Handysize", "Supramax", "Panamax", "Capesize"):
        assert vessel_class in data["class_tce_factors"]
        for field in (
            "speed_knots",
            "fuel_sea_tpd",
            "fuel_port_tpd",
            "demurrage_usd_per_day",
            "load_rate_tpd",
            "discharge_rate_tpd",
        ):
            assert field in data["class_operating_defaults"][vessel_class]


def test_bdi_to_class_tce_exact_arithmetic():
    assumptions = load_optimizer_assumptions()

    expected = {
        "Handysize": 8500.0,
        "Supramax": 9500.0,
        "Panamax": 10500.0,
        "Capesize": 12500.0,
    }
    for vessel_class, expected_tce in expected.items():
        result = bdi_to_class_tce_usd_per_day(
            1000, vessel_class, assumptions
        )
        assert result["tce_usd_per_day"] == pytest.approx(expected_tce)
        assert (
            result["cost_basis"] == "scenario_assumptions_unverified"
        )


def test_estimate_direct_voyage_hand_verifiable_arithmetic():
    assumptions = load_optimizer_assumptions()
    result = estimate_direct_voyage(
        origin_port="Newcastle (Australia)",
        dest_port="Gangavaram",
        vessel_class="Panamax",
        cargo_t=80000,
        bdi_index_points=1000,
        assumptions=assumptions,
    )

    sea_days = 5696.548 / (12.5 * 24)
    port_days = 80000 / 40000 + 80000 / 40000
    congestion_days = 2.0 + 1.0
    charter_hire_usd = 10500.0 * (sea_days + port_days)
    bunker_cost_usd = (
        32.0 * sea_days + 3.0 * (port_days + congestion_days)
    ) * 600.0
    port_cost_usd = 18000.0 + 17000.0
    demurrage_cost_usd = 22000.0 * congestion_days
    total_cost_usd = (
        charter_hire_usd
        + bunker_cost_usd
        + port_cost_usd
        + demurrage_cost_usd
    )

    assert result["feasible"] is True
    assert result["reasons"] == []
    assert result["sea_days"] == pytest.approx(sea_days)
    assert result["port_days"] == pytest.approx(port_days)
    assert result["congestion_days"] == pytest.approx(congestion_days)
    assert result["total_days"] == pytest.approx(
        sea_days + port_days + congestion_days
    )
    assert result["charter_hire_usd"] == pytest.approx(charter_hire_usd)
    assert result["bunker_cost_usd"] == pytest.approx(bunker_cost_usd)
    assert result["port_cost_usd"] == pytest.approx(port_cost_usd)
    assert result["demurrage_cost_usd"] == pytest.approx(
        demurrage_cost_usd
    )
    assert result["total_cost_usd"] == pytest.approx(total_cost_usd)
    assert result["landed_freight_usd_per_t"] == pytest.approx(
        total_cost_usd / 80000
    )
    assert result["cost_basis"] == "scenario_assumptions_unverified"


def test_estimate_two_port_lightening_hand_verifiable_arithmetic():
    assumptions = load_optimizer_assumptions()
    result = estimate_two_port_lightening_voyage(
        origin_port="Newcastle (Australia)",
        primary_deep_port="Dhamra",
        final_shallow_port="Haldia",
        vessel_class="Handysize",
        total_cargo_t=35000,
        lighten_cargo_t=10000,
        bdi_index_points=1000,
        assumptions=assumptions,
    )

    leg1_distance_nm = 5668.84
    coastal_distance_nm = 68.538
    sea_days = (leg1_distance_nm + coastal_distance_nm) / (12.0 * 24)
    load_days = 35000 / 40000
    primary_discharge_days = 10000 / 30000
    final_discharge_days = 25000 / 12000
    port_days = load_days + primary_discharge_days + final_discharge_days
    congestion_days = 2.0 + 1.5 + 4.0
    charter_hire_usd = 8500.0 * (sea_days + port_days)
    bunker_cost_usd = (
        18.0 * sea_days + 2.0 * (port_days + congestion_days)
    ) * 600.0
    port_cost_usd = 18000.0 + 15000.0 + 11000.0
    demurrage_cost_usd = 12000.0 * congestion_days
    lightening_handling_usd = 10000 * 2.5
    total_cost_usd = (
        charter_hire_usd
        + bunker_cost_usd
        + port_cost_usd
        + demurrage_cost_usd
        + lightening_handling_usd
    )

    assert result["feasible"] is True
    assert result["reasons"] == []
    assert result["remaining_cargo_t"] == pytest.approx(25000)
    assert result["sea_days"] == pytest.approx(sea_days)
    assert result["port_days"] == pytest.approx(port_days)
    assert result["congestion_days"] == pytest.approx(congestion_days)
    assert result["total_days"] == pytest.approx(
        sea_days + port_days + congestion_days
    )
    assert result["charter_hire_usd"] == pytest.approx(charter_hire_usd)
    assert result["bunker_cost_usd"] == pytest.approx(bunker_cost_usd)
    assert result["port_cost_usd"] == pytest.approx(port_cost_usd)
    assert result["demurrage_cost_usd"] == pytest.approx(
        demurrage_cost_usd
    )
    assert result["lightening_handling_usd"] == pytest.approx(
        lightening_handling_usd
    )
    assert result["total_cost_usd"] == pytest.approx(total_cost_usd)
    assert result["landed_freight_usd_per_t"] == pytest.approx(
        total_cost_usd / 35000
    )


def test_draft_limited_direct_call_flips_feasible_via_lightening():
    assumptions = load_optimizer_assumptions()

    direct = estimate_direct_voyage(
        origin_port="Newcastle (Australia)",
        dest_port="Haldia",
        vessel_class="Handysize",
        cargo_t=36000,
        bdi_index_points=1000,
        assumptions=assumptions,
    )
    assert direct["feasible"] is False
    assert any("draft" in reason for reason in direct["reasons"])
    assert direct["total_cost_usd"] is None
    assert direct["landed_freight_usd_per_t"] is None

    lightened = estimate_two_port_lightening_voyage(
        origin_port="Newcastle (Australia)",
        primary_deep_port="Dhamra",
        final_shallow_port="Haldia",
        vessel_class="Handysize",
        total_cargo_t=36000,
        lighten_cargo_t=10000,
        bdi_index_points=1000,
        assumptions=assumptions,
    )
    assert lightened["feasible"] is True
    assert lightened["leg2"]["cargo_t"] == pytest.approx(26000)
    assert lightened["leg2"]["draft_m"] <= 9.0
    assert lightened["total_cost_usd"] is not None
    assert lightened["landed_freight_usd_per_t"] is not None


def test_lightening_never_overrides_loa_or_beam_limits():
    assumptions = load_optimizer_assumptions()
    result = estimate_two_port_lightening_voyage(
        origin_port="Newcastle (Australia)",
        primary_deep_port="Dhamra",
        final_shallow_port="Paradip",
        vessel_class="Capesize",
        total_cargo_t=150000,
        lighten_cargo_t=120000,
        bdi_index_points=1000,
        assumptions=assumptions,
    )

    assert result["feasible"] is False
    assert result["leg1"]["feasible"] is True
    assert result["leg2"]["feasible"] is False
    assert any("LOA" in reason for reason in result["leg2"]["reasons"])
    assert any("beam" in reason for reason in result["leg2"]["reasons"])
    assert result["total_cost_usd"] is None
    assert result["landed_freight_usd_per_t"] is None


def test_invalid_inputs_raise_value_error():
    assumptions = load_optimizer_assumptions()

    with pytest.raises(ValueError):
        bdi_to_class_tce_usd_per_day(-1, "Panamax", assumptions)
    with pytest.raises(ValueError):
        bdi_to_class_tce_usd_per_day(1000, "ULCC", assumptions)
    with pytest.raises(ValueError):
        estimate_direct_voyage(
            "Newcastle (Australia)",
            "Gangavaram",
            "Panamax",
            80000,
            -10,
            assumptions,
        )
    with pytest.raises(ValueError):
        estimate_direct_voyage(
            "Unknown Port",
            "Gangavaram",
            "Panamax",
            80000,
            1000,
            assumptions,
        )
    with pytest.raises(ValueError):
        estimate_direct_voyage(
            "Newcastle (Australia)",
            "Gangavaram",
            "Panamax",
            0,
            1000,
            assumptions,
        )
    with pytest.raises(ValueError):
        estimate_two_port_lightening_voyage(
            "Newcastle (Australia)",
            "Dhamra",
            "Haldia",
            "Handysize",
            35000,
            0,
            1000,
            assumptions,
        )
    with pytest.raises(ValueError):
        estimate_two_port_lightening_voyage(
            "Newcastle (Australia)",
            "Dhamra",
            "Haldia",
            "Handysize",
            35000,
            35000,
            1000,
            assumptions,
        )
    with pytest.raises(ValueError):
        estimate_two_port_lightening_voyage(
            "Newcastle (Australia)",
            "Unknown Deep Port",
            "Haldia",
            "Handysize",
            35000,
            10000,
            1000,
            assumptions,
        )


def test_missing_assumption_port_entry_raises_value_error():
    assumptions = copy.deepcopy(load_optimizer_assumptions())
    del assumptions["ports"]["Haldia"]

    with pytest.raises(ValueError):
        estimate_two_port_lightening_voyage(
            "Newcastle (Australia)",
            "Dhamra",
            "Haldia",
            "Handysize",
            35000,
            10000,
            1000,
            assumptions,
        )


def test_missing_route_raises_value_error(monkeypatch):
    assumptions = load_optimizer_assumptions()
    monkeypatch.setattr(voyage_model, "load_routes_data", lambda: {})

    with pytest.raises(ValueError):
        estimate_direct_voyage(
            "Newcastle (Australia)",
            "Gangavaram",
            "Panamax",
            80000,
            1000,
            assumptions,
        )
