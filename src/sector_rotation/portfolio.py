from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sector_rotation.config import ProjectConfig
from sector_rotation.parsers import parse_yahoo_prices
from sector_rotation.validation import load_manifest


@dataclass(frozen=True)
class PortfolioResult:
    daily: pd.DataFrame
    periods: pd.DataFrame
    metrics: pd.DataFrame


def load_benchmark_returns(
    config: ProjectConfig,
    manifest_path: str | Path,
) -> pd.DataFrame:
    manifest = load_manifest(manifest_path)
    entry = next(
        (
            item
            for item in manifest.get("entries", [])
            if item.get("source") == "yahoo_finance_chart"
            and item.get("dataset_id") == config.benchmark
        ),
        None,
    )
    if entry is None:
        raise ValueError("Composite manifest does not contain benchmark prices")
    raw_path = config.root / entry["raw_path"]
    prices = parse_yahoo_prices(
        raw_path,
        config.benchmark,
        entry.get("source_snapshot_id", manifest["snapshot_id"]),
    )
    prices["date"] = pd.to_datetime(prices["date"])
    prices = prices.sort_values("date").reset_index(drop=True)
    prices["spy_return_1d"] = prices["adj_close"].pct_change(fill_method=None)
    return prices.loc[:, ["date", "spy_return_1d"]]


def full_history_momentum_predictions(frame: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "date",
        "ticker",
        "target_sector_return_21d_next_open",
        "target_benchmark_return_21d_next_open",
        "target_relative_return_21d_next_open",
        "momentum_126d_rank",
    ]
    result = frame.loc[frame["price_training_ready"], columns].copy()
    result = result.rename(
        columns={
            "target_relative_return_21d_next_open": "target",
            "momentum_126d_rank": "prediction",
        }
    )
    result["model"] = "momentum_126d_full_history"
    result["fold"] = "full_history"
    result["is_holdout"] = False
    return result.sort_values(["date", "ticker"]).reset_index(drop=True)


def _rebalance_dates(
    prediction_dates: pd.DatetimeIndex,
    trading_dates: pd.DatetimeIndex,
    horizon: int,
) -> tuple[pd.Timestamp, ...]:
    prediction_set = set(prediction_dates)
    trading_positions = {date: position for position, date in enumerate(trading_dates)}
    current = prediction_dates[0]
    schedule: list[pd.Timestamp] = []
    while current in trading_positions:
        position = trading_positions[current]
        if position + horizon >= len(trading_dates):
            break
        schedule.append(current)
        next_position = position + horizon
        next_date = next(
            (
                date
                for date in trading_dates[next_position:]
                if date in prediction_set
            ),
            None,
        )
        if next_date is None or next_date <= current:
            break
        current = next_date
    return tuple(schedule)


def _target_weights(
    signal: pd.DataFrame,
    top_n: int,
    gross_exposure: float,
) -> dict[str, float]:
    ranked = signal.sort_values(
        ["prediction", "ticker"], ascending=[False, True]
    )
    if len(ranked) < 2 * top_n:
        raise ValueError("Not enough instruments for the top/bottom portfolio")
    long_names = ranked.head(top_n)["ticker"].tolist()
    short_names = ranked.tail(top_n)["ticker"].tolist()
    leg_weight = gross_exposure / 2 / top_n
    return {
        **{ticker: leg_weight for ticker in long_names},
        **{ticker: -leg_weight for ticker in short_names},
    }


def _turnover(
    target: dict[str, float],
    previous: dict[str, float],
) -> float:
    names = set(target) | set(previous)
    return 0.5 * sum(
        abs(target.get(name, 0.0) - previous.get(name, 0.0))
        for name in names
    )


