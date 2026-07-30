"""Day 3 feature construction.

This module turns the Day 2 analysis-ready panel into a documented feature matrix.
It is deliberately additive: the cleaning layer in :mod:`sector_rotation.panel` is
not modified, and every artifact written here is a new file.

Design rules enforced in this module:

* Only trailing information is used. A feature at date ``t`` may read observations
  up to and including ``t`` and never after it.
* Every rolling window sets ``min_periods`` equal to the window, so a partial or
  NaN-containing window yields NaN rather than a quietly thin estimate.
* Cross-sectional normalization is per date, over that date's panel cross-section,
  which is the same basis :mod:`sector_rotation.panel` uses for its own ``_rank``
  columns. Model eligibility is handled separately by the readiness flags.
* Label columns are carried through for downstream convenience but are recorded in
  the schema as forbidden model inputs, and no feature may share a label's name.

The benchmark (SPY) is not present in the analysis panel, because the panel filters
to the ranked universe. Market-relative features therefore rebuild the benchmark's
trailing series from the same immutable raw snapshot, reusing the panel's own price
adjustment logic so there is one adjustment code path rather than two.
"""

from __future__ import annotations

import importlib.metadata
import json
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sector_rotation.config import ProjectConfig
from sector_rotation.panel import (
    LABEL_COLUMNS,
    _display_path,
    _feature_prices,
    _git_state,
    _load_raw_frames,
    _load_security_master,
    _sha256_path,
    _write_json,
)

NORMALIZATIONS = frozenset({"none", "pct_rank", "zscore"})
CATEGORIES = frozenset({"internal", "external", "cross"})
RISK_MODELS = frozenset({"statistical", "fundamental", "macro"})
STATUSES = frozenset({"kept", "rejected"})
SOURCES = frozenset({"internal", "paper"})
BLOCK_ORDER = (
    "trend",
    "risk",
    "market_relative",
    "macro_beta",
    "statistical",
    "interaction",
)

PCA_WINDOW = 252
PCA_COMPONENTS = 3
PCA_REFIT_FREQUENCY = "M"  # monthly, keyed to the first observed date of each month

CONTEXT_COLUMNS = (
    "ticker",
    "date",
    "instrument_id",
    "sector",
    "universe_member",
    "price_observation_valid",
    "history_observations",
    "cross_section_membership_count",
    "cross_section_valid_price_count",
    "feature_ready",
    "training_ready",
)
PANEL_CHARACTERISTIC_COLUMNS = (
    "return_1d",
    "momentum_21d",
    "momentum_63d",
    "momentum_126d",
    "volatility_21d",
    "momentum_21d_rank",
    "momentum_63d_rank",
    "momentum_126d_rank",
    "volatility_21d_rank",
)
REGIME_COLUMNS = (
    "regime_tight_financial_conditions_asof",
    "regime_curve_inverted_asof",
)


@dataclass(frozen=True)
class FeatureSpec:
    """One row of the feature registry."""

    name: str
    block: str
    category: str
    risk_model: str
    construction: str
    rationale: str
    expected_sign: str
    min_periods: int
    winsorize: bool
    normalize: str
    status: str
    source: str
    rejected_reason: str | None = None
    source_paper: str | None = None
    source_url: str | None = None
    paper_section: str | None = None
    deviations: str | None = None
    interaction_inputs: tuple[str, ...] = ()

    @property
    def kept(self) -> bool:
        return self.status == "kept"

    @property
    def normalized_column(self) -> str | None:
        if self.normalize == "pct_rank":
            return f"{self.name}_rank"
        if self.normalize == "zscore":
            return f"{self.name}_zscore"
        return None


@dataclass(frozen=True)
class FeatureRegistry:
    """The parsed contents of ``config/features.toml``."""

    version: int
    target: str
    notes: str
    specs: tuple[FeatureSpec, ...]
    path: Path
    metadata: dict[str, Any] = field(default_factory=dict)

    def kept(self) -> tuple[FeatureSpec, ...]:
        return tuple(spec for spec in self.specs if spec.kept)

    def rejected(self) -> tuple[FeatureSpec, ...]:
        return tuple(spec for spec in self.specs if not spec.kept)

    def by_block(self, block: str) -> tuple[FeatureSpec, ...]:
        return tuple(spec for spec in self.kept() if spec.block == block)

    def model_feature_columns(self) -> tuple[str, ...]:
        columns = []
        for spec in self.kept():
            column = spec.normalized_column
            columns.append(column if column else spec.name)
        return tuple(columns)


