import numpy as np
import pandas as pd
import pytest

from sector_rotation.ff_metrics import (
    TRADING_DAYS_PER_YEAR,
    annualized_return,
    annualized_volatility,
    apply_linear_costs,
    appraisal_ratio,
    block_tstat,
    cagr,
    calmar_ratio,
    capacity,
    cost_summary,
    downside_deviation,
    excluding_years,
    fundamental_law,
    ic_summary,
    linear_ic,
    max_drawdown,
    newey_west_tstat,
    rank_ic,
    sharpe_ratio,
    sharpe_significance,
    sortino_ratio,
    subperiod_table,
    turnover_by_rebalance,
    yearly_contributions,
)


def _dates(periods: int, start: str = "2020-01-01") -> pd.DatetimeIndex:
    return pd.bdate_range(start, periods=periods)


# ---------------------------------------------------------------------------
# Return-series metrics with known answers
# ---------------------------------------------------------------------------


def test_constant_positive_returns_have_no_volatility_and_no_drawdown() -> None:
    returns = pd.Series(0.001, index=_dates(300))

    assert annualized_volatility(returns) == pytest.approx(0.0)
    # Undefined rather than infinite: there is no variation to divide by.
    assert sharpe_ratio(returns) is None
    assert sortino_ratio(returns) is None
    assert max_drawdown(returns)["max_drawdown"] == pytest.approx(0.0)
    assert calmar_ratio(returns) is None
    assert annualized_return(returns) == pytest.approx(0.001 * TRADING_DAYS_PER_YEAR)


def test_annualisation_uses_252_sessions() -> None:
    returns = pd.Series([0.01, -0.01] * 126, index=_dates(252))

    assert annualized_return(returns) == pytest.approx(0.0, abs=1e-12)
    expected = float(np.std([0.01, -0.01] * 126, ddof=1)) * np.sqrt(252)
    assert annualized_volatility(returns) == pytest.approx(expected)


def test_a_known_drawdown_is_reported_exactly() -> None:
    """Drawdown is measured on the arithmetic curve, not a compounded one.

    Sessions of +25%, -20%, -20% accumulate to 1.25, 1.05, 0.85 on a fixed base.
    The decline from the 1.25 peak is 0.85 / 1.25 - 1 = -32%. Compounding the
    same series would give 0.8 * 0.8 - 1 = -36%, which is the number this
    convention change removes.
    """
    returns = pd.Series(
        [0.25, -0.20, -0.20, 0.0, 0.0],
        index=_dates(5),
    )

    result = max_drawdown(returns)

    assert result["max_drawdown"] == pytest.approx(0.85 / 1.25 - 1.0)
    assert result["peak"] == returns.index[0]
    assert result["trough"] == returns.index[2]
    assert result["recovered"] is None


def test_pnl_is_accumulated_arithmetically_not_compounded() -> None:
    """Two sessions, hand-computed, under the constant-notional convention.

    +10% then -5% of a fixed base is 1 + 0.10 - 0.05 = 1.05 at the end, not
    1.10 * 0.95 = 1.045. The difference is the cross term compounding
    introduces, which constant-notional sizing never earns: the position is
    reset to the same base at each rebalance rather than reinvested.
    """
    returns = pd.Series([0.10, -0.05], index=_dates(2))

    curve = 1.0 + returns.cumsum()

    assert curve.iloc[-1] == pytest.approx(1.05)
    assert curve.iloc[-1] != pytest.approx(1.10 * 0.95)
    # Total P&L is the plain sum, and the drawdown is measured off that curve.
    assert float(returns.sum()) == pytest.approx(0.05)
    assert max_drawdown(returns)["max_drawdown"] == pytest.approx(1.05 / 1.10 - 1.0)
    # Mean-based statistics are indifferent to the accumulation choice.
    assert annualized_return(returns) == pytest.approx(0.025 * TRADING_DAYS_PER_YEAR)


