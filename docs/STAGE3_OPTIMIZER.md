# Stage 3: Procurement Optimizer (S3.1–S3.4)

## Scope and Cost Basis

Stage 3 adds a multi-period, multi-origin procurement optimizer on top of the
Stage 2 BDI forecast. It produces a shipment schedule, inventory trajectory,
and a risk-aware cost comparison against a rigid direct-only Panamax baseline.

All USD figures are **scenario assumptions**, not verified market quotes.
Every numeric assumption in `data/reference/optimizer_assumptions.json` carries
`source`, `source_date`, and `verified` provenance metadata, with `verified:
false` for the current assumption set. Stage 3 `/api/optimize` responses expose:

```json
{"cost_basis": "scenario_assumptions_unverified"}
```

The shared recommendation path (`GET /api/recommend` /
`backend.service.recommend_voyage()`) uses the same voyage model and
assumptions, and tags outputs with
`cost_basis: "bdi_calibrated_scenario_assumptions_unverified"` plus explicit
`rate_source` / `assumptions_source` provenance (see S3.1a and S3.4).

Scenario BDI freight-rate uncertainty uses the Stage 2 ARIMA 80% prediction intervals:
`yhat_lower` → `p10`, `yhat` → `p50`, and `yhat_upper` → `p90`, aggregated as
period means over `trading_days_per_period` (default 20) daily forecast rows.

---

## S3.1 Voyage Economics and Two-Port Lightening

Implemented in `backend/optimizer/voyage_model.py`.

### Direct voyages

For each origin, destination, vessel class, cargo parcel, and BDI level:

- Class TCE (`USD/day`) = `BDI * bdi_to_blended_tce_usd_per_day_factor * class_tce_factor`.
  The default factor is `10.0`; class factors are Handysize `0.85`,
  Supramax `0.95`, Panamax `1.05`, and Capesize `1.25`.
- Sea days = cached maritime route distance (nm) / (`speed_knots * 24`), using
  per-class service speeds from `optimizer_assumptions.json`: Handysize `12.0`,
  Supramax `12.5`, Panamax `12.5`, and Capesize `12.0` knots.
- Port days = loading days at origin + discharge days at destination, using
  port/class cargo-handling rates.
- Congestion days = expected congestion at origin + destination.
- Total voyage days = sea days + port days + congestion days.
- Charter hire = `TCE * (sea_days + port_days)`.
- Demurrage = `class_demurrage_usd_per_day * congestion_days`.
- Bunker cost = `(fuel_sea_tpd * sea_days + fuel_port_tpd * (port_days + congestion_days)) * bunker_price_usd_per_t`.
- Port cost = origin port call cost + destination port call cost.
- Total voyage cost = charter hire + bunker + port cost + demurrage.

Congestion is not double counted: charter hire covers sea and port days,
demurrage covers congestion days only, and port bunker consumption covers
port + congestion days.

**Cached-route limitation:** distances come from depth-agnostic `searoute`
values in `data/reference/routes.json`. For example, Newcastle (Australia) →
East Coast India routes transit Torres Strait (~12.5 m draft limit), whereas
fully laden Panamax/Capesize vessels would route south around Australia (~9%
longer). The optimizer does not reroute cached distances by vessel class;
endpoint port feasibility checks still apply draft/LOA/beam/DWT limits.

### Two-port lightening

A lightening voyage splits delivery into two sea legs:

1. Origin → configured primary deep-water port carrying the full cargo.
2. Primary deep-water port → final shallow destination carrying only the
   remaining cargo after lightening.

Remaining cargo = total cargo − lightened cargo. Candidate lightening
fractions are seeded at `0.25`, `0.35`, and `0.50`. Leg 1 checks full-cargo
feasibility; leg 2 checks the remaining parcel using `_loaded_draft_m()`
partial-load draft interpolation where `ballast_draft_m` exists
(Handysize/Capesize; Supramax/Panamax use full-load drafts), and enforces
LOA/beam/DWT checks without applying the class minimum-cargo (`dwt_min`) bound
to the part parcel. Configured deep-to-shallow pairs include Dhamra → Haldia
and Dhamra → Paradip.

The voyage cost adds the second sea leg, intermediate discharge handling, all
three port calls, congestion across all three ports, and a lightening handling
charge of `lightened_cargo_t * lightening_handling_usd_per_t` (default `2.5`
USD/t). Charter hire still covers only sea + port days, demurrage covers only
congestion days, and bunker covers port + congestion days, so the two-port
voyage avoids double counting as well.

