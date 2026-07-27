from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from sector_rotation.config import ProjectConfig
from sector_rotation.parsers import parse_fred_series, parse_yahoo_prices
from sector_rotation.validation import load_manifest

MOMENTUM_WINDOWS = (21, 63, 126)


def _load_raw_frames(
    config: ProjectConfig, manifest_path: str | Path
) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    manifest = load_manifest(manifest_path)
    if manifest.get("status") != "complete":
        raise ValueError("Cannot build a panel from an incomplete snapshot")
    snapshot_id = manifest["snapshot_id"]
    prices: list[pd.DataFrame] = []
    macro: list[pd.DataFrame] = []
    for entry in manifest["entries"]:
        raw_path = config.root / entry["raw_path"]
        if entry["source"] == "yahoo_finance_chart":
            prices.append(parse_yahoo_prices(raw_path, entry["dataset_id"], snapshot_id))
        elif entry["source"] == "fred_graph_csv":
            macro.append(parse_fred_series(raw_path, entry["dataset_id"], snapshot_id))
    if not prices or not macro:
        raise ValueError("Snapshot must contain both price and macro data")
    return (
        pd.concat(prices, ignore_index=True),
        pd.concat(macro, ignore_index=True),
        snapshot_id,
    )


def _feature_prices(prices: pd.DataFrame, config: ProjectConfig) -> pd.DataFrame:
    frame = prices.sort_values(["ticker", "date"]).copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame["sector"] = frame["ticker"].map(config.universe)
    frame.loc[frame["ticker"] == config.benchmark, "sector"] = "Benchmark"
    frame["price_observation_valid"] = frame[
        ["open", "high", "low", "close", "adj_close"]
    ].notna().all(axis=1)

    grouped_close = frame.groupby("ticker", sort=False)["adj_close"]
    frame["return_1d"] = grouped_close.transform(lambda values: values / values.shift(1) - 1)
    for window in MOMENTUM_WINDOWS:
        frame[f"momentum_{window}d"] = grouped_close.transform(
            lambda values, lookback=window: values / values.shift(lookback) - 1
        )
    frame["volatility_21d"] = (
        frame.groupby("ticker", sort=False)["return_1d"]
        .transform(lambda values: values.rolling(21, min_periods=15).std())
        .mul(math.sqrt(252))
    )
    horizon = config.target_horizon
    frame["forward_return_21d"] = grouped_close.transform(
        lambda values: values.shift(-horizon) / values - 1
    )

    benchmark_target = (
        frame.loc[frame["ticker"] == config.benchmark, ["date", "forward_return_21d"]]
        .rename(columns={"forward_return_21d": "benchmark_forward_return_21d"})
        .drop_duplicates("date")
    )
    frame = frame.merge(benchmark_target, on="date", how="left", validate="many_to_one")
    frame["target_relative_return_21d"] = (
        frame["forward_return_21d"] - frame["benchmark_forward_return_21d"]
    )
    return frame


def _align_macro(
    macro: pd.DataFrame,
    trading_dates: pd.Series,
    availability_lags: dict[str, int],
) -> pd.DataFrame:
    wide = (
        macro.pivot(index="observation_date", columns="series_id", values="value")
        .sort_index()
        .rename_axis(columns=None)
    )
    calendar = pd.DatetimeIndex(pd.to_datetime(trading_dates).sort_values().unique(), name="date")
    aligned_columns = {}
    for series_id in wide:
        if series_id not in availability_lags:
            raise ValueError(f"Missing availability lag for FRED series {series_id}")
        expanded_index = wide.index.union(calendar).sort_values()
        values = wide[series_id].reindex(expanded_index).ffill().reindex(calendar)
        aligned_columns[f"macro_level_{series_id}_asof"] = values.shift(
            availability_lags[series_id]
        )
    aligned = pd.DataFrame(aligned_columns, index=calendar)

    dgs2 = aligned.get("macro_level_DGS2_asof")
    dgs10 = aligned.get("macro_level_DGS10_asof")
    if dgs2 is not None and dgs10 is not None:
        aligned["macro_curve_10y2y_asof"] = dgs10 - dgs2

    change_series = ("DGS2", "DGS10", "T10YIE", "NFCI", "DFF")
    for series_id in change_series:
        level_name = f"macro_level_{series_id}_asof"
        if level_name in aligned:
            aligned[f"macro_change_21d_{series_id}_asof"] = (
                aligned[level_name] - aligned[level_name].shift(21)
            )

    for series_id in ("DTWEXBGS", "DCOILWTICO"):
        level_name = f"macro_level_{series_id}_asof"
        if level_name in aligned:
            aligned[f"macro_return_21d_{series_id}_asof"] = (
                aligned[level_name] / aligned[level_name].shift(21) - 1
            )

    if "macro_curve_10y2y_asof" in aligned:
        aligned["regime_curve_inverted_asof"] = (
            aligned["macro_curve_10y2y_asof"] < 0
        ).astype("Int8")
    if "macro_level_NFCI_asof" in aligned:
        aligned["regime_tight_financial_conditions_asof"] = (
            aligned["macro_level_NFCI_asof"] > 0
        ).astype("Int8")
    return aligned.reset_index()


