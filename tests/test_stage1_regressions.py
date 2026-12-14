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

from backend.rules.idle_time import check_idle_time_risk
from backend.vessel_recommender.recommend import (
    load_reference_data,
    recommend_vessel,
)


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


def test_r5_feasibility_coverage():
    _, origin_ports, destination_ports = load_reference_data()
    rate_lookup_usd_per_day = {"bdi": 20_000}
    lane_count = 0
    capesize_feasible = False
    haldia_feasible = False

    for origin_name in origin_ports:
        for destination_name in destination_ports:
            lane_count += 1
            results = recommend_vessel(
                100_000,
                origin_name,
                destination_name,
                rate_lookup_usd_per_day,
            )
            if any(
                result["vessel_class"] == "Capesize" and result["feasible"]
                for result in results
            ):
                capesize_feasible = True

            if destination_name == "Haldia":
                results = recommend_vessel(
                    30_000,
                    origin_name,
                    destination_name,
                    rate_lookup_usd_per_day,
                )
                if any(result["feasible"] for result in results):
                    haldia_feasible = True

    assert lane_count == 30
    assert capesize_feasible, (
        "No origin-destination lane accepts a feasible Capesize at 100000 t"
    )
    assert haldia_feasible, (
        "No origin-Haldia lane has a feasible vessel class at 30000 t"
    )


def test_r6_charterer_contract_rule():
    vessel_spec = {"dwt_max": 100_000}
    values = [2000, 2000, 1000, 1000]

    def forecast(values):
        return [
            {
                "ds": f"2026-09-{index + 1:02d}",
                "yhat": value,
                "yhat_lower": value,
                "yhat_upper": value,
            }
            for index, value in enumerate(values)
        ]

    falling_flags = check_idle_time_risk(
        vessel_spec, 100_000, forecast(values)
    )
    falling_message = next(
        flag["message"]
        for flag in falling_flags
        if flag["type"] == "declining_market"
    ).upper()
    assert "SPOT" in falling_message
    assert not re.search(r"\bCOA\b", falling_message)

    rising_flags = check_idle_time_risk(
        vessel_spec, 100_000, forecast(list(reversed(values)))
    )
    rising_message = next(
        flag["message"]
        for flag in rising_flags
        if flag["type"] == "rising_market"
    ).upper()
    assert "COA" in rising_message
    assert not re.search(r"\bSPOT\b", rising_message)


def test_r7_no_magnitude_based_unit_conversions():
    python_paths = sorted((PROJECT_ROOT / "backend").rglob("*.py"))
    python_paths.append(PROJECT_ROOT / "frontend/streamlit_app.py")
    multiplier_literals = {1.25, 1.05, 0.95, 0.85}
    violations = []

    def contains_rate_name(node):
        return any(
            (
                isinstance(child, ast.Name)
                and "rate" in child.id.casefold()
            )
            or (
                isinstance(child, ast.Attribute)
                and "rate" in child.attr.casefold()
            )
            for child in ast.walk(node)
        )

    def is_whitelisted(node, whitelisted_lines):
        return (
            hasattr(node, "lineno")
            and node.lineno in whitelisted_lines
        )

    for path in python_paths:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        whitelisted_lines = {
            line_number
            for line_number, line in enumerate(source.splitlines(), start=1)
            if "# unit-whitelist:" in line
        }
        relative_path = path.relative_to(PROJECT_ROOT)

        for node in ast.walk(tree):
            if is_whitelisted(node, whitelisted_lines):
                continue

            if isinstance(node, ast.Compare):
                for operator, comparator in zip(node.ops, node.comparators):
                    if (
                        isinstance(operator, ast.Lt)
                        and isinstance(comparator, ast.Constant)
                        and comparator.value == 1000
                        and contains_rate_name(node.left)
                    ):
                        violations.append(
                            f"{relative_path}:{node.lineno}: rate comparison against 1000"
                        )

            if isinstance(node, ast.BinOp):
                if (
                    isinstance(node.op, ast.Mult)
                    and contains_rate_name(node)
                    and any(
                        isinstance(child, ast.Constant)
                        and child.value == 1000
                        and not is_whitelisted(child, whitelisted_lines)
                        for child in (node.left, node.right)
                    )
                ):
                    violations.append(
                        f"{relative_path}:{node.lineno}: rate multiplication by 1000"
                    )

                if (
                    isinstance(node.op, ast.Div)
                    and isinstance(node.left, ast.Name)
                    and node.left.id in {"avg_bdi", "avg_sub", "mt_rate"}
                    and isinstance(node.right, ast.Constant)
                    and node.right.value == 100
                ):
                    violations.append(
                        f"{relative_path}:{node.lineno}: index/rate division by 100"
                    )

            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, (int, float))
                and not isinstance(node.value, bool)
                and node.value in multiplier_literals
            ):
                violations.append(
                    f"{relative_path}:{node.lineno}: class-multiplier literal {node.value}"
                )

    assert not violations, "Forbidden unit inference/conversions:\n" + "\n".join(
        violations
    )