def load_feature_registry(
    path: str | Path = "config/features.toml",
) -> FeatureRegistry:
    """Load and validate the feature registry."""
    registry_path = Path(path).resolve()
    with registry_path.open("rb") as stream:
        raw = tomllib.load(stream)

    header = raw.get("registry", {})
    specs: list[FeatureSpec] = []
    seen: set[str] = set()
    for entry in raw.get("feature", []):
        name = str(entry["name"])
        if name in seen:
            raise ValueError(f"Duplicate feature name in registry: {name}")
        if name in LABEL_COLUMNS:
            raise ValueError(f"Feature name collides with a label column: {name}")
        seen.add(name)

        block = str(entry["block"])
        if block not in BLOCK_ORDER:
            raise ValueError(f"{name}: unknown block {block!r}")
        category = str(entry["category"])
        if category not in CATEGORIES:
            raise ValueError(f"{name}: category must be one of {sorted(CATEGORIES)}")
        risk_model = str(entry["risk_model"])
        if risk_model not in RISK_MODELS:
            raise ValueError(f"{name}: risk_model must be one of {sorted(RISK_MODELS)}")
        normalize = str(entry["normalize"])
        if normalize not in NORMALIZATIONS:
            raise ValueError(f"{name}: normalize must be one of {sorted(NORMALIZATIONS)}")
        status = str(entry["status"])
        if status not in STATUSES:
            raise ValueError(f"{name}: status must be one of {sorted(STATUSES)}")
        source = str(entry["source"])
        if source not in SOURCES:
            raise ValueError(f"{name}: source must be one of {sorted(SOURCES)}")
        min_periods = int(entry["min_periods"])
        if min_periods <= 0:
            raise ValueError(f"{name}: min_periods must be positive")
        if status == "rejected" and not entry.get("rejected_reason"):
            raise ValueError(f"{name}: rejected features require a rejected_reason")
        if source == "paper" and not entry.get("source_paper"):
            raise ValueError(f"{name}: paper-derived features require source_paper")
        interaction_inputs = tuple(entry.get("interaction_inputs", ()))
        if block == "interaction" and len(interaction_inputs) != 2:
            raise ValueError(
                f"{name}: interaction features need exactly two interaction_inputs"
            )

        specs.append(
            FeatureSpec(
                name=name,
                block=block,
                category=category,
                risk_model=risk_model,
                construction=_clean_text(entry["construction"]),
                rationale=_clean_text(entry["rationale"]),
                expected_sign=str(entry["expected_sign"]),
                min_periods=min_periods,
                winsorize=bool(entry["winsorize"]),
                normalize=normalize,
                status=status,
                source=source,
                rejected_reason=_optional_text(entry.get("rejected_reason")),
                source_paper=_optional_text(entry.get("source_paper")),
                source_url=_optional_text(entry.get("source_url")),
                paper_section=_optional_text(entry.get("paper_section")),
                deviations=_optional_text(entry.get("deviations")),
                interaction_inputs=interaction_inputs,
            )
        )

    if not specs:
        raise ValueError("The feature registry contains no features")
    paper_features = [spec for spec in specs if spec.source == "paper" and spec.kept]
    if not paper_features:
        raise ValueError(
            "Day 3 requires at least one kept paper-derived feature in the registry"
        )

    return FeatureRegistry(
        version=int(header.get("version", 1)),
        target=str(header.get("target", "")),
        notes=_clean_text(header.get("notes", "")),
        specs=tuple(specs),
        path=registry_path,
        metadata=header,
    )


def _clean_text(value: str) -> str:
    return " ".join(str(value).split())


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = _clean_text(value)
    return text or None


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def find_analysis_panel(config: ProjectConfig, snapshot_id: str | None = None) -> Path:
    """Locate the most recent analysis panel, optionally for one snapshot."""
    directory = config.root / "data" / "processed"
    pattern = (
        f"analysis_panel_{snapshot_id}_*.parquet"
        if snapshot_id
        else "analysis_panel_*.parquet"
    )
    candidates = sorted(directory.glob(pattern))
    if not candidates:
        raise FileNotFoundError(
            f"No analysis panel matching {pattern!r} in {directory}. "
            "Run scripts/build_alpha_panel.py first."
        )
    return max(candidates, key=lambda path: path.stat().st_mtime)


def benchmark_trailing_frame(
    config: ProjectConfig, manifest_path: str | Path
) -> pd.DataFrame:
    """Build the benchmark's trailing price and return series from the raw snapshot.

    The analysis panel excludes the benchmark, and the only benchmark columns it
    retains are forward-looking label columns. Market-relative features need a
    trailing benchmark series, so it is rebuilt here through the panel's own
    adjustment logic. Only backward-looking columns are returned.
    """
    prices, actions, _, _ = _load_raw_frames(config, manifest_path)
    security_master = _load_security_master(config)
    featured = _feature_prices(prices, actions, config, security_master)
    benchmark = featured.loc[
        (featured["ticker"] == config.benchmark) & featured["universe_member"],
        ["date", "adjusted_close", "return_1d", "momentum_126d"],
    ].copy()
    benchmark = benchmark.rename(
        columns={
            "adjusted_close": "benchmark_adjusted_close",
            "return_1d": "benchmark_return_1d",
            "momentum_126d": "benchmark_momentum_126d",
        }
    )
    benchmark = (
        benchmark.dropna(subset=["date"])
        .drop_duplicates("date")
        .sort_values("date")
        .reset_index(drop=True)
    )
    return benchmark


# ---------------------------------------------------------------------------
# Rolling helpers
#
# All of these group by ticker and require a full window. They are written in
# terms of rolling moments so that beta and correlation need one pass each and no
# per-date regression fitting.
# ---------------------------------------------------------------------------


def _require_panel_sorted(frame: pd.DataFrame) -> None:
    order = frame[["ticker", "date"]]
    if not order.equals(order.sort_values(["ticker", "date"], kind="stable")):
        raise ValueError("Feature construction requires a ticker-then-date sorted frame")


def _rolled(frame: pd.DataFrame, values: pd.Series, window: int, how: str) -> pd.Series:
    grouped = values.groupby(frame["ticker"], sort=False).rolling(
        window, min_periods=window
    )
    result = getattr(grouped, how)()
    return result.reset_index(level=0, drop=True)


def _rolling_mean(frame: pd.DataFrame, values: pd.Series, window: int) -> pd.Series:
    return _rolled(frame, values, window, "mean")


def _rolling_std(frame: pd.DataFrame, values: pd.Series, window: int) -> pd.Series:
    return _rolled(frame, values, window, "std")


def _rolling_max(frame: pd.DataFrame, values: pd.Series, window: int) -> pd.Series:
    return _rolled(frame, values, window, "max")


