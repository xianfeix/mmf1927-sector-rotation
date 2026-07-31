from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from sector_rotation.config import BacktestConfig, ModelingConfig, ProjectConfig
from sector_rotation.diagnostics import run_residual_diagnostics
from sector_rotation.features import (
    MACRO_FEATURE_CANDIDATES,
    build_design_matrix,
    prepare_research_panel,
)
from sector_rotation.modeling import make_outer_folds
from sector_rotation.portfolio import simulate_model_portfolio


def _research_config() -> ProjectConfig:
    return ProjectConfig(
        root=Path("."),
        start_date=date(2019, 1, 1),
        end_date=date(2026, 12, 31),
        target_horizon=21,
        benchmark="SPY",
        canonical_timezone="UTC",
        universe={
            "XLB": "Materials",
            "XLE": "Energy",
            "XLK": "Technology",
            "XLU": "Utilities",
        },
        fred_series={"DGS10": "10-year yield"},
        fred_availability_lags={"DGS10": 1},
        modeling=ModelingConfig(),
        backtest=BacktestConfig(top_n=1),
    )


def _synthetic_panel(periods: int = 320) -> pd.DataFrame:
    dates = pd.bdate_range("2019-01-02", periods=periods)
    rows = []
    for ticker_index, ticker in enumerate(("XLB", "XLE", "XLK", "XLU")):
        growth = 1.0002 + ticker_index * 0.0001
        close = 100 * growth ** np.arange(periods)
        frame = pd.DataFrame(
            {
                "date": dates,
                "ticker": ticker,
                "adjusted_open": close,
                "adjusted_close": close,
                "price_observation_valid": True,
                "history_observations": np.arange(1, periods + 1),
                "feature_ready": True,
                "target_relative_return_21d_next_open": 0.001 * ticker_index,
                "target_sector_return_21d_next_open": 0.002 * ticker_index,
                "target_benchmark_return_21d_next_open": 0.001,
                "momentum_21d_rank": (ticker_index + 1) / 4,
                "momentum_63d_rank": (ticker_index + 1) / 4,
                "momentum_126d_rank": (ticker_index + 1) / 4,
                "volatility_21d_rank": (4 - ticker_index) / 4,
            }
        )
        for macro_index, column in enumerate(MACRO_FEATURE_CANDIDATES):
            frame[column] = (
                np.arange(periods, dtype=float) / periods + macro_index
            )
        rows.append(frame)
    return pd.concat(rows, ignore_index=True)


def test_paper_momentum_uses_t_minus_21_and_t_minus_252() -> None:
    frame = prepare_research_panel(_synthetic_panel())
    xlb = frame.loc[frame["ticker"] == "XLB"].reset_index(drop=True)
    row = xlb.iloc[260]
    expected = (
        xlb.loc[239, "adjusted_close"] / xlb.loc[8, "adjusted_close"] - 1
    )

    assert np.isclose(row["momentum_12_1"], expected)
    assert bool(row["price_training_ready"])


def test_macro_interactions_create_cross_sectional_design_columns() -> None:
    frame = prepare_research_panel(_synthetic_panel())
    sample = frame.loc[frame["date"] == frame["date"].max()]
    matrix = build_design_matrix(
        sample,
        ("momentum_126d_rank", "volatility_21d_rank"),
        ("macro_change_21d_DGS10_asof",),
        ("XLB", "XLE", "XLK", "XLU"),
        include_macro=True,
    )

    interaction = "macro_change_21d_DGS10_asof__x__sector_XLK"
    assert interaction in matrix
    assert matrix[interaction].nunique() == 2
    assert not any("target_" in column for column in matrix)


def test_outer_folds_are_date_grouped_and_purged() -> None:
    dates = pd.bdate_range("2019-02-12", "2026-06-25")
    frame = pd.DataFrame(
        {
            "date": np.repeat(dates, 4),
            "ticker": ["XLB", "XLE", "XLK", "XLU"] * len(dates),
            "macro_training_ready": True,
        }
    )
    folds = make_outer_folds(frame, _research_config())
    all_dates = pd.DatetimeIndex(sorted(frame["date"].unique()))

    for fold in folds:
        assert set(fold.train_dates).isdisjoint(fold.test_dates)
        first_test = int(all_dates.searchsorted(fold.test_dates[0]))
        last_train = int(all_dates.searchsorted(fold.train_dates[-1]))
        assert first_test - last_train > 21


def test_portfolio_is_neutral_and_costs_reduce_returns() -> None:
    panel = prepare_research_panel(_synthetic_panel(periods=100))
    dates = pd.DatetimeIndex(sorted(panel["date"].unique()))
    predictions = panel.loc[
        panel["date"].isin(dates[:70]),
        [
            "date",
            "ticker",
            "target_sector_return_21d_next_open",
            "target_benchmark_return_21d_next_open",
        ],
    ].copy()
    score = {"XLB": 1.0, "XLE": 0.5, "XLK": -0.5, "XLU": -1.0}
    predictions["prediction"] = predictions["ticker"].map(score)
    predictions["target"] = predictions["ticker"].map(score) * 0.01
    predictions["model"] = "test_model"
    predictions["fold"] = "test"
    predictions["is_holdout"] = False

    _, periods = simulate_model_portfolio(
        predictions,
        panel,
        "test_model",
        _research_config(),
    )

    assert np.allclose(periods["gross_exposure"], 1.0)
    assert np.allclose(periods["net_exposure"], 0.0)
    assert (
        periods["net_period_return_10bps"]
        <= periods["net_period_return_5bps"]
    ).all()
    assert (
        periods["net_period_return_5bps"]
        <= periods["net_period_return_2bps"]
    ).all()


def test_residual_diagnostics_use_non_overlapping_dates() -> None:
    dates = pd.bdate_range("2025-01-02", periods=50)
    rows = []
    for date_index, signal_date in enumerate(dates):
        for ticker_index, ticker in enumerate(("XLB", "XLE", "XLK", "XLU")):
            prediction = 0.001 * ticker_index + 0.00001 * date_index
            rows.append(
                {
                    "date": signal_date,
                    "ticker": ticker,
                    "target": prediction + 0.002 * np.sin(date_index),
                    "prediction": prediction,
                    "model": "elastic_macro",
                    "fold": "holdout_2025_2026",
                    "is_holdout": True,
                }
            )
    result = run_residual_diagnostics(pd.DataFrame(rows), "elastic_macro")
    sample = result.residuals.loc[result.residuals["diagnostic_sample"]]

    assert sample["date"].nunique() == 3
    assert len(sample) == 12
    assert result.interpretation["diagnostic_sample_dates"] == 3
