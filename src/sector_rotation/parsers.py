from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


def parse_yahoo_prices(path: str | Path, ticker: str, snapshot_id: str) -> pd.DataFrame:
    raw_path = Path(path)
    payload = json.loads(raw_path.read_text(encoding="utf-8"))
    chart = payload.get("chart", {})
    if chart.get("error"):
        raise ValueError(f"{ticker}: Yahoo chart error: {chart['error']}")
    results = chart.get("result") or []
    if len(results) != 1:
        raise ValueError(f"{ticker}: expected one Yahoo chart result, got {len(results)}")

    result = results[0]
    timestamps = result.get("timestamp") or []
    quote_blocks = result.get("indicators", {}).get("quote") or []
    adjusted_blocks = result.get("indicators", {}).get("adjclose") or []
    if not timestamps or len(quote_blocks) != 1 or len(adjusted_blocks) != 1:
        raise ValueError(f"{ticker}: incomplete Yahoo chart payload")

    quote = quote_blocks[0]
    adjusted = adjusted_blocks[0].get("adjclose") or []
    expected = len(timestamps)
    columns = {
        "open": quote.get("open") or [],
        "high": quote.get("high") or [],
        "low": quote.get("low") or [],
        "close": quote.get("close") or [],
        "volume": quote.get("volume") or [],
        "adj_close": adjusted,
    }
    bad_lengths = {name: len(values) for name, values in columns.items() if len(values) != expected}
    if bad_lengths:
        raise ValueError(f"{ticker}: Yahoo array lengths do not match timestamps: {bad_lengths}")

    timestamps_utc = pd.to_datetime(timestamps, unit="s", utc=True)
    exchange_timezone = result.get("meta", {}).get("exchangeTimezoneName", "America/New_York")
    frame = pd.DataFrame(columns)
    frame.insert(0, "vendor_timestamp_utc", timestamps_utc)
    frame.insert(0, "date", timestamps_utc.tz_convert(exchange_timezone).date)
    frame.insert(0, "ticker", ticker)
    frame["source_snapshot_id"] = snapshot_id
    frame["exchange_timezone"] = exchange_timezone
    for name in ("open", "high", "low", "close", "adj_close", "volume"):
        frame[name] = pd.to_numeric(frame[name], errors="coerce")
    return frame


def parse_fred_series(path: str | Path, series_id: str, snapshot_id: str) -> pd.DataFrame:
    frame = pd.read_csv(path, na_values=["."])
    date_candidates = [name for name in ("observation_date", "DATE", "date") if name in frame]
    if len(date_candidates) != 1:
        raise ValueError(f"{series_id}: could not identify one FRED date column")

    value_candidates = [name for name in (series_id, "value", "VALUE") if name in frame]
    if len(value_candidates) != 1:
        non_date = [name for name in frame if name != date_candidates[0]]
        if len(non_date) != 1:
            raise ValueError(f"{series_id}: could not identify one FRED value column")
        value_column = non_date[0]
    else:
        value_column = value_candidates[0]

    parsed = pd.DataFrame(
        {
            "observation_date": pd.to_datetime(frame[date_candidates[0]], errors="coerce"),
            "series_id": series_id,
            "value": pd.to_numeric(frame[value_column], errors="coerce"),
            "source_snapshot_id": snapshot_id,
        }
    )
    if parsed["observation_date"].isna().any():
        raise ValueError(f"{series_id}: invalid observation dates")
    return parsed