def test_cagr_compounds_the_arithmetic_curve_and_guards_a_wipeout() -> None:
    returns = pd.Series([0.10, -0.05], index=_dates(2))

    years = 2 / TRADING_DAYS_PER_YEAR
    assert cagr(returns) == pytest.approx(1.05 ** (1.0 / years) - 1.0)

    # A curve that ends at or below zero has no real root, so there is no number
    # to report rather than a clipped or complex one.
    assert cagr(pd.Series([-0.5, -0.6], index=_dates(2))) is None
    assert cagr(pd.Series(dtype=float)) is None


def test_drawdown_recovery_date_is_the_first_new_high() -> None:
    returns = pd.Series([-0.5, 0.0, 1.0, 0.1], index=_dates(4))

    result = max_drawdown(returns)

    assert result["max_drawdown"] == pytest.approx(-0.5)
    assert result["trough"] == returns.index[0]
    assert result["recovered"] == returns.index[2]


def test_sortino_ignores_upside_dispersion() -> None:
    # Same mean, but the second series puts all its variation on the upside.
    symmetric = pd.Series([0.01, -0.01] * 50, index=_dates(100))
    upside = pd.Series([0.02, 0.0] * 50, index=_dates(100))

    assert downside_deviation(upside) == pytest.approx(0.0)
    assert sortino_ratio(upside) is None
    assert downside_deviation(symmetric) > 0
    assert sortino_ratio(symmetric) == pytest.approx(0.0, abs=1e-12)


def test_sortino_matches_a_hand_computation() -> None:
    returns = pd.Series([0.02, -0.01, 0.02, -0.01], index=_dates(4))

    expected_downside = np.sqrt(np.mean([0.0, 0.01**2, 0.0, 0.01**2])) * np.sqrt(252)
    assert downside_deviation(returns) == pytest.approx(expected_downside)
    assert sortino_ratio(returns) == pytest.approx(
        annualized_return(returns) / expected_downside
    )


def test_calmar_uses_cagr_not_the_arithmetic_return() -> None:
    """Calmar is conventionally a compound-growth ratio, so it takes CAGR."""
    returns = pd.Series([0.10, -0.20, 0.05], index=_dates(3))

    drawdown = max_drawdown(returns)["max_drawdown"]
    assert calmar_ratio(returns) == pytest.approx(cagr(returns) / abs(drawdown))
    # The arithmetic return is a different number, so the choice is observable.
    assert cagr(returns) != pytest.approx(annualized_return(returns))


def test_appraisal_ratio_collapses_to_sharpe_for_a_zero_beta_book() -> None:
    rng = np.random.default_rng(2)
    index = _dates(1000)
    benchmark = pd.Series(rng.normal(0.0004, 0.01, 1000), index=index)
    portfolio = pd.Series(rng.normal(0.0003, 0.008, 1000), index=index)

    result = appraisal_ratio(portfolio, benchmark)

    assert abs(result["realized_beta"]) < 0.1
    assert result["appraisal_ratio"] == pytest.approx(sharpe_ratio(portfolio), rel=0.15)


def test_appraisal_ratio_differs_from_the_conventional_ir_at_nonzero_beta() -> None:
    """The rename is not cosmetic: the two ratios are different quantities.

    At beta well away from one, removing beta times the benchmark leaves a
    different residual from subtracting the benchmark one for one, so the
    appraisal ratio and the conventional information ratio disagree.
    """
    rng = np.random.default_rng(5)
    index = _dates(1000)
    benchmark = pd.Series(rng.normal(0.0004, 0.01, 1000), index=index)
    portfolio = 0.4 * benchmark + pd.Series(rng.normal(0.0002, 0.004, 1000), index=index)

    result = appraisal_ratio(portfolio, benchmark)
    conventional = sharpe_ratio(portfolio - benchmark)

    assert result["realized_beta"] == pytest.approx(0.4, abs=0.05)
    assert result["appraisal_ratio"] != pytest.approx(conventional, rel=0.2)


# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------


def test_turnover_is_recovered_from_the_weight_artifact() -> None:
    dates = _dates(3)
    weights = pd.DataFrame(
        {
            "date": [dates[0], dates[0], dates[1], dates[1], dates[2], dates[2]],
            "instrument_id": ["A", "B"] * 3,
            "weight": [0.5, -0.5, 0.5, -0.5, -0.5, 0.5],
        }
    )

    traded = turnover_by_rebalance(weights, pd.DatetimeIndex([dates[0], dates[2]]))

    assert traded.loc[dates[0]] == pytest.approx(1.0)
    # A full sign flip on both legs trades two units of notional.
    assert traded.loc[dates[2]] == pytest.approx(2.0)


def test_linear_cost_is_charged_only_on_rebalance_dates() -> None:
    index = _dates(5)
    returns = pd.Series(0.001, index=index)
    traded = pd.Series([2.0], index=[index[2]])

    net = apply_linear_costs(returns, traded, cost_bps=10.0)

    assert net.iloc[0] == pytest.approx(0.001)
    assert net.iloc[2] == pytest.approx(0.001 - 2.0 * 10.0 * 1e-4)
    assert net.iloc[4] == pytest.approx(0.001)


def test_cost_ladder_is_monotonically_worse() -> None:
    rng = np.random.default_rng(7)
    index = _dates(1008)
    returns = pd.Series(rng.normal(0.0005, 0.01, 1008), index=index)
    traded = pd.Series(1.5, index=index[::63])

    summary = cost_summary(returns, traded)

    sharpes = [entry["sharpe"] for entry in summary["levels"].values()]
    assert sharpes == sorted(sharpes, reverse=True)
    assert summary["levels"]["0bps"]["annualized_cost_drag"] == pytest.approx(0.0)
    assert summary["levels"]["20bps"]["annualized_cost_drag"] > 0
    assert summary["mean_one_way_turnover"] == pytest.approx(0.75)


def test_capacity_scales_with_participation() -> None:
    index = _dates(4)
    volume = pd.DataFrame(
        {"A": [1e9] * 4, "B": [1e9] * 4}, index=index
    )

    result = capacity(volume, index, mean_traded_notional=2.0)

    assert result["capacity_usd"]["5%"] == pytest.approx(2e9 * 0.05 / 2.0)
    assert result["capacity_usd"]["10%"] == pytest.approx(2 * result["capacity_usd"]["5%"])


# ---------------------------------------------------------------------------
# Rank IC
# ---------------------------------------------------------------------------


def test_rank_ic_is_one_for_a_perfectly_ordered_cross_section() -> None:
    dates = _dates(2)
    scores = pd.DataFrame(
        {
            "date": list(dates) * 4,
            "instrument_id": ["A"] * 2 + ["B"] * 2 + ["C"] * 2 + ["D"] * 2,
            "score": [1, 1, 2, 2, 3, 3, 4, 4],
        }
    ).sort_values(["date", "instrument_id"])
    labels = scores.rename(columns={"score": "label"}).copy()

    perfect = rank_ic(scores, labels)
    inverted = rank_ic(scores, labels.assign(label=-labels["label"]))

    assert perfect.tolist() == pytest.approx([1.0, 1.0])
    assert inverted.tolist() == pytest.approx([-1.0, -1.0])


def test_rank_ic_skips_thin_or_degenerate_cross_sections() -> None:
    dates = _dates(1)
    scores = pd.DataFrame(
        {"date": list(dates) * 2, "instrument_id": ["A", "B"], "score": [1.0, 2.0]}
    )
    labels = scores.rename(columns={"score": "label"})

    assert rank_ic(scores, labels, minimum_names=4).empty


