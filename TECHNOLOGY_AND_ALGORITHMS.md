# Technology Stack & Algorithmic Architecture

**Project:** Maritime Freight Decision Support System (`Margdarshak`)  
**Purpose:** Current classification of the languages, frameworks, data sources, mathematical models, and operational safeguards used by the codebase. This document describes the implementation as it exists now, including known limitations and unverified assumptions.

---

## 1. System Architecture Overview

Margdarshak exposes two entrypoints over one shared Python service layer. The Streamlit dashboard (`frontend/streamlit_app.py` and its tabs) imports and calls `backend/service.py` directly in-process, while FastAPI (`backend/app.py`) exposes the same `backend/service.py` orchestration layer as a standalone REST API. Neither entrypoint duplicates forecasting, vessel economics, risk, or procurement optimizer logic.

```mermaid
flowchart TB
    subgraph UI["Frontend (frontend/streamlit_app.py, styles.py, tabs/)"]
        T1["Tab 1: Cost & Timing"]
        T2["Tab 2: Feasibility"]
        T3["Tab 3: Risk Analysis"]
        T4["Tab 4: Procurement Optimizer"]
        Style["Custom CSS (styles.py)"]
        Charts["Altair / Pydeck / SVG"]
    end

    subgraph API["Entrypoints & Shared Orchestration (backend/app.py, service.py)"]
        FastAPI["FastAPI REST API + Pydantic (standalone)"]
        Service["backend.service shared orchestration (in-process)"]
    end

    subgraph Forecast["Forecasting (backend/forecasting/)"]
        ARIMA["Statsmodels ARIMA (default, 80% PI)"]
        Prophet["Prophet (opt-in via --engine prophet)"]
        Fresh["get_data_freshness() stale guard"]
        Refresh["data/refresh_bdi.py"]
    end

    subgraph Logistics["Routing, Feasibility & Rules"]
        Routes["Cached searoute distances (routes.json)"]
        Feas["Draft/LOA/beam/DWT feasibility"]
        Risk["Composite risk engine"]
        Timing["Market timing verdicts"]
    end

    subgraph Optimizer["Stage 3 Optimizer (backend/optimizer/)"]
        Voyage["Unified direct + two-port lightening costs (recommend + optimizer)"]
        MILP["OR-Tools CBC deterministic MILP"]
        Scenarios["Single-stage risk-weighted multi-period MILP (p10/p50/p90 bands)"]
    end

    subgraph Data["Data & Reference (data/)"]
        BDI["Processed BDI series"]
        Refs["Ports, vessels, routes, assumptions"]
        Artifacts["Gitignored model artifacts"]
    end

    T1 --> Service
    T2 --> Service
    T3 --> Service
    T4 --> Service
    FastAPI --> Service
    Service --> Forecast
    Service --> Logistics
    Service --> Optimizer
    Forecast --> BDI
    Refresh --> BDI
    Refresh --> Artifacts
    Forecast --> Artifacts
    Logistics --> Refs
    Optimizer --> Refs
    Optimizer --> Forecast
```

---

## 2. Technology Classification

Version ranges are declared in `requirements.txt` rather than duplicated here. The base install is intentionally lean and does not compile CmdStan.

| Category | Technology | Placement | Role |
|---|---|---|---|
| **Frontend** | Streamlit | `frontend/streamlit_app.py`, `frontend/tabs/` | Dashboard shell, sidebar controls, session state, four decision tabs. |
| **Frontend styling** | Custom CSS | `frontend/styles.py` | Maritime visual system, layout, badges, callout cards, metric boxes. |
| **Charts** | Altair / Vega-Lite | `frontend/tabs/`, `frontend/streamlit_app.py` | Forecast curves and uncertainty bands, cost/timing and risk visuals. |
| **Maps** | Pydeck (Deck.gl) | `frontend/streamlit_app.py`, tabs | Sea-lane paths and port/chokepoint map layers. |
| **Micro-visuals** | Inline SVG | `frontend/` | Lightweight sparkline/trend rendering. |
| **API** | FastAPI | `backend/app.py` | REST endpoints, OpenAPI, validation, CORS. |
| **Server** | Uvicorn | Runtime command | ASGI serving of the FastAPI app. |
| **Validation** | Pydantic | `backend/app.py` | Request/response schemas and range validation. |
| **Shared orchestration** | Python service layer | `backend/service.py` | Single path for forecast, recommendation, and optimizer workflows shared by API and UI. |
| **Default forecasting** | Statsmodels ARIMA | `backend/forecasting/` | Production default forecaster with 80% prediction intervals. |
| **Benchmark models** | Naive, ETS, ARIMA, Prophet, LightGBM | `backend/forecasting/benchmark.py` | Walk-forward comparison; LightGBM/scikit-learn support benchmarking. |
| **Optional forecasting** | Prophet / CmdStanPy | `requirements-optional.txt` | Opt-in `--engine prophet` only; not installed for the default stack or CI. |
| **Numerical/data** | NumPy, Pandas, SciPy | Backend, rules, data pipeline | Time-series preparation, numerical calculations, aggregation. |
| **Optimization** | OR-Tools (CBC) | `backend/optimizer/milp_solver.py` | Deterministic mixed-integer linear procurement optimization. |
| **Routing (dev only)** | `searoute` | `requirements-dev.txt`, `scripts/generate_routes.py` | Generates maritime sea-lane distances cached in `routes.json`; not a runtime dependency. |
| **Persistence** | Pickle + JSON | `artifacts/`, `data/reference/` | Model artifact/metadata and static reference data; no database. |
| **CI** | GitHub Actions | `.github/workflows/ci.yml` | Python 3.11/3.12 tests, forecast validation, static hygiene checks. |