**Two-port model boundary:** The model does not separately model onward
transport cost or time for the lightened cargo beyond the primary deep-water
port, and the optimizer credits the full loaded cargo tonnage as delivered in
the arrival period.

### S3.1a Shared recommendation economics (`/api/recommend`, `recommend_voyage()`)

`backend/service.py:recommend_voyage()` uses `estimate_direct_voyage()` with
`data/reference/optimizer_assumptions.json` to populate per-class service
speeds, sea/voyage/port days, BDI-calibrated daily charter rates, estimated
freight `$/t`, and total costs for `GET /api/recommend`. Feasible vessel
classes are ranked by ascending estimated `total_cost` (missing-cost feasible
entries last), with infeasible classes after them. Each vessel row and the
top-level metadata carry `cost_basis:
"bdi_calibrated_scenario_assumptions_unverified"`; metadata also exposes
`scenario_cost_basis: "scenario_assumptions_unverified"`, `rate_source`,
`assumptions_source`, and a populated `rate_lookup`. These are modeled
assumption-based estimates, not live broker quotes or Baltic sub-indices.
Numeric day fields are rounded to 1 decimal and monetary fields to 2 decimals.
Direct `recommend_vessel(..., rate_lookup=None)` calls retain a no-cost
fallback while still resolving timing and feasibility.

---

## S3.2 Deterministic Procurement MILP

Implemented in `backend/optimizer/milp_solver.py` with the CBC MILP solver.

Decision variables:

- `inventory_t[p]` (continuous) = ending inventory in period `p`, bounded by
  `[safety_stock_t, max_inventory_t]`.
- `shipments_{k,p}` (integer) = count of shipment option `k` in period `p`,
  bounded by `[0, max_shipments_per_period]`.

Candidate shipment options are generated from each origin/vessel-class option
using a deterministic parcel grid at `(dwt_min, midpoint, dwt_max)`, filtered
by vessel feasibility. Direct options are always considered; two-port
lightening options are included when `allow_lightening=True` for configured
deep-to-shallow pairs at the seeded lightening fractions.

Constraints:

- Inventory balance:

  ```text
  inventory[p] - inventory[p-1] - sum_k(cargo_k * shipments_{k,p})
      = (initial_inventory_t if p == 0 else 0) - demand_t[p]
  ```

- Period cadence:

  ```text
  sum_k shipments_{k,p} <= max_shipments_per_period
  ```

For a two-port lightening option, the full loaded cargo enters inventory in the
arrival period; the lightened/remaining split applies to the voyage legs and
costs. Onward transport for the lightened cargo is not separately modeled.

Objective:

```text
minimize inventory_holding_usd_per_t_per_period * sum_p inventory[p]
       + sum_{k,p} option_cost_usd * shipments_{k,p}
```

Solved statuses are `OPTIMAL` and `FEASIBLE`. Unsolved results retain the
response schema but return `None` for cost fields and empty schedules instead
of fabricating figures. `cost_basis` is attached to results.

---

## S3.3 Risk-Weighted Multi-Scenario Optimization

Implemented in `backend/optimizer/scenarios.py`.

The solver is a single-stage risk-weighted multi-period MILP. Shipment counts
and ending inventories are shared across deterministic BDI bands (`p10`,
`p50`, `p90`); there are no second-stage recourse variables. By default
(`enforce_lead_time=False`) period `t` models arrival/delivery periods
(shipments selected in period `t` are delivered in period `t`), preserving the
backward-compatible benchmark. Scenario values come from the period aggregation
of the Stage 2 ARIMA forecast. Default scenario weights are `{"p10": 0.2,
"p50": 0.6, "p90": 0.2}` and must sum to 1.

### Voyage lead-time mode and in-transit cargo

With `enforce_lead_time=True`, shipments are chartered in period `t` and arrive
after a voyage-specific transit lag:

```text
lead_periods = max(1, ceil(total_days / (trading_days_per_period * 7 / 5)))
```

