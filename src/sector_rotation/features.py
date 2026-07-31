from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from sector_rotation.panel import LABEL_COLUMNS

PRICE_FEATURE_CANDIDATES = (
    "momentum_21d_rank",
    "momentum_63d_rank",
    "momentum_126d_rank",
    "momentum_12_1_rank",
    "volatility_21d_rank",
)

MACRO_FEATURE_CANDIDATES = (
    "macro_curve_10y2y_asof",
    "macro_change_21d_DGS2_asof",
    "macro_change_21d_DGS10_asof",
    "macro_change_21d_T10YIE_asof",
    "macro_change_21d_NFCI_asof",
    "macro_change_21d_DFF_asof",
    "macro_return_21d_DTWEXBGS_asof",
    "macro_return_21d_DCOILWTICO_asof",
    "regime_curve_inverted_asof",
    "regime_tight_financial_conditions_asof",
)

FEATURE_DEFINITIONS: tuple[dict[str, str], ...] = (
    {
        "name": "momentum_21d_rank",
        "category": "internal",
        "risk_model_bucket": "fundamental/characteristic",
        "formula": "Cross-sectional percentile rank of adjusted close return over 21 sessions.",
        "timing": "Known at the close of t.",
        "rationale": "Captures short-horizon continuation or reversal.",
        "source": "Project construction; Day 3 feature table.",
    },
    {
        "name": "momentum_63d_rank",
        "category": "internal",
        "risk_model_bucket": "fundamental/characteristic",
        "formula": "Cross-sectional percentile rank of adjusted close return over 63 sessions.",
        "timing": "Known at the close of t.",
        "rationale": "Captures intermediate sector leadership.",
        "source": "Project construction; Day 3 feature table.",
    },
    {
        "name": "momentum_126d_rank",
        "category": "internal",
        "risk_model_bucket": "fundamental/characteristic",
        "formula": "Cross-sectional percentile rank of adjusted close return over 126 sessions.",
        "timing": "Known at the close of t.",
        "rationale": "Pre-registered six-month momentum benchmark.",
        "source": "Project charter.",
    },
    {
        "name": "momentum_12_1_rank",
        "category": "internal",
        "risk_model_bucket": "fundamental/characteristic",
        "formula": "Rank of adjusted close at t-21 divided by adjusted close at t-252, minus one.",
        "timing": "Uses observations no later than t-21.",
        "rationale": "Paper-derived intermediate-horizon momentum with the recent month skipped.",
        "source": (
            "Jegadeesh and Titman (1993), Returns to Buying Winners and "
            "Selling Losers."
        ),
    },
    {
        "name": "volatility_21d_rank",
        "category": "internal",
        "risk_model_bucket": "statistical",
        "formula": "Rank of annualized standard deviation of trailing 21 daily returns.",
        "timing": "Backward-looking through t.",
        "rationale": "Controls for short-horizon risk and unstable sector moves.",
        "source": "Project construction; Day 3 feature table.",
    },
    {
        "name": "macro_curve_10y2y_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "Point-in-time 10-year Treasury yield minus 2-year yield.",
        "timing": "ALFRED initial release, usable on the next SPY session.",
        "rationale": "Yield-curve regime proxy.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "macro_change_21d_DGS2_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "21-session change in the point-in-time 2-year Treasury yield.",
        "timing": "Causal as-of value through t.",
        "rationale": "Measures near-term monetary-policy repricing.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "macro_change_21d_DGS10_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "21-session change in the point-in-time 10-year Treasury yield.",
        "timing": "Causal as-of value through t.",
        "rationale": "Measures longer-duration rate repricing.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "macro_change_21d_T10YIE_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "21-session change in the 10-year breakeven inflation rate.",
        "timing": "Causal as-of value through t.",
        "rationale": "Captures inflation-expectation shocks.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "macro_change_21d_NFCI_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "21-session change in the Chicago Fed NFCI.",
        "timing": "Causal weekly release with maximum staleness.",
        "rationale": "Captures tightening or easing financial conditions.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "macro_change_21d_DFF_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "21-session change in the effective federal funds rate.",
        "timing": "Causal as-of value through t.",
        "rationale": "Captures realized policy-rate shifts.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "macro_return_21d_DTWEXBGS_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "21-session return of the broad trade-weighted US dollar index.",
        "timing": "Causal as-of value through t.",
        "rationale": "Dollar strength affects sector earnings and commodity sensitivity.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "macro_return_21d_DCOILWTICO_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "21-session return of point-in-time WTI crude oil.",
        "timing": "Causal as-of value through t.",
        "rationale": "Commodity shocks have heterogeneous sector effects.",
        "source": "Federal Reserve Economic Data / ALFRED.",
    },
    {
        "name": "regime_curve_inverted_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "Indicator that the point-in-time 10y-2y curve is negative.",
        "timing": "Causal as-of value through t.",
        "rationale": "Simple interpretable curve regime.",
        "source": "Project construction from ALFRED yields.",
    },
    {
        "name": "regime_tight_financial_conditions_asof",
        "category": "external",
        "risk_model_bucket": "macroeconomic",
        "formula": "Indicator that point-in-time NFCI is above zero.",
        "timing": "Causal as-of value through t.",
        "rationale": "Simple interpretable financial-stress regime.",
        "source": "Project construction from ALFRED NFCI.",
    },
)


