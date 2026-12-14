import ast
import math
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pandas as pd
import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.vessel_recommender.recommend import load_reference_data


def test_r1_tracked_file_hygiene():
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
    )
    tracked = [
        PurePosixPath(path.decode("utf-8"))
        for path in result.stdout.split(b"\0")
        if path
    ]

    forbidden = [
        path.as_posix()
        for path in tracked
        if "__pycache__" in path.parts
        or path.suffix.casefold() in {".pyc", ".pkl"}
        or path.name.casefold() == "all_code.md"
    ]
    assert not forbidden, f"Forbidden tracked files: {forbidden}"

    csv_paths = {}
    for path in tracked:
        if path.suffix.casefold() != ".csv":
            continue
        normalized = re.sub(
            r"[^a-z0-9]+", "_", path.as_posix().casefold()
        ).strip("_")
        csv_paths.setdefault(normalized, []).append(path.as_posix())

    duplicates = {
        normalized: paths
        for normalized, paths in csv_paths.items()
        if len(paths) > 1
    }
    assert not duplicates, f"Duplicate tracked CSV paths: {duplicates}"


def test_r2_bdi_cleaning_preserves_observed_weekdays():
    raw = pd.read_csv(
        PROJECT_ROOT / "data/raw/Baltic_Dry_Index_Historical_Data.csv"
    )
    cleaned = pd.read_csv(PROJECT_ROOT / "data/processed/bdi_clean.csv")

    raw_date_column = next(
        column for column in raw.columns if column.strip().casefold() == "date"
    )
    raw_dates = pd.to_datetime(raw[raw_date_column], format="%d-%m-%Y")
    cleaned_dates = pd.to_datetime(cleaned["date"])

    assert cleaned_dates.is_unique
    assert cleaned_dates.is_monotonic_increasing
    assert (cleaned_dates.dt.dayofweek < 5).all()
    assert len(cleaned_dates) == raw_dates.nunique()

    source = (PROJECT_ROOT / "data/clean.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden_names = {"resample", "asfreq", "ffill", "bfill", "interpolate"}
    forbidden_calls = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute):
            name = node.func.attr
        elif isinstance(node.func, ast.Name):
            name = node.func.id
        else:
            continue
        if name in forbidden_names:
            forbidden_calls.add(name)

    assert not forbidden_calls, f"Forbidden cleaning calls: {sorted(forbidden_calls)}"


def test_r3_port_coordinates_are_consistent():
    _, origin_ports, destination_ports = load_reference_data()

    for ports in (origin_ports, destination_ports):
        for port_name, port in ports.items():
            forbidden_keys = {"lat_ref", "lon_ref"}.intersection(port)
            assert not forbidden_keys, (
                f"{port_name} contains forbidden coordinate keys: "
                f"{sorted(forbidden_keys)}"
            )

    origin_boxes = {
        "Newcastle (Australia)": (-34.0, -32.0, 151.0, 152.5),
        "Hampton Roads (USA)": (36.5, 37.5, -77.0, -75.5),
        "Nacala (Mozambique)": (-15.5, -14.0, 40.0, 41.0),
        "Tanjung Bara (Indonesia)": (-1.0, 2.0, 116.5, 119.0),
        "Vostochny (Russia)": (42.0, 43.5, 132.0, 134.0),
    }
    for port_name, (lat_min, lat_max, lon_min, lon_max) in origin_boxes.items():
        port = origin_ports[port_name]
        assert lat_min <= port["lat"] <= lat_max, port_name
        assert lon_min <= port["lon"] <= lon_max, port_name

    for port_name, port in destination_ports.items():
        assert 8.0 <= port["lat"] <= 23.5, port_name
        assert 77.0 <= port["lon"] <= 90.0, port_name

    newcastle = origin_ports["Newcastle (Australia)"]
    latitude_used_by_recommender = newcastle.get("lat_ref", newcastle["lat"])
    assert latitude_used_by_recommender < 0


def test_r4_newcastle_to_gangavaram_great_circle_distance():
    _, origin_ports, destination_ports = load_reference_data()
    origin = origin_ports["Newcastle (Australia)"]
    destination = destination_ports["Gangavaram"]

    lat1 = origin.get("lat_ref", origin["lat"])
    lon1 = origin["lon"]
    lat2 = destination["lat"]
    lon2 = destination["lon"]

    lat1_rad, lon1_rad, lat2_rad, lon2_rad = map(
        math.radians, (lat1, lon1, lat2, lon2)
    )
    delta_lat = lat2_rad - lat1_rad
    delta_lon = lon2_rad - lon1_rad
    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(delta_lon / 2) ** 2
    )
    central_angle = 2 * math.atan2(
        math.sqrt(haversine), math.sqrt(1 - haversine)
    )
    distance_nm = 3440.065 * central_angle

    assert distance_nm == pytest.approx(4962, abs=15)
