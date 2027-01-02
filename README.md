# Freight Chartering Decision Support System (Margdarshak)

A decision-support dashboard for logistics teams importing bulk cargo (e.g. coal) by ship from overseas (Australia, Mozambique, Indonesia, Russia, USA) to India's East Coast ports. Given a cargo quantity, overseas origin port, and Indian destination port, the system returns:

1. **Freight-rate forecast** (next ~90 days) with 80% confidence bands
2. **Ranked vessel class recommendations** with estimated cost
3. **Risk warnings** for market volatility
4. **Idle-time / contracting-strategy advice**
5. **Multi-period procurement optimization** with optional two-port lightening and a risk-aware baseline comparison (Tab 4 / `POST /api/optimize`)

This is a decision-support tool — a human logistics manager reads the output and decides.

---

## Quick Start

### Prerequisites
- Python 3.11–3.14
- pip

### Install Dependencies

```bash
cd margdarshak
pip install -r requirements.txt
```

The default ARIMA forecast engine and the full dashboard need only the base
requirements. Prophet is opt-in (`--engine prophet`) and additionally requires
its optional dependency group:

```bash
pip install -r requirements-optional.txt
```

### Prepare Data & Train Model (first time only)

```bash
# Clean and resample the raw BDI data (see data/README.md for dataset details)
python data/clean.py

# Optional: pre-train the forecasting model (the API also auto-trains
# artifacts/model_bdi.pkl on first forecast if it is missing)
python backend/forecasting/train_model.py

# Validate the active model (reports holdout MAPE)
python backend/forecasting/validate.py
```

### Run the Backend

```bash
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

API docs available at: http://127.0.0.1:8000/docs

### Run the Frontend

```bash
python -m streamlit run frontend/streamlit_app.py --server.port 8501
```

Dashboard available at: http://localhost:8501

### Run with Docker

```bash
docker build -t margdarshak .

# Streamlit UI (default CMD) — http://localhost:8501
docker run --rm -p 8501:8501 margdarshak

# FastAPI service — http://localhost:8000/docs
docker run --rm -p 8000:8000 margdarshak \
  uvicorn backend.app:app --host 0.0.0.0 --port 8000
```

The image installs only runtime `requirements.txt` dependencies, pre-trains the
default ARIMA artifact at build time, and runs as a non-root user.

---

## Architecture

```
margdarshak/
├── .github/
│   └── workflows/ci.yml                # Python 3.11/3.12 CI: tests, validation, hygiene
├── data/
│   ├── raw/Baltic_Dry_Index_Historical_Data.csv  # Historical BDI observations
│   ├── reference/vessel_specs.json     # Vessel class specifications
│   ├── reference/ports.json            # Destination ports with state mapping
│   ├── reference/origin_ports.json     # Origin ports (overseas loading ports)
│   ├── reference/routes.json           # Cached searoute sea-lane distances
│   ├── reference/cyclone_risk.json     # IMD/RSMC cyclone landfall climatology
│   ├── reference/optimizer_assumptions.json # Unverified scenario assumptions with provenance
│   ├── processed/bdi_clean.csv         # Cleaned daily BDI data
│   ├── README.md                       # BDI dataset and cleaning documentation
│   ├── clean.py                        # Data cleaning pipeline
│   └── refresh_bdi.py                  # Refresh BDI via --from-csv or --fetch, merge, retrain
├── backend/
│   ├── app.py                          # FastAPI orchestration layer
│   ├── service.py                      # Shared service orchestration (forecast, recommendation, optimizer)
│   ├── forecasting/
│   │   ├── train_model.py              # Model training (ARIMA default; Prophet opt-in)
│   │   ├── validate.py                 # Cross-validation & MAPE
│   │   └── forecast.py                 # Forecast serving & data freshness guard
│   ├── vessel_recommender/
│   │   └── recommend.py                # Feasibility and recommendation entry; unified costs via voyage_model.py
│   ├── optimizer/
│   │   ├── voyage_model.py             # S3.1 direct + two-port lightening voyage costs
│   │   ├── milp_solver.py              # S3.2 deterministic CBC procurement MILP
│   │   └── scenarios.py                # S3.3 single-stage risk-weighted p10/p50/p90 comparison
│   └── rules/
│       ├── risk_flags.py               # Market volatility detection (40% weight)
│       ├── seasonal_risk.py            # IMD cyclone landfall climatology (30% weight)
│       ├── fx_risk.py                  # Frankfurter API live USD/INR (observed trading days, 1h TTL cache) (20% weight)
│       ├── composite_risk.py           # Weighted composite scoring engine
│       ├── idle_time.py                # Fleet utilization & parcel geometry (10% weight)
│       └── market_timing.py            # Charter timing with stale-data/no-edge guards
├── artifacts/                          # Gitignored trained artifacts
│   ├── model_bdi.pkl                   # Trained model artifact (auto-trained if missing)
│   └── model_bdi.meta.json             # Training and holdout evaluation metadata
├── docs/
│   ├── STAGE2_BENCHMARK.md             # Stage 2 walk-forward benchmark
│   └── STAGE3_OPTIMIZER.md             # Stage 3 optimizer methodology and benchmarks
├── frontend/
│   ├── streamlit_app.py                # Streamlit entrypoint and shared sidebar/state
│   ├── styles.py                       # Custom maritime CSS/design system
│   └── tabs/
│       ├── cost_timing.py              # Tab 1: forecast, costs & timing
│       ├── feasibility.py              # Tab 2: vessel feasibility & ranking
│       ├── risk_analysis.py            # Tab 3: composite risk analysis
│       └── procurement_optimizer.py    # Tab 4: Stage 3 procurement optimizer
├── scripts/
│   └── generate_routes.py              # Regenerates routes.json using searoute (dev only)
├── tests/                              # Pytest suite
├── requirements.txt                    # Lean runtime dependencies (default ARIMA stack)
├── requirements-dev.txt                # Dev-only tools (pytest, searoute)
├── requirements-optional.txt           # Opt-in Prophet/CmdStanPy dependencies
├── Procfile                            # Deployment start command
└── README.md
```

---

## API Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/api/health` | GET | Health check |
| `/api/ports` | GET | Destination ports (Indian East Coast) |
| `/api/origin-ports` | GET | Origin ports (overseas loading ports) |
| `/api/routes` | GET | Precomputed mathematical route distances and voyage metrics |
| `/api/recommend` | GET | Ranked recommendation (forecast + BDI-calibrated vessel costs + risks) |
| `/api/optimize` | POST | Single-stage risk-weighted multi-period MILP procurement optimizer + rigid Panamax baseline comparison |

