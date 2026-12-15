import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REFERENCE_DIR = PROJECT_ROOT / "data" / "reference"


def load_json(filename):
    with (REFERENCE_DIR / filename).open(encoding="utf-8") as file:
        return json.load(file)


def test_all_origin_destination_lanes_have_valid_maritime_distances():
    origin_ports = load_json("origin_ports.json")
    destination_ports = load_json("ports.json")
    routes = load_json("routes.json")

    expected_lanes = {
        (origin_name, destination_name)
        for origin_name in origin_ports
        for destination_name in destination_ports
    }
    actual_lanes = {
        (origin_name, destination_name)
        for origin_name, destinations in routes.items()
        for destination_name in destinations
    }

    assert len(expected_lanes) == 30
    assert actual_lanes == expected_lanes

    for origin_name, destination_name in expected_lanes:
        route = routes[origin_name][destination_name]
        distance_nm = route["distance_nm"]
        great_circle_nm = route["great_circle_nm"]

        assert isinstance(distance_nm, (int, float))
        assert isinstance(great_circle_nm, (int, float))
        assert distance_nm > 0
        assert great_circle_nm > 0
        assert distance_nm >= great_circle_nm, (
            f"{origin_name} -> {destination_name}: routed distance is shorter "
            "than its great-circle distance"
        )
        assert route["source"] == "searoute"
        assert route["source_date"]
        assert route["verified"] is True