def _rolling_beta(
    frame: pd.DataFrame, y: pd.Series, x: pd.Series, window: int
) -> pd.Series:
    mean_x = _rolling_mean(frame, x, window)
    mean_y = _rolling_mean(frame, y, window)
    mean_xy = _rolling_mean(frame, x * y, window)
    mean_xx = _rolling_mean(frame, x * x, window)
    covariance = mean_xy - mean_x * mean_y
    variance = mean_xx - mean_x * mean_x
    return covariance / variance.where(variance > 0)


def _rolling_correlation(
    frame: pd.DataFrame, a: pd.Series, b: pd.Series, window: int
) -> pd.Series:
    mean_a = _rolling_mean(frame, a, window)
    mean_b = _rolling_mean(frame, b, window)
    mean_ab = _rolling_mean(frame, a * b, window)
    mean_aa = _rolling_mean(frame, a * a, window)
    mean_bb = _rolling_mean(frame, b * b, window)
    covariance = mean_ab - mean_a * mean_b
    variance_a = mean_aa - mean_a * mean_a
    variance_b = mean_bb - mean_b * mean_b
    denominator = np.sqrt(variance_a.where(variance_a > 0) * variance_b.where(variance_b > 0))
    return covariance / denominator


def _shifted(frame: pd.DataFrame, column: str, periods: int) -> pd.Series:
    """Lag a column within each ticker. Positive periods only, by design."""
    if periods < 0:
        raise ValueError("Feature construction never shifts a column forward in time")
    return frame.groupby("ticker", sort=False)[column].shift(periods)


# ---------------------------------------------------------------------------
# Computation blocks
# ---------------------------------------------------------------------------


def _add_trend_features(frame: pd.DataFrame) -> pd.DataFrame:
    frame["momentum_252_21d"] = (
        _shifted(frame, "adjusted_close", 21) / _shifted(frame, "adjusted_close", 252) - 1
    )
    frame["momentum_acceleration_21_126d"] = frame["momentum_21d"] - frame["momentum_126d"]
    rolling_high = _rolling_max(frame, frame["adjusted_close"], 252)
    frame["distance_from_252d_high"] = frame["adjusted_close"] / rolling_high - 1
    return frame


def _add_risk_features(frame: pd.DataFrame) -> pd.DataFrame:
    frame["volatility_126d"] = _rolling_std(frame, frame["return_1d"], 126) * np.sqrt(252)
    frame["volatility_ratio_21_126d"] = frame["volatility_21d"] / frame[
        "volatility_126d"
    ].where(frame["volatility_126d"] > 0)
    downside = frame["return_1d"].clip(upper=0.0)
    frame["downside_volatility_63d"] = np.sqrt(
        _rolling_mean(frame, downside**2, 63)
    ) * np.sqrt(252)
    frame["vol_scaled_momentum_126d"] = frame["momentum_126d"] / frame[
        "volatility_126d"
    ].where(frame["volatility_126d"] > 0)
    return frame


def _add_market_relative_features(frame: pd.DataFrame) -> pd.DataFrame:
    sector_return = frame["return_1d"]
    market_return = frame["benchmark_return_1d"]
    frame["market_beta_252d"] = _rolling_beta(frame, sector_return, market_return, 252)

    variance_sector = _rolling_std(frame, sector_return, 252) ** 2
    market_beta = frame["market_beta_252d"]
    variance_market = _rolling_std(frame, market_return, 252) ** 2
    residual_variance = variance_sector - market_beta**2 * variance_market
    frame["idiosyncratic_volatility_252d"] = np.sqrt(
        residual_variance.where(residual_variance > 0)
    ) * np.sqrt(252)

    # Frazzini-Pedersen (2014) shrunk beta: volatility from 1-day log returns,
    # correlation from 3-day overlapping log returns, then shrink toward one.
    sector_log = np.log1p(sector_return)
    market_log = np.log1p(market_return)
    sector_log_3d = _rolling_mean(frame, sector_log, 3) * 3
    market_log_3d = _rolling_mean(frame, market_log, 3) * 3
    sigma_sector = _rolling_std(frame, sector_log, 252)
    sigma_market = _rolling_std(frame, market_log, 252)
    correlation = _rolling_correlation(frame, sector_log_3d, market_log_3d, 252)
    raw_beta = correlation * sigma_sector / sigma_market.where(sigma_market > 0)
    frame["bab_shrunk_beta"] = 0.6 * raw_beta + 0.4 * 1.0
    return frame


def _macro_daily_changes(panel: pd.DataFrame) -> pd.DataFrame:
    """Daily changes in the macro series, computed once on the date-level series.

    The macro columns hold one value per date, repeated across tickers, so the
    difference is taken on the deduplicated date series rather than per ticker.
    """
    differenced = {
        "macro_level_DGS10_asof": "macro_change_1d_DGS10",
        "macro_level_NFCI_asof": "macro_change_1d_NFCI",
    }
    returned = {
        "macro_level_DCOILWTICO_asof": "macro_return_1d_DCOILWTICO",
        "macro_level_DTWEXBGS_asof": "macro_return_1d_DTWEXBGS",
    }
    sources = {**differenced, **returned}
    missing = [column for column in sources if column not in panel.columns]
    if missing:
        raise ValueError(f"Analysis panel is missing macro level columns: {missing}")

    dated = (
        panel[["date", *sources]]
        .drop_duplicates("date")
        .sort_values("date")
        .reset_index(drop=True)
    )
    changes = pd.DataFrame({"date": dated["date"]})
    for level, target in differenced.items():
        changes[target] = dated[level].diff()
    for level, target in returned.items():
        changes[target] = dated[level].pct_change(fill_method=None)
    return changes