def test_newey_west_shrinks_the_tstat_for_an_overlapping_series() -> None:
    rng = np.random.default_rng(13)
    raw = rng.normal(0.05, 1.0, 2000)
    # Overlapping 21-day means: adjacent values share 20 of 21 observations.
    overlapping = pd.Series(pd.Series(raw).rolling(21).mean().dropna().to_numpy())

    naive = overlapping.mean() / (overlapping.std(ddof=1) / np.sqrt(len(overlapping)))
    corrected = newey_west_tstat(overlapping, lags=21)

    assert corrected is not None
    assert abs(corrected) < abs(naive)


def test_block_tstat_uses_disjoint_blocks() -> None:
    values = pd.Series(np.tile([1.0, -1.0], 100))

    result = block_tstat(values, block=2)

    # Every block of two averages to zero, so there is no dispersion and no t.
    assert result["blocks"] == 100
    assert result["tstat"] is None


def test_ic_summary_reports_positive_ic_frequency_and_both_corrections() -> None:
    rng = np.random.default_rng(21)
    ic = pd.Series(rng.normal(0.03, 0.3, 1500), index=_dates(1500))

    summary = ic_summary(ic, overlap=21)

    assert summary["observations"] == 1500
    # Named to match subperiod_table, and named for what it measures: the share
    # of dates with a positive IC, not a directional hit rate.
    assert summary["ic_hit_rate"] == pytest.approx(float((ic > 0).mean()))
    assert "hit_rate" not in summary
    assert summary["ic_ir"] == pytest.approx(summary["mean_ic"] / summary["std_ic"])
    assert summary["newey_west_tstat"] is not None
    assert summary["block_tstat"]["block_size"] == 21


# ---------------------------------------------------------------------------
# Fundamental law
# ---------------------------------------------------------------------------


def test_fundamental_law_computes_breadth_and_implied_ir() -> None:
    result = fundamental_law(
        mean_ic=0.05, universe_size=11, rebalances_per_year=4, realized_sharpe=0.33
    )

    assert result["breadth"] == 44
    assert result["implied_information_ratio"] == pytest.approx(0.05 * np.sqrt(44))
    assert result["consistent"] is True


def test_fundamental_law_flags_a_large_disagreement() -> None:
    result = fundamental_law(
        mean_ic=0.05, universe_size=11, rebalances_per_year=4, realized_sharpe=0.01
    )

    assert result["consistent"] is False
    assert result["ratio_implied_to_realized"] > 2


def test_fundamental_law_flags_opposite_signs() -> None:
    result = fundamental_law(
        mean_ic=0.05, universe_size=11, rebalances_per_year=4, realized_sharpe=-0.33
    )

    assert result["opposite_signs"] is True
    assert result["consistent"] is False


# ---------------------------------------------------------------------------
# Sub-periods
# ---------------------------------------------------------------------------


