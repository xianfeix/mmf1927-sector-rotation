"""Factor-exposure baseline: rolling betas, a factor-momentum score, and a book.

Step 2 of the factor-exposure rung. Step 1 (:mod:`sector_rotation.ff_factors`)
sources and parses the Fama-French daily files; this module consumes them.

The idea
--------
Sector ETFs have no directly observable size, value, profitability, or
investment characteristics, so each ETF's *exposure* to the Fama-French factors
is estimated from its own past returns instead, and sectors are ranked by that
exposure weighted by a forecast of each factor's return.

This is a benchmark, not a model. Parameters are estimated -- rolling betas and
a trailing factor-momentum forecast -- but nothing is ever fitted to the
forward-return target. There is no training step, no hyperparameter, and no
coefficient chosen by looking at what the strategy would have earned.

Interpreting the betas
----------------------
HML and CMA are strongly correlated in the Fama-French construction: CMA is
largely spanned by HML, so the two individual betas are unstable and can flip
sign between adjacent windows while their combined contribution stays steady.
No single beta from this module should be read in isolation, and the per-factor
dispersion diagnostic below exists precisely so that instability is visible
rather than assumed away.

Handling of invalid prices
--------------------------
``price_observation_valid`` gates **both** stages, explicitly rather than as a
side effect:

* Regression window -- a window is only fitted when all 252 of its sessions have
  a valid price observation and a finite excess return and factor row. An
  invalid session invalidates every window containing it, rather than being
  skipped or imputed, because dropping a row would silently change the window
  length and imputing one would fabricate a return.
* Ranking -- a fund whose price is invalid at the signal date is not selectable,
  even if it carries a beta from an earlier window.

Market exposure
---------------
Mkt-RF is included as a regressor because omitting it biases every other beta,
but it is deliberately excluded from the score so the book is not a market bet.
Dollar-neutral is still not beta-neutral, so realized beta against SPY is
measured and reported. It is not hedged: hedging would introduce exactly the
fitted parameter this rung exists to avoid.
"""

from __future__ import annotations

import importlib.metadata
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sector_rotation.config import ProjectConfig
from sector_rotation.panel import (
    LABEL_COLUMNS,
    _display_path,
    _git_state,
    _sha256_path,
    _write_json,
)

BETA_WINDOW = 252
FORECAST_WINDOW = 252
DEFAULT_LEG_SIZE = 3
TRADING_DAYS_PER_YEAR = 252

REGRESSORS = ("mkt_rf", "smb", "hml", "rmw", "cma")
SCORED_FACTORS = ("smb", "hml", "rmw", "cma")
BETA_COLUMNS = tuple(f"ff_beta_{name.split('_')[0]}_{BETA_WINDOW}d" for name in REGRESSORS)
SCORE_COLUMN = "ff_score"
RETURN_COLUMN = "ff_baseline_return"

REQUIRED_PANEL_COLUMNS = (
    "date",
    "instrument_id",
    "ticker",
    "adjusted_close",
    "adjusted_open",
    "return_1d",
    "universe_member",
    "price_observation_valid",
)
REQUIRED_FACTOR_COLUMNS = ("date", "rf", *REGRESSORS)


@dataclass(frozen=True)
class FfBaselineResult:
    """The three output tables plus the diagnostics report."""

    returns: pd.DataFrame
    weights: pd.DataFrame
    scores: pd.DataFrame
    diagnostics: dict[str, Any]


def _require_columns(frame: pd.DataFrame, required: tuple[str, ...], label: str) -> None:
    missing = [column for column in required if column not in frame]
    if missing:
        raise ValueError(f"{label} is missing required columns: {missing}")
    forbidden = [column for column in required if column in LABEL_COLUMNS]
    if forbidden:
        raise ValueError(f"{label}: refusing to read label columns {forbidden}")


# ---------------------------------------------------------------------------
# Step A: rolling betas
# ---------------------------------------------------------------------------