def _add_macro_beta_features(frame: pd.DataFrame) -> pd.DataFrame:
    pairs = (
        ("beta_dgs10_change_126d", "macro_change_1d_DGS10"),
        ("beta_nfci_change_126d", "macro_change_1d_NFCI"),
        ("beta_oil_return_126d", "macro_return_1d_DCOILWTICO"),
        ("beta_usd_return_126d", "macro_return_1d_DTWEXBGS"),
    )
    for feature_name, driver in pairs:
        frame[feature_name] = _rolling_beta(
            frame, frame["return_1d"], frame[driver], 126
        )
    return frame


def _pca_loadings(
    panel: pd.DataFrame,
    window: int = PCA_WINDOW,
    components: int = PCA_COMPONENTS,
    refit_frequency: str = PCA_REFIT_FREQUENCY,
) -> pd.DataFrame:
    """Rolling principal-component loadings on the sector return covariance.

    Refits happen on the first observed date of each period, using the trailing
    ``window`` observations that end on the *previous* date. Two consequences matter:

    * No future return enters a loading, and the loading in force at date ``t`` was
      computable at the close of ``t - 1``.
    * Whether a date triggers a refit depends only on the calendar month of the
      preceding date, never on how much data comes after it. Keying refits off the
      last observed date of a month would fail that test, because "is this the final
      trading day of the month" is not knowable without future data, and the feature
      would then change when the sample is extended.

    Eigenvector sign is arbitrary, so each vector is signed to sum positive, which
    keeps a loading comparable across refits.
    """
    wide = panel.pivot_table(index="date", columns="ticker", values="return_1d")
    wide = wide.sort_index()
    if wide.empty:
        return pd.DataFrame(columns=["date", "ticker"])

    periods = wide.index.to_period(refit_frequency)
    starts_period = np.empty(len(wide), dtype=bool)
    starts_period[0] = True
    starts_period[1:] = periods[1:] != periods[:-1]

    records: list[dict[str, Any]] = []
    for position in np.flatnonzero(starts_period):
        if position < window:
            continue
        refit_date = wide.index[position]
        history = wide.iloc[position - window : position]
        complete = [
            column
            for column in history.columns
            if int(history[column].notna().sum()) == window
        ]
        if len(complete) < components + 1:
            continue
        matrix = history[complete].to_numpy(dtype=float)
        covariance = np.cov(matrix, rowvar=False, ddof=1)
        eigenvalues, eigenvectors = np.linalg.eigh(covariance)
        order = np.argsort(eigenvalues)[::-1]
        for component in range(components):
            vector = eigenvectors[:, order[component]]
            if float(vector.sum()) < 0:
                vector = -vector
            for ticker, loading in zip(complete, vector, strict=True):
                records.append(
                    {
                        "date": refit_date,
                        "ticker": ticker,
                        "component": component + 1,
                        "loading": float(loading),
                    }
                )
    if not records:
        return pd.DataFrame(columns=["date", "ticker"])

    long = pd.DataFrame.from_records(records)
    frames = []
    for component, group in long.groupby("component"):
        pivot = group.pivot(index="date", columns="ticker", values="loading")
        pivot = pivot.reindex(wide.index).ffill()
        melted = pivot.stack().rename(f"pca_loading_pc{component}_{window}d")
        frames.append(melted)
    loadings = pd.concat(frames, axis=1).reset_index()
    return loadings.rename(columns={"level_1": "ticker"})


def _add_interaction_features(
    frame: pd.DataFrame, specs: tuple[FeatureSpec, ...]
) -> pd.DataFrame:
    for spec in specs:
        rank_column, dummy_column = spec.interaction_inputs
        missing = [
            column for column in (rank_column, dummy_column) if column not in frame
        ]
        if missing:
            raise ValueError(f"{spec.name}: missing interaction inputs {missing}")
        centered_rank = frame[rank_column].astype(float) - 0.5
        dummy = frame[dummy_column].astype("Float64").astype(float)
        frame[spec.name] = centered_rank * dummy
    return frame


# ---------------------------------------------------------------------------
# Feature-level cleaning and normalization
# ---------------------------------------------------------------------------


