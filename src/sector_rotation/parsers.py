from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


def _load_yahoo_result(path: str | Path, ticker: str) -> dict:
    raw_path = Path(path)
    payload = json.loads(raw_path.read_text(encoding="utf-8"))
    chart = payload.get("chart", {})
    if chart.get("error"):
        raise ValueError(f"{ticker}: Yahoo chart error: {chart['error']}")
    results = chart.get("result") or []
    if len(results) != 1:
        raise ValueError(f"{ticker}: expected one Yahoo chart result, got {len(results)}")
    return results[0]


def parse_yahoo_prices(path: str | Path, ticker: str, snapshot_id: str) -> pd.DataFrame:
    result = _load_yahoo_result(path, ticker)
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


def parse_yahoo_actions(path: str | Path, ticker: str, snapshot_id: str) -> pd.DataFrame:
    result = _load_yahoo_result(path, ticker)
    exchange_timezone = result.get("meta", {}).get(
        "exchangeTimezoneName", "America/New_York"
    )
    actions: list[dict] = []
    event_groups = result.get("events") or {}
    for event in (event_groups.get("dividends") or {}).values():
        timestamp = pd.to_datetime(event["date"], unit="s", utc=True)
        actions.append(
            {
                "ticker": ticker,
                "date": timestamp.tz_convert(exchange_timezone).date(),
                "vendor_timestamp_utc": timestamp,
                "action_type": "dividend",
                "cash_dividend": pd.to_numeric(event.get("amount"), errors="coerce"),
                "split_numerator": pd.NA,
                "split_denominator": pd.NA,
                "split_ratio": pd.NA,
                "source_snapshot_id": snapshot_id,
            }
        )
    for event in (event_groups.get("splits") or {}).values():
        timestamp = pd.to_datetime(event["date"], unit="s", utc=True)
        numerator = pd.to_numeric(event.get("numerator"), errors="coerce")
        denominator = pd.to_numeric(event.get("denominator"), errors="coerce")
        actions.append(
            {
                "ticker": ticker,
                "date": timestamp.tz_convert(exchange_timezone).date(),
                "vendor_timestamp_utc": timestamp,
                "action_type": "split",
                "cash_dividend": pd.NA,
                "split_numerator": numerator,
                "split_denominator": denominator,
                "split_ratio": (
                    numerator / denominator
                    if pd.notna(numerator) and pd.notna(denominator) and denominator != 0
                    else pd.NA
                ),
                "source_snapshot_id": snapshot_id,
            }
        )
    columns = [
        "ticker",
        "date",
        "vendor_timestamp_utc",
        "action_type",
        "cash_dividend",
        "split_numerator",
        "split_denominator",
        "split_ratio",
        "source_snapshot_id",
    ]
    return pd.DataFrame(actions, columns=columns)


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


def parse_alfred_initial_release(
    path: str | Path, series_id: str, snapshot_id: str
) -> pd.DataFrame:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("error_code") or payload.get("error_message"):
        message = payload.get("error_message", "unknown ALFRED error")
        if (
            payload.get("error_code") == 400
            and "does not exist in ALFRED" in message
        ):
            observations = []
        else:
            raise ValueError(f"{series_id}: ALFRED API error: {message}")
    else:
        observations = payload.get("observations")
    if not isinstance(observations, list):
        raise ValueError(f"{series_id}: ALFRED response has no observations list")

    parsed = pd.DataFrame(
        {
            "observation_date": pd.to_datetime(
                [item.get("date") for item in observations], errors="coerce"
            ),
            "release_date": pd.to_datetime(
                [item.get("realtime_start") for item in observations], errors="coerce"
            ),
            "vintage_end_date": pd.to_datetime(
                [item.get("realtime_end") for item in observations], errors="coerce"
            ),
            "series_id": series_id,
            "value": pd.to_numeric(
                [item.get("value") for item in observations], errors="coerce"
            ),
            "source_snapshot_id": snapshot_id,
        }
    )
    if parsed[["observation_date", "release_date"]].isna().any().any():
        raise ValueError(f"{series_id}: invalid ALFRED observation or release dates")
    parsed["release_before_observation"] = (
        parsed["release_date"] < parsed["observation_date"]
    )
    return parsed
