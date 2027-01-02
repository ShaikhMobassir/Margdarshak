"""Refresh BDI history from a CSV export or a public CSV endpoint and retrain.

Usage:
    python -m data.refresh_bdi --from-csv /path/to/bdi_export.csv
    python -m data.refresh_bdi --fetch
"""

import argparse
import io
import os
import re
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROCESSED_PATH = (
    PROJECT_ROOT / "data" / "processed" / "bdi_clean.csv"
)
DEFAULT_MODEL_DIR = PROJECT_ROOT / "artifacts"
STOOQ_BDI_URL = "https://stooq.com/q/d/l/?s=^bdi&i=d"
DEFAULT_FETCH_TIMEOUT_SECONDS = 15.0


_YEAR_LAST_DATE_RE = re.compile(
    r"^(\d{1,2})[/-](\d{1,2})[/-](\d{2}|\d{4})$"
)


def _try_year_month_day(year, month, day):
    if year < 100:
        year += 2000 if year < 69 else 1900
    try:
        return pd.Timestamp(year=year, month=month, day=day)
    except (TypeError, ValueError):
        return None


def _classify_non_iso_date(value):
    match = _YEAR_LAST_DATE_RE.match(value)
    if match is None:
        fallback = pd.to_datetime(value, errors="coerce")
        if pd.isna(fallback):
            return "invalid", None, None
        return "resolved", fallback.normalize(), None

    first, second, year = (int(part) for part in match.groups())
    dmy = _try_year_month_day(year, second, first)
    mdy = _try_year_month_day(year, first, second)
    if dmy is None and mdy is None:
        return "invalid", None, None
    if dmy is not None and mdy is not None:
        if dmy == mdy:
            return "resolved", dmy, None
        return "ambiguous", None, (dmy, mdy)
    if dmy is not None:
        return "dmy", dmy, None
    return "mdy", mdy, None


def _parse_dates(series):
    text = (
        series.astype(str)
        .str.strip()
        .str.replace('"', "", regex=False)
        .str.replace("'", "", regex=False)
        .str.strip()
    )
    parsed = pd.to_datetime(text, format="%Y-%m-%d", errors="coerce")
    missing = parsed.isna()
    if not missing.any():
        return parsed

    parsed = parsed.copy()
    entries = []
    has_dmy = False
    has_mdy = False
    has_ambiguous = False
    for idx in text.index[missing]:
        kind, timestamp, pair = _classify_non_iso_date(text.loc[idx])
        entries.append((idx, kind, timestamp, pair))
        if kind == "dmy":
            has_dmy = True
        elif kind == "mdy":
            has_mdy = True
        elif kind == "ambiguous":
            has_ambiguous = True

    if has_dmy and has_mdy:
        raise ValueError(
            "BDI CSV contains mixed ambiguous date formats "
            "(DD/MM/YYYY and MM/DD/YYYY); use ISO YYYY-MM-DD dates."
        )

    if has_dmy:
        chosen_order = "dmy"
    elif has_mdy:
        chosen_order = "mdy"
    elif has_ambiguous:
        chosen_order = "dmy"
    else:
        chosen_order = None
    for idx, kind, timestamp, pair in entries:
        resolved = None
        if kind == "resolved":
            resolved = timestamp
        elif kind == "dmy" and chosen_order == "dmy":
            resolved = timestamp
        elif kind == "mdy" and chosen_order == "mdy":
            resolved = timestamp
        elif kind == "ambiguous":
            if chosen_order == "dmy":
                resolved = pair[0]
            elif chosen_order == "mdy":
                resolved = pair[1]
        parsed.loc[idx] = resolved if resolved is not None else pd.NaT
    return parsed