---

## 3. Forecasting

### 3.1 ARIMA production engine

- The default forecaster is ARIMA via `statsmodels` (`engine="arima"`). No Prophet or CmdStan import is required for the base install.
- The model produces **80% prediction intervals** (`yhat_lower`, `yhat`, `yhat_upper`) in BDI index points.
- It is a non-seasonal `ARIMA(p, 1, q)` model: order is selected by a bounded AIC grid search over `(p, 1, q)` with `p, q ∈ {0, 1, 2}`, with no seasonal order or terms. It captures short-run autoregressive/integrated dynamics rather than explicitly learning cyclical or seasonal patterns.
- A 45-trading-day fixed-origin holdout is evaluated against naive last-value persistence and recorded in `artifacts/model_bdi.meta.json`.
- After evaluation, the final model is refit on the full clean BDI series. Forecast dates are strictly after the last observation and contain trading days only.
- **Fresh-clone fallback:** if `artifacts/model_bdi.pkl` is missing, `get_forecast()` auto-trains and saves the default ARIMA model from `data/processed/bdi_clean.csv`. A missing processed CSV raises `FileNotFoundError`; the missing artifact is not supplied in git.

Prophet remains available only via explicit `--engine prophet` (and `--mcmc` for posterior sampling). Users must install `requirements-optional.txt` for that path; CI and fresh default installs do not compile CmdStan.

### 3.2 Stage 2 walk-forward benchmark

`docs/STAGE2_BENCHMARK.md` compares five models (`naive`, `ets`, `arima`, `prophet`, `lightgbm`) on 8 shared origins over `h = 5, 10, 20, 45, 60, 90` trading days with `step=60`, `min_train_rows=750`, `n_splits=8`, identical cutoffs, and zero-leakage train/test isolation.

Exact ARIMA vs. Naive persistence results:

| Horizon (trading days) | ARIMA MAE | Naive MAE | ARIMA MAPE % | ARIMA Rel MAE vs Naive | ARIMA 80% PI coverage | Naive 80% PI coverage |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 101.299 | 88.575 | 5.76 | 1.144 | 85.0% | 80.0% |
| 10 | 135.899 | 123.025 | 7.65 | 1.105 | 90.0% | 77.5% |
| 20 | 176.986 | 169.775 | 9.99 | 1.042 | 95.0% | 78.8% |
| 45 | 255.195 | 256.119 | 14.58 | 0.996 | 96.7% | 78.1% |
| 60 | 286.711 | 288.048 | 17.43 | 0.995 | 97.5% | 81.7% |
| 90 | 340.573 | 344.818 | 19.73 | 0.988 | 98.3% | 82.4% |

**Honest limitations:**

- ARIMA **loses to Naive** at short horizons 5, 10, and 20 days (relative MAE 1.144, 1.105, 1.042).
- ARIMA **narrowly beats Naive** only at 45, 60, and 90 days (relative MAE 0.996, 0.995, 0.988).
- Mean 80% PI coverage is **93.8%** for ARIMA (+13.7 pp over-coverage) versus **79.7%** for Naive (-0.3 pp, near calibration).
- Because the benchmark's stated selection rule prioritised calibration within ±5 pp and lowest error, its formal recommendation was Naive persistence. ARIMA remains the production default, and this discrepancy is disclosed rather than claiming benchmark endorsement.

