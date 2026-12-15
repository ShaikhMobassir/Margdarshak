import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "vessel_recommender"))

from recommend import check_feasibility, load_reference_data, recommend_vessel


RATE_LOOKUP_USD_PER_DAY = {"bdi": 20_000}
ORIGIN_NAMES = (
    "Newcastle (Australia)",
    "Nacala (Mozambique)",
    "Tanjung Bara (Indonesia)",
    "Vostochny (Russia)",
    "Hampton Roads (USA)",
)


def vessel_result(cargo_qty_t, origin_name, destination_name, vessel_class):
    results = recommend_vessel(
        cargo_qty_t,
        origin_name,
        destination_name,
        RATE_LOOKUP_USD_PER_DAY,
    )
    return next(
        result for result in results if result["vessel_class"] == vessel_class
    )


@pytest.mark.parametrize("destination_name", ["Gangavaram", "Dhamra", "Visakhapatnam"])
def test_capesize_partial_load_is_feasible_at_deep_water_eci_ports(destination_name):
    result = vessel_result(
        100_000,
        "Newcastle (Australia)",
        destination_name,
        "Capesize",
    )

    assert result["capacity_match"]
    assert result["feasible"], result["reasons"]


@pytest.mark.parametrize("origin_name", ORIGIN_NAMES)
def test_handysize_is_feasible_at_haldia_at_30000_t(origin_name):
    result = vessel_result(30_000, origin_name, "Haldia", "Handysize")

    assert result["capacity_match"]
    assert result["feasible"], result["reasons"]


def test_capesize_partial_load_remains_infeasible_at_haldia():
    result = vessel_result(
        100_000,
        "Newcastle (Australia)",
        "Haldia",
        "Capesize",
    )

    assert not result["feasible"]
    assert any("draft" in reason for reason in result["reasons"])


def test_capesize_partial_load_does_not_relax_paradip_loa_or_beam_limits():
    result = vessel_result(
        100_000,
        "Newcastle (Australia)",
        "Paradip",
        "Capesize",
    )

    assert not result["feasible"]
    assert any("LOA" in reason for reason in result["reasons"])
    assert any("beam" in reason for reason in result["reasons"])


def test_handysize_full_load_draft_remains_infeasible_at_haldia():
    result = vessel_result(
        39_999,
        "Newcastle (Australia)",
        "Haldia",
        "Handysize",
    )

    assert result["capacity_match"]
    assert not result["feasible"]
    assert any("draft" in reason for reason in result["reasons"])


def test_capesize_full_load_draft_remains_infeasible_at_newcastle():
    result = vessel_result(
        200_000,
        "Newcastle (Australia)",
        "Gangavaram",
        "Capesize",
    )

    assert result["capacity_match"]
    assert not result["feasible"]
    assert any("draft" in reason for reason in result["reasons"])


def test_cargo_above_capesize_capacity_remains_infeasible():
    result = vessel_result(
        200_001,
        "Newcastle (Australia)",
        "Gangavaram",
        "Capesize",
    )

    assert not result["capacity_match"]
    assert not result["feasible"]
    assert any("maximum capacity" in reason for reason in result["reasons"])


def test_missing_cargo_quantity_retains_full_load_draft_check():
    vessel_specs, origin_ports, destination_ports = load_reference_data()

    feasible, reasons = check_feasibility(
        "Capesize",
        vessel_specs["Capesize"],
        "Newcastle (Australia)",
        "Gangavaram",
        origin_ports,
        destination_ports,
        cargo_qty_tonnes=None,
    )

    assert not feasible
    assert any("draft" in reason for reason in reasons)