def _parse_bdi_csv(source):
    """Parse and strictly validate a BDI CSV from a path or text buffer."""
    try:
        df = pd.read_csv(source)
    except Exception as exc:
        raise ValueError(f"Could not read BDI CSV: {exc}") from exc

    if df.empty:
        raise ValueError("BDI CSV contains no data rows.")

    df = df.rename(columns={c: str(c).strip().lower() for c in df.columns})
    date_col = "date" if "date" in df.columns else df.columns[0]
    price_col = None
    for candidate in ("bdi", "price", "close", "last"):
        if candidate in df.columns:
            price_col = candidate
            break
    if price_col is None:
        if len(df.columns) < 2:
            raise ValueError(
                "BDI CSV must contain a date column and a price/close/bdi column."
            )
        price_col = df.columns[1]

    dates = _parse_dates(df[date_col])
    if dates.isna().any():
        bad = df.loc[dates.isna(), date_col].astype(str).head(3).tolist()
        raise ValueError(
            "BDI CSV contains invalid or missing dates: " + ", ".join(bad)
        )

    cleaned_prices = (
        df[price_col]
        .astype(str)
        .str.replace(",", "", regex=False)
        .str.replace('"', "", regex=False)
        .str.replace("'", "", regex=False)
        .str.strip()
    )
    prices = pd.to_numeric(cleaned_prices, errors="coerce").astype(float)
    bad_prices = prices.isna() | ~np.isfinite(prices.to_numpy(dtype=float))
    if bad_prices.any():
        bad = [str(value) for value in df.loc[bad_prices, price_col].head(3)]
        raise ValueError(
            "BDI CSV contains non-numeric or non-finite prices: "
            + ", ".join(bad)
        )
    if (prices <= 0).any():
        bad = prices.loc[prices <= 0].head(3).tolist()
        raise ValueError(
            "BDI CSV contains non-positive prices: "
            + ", ".join(str(value) for value in bad)
        )

    normalized = pd.DataFrame(
        {"date": dates.dt.normalize(), "bdi": prices}
    )
    normalized = normalized.loc[
        normalized["date"].dt.dayofweek < 5
    ].reset_index(drop=True)
    if normalized.empty:
        raise ValueError("BDI CSV contains no weekday observations.")
    return normalized


def merge_bdi_history(existing, incoming):
    """Merge incoming rows, preferring fresh values on duplicate dates."""
    frames = []
    if existing is not None and not existing.empty:
        frames.append(existing)
    frames.append(incoming)
    merged = pd.concat(frames, ignore_index=True)
    merged = merged.drop_duplicates(subset=["date"], keep="last")
    merged = merged.sort_values("date").reset_index(drop=True)

    if merged["date"].duplicated().any():
        raise ValueError("Merged BDI history contains duplicate dates.")
    if not merged["date"].is_monotonic_increasing:
        raise ValueError("Merged BDI history is not chronologically sorted.")
    if not bool(np.isfinite(merged["bdi"].to_numpy(dtype=float)).all()):
        raise ValueError("Merged BDI history contains non-finite prices.")
    if not bool((merged["bdi"] > 0).all()):
        raise ValueError("Merged BDI history contains non-positive prices.")
    if not bool((merged["date"].dt.dayofweek < 5).all()):
        raise ValueError("Merged BDI history contains weekend dates.")
    return merged


def _atomic_write_csv(df, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    output = df.copy()
    output["date"] = pd.to_datetime(output["date"]).dt.strftime("%Y-%m-%d")
    output = output[["date", "bdi"]]

    fd, temp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    os.close(fd)
    try:
        output.to_csv(temp_name, index=False)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _train_bdi_model(processed_path, model_dir):
    from backend.forecasting import train_model

    return train_model.train(
        "bdi",
        engine="arima",
        model_dir=str(model_dir),
        data_path=str(processed_path),
    )


def _refresh_from_frame(
    incoming,
    processed_path=DEFAULT_PROCESSED_PATH,
    model_dir=DEFAULT_MODEL_DIR,
    train_fn=None,
):
    processed_path = Path(processed_path)
    model_dir = Path(model_dir)
    existing = None
    if processed_path.exists():
        existing = _parse_bdi_csv(processed_path)
    merged = merge_bdi_history(existing, incoming)
    _atomic_write_csv(merged, processed_path)

    trainer = train_fn if train_fn is not None else _train_bdi_model
    trainer(processed_path, model_dir)
    return merged


def refresh_from_csv(
    csv_path,
    processed_path=DEFAULT_PROCESSED_PATH,
    model_dir=DEFAULT_MODEL_DIR,
    train_fn=None,
):
    incoming = _parse_bdi_csv(csv_path)
    return _refresh_from_frame(
        incoming,
        processed_path=processed_path,
        model_dir=model_dir,
        train_fn=train_fn,
    )


def _append_api_key(url, api_key):
    if not api_key:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}apikey={urllib.parse.quote(str(api_key), safe='')}"