### `/api/recommend` Parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `cargo_qty` | float | required | Cargo quantity in tonnes |
| `origin` | string | required | Overseas origin port name (from origin_ports.json) |
| `destination` | string | required | Indian East Coast destination port name (from ports.json) |
| `horizon_days` | int | 90 | Forecast horizon (7–365 days) |

`/api/recommend` and `backend.service.recommend_voyage()` evaluate vessel
feasibility and rank feasible classes by ascending estimated `total_cost`
(infeasible classes follow). Daily charter rates, freight `$/t`, and per-class
sea/voyage days come from `backend/optimizer/voyage_model.py` using
BDI-calibrated assumptions from `data/reference/optimizer_assumptions.json` and
per-class service speeds of 12.0–12.5 knots. Each vessel row and the response
metadata are tagged with
`cost_basis: "bdi_calibrated_scenario_assumptions_unverified"`; metadata also
exposes `scenario_cost_basis: "scenario_assumptions_unverified"`, `rate_source`,
`assumptions_source`, and a populated `rate_lookup`. These are modeled
assumption-based estimates, not live broker quotes or Baltic sub-indices.

### `POST /api/optimize`

Solves a single-stage risk-weighted multi-period MILP procurement plan over
deterministic Stage 2 ARIMA p10/p50/p90 BDI bands and compares it with a rigid
direct-only Panamax baseline. The JSON request requires `origin_ports`, `dest_port`,
`period_demand_t`, `initial_inventory_t`, `safety_stock_t`, and
`max_inventory_t`; optional controls include `risk_aversion_p90`,
`max_shipments_per_period`, `allow_lightening`, `vessel_classes`,
`baseline_vessel_classes`, `time_limit_seconds`, `enforce_lead_time`, and
`in_transit_arrivals_t`. The response contains
`forecast_periods`, `optimizer`, `baseline`, `comparison`, and
`cost_basis: "scenario_assumptions_unverified"`. Pydantic schema/range
validation errors return HTTP 422, domain `ValueError`s return HTTP 400, and a
missing processed BDI dataset returns HTTP 500 (a missing model artifact is
auto-trained from `data/processed/bdi_clean.csv`). Full contract and benchmark
details: `docs/STAGE3_OPTIMIZER.md`.

---

## Route Distance & Voyage Economics Engine

Route distances are precomputed maritime sea-lane distances generated with the `searoute` library and cached in `data/reference/routes.json`. Runtime requests read those cached distances; they do not compute raw Haversine great-circle distances or apply an ad hoc detour multiplier. Regenerating the cache with `scripts/generate_routes.py` is a development-only task (`searoute` is listed in `requirements-dev.txt` and is never a runtime dependency).