### 3.3 Data freshness and refresh

`data/refresh_bdi.py` updates the processed BDI series through either:

```bash
python -m data.refresh_bdi --from-csv /path/to/bdi.csv
python -m data.refresh_bdi --fetch
```

`--fetch` supports `--api-key` / `STOOQ_API_KEY`; if Stooq blocks keyless requests, supply a key or fall back to a manually downloaded CSV with `--from-csv`. The refresh path normalizes dates, merges and deduplicates observations, writes the processed series, and retrains the default model. `get_data_freshness()` computes the observation age; data older than **7 days** is marked stale. The UI/forecast path surfaces a staleness warning, and stale or expired forecast windows produce a `STALE_DATA` timing outcome.

---

## 4. Routing, Vessel Feasibility & Units

### 4.1 Cached maritime sea-lane distances

- Route distances are precomputed with the `searoute` library and cached in `data/reference/routes.json`.
- Runtime recommendation logic reads cached sea-lane distances; it does **not** use raw Haversine great-circle distances or an ad hoc impedance multiplier.
- `scripts/generate_routes.py` is the development-time regeneration path. `searoute` is allowed only in `requirements-dev.txt`.
- **Depth-agnostic routing limitation:** `searoute` does not model vessel draft or chokepoint depths. Cached Newcastle (Australia) → East Coast India routes transit Torres Strait (~12.5 m draft limit), whereas fully laden Panamax/Capesize vessels would route south around Australia (~9% longer). Cached distances are used without per-class rerouting; endpoint port feasibility checks still enforce draft/LOA/beam/DWT limits.
- Sea transit days use per-class service speeds from `optimizer_assumptions.json` (Handysize `12.0`, Supramax `12.5`, Panamax `12.5`, Capesize `12.0` knots):

```text
sea_days = cached_route_distance_nm / (class_service_speed_knots * 24)
```

Turnaround time combines sea days, loading/discharge berth days from cargo quantity and handling rates, and estimated congestion days. The shared `/api/recommend` and `recommend_voyage()` path uses `backend/optimizer/voyage_model.py` and `data/reference/optimizer_assumptions.json` to compute daily charter rates, estimated freight `$/t`, total costs, and per-class sea/voyage days. It ranks feasible classes by ascending estimated `total_cost` (infeasible classes follow) and tags each vessel row and metadata with `cost_basis: "bdi_calibrated_scenario_assumptions_unverified"`; metadata also exposes `scenario_cost_basis: "scenario_assumptions_unverified"`, `rate_source`, and `assumptions_source`. These are modeled assumption-based estimates, not live broker quotes or Baltic sub-indices. The lower-level `recommend_vessel` helper still accepts an optional rate lookup; when omitted, timing/feasibility still resolve and cost fields remain `None`. Tab 1 supports an optional custom daily TCE quote override (`User TCE + Scenario Ops`) alongside modeled economics.

### 4.2 Physical port constraints

Vessel feasibility is filtered deterministically against:

- vessel draft ≤ origin and destination draft limits;
- vessel LOA ≤ origin and destination LOA limits;
- vessel beam ≤ origin and destination beam limits;
- cargo quantity within class DWT bounds;
- cargo quantity and vessel class constrained by verified port **max vessel DWT ceilings**.

Port data records whether DWT/draft/LOA are verified. Destination-port max DWT ceilings are verified for all six East Coast ports; Paradip, Visakhapatnam, Gangavaram, and Dhamra have verified berth drafts, while Gopalpur and Haldia draft figures are provisional. Beam limits, cargo-handling rates, and congestion durations are illustrative estimates and are disclosed as such. Unverified origin-port fields remain marked unverified in reference JSON.

**Partial-load draft screening:** `_loaded_draft_m()` linearly interpolates between ballast draft and full-load draft for classes with `ballast_draft_m` (Handysize 5.0m→10.0m; Capesize 8.0m→18.0m), scaled by `min(max(cargo_qty_tonnes / dwt_max, 0), 1)` and capped at full-load draft. Supramax and Panamax have no ballast draft in `vessel_specs.json` and always use their full-load reference drafts. This is a deterministic screening approximation, not hydrostatic or trim analysis: reduced-cargo Capesize parcels can pass draft checks at draft-limited ports when the interpolated draft fits, while LOA, beam, port max-vessel-DWT ceilings, and class cargo bounds still apply. In two-port lightening leg 2, the remaining parcel uses the same draft interpolation without enforcing the class minimum-cargo (`dwt_min`) bound; LOA/beam/DWT checks remain.