def _rolling_ols(
    design: np.ndarray, target: np.ndarray, usable: np.ndarray, window: int
) -> np.ndarray:
    """Batched rolling OLS returning one coefficient vector per window end.

    Every window is solved from its own cross-moments, formed directly from the
    window's rows. No cumulative sums are used anywhere: a running-sum
    formulation drifts as it accumulates, and the drift is invisible because the
    result still looks like a plausible beta. A test asserts agreement with
    ``numpy.linalg.lstsq`` on sampled windows late in the series, which is where
    any such drift would have grown largest.
    """
    rows, columns = design.shape
    coefficients = np.full((rows, columns), np.nan)
    if rows < window:
        return coefficients

    windows_x = np.lib.stride_tricks.sliding_window_view(design, window, axis=0)
    windows_y = np.lib.stride_tricks.sliding_window_view(target, window)
    # sliding_window_view puts the window on the last axis; move it to the middle
    # so each entry is a (window, columns) design block.
    windows_x = np.moveaxis(windows_x, -1, 1)

    # Integer counts, so this comparison is exact.
    complete = (
        np.lib.stride_tricks.sliding_window_view(usable.astype(np.int64), window).sum(axis=-1)
        == window
    )
    if not complete.any():
        return coefficients

    selected_x = windows_x[complete]
    selected_y = windows_y[complete]
    moment = np.einsum("nwj,nwk->njk", selected_x, selected_x)
    cross = np.einsum("nwj,nw->nj", selected_x, selected_y)

    solved = np.full((selected_x.shape[0], columns), np.nan)
    for index in range(selected_x.shape[0]):
        try:
            solved[index] = np.linalg.solve(moment[index], cross[index])
        except np.linalg.LinAlgError:
            solved[index] = np.linalg.lstsq(selected_x[index], selected_y[index], rcond=None)[0]

    ends = np.arange(window - 1, rows)[complete]
    coefficients[ends] = solved
    return coefficients