def fetch_bdi_csv(
    url=STOOQ_BDI_URL,
    timeout=DEFAULT_FETCH_TIMEOUT_SECONDS,
    api_key=None,
):
    """Download and validate BDI daily CSV data; fail loudly on any issue."""
    manual_hint = (
        "Set STOOQ_API_KEY or pass --api-key if Stooq blocks keyless "
        "requests, or download a BDI CSV manually from "
        "Stooq/Investing.com/MacroMicro and run "
        "`python -m data.refresh_bdi --from-csv <path>`."
    )
    resolved_api_key = api_key or os.environ.get("STOOQ_API_KEY")
    request_url = _append_api_key(url, resolved_api_key)
    request = urllib.request.Request(
        request_url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; Margdarshak/1.0)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
            payload = response.read()
    except Exception as exc:
        raise RuntimeError(
            f"Failed to download BDI data from {url}: {exc}. {manual_hint}"
        ) from exc

    text = payload.decode("utf-8-sig", errors="replace").strip()
    if not text:
        raise RuntimeError(
            f"Downloaded BDI data from {url} was empty. {manual_hint}"
        )
    lowered = text[:1000].lower()
    if "<html" in lowered or lowered.startswith("<!doctype"):
        raise RuntimeError(
            f"Downloaded BDI data from {url} was an HTML page, not CSV. "
            f"{manual_hint}"
        )
    try:
        return _parse_bdi_csv(io.StringIO(text))
    except ValueError as exc:
        raise RuntimeError(
            f"Downloaded BDI CSV from {url} failed validation: {exc}. "
            f"{manual_hint}"
        ) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Refresh BDI history and retrain the ARIMA model."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--from-csv",
        help="Path to a freshly downloaded BDI CSV export.",
    )
    source.add_argument(
        "--fetch",
        action="store_true",
        help="Attempt to download latest BDI history from Stooq.",
    )
    parser.add_argument(
        "--processed-path",
        default=str(DEFAULT_PROCESSED_PATH),
        help="Path to canonical processed BDI CSV.",
    )
    parser.add_argument(
        "--model-dir",
        default=str(DEFAULT_MODEL_DIR),
        help="Directory for the retrained model artifact.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_FETCH_TIMEOUT_SECONDS,
        help="Download timeout in seconds for --fetch.",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help=(
            "Optional Stooq API key for --fetch (falls back to "
            "STOOQ_API_KEY environment variable)."
        ),
    )
    args = parser.parse_args(argv)

    try:
        if args.fetch:
            incoming = fetch_bdi_csv(
                timeout=args.timeout,
                api_key=args.api_key or os.environ.get("STOOQ_API_KEY"),
            )
            merged = _refresh_from_frame(
                incoming,
                processed_path=args.processed_path,
                model_dir=args.model_dir,
            )
        else:
            merged = refresh_from_csv(
                args.from_csv,
                processed_path=args.processed_path,
                model_dir=args.model_dir,
            )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Processed BDI history saved to {args.processed_path}")
    print(f"   Rows: {len(merged)}")
    print(
        "   Date range: "
        f"{merged['date'].min().strftime('%Y-%m-%d')} to "
        f"{merged['date'].max().strftime('%Y-%m-%d')}"
    )
    print(f"   Latest BDI: {merged['bdi'].iloc[-1]:,.0f}")
    print(f"   Model retrained in: {args.model_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