def test_subperiod_table_splits_by_bucket() -> None:
    index = _dates(400)
    returns = pd.Series(np.where(np.arange(400) < 200, 0.001, -0.001), index=index)
    ic = pd.Series(np.where(np.arange(400) < 200, 0.1, -0.1), index=index)
    buckets = pd.Series(np.where(np.arange(400) < 200, "early", "late"), index=index)

    table = subperiod_table(returns, ic, buckets, "regime")

    assert set(table["regime"]) == {"early", "late"}
    early = table[table["regime"] == "early"].iloc[0]
    late = table[table["regime"] == "late"].iloc[0]
    assert early["mean_ic"] == pytest.approx(0.1)
    assert late["mean_ic"] == pytest.approx(-0.1)
    assert early["ic_hit_rate"] == pytest.approx(1.0)
    assert late["ic_hit_rate"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Sign handling, significance, and loss concentration
# ---------------------------------------------------------------------------


def test_fundamental_law_ratio_keeps_its_sign() -> None:
    """A sign reversal must not be reported as a magnitude gap.

    Breadth loss shrinks the ratio; it cannot flip it. Taking an absolute value
    here would hide the more serious of the two findings.
    """
    opposed = fundamental_law(
        mean_ic=0.0368, universe_size=11, rebalances_per_year=4, realized_sharpe=-0.1177
    )
    agreeing = fundamental_law(
        mean_ic=0.0368, universe_size=11, rebalances_per_year=4, realized_sharpe=0.1177
    )

    assert opposed["ratio_implied_to_realized"] < 0
    assert agreeing["ratio_implied_to_realized"] > 0
    assert opposed["ratio_implied_to_realized"] == pytest.approx(
        -agreeing["ratio_implied_to_realized"]
    )
    assert opposed["opposite_signs"] is True
    assert opposed["consistent"] is False


def test_pearson_and_spearman_diverge_when_magnitude_matters() -> None:
    """The exact failure the report attributes the sign reversal to.

    Five of six names are ordered correctly but move trivially; the sixth is
    ranked top and loses heavily. Spearman still sees a mostly-correct ordering
    and stays positive, while the magnitude-weighted correlation goes negative --
    which is what a magnitude-weighted P&L would also do.
    """
    dates = _dates(1)
    names = ["A", "B", "C", "D", "E", "F"]
    scores = pd.DataFrame(
        {
            "date": list(dates) * 6,
            "instrument_id": names,
            "score": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        }
    )
    labels = pd.DataFrame(
        {
            "date": list(dates) * 6,
            "instrument_id": names,
            "label": [0.01, 0.02, 0.03, 0.04, 0.05, -1.00],
        }
    )

    spearman = rank_ic(scores, labels)
    pearson = linear_ic(scores, labels)

    assert spearman.iloc[0] > 0
    assert pearson.iloc[0] < 0


def test_sharpe_significance_reports_an_interval_containing_zero() -> None:
    rng = np.random.default_rng(31)
    returns = pd.Series(rng.normal(0.0, 0.01, 5324), index=_dates(5324))

    result = sharpe_significance(returns)

    assert result["years"] == pytest.approx(5324 / 252)
    assert abs(result["tstat"]) < 2
    assert result["contains_zero"] is True
    assert result["confidence_low"] < result["sharpe"] < result["confidence_high"]


def test_sharpe_tstat_scales_with_the_square_root_of_time() -> None:
    short = pd.Series([0.01, -0.005] * 126, index=_dates(252))
    long = pd.Series([0.01, -0.005] * 504, index=_dates(1008))

    short_t = sharpe_significance(short)["tstat"]
    long_t = sharpe_significance(long)["tstat"]

    assert long_t == pytest.approx(short_t * 2, rel=0.05)


def test_yearly_contributions_sum_to_the_total_and_rank_worst_first() -> None:
    index = pd.DatetimeIndex(
        list(pd.bdate_range("2020-01-01", periods=250))
        + list(pd.bdate_range("2021-01-01", periods=250))
    )
    returns = pd.Series([0.001] * 250 + [-0.002] * 250, index=index)

    table = yearly_contributions(returns)

    assert list(table["year"]) == [2021, 2020]
    assert table["share_of_total"].sum() == pytest.approx(1.0)
    assert table.iloc[0]["year_return"] < table.iloc[1]["year_return"]
    # Contributions are plain sums under the constant-notional convention, so
    # they add to the cumulative total exactly without a log transform.
    assert table["contribution"].sum() == pytest.approx(float(returns.sum()))
    assert table.loc[table["year"] == 2020, "year_return"].iloc[0] == pytest.approx(0.25)


def test_excluding_years_removes_whole_calendar_years() -> None:
    index = pd.DatetimeIndex(
        list(pd.bdate_range("2008-01-01", periods=10))
        + list(pd.bdate_range("2010-01-01", periods=10))
    )
    returns = pd.Series(0.001, index=index)

    trimmed = excluding_years(returns, (2008,))

    assert len(trimmed) == 10
    assert set(pd.to_datetime(trimmed.index).year) == {2010}
