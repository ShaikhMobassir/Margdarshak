# Baltic Dry Index Data

## Raw dataset

The canonical input is `raw/Baltic_Dry_Index_Historical_Data.csv`.

- **Coverage:** 2020-02-03 through 2026-09-01
- **Observations:** 1,635 trading days
- **Columns:** `Date`, `Price`, `Open`, `High`, `Low`, `Vol.`, `Change %`

The cleaning pipeline uses `Date` and `Price`; the remaining columns stay only in the raw export.

## Cleaning

From the repository root, run:

```bash
.venv/bin/python data/clean.py
```

`clean.py` performs the following steps:

1. Normalizes column names to lowercase.
2. Parses dates as day-first (`%d-%m-%Y`, with a day-first fallback).
3. Removes commas and quotes from `Price` and converts it to numeric BDI values.
4. Retains `date` and `bdi`, dropping rows where either value is missing.
5. Deduplicates observations by date, retaining the first valid observation.
6. Retains observed Monday–Friday trading days without resampling or filling calendar gaps.
7. Sorts observations chronologically from oldest to newest and asserts that dates are unique, sorted weekdays and BDI values are positive and non-null.
8. Writes `processed/bdi_clean.csv` with columns `date,bdi`.

The processed dataset contains **1,635 observed trading-day rows**, covering 2020-02-03 through 2026-09-01.