### 4.3 R7 unit integrity

Units are explicit in field names and interfaces (`_nm`, `_m`, `_t`, `_kn`, `_usd`, `_usd_per_day`, `_usd_per_t`, `_pct`). Code does not infer a unit from numeric magnitude or threshold heuristics; reference JSON numeric constants carry `source`, `source_date`, and `verified` provenance, with unknown/unverified values kept null or `verified: false`. Forecast outputs remain in composite BDI index points.

---

## 5. Risk Analytics & Market Timing

### 5.1 Composite risk

```text
Composite = 0.40 * Market + 0.30 * Seasonal + 0.20 * FX + 0.10 * Idle
```

- **Market volatility (40%):** overall regime verdict uses the trailing 30-trading-day realized standard deviation of BDI daily returns (`<2.0%` Low, `2.0–<3.5%` Moderate, `3.5–<5.0%` High, `>=5.0%` Severe), so the verdict reflects actual market volatility instead of growing monotonically with forecast horizon. ARIMA 80% prediction-interval spreads remain tracked per day (band-width tiers, trend slope, first Moderate+ date) and are used as a fallback when realized history is insufficient.
- **Seasonal/cyclone (30%):** IMD/RSMC Bay of Bengal landfall climatology mapped to East Coast states, checked against the full calendar span from forecast start through `forecast_end_date` (accounting for trading-day horizons); historical climatology, not live weather radar.
- **FX USD/INR (20%):** live Frankfurter API rates with a 1-hour in-memory TTL cache, using trailing 30 observed trading-day daily percentage returns (no weekend forward-fill). On network failure it reports `data_unavailable` and proportionally reallocates the weight; no synthetic FX data is fabricated.
- **Fleet utilization/idle time (10%):** cargo utilization versus vessel DWT and market momentum, with spot/COA guidance.
- **Composite tiers:** Low `<40`, Moderate `40–<65`, High `65–<85`, Severe `≥85`; component tiers map Low/Moderate/High/Severe to 25/50/75/100 with half-step sub-tiers.

### 5.2 Market timing and honest verdicts

The timing engine evaluates rolling entry windows across the forecast horizon but gates output on data validity and statistical edge:

- **`STALE_DATA`:** data older than 7 days or a forecast window already in the past; directs the user to refresh instead of presenting historical advice.
- **`NO_TIMING_EDGE`:** forecast curve lacks a material rate advantage; no forced charter-now recommendation.
- **`CHARTER NOW`:** near-term entry is preferable, e.g., rising forecast rates.
- **`WAIT FOR WINDOW`:** a later window offers a meaningful expected cost advantage, e.g., falling rates.

The stale-data guard is implemented through `get_data_freshness()`; timing verdicts and reasoning are exposed in the API/UI rather than reduced to a single opaque score.

---

## 6. Stage 3 Procurement Optimizer

### 6.1 Unverified scenario cost model

All Stage 3 USD assumptions live in `data/reference/optimizer_assumptions.json`, with `source`, `source_date`, and `verified: false` for the current scenario set. Stage 3 `/api/optimize` responses carry:

```json
{"cost_basis": "scenario_assumptions_unverified"}
```

The shared `/api/recommend` / `recommend_voyage()` path uses the same assumptions and tags outputs with `bdi_calibrated_scenario_assumptions_unverified` plus explicit provenance metadata (Section 4.1).

The voyage model (`backend/optimizer/voyage_model.py`) covers:

- **Direct voyages:** class TCE = BDI × blended TCE factor × class factor; sea days from cached route distance and per-class service speed (12.0–12.5 knots); loading/discharge days from handling rates; congestion days; charter hire on sea + port days; demurrage on congestion days only; bunker on sea and port+congestion days; origin/destination port call costs. Congestion is not double-counted. Cached `searoute` distances are depth-agnostic (Section 4.1).
- **Two-port lightening:** origin → primary deep-water port with full cargo, then primary port → shallow destination with remaining cargo after lightening. It adds the second sea leg, intermediate handling, all three port calls/congestion, and a lightening handling charge. Seeded lightening fractions are 0.25, 0.35, and 0.50; examples include Dhamra → Haldia and Dhamra → Paradip. Leg 1 checks full-cargo feasibility; remaining-parcel feasibility on leg 2 uses partial-load draft interpolation where `ballast_draft_m` exists (Handysize/Capesize; Supramax/Panamax use full-load draft) and port LOA/beam/DWT checks without enforcing the class minimum-cargo `dwt_min` bound. Onward transport cost/time for the lightened cargo is not separately modeled, and the optimizer credits the full loaded tonnage as delivered in the arrival period.