@dataclass(frozen=True)
class FeatureScreen:
    price_features: tuple[str, ...]
    macro_features: tuple[str, ...]
    dropped: tuple[dict[str, Any], ...]


def prepare_research_panel(panel: pd.DataFrame) -> pd.DataFrame:
    required = {
        "date",
        "ticker",
        "adjusted_close",
        "adjusted_open",
        "price_observation_valid",
        "history_observations",
        "feature_ready",
        "target_relative_return_21d_next_open",
        "target_sector_return_21d_next_open",
        "target_benchmark_return_21d_next_open",
    }
    missing = required - set(panel)
    if missing:
        raise ValueError(f"Analysis panel is missing required columns: {sorted(missing)}")

    frame = panel.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame.sort_values(["ticker", "date"]).reset_index(drop=True)
    grouped_close = frame.groupby("ticker", sort=False)["adjusted_close"]
    frame["momentum_12_1"] = (
        grouped_close.shift(21) / grouped_close.shift(252) - 1
    )
    frame["momentum_12_1_rank"] = frame.groupby("date", sort=False)[
        "momentum_12_1"
    ].rank(method="average", pct=True)

    price_columns = [column for column in PRICE_FEATURE_CANDIDATES if column in frame]
    macro_columns = [column for column in MACRO_FEATURE_CANDIDATES if column in frame]
    if len(price_columns) != len(PRICE_FEATURE_CANDIDATES):
        missing_price = set(PRICE_FEATURE_CANDIDATES) - set(price_columns)
        raise ValueError(f"Missing price feature candidates: {sorted(missing_price)}")
    if len(macro_columns) != len(MACRO_FEATURE_CANDIDATES):
        missing_macro = set(MACRO_FEATURE_CANDIDATES) - set(macro_columns)
        raise ValueError(f"Missing macro feature candidates: {sorted(missing_macro)}")

    frame["price_training_ready"] = (
        frame["price_observation_valid"]
        & frame["history_observations"].ge(252)
        & frame[list(PRICE_FEATURE_CANDIDATES)].notna().all(axis=1)
        & frame["target_relative_return_21d_next_open"].notna()
    )
    frame["macro_training_ready"] = (
        frame["price_training_ready"]
        & frame["feature_ready"]
        & frame[list(MACRO_FEATURE_CANDIDATES)].notna().all(axis=1)
    )
    return frame.sort_values(["date", "ticker"]).reset_index(drop=True)


