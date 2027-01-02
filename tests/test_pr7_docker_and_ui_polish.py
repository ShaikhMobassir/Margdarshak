"""Regression tests for PR7 Docker packaging and UI formatting polish."""

import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class _FakeColumn:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeStreamlit:
    def __init__(self):
        self.markdowns = []
        self.dataframes = []
        self.column_config = SimpleNamespace(
            NumberColumn=lambda **kwargs: kwargs,
        )

    def markdown(self, body, **kwargs):
        self.markdowns.append(str(body))

    def columns(self, spec):
        count = spec if isinstance(spec, int) else len(spec)
        return [_FakeColumn() for _ in range(count)]

    def number_input(self, *args, **kwargs):
        return 0.0

    def dataframe(self, df, **kwargs):
        self.dataframes.append(df)

    def altair_chart(self, *args, **kwargs):
        pass

    def line_chart(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass

    def caption(self, *args, **kwargs):
        pass


def test_docker_packaging_files_exist():
    assert (ROOT / "Dockerfile").is_file()
    assert (ROOT / ".dockerignore").is_file()


def test_dockerignore_excludes_build_context_clutter():
    lines = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    required = {
        ".git",
        ".venv",
        "__pycache__",
        "*.pyc",
        ".pytest_cache",
        "artifacts/*.pkl",
        "tests",
        "docs",
    }
    assert required.issubset(lines)


def test_dockerfile_is_reproducible_runtime_image():
    content = (ROOT / "Dockerfile").read_text()
    lowered = content.lower()

    assert re.search(r"(?im)^\s*FROM\s+python:3\.12-slim\b", content)
    assert re.search(r"PYTHONDONTWRITEBYTECODE\s*=\s*1", content)
    assert re.search(r"PYTHONUNBUFFERED\s*=\s*1", content)
    assert re.search(r"PIP_NO_CACHE_DIR\s*=\s*1", content)

    pip_lines = [
        line for line in content.splitlines() if "pip install" in line.lower()
    ]
    assert pip_lines
    assert all("requirements.txt" in line for line in pip_lines)
    assert "requirements-dev.txt" not in content
    assert "requirements-optional.txt" not in content

    copy_lines = [
        line for line in content.splitlines() if line.strip().upper().startswith("COPY")
    ]
    assert any(re.search(r"\bbackend/?(\s|$)", line) for line in copy_lines)
    assert any(re.search(r"\bfrontend/?(\s|$)", line) for line in copy_lines)
    assert any(re.search(r"\bdata/?(\s|$)", line) for line in copy_lines)

    assert re.search(
        r"python\s+-m\s+backend\.forecasting\.train\b", content
    )

    users = re.findall(r"(?im)^\s*USER\s+(\S+)", content)
    assert users
    assert users[-1].split(":")[0].lower() not in {"root", "0"}

    expose_tokens = set()
    for match in re.finditer(r"(?im)^\s*EXPOSE\s+(.+)$", content):
        expose_tokens.update(match.group(1).split())
    assert {"8000", "8501"}.issubset(expose_tokens)

    cmd_match = re.search(r"(?im)^\s*CMD\s+(.+)$", content)
    assert cmd_match
    cmd = cmd_match.group(1).lower()
    assert "streamlit" in cmd
    assert "frontend/streamlit_app.py" in cmd
    assert "0.0.0.0" in cmd
    assert "8501" in cmd
    assert "headless" in cmd
    assert "python:3.12-slim" in lowered


def test_dockerfile_installs_libgomp_and_owns_app_directory():
    requirements = (ROOT / "requirements.txt").read_text().lower()
    content = (ROOT / "Dockerfile").read_text()

    if "lightgbm" in requirements:
        assert "apt-get update" in content
        assert re.search(r"apt-get\s+install[^\n]*libgomp1", content)
        assert "rm -rf /var/lib/apt/lists/*" in content

    user_match = re.search(r"(?im)^\s*USER\s+\S+", content)
    assert user_match
    before_user = content[: user_match.start()]
    assert re.search(r"\bchown\s+app:app\s+/app(?:\s|$)", before_user)


def test_ci_includes_docker_smoke_job_and_keeps_existing_checks():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    docker_job = re.search(
        r"(?ms)^  docker:\s*\n(.*?)(?=^  [A-Za-z0-9_-]+:|\Z)", ci
    )
    assert docker_job
    block = docker_job.group(1)
    assert "runs-on: ubuntu-latest" in block
    assert "docker build -t margdarshak:ci ." in block
    assert (
        "docker run --rm margdarshak:ci test -f /app/artifacts/model_bdi.pkl"
        in block
    )
    assert "http://127.0.0.1:8000/api/health" in block
    assert "http://127.0.0.1:8501/_stcore/health" in block
    assert "200" in block
    assert "docker rm -f" in block

    assert 'python-version: ["3.11", "3.12"]' in ci
    assert "Run tests (clean checkout auto-trains missing model)" in ci
    assert "Validate forecasting model" in ci
    assert "Static hygiene checks" in ci


def test_tab1_rate_ribbon_formats_usd_per_day_with_commas(monkeypatch):
    from frontend.tabs import cost_timing

    fake_st = _FakeStreamlit()
    monkeypatch.setattr(cost_timing, "st", fake_st)
    monkeypatch.setattr(cost_timing, "stale_data_banner_html", lambda *_: "")
    monkeypatch.setattr(
        cost_timing, "estimate_direct_voyage_scenarios", lambda *a, **k: None
    )

    data = {
        "forecast": [],
        "vessel_recommendations": [],
        "metadata": {
            "rate_lookup": {
                "capesize": 38759.88,
                "panamax": 12345.67,
            },
            "avg_bdi_forecast": 2000.0,
        },
        "market_timing": {},
    }

    cost_timing.render_cost_timing_tab(
        data=data,
        cargo_qty=70000,
        origin="Newcastle (Australia)",
        destination="Paradip",
        horizon_days=90,
        origin_ports={},
        dest_ports={},
    )

    combined = "\n".join(fake_st.markdowns)
    assert "$38,759.88/day" in combined
    assert "$12,345.67/day" in combined
    assert "$38759.88/day" not in combined


def test_tab4_bdi_bands_dataframe_rounds_to_two_decimals(monkeypatch):
    from frontend.tabs import procurement_optimizer

    fake_st = _FakeStreamlit()
    monkeypatch.setattr(procurement_optimizer, "st", fake_st)

    result = {
        "optimizer": {
            "status": "OPTIMAL",
            "expected_cost_usd": 1000.0,
            "scenario_costs": {"p90": {"total_cost_usd": 1200.0}},
        },
        "baseline": {"status": "OPTIMAL"},
        "comparison": {},
        "inputs": {},
        "cost_basis": "scenario_assumptions_unverified",
        "forecast_periods": {
            "p10": [2663.8849999999998],
            "p50": [2700.126],
            "p90": [2800.9949999999998],
            "period_date_ranges": [
                {
                    "period": 0,
                    "start_ds": "2026-09-02",
                    "end_ds": "2026-09-29",
                }
            ],
        },
    }

    procurement_optimizer._render_procurement_optimizer_results(result)

    band_frames = [
        df
        for df in fake_st.dataframes
        if {"BDI p10", "BDI p50", "BDI p90"}.issubset(df.columns)
    ]
    assert len(band_frames) == 1
    forecast_df = band_frames[0]
    assert isinstance(forecast_df, pd.DataFrame)
    assert forecast_df["BDI p10"].iloc[0] == pytest.approx(2663.88)
    assert forecast_df["BDI p50"].iloc[0] == pytest.approx(2700.13)
    assert forecast_df["BDI p90"].iloc[0] == pytest.approx(2800.99)
    assert str(forecast_df["BDI p10"].iloc[0]) == "2663.88"