def build_alpha_panel(
    config: ProjectConfig,
    manifest_path: str | Path,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    prices, macro, snapshot_id = _load_raw_frames(config, manifest_path)
    featured = _feature_prices(prices, config)
    benchmark_dates = featured.loc[featured["ticker"] == config.benchmark, "date"]
    aligned_macro = _align_macro(
        macro,
        benchmark_dates,
        config.fred_availability_lags,
    )

    panel = featured.loc[featured["ticker"].isin(config.universe)].copy()
    panel = panel.merge(aligned_macro, on="date", how="left", validate="many_to_one")
    panel["cross_section_size"] = (
        panel.groupby("date")["adj_close"].transform("count").astype("Int8")
    )
    for column in (f"momentum_{window}d" for window in MOMENTUM_WINDOWS):
        panel[f"{column}_rank"] = panel.groupby("date")[column].rank(
            method="average", pct=True
        )
    required_macro = [
        f"macro_level_{series_id}_asof"
        for series_id in config.fred_series
    ]
    panel["feature_ready"] = (
        panel["price_observation_valid"]
        & panel["momentum_126d"].notna()
        & panel["volatility_21d"].notna()
        & panel[required_macro].notna().all(axis=1)
    )
    panel = panel.sort_values(["date", "ticker"]).reset_index(drop=True)

    duplicated = int(panel.duplicated(["date", "ticker"]).sum())
    price_logic_failures = int(
        (
            (panel["high"] < panel[["open", "close", "low"]].max(axis=1))
            | (panel["low"] > panel[["open", "close", "high"]].min(axis=1))
        )
        .fillna(False)
        .sum()
    )
    report = {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "rows": len(panel),
        "columns": len(panel.columns),
        "first_date": panel["date"].min().date().isoformat(),
        "last_date": panel["date"].max().date().isoformat(),
        "tickers": sorted(panel["ticker"].unique().tolist()),
        "cross_section_size_min": int(panel.groupby("date")["adj_close"].count().min()),
        "cross_section_size_max": int(panel.groupby("date")["adj_close"].count().max()),
        "feature_ready_rows": int(panel["feature_ready"].sum()),
        "duplicate_ticker_dates": duplicated,
        "ohlc_logic_failures": price_logic_failures,
        "target_missing_rows": int(panel["target_relative_return_21d"].isna().sum()),
        "missing_price_rows": int((~panel["price_observation_valid"]).sum()),
        "latest_fred_vintage_warning": True,
    }
    if duplicated or price_logic_failures:
        raise ValueError(f"Panel quality checks failed: {report}")

    output = (
        Path(output_path)
        if output_path
        else config.root / "data" / "processed" / f"alpha_panel_{snapshot_id}.csv.gz"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    panel.to_csv(
        temporary,
        index=False,
        compression={"method": "gzip", "compresslevel": 9, "mtime": 0},
        date_format="%Y-%m-%d",
    )
    temporary.replace(output)

    schema_path = output.parent / f"alpha_panel_{snapshot_id}.schema.json"
    schema = {
        "schema_version": 1,
        "primary_key": ["date", "ticker"],
        "label_columns": [
            "forward_return_21d",
            "benchmark_forward_return_21d",
            "target_relative_return_21d",
        ],
        "label_warning": (
            "Label columns are future information and must never enter model features."
        ),
        "macro_availability": (
            "FRED levels are forward-filled to SPY trading dates, then shifted by the "
            "configured publication lag for each series; latest-vintage revision bias remains."
        ),
        "columns": [
            {"name": name, "dtype": str(dtype)}
            for name, dtype in panel.dtypes.items()
        ],
    }
    schema_path.write_text(
        json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    report_path = output.parent / f"alpha_panel_{snapshot_id}.quality.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )

    report["output_path"] = str(output.relative_to(config.root))
    report["schema_path"] = str(schema_path.relative_to(config.root))
    return report
