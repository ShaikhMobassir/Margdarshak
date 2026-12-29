# Stage 2 Walk-Forward Benchmark Report

- **Data:** `data/processed/bdi_clean.csv`
- **Dataset rows:** 1635
- **Dataset bounds:** 2020-02-03 to 2026-09-01
- **Generated at:** 2026-12-29T15:13:23.931318+00:00

## Benchmark Protocol

- **Shared origins:** 8 shared origins; every model is fit once per origin on the identical training window, predicts the maximum horizon once, and is scored on identical slices.
- **Horizons:** h=5, 10, 20, 45, 60, 90 trading days.
- **Configuration:** step=60, min_train_rows=750, n_splits=8.
- **Cutoff span:** first training start 2020-02-03; latest training cutoff 2026-04-20; h=90 test windows span 2024-08-12 to 2026-09-01.
- **Zero-leakage guarantees:** models fit only on rows up to each origin's cutoff and on copies of the training frame; every prediction date is strictly after the cutoff; post-cutoff targets never enter training or fitting; all models share identical origin cutoffs and test windows.

## Model Comparison

| Model | Horizon | MAE | RMSE | MAPE % | MASE | Rel MAE vs Naive | 80% PI Coverage | Mean PI Width | Runtime (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| naive | 5 | 88.575 | 100.258 | 5.19 | 1.912 | 1.000 | 80.0% | 290.413 | 0.115 |
| naive | 10 | 123.025 | 138.817 | 7.03 | 2.647 | 1.000 | 77.5% | 389.217 | 0.115 |
| naive | 20 | 169.775 | 202.004 | 9.51 | 3.649 | 1.000 | 78.8% | 534.118 | 0.115 |
| naive | 45 | 256.119 | 306.896 | 14.56 | 5.489 | 1.000 | 78.1% | 786.841 | 0.115 |
| naive | 60 | 288.048 | 342.231 | 17.45 | 6.176 | 1.000 | 81.7% | 905.150 | 0.115 |
| naive | 90 | 344.818 | 412.195 | 19.94 | 7.403 | 1.000 | 82.4% | 1104.337 | 0.115 |
| ets | 5 | 106.322 | 119.504 | 5.92 | 2.297 | 1.200 | 90.0% | 430.445 | 0.310 |
| ets | 10 | 146.052 | 161.641 | 8.12 | 3.145 | 1.187 | 93.8% | 794.345 | 0.310 |
| ets | 20 | 174.962 | 201.071 | 10.00 | 3.757 | 1.031 | 96.9% | 1412.212 | 0.310 |
| ets | 45 | 252.629 | 289.209 | 14.47 | 5.411 | 0.986 | 98.6% | 2513.493 | 0.310 |
| ets | 60 | 280.966 | 324.383 | 17.10 | 6.024 | 0.975 | 99.0% | 3015.576 | 0.310 |
| ets | 90 | 333.918 | 392.336 | 19.25 | 7.170 | 0.968 | 99.3% | 3842.832 | 0.310 |
| arima | 5 | 101.299 | 112.569 | 5.76 | 2.189 | 1.144 | 85.0% | 368.037 | 8.792 |
| arima | 10 | 135.899 | 149.922 | 7.65 | 2.927 | 1.105 | 90.0% | 588.008 | 8.792 |
| arima | 20 | 176.986 | 207.415 | 9.99 | 3.804 | 1.042 | 95.0% | 911.269 | 8.792 |
| arima | 45 | 255.195 | 299.850 | 14.58 | 5.469 | 0.996 | 96.7% | 1458.877 | 8.792 |
| arima | 60 | 286.711 | 335.988 | 17.43 | 6.148 | 0.995 | 97.5% | 1709.333 | 8.792 |
| arima | 90 | 340.573 | 403.241 | 19.73 | 7.312 | 0.988 | 98.3% | 2125.635 | 8.792 |
| prophet | 5 | 333.930 | 341.287 | 19.75 | 7.170 | 3.770 | 65.0% | 746.532 | 3.361 |
| prophet | 10 | 364.918 | 377.963 | 20.78 | 7.840 | 2.966 | 57.5% | 751.196 | 3.361 |
| prophet | 20 | 368.635 | 393.625 | 19.80 | 7.950 | 2.171 | 55.6% | 753.913 | 3.361 |
| prophet | 45 | 430.772 | 489.672 | 22.59 | 9.258 | 1.682 | 49.4% | 766.765 | 3.361 |
| prophet | 60 | 425.640 | 498.845 | 23.31 | 9.120 | 1.478 | 53.3% | 784.021 | 3.361 |
| prophet | 90 | 511.816 | 596.127 | 27.66 | 10.975 | 1.484 | 47.4% | 843.835 | 3.361 |
| lightgbm | 5 | 164.149 | 172.709 | 10.47 | 3.532 | 1.853 | 85.0% | 327.272 | 54.640 |
| lightgbm | 10 | 206.582 | 222.361 | 12.60 | 4.440 | 1.679 | 72.5% | 402.968 | 54.640 |
| lightgbm | 20 | 223.830 | 246.803 | 13.10 | 4.801 | 1.318 | 67.5% | 498.746 | 54.640 |
| lightgbm | 45 | 299.271 | 337.575 | 16.64 | 6.437 | 1.168 | 54.2% | 538.069 | 54.640 |
| lightgbm | 60 | 301.833 | 346.368 | 17.68 | 6.490 | 1.048 | 57.5% | 561.984 | 54.640 |
| lightgbm | 90 | 371.284 | 428.249 | 20.59 | 8.001 | 1.077 | 52.8% | 643.075 | 54.640 |

## ARIMA vs Naive Transparency

- **ARIMA beats Naive:** h=45 (Rel MAE 0.996; ARIMA MAE 255.195 vs Naive MAE 256.119), h=60 (Rel MAE 0.995; ARIMA MAE 286.711 vs Naive MAE 288.048), h=90 (Rel MAE 0.988; ARIMA MAE 340.573 vs Naive MAE 344.818)
- **ARIMA loses to Naive:** h=5 (Rel MAE 1.144; ARIMA MAE 101.299 vs Naive MAE 88.575), h=10 (Rel MAE 1.105; ARIMA MAE 135.899 vs Naive MAE 123.025), h=20 (Rel MAE 1.042; ARIMA MAE 176.986 vs Naive MAE 169.775)
- **ARIMA ties Naive:** None

## Point-Accuracy Winners by Horizon

- **h=5:** **naive** (MAE 88.575; Rel MAE vs Naive 1.000; MAPE 5.19%; MASE 1.912).
- **h=10:** **naive** (MAE 123.025; Rel MAE vs Naive 1.000; MAPE 7.03%; MASE 2.647).
- **h=20:** **naive** (MAE 169.775; Rel MAE vs Naive 1.000; MAPE 9.51%; MASE 3.649).
- **h=45:** **ets** (MAE 252.629; Rel MAE vs Naive 0.986; MAPE 14.47%; MASE 5.411).
- **h=60:** **ets** (MAE 280.966; Rel MAE vs Naive 0.975; MAPE 17.10%; MASE 6.024).
- **h=90:** **ets** (MAE 333.918; Rel MAE vs Naive 0.968; MAPE 19.25%; MASE 7.170).

## 80% Interval Calibration

| Model | Mean 80% PI Coverage | Deviation vs 80% | Calibration | Mean PI Width |
| --- | ---: | ---: | --- | ---: |
| naive | 79.7% | -0.3 pp | near-80% calibration | 668.346 |
| ets | 96.2% | +16.2 pp | over-coverage | 2001.484 |
| arima | 93.8% | +13.7 pp | over-coverage | 1193.526 |
| prophet | 54.7% | -25.3 pp | under-coverage | 774.377 |
| lightgbm | 64.9% | -15.1 pp | under-coverage | 495.352 |

- **Naive persistence (`naive`):** mean 80% PI coverage 79.7% (near-80% calibration), mean PI width 668.346.
- **ETS (`ets`):** mean 80% PI coverage 96.2% (over-coverage), mean PI width 2001.484.
- **ARIMA (`arima`):** mean 80% PI coverage 93.8% (over-coverage), mean PI width 1193.526.
- **Prophet (`prophet`):** mean 80% PI coverage 54.7% (under-coverage), mean PI width 774.377.
- **LightGBM (`lightgbm`):** mean 80% PI coverage 64.9% (under-coverage), mean PI width 495.352.

ARIMA shows over-coverage (mean coverage 93.8%, +13.7 pp vs 80%), contrasting with LightGBM's under-coverage (mean coverage 64.9%, -15.1 pp vs 80%) and ETS's over-coverage (mean coverage 96.2%, +16.2 pp vs 80%).

Mean interval width ranges from 495.352 (LightGBM) to 2001.484 (ETS); width alone does not establish calibration.

## Recommendation for S2.5

Selection rule: prioritize 80% interval calibration (mean coverage within ±5 percentage points of 80%), then choose the lowest average relative MAE vs naive across horizons. If no model is calibrated, choose the lowest-error model and flag interval recalibration.

**Recommended model: Naive persistence (`naive`).** Mean 80% PI coverage 79.7% (near-80% calibration); average relative MAE vs naive 1.000; runtime 0.115 s.

Point-accuracy leaders at individual horizons (ETS) fall outside the ±5 pp calibration band and are not recommended as-is for S2.5; revisit only after interval recalibration.
