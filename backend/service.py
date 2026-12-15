"""Streamlit-free facade for backend orchestration used by the frontend."""

import backend.forecasting.forecast as _forecast
import backend.rules.idle_time as _idle_time
import backend.vessel_recommender.recommend as _recommend


def get_forecast(vessel_class="bdi", horizon_days=90):
    """Return the existing forecast result without modification."""
    return _forecast.get_forecast(vessel_class, horizon_days)


def recommend_vessel(cargo_qty_tonnes, origin_port, dest_port, rate_lookup):
    """Return the existing vessel recommendations without modification."""
    return _recommend.recommend_vessel(
        cargo_qty_tonnes,
        origin_port,
        dest_port,
        rate_lookup,
    )


def check_idle_time_risk(recommended_vessel_spec, cargo_qty_tonnes, forecast_data):
    """Return the existing idle-time and contracting advice without modification."""
    return _idle_time.check_idle_time_risk(
        recommended_vessel_spec,
        cargo_qty_tonnes,
        forecast_data,
    )