`trading_days_per_period * 7 / 5` converts trading days to calendar days (20
trading days/period = 28 calendar days). This yields a 1-period charter-to-
arrival lag for Asia/Australia/Mozambique routes and a 2-period lag for the US
East Coast. Shipments chartered in periods whose arrival would fall beyond the
planning horizon are disallowed. Optional `in_transit_arrivals_t` supplies
pre-chartered cargo already at sea arriving in each period (tonnes, finite and
non-negative, same length as `period_demand_t`; default zeros). Because new
charters cannot arrive in Period 0 under lead-time enforcement, early-period
demand must be covered by initial inventory plus in-transit cargo; otherwise
the MILP is `INFEASIBLE`. The service response `inputs` echoes
`enforce_lead_time` and `in_transit_arrivals_t` (defaulting to
`[0.0] * len(period_demand_t)` when omitted).

For two-port lightening options, `voyage_total_days` covers both sea legs plus
all port/congestion days, but the full loaded tonnage is still credited in the
arrival period; onward transport of the lightened parcel is not separately
modeled.

For each scenario `s`:

```text
cost_s = scenario_freight_cost_s + inventory_holding_cost
```

Inventory holding cost is scenario-invariant. Expected cost is the
weighted average over the three scenarios, and the p90 scenario total cost is
the tail-risk cost. The optimization objective is:

```text
(1 - risk_aversion_p90) * E[cost] + risk_aversion_p90 * cost_p90
```

Because voyage cost is linear in BDI, minimizing this weighted objective is
equivalent to optimizing against a risk-weighted BDI rate, while the response
still reports full p10/p50/p90 scenario costs.

`compare_optimizer_vs_baseline(...)` solves the full optimizer (allowing
lightening) and a rigid baseline (`allow_lightening=False`,
`vessel_classes=("Panamax",)`). It reports:

- statuses for both plans;
- `feasibility_unlocked = True` when the optimizer is solved and the baseline
  is not;
- expected and p90 savings only when both plans are solved;
- expected demurrage delta = `optimizer_demurrage - baseline_demurrage`.

Unavailable comparison metrics are returned as `None` and rendered as `N/A`.

---

## S3.4 FastAPI Contract

Implemented in `backend/app.py`; the frontend calls
`backend.service.optimize_procurement_schedule(...)` rather than importing
optimizer modules directly.

### `POST /api/optimize`

Request body (`OptimizeRequest`, extra fields forbidden):

| Field | Type | Default | Notes |
|---|---|---|---|
| `origin_ports` | list[str] | required | At least one origin port |
| `dest_port` | str | required | Destination port |
| `period_demand_t` | list[float ≥ 0] | required | At least one period |
| `initial_inventory_t` | float ≥ 0 | required | Initial stock |
| `safety_stock_t` | float ≥ 0 | required | Lower inventory bound |
| `max_inventory_t` | float ≥ 0 | required | Must be ≥ safety stock |
| `trading_days_per_period` | int > 0 | `20` | Days per forecast bucket |
| `risk_aversion_p90` | float in [0, 1] | `0.25` | p90 objective weight |
| `inventory_holding_usd_per_t_per_period` | float ≥ 0 | `1.5` | Holding cost |
| `max_shipments_per_period` | int ≥ 0 | `2` | Cadence cap |
| `allow_lightening` | bool | `true` | Enable two-port lightening |
| `vessel_classes` | list[str] or null | `null` | Optional class restriction |
| `baseline_vessel_classes` | list[str] | `["Panamax"]` | Rigid baseline classes |
| `scenario_weights` | dict or null | `null` | `p10`/`p50`/`p90` weights summing to 1 |
| `time_limit_seconds` | float > 0 | `10.0` | Solver time limit |
| `enforce_lead_time` | bool | `false` | Model charter-to-arrival ocean transit lag; `false` keeps arrival-period benchmarking |
| `in_transit_arrivals_t` | list[float ≥ 0] or null | `null` | Pre-chartered cargo already at sea arriving each period (tonnes); length must match `period_demand_t` |

Response top-level keys:

```text
cost_basis
inputs
forecast_periods   # p10, p50, p90, period_date_ranges
optimizer          # risk-weighted schedule, costs, inventory_trajectory
baseline           # rigid direct-only Panamax comparison plan
comparison         # statuses, feasibility_unlocked, savings, demurrage delta
```

`optimizer` schedule rows expose `charter_period`, `arrival_period`,
`lead_periods`, and `voyage_total_days`; `inventory_trajectory` rows expose
`scheduled_arrivals_t` and `in_transit_arrivals_t`.

