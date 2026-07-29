from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from sector_rotation.config import ProjectConfig
from sector_rotation.parsers import (
    parse_alfred_initial_release,
    parse_yahoo_actions,
    parse_yahoo_prices,
)
from sector_rotation.validation import load_manifest

MOMENTUM_WINDOWS = (21, 63, 126)
CHARACTERISTIC_COLUMNS = (
    "momentum_21d",
    "momentum_63d",
    "momentum_126d",
    "volatility_21d",
)
LABEL_COLUMNS = (
    "target_sector_return_21d_next_open",
    "target_benchmark_return_21d_next_open",
    "target_relative_return_21d_next_open",
    "target_sector_return_21d_close",
    "target_benchmark_return_21d_close",
    "target_relative_return_21d_close",
)


def _sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _display_path(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def _git_state(root: Path) -> tuple[str, bool]:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return commit, not bool(status.strip())


def _load_security_master(config: ProjectConfig) -> pd.DataFrame:
    if config.security_master_path is None:
        raise ValueError("A security master path is required for the Day 2 panel")
    master = pd.read_csv(config.security_master_path, dtype=str)
    required = {
        "instrument_id",
        "ticker",
        "sector",
        "cusip",
        "isin",
        "listing_date",
        "delisting_date",
        "source_url",
    }
    missing = required - set(master)
    if missing:
        raise ValueError(f"Security master is missing columns: {sorted(missing)}")
    if master["ticker"].duplicated().any() or master["instrument_id"].duplicated().any():
        raise ValueError("Security master ticker and instrument_id values must be unique")

    master["ticker"] = master["ticker"].str.upper()
    master["listing_date"] = pd.to_datetime(master["listing_date"], errors="coerce")
    master["delisting_date"] = pd.to_datetime(
        master["delisting_date"], errors="coerce"
    )
    if master["listing_date"].isna().any():
        raise ValueError("Every security-master row requires a valid listing_date")
    expected = set(config.price_tickers)
    observed = set(master["ticker"])
    if observed != expected:
        raise ValueError(
            "Security master tickers must exactly match the configured price universe; "
            f"missing={sorted(expected - observed)}, extra={sorted(observed - expected)}"
        )
    configured_sectors = {**config.universe, config.benchmark: "Benchmark"}
    mismatched = master.loc[
        master["sector"] != master["ticker"].map(configured_sectors),
        ["ticker", "sector"],
    ]
    if not mismatched.empty:
        raise ValueError(
            f"Security-master sectors disagree with configuration: {mismatched.to_dict('records')}"
        )
    return master


def _load_raw_frames(
    config: ProjectConfig, manifest_path: str | Path
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    manifest = load_manifest(manifest_path)
    if manifest.get("status") != "complete":
        raise ValueError("Cannot build a panel from an incomplete snapshot")
    if manifest.get("schema_version") != 2:
        raise ValueError(
            "The analysis-ready panel requires a schema-v2 ALFRED composite snapshot; "
            "the Day 1 latest-vintage FRED snapshot remains a documented prototype."
        )

    prices: list[pd.DataFrame] = []
    actions: list[pd.DataFrame] = []
    macro: list[pd.DataFrame] = []
    for entry in manifest["entries"]:
        raw_path = config.root / entry["raw_path"]
        source_snapshot_id = entry.get(
            "source_snapshot_id", manifest["snapshot_id"]
        )
        if entry["source"] == "yahoo_finance_chart":
            prices.append(
                parse_yahoo_prices(
                    raw_path, entry["dataset_id"], source_snapshot_id
                )
            )
            actions.append(
                parse_yahoo_actions(
                    raw_path, entry["dataset_id"], source_snapshot_id
                )
            )
        elif entry["source"] == "alfred_initial_release_json":
            macro.append(
                parse_alfred_initial_release(
                    raw_path, entry["dataset_id"], source_snapshot_id
                )
            )
    if not prices or not macro:
        raise ValueError("Snapshot must contain Yahoo prices and ALFRED initial releases")
    action_frame = (
        pd.concat(actions, ignore_index=True)
        if actions
        else pd.DataFrame(columns=["ticker", "date", "action_type"])
    )
    return (
        pd.concat(prices, ignore_index=True),
        action_frame,
        pd.concat(macro, ignore_index=True),
        manifest,
    )


def _aggregate_actions(actions: pd.DataFrame) -> pd.DataFrame:
    if actions.empty:
        return pd.DataFrame(
            columns=[
                "ticker",
                "date",
                "cash_dividend",
                "split_ratio",
                "dividend_event",
                "split_event",
            ]
        )
    frame = actions.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame["cash_dividend"] = pd.to_numeric(
        frame["cash_dividend"], errors="coerce"
    )
    frame["split_ratio"] = pd.to_numeric(frame["split_ratio"], errors="coerce")
    keys = ["ticker", "date"]
    cash = frame.groupby(keys, as_index=False)["cash_dividend"].sum(min_count=1)
    split = frame.groupby(keys, as_index=False)["split_ratio"].prod(min_count=1)
    combined = cash.merge(split, on=keys, how="outer", validate="one_to_one")
    combined["dividend_event"] = combined["cash_dividend"].notna()
    combined["split_event"] = combined["split_ratio"].notna()
    combined["cash_dividend"] = combined["cash_dividend"].fillna(0.0)
    combined["split_ratio"] = combined["split_ratio"].fillna(1.0)
    return combined


def _feature_prices(
    prices: pd.DataFrame,
    actions: pd.DataFrame,
    config: ProjectConfig,
    security_master: pd.DataFrame,
) -> pd.DataFrame:
    frame = prices.rename(
        columns={
            "open": "raw_open",
            "high": "raw_high",
            "low": "raw_low",
            "close": "raw_close",
            "adj_close": "adjusted_close",
        }
    ).copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame.merge(
        security_master,
        on="ticker",
        how="left",
        validate="many_to_one",
    )
    frame["universe_member"] = (frame["date"] >= frame["listing_date"]) & (
        frame["delisting_date"].isna() | (frame["date"] < frame["delisting_date"])
    )
    frame = frame.sort_values(["ticker", "date"]).reset_index(drop=True)

    raw_price_columns = ["raw_open", "raw_high", "raw_low", "raw_close"]
    frame["adjustment_factor"] = frame["adjusted_close"] / frame["raw_close"]
    frame["price_observation_valid"] = (
        frame[raw_price_columns + ["adjusted_close", "volume"]].notna().all(axis=1)
        & frame[raw_price_columns + ["adjusted_close"]].gt(0).all(axis=1)
        & frame["volume"].ge(0)
        & frame["adjustment_factor"].gt(0)
    )
    for source, target in (
        ("raw_open", "adjusted_open"),
        ("raw_high", "adjusted_high"),
        ("raw_low", "adjusted_low"),
    ):
        frame[target] = frame[source] * frame["adjustment_factor"]

    action_summary = _aggregate_actions(actions)
    frame = frame.merge(
        action_summary,
        on=["ticker", "date"],
        how="left",
        validate="one_to_one",
    )
    frame["cash_dividend"] = frame["cash_dividend"].fillna(0.0)
    frame["split_ratio"] = frame["split_ratio"].fillna(1.0)
    frame["dividend_event"] = frame["dividend_event"].fillna(False).astype(bool)
    frame["split_event"] = frame["split_event"].fillna(False).astype(bool)

    frame["history_observations"] = (
        frame.groupby("ticker", sort=False)["price_observation_valid"]
        .cumsum()
        .astype("Int16")
    )
    adjusted_group = frame.groupby("ticker", sort=False)["adjusted_close"]
    frame["return_1d"] = adjusted_group.pct_change(fill_method=None)
    frame["raw_close_return_1d"] = frame.groupby(
        "ticker", sort=False
    )["raw_close"].pct_change(fill_method=None)
    for window in MOMENTUM_WINDOWS:
        frame[f"momentum_{window}d"] = adjusted_group.pct_change(
            periods=window, fill_method=None
        )
    rolling_volatility = (
        frame.groupby("ticker", sort=False)["return_1d"]
        .rolling(21, min_periods=21)
        .std()
        .reset_index(level=0, drop=True)
    )
    frame["volatility_21d"] = rolling_volatility.mul(math.sqrt(252))
    frame["price_tail_review_flag"] = (
        frame["return_1d"].abs() > config.price_tail_threshold
    ).fillna(False)

    horizon = config.target_horizon
    next_open = frame.groupby("ticker", sort=False)["adjusted_open"].shift(-1)
    horizon_close = adjusted_group.shift(-horizon)
    frame["target_sector_return_21d_next_open"] = horizon_close / next_open - 1
    frame["target_sector_return_21d_close"] = horizon_close / frame["adjusted_close"] - 1

    benchmark_targets = (
        frame.loc[
            frame["ticker"] == config.benchmark,
            [
                "date",
                "target_sector_return_21d_next_open",
                "target_sector_return_21d_close",
            ],
        ]
        .rename(
            columns={
                "target_sector_return_21d_next_open": (
                    "target_benchmark_return_21d_next_open"
                ),
                "target_sector_return_21d_close": (
                    "target_benchmark_return_21d_close"
                ),
            }
        )
        .drop_duplicates("date")
    )
    frame = frame.merge(
        benchmark_targets, on="date", how="left", validate="many_to_one"
    )
    frame["target_relative_return_21d_next_open"] = (
        frame["target_sector_return_21d_next_open"]
        - frame["target_benchmark_return_21d_next_open"]
    )
    frame["target_relative_return_21d_close"] = (
        frame["target_sector_return_21d_close"]
        - frame["target_benchmark_return_21d_close"]
    )
    return frame


def _align_macro(
    macro: pd.DataFrame,
    trading_dates: pd.Series,
    max_staleness: dict[str, int],
) -> pd.DataFrame:
    calendar = pd.DatetimeIndex(
        pd.to_datetime(trading_dates).sort_values().unique(), name="date"
    )
    calendar_frame = pd.DataFrame({"date": calendar})
    calendar_positions = pd.Series(range(len(calendar)), index=calendar)
    aligned = calendar_frame.copy()

    for series_id, series_frame in macro.groupby("series_id", sort=True):
        if series_id not in max_staleness:
            raise ValueError(f"Missing maximum staleness for {series_id}")
        events = series_frame.loc[
            series_frame["value"].notna(),
            [
                "observation_date",
                "release_date",
                "release_before_observation",
                "value",
            ],
        ].copy()
        events["observation_date"] = pd.to_datetime(events["observation_date"])
        events["release_date"] = pd.to_datetime(events["release_date"])
        events["availability_basis_date"] = events[
            ["observation_date", "release_date"]
        ].max(axis=1)
        release_positions = calendar.searchsorted(
            events["availability_basis_date"].to_numpy(), side="right"
        )
        in_sample = release_positions < len(calendar)
        events = events.loc[in_sample].copy()
        events["available_date"] = calendar[release_positions[in_sample]]
        events = (
            events.sort_values(
                [
                    "available_date",
                    "availability_basis_date",
                    "observation_date",
                ]
            )
            .drop_duplicates("available_date", keep="last")
            .reset_index(drop=True)
        )
        merged = pd.merge_asof(
            calendar_frame,
            events,
            left_on="date",
            right_on="available_date",
            direction="backward",
            allow_exact_matches=True,
        )
        available_positions = merged["available_date"].map(calendar_positions)
        current_positions = merged["date"].map(calendar_positions)
        age = current_positions - available_positions
        has_value = merged["value"].notna()
        stale = has_value & age.gt(max_staleness[series_id])
        carried = has_value & merged["date"].gt(merged["available_date"])

        prefix = f"macro_{series_id}"
        aligned[f"macro_level_{series_id}_asof"] = merged["value"].mask(stale)
        aligned[f"{prefix}_observation_date"] = merged["observation_date"]
        aligned[f"{prefix}_release_date"] = merged["release_date"]
        aligned[f"{prefix}_availability_basis_date"] = merged[
            "availability_basis_date"
        ]
        aligned[f"{prefix}_available_date"] = merged["available_date"]
        aligned[f"{prefix}_release_before_observation"] = merged[
            "release_before_observation"
        ].fillna(False).astype(bool)
        aligned[f"{prefix}_age_trading_days"] = pd.array(age, dtype="Int16")
        aligned[f"{prefix}_carried_forward"] = carried.astype(bool)
        aligned[f"{prefix}_stale"] = stale.astype(bool)

    missing_series = set(max_staleness) - set(macro["series_id"].unique())
    if missing_series:
        raise ValueError(
            f"ALFRED snapshot is missing configured series: {sorted(missing_series)}"
        )
    return _add_macro_features(aligned)


def _add_macro_features(aligned: pd.DataFrame) -> pd.DataFrame:
    dgs2 = aligned.get("macro_level_DGS2_asof")
    dgs10 = aligned.get("macro_level_DGS10_asof")
    if dgs2 is not None and dgs10 is not None:
        aligned["macro_curve_10y2y_asof"] = dgs10 - dgs2

    for series_id in ("DGS2", "DGS10", "T10YIE", "NFCI", "DFF"):
        level = f"macro_level_{series_id}_asof"
        if level in aligned:
            aligned[f"macro_change_21d_{series_id}_asof"] = (
                aligned[level] - aligned[level].shift(21)
            )
    for series_id in ("DTWEXBGS", "DCOILWTICO"):
        level = f"macro_level_{series_id}_asof"
        if level in aligned:
            aligned[f"macro_return_21d_{series_id}_asof"] = (
                aligned[level] / aligned[level].shift(21) - 1
            )
    if "macro_curve_10y2y_asof" in aligned:
        aligned["regime_curve_inverted_asof"] = (
            aligned["macro_curve_10y2y_asof"] < 0
        ).astype("Int8")
    if "macro_level_NFCI_asof" in aligned:
        aligned["regime_tight_financial_conditions_asof"] = (
            aligned["macro_level_NFCI_asof"] > 0
        ).astype("Int8")
    return aligned


def _winsorize_and_rank(panel: pd.DataFrame, config: ProjectConfig) -> pd.DataFrame:
    frame = panel.copy()
    grouped = frame.groupby("date", sort=False)
    for column in CHARACTERISTIC_COLUMNS:
        lower = grouped[column].transform("quantile", q=config.winsor_lower)
        upper = grouped[column].transform("quantile", q=config.winsor_upper)
        winsorized = f"{column}_winsorized"
        frame[winsorized] = frame[column].clip(lower=lower, upper=upper)
        frame[f"{column}_rank"] = frame.groupby("date", sort=False)[
            winsorized
        ].rank(method="average", pct=True)
    return frame


def _quality_report(
    panel: pd.DataFrame,
    config: ProjectConfig,
    snapshot_id: str,
) -> dict[str, Any]:
    duplicate_count = int(panel.duplicated(["date", "instrument_id"]).sum())
    ohlc_failures = int(
        (
            (
                panel["raw_high"]
                < panel[["raw_open", "raw_close", "raw_low"]].max(axis=1)
            )
            | (
                panel["raw_low"]
                > panel[["raw_open", "raw_close", "raw_high"]].min(axis=1)
            )
        )
        .fillna(False)
        .sum()
    )
    available_columns = [
        column for column in panel if column.endswith("_available_date")
    ]
    future_macro_joins = sum(
        int((panel[column] > panel["date"]).fillna(False).sum())
        for column in available_columns
    )
    stale_columns = [column for column in panel if column.endswith("_stale")]
    any_stale = (
        panel[stale_columns].any(axis=1)
        if stale_columns
        else pd.Series(False, index=panel.index)
    )
    report = {
        "schema_version": 2,
        "snapshot_id": snapshot_id,
        "rows": int(len(panel)),
        "columns": int(len(panel.columns)),
        "first_date": panel["date"].min().date().isoformat(),
        "last_date": panel["date"].max().date().isoformat(),
        "tickers": sorted(panel["ticker"].unique().tolist()),
        "membership_count_min": int(
            panel.groupby("date")["instrument_id"].count().min()
        ),
        "membership_count_max": int(
            panel.groupby("date")["instrument_id"].count().max()
        ),
        "valid_price_count_min": int(
            panel.groupby("date")["price_observation_valid"].sum().min()
        ),
        "valid_price_count_max": int(
            panel.groupby("date")["price_observation_valid"].sum().max()
        ),
        "feature_ready_rows": int(panel["feature_ready"].sum()),
        "training_ready_rows": int(panel["training_ready"].sum()),
        "duplicate_instrument_dates": duplicate_count,
        "ohlc_logic_failures": ohlc_failures,
        "pre_listing_rows": int((~panel["universe_member"]).sum()),
        "future_macro_joins": int(future_macro_joins),
        "stale_feature_ready_rows": int((any_stale & panel["feature_ready"]).sum()),
        "invalid_price_feature_ready_rows": int(
            ((~panel["price_observation_valid"]) & panel["feature_ready"]).sum()
        ),
        "missing_price_rows": int((~panel["price_observation_valid"]).sum()),
        "price_tail_review_rows": int(panel["price_tail_review_flag"].sum()),
        "primary_target_missing_rows": int(
            panel["target_relative_return_21d_next_open"].isna().sum()
        ),
        "macro_point_in_time": True,
        "macro_vintage_policy": "initial_release_only",
        "minimum_history_observations": config.minimum_history,
        "winsor_quantiles": [config.winsor_lower, config.winsor_upper],
        "price_tail_threshold": config.price_tail_threshold,
    }
    hard_failures = {
        "duplicate_instrument_dates": duplicate_count,
        "ohlc_logic_failures": ohlc_failures,
        "pre_listing_rows": report["pre_listing_rows"],
        "future_macro_joins": report["future_macro_joins"],
        "stale_feature_ready_rows": report["stale_feature_ready_rows"],
        "invalid_price_feature_ready_rows": report[
            "invalid_price_feature_ready_rows"
        ],
    }
    if any(hard_failures.values()):
        raise ValueError(f"Panel quality checks failed: {hard_failures}")
    return report


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def build_alpha_panel(
    config: ProjectConfig,
    manifest_path: str | Path,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    prices, actions, macro, manifest = _load_raw_frames(config, manifest_path)
    security_master = _load_security_master(config)
    featured = _feature_prices(prices, actions, config, security_master)
    benchmark_dates = featured.loc[
        (featured["ticker"] == config.benchmark)
        & featured["universe_member"],
        "date",
    ]
    aligned_macro = _align_macro(
        macro,
        benchmark_dates,
        config.fred_max_staleness,
    )

    panel = featured.loc[
        featured["ticker"].isin(config.universe) & featured["universe_member"]
    ].copy()
    panel = panel.merge(aligned_macro, on="date", how="left", validate="many_to_one")
    panel = _winsorize_and_rank(panel, config)
    panel["cross_section_membership_count"] = (
        panel.groupby("date")["instrument_id"].transform("count").astype("Int8")
    )
    panel["cross_section_valid_price_count"] = (
        panel.groupby("date")["price_observation_valid"]
        .transform("sum")
        .astype("Int8")
    )
    required_macro = [
        f"macro_level_{series_id}_asof" for series_id in config.fred_series
    ]
    stale_columns = [
        f"macro_{series_id}_stale" for series_id in config.fred_series
    ]
    panel["feature_ready"] = (
        panel["universe_member"]
        & panel["price_observation_valid"]
        & panel["history_observations"].ge(config.minimum_history)
        & panel["momentum_126d"].notna()
        & panel["volatility_21d"].notna()
        & panel[required_macro].notna().all(axis=1)
        & ~panel[stale_columns].any(axis=1)
    )
    panel["training_ready"] = panel["feature_ready"] & panel[
        "target_relative_return_21d_next_open"
    ].notna()
    panel = panel.sort_values(["date", "ticker"]).reset_index(drop=True)

    report = _quality_report(panel, config, manifest["snapshot_id"])
    code_commit, worktree_clean = _git_state(config.root)
    output = (
        Path(output_path)
        if output_path
        else config.root
        / "data"
        / "processed"
        / (
            f"analysis_panel_{manifest['snapshot_id']}_"
            f"{code_commit[:12]}.parquet"
        )
    )
    if not output.is_absolute():
        output = config.root / output
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f"{output.name}.tmp")
    panel.to_parquet(
        temporary,
        index=False,
        engine="pyarrow",
        compression="zstd",
    )
    temporary.replace(output)

    schema_path = output.with_suffix(".schema.json")
    quality_path = output.with_suffix(".quality.json")
    macro_features = [
        column
        for column in panel
        if column.startswith("macro_level_")
        or column.startswith("macro_change_")
        or column.startswith("macro_return_")
        or column.startswith("regime_")
    ]
    candidate_features = [
        *(f"{column}_rank" for column in CHARACTERISTIC_COLUMNS),
        *macro_features,
    ]
    schema = {
        "schema_version": 2,
        "primary_key": ["date", "instrument_id"],
        "label_columns": list(LABEL_COLUMNS),
        "label_warning": (
            "All label columns contain future information and are forbidden model inputs."
        ),
        "candidate_model_feature_columns": candidate_features,
        "target_convention": (
            "Primary target enters at adjusted open on t+1 and exits at adjusted close "
            "on t+21, relative to SPY over the same interval."
        ),
        "macro_availability": (
            "ALFRED initial-release values become usable on the first SPY trading "
            "session strictly after their release date and expire at the configured "
            "maximum staleness."
        ),
        "columns": [
            {"name": name, "dtype": str(dtype)}
            for name, dtype in panel.dtypes.items()
        ],
    }
    report.update(
        {
            "output_path": _display_path(output, config.root),
            "schema_path": _display_path(schema_path, config.root),
            "code_commit": code_commit,
            "git_worktree_clean_at_build": worktree_clean,
        }
    )
    _write_json(schema_path, schema)
    _write_json(quality_path, report)

    manifest_path = Path(manifest_path)
    if not manifest_path.is_absolute():
        manifest_path = config.root / manifest_path
    derived_manifest_path = (
        config.root
        / "data"
        / "derived"
        / "manifests"
        / f"{manifest['snapshot_id']}_{code_commit[:12]}.json"
    )
    derived_manifest = {
        "schema_version": 1,
        "artifact_type": "analysis_ready_panel",
        "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "code_commit": code_commit,
        "git_worktree_clean_at_build": worktree_clean,
        "raw_manifest": {
            "path": _display_path(manifest_path, config.root),
            "sha256": _sha256_path(manifest_path),
            "snapshot_id": manifest["snapshot_id"],
            "parent_snapshot_id": manifest.get("parent_snapshot_id"),
        },
        "upstream_files": [
            {
                "source": entry["source"],
                "dataset_id": entry["dataset_id"],
                "raw_path": entry["raw_path"],
                "sha256": entry["sha256"],
                "source_snapshot_id": entry.get(
                    "source_snapshot_id", manifest["snapshot_id"]
                ),
            }
            for entry in manifest["entries"]
        ],
        "configuration": {
            "project_toml_sha256": _sha256_path(
                config.root / "config" / "project.toml"
            ),
            "security_master_sha256": _sha256_path(
                config.security_master_path
            ),
            "minimum_history_observations": config.minimum_history,
            "fred_max_staleness_trading_days": config.fred_max_staleness,
            "winsor_quantiles": [config.winsor_lower, config.winsor_upper],
            "price_tail_threshold": config.price_tail_threshold,
            "target_horizon_trading_days": config.target_horizon,
            "target_execution": "next_open_to_day_21_close",
        },
        "environment": {
            "python": sys.version.split()[0],
            "pandas": importlib.metadata.version("pandas"),
            "pyarrow": importlib.metadata.version("pyarrow"),
            "numpy": importlib.metadata.version("numpy"),
        },
        "output": {
            "path": _display_path(output, config.root),
            "sha256": _sha256_path(output),
            "schema_path": _display_path(schema_path, config.root),
            "schema_sha256": _sha256_path(schema_path),
            "quality_path": _display_path(quality_path, config.root),
            "quality_sha256": _sha256_path(quality_path),
        },
        "quality": report,
    }
    _write_json(derived_manifest_path, derived_manifest)
    report["derived_manifest_path"] = _display_path(
        derived_manifest_path, config.root
    )
    return report
