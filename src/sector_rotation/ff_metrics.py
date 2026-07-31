"""Evaluation metrics for the factor-exposure baseline.

Pure functions over return, score, and label series. Nothing here recomputes the
strategy: it consumes the artifacts :mod:`sector_rotation.ff_baseline` already
wrote.

One deliberate difference from the strategy modules: this module *does* read the
panel's forward-return label. That is the point of an evaluation harness. The
construction path in ``ff_baseline.py`` refuses to touch a label column; the
measurement path must, or there is nothing to measure against. The two are kept
in separate modules so the distinction is structural rather than a matter of
discipline.

Conventions
-----------
* **Sizing is constant-notional, so P&L is aggregated arithmetically.** Positions
  reset to plus or minus one third of a *fixed base* at every rebalance and drift
  between them, so each session's recorded value is P&L per unit of that base,
  not a return on current net asset value. Equity curves here are therefore
  ``1 + returns.cumsum()`` and never ``(1 + returns).cumprod()``: compounding
  would mix the two conventions. Mean and standard deviation do not depend on how
  the curve is accumulated, so Sharpe, annualised return and annualised
  volatility are unaffected by this; the equity curve, total return and maximum
  drawdown are.
* The book runs about two units of gross, so these are figures on base capital,
  not on gross exposure.
* ``traded_notional`` at a rebalance is the sum of absolute weight changes, which
  counts both sides of the trade. ``one_way_turnover`` is half of that. Costs are
  charged on the traded notional, because both legs pay.
* Annualisation uses 252 sessions throughout.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252
BASIS_POINT = 1e-4


# ---------------------------------------------------------------------------
# Return-series metrics
# ---------------------------------------------------------------------------


def annualized_return(returns: pd.Series) -> float:
    """Arithmetic annualised P&L: the mean session times 252.

    This is the headline growth figure under the constant-notional convention.
    :func:`cagr` is its compounded counterpart, reported alongside it because
    Calmar conventionally uses the latter.
    """
    return float(returns.mean()) * TRADING_DAYS_PER_YEAR


def annualized_volatility(returns: pd.Series) -> float:
    return float(returns.std(ddof=1)) * np.sqrt(TRADING_DAYS_PER_YEAR)


# A degenerate series has a standard deviation of float dust rather than exactly
# zero, which would otherwise produce a ratio like 7e16 and read as a real
# result. Anything below this is treated as no variation at all.
DEGENERATE_TOLERANCE = 1e-12


def sharpe_ratio(returns: pd.Series) -> float | None:
    """Annualised Sharpe. ``None`` when there is no variation to divide by.

    A constant return series has a mathematically infinite Sharpe. That is
    reported as unavailable rather than as a very large finite number, because
    the latter would appear in a table as though it had been measured.
    """
    volatility = annualized_volatility(returns)
    if not np.isfinite(volatility) or volatility < DEGENERATE_TOLERANCE:
        return None
    return annualized_return(returns) / volatility


def downside_deviation(returns: pd.Series, target: float = 0.0) -> float:
    """Annualised root-mean-square of shortfalls below ``target``.

    Only observations below the target contribute; the rest enter as zero rather
    than being dropped, so a series that is rarely negative gets a small
    deviation instead of a small sample.
    """
    shortfall = np.minimum(returns.to_numpy(dtype=float) - target, 0.0)
    return float(np.sqrt(np.mean(shortfall**2)) * np.sqrt(TRADING_DAYS_PER_YEAR))


def sortino_ratio(returns: pd.Series, target: float = 0.0) -> float | None:
    """Annualised return over downside deviation only."""
    deviation = downside_deviation(returns, target=target)
    if not np.isfinite(deviation) or deviation < DEGENERATE_TOLERANCE:
        return None
    return (annualized_return(returns) - target * TRADING_DAYS_PER_YEAR) / deviation


def max_drawdown(returns: pd.Series) -> dict[str, Any]:
    """Worst peak-to-trough decline, measured from starting capital onward.

    The curve accumulates arithmetically, per the constant-notional convention in
    the module docstring. The decline is still expressed as a fraction of the
    running peak rather than in units of base notional, which keeps it
    comparable to a conventional drawdown and keeps Calmar dimensionless.

    The running peak is floored at the initial capital of one. Without that
    floor, a strategy that falls on its first session and never regains its
    starting value reports a drawdown of zero, because the curve is its own
    running maximum from the first observation. Investors experience that loss,
    so it is counted.
    """
    if returns.empty:
        return {"max_drawdown": None, "peak": None, "trough": None, "recovered": None}
    curve = 1.0 + returns.cumsum()
    running = curve.cummax().clip(lower=1.0)
    drawdown = curve / running - 1.0
    trough = drawdown.idxmin()
    before = curve.loc[:trough]
    # When the peak is the starting capital rather than any observed session, the
    # drawdown began before the first return.
    peak = before.idxmax() if float(before.max()) >= 1.0 else returns.index[0]
    peak_level = max(float(before.max()), 1.0)
    after = curve.loc[trough:]
    recovered = after[after >= peak_level]
    return {
        "max_drawdown": float(drawdown.min()),
        "peak": peak,
        "trough": trough,
        "recovered": recovered.index[0] if len(recovered) else None,
        "drawdown_series": drawdown,
    }


def cagr(returns: pd.Series) -> float | None:
    """Compound annual growth rate of the arithmetic equity curve.

    ``(1 + sum(returns)) ** (1 / years) - 1``. This deliberately compounds a
    curve that the module docstring has just said does not compound, and it is
    reported for one narrow reason: Calmar conventionally divides a *compound*
    growth rate by the maximum drawdown, so quoting it against an arithmetic
    numerator would be quoting a different ratio under a familiar name. Read
    :func:`annualized_return` as the growth figure and this as Calmar's input.

    ``None`` when the curve ends at or below zero, where the root is undefined:
    a constant-notional book can lose more than its base, and reporting a
    complex or clipped number there would be worse than reporting nothing.
    """
    if returns.empty:
        return None
    years = len(returns) / TRADING_DAYS_PER_YEAR
    final = 1.0 + float(returns.sum())
    if years <= 0 or final <= 0:
        return None
    return float(final ** (1.0 / years) - 1.0)


def calmar_ratio(returns: pd.Series) -> float | None:
    """CAGR over the absolute maximum drawdown.

    Uses :func:`cagr` rather than :func:`annualized_return` because Calmar is
    conventionally a compound-growth ratio. ``None`` when either input is
    undefined.
    """
    drawdown = max_drawdown(returns)["max_drawdown"]
    if drawdown is None or abs(drawdown) < DEGENERATE_TOLERANCE:
        return None
    growth = cagr(returns)
    if growth is None:
        return None
    return growth / abs(drawdown)


def appraisal_ratio(returns: pd.Series, benchmark: pd.Series) -> dict[str, Any]:
    """Residual return over residual volatility, after removing beta times benchmark.

    This is an **appraisal ratio**, not an information ratio. The conventional IR
    divides the mean *active* return -- portfolio minus benchmark, one for one --
    by the standard deviation of that difference. What is computed here regresses
    the portfolio on the benchmark first and evaluates what is left over, which
    is a different quantity whenever beta is not one.

    Reported next to Sharpe to make the near-equivalence visible rather than
    asserted: for a dollar-neutral book whose realized beta is close to zero, the
    benchmark contributes almost nothing to either numerator or denominator, so
    the two ratios converge.
    """
    joined = pd.concat(
        [returns.rename("portfolio"), benchmark.rename("benchmark")], axis=1
    ).dropna()
    if len(joined) < 3:
        return {"appraisal_ratio": None, "observations": int(len(joined))}
    variance = float(joined["benchmark"].var(ddof=1))
    beta = (
        float(joined["portfolio"].cov(joined["benchmark"]) / variance)
        if variance > 0
        else 0.0
    )
    residual = joined["portfolio"] - beta * joined["benchmark"]
    # Residual volatility, not tracking error: tracking error is the dispersion
    # of the one-for-one active return, which is only the same thing at beta one.
    tracking = annualized_volatility(residual)
    return {
        "appraisal_ratio": (
            annualized_return(residual) / tracking if tracking > 0 else None
        ),
        "realized_beta": beta,
        "residual_annualized_return": annualized_return(residual),
        "residual_volatility": tracking,
        "observations": int(len(joined)),
    }


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------


def turnover_by_rebalance(weights: pd.DataFrame, entry_dates: pd.DatetimeIndex) -> pd.Series:
    """Traded notional at each entry, from the emitted weights.

    The weight table records the post-trade exposure at the start of each
    session, so the trade at an entry is the difference between that row and the
    previous session's row. Recovered from the artifact rather than recomputed
    from the strategy.
    """
    wide = weights.pivot_table(
        index="date", columns="instrument_id", values="weight"
    ).fillna(0.0)
    changes = wide.diff().abs().sum(axis=1)
    if len(wide):
        changes.iloc[0] = float(wide.iloc[0].abs().sum())
    return changes.reindex(entry_dates).dropna()


def apply_linear_costs(
    returns: pd.Series, traded_notional: pd.Series, cost_bps: float
) -> pd.Series:
    """Charge ``cost_bps`` on the traded notional at each rebalance."""
    charges = traded_notional.reindex(returns.index).fillna(0.0) * cost_bps * BASIS_POINT
    return returns - charges


def cost_summary(
    returns: pd.Series,
    traded_notional: pd.Series,
    levels: tuple[float, ...] = (0.0, 5.0, 10.0, 20.0),
) -> dict[str, Any]:
    """Sharpe and annualised drag at each linear cost level."""
    years = len(returns) / TRADING_DAYS_PER_YEAR
    results = {}
    for level in levels:
        net = apply_linear_costs(returns, traded_notional, level)
        drag = float((returns - net).sum()) / years if years > 0 else float("nan")
        results[f"{level:g}bps"] = {
            "sharpe": sharpe_ratio(net),
            "annualized_return": annualized_return(net),
            "annualized_cost_drag": drag,
        }
    return {
        "levels": results,
        "rebalances": int(len(traded_notional)),
        "mean_traded_notional": float(traded_notional.mean()),
        "mean_one_way_turnover": float(traded_notional.mean() / 2.0),
        "note": (
            "Cost is charged on traded notional, the sum of absolute weight "
            "changes, so both legs pay. One-way turnover is half that."
        ),
    }


def square_root_impact(
    weights: pd.DataFrame,
    entry_dates: pd.DatetimeIndex,
    dollar_volume: pd.DataFrame,
    volatility: pd.DataFrame,
    aum: float = 100e6,
    impact_constant: float = 1.0,
) -> dict[str, Any]:
    """Square-root market-impact cost, ``c * sigma * sqrt(Q / ADV)``.

    ``Q`` is the traded dollar amount per name, ``ADV`` its average daily dollar
    volume, and ``sigma`` its daily return volatility. The constant ``c`` is an
    assumption, not an estimate: the literature puts it near one for equities and
    nothing here calibrates it. Both ``c`` and the AUM are reported so the number
    can be rescaled rather than trusted.
    """
    wide = weights.pivot_table(
        index="date", columns="instrument_id", values="weight"
    ).fillna(0.0)
    trades = wide.diff().abs()
    if len(wide):
        trades.iloc[0] = wide.iloc[0].abs()
    trades = trades.reindex(entry_dates).dropna(how="all")

    per_rebalance = []
    for date, row in trades.iterrows():
        if date not in dollar_volume.index or date not in volatility.index:
            continue
        adv = dollar_volume.loc[date].reindex(row.index)
        sigma = volatility.loc[date].reindex(row.index)
        quantity = row * aum
        usable = (adv > 0) & np.isfinite(sigma) & (quantity > 0)
        if not usable.any():
            continue
        cost = impact_constant * sigma[usable] * np.sqrt(quantity[usable] / adv[usable])
        per_rebalance.append(float((cost * quantity[usable]).sum() / aum))

    if not per_rebalance:
        return {"assumed_aum_usd": aum, "impact_constant": impact_constant, "cost": None}
    mean_cost = float(np.mean(per_rebalance))
    return {
        "assumed_aum_usd": aum,
        "impact_constant": impact_constant,
        "mean_cost_per_rebalance": mean_cost,
        "annualized_cost_drag": mean_cost * 4.0,
        "rebalances_priced": len(per_rebalance),
        "note": (
            "c is assumed, not calibrated. Cost scales as sqrt(AUM), so doubling "
            "AUM raises this by about 41 percent."
        ),
    }


def capacity(
    dollar_volume: pd.DataFrame,
    entry_dates: pd.DatetimeIndex,
    mean_traded_notional: float,
    participations: tuple[float, ...] = (0.05, 0.10),
) -> dict[str, Any]:
    """Rough capacity: tradable volume divided by the fraction of book traded."""
    available = dollar_volume.reindex(entry_dates).dropna(how="all").sum(axis=1).mean()
    if not np.isfinite(available) or mean_traded_notional <= 0:
        return {"capacity_usd": None}
    return {
        "mean_universe_adv_usd": float(available),
        "mean_traded_notional": mean_traded_notional,
        "capacity_usd": {
            f"{participation:.0%}": float(
                available * participation / mean_traded_notional
            )
            for participation in participations
        },
        "note": (
            "Assumes the whole rebalance executes in one session at the stated "
            "share of that day's volume. Spreading a trade over several sessions "
            "raises capacity and lowers impact."
        ),
    }


# ---------------------------------------------------------------------------
# Rank IC
# ---------------------------------------------------------------------------


def rank_ic(scores: pd.DataFrame, labels: pd.DataFrame, minimum_names: int = 4) -> pd.Series:
    """Per-date Spearman correlation between score and forward return.

    Spearman comes from pandas' own rank correlation rather than SciPy, which is
    only a transitive dependency of scikit-learn in this project's lock file.
    """
    merged = scores.merge(labels, on=["date", "instrument_id"], how="inner")
    merged = merged.dropna(subset=["score", "label"])
    values = {}
    for date, group in merged.groupby("date"):
        if len(group) < minimum_names:
            continue
        if group["score"].nunique() < 2 or group["label"].nunique() < 2:
            continue
        values[date] = float(group["score"].corr(group["label"], method="spearman"))
    return pd.Series(values, name="rank_ic").sort_index()


def linear_ic(scores: pd.DataFrame, labels: pd.DataFrame, minimum_names: int = 4) -> pd.Series:
    """Per-date Pearson correlation between score and forward return.

    The magnitude-aware counterpart to :func:`rank_ic`. Spearman scores an
    ordering identically whether the day's cross-sectional spread is half a
    percent or fifteen, whereas P&L is magnitude-weighted. Comparing the two
    turns "the signal ranks well but loses money" from an inference into a
    measurement.
    """
    merged = scores.merge(labels, on=["date", "instrument_id"], how="inner")
    merged = merged.dropna(subset=["score", "label"])
    values = {}
    for date, group in merged.groupby("date"):
        if len(group) < minimum_names:
            continue
        if group["score"].nunique() < 2 or group["label"].nunique() < 2:
            continue
        values[date] = float(group["score"].corr(group["label"], method="pearson"))
    return pd.Series(values, name="linear_ic").sort_index()


def sharpe_significance(returns: pd.Series, confidence: float = 1.96) -> dict[str, Any]:
    """t-statistic and confidence interval for an annualised Sharpe ratio.

    Uses the standard iid approximation ``SE(SR) = sqrt((1 + SR^2 / 2) / years)``.
    A Sharpe near zero over two decades is statistically indistinguishable from
    zero, and saying so is different from saying the strategy loses money: the
    interval typically covers both modest losses and modest gains.
    """
    sharpe = sharpe_ratio(returns)
    years = len(returns) / TRADING_DAYS_PER_YEAR
    if sharpe is None or years <= 0:
        return {"sharpe": sharpe, "years": years, "tstat": None}
    standard_error = float(np.sqrt((1.0 + sharpe**2 / 2.0) / years))
    return {
        "sharpe": sharpe,
        "years": years,
        "standard_error": standard_error,
        "tstat": sharpe / standard_error if standard_error > 0 else None,
        "confidence_low": sharpe - confidence * standard_error,
        "confidence_high": sharpe + confidence * standard_error,
        "confidence_level": confidence,
        "contains_zero": bool(
            (sharpe - confidence * standard_error)
            <= 0
            <= (sharpe + confidence * standard_error)
        ),
    }


def yearly_contributions(returns: pd.Series) -> pd.DataFrame:
    """Each calendar year's P&L and its share of the cumulative total.

    Under the constant-notional convention the cumulative total is a plain sum,
    so each year's contribution is simply that year's summed P&L and the shares
    are additive by construction. An earlier version worked in log space, which
    is what makes yearly terms add exactly under *compounding*; that correction
    is unnecessary here and would misstate the shares.
    """
    frame = pd.DataFrame({"return": returns})
    frame["year"] = pd.to_datetime(frame.index).year
    yearly = frame.groupby("year")["return"].sum()
    total = float(yearly.sum())
    table = pd.DataFrame(
        {
            "year": yearly.index,
            "year_return": yearly.to_numpy(),
            "contribution": yearly.to_numpy(),
            "share_of_total": (
                yearly.to_numpy() / total if total != 0 else np.nan
            ),
        }
    )
    return table.sort_values("contribution").reset_index(drop=True)


def excluding_years(returns: pd.Series, years: tuple[int, ...]) -> pd.Series:
    """The return series with whole calendar years removed."""
    index_years = pd.to_datetime(returns.index).year
    return returns[~np.isin(index_years, years)]


def newey_west_tstat(series: pd.Series, lags: int) -> float | None:
    """t-statistic on the mean with a Newey-West correction for autocorrelation.

    The 21-session forward label overlaps for 20 of its 21 observations, so
    consecutive IC values are mechanically dependent and a naive t-stat is
    inflated by roughly sqrt(21). Bartlett weights damp that.
    """
    values = series.dropna().to_numpy(dtype=float)
    count = len(values)
    if count < lags + 2:
        return None
    demeaned = values - values.mean()
    variance = float(demeaned @ demeaned) / count
    for lag in range(1, lags + 1):
        weight = 1.0 - lag / (lags + 1.0)
        covariance = float(demeaned[lag:] @ demeaned[:-lag]) / count
        variance += 2.0 * weight * covariance
    if variance <= 0:
        return None
    return float(values.mean() / np.sqrt(variance / count))


def block_tstat(series: pd.Series, block: int) -> dict[str, Any]:
    """t-statistic on non-overlapping block means.

    A blunter but assumption-light alternative to Newey-West: averaging
    disjoint blocks of the label horizon removes the overlap by construction, at
    the cost of discarding most of the sample.
    """
    values = series.dropna()
    if len(values) < 2 * block:
        return {"tstat": None, "blocks": 0}
    usable = len(values) - (len(values) % block)
    blocks = values.iloc[:usable].to_numpy(dtype=float).reshape(-1, block).mean(axis=1)
    if len(blocks) < 2 or blocks.std(ddof=1) == 0:
        return {"tstat": None, "blocks": int(len(blocks))}
    tstat = float(blocks.mean() / (blocks.std(ddof=1) / np.sqrt(len(blocks))))
    return {"tstat": tstat, "blocks": int(len(blocks)), "block_size": block}


def ic_summary(ic: pd.Series, overlap: int = 21) -> dict[str, Any]:
    """Mean, dispersion, IC-IR, positive-IC frequency, and two overlap-aware t-stats.

    ``ic_hit_rate`` is the fraction of dates whose cross-sectional IC is
    positive. It is *not* a directional hit rate: it says nothing about how often
    an individual position made money, only how often the day's ranking pointed
    the right way on average. The name matches :func:`subperiod_table`, which has
    always reported the same quantity under it.
    """
    values = ic.dropna()
    if values.empty:
        return {"observations": 0}
    mean = float(values.mean())
    deviation = float(values.std(ddof=1))
    naive = float(mean / (deviation / np.sqrt(len(values)))) if deviation > 0 else None
    return {
        "observations": int(len(values)),
        "mean_ic": mean,
        "std_ic": deviation,
        "ic_ir": mean / deviation if deviation > 0 else None,
        "ic_hit_rate": float((values > 0).mean()),
        "naive_tstat": naive,
        "newey_west_tstat": newey_west_tstat(values, lags=overlap),
        "block_tstat": block_tstat(values, block=overlap),
        "overlap_note": (
            f"The label overlaps for {overlap - 1} of {overlap} sessions, so the "
            "naive t-statistic is inflated by roughly sqrt(overlap). The "
            "Newey-West and block figures are the ones to read."
        ),
    }


# ---------------------------------------------------------------------------
# Fundamental law
# ---------------------------------------------------------------------------


def fundamental_law(
    mean_ic: float,
    universe_size: int,
    rebalances_per_year: int,
    realized_sharpe: float | None,
    disagreement_factor: float = 2.0,
) -> dict[str, Any]:
    """Implied IR from breadth, compared against what the book actually earned.

    ``BR = g * N`` and ``IR = IC * sqrt(BR)``. The comparison is a consistency
    check on the pipeline, not a forecast: a large gap means the signal measured
    by IC and the return earned by the book are not the same object, which is a
    wiring problem rather than a rounding one.
    """
    breadth = rebalances_per_year * universe_size
    implied = float(mean_ic * np.sqrt(breadth))
    result = {
        "universe_size": universe_size,
        "rebalances_per_year": rebalances_per_year,
        "breadth": breadth,
        "mean_ic": mean_ic,
        "implied_information_ratio": implied,
        "realized_sharpe": realized_sharpe,
    }
    if realized_sharpe is None or implied == 0:
        result["consistent"] = None
        return result
    # Signed, deliberately. Taking the absolute value here would report a sign
    # reversal as though it were a magnitude gap, which is the more serious of
    # the two findings: breadth loss shrinks a ratio, it cannot flip it.
    ratio = float("inf") if realized_sharpe == 0 else implied / realized_sharpe
    opposite_signs = implied * realized_sharpe < 0
    result["ratio_implied_to_realized"] = ratio
    result["opposite_signs"] = bool(opposite_signs)
    result["consistent"] = bool(
        not opposite_signs
        and 1 / disagreement_factor <= abs(ratio) <= disagreement_factor
    )
    return result


# ---------------------------------------------------------------------------
# Sub-periods
# ---------------------------------------------------------------------------


def subperiod_table(
    returns: pd.Series, ic: pd.Series, buckets: pd.Series, label: str
) -> pd.DataFrame:
    """Sharpe, mean IC and IC hit rate within each bucket."""
    rows = []
    aligned_returns = returns.copy()
    aligned_returns.index = pd.to_datetime(aligned_returns.index)
    aligned_ic = ic.copy()
    aligned_ic.index = pd.to_datetime(aligned_ic.index)
    mapping = buckets.copy()
    mapping.index = pd.to_datetime(mapping.index)

    for bucket in pd.unique(mapping.dropna()):
        dates = mapping[mapping == bucket].index
        bucket_returns = aligned_returns.reindex(dates).dropna()
        bucket_ic = aligned_ic.reindex(dates).dropna()
        if bucket_returns.empty and bucket_ic.empty:
            continue
        rows.append(
            {
                label: bucket,
                "sessions": int(len(bucket_returns)),
                "total_return": (
                    float(bucket_returns.sum()) if len(bucket_returns) else None
                ),
                "annualized_return": (
                    annualized_return(bucket_returns) if len(bucket_returns) else None
                ),
                "sharpe": sharpe_ratio(bucket_returns) if len(bucket_returns) > 1 else None,
                "ic_observations": int(len(bucket_ic)),
                "mean_ic": float(bucket_ic.mean()) if len(bucket_ic) else None,
                "ic_hit_rate": float((bucket_ic > 0).mean()) if len(bucket_ic) else None,
            }
        )
    return pd.DataFrame(rows)