def _clean_and_normalize(
    frame: pd.DataFrame, specs: tuple[FeatureSpec, ...], config: ProjectConfig
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Apply per-feature construction-time cleaning, then per-date normalization.

    Winsorization is applied to the constructed feature itself, which is a separate
    step from the Day 2 panel-level treatment of its inputs. The number of values
    actually clipped is returned so the effect can be reported rather than assumed:
    on a cross-section of nine to eleven ETFs the 1st and 99th percentiles sit very
    close to the observed extremes, and rank normalization is invariant to any
    monotone clip in any case.
    """
    clipped: dict[str, int] = {}
    grouped = frame.groupby("date", sort=False)
    for spec in specs:
        if spec.name not in frame:
            raise ValueError(f"{spec.name}: feature was not constructed")
        source_column = spec.name
        if spec.winsorize:
            lower = grouped[spec.name].transform("quantile", q=config.winsor_lower)
            upper = grouped[spec.name].transform("quantile", q=config.winsor_upper)
            winsorized = f"{spec.name}_winsorized"
            frame[winsorized] = frame[spec.name].clip(lower=lower, upper=upper)
            clipped[spec.name] = int(
                ((frame[spec.name] < lower) | (frame[spec.name] > upper)).sum()
            )
            source_column = winsorized
        if spec.normalize == "pct_rank":
            frame[f"{spec.name}_rank"] = frame.groupby("date", sort=False)[
                source_column
            ].rank(method="average", pct=True)
        elif spec.normalize == "zscore":
            date_groups = frame.groupby("date", sort=False)[source_column]
            mean = date_groups.transform("mean")
            deviation = date_groups.transform("std")
            frame[f"{spec.name}_zscore"] = (frame[source_column] - mean) / deviation.where(
                deviation > 0
            )
    return frame, clipped


def _add_availability_flags(
    frame: pd.DataFrame, specs: tuple[FeatureSpec, ...]
) -> pd.DataFrame:
    for spec in specs:
        column = spec.normalized_column or spec.name
        frame[f"{spec.name}_available"] = frame[column].notna()
    return frame


PRICE_ONLY_BLOCKS = ("trend", "risk", "market_relative", "statistical")


def family_feature_columns(
    registry: FeatureRegistry, blocks: tuple[str, ...]
) -> list[str]:
    """Model-input columns belonging to the given blocks."""
    columns = []
    for spec in registry.kept():
        if spec.block in blocks:
            columns.append(spec.normalized_column or spec.name)
    return columns


def _family_bases(
    frame: pd.DataFrame, registry: FeatureRegistry, config: ProjectConfig
) -> dict[str, tuple[list[str], pd.Series | None]]:
    """Feature columns and eligibility base for each family, plus the price-only set."""
    price_base = price_base_ready(frame, config)
    families: dict[str, tuple[list[str], pd.Series | None]] = {}
    for block in dict.fromkeys(spec.block for spec in registry.kept()):
        columns = family_feature_columns(registry, (block,))
        base = price_base if block in PRICE_ONLY_BLOCKS else None
        families[block] = (columns, base)
    price_columns = family_feature_columns(registry, PRICE_ONLY_BLOCKS)
    if price_columns:
        families["price_only"] = (price_columns, price_base)
    return families


def _add_family_readiness_flags(
    frame: pd.DataFrame, registry: FeatureRegistry, config: ProjectConfig
) -> pd.DataFrame:
    """Readiness per feature family, not only for the full feature set.

    The macro-beta family is bounded by the shortest point-in-time macro history in
    the snapshot, so gating every model on the full feature set would silently shorten
    the sample for the price-only rungs of the model ladder as well. Each family gets
    its own flag, and families that read no macro input are gated on
    :func:`price_base_ready` rather than the panel's macro-inclusive flag.
    """
    for family, (columns, base) in _family_bases(frame, registry, config).items():
        frame[f"ready_{family}"] = feature_matrix_ready(frame, columns, base=base)
    return frame


def price_base_ready(frame: pd.DataFrame, config: ProjectConfig) -> pd.Series:
    """Panel eligibility with the macro-freshness requirement removed.

    The panel's own ``feature_ready`` flag requires every configured macro series to
    be present and non-stale. That is the right gate for a model that uses macro
    inputs, but it also caps a price-only model at the shortest point-in-time macro
    history in the snapshot. This reproduces the non-macro half of that gate from the
    panel's own columns, so a price-only rung can use its full available history.
    Nothing is recomputed here; every input is a column the panel already published.
    """
    history = frame["history_observations"].fillna(0) >= config.minimum_history
    return (
        frame["universe_member"].fillna(False).astype(bool)
        & frame["price_observation_valid"].fillna(False).astype(bool)
        & history.fillna(False).astype(bool)
        & frame["momentum_126d"].notna()
        & frame["volatility_21d"].notna()
    )


def feature_matrix_ready(
    frame: pd.DataFrame,
    feature_columns: list[str],
    base: pd.Series | None = None,
) -> pd.Series:
    """Rows eligible to be scored with the given feature columns.

    ``base`` defaults to the panel's ``feature_ready`` flag. Pass
    :func:`price_base_ready` for a feature set that does not read macro inputs.
    """
    ready = (
        frame["feature_ready"].fillna(False).astype(bool)
        if base is None
        else base.fillna(False).astype(bool)
    )
    for column in feature_columns:
        ready &= frame[column].notna()
    return ready


def training_ready_for(
    frame: pd.DataFrame,
    feature_columns: list[str],
    base: pd.Series | None = None,
) -> pd.Series:
    """Rows eligible to train on: scoreable, and with a realized primary label."""
    label = frame[LABEL_COLUMNS[2]].notna()
    return feature_matrix_ready(frame, feature_columns, base=base) & label


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _coverage_report(
    frame: pd.DataFrame,
    registry: FeatureRegistry,
    clipped: dict[str, int],
    config: ProjectConfig,
) -> dict[str, Any]:
    features: dict[str, Any] = {}
    ready = frame["feature_ready"].fillna(False).astype(bool)
    for spec in registry.kept():
        column = spec.normalized_column or spec.name
        present = frame[column].notna()
        dates = frame.loc[present, "date"]
        per_ticker = (
            frame.loc[present]
            .groupby("ticker")["date"]
            .agg(["min", "max", "count"])
            .to_dict("index")
        )
        features[spec.name] = {
            "normalized_column": column,
            "non_null_rows": int(present.sum()),
            "non_null_and_feature_ready_rows": int((present & ready).sum()),
            "first_date": None if dates.empty else dates.min().date().isoformat(),
            "last_date": None if dates.empty else dates.max().date().isoformat(),
            "winsorized_values_clipped": clipped.get(spec.name, 0),
            "min_periods": spec.min_periods,
            "per_ticker": {
                ticker: {
                    "first_date": value["min"].date().isoformat(),
                    "last_date": value["max"].date().isoformat(),
                    "rows": int(value["count"]),
                }
                for ticker, value in per_ticker.items()
            },
        }

    families: dict[str, Any] = {}
    for family, (columns, base) in _family_bases(frame, registry, config).items():
        if not columns:
            continue
        eligible = feature_matrix_ready(frame, columns, base=base)
        trainable = training_ready_for(frame, columns, base=base)
        dates = frame.loc[eligible, "date"]
        families[family] = {
            "feature_columns": columns,
            "eligibility_base": "feature_ready" if base is None else "price_base_ready",
            "eligible_rows": int(eligible.sum()),
            "trainable_rows": int(trainable.sum()),
            "first_date": None if dates.empty else dates.min().date().isoformat(),
            "last_date": None if dates.empty else dates.max().date().isoformat(),
        }

    model_columns = list(registry.model_feature_columns())
    all_ready = feature_matrix_ready(frame, model_columns)
    training = training_ready_for(frame, model_columns)
    ready_dates = frame.loc[all_ready, "date"]
    breadth = (
        frame.loc[all_ready].groupby("date")["ticker"].count()
        if bool(all_ready.any())
        else pd.Series(dtype="int64")
    )
    return {
        "rows": int(len(frame)),
        "columns": int(frame.shape[1]),
        "panel_feature_ready_rows": int(ready.sum()),
        "kept_features": len(registry.kept()),
        "rejected_features": len(registry.rejected()),
        "model_feature_columns": model_columns,
        "all_features_available_rows": int(all_ready.sum()),
        "all_features_trainable_rows": int(training.sum()),
        "all_features_first_date": (
            None if ready_dates.empty else ready_dates.min().date().isoformat()
        ),
        "all_features_last_date": (
            None if ready_dates.empty else ready_dates.max().date().isoformat()
        ),
        "median_cross_section_when_all_features_available": (
            None if breadth.empty else int(breadth.median())
        ),
        "min_cross_section_when_all_features_available": (
            None if breadth.empty else int(breadth.min())
        ),
        "families": families,
        "features": features,
    }


def render_feature_table(
    registry: FeatureRegistry, coverage: dict[str, Any] | None = None
) -> str:
    """Render docs/DAY3_FEATURES.md from the registry."""
    lines: list[str] = [
        "# Day 3 feature set",
        "",
        "This file is generated from `config/features.toml` by",
        "`src/sector_rotation/features.py`. Edit the registry, not this file.",
        "",
        f"- Registry version: {registry.version}",
        f"- Primary target: `{registry.target}`",
        f"- Kept features: {len(registry.kept())}",
        f"- Rejected candidates: {len(registry.rejected())}",
        "",
        registry.notes,
        "",
        "## Feature table",
        "",
        "| Feature | Category | Risk model | Construction | Rationale |",
        "| --- | --- | --- | --- | --- |",
    ]
    for block in BLOCK_ORDER:
        specs = registry.by_block(block)
        if not specs:
            continue
        for spec in specs:
            lines.append(
                f"| `{spec.name}` | {spec.category.title()} | {spec.risk_model.title()} "
                f"| {spec.construction} | {spec.rationale} |"
            )

    lines += ["", "## Risk-model coverage", ""]
    for bucket in sorted(RISK_MODELS):
        names = [spec.name for spec in registry.kept() if spec.risk_model == bucket]
        lines.append(f"- **{bucket.title()}** ({len(names)}): {', '.join(names)}")
    lines += ["", "## Internal versus external", ""]
    for category in sorted(CATEGORIES):
        names = [spec.name for spec in registry.kept() if spec.category == category]
        if names:
            lines.append(f"- **{category.title()}** ({len(names)}): {', '.join(names)}")

    papers = [spec for spec in registry.kept() if spec.source == "paper"]
    if papers:
        lines += ["", "## Paper-derived features", ""]
        for spec in papers:
            lines += [
                f"### `{spec.name}`",
                "",
                f"- **Source:** {spec.source_paper}",
            ]
            if spec.source_url:
                lines.append(f"- **Link:** {spec.source_url}")
            if spec.paper_section:
                lines.append(f"- **Reproduced from:** {spec.paper_section}")
            lines += [
                f"- **Construction as implemented:** {spec.construction}",
                f"- **Why it belongs here:** {spec.rationale}",
            ]
            if spec.deviations:
                lines.append(f"- **Deviations from the paper:** {spec.deviations}")
            lines.append("")

    lines += [
        "## Feature-search log",
        "",
        "Every candidate considered is listed here, not only the survivors. Searching",
        "many features and keeping the ones that work in sample is a multiple-testing",
        "problem, so the rejected rows and the reason for rejection are part of the",
        "record.",
        "",
        "| Candidate | Status | Reason |",
        "| --- | --- | --- |",
    ]
    for spec in registry.specs:
        reason = spec.rejected_reason if not spec.kept else "Kept."
        lines.append(f"| `{spec.name}` | {spec.status} | {reason} |")

    lines += [
        "",
        "## Cleaning and normalization policy",
        "",
        "| Feature | Winsorized | Normalization | Min periods | Expected sign |",
        "| --- | --- | --- | --- | --- |",
    ]
    for spec in registry.kept():
        lines.append(
            f"| `{spec.name}` | {'yes' if spec.winsorize else 'no'} | {spec.normalize} "
            f"| {spec.min_periods} | {spec.expected_sign} |"
        )

    if coverage:
        lines += [
            "",
            "## Coverage of the accepted build",
            "",
            f"- Rows: {coverage['rows']}",
            f"- Columns: {coverage['columns']}",
            f"- Rows with every kept feature available: {coverage['all_features_available_rows']}",
            f"- Rows also carrying a realized label: {coverage['all_features_trainable_rows']}",
            f"- First such date: {coverage['all_features_first_date']}",
            f"- Last such date: {coverage['all_features_last_date']}",
            "- Cross-section when every feature is available: median "
            f"{coverage['median_cross_section_when_all_features_available']}, "
            f"minimum {coverage['min_cross_section_when_all_features_available']}",
            "",
            "### Usable window by feature family",
            "",
            "Requiring the full feature set shortens the sample to the shortest-lived",
            "input. Each family therefore carries its own readiness flag so a model",
            "rung can use the longest window its own inputs support.",
            "",
            "| Family | Eligible rows | Trainable rows | First date | Last date |",
            "| --- | --- | --- | --- | --- |",
        ]
        for family, entry in coverage.get("families", {}).items():
            lines.append(
                f"| `ready_{family}` | {entry['eligible_rows']} | {entry['trainable_rows']} "
                f"| {entry['first_date']} | {entry['last_date']} |"
            )
        lines += [
            "",
            "| Feature | Non-null rows | First date | Values clipped by winsorization |",
            "| --- | --- | --- | --- |",
        ]
        for name, entry in coverage["features"].items():
            lines.append(
                f"| `{name}` | {entry['non_null_rows']} | {entry['first_date']} "
                f"| {entry['winsorized_values_clipped']} |"
            )

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build_feature_matrix(
    config: ProjectConfig,
    manifest_path: str | Path,
    panel_path: str | Path | None = None,
    registry_path: str | Path | None = None,
    output_path: str | Path | None = None,
    docs_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build, validate, and persist the Day 3 feature matrix."""
    registry = load_feature_registry(
        registry_path or config.root / "config" / "features.toml"
    )
    panel_file = Path(panel_path) if panel_path else find_analysis_panel(config)
    panel = pd.read_parquet(panel_file)

    duplicates = int(panel.duplicated(["date", "instrument_id"]).sum())
    if duplicates:
        raise ValueError(f"Analysis panel has {duplicates} duplicate primary-key rows")

    frame = panel.sort_values(["ticker", "date"], kind="stable").reset_index(drop=True)
    _require_panel_sorted(frame)

    benchmark = benchmark_trailing_frame(config, manifest_path)
    benchmark["date"] = benchmark["date"].astype(frame["date"].dtype)
    frame = frame.merge(benchmark, on="date", how="left", validate="many_to_one")

    macro_changes = _macro_daily_changes(frame)
    frame = frame.merge(macro_changes, on="date", how="left", validate="many_to_one")

    frame = frame.sort_values(["ticker", "date"], kind="stable").reset_index(drop=True)
    _require_panel_sorted(frame)

    frame = _add_trend_features(frame)
    frame = _add_risk_features(frame)
    frame = _add_market_relative_features(frame)
    frame = _add_macro_beta_features(frame)

    loadings = _pca_loadings(frame)
    if not loadings.empty:
        loadings["date"] = loadings["date"].astype(frame["date"].dtype)
        frame = frame.merge(loadings, on=["date", "ticker"], how="left", validate="one_to_one")
    else:
        for component in range(1, PCA_COMPONENTS + 1):
            frame[f"pca_loading_pc{component}_{PCA_WINDOW}d"] = np.nan

    base_specs = tuple(
        spec for spec in registry.kept() if spec.block != "interaction"
    )
    interaction_specs = registry.by_block("interaction")
    frame, clipped = _clean_and_normalize(frame, base_specs, config)
    frame = _add_interaction_features(frame, interaction_specs)
    frame, interaction_clipped = _clean_and_normalize(frame, interaction_specs, config)
    clipped.update(interaction_clipped)
    frame = _add_availability_flags(frame, registry.kept())

    forbidden = set(LABEL_COLUMNS) & {spec.name for spec in registry.specs}
    if forbidden:
        raise ValueError(f"Features collide with label columns: {sorted(forbidden)}")

    model_columns = list(registry.model_feature_columns())
    frame["model_ready_all_features"] = feature_matrix_ready(frame, model_columns)
    frame["training_ready_all_features"] = training_ready_for(frame, model_columns)
    frame = _add_family_readiness_flags(frame, registry, config)
    readiness_columns = [
        column for column in frame.columns if column.startswith("ready_")
    ]

    feature_columns: list[str] = []
    for spec in registry.kept():
        feature_columns.append(spec.name)
        if spec.winsorize:
            feature_columns.append(f"{spec.name}_winsorized")
        normalized = spec.normalized_column
        if normalized:
            feature_columns.append(normalized)
        feature_columns.append(f"{spec.name}_available")

    driver_columns = [
        "benchmark_adjusted_close",
        "benchmark_return_1d",
        "macro_change_1d_DGS10",
        "macro_change_1d_NFCI",
        "macro_return_1d_DCOILWTICO",
        "macro_return_1d_DTWEXBGS",
    ]
    output_columns = [
        *CONTEXT_COLUMNS,
        *PANEL_CHARACTERISTIC_COLUMNS,
        *REGIME_COLUMNS,
        *driver_columns,
        *feature_columns,
        "model_ready_all_features",
        "training_ready_all_features",
        *readiness_columns,
        *LABEL_COLUMNS,
    ]
    missing = [column for column in output_columns if column not in frame]
    if missing:
        raise ValueError(f"Feature matrix is missing expected columns: {missing}")
    matrix = frame[output_columns].sort_values(["date", "ticker"]).reset_index(drop=True)

    coverage = _coverage_report(matrix, registry, clipped, config)
    code_commit, worktree_clean = _git_state(config.root)
    snapshot_id = _snapshot_id_from_panel(panel_file)
    output = (
        Path(output_path)
        if output_path
        else config.root
        / "data"
        / "processed"
        / f"feature_matrix_{snapshot_id}_{code_commit[:12]}.parquet"
    )
    if not output.is_absolute():
        output = config.root / output
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f"{output.name}.tmp")
    matrix.to_parquet(temporary, index=False, engine="pyarrow", compression="zstd")
    temporary.replace(output)

    schema_path = output.with_suffix(".schema.json")
    coverage_path = output.with_suffix(".coverage.json")
    schema = {
        "schema_version": 1,
        "artifact_type": "feature_matrix",
        "primary_key": ["date", "instrument_id"],
        "registry_version": registry.version,
        "target": registry.target,
        "label_columns": list(LABEL_COLUMNS),
        "label_warning": (
            "Label columns are carried for downstream convenience and are forbidden "
            "model inputs."
        ),
        "model_feature_columns": model_columns,
        "normalization_basis": (
            "Per date, over that date's panel cross-section, matching the basis used "
            "by the Day 2 panel's own rank columns. Model eligibility is applied "
            "separately through feature_ready, model_ready_all_features, and "
            "training_ready_all_features."
        ),
        "causality": (
            "Every feature reads only observations up to and including its own date. "
            "All rolling windows require a full window."
        ),
        "features": [
            {
                "name": spec.name,
                "block": spec.block,
                "category": spec.category,
                "risk_model": spec.risk_model,
                "construction": spec.construction,
                "rationale": spec.rationale,
                "expected_sign": spec.expected_sign,
                "min_periods": spec.min_periods,
                "winsorize": spec.winsorize,
                "normalize": spec.normalize,
                "source": spec.source,
                "source_paper": spec.source_paper,
                "source_url": spec.source_url,
                "paper_section": spec.paper_section,
                "deviations": spec.deviations,
            }
            for spec in registry.kept()
        ],
        "rejected_features": [
            {"name": spec.name, "reason": spec.rejected_reason}
            for spec in registry.rejected()
        ],
        "columns": [
            {"name": name, "dtype": str(dtype)} for name, dtype in matrix.dtypes.items()
        ],
    }
    _write_json(schema_path, schema)
    _write_json(coverage_path, coverage)

    docs_file = (
        Path(docs_path) if docs_path else config.root / "docs" / "DAY3_FEATURES.md"
    )
    if not docs_file.is_absolute():
        docs_file = config.root / docs_file
    docs_file.parent.mkdir(parents=True, exist_ok=True)
    docs_file.write_text(
        render_feature_table(registry, coverage), encoding="utf-8", newline="\n"
    )

    manifest_file = Path(manifest_path)
    if not manifest_file.is_absolute():
        manifest_file = config.root / manifest_file
    derived_manifest_path = (
        config.root
        / "data"
        / "derived"
        / "manifests"
        / f"{snapshot_id}_{code_commit[:12]}_features.json"
    )
    derived_manifest = {
        "schema_version": 1,
        "artifact_type": "feature_matrix",
        "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "code_commit": code_commit,
        "git_worktree_clean_at_build": worktree_clean,
        "inputs": {
            "analysis_panel": {
                "path": _display_path(panel_file, config.root),
                "sha256": _sha256_path(panel_file),
            },
            "raw_manifest": {
                "path": _display_path(manifest_file, config.root),
                "sha256": _sha256_path(manifest_file),
                "snapshot_id": snapshot_id,
            },
            "feature_registry": {
                "path": _display_path(registry.path, config.root),
                "sha256": _sha256_path(registry.path),
                "version": registry.version,
            },
        },
        "configuration": {
            "winsor_quantiles": [config.winsor_lower, config.winsor_upper],
            "pca_window": PCA_WINDOW,
            "pca_components": PCA_COMPONENTS,
            "pca_refit_frequency": PCA_REFIT_FREQUENCY,
            "target": registry.target,
        },
        "environment": {
            "python": sys.version.split()[0],
            "pandas": importlib.metadata.version("pandas"),
            "numpy": importlib.metadata.version("numpy"),
            "pyarrow": importlib.metadata.version("pyarrow"),
        },
        "output": {
            "path": _display_path(output, config.root),
            "sha256": _sha256_path(output),
            "schema_path": _display_path(schema_path, config.root),
            "schema_sha256": _sha256_path(schema_path),
            "coverage_path": _display_path(coverage_path, config.root),
            "coverage_sha256": _sha256_path(coverage_path),
            "docs_path": _display_path(docs_file, config.root),
        },
        "coverage": coverage,
    }
    _write_json(derived_manifest_path, derived_manifest)

    report = dict(coverage)
    report.update(
        {
            "analysis_panel_path": _display_path(panel_file, config.root),
            "output_path": _display_path(output, config.root),
            "schema_path": _display_path(schema_path, config.root),
            "coverage_path": _display_path(coverage_path, config.root),
            "docs_path": _display_path(docs_file, config.root),
            "derived_manifest_path": _display_path(derived_manifest_path, config.root),
            "code_commit": code_commit,
            "git_worktree_clean_at_build": worktree_clean,
            "snapshot_id": snapshot_id,
        }
    )
    return report


def _snapshot_id_from_panel(panel_path: Path) -> str:
    parts = panel_path.stem.split("_")
    if len(parts) < 3:
        raise ValueError(f"Cannot read a snapshot id from {panel_path.name}")
    return parts[2]


def json_dumps(payload: dict[str, Any]) -> str:
    """Stable JSON rendering for command-line output."""
    return json.dumps(payload, indent=2, sort_keys=True, default=str)