**Depth-agnostic routing caveat:** `searoute` does not model vessel draft or chokepoint depths. For example, cached Newcastle (Australia) → East Coast India routes transit Torres Strait (~12.5 m draft limit), whereas fully laden Panamax/Capesize vessels would route south around Australia (~9% longer). The model uses cached distances without per-class rerouting; endpoint port feasibility checks still apply draft/LOA/beam/DWT limits.

$$\text{Voyage Days (Sea)} = \frac{\text{Cached Sea-Lane Distance (nm)}}{\text{Class Service Speed (knots)} \times 24 \text{ hrs/day}}$$

Class service speeds from `data/reference/optimizer_assumptions.json` are Handysize 12.0 kn, Supramax 12.5 kn, Panamax 12.5 kn, and Capesize 12.0 kn. Tab 1 also offers an optional custom daily TCE quote override (`User TCE + Scenario Ops`), allowing the user to anchor the charter-hire portion of voyage economics to their own fixture quote instead of the modeled BDI-calibrated TCE.

Total turnaround time includes:
- **Sea Days:** Transit time using the vessel class's service speed (12.0–12.5 knots in the unverified scenario assumptions), not a single fleet-wide speed.
- **Berth Days:** Calculated from cargo quantity divided by port cargo handling rates (loading at origin, discharge at destination).
- **Congestion Days:** Port waiting estimates.
- **Voyage Economics:** For `/api/recommend` and `recommend_voyage()`, daily charter hire is BDI-calibrated class TCE (`BDI × 10.0 × class factor`), combined with bunker, port-call, and demurrage costs from `backend/optimizer/voyage_model.py` and `optimizer_assumptions.json`; estimated total cost is divided by cargo tonnage to derive freight `$/t`.

### Operational Confidence & Data Source Disclosure

> **Important Disclosure on Data Confidence Tiers:**
> Beam limits and cargo handling rates are illustrative estimates, not sourced from official port authority data (this level of detail typically requires port pilot handbooks not publicly accessible). Draft/LOA figures for verified ports come from official sources, while route distances are cached `searoute` calculations subject to the depth-agnostic caveat above; both carry higher confidence than beam/handling-rate figures. Port congestion durations are demonstration estimates for turnaround modeling, not measured real-time AIS telemetry.

---

## Forecasting

- **Engine:** ARIMA (`statsmodels`) is the default production forecaster (`engine="arima"`). Prophet remains an explicit opt-in via `--engine prophet` and requires the optional dependencies in `requirements-optional.txt` (`pip install -r requirements-optional.txt`).
- **Configuration:** 80% prediction intervals; non-seasonal `ARIMA(p, 1, q)` order selected by bounded AIC grid search over `p, q ∈ {0, 1, 2}` with no seasonal order or terms.
- **Training & Evaluation:**
  - **Validation:** A 45-trading-day fixed-origin holdout is evaluated against naive last-value persistence and recorded in `artifacts/model_bdi.meta.json`.
  - **Fresh-Clone Fallback:** If `artifacts/model_bdi.pkl` is missing, `get_forecast()` auto-trains and atomically saves the default ARIMA model from `data/processed/bdi_clean.csv`; `FileNotFoundError` is raised only when that processed CSV is missing.
  - **Production Refit:** After holdout evaluation, the final ARIMA model is refit on the full clean BDI series through `2026-09-01`; forecasts start strictly on the next trading day (`2026-09-02`).
  - **Prophet Opt-In:** `--engine prophet` retains the 3-year calendar training window; `--mcmc` (Prophet only) enables full Bayesian posterior sampling.
- **Sub-Index / Units:** Forecast outputs remain strictly in composite BDI index points. The unified recommendation layer converts the forecast BDI average into class TCE using the explicit unverified class factors in `data/reference/optimizer_assumptions.json`; these are modeled assumption-based estimates, not live Baltic sub-index quotes.

### Forecast Performance & Limitations

`docs/STAGE2_BENCHMARK.md` compares 5 models (`naive`, `ets`, `arima`, `prophet`, `lightgbm`) across 8 shared origins at horizons h=5, 10, 20, 45, 60, and 90 trading days (step=60, min_train_rows=750, n_splits=8). The exact ARIMA vs. Naive persistence results are:

| Horizon (trading days) | ARIMA MAE | Naive MAE | ARIMA RMSE | Naive RMSE | ARIMA MAPE % | Naive MAPE % | ARIMA Rel MAE vs Naive | ARIMA 80% PI coverage | Naive 80% PI coverage |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 101.299 | 88.575 | 112.569 | 100.258 | 5.76 | 5.19 | 1.144 | 85.0% | 80.0% |
| 10 | 135.899 | 123.025 | 149.922 | 138.817 | 7.65 | 7.03 | 1.105 | 90.0% | 77.5% |
| 20 | 176.986 | 169.775 | 207.415 | 202.004 | 9.99 | 9.51 | 1.042 | 95.0% | 78.8% |
| 45 | 255.195 | 256.119 | 299.850 | 306.896 | 14.58 | 14.56 | 0.996 | 96.7% | 78.1% |
| 60 | 286.711 | 288.048 | 335.988 | 342.231 | 17.43 | 17.45 | 0.995 | 97.5% | 81.7% |
| 90 | 340.573 | 344.818 | 403.241 | 412.195 | 19.73 | 19.94 | 0.988 | 98.3% | 82.4% |

- **Accuracy limitation:** ARIMA loses to Naive persistence at short horizons 5, 10, and 20 days (relative MAE 1.144, 1.105, 1.042), and only narrowly beats Naive at 45, 60, and 90 days (0.996, 0.995, 0.988).
- **Calibration limitation:** Mean 80% PI coverage is **93.8%** for ARIMA (+13.7 pp over-coverage) versus **79.7%** for Naive (-0.3 pp, near calibration). The benchmark report's formal selection rule therefore recommended Naive; ARIMA remains the production default and this limitation is disclosed rather than hidden.
- **Refresh workflow:** BDI observations become stale as time advances. Refresh the processed series and retrain the model with:
  ```bash
  python -m data.refresh_bdi --from-csv /path/to/bdi.csv
  # or fetch the latest series:
  python -m data.refresh_bdi --fetch
  # if Stooq blocks keyless requests, pass --api-key or set STOOQ_API_KEY:
  python -m data.refresh_bdi --fetch --api-key <your-key>
  ```
  `--fetch` supports `--api-key` / `STOOQ_API_KEY`; if Stooq blocks keyless requests, fall back to a manually downloaded CSV with `--from-csv`. The refresh path merges and deduplicates observations before retraining. `get_data_freshness()` flags data older than **7 days** as stale, and market timing returns `STALE_DATA` rather than presenting historical forecasts as current advice. Full benchmark tables and protocol: `docs/STAGE2_BENCHMARK.md`.

---

## Stage 3 Procurement Optimizer

The Stage 3 optimizer schedules multi-period shipments across origins, vessel
classes, and optional two-port lightening voyages. All USD figures use
configurable, **unverified scenario assumptions** from
`data/reference/optimizer_assumptions.json` (`cost_basis:
scenario_assumptions_unverified`), paired with the Stage 2 ARIMA 80% BDI bands
(`p10` / `p50` / `p90`). The solver is a **single-stage risk-weighted
multi-period MILP** evaluated across deterministic p10/p50/p90 BDI bands — there
are no second-stage recourse variables. Shipment counts and ending inventories
are shared across the three bands, and the default mode (`enforce_lead_time=False`) models
arrival/delivery periods so shipments selected in period `t` arrive in period
`t`, preserving backward-compatible benchmarking. With
`enforce_lead_time=True`, charter-to-arrival transit lag is modeled per voyage
option as
`lead_periods = max(1, ceil(total_days / (trading_days_per_period * 7 / 5)))`,
where `trading_days_per_period * 7 / 5` converts trading days to calendar days
(28 calendar days at the default 20 trading days/period). This produces a
1-period lag for Asia/Australia/Mozambique routes and a 2-period lag for the US
East Coast. Optional `in_transit_arrivals_t` supplies pre-chartered cargo
already at sea arriving in each period (tonnes, same length as
`period_demand_t`, non-negative finite values); Period 0 requires existing stock
or in-transit cargo because new charters cannot arrive before their lead time.
The optimizer minimizes
`(1 - risk_aversion_p90) * E[cost] + risk_aversion_p90 * cost_p90`. The
Streamlit **Tab 4: Procurement Optimizer** exposes the same flow through
`backend.service.optimize_procurement_schedule(...)`.

**Two-port lightening assumption:** The optimizer models both sea legs, port
calls/congestion, and the lightening handling charge, but it does not model
onward transport cost or time for the lightened cargo beyond the primary
deep-water port, and it credits the full loaded cargo tonnage as delivered in
the arrival period.

Because all cost inputs are unverified scenario assumptions, the benchmark
deltas below are **controlled scenario ablations against a rigid direct-only
Panamax baseline under unverified assumptions**, not audited real-world
savings. They show how the model behaves within its declared cost basis. The
headline savings are sensitive to the BDI-calibrated cost assumptions, DWT
class boundaries (including Panamax/Capesize overlap and parcel-grid
boundaries), and delivered tonnage normalization (full cargo credited on
arrival), so they should not be interpreted as audited market savings.

