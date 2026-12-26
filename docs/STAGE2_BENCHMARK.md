# Stage 2 Walk-Forward Benchmark Report

- **Data:** `data/processed/bdi_clean.csv`
- **Dataset rows:** 1635
- **Dataset bounds:** 2020-02-03 to 2026-09-01
- **Generated at:** 2026-12-26T16:42:28.064232+00:00

## Benchmark Protocol

- **Shared origins:** 8 shared origins; every model is fit once per origin on the identical training window, predicts the maximum horizon once, and is scored on identical slices.
- **Horizons:** h=5, 20, 45 trading days.
- **Configuration:** step=60, min_train_rows=750, n_splits=8.
- **Cutoff span:** first training start 2020-02-03; latest training cutoff 2026-06-29; h=45 test windows span 2024-10-15 to 2026-09-01.
- **Zero-leakage guarantees:** models fit only on rows up to each origin's cutoff and on copies of the training frame; every prediction date is strictly after the cutoff; post-cutoff targets never enter training or fitting; all models share identical origin cutoffs and test windows.

## Model Comparison

| Model | Horizon | MAE | RMSE | MAPE % | MASE | Rel MAE vs Naive | 80% PI Coverage | Mean PI Width | Runtime (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| naive | 5 | 114.025 | 132.909 | 6.82 | 2.458 | 1.000 | 67.5% | 288.472 | 0.124 |
| naive | 20 | 257.062 | 289.145 | 15.46 | 5.547 | 1.000 | 56.2% | 530.548 | 0.124 |
| naive | 45 | 338.897 | 389.147 | 17.89 | 7.324 | 1.000 | 60.8% | 781.582 | 0.124 |
| ets | 5 | 96.770 | 116.961 | 5.58 | 2.083 | 0.849 | 85.0% | 427.253 | 0.427 |
| ets | 20 | 277.115 | 312.873 | 16.20 | 5.982 | 1.078 | 94.4% | 1398.178 | 0.427 |
| ets | 45 | 392.837 | 446.037 | 20.50 | 8.495 | 1.159 | 97.5% | 2487.225 | 0.427 |
| arima | 5 | 95.983 | 116.054 | 5.51 | 2.068 | 0.842 | 80.0% | 365.392 | 13.042 |
| arima | 20 | 251.343 | 285.352 | 14.86 | 5.423 | 0.978 | 82.5% | 906.911 | 13.042 |
| arima | 45 | 350.671 | 406.729 | 18.32 | 7.580 | 1.035 | 86.9% | 1454.135 | 13.042 |
| prophet | 5 | 265.293 | 275.094 | 16.15 | 5.707 | 2.327 | 75.0% | 754.902 | 5.041 |
| prophet | 20 | 271.117 | 309.094 | 16.43 | 5.855 | 1.055 | 78.1% | 758.368 | 5.041 |
| prophet | 45 | 389.984 | 444.697 | 21.39 | 8.437 | 1.151 | 57.2% | 772.525 | 5.041 |
| lightgbm | 5 | 112.344 | 128.461 | 7.37 | 2.413 | 0.985 | 45.0% | 237.184 | 42.438 |
| lightgbm | 20 | 234.332 | 273.066 | 14.10 | 5.069 | 0.912 | 43.8% | 393.091 | 42.438 |
| lightgbm | 45 | 361.462 | 417.690 | 19.04 | 7.834 | 1.067 | 37.5% | 526.986 | 42.438 |

## Point-Accuracy Winners by Horizon

- **h=5:** **arima** (MAE 95.983; Rel MAE vs Naive 0.842; MAPE 5.51%; MASE 2.068).
- **h=20:** **lightgbm** (MAE 234.332; Rel MAE vs Naive 0.912; MAPE 14.10%; MASE 5.069).
- **h=45:** **naive** (MAE 338.897; Rel MAE vs Naive 1.000; MAPE 17.89%; MASE 7.324).

## 80% Interval Calibration

| Model | Mean 80% PI Coverage | Deviation vs 80% | Calibration | Mean PI Width |
| --- | ---: | ---: | --- | ---: |
| naive | 61.5% | -18.5 pp | under-coverage | 533.534 |
| ets | 92.3% | +12.3 pp | over-coverage | 1437.552 |
| arima | 83.1% | +3.1 pp | near-80% calibration | 908.813 |
| prophet | 70.1% | -9.9 pp | under-coverage | 761.932 |
| lightgbm | 42.1% | -37.9 pp | under-coverage | 385.753 |

- **Naive persistence (`naive`):** mean 80% PI coverage 61.5% (under-coverage), mean PI width 533.534.
- **ETS (`ets`):** mean 80% PI coverage 92.3% (over-coverage), mean PI width 1437.552.
- **ARIMA (`arima`):** mean 80% PI coverage 83.1% (near-80% calibration), mean PI width 908.813.
- **Prophet (`prophet`):** mean 80% PI coverage 70.1% (under-coverage), mean PI width 761.932.
- **LightGBM (`lightgbm`):** mean 80% PI coverage 42.1% (under-coverage), mean PI width 385.753.

ARIMA shows near-80% calibration (mean coverage 83.1%, +3.1 pp vs 80%), contrasting with LightGBM's under-coverage (mean coverage 42.1%, -37.9 pp vs 80%) and ETS's over-coverage (mean coverage 92.3%, +12.3 pp vs 80%).

Mean interval width ranges from 385.753 (LightGBM) to 1437.552 (ETS); width alone does not establish calibration.

## Recommendation for S2.5

Selection rule: prioritize 80% interval calibration (mean coverage within ±5 percentage points of 80%), then choose the lowest average relative MAE vs naive across horizons. If no model is calibrated, choose the lowest-error model and flag interval recalibration.

**Recommended model: ARIMA (`arima`).** Mean 80% PI coverage 83.1% (near-80% calibration); average relative MAE vs naive 0.951; runtime 13.042 s.

Point-accuracy leaders at individual horizons (LightGBM, Naive persistence) fall outside the ±5 pp calibration band and are not recommended as-is for S2.5; revisit only after interval recalibration.

Runtime note: Naive persistence is fastest at 0.124 s, while ARIMA runs in 13.042 s.
