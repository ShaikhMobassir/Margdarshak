#!/usr/bin/env python3
"""Capture a read-only Stage 1 baseline as JSON."""

import argparse
import csv
import importlib.util
import json
import math
import os
import pickle
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RATE_LOOKUP = {
    "capesize": 28.50,
    "panamax": 22.10,
    "supramax": 18.70,
    "handysize": 14.20,
    "bdi": 21.80,
}


def load_module(module_name, relative_path):
    """Load a repository module without requiring package imports."""
    module_path = PROJECT_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def error_string(exc):
    return f"{type(exc).__name__}: {exc}"


def normalize_csv_name(path):
    """Normalize a CSV basename for duplicate-name hygiene checks."""
    basename = PurePosixPath(path).name.casefold()
    return re.sub(r"[^a-z0-9]+", "_", basename).strip("_")


def git_hygiene_snapshot():
    completed = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    tracked_paths = sorted(path for path in completed.stdout.split("\0") if path)

    normalized_csv_paths = defaultdict(list)
    for path in tracked_paths:
        if PurePosixPath(path).name.lower().endswith(".csv"):
            normalized_csv_paths[normalize_csv_name(path)].append(path)

    duplicate_csv_names = [
        {"normalized_name": name, "paths": sorted(paths)}
        for name, paths in sorted(normalized_csv_paths.items())
        if len(paths) > 1
    ]

    return {
        "git_tracked_file_count": len(tracked_paths),
        "tracked_hygiene_violations": {
            "all_code_md": [
                path for path in tracked_paths
                if PurePosixPath(path).name == "ALL_CODE.md"
            ],
            "pkl": [path for path in tracked_paths if path.lower().endswith(".pkl")],
            "pyc": [path for path in tracked_paths if path.lower().endswith(".pyc")],
            "duplicate_normalized_csv_names": duplicate_csv_names,
            "csv_name_normalization": (
                "Casefold basename, replace each [^a-z0-9]+ run with '_', "
                "then strip leading/trailing '_'."
            ),
        },
    }


def summary_count(output, label):
    matches = re.findall(rf"(\d+)\s+{label}\b", output)
    return int(matches[-1]) if matches else None