Run the reproducible benchmark from the repository root:

```bash
python -m backend.optimizer.scenarios
```

- **Paradip benchmark** (Newcastle → Paradip, 70,000 MT/period, 3 periods,
  max inventory 200,000 MT): optimizer **OPTIMAL** with expected cost
  **$3,467,991.02** and p90 cost **$4,013,490.17**, versus rigid Panamax
  baseline **OPTIMAL** at **$3,817,497.53** expected and **$4,413,596.60** p90.
  Controlled scenario cost difference vs. the rigid direct-only Panamax
  baseline is **$349,506.51 (9.16%)** expected and **$400,106.43 (9.07%)**
  at p90; demurrage delta is **-$48,000.00**; feasibility unlocked: **NO**.
- **Haldia benchmark** (Newcastle → Haldia, 40,000 MT/period, 3 periods, max
  inventory 150,000 MT): optimizer **OPTIMAL** via one Handysize two-port
  lightening voyage per period through the primary deep port Dhamra (39,999 t
  cargo, 9,999.75 t lightened, 29,999.25 t remaining) with expected cost
  **$3,086,558.53**, p90 cost **$3,580,236.35**, and expected demurrage
  **$270,000.00**, while the rigid Panamax baseline is **INFEASIBLE** —
  **FEASIBILITY UNLOCKED**; savings and demurrage delta are reported as `N/A`.

Methodology, formulas, API contract, and exact benchmark output:
`docs/STAGE3_OPTIMIZER.md`.

---

## Vessel Classes

| Class | DWT Range | Full-Load Draft | Ballast Draft | Beam | LOA | Service Speed | Class TCE Factor |
|---|---|---|---|---|---|---|---|
| Handysize | 15,000–39,999t | 10.0m | 5.0m | 28.0m | 180m | 12.0 kn | 0.85 |
| Supramax | 40,000–64,999t | 12.5m | — | 32.0m | 200m | 12.5 kn | 0.95 |
| Panamax | 65,000–99,999t | 14.0m | — | 32.31m | 240m | 12.5 kn | 1.05 |
| Capesize | 90,000–200,000t | 18.0m | 8.0m | 45.0m | 290m | 12.0 kn | 1.25 |

Dimensions and drafts match `data/reference/vessel_specs.json`; service speeds
and class TCE factors match the unverified scenario assumptions in
`data/reference/optimizer_assumptions.json` (where class TCE = BDI × 10.0 ×
class factor).

**Partial-load draft screening:** `_loaded_draft_m()` linearly interpolates
between ballast draft and full-load draft for classes with `ballast_draft_m`
(Handysize 5.0m→10.0m; Capesize 8.0m→18.0m), scaled by
`min(max(cargo_qty_tonnes / dwt_max, 0), 1)`. Supramax and Panamax have no
ballast draft in `vessel_specs.json` and always use their full-load reference
drafts. This is a deterministic screening approximation, not hydrostatic or
trim analysis: reduced-cargo Capesize parcels can pass draft checks at
draft-limited ports when the interpolated draft fits, but LOA, beam, port
max-vessel-DWT ceilings, and class cargo bounds still apply. In two-port
lightening leg 2, the remaining parcel uses the same draft interpolation
without enforcing the class minimum-cargo (`dwt_min`) bound; LOA/beam/DWT checks
still apply.

---

## Multi-Criteria Risk Assessment Framework

The system combines four real-data-backed risk criteria into a weighted composite risk score:

$$\text{Composite Score} = 0.40 \times S_{\text{Market}} + 0.30 \times S_{\text{Seasonal}} + 0.20 \times S_{\text{FX}} + 0.10 \times S_{\text{Idle}}$$

Where categorical tiers map to numeric scores:
- **Low Risk:** 25.0
- **Moderate Risk:** 50.0
- **High Risk:** 75.0
- **Severe Risk:** 100.0
*(Sub-tiers: Low-Moderate = 37.5, Moderate-High = 62.5, High-Severe = 87.5)*

Overall Composite Tier Classification:
- **Score < 40.0:** Low Risk
- **40.0 ≤ Score < 65.0:** Moderate Risk
- **65.0 ≤ Score < 85.0:** High Risk
- **Score ≥ 85.0:** Severe Risk

### 1. The Four Evaluated Criteria