Errors: Pydantic schema/range validation errors return HTTP 422 (including
negative, non-finite, or length-mismatched `in_transit_arrivals_t`); domain
`ValueError`s return HTTP 400; a missing processed BDI dataset returns HTTP 500
with detail `"Processed BDI dataset not found. Run data/clean.py to generate
data/processed/bdi_clean.csv."` (a missing model artifact is auto-trained).

### `GET /api/recommend`

`GET /api/recommend` (and `backend.service.recommend_voyage()`) returns
`forecast`, `vessel_recommendations`, `risk_analysis`, `risk_flags`,
`idle_time_flags`, `market_timing`, and `metadata`. Feasible vessel rows are
ranked by ascending estimated `total_cost`, with infeasible rows after them.
Daily charter rates, freight `$/t`, total costs, and per-class transit days are
computed through `backend/optimizer/voyage_model.py` using BDI-calibrated
assumptions from `data/reference/optimizer_assumptions.json`. Each vessel row
and `metadata` carry
`cost_basis: "bdi_calibrated_scenario_assumptions_unverified"`; `metadata` also
exposes `scenario_cost_basis: "scenario_assumptions_unverified"`, `rate_source`,
`assumptions_source`, `rate_lookup`, and `route_speed_knots`. These are modeled
assumption-based estimates, not live charter quotes or Baltic sub-indices.

---

## Stage 3 CLI Benchmark

Run from the repository root:

```bash
python -m backend.optimizer.scenarios
```

The command reproduces the two benchmarks below. It aggregates the Stage 2
ARIMA forecast into three 20-day periods:

| Period | Date range | p10 | p50 | p90 |
|---|---|---|---|---|
| 0 | 2026-09-02 to 2026-09-29 | 2663.88 | 3102.99 | 3542.10 |
| 1 | 2026-09-30 to 2026-10-27 | 2232.22 | 3099.76 | 3967.29 |
| 2 | 2026-10-28 to 2026-11-24 | 1961.42 | 3099.76 | 4238.10 |

**Benchmark caveat:** The headline savings below are controlled scenario
ablations under unverified assumptions, not audited real-world savings. They
are sensitive to the BDI-calibrated cost assumptions, DWT class boundaries
(including the overlapping Panamax/Capesize ranges and parcel-grid boundaries),
and delivered tonnage normalization (full loaded tonnage credited in the
arrival period); changing these inputs can materially alter the deltas.

Both cases use origin Newcastle, initial inventory 10,000 MT, safety stock
5,000 MT, `risk_aversion_p90=0.25`, and max 2 shipments per period.

### Paradip benchmark

`period_demand_t = [70000, 70000, 70000]`, `max_inventory_t = 200000`.

| Metric | Optimizer | Rigid Panamax baseline |
|---|---|---|
| Status | OPTIMAL | OPTIMAL |
| Expected cost (USD) | $3,467,991.02 | $3,817,497.53 |
| p90 cost (USD) | $4,013,490.17 | $4,413,596.60 |
| Expected demurrage (USD) | $216,000.00 | $264,000.00 |

- Feasibility unlocked: **NO**
- Expected cost savings: **$349,506.51 (9.16%)**
- p90 cost savings: **$400,106.43 (9.07%)**
- Demurrage delta (optimizer − baseline): **-$48,000.00**

### Haldia benchmark

`period_demand_t = [40000, 40000, 40000]`, `max_inventory_t = 150000`.
The optimizer selects one Handysize two-port lightening voyage per period
(39,999 t cargo, 9,999.75 t lightened, 29,999.25 t remaining) via the primary
deep-water port Dhamra across all three periods; the rigid Panamax baseline is
infeasible.

| Metric | Optimizer | Rigid Panamax baseline |
|---|---|---|
| Status | OPTIMAL | INFEASIBLE |
| Expected cost (USD) | $3,086,558.53 | N/A |
| p90 cost (USD) | $3,580,236.35 | N/A |
| Expected demurrage (USD) | $270,000.00 | N/A |

- Feasibility unlocked: **YES**
- Expected cost savings: **N/A**
- p90 cost savings: **N/A**
- Demurrage delta (optimizer − baseline): **N/A**

The Haldia plan uses one Handysize two-port lightening voyage per period via the
primary deep-water port Dhamra (39,999 t cargo, 9,999.75 t lightened, 29,999.25 t
remaining). Savings and demurrage delta are intentionally reported as `N/A`
because the rigid baseline could not be solved.