def pytest_snapshot():
    result = {
        "command": [".venv/bin/pytest", "-q"],
        "returncode": None,
        "passed_count": None,
        "failed_count": None,
        "collected_count": None,
        "stdout": "",
        "stderr": "",
    }
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTEST_ADDOPTS"] = (
        f"{env.get('PYTEST_ADDOPTS', '')} -p no:cacheprovider"
    ).strip()

    try:
        completed = subprocess.run(
            [".venv/bin/pytest", "-q"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        result["error"] = error_string(exc)
        return result

    result["returncode"] = completed.returncode
    result["stdout"] = completed.stdout
    result["stderr"] = completed.stderr
    output = f"{completed.stdout}\n{completed.stderr}"

    passed = summary_count(output, "passed")
    failed = summary_count(output, "failed")
    result["passed_count"] = passed if passed is not None else 0
    result["failed_count"] = failed if failed is not None else 0

    collected_matches = re.findall(r"collected\s+(\d+)\s+items?\b", output)
    if collected_matches:
        result["collected_count"] = int(collected_matches[-1])
    elif re.search(r"\bno tests ran\b", output):
        result["collected_count"] = 0
    elif "error during collection" not in output:
        outcome_labels = (
            "passed", "failed", "skipped", "xfailed", "xpassed", "deselected"
        )
        outcome_counts = [summary_count(output, label) for label in outcome_labels]
        if any(count is not None for count in outcome_counts):
            result["collected_count"] = sum(
                count for count in outcome_counts if count is not None
            )

    if result["collected_count"] is None:
        result["error"] = "Could not determine pytest collected count from output."
    return result


def finite_float(value):
    if value is None:
        return None
    converted = float(value)
    return converted if math.isfinite(converted) else None


def prophet_metrics_snapshot(validate):
    indices = ("bdi", "bci", "bpi", "bsi", "bhsi")
    models = {}
    for index in indices:
        model_path = Path(validate.SCRIPT_DIR) / f"model_{index}.pkl"
        entry = {
            "model_path": str(model_path.relative_to(PROJECT_ROOT)),
            "model_type": None,
            "status": None,
            "cv_mape_pct": None,
            "heldout_mape_pct": None,
        }
        if not model_path.exists():
            entry["status"] = "missing"
            models[index] = entry
            continue

        try:
            with model_path.open("rb") as model_file:
                model_data = pickle.load(model_file)
            model_type = model_data["type"]
            entry["model_type"] = model_type
            if model_type != "prophet":
                entry["status"] = "skipped_non_prophet"
            else:
                cv_mape, heldout_mape = validate.validate_prophet(model_data, index)
                entry["status"] = "ok"
                entry["cv_mape_pct"] = finite_float(cv_mape)
                entry["heldout_mape_pct"] = finite_float(heldout_mape)
        except Exception as exc:
            entry["status"] = "error"
            entry["error"] = error_string(exc)
        models[index] = entry

    return {"models": models}


def empty_class_counts(vessel_specs):
    return {
        vessel_name: {"feasible_count": 0, "infeasible_count": 0}
        for vessel_name in vessel_specs
    }


def recommendation_snapshot(recommend):
    vessel_specs, origin_ports, dest_ports = recommend.load_reference_data()
    runs = []

    for cargo_qty_t in (100000, 30000):
        run = {
            "cargo_qty_t": cargo_qty_t,
            "lane_count": len(origin_ports) * len(dest_ports),
            "class_count": len(vessel_specs),
            "evaluation_count": 0,
            "feasible_count": 0,
            "infeasible_count": 0,
            "by_class": empty_class_counts(vessel_specs),
            "by_lane": {},
            "haldia": {
                "lane_count": 0,
                "evaluation_count": 0,
                "feasible_count": 0,
                "infeasible_count": 0,
                "by_class": empty_class_counts(vessel_specs),
                "by_origin": {},
            },
        }

        for origin_port in origin_ports:
            for dest_port in dest_ports:
                lane_name = f"{origin_port} -> {dest_port}"
                results = recommend.recommend_vessel(
                    cargo_qty_t, origin_port, dest_port, RATE_LOOKUP
                )
                feasible_classes = sorted(
                    item["vessel_class"] for item in results if item["feasible"]
                )
                infeasible_classes = sorted(
                    item["vessel_class"] for item in results if not item["feasible"]
                )
                lane = {
                    "feasible_count": len(feasible_classes),
                    "infeasible_count": len(infeasible_classes),
                    "feasible_classes": feasible_classes,
                    "infeasible_classes": infeasible_classes,
                }
                run["by_lane"][lane_name] = lane
                run["evaluation_count"] += len(results)
                run["feasible_count"] += lane["feasible_count"]
                run["infeasible_count"] += lane["infeasible_count"]

                for vessel_name in feasible_classes:
                    run["by_class"][vessel_name]["feasible_count"] += 1
                for vessel_name in infeasible_classes:
                    run["by_class"][vessel_name]["infeasible_count"] += 1

                if dest_port == "Haldia":
                    haldia = run["haldia"]
                    haldia["lane_count"] += 1
                    haldia["evaluation_count"] += len(results)
                    haldia["feasible_count"] += lane["feasible_count"]
                    haldia["infeasible_count"] += lane["infeasible_count"]
                    haldia["by_origin"][origin_port] = {
                        "feasible_count": lane["feasible_count"],
                        "infeasible_count": lane["infeasible_count"],
                    }
                    for vessel_name in feasible_classes:
                        haldia["by_class"][vessel_name]["feasible_count"] += 1
                    for vessel_name in infeasible_classes:
                        haldia["by_class"][vessel_name]["infeasible_count"] += 1

        runs.append(run)

    return {
        "rate_lookup": RATE_LOOKUP,
        "rate_lookup_source": (
            "backend/vessel_recommender/recommend.py demonstration mock_rates"
        ),
        "runs": runs,
    }


def route_snapshot(recommend):
    _, origin_ports, dest_ports = recommend.load_reference_data()
    origin_name = "Newcastle (Australia)"
    dest_name = "Gangavaram"
    origin = origin_ports[origin_name]
    destination = dest_ports[dest_name]
    routes = recommend.load_routes_data()
    results = recommend.recommend_vessel(
        100000, origin_name, dest_name, RATE_LOOKUP
    )
    route = results[0]

    return {
        "origin": origin_name,
        "destination": dest_name,
        "origin_lat": origin["lat"],
        "origin_lon": origin["lon"],
        "origin_lat_ref": origin.get("lat_ref"),
        "origin_lat_used": origin.get("lat_ref", origin["lat"]),
        "origin_lon_used": origin["lon"],
        "destination_lat": destination["lat"],
        "destination_lon": destination["lon"],
        "distance_source": (
            "routes_json"
            if origin_name in routes and dest_name in routes[origin_name]
            else "haversine"
        ),
        "distance_nm": route["distance_nm"],
        "adjusted_distance_nm": route["adjusted_distance_nm"],
    }


def bdi_csv_snapshot():
    csv_path = PROJECT_ROOT / "data" / "processed" / "bdi_clean.csv"
    row_count = 0
    weekend_count = 0
    minimum_date = None
    maximum_date = None

    with csv_path.open("r", encoding="utf-8", newline="") as csv_file:
        for row in csv.DictReader(csv_file):
            row_count += 1
            date_value = datetime.fromisoformat(
                row["date"].strip().replace("Z", "+00:00")
            ).date()
            if minimum_date is None or date_value < minimum_date:
                minimum_date = date_value
            if maximum_date is None or date_value > maximum_date:
                maximum_date = date_value
            if date_value.weekday() >= 5:
                weekend_count += 1

    return {
        "path": "data/processed/bdi_clean.csv",
        "row_count": row_count,
        "start_date": minimum_date.isoformat() if minimum_date else None,
        "end_date": maximum_date.isoformat() if maximum_date else None,
        "weekend_count": weekend_count,
        "weekend_share": weekend_count / row_count if row_count else None,
        "weekend_share_pct": (
            100.0 * weekend_count / row_count if row_count else None
        ),
    }


def build_snapshot():
    snapshot = {}
    try:
        snapshot.update(git_hygiene_snapshot())
    except Exception as exc:
        snapshot["git_tracked_file_count"] = None
        snapshot["tracked_hygiene_violations"] = {"error": error_string(exc)}

    snapshot["pytest"] = pytest_snapshot()

    try:
        validate = load_module(
            "stage1_validate", "backend/forecasting/validate.py"
        )
        snapshot["prophet_metrics"] = prophet_metrics_snapshot(validate)
    except Exception as exc:
        snapshot["prophet_metrics"] = {"error": error_string(exc), "models": {}}

    try:
        recommend = load_module(
            "stage1_recommend", "backend/vessel_recommender/recommend.py"
        )
    except Exception as exc:
        message = error_string(exc)
        snapshot["recommendation_feasibility"] = {"error": message}
        snapshot["newcastle_australia_to_gangavaram"] = {"error": message}
    else:
        try:
            snapshot["recommendation_feasibility"] = recommendation_snapshot(recommend)
        except Exception as exc:
            snapshot["recommendation_feasibility"] = {"error": error_string(exc)}
        try:
            snapshot["newcastle_australia_to_gangavaram"] = route_snapshot(recommend)
        except Exception as exc:
            snapshot["newcastle_australia_to_gangavaram"] = {
                "error": error_string(exc)
            }

    try:
        snapshot["bdi_clean_csv"] = bdi_csv_snapshot()
    except Exception as exc:
        snapshot["bdi_clean_csv"] = {"error": error_string(exc)}

    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="Destination JSON path")
    args = parser.parse_args()

    output_path = Path(args.out)
    if not output_path.is_absolute():
        output_path = PROJECT_ROOT / output_path
    output_path.parent.mkdir(parents=True, exist_ok=True)

    snapshot = build_snapshot()
    output_path.write_text(
        json.dumps(snapshot, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