def _screen_columns(
    frame: pd.DataFrame,
    columns: tuple[str, ...],
    threshold: float,
    unique_by_date: bool,
) -> tuple[tuple[str, ...], list[dict[str, Any]]]:
    sample = frame.drop_duplicates("date") if unique_by_date else frame
    correlations = sample[list(columns)].corr(method="spearman")
    kept: list[str] = []
    dropped: list[dict[str, Any]] = []
    for column in columns:
        conflict = next(
            (
                existing
                for existing in kept
                if abs(float(correlations.loc[column, existing])) > threshold
            ),
            None,
        )
        if conflict is None:
            kept.append(column)
        else:
            dropped.append(
                {
                    "feature": column,
                    "reason": "correlation_threshold",
                    "paired_with": conflict,
                    "absolute_spearman": abs(
                        float(correlations.loc[column, conflict])
                    ),
                }
            )
    return tuple(kept), dropped


def screen_features(
    frame: pd.DataFrame,
    cutoff: pd.Timestamp,
    threshold: float,
) -> FeatureScreen:
    training = frame.loc[
        frame["macro_training_ready"] & frame["date"].lt(cutoff)
    ].copy()
    if training.empty:
        raise ValueError("No pre-holdout rows are available for feature screening")
    price, dropped_price = _screen_columns(
        training,
        PRICE_FEATURE_CANDIDATES,
        threshold,
        unique_by_date=False,
    )
    macro, dropped_macro = _screen_columns(
        training,
        MACRO_FEATURE_CANDIDATES,
        threshold,
        unique_by_date=True,
    )
    return FeatureScreen(
        price_features=price,
        macro_features=macro,
        dropped=tuple([*dropped_price, *dropped_macro]),
    )


def build_design_matrix(
    frame: pd.DataFrame,
    price_features: tuple[str, ...],
    macro_features: tuple[str, ...],
    universe: tuple[str, ...],
    include_macro: bool,
) -> pd.DataFrame:
    forbidden = set(LABEL_COLUMNS) & set(price_features + macro_features)
    if forbidden:
        raise ValueError(f"Label columns cannot enter the model: {sorted(forbidden)}")
    categories = pd.Categorical(frame["ticker"], categories=universe)
    dummies = pd.get_dummies(categories, prefix="sector", dtype=float)
    baseline = f"sector_{universe[0]}"
    sector_effects = dummies.drop(columns=[baseline])
    matrix = pd.concat(
        [
            frame.loc[:, list(price_features)].astype(float).reset_index(drop=True),
            sector_effects.reset_index(drop=True),
        ],
        axis=1,
    )
    if include_macro:
        macro_parts: dict[str, pd.Series | Any] = {}
        for feature in macro_features:
            values = frame[feature].astype(float).reset_index(drop=True)
            macro_parts[feature] = values
            for sector_column in sector_effects:
                macro_parts[f"{feature}__x__{sector_column}"] = (
                    values * sector_effects[sector_column].to_numpy()
                )
        matrix = pd.concat(
            [matrix, pd.DataFrame(macro_parts)],
            axis=1,
        )
    if matrix.isna().any().any():
        missing = matrix.columns[matrix.isna().any()].tolist()
        raise ValueError(f"Model matrix contains missing columns: {missing}")
    return matrix


def feature_manifest_frame(screen: FeatureScreen) -> pd.DataFrame:
    retained = set(screen.price_features + screen.macro_features)
    drop_lookup = {
        item["feature"]: item for item in screen.dropped
    }
    rows: list[dict[str, Any]] = []
    for definition in FEATURE_DEFINITIONS:
        name = definition["name"]
        dropped = drop_lookup.get(name)
        rows.append(
            {
                **definition,
                "retained": name in retained,
                "screen_reason": (
                    "retained"
                    if dropped is None
                    else (
                        f"dropped: |rho|={dropped['absolute_spearman']:.3f} "
                        f"with {dropped['paired_with']}"
                    )
                ),
            }
        )
    return pd.DataFrame(rows)


def write_feature_manifest(path: str | Path, screen: FeatureScreen) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    feature_manifest_frame(screen).to_csv(output, index=False)