### 6.2 Deterministic CBC MILP

`backend/optimizer/milp_solver.py` builds a deterministic MILP solved by OR-Tools CBC:

- Continuous ending inventory per period, bounded by `[safety_stock_t, max_inventory_t]`.
- Integer shipment counts per candidate option and period, capped by `max_shipments_per_period`.
- Candidate options come from origin/vessel-class parcel grids filtered by feasibility; lightening options are added when enabled.
- Inventory balance links prior inventory, shipments, demand, and initial inventory; holding cost applies to period-ending inventory; shipment options carry their voyage cost.
- Solved statuses are `OPTIMAL`/`FEASIBLE`. Unsolved results keep the schema but return null costs and empty schedules rather than fabricated figures.

### 6.3 Single-stage risk-weighted multi-period MILP

`backend/optimizer/scenarios.py` solves a **single-stage risk-weighted multi-period MILP** across deterministic p10/p50/p90 BDI bands derived from the Stage 2 ARIMA 80% interval: `yhat_lower → p10`, `yhat → p50`, `yhat_upper → p90` (default 20 trading days per period). Shipment counts and ending inventories are shared across the three BDI bands; there are no second-stage recourse variables. The default `enforce_lead_time=False` mode models arrival/delivery periods (shipments selected in period `t` arrive in period `t`) for backward-compatible benchmarking. With `enforce_lead_time=True`, each voyage option has transit lag `lead_periods = max(1, ceil(total_days / (trading_days_per_period * 7 / 5)))` (28 calendar days at the default 20 trading days/period), producing a 1-period lag for Asia/Australia/Mozambique routes and a 2-period lag for the US East Coast. Optional `in_transit_arrivals_t` (tonnes, non-negative finite, same length as `period_demand_t`, default zeros) models pre-chartered cargo already at sea arriving in each period; Period 0 demand must be covered by initial inventory plus in-transit cargo. With default weights `p10=0.2`, `p50=0.6`, `p90=0.2`, the objective is:

```text
(1 - risk_aversion_p90) * E[cost] + risk_aversion_p90 * cost_p90
```

Because voyage cost is linear in BDI, minimizing this weighted objective is equivalent to optimizing against a risk-weighted BDI rate, while the result still reports full p10/p50/p90 scenario costs. For two-port lightening options, `voyage_total_days` covers both sea legs plus all port/congestion days, but the full loaded cargo is credited in the arrival period; onward transport of the lightened portion is not separately modeled.

`compare_optimizer_vs_baseline(...)` compares the full lightening-enabled plan against a rigid direct-only Panamax baseline. It reports statuses, `feasibility_unlocked` when only the optimizer solves, expected/p90 savings only when both solve, and demurrage delta; unavailable metrics are null/`N/A`.

### 6.4 Reported benchmarks and interpretation

The CLI `python -m backend.optimizer.scenarios` reproduces:

- **Paradip:** optimizer OPTIMAL, expected cost **$3,467,991.02**, p90 **$4,013,490.17**; rigid direct-only Panamax baseline OPTIMAL, expected **$3,817,497.53**, p90 **$4,413,596.60**. The **9.16%** expected cost difference (**$349,506.51**) is a **controlled scenario ablation against that rigid baseline under unverified assumptions**, not an audited real-world saving.
- **Haldia:** optimizer OPTIMAL using one Handysize two-port lightening voyage per period via Dhamra; expected cost **$3,086,558.53**, p90 **$3,580,236.35**; rigid Panamax baseline INFEASIBLE → `FEASIBILITY UNLOCKED`; savings/demurrage delta are `N/A`.

These headline benchmarks are sensitive to the BDI-calibrated cost assumptions, DWT class boundaries (including the overlapping Panamax/Capesize ranges and parcel-grid boundaries), and delivered tonnage normalization (full loaded tons credited on arrival); changing those inputs can materially alter the comparison.

### 6.5 API and UI integration

