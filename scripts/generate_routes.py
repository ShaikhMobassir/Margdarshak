"""Regenerate the offline maritime route cache with searoute."""

import json
from datetime import date
from math import atan2, cos, radians, sin, sqrt
from pathlib import Path

import searoute


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REFERENCE_DIR = PROJECT_ROOT / "data" / "reference"
EARTH_RADIUS_NM = 3440.065
KM_PER_NAUTICAL_MILE = 1.852


def load_json(filename):
    with (REFERENCE_DIR / filename).open(encoding="utf-8") as file:
        return json.load(file)


def great_circle_nm(origin, destination):
    lat1, lon1, lat2, lon2 = map(
        radians,
        (origin["lat"], origin["lon"], destination["lat"], destination["lon"]),
    )
    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1
    haversine = (
        sin(delta_lat / 2) ** 2
        + cos(lat1) * cos(lat2) * sin(delta_lon / 2) ** 2
    )
    central_angle = 2 * atan2(sqrt(haversine), sqrt(1 - haversine))
    return EARTH_RADIUS_NM * central_angle


def main():
    origin_ports = load_json("origin_ports.json")
    destination_ports = load_json("ports.json")
    source_date = date.today().isoformat()
    routes = {}

    for origin_name, origin in origin_ports.items():
        routes[origin_name] = {}
        for destination_name, destination in destination_ports.items():
            route = searoute.searoute(
                [origin["lon"], origin["lat"]],
                [destination["lon"], destination["lat"]],
            )
            distance_nm = round(
                float(route.properties["length"]) / KM_PER_NAUTICAL_MILE,
                3,
            )
            great_circle_distance_nm = round(
                great_circle_nm(origin, destination),
                3,
            )
            if distance_nm < great_circle_distance_nm:
                raise ValueError(
                    f"{origin_name} -> {destination_name}: searoute distance "
                    f"{distance_nm} nm is shorter than great-circle distance "
                    f"{great_circle_distance_nm} nm"
                )

            routes[origin_name][destination_name] = {
                "distance_nm": distance_nm,
                "great_circle_nm": great_circle_distance_nm,
                "source": "searoute",
                "source_date": source_date,
                "verified": True,
            }

    output_path = REFERENCE_DIR / "routes.json"
    with output_path.open("w", encoding="utf-8") as file:
        json.dump(routes, file, indent=2)
        file.write("\n")

    lane_count = sum(len(destinations) for destinations in routes.values())
    if lane_count != 30:
        raise ValueError(f"Expected 30 lanes, generated {lane_count}")
    print(f"Generated {lane_count} maritime lanes in {output_path}")


if __name__ == "__main__":
    main()