def rolling_factor_betas(
    frame: pd.DataFrame, window: int = BETA_WINDOW
) -> pd.DataFrame:
    """Rolling OLS of each ETF's excess return on the five factors.

    The regression is ``(r_etf - RF) ~ Mkt-RF + SMB + HML + RMW + CMA`` with an
    intercept. RF is subtracted from the ETF return, never from the factors,
    which are already excess by construction.
    """
    ordered = frame.sort_values(["ticker", "date"], kind="stable").reset_index(drop=True)
    ordered["excess_return"] = ordered["return_1d"] - ordered["rf"]

    pieces = []
    for ticker, group in ordered.groupby("ticker", sort=False):
        factors = group[list(REGRESSORS)].to_numpy(dtype=float)
        design = np.column_stack([np.ones(len(group)), factors])
        target = group["excess_return"].to_numpy(dtype=float)
        usable = (
            np.isfinite(target)
            & np.isfinite(design).all(axis=1)
            & group["price_observation_valid"].fillna(False).to_numpy(dtype=bool)
        )
        coefficients = _rolling_ols(design, target, usable, window)
        betas = pd.DataFrame(
            coefficients[:, 1:], columns=list(BETA_COLUMNS), index=group.index
        )
        betas["date"] = group["date"].to_numpy()
        betas["ticker"] = ticker
        betas["instrument_id"] = group["instrument_id"].to_numpy()
        pieces.append(betas)

    result = pd.concat(pieces, ignore_index=True)
    return result.sort_values(["date", "ticker"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Step B: factor forecast and score
# ---------------------------------------------------------------------------


def factor_forecasts(
    factors: pd.DataFrame, window: int = FORECAST_WINDOW
) -> pd.DataFrame:
    """Trailing cumulative return per factor: factor momentum.

    Following Ehsani and Linnainmaa (2022), each factor is forecast by its own
    trailing performance. The forecast is ``prod(1 + r) - 1`` over the window,
    computed directly rather than from a running product, and is one number per
    factor per date, identical across ETFs.
    """
    ordered = factors.sort_values("date").reset_index(drop=True)
    forecasts = pd.DataFrame({"date": ordered["date"]})
    for factor in SCORED_FACTORS:
        forecasts[f"forecast_{factor}"] = (
            ordered[factor]
            .rolling(window, min_periods=window)
            .apply(lambda values: np.prod(1.0 + values) - 1.0, raw=True)
        )
    return forecasts


def compute_scores(betas: pd.DataFrame, forecasts: pd.DataFrame) -> pd.DataFrame:
    """Score each ETF as the raw sum of beta times factor forecast.

    ``score(i, t) = sum_f beta(i, f, t) * forecast(f, t)`` over SMB, HML, RMW and
    CMA. Mkt-RF is estimated but not scored, so the book is not a market bet.

    The sum is deliberately raw: the betas are not standardised and the forecasts
    are not normalised, so a factor with a larger trailing move or a wider spread
    of exposures contributes more. That is a modelling choice, not an oversight.
    Standardising each term would impose an equal-risk-budget view that this rung
    has no basis for, and would add a scaling decision to a benchmark whose value
    is having none. The consequence -- one factor potentially dominating the
    ranking -- is measured per rebalance by :func:`score_dispersion_shares`
    rather than assumed away.
    """
    merged = betas.merge(forecasts, on="date", how="left", validate="many_to_one")
    score = np.zeros(len(merged))
    contributions = {}
    for factor in SCORED_FACTORS:
        beta_column = f"ff_beta_{factor}_{BETA_WINDOW}d"
        term = merged[beta_column] * merged[f"forecast_{factor}"]
        contributions[f"contribution_{factor}"] = term
        score = score + term.to_numpy(dtype=float)
    merged[SCORE_COLUMN] = score
    for name, values in contributions.items():
        merged[name] = values
    return merged


def _defer_scores(scored: pd.DataFrame, dates: pd.Series, lag: int) -> pd.DataFrame:
    """Re-date each finished score forward by ``lag`` sessions.

    A score carrying date ``t`` was computed from factor data through ``t``; after
    this it carries date ``t + lag``, so the ranking applied at a session uses
    only what a publication lag of ``lag`` sessions would have made available.
    Betas and forecasts travel with it, because they are what the score is made
    of. Rows whose new date would fall past the end of the calendar are dropped:
    there is no session left to trade them on.
    """
    calendar = pd.DatetimeIndex(sorted(pd.Series(dates).unique()))
    moved = calendar[lag:]
    remap = dict(zip(calendar[: len(moved)], moved, strict=True))
    deferred = scored.copy()
    deferred["date"] = deferred["date"].map(remap)
    return deferred.dropna(subset=["date"]).reset_index(drop=True)


def score_dispersion_shares(cross_section: pd.DataFrame) -> dict[str, float]:
    """Each factor's share of the cross-sectional dispersion of the score.

    The score is a sum of per-factor terms, so its cross-sectional variance
    decomposes exactly as ``Var(score) = sum_f Cov(term_f, score)``. Dividing
    through gives shares that sum to one and that account for correlation between
    the terms, which a simple ratio of standard deviations would not. A share can
    be negative when a term moves against the total, which is itself informative:
    it means that factor is partly cancelling the others.
    """
    score = cross_section[SCORE_COLUMN]
    total = float(score.var(ddof=1))
    if not np.isfinite(total) or total <= 0:
        return {factor: float("nan") for factor in SCORED_FACTORS}
    shares = {}
    for factor in SCORED_FACTORS:
        term = cross_section[f"contribution_{factor}"]
        shares[factor] = float(term.cov(score) / total)
    return shares


# ---------------------------------------------------------------------------
# Step C: portfolio
# ---------------------------------------------------------------------------


def rebalance_dates(dates: pd.Series, frequency: str = "Q") -> pd.DatetimeIndex:
    """Last observed session of each complete calendar period.

    A period whose calendar end falls after the last observed session is
    incomplete, so its final observed session is the end of the data rather than
    a period end; rebalancing there would invent a rebalance a live strategy
    never made.
    """
    ordered = pd.Series(pd.to_datetime(pd.Series(dates).unique())).sort_values()
    last_session = ordered.iloc[-1]
    periods = ordered.dt.to_period(frequency)
    candidates = ordered.groupby(periods).max()
    return pd.DatetimeIndex(
        [
            session
            for period, session in candidates.items()
            if period.end_time.normalize() <= last_session
        ]
    )


def _wide(
    frame: pd.DataFrame, column: str, tickers: list[str], sessions: pd.DatetimeIndex
) -> pd.DataFrame:
    """Pivot to date-by-ticker on the full session calendar.

    The reindex matters: ``pivot_table`` drops a date whose values are missing for
    every ticker, which happens on the first session because no instrument has a
    one-day return yet. Without it the price and return frames would sit on
    calendars of different lengths and the positional loop below would read
    misaligned rows.
    """
    pivot = frame.pivot_table(index="date", columns="ticker", values=column)
    return pivot.reindex(index=sessions, columns=tickers)


def build_ff_baseline(
    panel: pd.DataFrame,
    factors: pd.DataFrame,
    leg_size: int = DEFAULT_LEG_SIZE,
    beta_window: int = BETA_WINDOW,
    forecast_window: int = FORECAST_WINDOW,
    frequency: str = "Q",
    benchmark: pd.DataFrame | None = None,
    forecasts: pd.DataFrame | None = None,
    signal_lag: int = 0,
) -> FfBaselineResult:
    """Run the whole rung: betas, score, book, diagnostics.

    ``forecasts`` overrides the factor-momentum forecast with a supplied frame of
    ``date`` and ``forecast_<factor>`` columns. It defaults to ``None``, which
    computes the forecast as specified; the parameter exists so diagnostic
    variants -- a constant forecast, for instance -- can reuse identical betas,
    schedule, and book rather than approximating them.

    ``signal_lag`` defers the *score* by that many sessions: the ranking used at
    session ``t`` is the one computed from factor data through ``t - lag``. It
    models the Kenneth French publication lag, and it deliberately shifts the
    finished score rather than the factor frame. Shifting the frame would leave
    :func:`rolling_factor_betas` regressing ``r_etf(t)`` on ``factors(t - lag)``,
    which is not a delayed beta but a different and wrong regression:
    contemporaneous alignment inside the window is what makes a beta a beta.
    Defaults to ``0``, which is an exact no-op.
    """
    _require_columns(panel, REQUIRED_PANEL_COLUMNS, "Panel")
    _require_columns(factors, REQUIRED_FACTOR_COLUMNS, "Factor frame")
    if leg_size < 1:
        raise ValueError("leg_size must be at least 1")
    if signal_lag < 0:
        raise ValueError("signal_lag must not be negative")

    factor_frame = factors.copy()
    factor_frame["date"] = pd.to_datetime(factor_frame["date"])
    panel_frame = panel.copy()
    panel_frame["date"] = pd.to_datetime(panel_frame["date"])

    factor_last = factor_frame["date"].max()
    dropped = panel_frame.loc[panel_frame["date"] > factor_last, "date"]
    truncated_sessions = int(dropped.nunique())
    panel_frame = panel_frame[panel_frame["date"] <= factor_last]

    joined = panel_frame.merge(
        factor_frame[list(REQUIRED_FACTOR_COLUMNS)],
        on="date",
        how="inner",
        validate="many_to_one",
    )
    if joined.empty:
        raise ValueError("Panel and factor calendars do not overlap")

    betas = rolling_factor_betas(joined, window=beta_window)
    if forecasts is None:
        forecasts = factor_forecasts(factor_frame, window=forecast_window)
    else:
        forecasts = forecasts.copy()
        forecasts["date"] = pd.to_datetime(forecasts["date"])
    scored = compute_scores(betas, forecasts)
    if signal_lag:
        scored = _defer_scores(scored, joined["date"], signal_lag)

    eligibility = joined[
        ["date", "ticker", "universe_member", "price_observation_valid"]
    ].copy()
    scored = scored.merge(eligibility, on=["date", "ticker"], how="left", validate="one_to_one")
    scored["selectable"] = (
        scored["universe_member"].fillna(False).astype(bool)
        & scored["price_observation_valid"].fillna(False).astype(bool)
        & scored[SCORE_COLUMN].notna()
    )

    tickers = sorted(joined["ticker"].unique())
    sessions = pd.DatetimeIndex(sorted(joined["date"].unique()))
    score_wide = _wide(scored, SCORE_COLUMN, tickers, sessions)
    selectable_wide = _wide(scored, "selectable", tickers, sessions).fillna(0).astype(bool)
    close_wide = _wide(joined, "adjusted_close", tickers, sessions)
    open_wide = _wide(joined, "adjusted_open", tickers, sessions)
    return_wide = _wide(joined, "return_1d", tickers, sessions)

    signals = pd.DatetimeIndex(
        [
            date
            for date in rebalance_dates(joined["date"], frequency=frequency)
            if int(selectable_wide.loc[date].sum()) >= 2 * leg_size
        ]
    )
    position = {date: index for index, date in enumerate(sessions)}
    entry_for_signal = {
        signal: sessions[position[signal] + 1]
        for signal in signals
        if position[signal] + 1 < len(sessions)
    }
    if not entry_for_signal:
        raise ValueError("No rebalance produced an entry session")
    entries = pd.DatetimeIndex(sorted(entry_for_signal.values()))

    target_by_entry: dict[pd.Timestamp, np.ndarray] = {}
    selection_log: list[dict[str, Any]] = []
    for signal_date, entry_date in entry_for_signal.items():
        available = score_wide.loc[signal_date].where(selectable_wide.loc[signal_date])
        ranked = available.dropna().sort_values(ascending=False)
        longs = ranked.index[:leg_size]
        shorts = ranked.index[-leg_size:]
        weights = pd.Series(0.0, index=tickers)
        weights[longs] = 1.0 / leg_size
        weights[shorts] = -1.0 / leg_size
        target_by_entry[entry_date] = weights.to_numpy()

        cross_section = scored[
            (scored["date"] == signal_date) & scored["selectable"]
        ]
        selection_log.append(
            {
                "signal_date": signal_date.date().isoformat(),
                "entry_date": entry_date.date().isoformat(),
                "pool_size": int(len(ranked)),
                "longs": list(longs),
                "shorts": list(shorts),
                "min_long_score": float(ranked.iloc[:leg_size].min()),
                "max_short_score": float(ranked.iloc[-leg_size:].max()),
                "dispersion_shares": score_dispersion_shares(cross_section),
            }
        )

    closes = close_wide.to_numpy()
    opens = open_wide.to_numpy()
    daily = return_wide.to_numpy()

    held = np.zeros(len(tickers))
    holding = False
    portfolio_returns = np.full(len(sessions), np.nan)
    weight_rows: list[tuple[pd.Timestamp, str, float]] = []
    missing_return_days = 0
    turnovers: list[float] = []

    for index, session in enumerate(sessions):
        overnight_pnl = 0.0
        intraday_pnl = 0.0
        # The recorded weight is the post-trade exposure at the start of the
        # session: the freshly traded target on an entry day, the position carried
        # from the previous close otherwise.
        recorded: np.ndarray | None = None

        if session in target_by_entry:
            if holding and index > 0:
                previous_close = closes[index - 1]
                session_open = opens[index]
                valid = (
                    np.isfinite(previous_close)
                    & np.isfinite(session_open)
                    & (previous_close > 0)
                )
                overnight = np.where(valid, session_open / previous_close - 1.0, 0.0)
                overnight_pnl = float(np.nansum(held * overnight))
                held = held * (1.0 + overnight)
            target = target_by_entry[session].copy()
            turnovers.append(float(np.abs(target - held).sum()))
            recorded = target
            session_open = opens[index]
            session_close = closes[index]
            valid = (
                np.isfinite(session_open) & np.isfinite(session_close) & (session_open > 0)
            )
            intraday = np.where(valid, session_close / session_open - 1.0, 0.0)
            intraday_pnl = float(np.nansum(target * intraday))
            held = target * (1.0 + intraday)
            holding = True
        elif holding:
            recorded = held.copy()
            today = daily[index]
            if np.isnan(today[held != 0]).any():
                missing_return_days += 1
            today = np.nan_to_num(today, nan=0.0)
            intraday_pnl = float(np.nansum(held * today))
            held = held * (1.0 + today)

        if holding and recorded is not None:
            portfolio_returns[index] = overnight_pnl + intraday_pnl
            for ticker_index, weight in enumerate(recorded):
                if weight != 0.0:
                    weight_rows.append((session, tickers[ticker_index], float(weight)))

    returns = pd.DataFrame(
        {RETURN_COLUMN: portfolio_returns}, index=pd.Index(sessions, name="date")
    ).dropna()

    identifiers = (
        joined[["ticker", "instrument_id"]].drop_duplicates().set_index("ticker")["instrument_id"]
    )
    weights = pd.DataFrame(weight_rows, columns=["date", "ticker", "weight"])
    weights["instrument_id"] = weights["ticker"].map(identifiers)
    weights = (
        weights[["date", "instrument_id", "weight"]]
        .sort_values(["date", "instrument_id"])
        .reset_index(drop=True)
    )

    score_columns = ["date", "instrument_id", SCORE_COLUMN, *BETA_COLUMNS]
    scores = scored.loc[scored[SCORE_COLUMN].notna(), score_columns]
    scores = scores.sort_values(["date", "instrument_id"]).reset_index(drop=True)

    diagnostics = _diagnostics(
        returns=returns,
        weights=weights,
        scored=scored,
        betas=betas,
        signals=signals,
        entries=entries,
        selectable_wide=selectable_wide,
        selection_log=selection_log,
        turnovers=turnovers,
        leg_size=leg_size,
        beta_window=beta_window,
        forecast_window=forecast_window,
        frequency=frequency,
        benchmark=benchmark,
        missing_return_days=missing_return_days,
        factor_last=factor_last,
        truncated_sessions=truncated_sessions,
        signal_lag=signal_lag,
    )
    return FfBaselineResult(
        returns=returns, weights=weights, scores=scores, diagnostics=diagnostics
    )


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def realized_beta(returns: pd.Series, benchmark: pd.Series) -> dict[str, Any]:
    """Realized beta and correlation of the book against the benchmark."""
    joined = pd.concat(
        [returns.rename("portfolio"), benchmark.rename("benchmark")], axis=1
    ).dropna()
    if len(joined) < 2:
        return {"beta": None, "correlation": None, "observations": 0}
    variance = float(joined["benchmark"].var(ddof=1))
    if variance <= 0:
        return {"beta": None, "correlation": None, "observations": int(len(joined))}
    return {
        "beta": float(joined["portfolio"].cov(joined["benchmark"]) / variance),
        "correlation": float(joined["portfolio"].corr(joined["benchmark"])),
        "observations": int(len(joined)),
    }


def _performance(returns: pd.Series) -> dict[str, Any]:
    """Summary statistics under the constant-notional convention.

    Sizing is constant-notional: positions reset to plus or minus one third of a
    *fixed base* at every rebalance and drift between them, so each session's
    recorded value is P&L per unit of that base, not a return on current net
    asset value. P&L is therefore aggregated arithmetically, ``1 +
    returns.cumsum()``, rather than compounded -- compounding would mix the two
    conventions. The annualised return, volatility and Sharpe below are
    unaffected by this, because a mean and a standard deviation do not depend on
    how the curve is accumulated; the equity curve, total return and maximum
    drawdown are.
    """
    if returns.empty:
        return {}
    annualized = float(returns.mean()) * TRADING_DAYS_PER_YEAR
    volatility = float(returns.std(ddof=1)) * np.sqrt(TRADING_DAYS_PER_YEAR)
    curve = 1.0 + returns.cumsum()
    peak = curve.cummax()
    drawdown = curve / peak - 1.0
    trough = drawdown.idxmin()
    peak_date = curve.loc[:trough].idxmax()
    recovered = curve.loc[trough:][curve.loc[trough:] >= curve.loc[peak_date]]
    return {
        "annualized_return": annualized,
        "annualized_volatility": volatility,
        "sharpe": annualized / volatility if volatility > 0 else None,
        "max_drawdown": float(drawdown.min()),
        "max_drawdown_peak": peak_date.date().isoformat(),
        "max_drawdown_trough": trough.date().isoformat(),
        "max_drawdown_recovered": (
            recovered.index[0].date().isoformat() if len(recovered) else None
        ),
        "total_return": float(curve.iloc[-1] - 1.0),
    }


def _diagnostics(
    returns: pd.DataFrame,
    weights: pd.DataFrame,
    scored: pd.DataFrame,
    betas: pd.DataFrame,
    signals: pd.DatetimeIndex,
    entries: pd.DatetimeIndex,
    selectable_wide: pd.DataFrame,
    selection_log: list[dict[str, Any]],
    turnovers: list[float],
    leg_size: int,
    beta_window: int,
    forecast_window: int,
    frequency: str,
    benchmark: pd.DataFrame | None,
    missing_return_days: int,
    factor_last: pd.Timestamp,
    truncated_sessions: int,
    signal_lag: int = 0,
) -> dict[str, Any]:
    series = returns[RETURN_COLUMN]
    pool = selectable_wide.loc[signals].sum(axis=1)
    first_beta = betas.loc[betas[list(BETA_COLUMNS)].notna().all(axis=1), "date"]
    shares = pd.DataFrame([item["dispersion_shares"] for item in selection_log])

    diagnostics: dict[str, Any] = {
        "specification": {
            "regression": "(r_etf - RF) ~ Mkt-RF + SMB + HML + RMW + CMA, with intercept",
            "beta_window_sessions": beta_window,
            "forecast": (
                f"trailing {forecast_window}-session cumulative factor return, "
                "prod(1 + r) - 1"
            ),
            "scored_factors": list(SCORED_FACTORS),
            "market_factor": "estimated as a regressor, excluded from the score",
            "score": "raw sum of beta times forecast; terms are not standardised",
            "signal_lag_sessions": signal_lag,
            "invalid_price_policy": (
                "price_observation_valid gates both the regression window and "
                "selectability"
            ),
            "fitted_to_target": False,
        },
        "coverage": {
            "factor_file_last_date": factor_last.date().isoformat(),
            "panel_sessions_after_factor_end_dropped": truncated_sessions,
            "first_full_beta_date": (
                first_beta.min().date().isoformat() if len(first_beta) else None
            ),
            "warm_up_sessions": beta_window,
        },
        "schedule": {
            "frequency": frequency,
            "rebalances": int(len(entries)),
            "first_signal_date": signals[0].date().isoformat(),
            "first_entry_date": entries[0].date().isoformat(),
            "last_entry_date": entries[-1].date().isoformat(),
            "entry_dates": [date.date().isoformat() for date in entries],
        },
        "book": {
            "leg_size": leg_size,
            "selectable_pool_by_rebalance": {
                str(int(size)): int(count)
                for size, count in pool.value_counts().sort_index().items()
            },
            "minimum_selectable_pool": int(pool.min()),
            "one_way_turnover_per_rebalance": (
                float(np.mean(turnovers) / 2.0) if turnovers else None
            ),
            "max_abs_weight_sum_on_entry_dates": float(
                weights[weights["date"].isin(entries)].groupby("date")["weight"].sum().abs().max()
            ),
        },
        "returns": {
            "sessions": int(len(series)),
            "first_date": series.index.min().date().isoformat(),
            "last_date": series.index.max().date().isoformat(),
            "held_days_with_a_missing_constituent_return": missing_return_days,
            **_performance(series),
        },
        "score_dispersion_shares": {
            "note": (
                "Each factor's share of the cross-sectional variance of the score "
                "at a rebalance, via Cov(term_f, score) / Var(score). Shares sum to "
                "one; a negative share means that factor partly offsets the others."
            ),
            "mean_share": {column: float(shares[column].mean()) for column in shares},
            "median_share": {column: float(shares[column].median()) for column in shares},
            "max_share": {column: float(shares[column].max()) for column in shares},
            "rebalances_where_one_factor_exceeds_half": int(
                (shares.max(axis=1) > 0.5).sum()
            ),
        },
        "selection_log": selection_log,
    }

    if benchmark is not None and not benchmark.empty:
        benchmark_series = benchmark.set_index("date")["benchmark_return_1d"]
        diagnostics["beta_vs_benchmark"] = realized_beta(series, benchmark_series)
    else:
        diagnostics["beta_vs_benchmark"] = {
            "beta": None,
            "correlation": None,
            "observations": 0,
            "note": "No benchmark supplied; dollar-neutral is not beta-neutral.",
        }
    return diagnostics


# ---------------------------------------------------------------------------
# Inputs and artifacts
# ---------------------------------------------------------------------------


def find_analysis_panel(config: ProjectConfig, snapshot_id: str | None = None) -> Path:
    directory = config.root / "data" / "processed"
    pattern = (
        f"analysis_panel_{snapshot_id}_*.parquet" if snapshot_id else "analysis_panel_*.parquet"
    )
    candidates = sorted(directory.glob(pattern))
    if not candidates:
        raise FileNotFoundError(
            f"No analysis panel matching {pattern!r} in {directory}. "
            "Run scripts/build_alpha_panel.py first."
        )
    return max(candidates, key=lambda path: path.stat().st_mtime)


def find_factor_file(config: ProjectConfig, snapshot_id: str | None = None) -> Path:
    directory = config.root / "data" / "processed"
    pattern = f"ff_factors_{snapshot_id}.parquet" if snapshot_id else "ff_factors_*.parquet"
    candidates = sorted(directory.glob(pattern))
    if not candidates:
        raise FileNotFoundError(
            f"No parsed factor file matching {pattern!r} in {directory}. "
            "Run scripts/pull_ff_factors.py first."
        )
    return max(candidates, key=lambda path: path.stat().st_mtime)


def load_benchmark_returns(config: ProjectConfig) -> pd.DataFrame | None:
    """Trailing benchmark returns, for the realized-beta diagnostic only."""
    directory = config.root / "data" / "processed"
    matrices = sorted(directory.glob("feature_matrix_*.parquet"))
    if matrices:
        newest = max(matrices, key=lambda path: path.stat().st_mtime)
        frame = pd.read_parquet(newest, columns=["date", "benchmark_return_1d"])
        return frame.drop_duplicates("date").sort_values("date").reset_index(drop=True)
    try:
        from sector_rotation.features import benchmark_trailing_frame
        from sector_rotation.validation import find_manifest

        frame = benchmark_trailing_frame(config, find_manifest(config))
        return frame[["date", "benchmark_return_1d"]]
    except Exception:
        return None


def run_ff_baseline(
    config: ProjectConfig,
    panel_path: str | Path | None = None,
    factor_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    leg_size: int = DEFAULT_LEG_SIZE,
    snapshot_id: str | None = None,
    factor_snapshot_id: str | None = None,
) -> dict[str, Any]:
    """Build the factor-exposure baseline and write its artifacts.

    ``snapshot_id`` selects the analysis panel and ``factor_snapshot_id`` the
    parsed factor file. They are separate parameters because they are separate
    namespaces: the panel is named after the Yahoo/ALFRED pull and the factor
    file after the Kenneth French pull, which happen on their own schedules.
    Passing one where the other belongs matches nothing.

    Both default to the newest file of their kind. Whatever is resolved is
    recorded in the run manifest by path and SHA-256, so the report can consume
    exactly these files rather than repeating the search.
    """
    panel_file = Path(panel_path) if panel_path else find_analysis_panel(config, snapshot_id)
    factor_file = (
        Path(factor_path) if factor_path else find_factor_file(config, factor_snapshot_id)
    )
    panel = pd.read_parquet(panel_file)
    factors = pd.read_parquet(factor_file)
    benchmark = load_benchmark_returns(config)

    result = build_ff_baseline(panel, factors, leg_size=leg_size, benchmark=benchmark)

    code_commit, worktree_clean = _git_state(config.root)
    resolved_snapshot = _snapshot_id_from_panel(panel_file)
    directory = Path(output_dir) if output_dir else config.root / "data" / "processed"
    if not directory.is_absolute():
        directory = config.root / directory
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"ff_baseline_{resolved_snapshot}_{code_commit[:12]}"

    outputs: dict[str, Path] = {}
    for name, table in (
        ("returns", result.returns.reset_index()),
        ("weights", result.weights),
        ("scores", result.scores),
    ):
        path = directory / f"{stem}_{name}.parquet"
        temporary = path.with_name(f"{path.name}.tmp")
        table.to_parquet(temporary, index=False, engine="pyarrow", compression="zstd")
        temporary.replace(path)
        outputs[name] = path

    schema_path = directory / f"{stem}.schema.json"
    schema = {
        "schema_version": 1,
        "artifact_type": "factor_exposure_baseline",
        "fitted_to_forward_returns": False,
        "label_columns_read": [],
        "label_warning": (
            "This rung reads no label column. Its outputs feed the evaluation "
            "harness; they are not model features."
        ),
        "tables": {
            "returns": {
                "path": _display_path(outputs["returns"], config.root),
                "index": ["date"],
                "columns": [{"name": RETURN_COLUMN, "dtype": "float64"}],
            },
            "weights": {
                "path": _display_path(outputs["weights"], config.root),
                "primary_key": ["date", "instrument_id"],
                "columns": [{"name": "weight", "dtype": "float64"}],
                "note": (
                    "Non-zero positions only. Post-trade exposure at the start of "
                    "each session; exact at entry, drifting between rebalances."
                ),
            },
            "scores": {
                "path": _display_path(outputs["scores"], config.root),
                "primary_key": ["date", "instrument_id"],
                "columns": [
                    {"name": SCORE_COLUMN, "dtype": "float64"},
                    *({"name": column, "dtype": "float64"} for column in BETA_COLUMNS),
                ],
                "note": "Daily, so the rung runs through the same Rank IC harness as models.",
            },
        },
        "diagnostics": result.diagnostics,
    }
    _write_json(schema_path, schema)

    manifest_path = (
        config.root
        / "data"
        / "derived"
        / "manifests"
        / f"{resolved_snapshot}_{code_commit[:12]}_ff_baseline.json"
    )
    manifest = {
        "schema_version": 1,
        "artifact_type": "factor_exposure_baseline",
        "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "code_commit": code_commit,
        "git_worktree_clean_at_build": worktree_clean,
        "inputs": {
            "analysis_panel": {
                "path": _display_path(panel_file, config.root),
                "sha256": _sha256_path(panel_file),
            },
            "ff_factors": {
                "path": _display_path(factor_file, config.root),
                "sha256": _sha256_path(factor_file),
            },
        },
        "configuration": {
            "beta_window_sessions": BETA_WINDOW,
            "forecast_window_sessions": FORECAST_WINDOW,
            "regressors": list(REGRESSORS),
            "scored_factors": list(SCORED_FACTORS),
            "leg_size": leg_size,
            "rebalance_frequency": "Q",
            "execution": "next_session_open",
        },
        "environment": {
            "python": sys.version.split()[0],
            "pandas": importlib.metadata.version("pandas"),
            "numpy": importlib.metadata.version("numpy"),
            "pyarrow": importlib.metadata.version("pyarrow"),
        },
        "output": {
            name: {
                "path": _display_path(path, config.root),
                "sha256": _sha256_path(path),
            }
            for name, path in outputs.items()
        },
        "diagnostics": result.diagnostics,
    }
    _write_json(manifest_path, manifest)

    report = {
        key: value for key, value in result.diagnostics.items() if key != "selection_log"
    }
    report.update(
        {
            "analysis_panel_path": _display_path(panel_file, config.root),
            "factor_path": _display_path(factor_file, config.root),
            "returns_path": _display_path(outputs["returns"], config.root),
            "weights_path": _display_path(outputs["weights"], config.root),
            "scores_path": _display_path(outputs["scores"], config.root),
            "schema_path": _display_path(schema_path, config.root),
            "manifest_path": _display_path(manifest_path, config.root),
            "code_commit": code_commit,
            "git_worktree_clean_at_build": worktree_clean,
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
