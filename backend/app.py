"""
FastAPI backend for the Freight Chartering Decision Support System.

Orchestrates all modules: forecasting, vessel recommendation,
risk flags, and idle-time analysis.

Origin ports (overseas loading ports) and destination ports (Indian East
Coast discharge ports) are served from separate reference files.
"""

import os
import sys
import json
import math
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Query, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Add project root to path so modules can be imported
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, PROJECT_ROOT)

from backend.service import (
    load_reference_data,
    load_routes_data,
    optimize_procurement_schedule,
    recommend_voyage,
    _using_synthetic_data,
)

# Check if using synthetic data
USING_SYNTHETIC = True  # Will be updated at startup


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Print data source status on startup."""
    global USING_SYNTHETIC
    try:
        USING_SYNTHETIC = _using_synthetic_data()
        if not USING_SYNTHETIC:
            print("=" * 70)
            print("INFO: Using REAL Baltic Dry Index market data (2020-2026)")
            print("=" * 70)
    except Exception:
        USING_SYNTHETIC = False
    yield


app = FastAPI(
    title="Freight Chartering Decision Support System",
    description="Margdarshak - Decision support dashboard for international bulk cargo shipping",
    version="1.1.0",
    lifespan=lifespan,
)

# CORS middleware — must be added before routes
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _sanitize_nonfinite(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {
            key: _sanitize_nonfinite(item) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_nonfinite(item) for item in value]
    return value


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(request, exc):
    return JSONResponse(
        status_code=422,
        content={
            "detail": jsonable_encoder(
                _sanitize_nonfinite(exc.errors())
            )
        },
    )


NonNegativeFloat = Annotated[
    float, Field(ge=0.0, allow_inf_nan=False)
]
PositiveFloat = Annotated[
    float, Field(gt=0.0, allow_inf_nan=False)
]
RiskAversionFloat = Annotated[
    float, Field(ge=0.0, le=1.0, allow_inf_nan=False)
]


class OptimizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin_ports: list[str] = Field(..., min_length=1)
    dest_port: str = Field(..., min_length=1)
    period_demand_t: list[NonNegativeFloat] = Field(
        ..., min_length=1, max_length=24
    )
    initial_inventory_t: NonNegativeFloat
    safety_stock_t: NonNegativeFloat
    max_inventory_t: NonNegativeFloat
    trading_days_per_period: int = Field(20, gt=0, le=60)
    risk_aversion_p90: RiskAversionFloat = 0.25
    inventory_holding_usd_per_t_per_period: NonNegativeFloat = 1.5
    max_shipments_per_period: int = Field(2, ge=0)
    allow_lightening: bool = True
    vessel_classes: list[str] | None = None
    baseline_vessel_classes: list[str] = Field(
        default_factory=lambda: ["Panamax"], min_length=1
    )
    scenario_weights: dict[str, NonNegativeFloat] | None = None
    time_limit_seconds: float = Field(10.0, gt=0, le=60.0)
    enforce_lead_time: bool = Field(
        default=False,
        description="Model ocean voyage transit lag between charter period and arrival period",
    )
    in_transit_arrivals_t: (
        list[Annotated[float, Field(ge=0)]] | None
    ) = Field(
        default=None,
        description="Pre-chartered cargo already at sea arriving in each period (tonnes)",
    )

    @field_validator("origin_ports", "baseline_vessel_classes")
    @classmethod
    def validate_required_names(cls, values):
        for value in values:
            if not value.strip():
                raise ValueError("Names must be non-empty strings")
        return values

    @field_validator("dest_port")
    @classmethod
    def validate_dest_port(cls, value):
        if not value.strip():
            raise ValueError("dest_port must be a non-empty string")
        return value

    @field_validator("vessel_classes")
    @classmethod
    def validate_optional_vessel_classes(cls, values):
        if values is not None:
            if not values or any(not value.strip() for value in values):
                raise ValueError(
                    "vessel_classes must contain non-empty strings"
                )
        return values

    @field_validator("in_transit_arrivals_t")
    @classmethod
    def validate_finite_in_transit_arrivals(cls, values):
        if values is not None:
            for value in values:
                if not math.isfinite(value):
                    raise ValueError(
                        "in_transit_arrivals_t must contain finite numbers"
                    )
        return values

    @model_validator(mode="after")
    def validate_inventory_bounds(self):
        if self.safety_stock_t > self.max_inventory_t:
            raise ValueError(
                "safety_stock_t must be less than or equal to max_inventory_t"
            )
        if (
            self.in_transit_arrivals_t is not None
            and len(self.in_transit_arrivals_t) != len(self.period_demand_t)
        ):
            raise ValueError(
                "in_transit_arrivals_t must match the length of period_demand_t"
            )
        return self


@app.get("/api/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "margdarshak-freight-api"}


@app.get("/api/ports")
async def get_ports():
    """Return destination ports (Indian East Coast) for the frontend dropdown."""
    _, _, dest_ports = load_reference_data()
    return dest_ports


@app.get("/api/origin-ports")
async def get_origin_ports():
    """Return origin ports (overseas loading ports) for the frontend dropdown."""
    _, origin_ports, _ = load_reference_data()
    return origin_ports


@app.get("/api/routes")
async def get_routes():
    """Return precomputed mathematical route distances and voyage metrics."""
    return load_routes_data()


@app.get("/api/recommend")
def recommend(
    cargo_qty: float = Query(..., description="Cargo quantity in tonnes", gt=0),
    origin: str = Query(..., description="Origin port name (overseas loading port)"),
    destination: str = Query(..., description="Destination port name (Indian East Coast)"),
    horizon_days: int = Query(90, description="Forecast horizon in days", ge=7, le=365),
):
    """
    Main recommendation endpoint.

    Orchestrates: forecast -> vessel recommendation -> risk flags -> idle-time flags.

    Origin port must be an overseas loading port (from origin_ports.json).
    Destination port must be an Indian East Coast port (from ports.json).
    """
    if not math.isfinite(cargo_qty):
        raise HTTPException(
            status_code=422,
            detail="cargo_qty must be a finite number",
        )

    try:
        return recommend_voyage(cargo_qty, origin, destination, horizon_days)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Required data file not found: {exc}. If the missing file is "
                "the processed BDI dataset, run data/clean.py to generate "
                "data/processed/bdi_clean.csv."
            ),
        )


@app.post("/api/optimize")
def optimize_procurement(request: OptimizeRequest):
    """Run Stage 3 stochastic procurement optimization and baseline compare."""
    try:
        return optimize_procurement_schedule(
            origin_ports=request.origin_ports,
            dest_port=request.dest_port,
            period_demand_t=request.period_demand_t,
            initial_inventory_t=request.initial_inventory_t,
            safety_stock_t=request.safety_stock_t,
            max_inventory_t=request.max_inventory_t,
            trading_days_per_period=request.trading_days_per_period,
            risk_aversion_p90=request.risk_aversion_p90,
            inventory_holding_usd_per_t_per_period=(
                request.inventory_holding_usd_per_t_per_period
            ),
            max_shipments_per_period=request.max_shipments_per_period,
            allow_lightening=request.allow_lightening,
            vessel_classes=request.vessel_classes,
            baseline_vessel_classes=request.baseline_vessel_classes,
            scenario_weights=request.scenario_weights,
            time_limit_seconds=request.time_limit_seconds,
            enforce_lead_time=request.enforce_lead_time,
            in_transit_arrivals_t=request.in_transit_arrivals_t,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Required data file not found: {exc}. If the missing file is "
                "the processed BDI dataset, run data/clean.py to generate "
                "data/processed/bdi_clean.csv."
            ),
        )
