from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sector_rotation.ff_baseline import (
    BETA_COLUMNS,
    BETA_WINDOW,
    DEFAULT_LEG_SIZE,
    REGRESSORS,
    SCORE_COLUMN,
    SCORED_FACTORS,
    build_ff_baseline,
    compute_scores,
    factor_forecasts,
    rebalance_dates,
    rolling_factor_betas,
    score_dispersion_shares,
)

SOURCE = Path(__file__).resolve().parents[1] / "src" / "sector_rotation" / "ff_baseline.py"
TICKERS = ("XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV")
TRUE_BETAS = {
    "XLB": (1.10, 0.40, 0.30, -0.10, 0.20),
    "XLE": (1.05, 0.20, 0.60, -0.30, 0.40),
    "XLF": (1.20, 0.10, 0.80, -0.20, 0.10),
    "XLI": (1.00, 0.30, 0.20, 0.10, -0.10),
    "XLK": (1.30, -0.20, -0.60, 0.40, -0.30),
    "XLP": (0.60, -0.30, 0.10, 0.50, 0.30),
    "XLU": (0.55, -0.10, 0.20, 0.20, 0.50),
    "XLV": (0.75, -0.25, -0.20, 0.35, -0.05),
}


def _factors(periods: int = 1400, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2016-01-04", periods=periods)
    frame = pd.DataFrame({"date": dates})
    scales = {"mkt_rf": 0.010, "smb": 0.005, "hml": 0.006, "rmw": 0.004, "cma": 0.004}
    for name, scale in scales.items():
        frame[name] = rng.normal(0.0002, scale, periods)
    frame["rf"] = 0.00002
    return frame


def _panel(
    factors: pd.DataFrame,
    tickers: tuple[str, ...] = TICKERS,
    seed: int = 5,
    listing_offsets: dict[str, int] | None = None,
    noise: float = 0.004,
) -> pd.DataFrame:
    """Synthetic ETF returns generated from known betas on the given factors."""
    rng = np.random.default_rng(seed)
    listing_offsets = listing_offsets or {}
    periods = len(factors)
    loadings = factors[list(REGRESSORS)].to_numpy()

    rows = []
    for ticker in tickers:
        beta = np.array(TRUE_BETAS[ticker])
        returns = loadings @ beta + rng.normal(0.0, noise, periods) + factors["rf"].to_numpy()
        close = 100 * np.cumprod(1 + returns)
        previous_close = np.concatenate([[100.0], close[:-1]])
        open_ = previous_close * (1 + rng.normal(0.0, 0.001, periods))
        listed_from = listing_offsets.get(ticker, 0)
        member = np.arange(periods) >= listed_from
        daily = np.where(member, returns, np.nan)
        daily[listed_from] = np.nan
        rows.append(
            pd.DataFrame(
                {
                    "date": factors["date"],
                    "ticker": ticker,
                    "instrument_id": f"ID-{ticker}",
                    "adjusted_close": np.where(member, close, np.nan),
                    "adjusted_open": np.where(member, open_, np.nan),
                    "return_1d": daily,
                    "universe_member": member,
                    "price_observation_valid": member,
                }
            )
        )
    panel = pd.concat(rows, ignore_index=True)
    return panel.sort_values(["date", "ticker"]).reset_index(drop=True)


def _joined(factors: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    return panel.merge(
        factors[["date", "rf", *REGRESSORS]], on="date", how="inner", validate="many_to_one"
    )


# ---------------------------------------------------------------------------
# Priority test 2: beta scale
# ---------------------------------------------------------------------------


def test_market_beta_lands_in_a_plausible_range() -> None:
    """A misaligned frequency or percent conversion shows up here first.

    A beta near 0.05 or 20 means daily returns were regressed on monthly factors,
    or that one side is in percent and the other in decimals.
    """
    factors = _factors()
    betas = rolling_factor_betas(_joined(factors, _panel(factors)))
    latest = betas.dropna(subset=list(BETA_COLUMNS)).groupby("ticker").last()

    market = latest[f"ff_beta_mkt_{BETA_WINDOW}d"]
    assert market.between(0.5, 1.5).all(), market.to_dict()


def test_betas_recover_the_generating_loadings() -> None:
    factors = _factors()
    betas = rolling_factor_betas(_joined(factors, _panel(factors, noise=0.0005)))
    latest = betas.dropna(subset=list(BETA_COLUMNS)).groupby("ticker").last()

    for ticker, expected in TRUE_BETAS.items():
        recovered = [latest.loc[ticker, column] for column in BETA_COLUMNS]
        assert recovered == pytest.approx(list(expected), abs=0.06)


def test_vectorised_betas_match_explicit_lstsq_on_sampled_windows() -> None:
    """Guards the batched cross-moment path against silent numerical drift.

    Fifty windows are sampled from the late part of the series, where any
    accumulated error would be largest, and refitted with numpy.linalg.lstsq.
    """
    factors = _factors()
    panel = _panel(factors)
    joined = _joined(factors, panel).sort_values(["ticker", "date"]).reset_index(drop=True)
    betas = rolling_factor_betas(joined)

    usable = betas.dropna(subset=list(BETA_COLUMNS))
    late = usable[usable["date"] >= usable["date"].quantile(0.6)]
    sample = late.sample(n=50, random_state=17)

    for _, row in sample.iterrows():
        history = joined[
            (joined["ticker"] == row["ticker"]) & (joined["date"] <= row["date"])
        ].tail(BETA_WINDOW)
        assert len(history) == BETA_WINDOW
        design = np.column_stack(
            [np.ones(BETA_WINDOW), history[list(REGRESSORS)].to_numpy(dtype=float)]
        )
        target = (history["return_1d"] - history["rf"]).to_numpy(dtype=float)
        expected = np.linalg.lstsq(design, target, rcond=None)[0][1:]
        actual = np.array([row[column] for column in BETA_COLUMNS], dtype=float)
        assert actual == pytest.approx(expected, abs=1e-8, rel=1e-8)


def test_a_window_with_an_invalid_price_is_not_fitted() -> None:
    factors = _factors()
    panel = _panel(factors)
    target_date = factors["date"].iloc[400]
    mask = (panel["ticker"] == "XLK") & (panel["date"] == target_date)
    panel.loc[mask, "price_observation_valid"] = False

    betas = rolling_factor_betas(_joined(factors, panel))
    xlk = betas[betas["ticker"] == "XLK"].set_index("date")

    # Every window containing the invalid session is refused, not shortened.
    affected = xlk.loc[target_date : factors["date"].iloc[400 + BETA_WINDOW - 1]]
    assert affected[list(BETA_COLUMNS)].isna().all().all()
    later = xlk.loc[factors["date"].iloc[400 + BETA_WINDOW] :]
    assert later[list(BETA_COLUMNS)].notna().any().any()


def test_full_window_is_required() -> None:
    factors = _factors(periods=300)
    betas = rolling_factor_betas(_joined(factors, _panel(factors)))
    per_ticker = betas[betas["ticker"] == "XLB"].reset_index(drop=True)

    assert per_ticker.loc[: BETA_WINDOW - 1, list(BETA_COLUMNS)].isna().all().all()
    assert per_ticker.loc[BETA_WINDOW:, list(BETA_COLUMNS)].notna().any().any()


# ---------------------------------------------------------------------------
# Forecast and score
# ---------------------------------------------------------------------------


def test_forecast_is_a_trailing_compounded_return() -> None:
    dates = pd.bdate_range("2020-01-01", periods=300)
    factors = pd.DataFrame({"date": dates})
    for name in REGRESSORS:
        factors[name] = 0.001
    factors["rf"] = 0.0

    forecasts = factor_forecasts(factors)

    assert forecasts["forecast_smb"].iloc[BETA_WINDOW - 2] != forecasts[
        "forecast_smb"
    ].iloc[BETA_WINDOW - 2]  # NaN before a full window
    expected = 1.001**BETA_WINDOW - 1
    assert forecasts["forecast_smb"].iloc[BETA_WINDOW - 1] == pytest.approx(expected)
    # Compounded, not summed.
    assert expected > 0.001 * BETA_WINDOW


def test_score_is_the_sum_of_beta_times_forecast_and_excludes_the_market() -> None:
    betas = pd.DataFrame(
        {
            "date": [pd.Timestamp("2024-01-02")] * 2,
            "ticker": ["A", "B"],
            "instrument_id": ["ID-A", "ID-B"],
            f"ff_beta_mkt_{BETA_WINDOW}d": [5.0, -5.0],
            f"ff_beta_smb_{BETA_WINDOW}d": [1.0, 0.0],
            f"ff_beta_hml_{BETA_WINDOW}d": [0.0, 2.0],
            f"ff_beta_rmw_{BETA_WINDOW}d": [0.0, 0.0],
            f"ff_beta_cma_{BETA_WINDOW}d": [0.0, 0.0],
        }
    )
    forecasts = pd.DataFrame(
        {
            "date": [pd.Timestamp("2024-01-02")],
            "forecast_smb": [0.10],
            "forecast_hml": [0.05],
            "forecast_rmw": [0.00],
            "forecast_cma": [0.00],
        }
    )

    scored = compute_scores(betas, forecasts)

    assert scored[SCORE_COLUMN].tolist() == pytest.approx([0.10, 0.10])
    # A huge market beta of opposite sign changes nothing, because Mkt-RF is not
    # in the score.
    assert scored[SCORE_COLUMN].iloc[0] == pytest.approx(scored[SCORE_COLUMN].iloc[1])


def test_dispersion_shares_sum_to_one_and_find_a_dominant_factor() -> None:
    cross_section = pd.DataFrame(
        {
            SCORE_COLUMN: [0.10, 0.05, -0.05, -0.10],
            "contribution_smb": [0.10, 0.05, -0.05, -0.10],
            "contribution_hml": [0.0, 0.0, 0.0, 0.0],
            "contribution_rmw": [0.0, 0.0, 0.0, 0.0],
            "contribution_cma": [0.0, 0.0, 0.0, 0.0],
        }
    )

    shares = score_dispersion_shares(cross_section)

    assert sum(shares.values()) == pytest.approx(1.0)
    assert shares["smb"] == pytest.approx(1.0)
    assert shares["hml"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Priority test 1: sort direction
# ---------------------------------------------------------------------------


def test_longs_score_strictly_above_shorts_at_every_rebalance() -> None:
    """A reversed sort passes every other test here and inverts the strategy."""
    factors = _factors()
    result = build_ff_baseline(_panel(factors), factors)

    log = result.diagnostics["selection_log"]
    assert log
    for entry in log:
        assert entry["min_long_score"] > entry["max_short_score"], entry


def test_longs_are_the_highest_scoring_names_in_the_pool() -> None:
    factors = _factors()
    result = build_ff_baseline(_panel(factors), factors)

    scores = result.scores.set_index(["date", "instrument_id"])[SCORE_COLUMN]
    entry_dates = pd.DatetimeIndex(result.diagnostics["schedule"]["entry_dates"])
    sessions = pd.DatetimeIndex(sorted(result.scores["date"].unique()))

    for entry_date in entry_dates[:5]:
        signal_date = sessions[sessions.get_loc(entry_date) - 1]
        held = result.weights[result.weights["date"] == entry_date]
        longs = held[held["weight"] > 0]["instrument_id"]
        shorts = held[held["weight"] < 0]["instrument_id"]
        long_scores = [scores.loc[(signal_date, item)] for item in longs]
        short_scores = [scores.loc[(signal_date, item)] for item in shorts]
        assert min(long_scores) > max(short_scores)


# ---------------------------------------------------------------------------
# Book construction
# ---------------------------------------------------------------------------


def test_weights_sum_to_zero_on_every_entry_date() -> None:
    factors = _factors()
    result = build_ff_baseline(_panel(factors), factors)
    entries = pd.DatetimeIndex(result.diagnostics["schedule"]["entry_dates"])

    sums = result.weights[result.weights["date"].isin(entries)].groupby("date")["weight"].sum()

    assert len(sums) == len(entries)
    assert sums.abs().max() == pytest.approx(0.0, abs=1e-12)


def test_exactly_three_long_and_three_short_at_entry() -> None:
    factors = _factors()
    result = build_ff_baseline(_panel(factors), factors)
    entries = pd.DatetimeIndex(result.diagnostics["schedule"]["entry_dates"])
    held = result.weights[result.weights["date"].isin(entries)]

    counts = held.groupby("date")["weight"].agg(
        longs=lambda column: int((column > 0).sum()),
        shorts=lambda column: int((column < 0).sum()),
    )

    assert (counts["longs"] == DEFAULT_LEG_SIZE).all()
    assert (counts["shorts"] == DEFAULT_LEG_SIZE).all()
    assert held["weight"].abs().round(12).eq(round(1 / DEFAULT_LEG_SIZE, 12)).all()


def test_no_position_before_a_funds_listing_date() -> None:
    factors = _factors()
    late = 700
    panel = _panel(factors, listing_offsets={"XLK": late})
    listing_date = factors["date"].iloc[late]

    result = build_ff_baseline(panel, factors)

    xlk = result.weights[result.weights["instrument_id"] == "ID-XLK"]
    assert xlk.empty or xlk["date"].min() >= listing_date
    scores = result.scores[result.scores["instrument_id"] == "ID-XLK"]
    assert scores.empty or scores["date"].min() >= factors["date"].iloc[late + BETA_WINDOW - 1]


def test_first_signal_follows_the_full_beta_warm_up() -> None:
    factors = _factors()
    result = build_ff_baseline(_panel(factors), factors)

    sessions = pd.DatetimeIndex(sorted(factors["date"].unique()))
    first_beta = pd.Timestamp(result.diagnostics["coverage"]["first_full_beta_date"])
    first_signal = pd.Timestamp(result.diagnostics["schedule"]["first_signal_date"])
    first_entry = pd.Timestamp(result.diagnostics["schedule"]["first_entry_date"])

    # A full window means the warm-up ends one session after 252 returns exist,
    # because the first session of each instrument has no return.
    assert first_beta >= sessions[BETA_WINDOW - 1]
    assert first_signal >= first_beta
    assert first_entry == sessions[sessions.get_loc(first_signal) + 1]


def test_strategy_truncates_at_the_end_of_the_factor_file() -> None:
    factors = _factors()
    panel = _panel(factors)
    extra = panel[panel["date"] == factors["date"].iloc[-1]].copy()
    extra["date"] = factors["date"].iloc[-1] + pd.Timedelta(days=1)
    panel = pd.concat([panel, extra], ignore_index=True)

    result = build_ff_baseline(panel, factors)

    assert result.returns.index.max() <= factors["date"].max()
    assert result.diagnostics["coverage"]["panel_sessions_after_factor_end_dropped"] == 1


def test_rebalance_dates_drop_an_incomplete_trailing_quarter() -> None:
    dates = pd.Series(pd.bdate_range("2020-01-01", "2021-02-15"))

    schedule = rebalance_dates(dates)

    assert list(schedule) == [
        pd.Timestamp("2020-03-31"),
        pd.Timestamp("2020-06-30"),
        pd.Timestamp("2020-09-30"),
        pd.Timestamp("2020-12-31"),
    ]


# ---------------------------------------------------------------------------
# Priority test 3: causality
# ---------------------------------------------------------------------------


def test_outputs_are_unchanged_when_future_dates_are_truncated() -> None:
    factors = _factors()
    panel = _panel(factors)
    full = build_ff_baseline(panel, factors)

    cutoff = pd.DatetimeIndex(sorted(panel["date"].unique()))[-70]
    truncated = build_ff_baseline(
        panel[panel["date"] <= cutoff].copy(), factors[factors["date"] <= cutoff].copy()
    )

    left = full.returns.loc[full.returns.index <= cutoff, "ff_baseline_return"]
    right = truncated.returns.loc[truncated.returns.index <= cutoff, "ff_baseline_return"]
    shared = left.index.intersection(right.index)
    assert len(shared) > 100
    pd.testing.assert_series_equal(left.loc[shared], right.loc[shared], rtol=1e-12)

    left_weights = full.weights[full.weights["date"] <= cutoff].reset_index(drop=True)
    right_weights = truncated.weights[truncated.weights["date"] <= cutoff].reset_index(drop=True)
    pd.testing.assert_frame_equal(left_weights, right_weights, rtol=1e-12)

    columns = ["date", "instrument_id", SCORE_COLUMN, *BETA_COLUMNS]
    left_scores = full.scores[full.scores["date"] <= cutoff][columns].reset_index(drop=True)
    right_scores = truncated.scores[truncated.scores["date"] <= cutoff][columns].reset_index(
        drop=True
    )
    pd.testing.assert_frame_equal(left_scores, right_scores, rtol=1e-12)


def test_module_contains_no_forward_looking_pandas_patterns() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    code = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )

    assert "center=True" not in code
    assert ".shift(-" not in code
    assert "shift(-" not in code


def test_no_label_column_is_read() -> None:
    source = SOURCE.read_text(encoding="utf-8")

    for label in ("target_sector_return", "target_benchmark_return", "target_relative_return"):
        assert f'"{label}' not in source


def test_scored_factors_exclude_the_market() -> None:
    assert "mkt_rf" in REGRESSORS
    assert "mkt_rf" not in SCORED_FACTORS
    assert set(SCORED_FACTORS) == {"smb", "hml", "rmw", "cma"}


# ---------------------------------------------------------------------------
# Publication lag
# ---------------------------------------------------------------------------


def test_signal_lag_defers_the_score_without_disturbing_the_betas() -> None:
    """The lag re-dates a finished score; it does not re-fit the regression.

    Shifting the factor frame instead would leave the regression fitting the
    ETF's return on factor values from a different session, which is a different
    and wrong regression rather than a delayed beta. This asserts the betas are
    bit-identical and only their effective date moves.
    """
    factors = _factors()
    panel = _panel(factors)
    lag = 21

    headline = build_ff_baseline(panel, factors)
    lagged = build_ff_baseline(panel, factors, signal_lag=lag)

    calendar = pd.DatetimeIndex(sorted(headline.scores["date"].unique()))
    moved = calendar[lag] if len(calendar) > lag else None
    assert moved is not None

    columns = [SCORE_COLUMN, *BETA_COLUMNS]
    source = headline.scores[headline.scores["date"] == calendar[0]]
    carried = lagged.scores[lagged.scores["date"] == moved]
    pd.testing.assert_frame_equal(
        source[["instrument_id", *columns]].reset_index(drop=True),
        carried[["instrument_id", *columns]].reset_index(drop=True),
        rtol=1e-12,
    )
    assert lagged.diagnostics["specification"]["signal_lag_sessions"] == lag
    assert headline.diagnostics["specification"]["signal_lag_sessions"] == 0


def test_zero_signal_lag_is_an_exact_no_op() -> None:
    factors = _factors()
    panel = _panel(factors)

    default = build_ff_baseline(panel, factors)
    explicit = build_ff_baseline(panel, factors, signal_lag=0)

    pd.testing.assert_frame_equal(default.returns, explicit.returns, rtol=1e-12)
    pd.testing.assert_frame_equal(default.weights, explicit.weights, rtol=1e-12)


def test_negative_signal_lag_is_rejected() -> None:
    factors = _factors()
    panel = _panel(factors)

    with pytest.raises(ValueError, match="signal_lag"):
        build_ff_baseline(panel, factors, signal_lag=-1)