- `POST /api/optimize` accepts validated inputs including optional `enforce_lead_time` (default `False`) and `in_transit_arrivals_t` (default `None`, echoed in `inputs` as `[0.0] * len(period_demand_t)`), derives p10/p50/p90 periods from the ARIMA forecast, and returns `cost_basis`, `inputs`, `forecast_periods`, `optimizer`, `baseline`, and `comparison`.
- Validation errors return HTTP 422 (including negative, non-finite, or length-mismatched `in_transit_arrivals_t`); domain `ValueError`s return HTTP 400; missing processed BDI data yields HTTP 500. Missing model artifacts are auto-trained.
- Streamlit **Tab 4** calls `backend.service.optimize_procurement_schedule(...)`; the frontend does not import optimizer internals directly. Tab 4 exposes the lead-time checkbox, per-period in-transit cargo inputs, charter/arrival/lead/voyage-days schedule columns, in-transit inventory columns, and an early-period feasibility hint when lead-time enforcement makes the plan infeasible.

---

## 7. Repository Mapping

```text
margdarshak/
├── backend/
│   ├── app.py                       # FastAPI endpoints and validation
│   ├── service.py                   # Shared forecast/recommend/optimizer orchestration
│   ├── forecasting/
│   │   ├── forecast.py              # ARIMA serving, auto-train fallback, freshness
│   │   ├── train_model.py           # ARIMA default; lazy Prophet opt-in
│   │   ├── validate.py              # Holdout validation and metrics
│   │   └── benchmark.py             # Stage 2 walk-forward benchmark
│   ├── vessel_recommender/recommend.py  # Feasibility, cached routes, recommendation entry
│   ├── rules/                       # Risk flags, seasonal/FX/idle/composite, market timing
│   └── optimizer/
│       ├── voyage_model.py          # Unified direct/lightening costs (recommend + optimizer)
│       ├── milp_solver.py           # Deterministic CBC MILP
│       └── scenarios.py             # Single-stage risk-weighted p10/p50/p90 comparison
├── data/
│   ├── clean.py                     # BDI cleaning/resampling
│   ├── refresh_bdi.py               # --from-csv / --fetch refresh + retrain
│   ├── processed/bdi_clean.csv      # Processed daily BDI series
│   └── reference/                   # ports, origin_ports, vessel_specs, routes,
│                                    # cyclone_risk, optimizer_assumptions
├── scripts/
│   └── generate_routes.py           # Dev-only searoute cache generation
├── frontend/
│   ├── streamlit_app.py             # App shell and sidebar
│   ├── styles.py                    # Custom CSS
│   └── tabs/                        # cost_timing, feasibility, risk_analysis,
│                                    # procurement_optimizer
├── docs/
│   ├── STAGE2_BENCHMARK.md          # Exact walk-forward tables/protocol
│   └── STAGE3_OPTIMIZER.md          # Optimizer formulas, API, benchmarks
├── tests/                           # Pytest regression/unit/API/UI tests
├── .github/workflows/ci.yml         # Python 3.11/3.12 CI
├── requirements.txt                 # Lean base runtime dependencies
├── requirements-dev.txt             # pytest, searoute (dev only)
├── requirements-optional.txt        # Opt-in Prophet + CmdStanPy
└── TECHNOLOGY_AND_ALGORITHMS.md     # This document
```

---

## 8. Operational Limitations

1. **Forecast accuracy and calibration:** non-seasonal ARIMA does not explicitly model cyclical/seasonal patterns and is not universally better than Naive; see the six-horizon table above. Forecasts are BDI composite index points, not guaranteed fixture quotes.
2. **Freshness:** historical BDI can go stale. The 7-day guard and `STALE_DATA` verdict are safety disclosures, not live market feeds. Use `refresh_bdi.py` before operational reliance.
3. **Unverified port and cost data:** beam, handling rates, congestion, recommendation rates, and all Stage 3 USD assumptions are illustrative/unverified; origin-port fields and some drafts are provisional. Cost comparisons are scenario ablations, not audited savings, and are sensitive to BDI-calibrated assumptions, DWT class boundaries, and delivered tonnage normalization.
4. **Optional Prophet toolchain:** `requirements-optional.txt` may require compiling CmdStan and is intentionally excluded from base install/CI.
5. **No database:** reference JSON, cached routes, and serialized model artifacts are the persistence layer; this is appropriate for read-mostly decision support at this scope.
6. **Depth-agnostic routing and lightening boundary:** cached `searoute` distances do not model draft/chokepoint depth (e.g., Newcastle → East Coast India via Torres Strait ~12.5 m draft limit vs. fully laden south-around-Australia route ~9% longer). Two-port lightening does not separately model onward transport cost/time for lightened cargo and credits full loaded tonnage in the arrival period.