def simulate_model_portfolio(
    predictions: pd.DataFrame,
    panel: pd.DataFrame,
    model: str,
    config: ProjectConfig,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    model_predictions = predictions.loc[predictions["model"] == model].copy()
    if model_predictions.empty:
        raise ValueError(f"No predictions found for portfolio model {model}")
    model_predictions["date"] = pd.to_datetime(model_predictions["date"])
    panel_prices = panel.loc[
        :,
        ["date", "ticker", "adjusted_open", "adjusted_close"],
    ].copy()
    panel_prices["date"] = pd.to_datetime(panel_prices["date"])
    trading_dates = pd.DatetimeIndex(sorted(panel_prices["date"].unique()))
    prediction_dates = pd.DatetimeIndex(
        sorted(model_predictions["date"].unique())
    )
    schedule = _rebalance_dates(
        prediction_dates,
        trading_dates,
        config.backtest.rebalance_trading_days,
    )
    positions = {date: index for index, date in enumerate(trading_dates)}
    previous_weights: dict[str, float] = {}
    daily_rows: list[dict[str, Any]] = []
    period_rows: list[dict[str, Any]] = []

    for signal_date in schedule:
        signal = model_predictions.loc[
            model_predictions["date"] == signal_date
        ]
        weights = _target_weights(
            signal,
            config.backtest.top_n,
            config.backtest.gross_exposure,
        )
        turnover = _turnover(weights, previous_weights)
        signal_position = positions[signal_date]
        entry_date = trading_dates[signal_position + 1]
        exit_date = trading_dates[
            signal_position + config.backtest.rebalance_trading_days
        ]
        holding_dates = trading_dates[
            signal_position
            + 1 : signal_position
            + config.backtest.rebalance_trading_days
            + 1
        ]
        selected = tuple(weights)
        selected_prices = panel_prices.loc[
            panel_prices["ticker"].isin(selected)
            & panel_prices["date"].isin(holding_dates)
        ]
        open_prices = (
            selected_prices.loc[selected_prices["date"] == entry_date]
            .set_index("ticker")["adjusted_open"]
            .reindex(selected)
        )
        close_prices = (
            selected_prices.pivot(
                index="date", columns="ticker", values="adjusted_close"
            )
            .reindex(index=holding_dates, columns=selected)
        )
        if open_prices.isna().any() or close_prices.isna().any().any():
            continue

        previous_nav = 1.0
        period_daily: list[dict[str, Any]] = []
        for day_index, date in enumerate(holding_dates):
            factors = close_prices.loc[date] / open_prices
            nav = 1.0 + sum(
                weights[ticker] * (float(factors[ticker]) - 1.0)
                for ticker in selected
            )
            gross_return = nav / previous_nav - 1.0
            row: dict[str, Any] = {
                "date": date,
                "signal_date": signal_date,
                "entry_date": entry_date,
                "exit_date": exit_date,
                "model": model,
                "gross_return": gross_return,
                "turnover": turnover if day_index == 0 else 0.0,
            }
            for cost_bps in config.backtest.transaction_cost_sensitivity_bps:
                cost = turnover * cost_bps / 10_000 if day_index == 0 else 0.0
                row[f"net_return_{cost_bps}bps"] = gross_return - cost
            period_daily.append(row)
            previous_nav = nav
        daily_rows.extend(period_daily)

        end_factors = close_prices.loc[exit_date] / open_prices
        period_return = previous_nav - 1.0
        previous_weights = {
            ticker: (
                weights[ticker] * float(end_factors[ticker]) / previous_nav
            )
            for ticker in selected
        }
        benchmark_return = float(
            signal["target_benchmark_return_21d_next_open"].iloc[0]
        )
        period_rows.append(
            {
                "signal_date": signal_date,
                "entry_date": entry_date,
                "exit_date": exit_date,
                "model": model,
                "long_tickers": ",".join(
                    sorted(ticker for ticker, weight in weights.items() if weight > 0)
                ),
                "short_tickers": ",".join(
                    sorted(ticker for ticker, weight in weights.items() if weight < 0)
                ),
                "gross_exposure": sum(abs(weight) for weight in weights.values()),
                "net_exposure": sum(weights.values()),
                "turnover": turnover,
                "gross_period_return": period_return,
                "benchmark_period_return": benchmark_return,
                **{
                    f"net_period_return_{cost_bps}bps": (
                        period_return - turnover * cost_bps / 10_000
                    )
                    for cost_bps in config.backtest.transaction_cost_sensitivity_bps
                },
            }
        )
    return pd.DataFrame(daily_rows), pd.DataFrame(period_rows)


def _maximum_drawdown(returns: pd.Series) -> float:
    wealth = (1.0 + returns.fillna(0.0)).cumprod()
    drawdown = wealth / wealth.cummax() - 1.0
    return float(drawdown.min())


def _performance_metrics(
    daily: pd.DataFrame,
    periods: pd.DataFrame,
    return_column: str,
) -> dict[str, Any]:
    returns = daily[return_column].dropna()
    if returns.empty:
        return {}
    years = len(returns) / 252
    annualized_return = float((1.0 + returns).prod() ** (1 / years) - 1.0)
    annualized_volatility = float(returns.std(ddof=1) * np.sqrt(252))
    sharpe = (
        float(returns.mean() / returns.std(ddof=1) * np.sqrt(252))
        if returns.std(ddof=1) > 0
        else float("nan")
    )
    spy = daily["spy_return_1d"]
    valid_beta = returns.notna() & spy.notna()
    realized_beta = (
        float(
            np.cov(
                returns.loc[valid_beta],
                spy.loc[valid_beta],
                ddof=1,
            )[0, 1]
            / np.var(spy.loc[valid_beta], ddof=1)
        )
        if valid_beta.sum() > 2 and np.var(spy.loc[valid_beta], ddof=1) > 0
        else float("nan")
    )
    period_column = (
        "gross_period_return"
        if return_column == "gross_return"
        else return_column.replace("return", "period_return", 1)
    )
    if period_column in periods:
        period_returns = periods[period_column]
    else:
        period_returns = daily.groupby("signal_date")[return_column].apply(
            lambda values: (1.0 + values).prod() - 1.0
        )
    return {
        "n_days": int(len(returns)),
        "n_rebalances": int(len(periods)),
        "annualized_return": annualized_return,
        "annualized_volatility": annualized_volatility,
        "sharpe": sharpe,
        "maximum_drawdown": _maximum_drawdown(returns),
        "average_turnover": float(periods["turnover"].mean()),
        "total_turnover": float(periods["turnover"].sum()),
        "hit_rate": float((period_returns > 0).mean()),
        "mean_period_return": float(period_returns.mean()),
        "realized_spy_beta": realized_beta,
    }


def _add_hedged_returns(
    daily: pd.DataFrame,
    primary_cost_bps: int,
) -> pd.DataFrame:
    frame = daily.sort_values(["model", "date"]).copy()
    source = f"net_return_{primary_cost_bps}bps"
    frames: list[pd.DataFrame] = []
    for _, group in frame.groupby("model", sort=False):
        group = group.copy()
        rolling_covariance = (
            group[source]
            .rolling(126, min_periods=63)
            .cov(group["spy_return_1d"])
        )
        rolling_variance = (
            group["spy_return_1d"].rolling(126, min_periods=63).var()
        )
        group["lagged_spy_beta_126d"] = (
            rolling_covariance / rolling_variance
        ).shift(1)
        group["lagged_spy_beta_126d"] = group[
            "lagged_spy_beta_126d"
        ].clip(-2.0, 2.0)
        group[f"beta_hedged_return_{primary_cost_bps}bps"] = (
            group[source]
            - group["lagged_spy_beta_126d"].fillna(0.0)
            * group["spy_return_1d"].fillna(0.0)
        )
        frames.append(group)
    return pd.concat(frames, ignore_index=True)


def summarize_portfolios(
    daily: pd.DataFrame,
    periods: pd.DataFrame,
    config: ProjectConfig,
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    holdout_start = pd.Timestamp(config.modeling.holdout_start)
    for model, model_daily in daily.groupby("model", sort=True):
        model_periods = periods.loc[periods["model"] == model]
        if model.endswith("full_history"):
            segments = {"full_history": (model_daily, model_periods)}
        else:
            segments = {
                "development": (
                    model_daily.loc[model_daily["signal_date"] < holdout_start],
                    model_periods.loc[
                        model_periods["signal_date"] < holdout_start
                    ],
                ),
                "holdout": (
                    model_daily.loc[model_daily["signal_date"] >= holdout_start],
                    model_periods.loc[
                        model_periods["signal_date"] >= holdout_start
                    ],
                ),
                "all_oos": (model_daily, model_periods),
            }
        return_columns = ["gross_return"] + [
            f"net_return_{cost_bps}bps"
            for cost_bps in config.backtest.transaction_cost_sensitivity_bps
        ]
        hedged = (
            f"beta_hedged_return_"
            f"{config.backtest.primary_transaction_cost_bps}bps"
        )
        if hedged in model_daily:
            return_columns.append(hedged)
        for segment, (segment_daily, segment_periods) in segments.items():
            if segment_daily.empty or segment_periods.empty:
                continue
            for return_column in return_columns:
                metrics = _performance_metrics(
                    segment_daily,
                    segment_periods,
                    return_column,
                )
                if not metrics:
                    continue
                rows.append(
                    {
                        "model": model,
                        "segment": segment,
                        "return_series": return_column,
                        "cost_bps": (
                            0
                            if return_column == "gross_return"
                            else config.backtest.primary_transaction_cost_bps
                            if return_column.startswith("beta_hedged")
                            else int(return_column.split("_")[-1][:-3])
                        ),
                        "beta_hedged": return_column.startswith("beta_hedged"),
                        **metrics,
                    }
                )
    result = pd.DataFrame(rows)
    result["beta_hedge_triggered"] = (
        result["realized_spy_beta"].abs()
        > config.backtest.beta_hedge_threshold
    )
    return result


def run_portfolios(
    predictions: pd.DataFrame,
    full_history_predictions: pd.DataFrame,
    panel: pd.DataFrame,
    benchmark_returns: pd.DataFrame,
    config: ProjectConfig,
) -> PortfolioResult:
    all_predictions = pd.concat(
        [predictions, full_history_predictions], ignore_index=True
    )
    daily_frames: list[pd.DataFrame] = []
    period_frames: list[pd.DataFrame] = []
    for model in all_predictions["model"].unique():
        daily, periods = simulate_model_portfolio(
            all_predictions,
            panel,
            model,
            config,
        )
        daily_frames.append(daily)
        period_frames.append(periods)
    daily = pd.concat(daily_frames, ignore_index=True)
    periods = pd.concat(period_frames, ignore_index=True)
    daily = daily.merge(
        benchmark_returns,
        on="date",
        how="left",
        validate="many_to_one",
    )
    daily = _add_hedged_returns(
        daily, config.backtest.primary_transaction_cost_bps
    )
    metrics = summarize_portfolios(daily, periods, config)
    return PortfolioResult(
        daily=daily.sort_values(["model", "date"]).reset_index(drop=True),
        periods=periods.sort_values(
            ["model", "signal_date"]
        ).reset_index(drop=True),
        metrics=metrics.sort_values(
            ["model", "segment", "return_series"]
        ).reset_index(drop=True),
    )
