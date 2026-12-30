"""PR 2A cleanup tests: BDI API key support, removed orphans, Tab 2 UI."""

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import data.refresh_bdi as refresh_bdi
import frontend.tabs.feasibility as feasibility


class _FakeResponse:
    status = 200

    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.mark.parametrize("via_env", [False, True])
def test_refresh_bdi_fetch_appends_api_key_from_arg_or_env(
    tmp_path, monkeypatch, via_env
):
    captured_urls = []
    payload = b"Date,Close\n2026-12-29,3100.0\n"

    def fake_urlopen(request, timeout=None):
        captured_urls.append(request.full_url)
        return _FakeResponse(payload)

    def fake_train(processed_path, model_dir):
        return None

    monkeypatch.setattr(refresh_bdi.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(refresh_bdi, "_train_bdi_model", fake_train)

    argv = [
        "--fetch",
        "--processed-path",
        str(tmp_path / "bdi_clean.csv"),
        "--model-dir",
        str(tmp_path / "artifacts"),
    ]
    if via_env:
        monkeypatch.setenv("STOOQ_API_KEY", "env-key")
        expected_key = "env-key"
    else:
        monkeypatch.delenv("STOOQ_API_KEY", raising=False)
        argv.extend(["--api-key", "arg-key"])
        expected_key = "arg-key"

    exit_code = refresh_bdi.main(argv)

    assert exit_code == 0
    assert captured_urls == [
        f"{refresh_bdi.STOOQ_BDI_URL}&apikey={expected_key}"
    ]


@pytest.mark.parametrize(
    "relative_path",
    [
        "data/generate_routes.py",
        "backend/requirements.txt",
        "backend/forecasting/fuel_regressor.py",
        "backend/forecasting/test_w2b.py",
    ],
)
def test_orphaned_files_do_not_exist(relative_path):
    assert not (PROJECT_ROOT / relative_path).exists()


class _Context:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeStreamlit:
    def __init__(self):
        self.markdown_calls = []
        self.dataframes = []

    def markdown(self, body, **kwargs):
        self.markdown_calls.append(str(body))

    def dataframe(self, frame, **kwargs):
        self.dataframes.append(frame)

    def columns(self, count):
        return [_Context() for _ in range(count)]

    def expander(self, *args, **kwargs):
        return _Context()

    def pydeck_chart(self, *args, **kwargs):
        return None

    def info(self, *args, **kwargs):
        return None


class _DummyPdk:
    class Deck:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class Layer:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs


def _render_feasibility(monkeypatch, adjustment_factor):
    fake_st = _FakeStreamlit()
    monkeypatch.setattr(feasibility, "st", fake_st)
    monkeypatch.setattr(feasibility, "pdk", _DummyPdk)
    data = {
        "metadata": {
            "route_distance_nm": 5000,
            "route_adjusted_distance_nm": 5500,
            "route_sea_days": 17.6,
            "route_adjustment_factor": adjustment_factor,
        },
        "vessel_recommendations": [
            {
                "vessel_class": "Panamax",
                "feasible": True,
                "dwt_min": 65000,
                "dwt_max": 80000,
                "draft_m": 13.5,
                "beam_m": 32.3,
                "loa_m": 225.0,
                "sea_days": 17.6,
                "berth_days": 4.0,
                "daily_charter_rate": None,
                "total_cost": None,
                "rate_per_tonne": None,
            }
        ],
    }
    feasibility.render_feasibility_tab(
        data,
        cargo_qty=70000.0,
        origin="Newcastle (Australia)",
        destination="Paradip",
        origin_ports={
            "Newcastle (Australia)": {
                "lat": -32.9,
                "lon": 151.8,
                "max_draft_m": 16.0,
            }
        },
        dest_ports={
            "Paradip": {
                "lat": 20.3,
                "lon": 86.7,
                "max_draft_m": 18.0,
            }
        },
    )
    return fake_st


def test_feasibility_tab_cached_route_hides_na_cost_columns(monkeypatch):
    fake_st = _render_feasibility(monkeypatch, adjustment_factor=1.0)
    rendered = "\n".join(fake_st.markdown_calls)

    assert "PORT & VESSEL BOUNDARIES VERIFIED" not in rendered
    assert "PHYSICAL CONSTRAINTS SATISFIED" in rendered
    assert "Haversine base:" not in rendered
    assert "Cached searoute sea-lane distance" in rendered

    vessel_table = fake_st.dataframes[-1]
    for cost_column in (
        "Charter Day Rate",
        "Total Voyage Cost",
        "Freight Rate ($/t)",
    ):
        assert cost_column not in vessel_table.columns
    assert (
        not vessel_table.astype(str)
        .apply(lambda column: column.str.contains("N/A", regex=False))
        .any()
        .any()
    )


def test_feasibility_tab_haversine_fallback_subtext(monkeypatch):
    fake_st = _render_feasibility(monkeypatch, adjustment_factor=1.10)
    rendered = "\n".join(fake_st.markdown_calls)

    assert "Cached searoute sea-lane distance" not in rendered
    assert "Haversine fallback: 5,000 nm (1.10x factor)" in rendered