| Criterion | Nominal Weight | Underlying Data Source | Methodology & Decision Logic |
|---|---|---|---|
| **Market Volatility** | **40%** | Baltic Dry Index (BDI) realized returns & ARIMA Forecasting Model | The overall market-regime verdict uses the trailing 30-trading-day standard deviation of realized BDI daily returns: `<2.0%` Low, `2.0–<3.5%` Moderate, `3.5–<5.0%` High, `≥5.0%` Severe. This reflects actual market volatility rather than a verdict that grows monotonically with forecast horizon. ARIMA 80% prediction-interval spreads $\frac{\text{Upper Band} - \text{Lower Band}}{\text{Forecast Rate}} \times 100$ remain tracked per day (15% / 20% / 25% tiers), along with horizon trend slope and the first action cutoff date. |
| **Seasonal / Cyclone Risk** | **30%** | **India Meteorological Department (IMD) / RSMC New Delhi** Tropical Cyclone Landfall Climatology ([rsmcnewdelhi.imd.gov.in](https://rsmcnewdelhi.imd.gov.in/landfall.php)) | Evaluates historical Bay of Bengal tropical cyclone landfall frequency for Indian East Coast destination ports. Checks the full calendar span from forecast start through `forecast_end_date` (accounting for trading-day horizons). Over 60% of Bay of Bengal cyclones strike the East Coast during the post-monsoon (Oct–Dec) and pre-monsoon (Apr–Jun) seasons. High risk (Score 75) triggers if the span overlaps the state's historical peak landfall month (Odisha/West Bengal peak in October; Andhra Pradesh peaks in November; Tamil Nadu peaks in December). *Disclosed: Climatological historical baseline, not live weather radar.* |
| **Currency / FX Risk (USD/INR)** | **20%** | **Frankfurter API (Live)** ([api.frankfurter.dev](https://api.frankfurter.dev)) | Ocean freight is quoted in USD; Indian end-users settle in INR. Rupee depreciation between fixture agreement and laycan payment increases effective landed cost. Fetches live exchange rates from Frankfurter with a 1-hour in-memory TTL cache and computes the trailing 30 observed trading-day standard deviation of daily % returns (no weekend forward-fill): Low (<0.30%), Moderate (0.30%–<0.60%), High (≥0.60%). If the live API is unreachable or times out, synthetic data is **never** fabricated; status is marked `data_unavailable` and its 20% weight is proportionally re-allocated across active criteria. |
| **Fleet Utilization & Idle-Time** | **10%** | Vessel specifications & voyage parcel sizing geometry | Assesses dead-freight penalties from cargo parcel sizing relative to vessel DWT (<60% High, <80% Moderate) and downward freight market momentum. Suggests spot vs Contract of Affreightment (COA) positioning. |

### 2. Disclosed Weighting Scheme Rationale
The 40 / 30 / 20 / 10 weighting allocation is disclosed as an **operational starting judgment** based on bulk maritime chartering practice rather than a scientifically derived closed-form formula:
- Freight rate market volatility carries the largest weight (40%) because it directly drives cashflow variance.
- Seasonal cyclone risk carries 30% because physical disruption closes ports, cancels pilotage, and incurs substantial demurrage on India's East Coast.
- Currency risk carries 20% to account for USD/INR macro variance impacting domestic landed costs.
- Fleet idle-time carries 10% to capture operational deadweight matching efficiency.

### 3. Architectural Design Distinction: Live FX API vs. Static Forecasting Data
The system makes a deliberate architectural distinction between how freight rate forecasting and currency volatility risk are sourced:
- **ML Forecasting Models (BDI / Freight Rates):** Static historical data is appropriate for training statistical time-series models (ARIMA). The default engine fits a non-seasonal `ARIMA(p, 1, q)` model with no seasonal terms; it captures short-run autoregressive/integrated dynamics rather than explicit cyclical or seasonal patterns, and projects **forward** mathematically into the 90-day future horizon.
- **Rolling Risk Metrics (Currency / FX Volatility):** A rolling volatility indicator measures current regime turbulence ($std$ of daily % returns over the trailing 30 observed trading-day window, with no weekend forward-fill). If this relied on a static downloaded CSV file, the calculation would measure volatility from the most recent 30 days *in that file*—meaning as real time advances past the file's download date, the metric would freeze in an increasingly stale historical window, rendering it operationally misleading.
- **The Solution:** A live API call to the open-source **Frankfurter API** (`https://api.frankfurter.dev`) is fetched from the API and cached in an in-memory 1-hour TTL cache. It requires no API key or paid subscription, sources official central bank reference rates, and guarantees that every dashboard evaluation reflects genuine, current currency volatility.
- **Graceful Network Degradation:** If the live network call fails (e.g. offline environment or >10s timeout), the system never fabricates synthetic currency numbers. Instead, it reports `data_unavailable` and proportionally re-allocates the 20% weight across the active criteria:
  - **Market Volatility:** $\frac{40}{80} = 50.0\%$
  - **Seasonal Cyclone Risk:** $\frac{30}{80} = 37.5\%$
  - **Fleet Utilization:** $\frac{10}{80} = 12.5\%$

### 4. Documented Future Extensions (Considered but Not Implemented)
During development, two additional real-world risk dimensions were evaluated:
1. **Commodity-Price Correlation Risk (Thermal Coal / Metallurgical Coal):**
   *Why considered:* Sharp fluctuations in benchmark thermal coal (e.g. Newcastle 6,000 kcal) or coking coal prices alter trader willingness to lift cargoes, shift laycan urgency, and impact charterer default risk.
   *Why not implemented:* High-frequency global coal index APIs (e.g. Platts, Argus) require expensive enterprise proprietary subscriptions; no freely available, daily machine-readable public API exists without restrictive paywalls.
2. **Piracy & Geopolitical Maritime Chokepoint Risk:**
   *Why considered:* International dry bulk voyages transiting the Bab-el-Mandeb, Gulf of Aden, Red Sea, or the Strait of Malacca face potential rerouting around the Cape of Good Hope, adding 10–14 days and substantial bunker expenses.
   *Why not implemented:* Real-time maritime security telemetry feeds (such as the IMB Piracy Reporting Centre or UKMTO incident databases) do not provide open, unauthenticated REST APIs suitable for automated runtime ingestion without licensing agreements.
*Both features are documented as high-priority roadmap extensions once institutional API credentials or public feeds become accessible.*

---

## Origin Ports (Overseas Loading)

| Port | Country | Coordinates | Max Draft | Max Beam* | Max LOA | Load Rate* | Congestion* | Draft/LOA Verified |
|---|---|---|---|---|---|---|---|---|
| Newcastle | Australia | 32.917°S, 151.800°E | 16.2m | 45.0m | 300m | 40,000 tpd | 2.0 d | ✅ Yes |
| Nacala | Mozambique | 14.543°S, 40.673°E | 15.2m | 45.0m | 330m | 30,000 tpd | 2.0 d | ✅ Yes |
| Tanjung Bara | Indonesia | 0.537°N, 117.643°E | 16.0m | 42.0m | 290m | 20,000 tpd | 3.0 d | ⚠️ No (est.) |
| Vostochny | Russia | 42.733°N, 133.080°E | 16.5m | 45.0m | 300m | 25,000 tpd | 2.5 d | ⚠️ No (est.) |
| Hampton Roads | USA | 36.950°N, 76.330°W | 15.8m | 45.0m | 300m | 25,000 tpd | 2.5 d | ⚠️ No (est.) |

*\*Beam, load rate, and congestion values are marked `verified: false` as illustrative estimates.*

---

## Destination Ports (Indian East Coast)

| Port | Coordinates | Max Vessel DWT | Max Draft | Max Beam* | Max LOA | Discharge Rate* | Congestion* | Verification Status & Official Source |
|---|---|---|---|---|---|---|---|---|
| Paradip | 20.264°N, 86.670°E | 155,000 DWT | 16.5m | 40.0m | 260m | 28,000 tpd | 2.0 d | ✅ **DWT Verified** (~155k DWT Capesize); Berth draft 16–16.5m. *Source: Paradip Port official infrastructure page* |
| Visakhapatnam | 17.698°N, 83.279°E | 200,000 DWT | 18.1m | 48.0m | 356m | 35,000 tpd | 1.5 d | ✅ **Verified** (200k DWT Capesize; VGCB draft 18.1m). *Source: Visakhapatnam Port Authority* |
| Gangavaram | 17.622°N, 83.230°E | 200,000 DWT | 20.2m | 50.0m | 300m | 40,000 tpd | 1.0 d | ✅ **Verified** (200k DWT fully laden Capesize; draft 20.2m). *Source: Adani Ports / Gangavaram Port berthing policy* |
| Dhamra | 20.826°N, 86.972°E | 180,000 DWT | 18.0m | 48.0m | 300m | 30,000 tpd | 1.5 d | ✅ **Verified** (~180k DWT; draft 18.0m). *Source: Odisha Govt, Directorate of Ports & Inland Water Transport* |
| Gopalpur | 19.306°N, 84.967°E | 200,000 DWT | 13.5m | 32.0m | 200m | 15,000 tpd | 3.0 d | ⚠️ **Nuanced Verification**: 200k DWT ceiling verified (*Source: Gopalpur Ports berthing policy 2024*); draft (13.5m) provisional pending hydrographic precision |
| Haldia | 22.026°N, 88.058°E | 75,000 DWT | 9.0m | 28.0m | 180m | 12,000 tpd | 4.0 d | ⚠️ **Nuanced Verification**: 75k DWT dry-bulk ceiling verified (*Source: Shipping Ministry / Kolkata Port HDC report*); river draft (9.0m) provisional |

*\*Beam, discharge rate, and congestion values are marked `verified: false` as illustrative estimates.*

### Operational Tension & Hydrographic Disclosures
- **Paradip Draft-vs-DWT Operational Tension:** Paradip's official infrastructure page lists a maximum vessel size of ~155,000 DWT (Capesize range), while berth drafts are listed at ~16–16.5m (modeled at 16.5m). Because a standard fully-laden Capesize typically draws ~18.0m draft, this implies deeper channel/anchorage arrangements, lighterage, or tidal assistance not captured by a single berth draft figure. The system discloses both figures transparently rather than arbitrarily selecting one.
- **Gopalpur Hydrographic Precision:** Gopalpur's 200,000 DWT Capesize capacity ceiling is officially verified per the port's 2024 berthing policy document. This capability implies significantly deeper water access than the previous 13.5m placeholder. While the 200,000 DWT ceiling is enforced, the draft figure is flagged as provisional pending further hydrographic precision.
- **Haldia Riverine Draft Precision:** Haldia's ~75,000 DWT dry-bulk berth capacity is officially verified per Shipping Ministry / HDC administrative reports. The 9.0m draft reflects navigability constraints of the Hooghly River subject to siltation dynamics and tidal assistance; it is flagged as needing further precision rather than guessing an unverified draft.

---

## Known Limitations

1. **Nuanced Port Verification Status:** On the destination side, maximum vessel capacity ceiling (`max_vessel_dwt`) is officially verified for all 6 Indian East Coast ports. Paradip, Visakhapatnam, Gangavaram, and Dhamra also have verified berth drafts, while Gopalpur and Haldia have officially verified DWT ceilings with provisional draft figures flagged for hydrographic precision. On the origin side, Tanjung Bara (Indonesia), Vostochny (Russia), and Hampton Roads (USA) are unverified estimates, whereas Newcastle (Australia) and Nacala (Mozambique) are fully verified from official terminal publications.

2. **Beam limits and handling rates are estimated.** As documented in the disclosure, beam limits and cargo handling rates are illustrative placeholders derived from mechanization evidence and vessel draft capabilities rather than official pilot books.

3. **Paradip Capesize Berth Constraints & Disclosed Tension:** Paradip's berth draft (16.5m) and LOA (260m) prevent a standard fully laden 18.0m draft / 290m LOA Capesize from berthing directly alongside standard berths, despite its official ~155,000 DWT capability; Capesize also exceeds Paradip's 40.0m illustrative beam limit. Even with part-load draft interpolation, those LOA/beam limits remain binding. For deep-water Capesize direct discharge, Visakhapatnam (18.1m draft) or Gangavaram (20.2m draft) provide compliant infrastructure.

4. **Newcastle (Australia) cannot load a fully laden Capesize** — Newcastle's max draft (16.2m) is below the 18.0m full-load Capesize reference draft. The part-load interpolation (Capesize ballast draft 8.0m at zero cargo to 18.0m at 200,000t `dwt_max`) can screen reduced-cargo Capesize parcels as draft-feasible at Newcastle, subject to the port's LOA, beam, and max-vessel-DWT checks; it does not make a fully laden Capesize feasible. Supramax and Panamax have no ballast draft in `vessel_specs.json` and always use full-load reference drafts. For fully laden Capesize cargoes, use deeper-draft terminals (note: most verified coal terminals worldwide are also Panamax-limited).

5. **Depth-agnostic routing and lightening model boundary:** Cached `searoute` distances do not model draft or chokepoint depth (Newcastle → East Coast India via Torres Strait ~12.5 m draft limit; fully laden Panamax/Capesize would route south around Australia ~9% longer). Two-port lightening does not separately model onward transport cost/time for lightened cargo and credits full loaded tonnage in the arrival period.

---

## Why No Database

Reference data (vessel specs, ports) is static and loaded from JSON files. The forecasting model is a persisted pickle file, not transactional data. The system computes a response per request without storing anything — so a database adds infrastructure with no functional benefit at this scope.

---

## Deployment

The project has two independent entrypoints that share `backend/service.py`:

### Recommended: Streamlit Community Cloud (standalone in-process UI)

`frontend/streamlit_app.py` imports and calls `backend/service.py` directly in-process — it does not make HTTP calls to FastAPI and needs no backend URL configuration.

1. Push the repo to GitHub
2. Go to [share.streamlit.io](https://share.streamlit.io)
3. Point it at `frontend/streamlit_app.py`

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
