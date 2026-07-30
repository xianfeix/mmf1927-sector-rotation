from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sector_rotation.config import ProjectConfig
from sector_rotation.features import (
    CATEGORIES,
    RISK_MODELS,
    _add_interaction_features,
    _add_macro_beta_features,
    _add_market_relative_features,
    _add_risk_features,
    _add_trend_features,
    _clean_and_normalize,
    _macro_daily_changes,
    _pca_loadings,
    _require_panel_sorted,
    _rolling_beta,
    _snapshot_id_from_panel,
    feature_matrix_ready,
    load_feature_registry,
    render_feature_table,
)

REGISTRY_PATH = Path(__file__).resolve().parents[1] / "config" / "features.toml"
FEATURES_SOURCE = (
    Path(__file__).resolve().parents[1] / "src" / "sector_rotation" / "features.py"
)


def _config() -> ProjectConfig:
    return ProjectConfig(
        root=Path("."),
        start_date=date(2020, 1, 1),
        end_date=date(2024, 12, 31),
        target_horizon=21,
        benchmark="SPY",
        canonical_timezone="UTC",
        universe={"XLB": "Materials", "XLK": "Technology"},
        fred_series={"DGS10": "10-year yield"},
        fred_availability_lags={"DGS10": 1},
        minimum_history=126,
        winsor_lower=0.01,
        winsor_upper=0.99,
        price_tail_threshold=0.40,
    )


def _synthetic_frame(
    tickers: tuple[str, ...] = ("XLB", "XLE", "XLK", "XLU", "XLV"),
    periods: int = 420,
    seed: int = 7,
) -> pd.DataFrame:
    """A deterministic panel-shaped frame with the columns the blocks consume."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-02", periods=periods)
    market = rng.normal(0.0004, 0.01, periods)
    dgs10 = np.cumsum(rng.normal(0.0, 0.03, periods)) + 2.0
    nfci = np.cumsum(rng.normal(0.0, 0.01, periods)) - 0.4
    oil = 60 * np.exp(np.cumsum(rng.normal(0.0, 0.02, periods)))
    usd = 100 * np.exp(np.cumsum(rng.normal(0.0, 0.004, periods)))

    rows = []
    for index, ticker in enumerate(tickers):
        beta = 0.7 + 0.2 * index
        idiosyncratic = rng.normal(0.0, 0.006, periods)
        returns = beta * market + idiosyncratic
        close = 100 * np.cumprod(1 + returns)
        frame = pd.DataFrame(
            {
                "ticker": ticker,
                "date": dates,
                "adjusted_close": close,
                "return_1d": returns,
                "benchmark_return_1d": market,
                "macro_level_DGS10_asof": dgs10,
                "macro_level_NFCI_asof": nfci,
                "macro_level_DCOILWTICO_asof": oil,
                "macro_level_DTWEXBGS_asof": usd,
                "regime_tight_financial_conditions_asof": pd.array(
                    nfci > 0, dtype="Int8"
                ),
                "regime_curve_inverted_asof": pd.array(dgs10 < 2.0, dtype="Int8"),
            }
        )
        frame["momentum_21d"] = frame["adjusted_close"].pct_change(21)
        frame["momentum_63d"] = frame["adjusted_close"].pct_change(63)
        frame["momentum_126d"] = frame["adjusted_close"].pct_change(126)
        frame["volatility_21d"] = frame["return_1d"].rolling(21, min_periods=21).std() * np.sqrt(
            252
        )
        rows.append(frame)

    panel = pd.concat(rows, ignore_index=True)
    panel = panel.sort_values(["ticker", "date"], kind="stable").reset_index(drop=True)
    panel["momentum_126d_rank"] = panel.groupby("date", sort=False)["momentum_126d"].rank(
        pct=True
    )
    return panel


def _build_blocks(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.sort_values(["ticker", "date"], kind="stable").reset_index(drop=True)
    changes = _macro_daily_changes(frame)
    frame = frame.merge(changes, on="date", how="left", validate="many_to_one")
    frame = frame.sort_values(["ticker", "date"], kind="stable").reset_index(drop=True)
    frame = _add_trend_features(frame)
    frame = _add_risk_features(frame)
    frame = _add_market_relative_features(frame)
    frame = _add_macro_beta_features(frame)
    loadings = _pca_loadings(frame)
    if not loadings.empty:
        frame = frame.merge(
            loadings, on=["date", "ticker"], how="left", validate="one_to_one"
        )
    return frame


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_shipped_registry_is_valid_and_covers_every_risk_bucket() -> None:
    registry = load_feature_registry(REGISTRY_PATH)

    kept = registry.kept()
    assert kept, "the registry must keep at least one feature"
    assert {spec.risk_model for spec in kept} == RISK_MODELS
    assert {spec.category for spec in kept} <= CATEGORIES
    papers = [spec for spec in kept if spec.source == "paper"]
    assert len(papers) == 1
    assert papers[0].source_paper and papers[0].paper_section and papers[0].deviations
    assert all(spec.rejected_reason for spec in registry.rejected())
    assert len(registry.model_feature_columns()) == len(kept)


def test_registry_rejects_duplicate_feature_names(tmp_path: Path) -> None:
    body = """
[registry]
version = 1

[[feature]]
name = "duplicated"
block = "trend"
category = "internal"
risk_model = "fundamental"
construction = "x"
rationale = "y"
expected_sign = "+"
min_periods = 1
winsorize = false
normalize = "none"
status = "kept"
source = "paper"
source_paper = "A paper"

[[feature]]
name = "duplicated"
block = "trend"
category = "internal"
risk_model = "fundamental"
construction = "x"
rationale = "y"
expected_sign = "+"
min_periods = 1
winsorize = false
normalize = "none"
status = "kept"
source = "internal"
"""
    path = tmp_path / "features.toml"
    path.write_text(body, encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate feature name"):
        load_feature_registry(path)


def test_registry_requires_a_kept_paper_feature(tmp_path: Path) -> None:
    body = """
[registry]
version = 1

[[feature]]
name = "only_internal"
block = "trend"
category = "internal"
risk_model = "fundamental"
construction = "x"
rationale = "y"
expected_sign = "+"
min_periods = 1
winsorize = false
normalize = "none"
status = "kept"
source = "internal"
"""
    path = tmp_path / "features.toml"
    path.write_text(body, encoding="utf-8")

    with pytest.raises(ValueError, match="paper-derived feature"):
        load_feature_registry(path)


def test_rejected_candidates_are_not_built_but_are_documented() -> None:
    registry = load_feature_registry(REGISTRY_PATH)

    rejected_names = {spec.name for spec in registry.rejected()}
    assert "relative_strength_126d" in rejected_names
    assert "macro_level_NFCI_direct" in rejected_names
    assert rejected_names.isdisjoint(set(registry.model_feature_columns()))

    rendered = render_feature_table(registry)
    for name in rejected_names:
        assert name in rendered
    assert "Feature-search log" in rendered


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


def test_skip_month_momentum_matches_hand_computation() -> None:
    dates = pd.bdate_range("2020-01-02", periods=300)
    growth = 1.001
    frame = pd.DataFrame(
        {
            "ticker": "XLB",
            "date": dates,
            "adjusted_close": 100 * growth ** np.arange(len(dates)),
            "momentum_21d": 0.0,
            "momentum_126d": 0.0,
        }
    )

    built = _add_trend_features(frame.copy())

    assert np.isnan(built["momentum_252_21d"].iloc[251])
    expected = growth ** (252 - 21) - 1
    assert built["momentum_252_21d"].iloc[272] == pytest.approx(expected)
    # A rising series is always at its own trailing high.
    assert built["distance_from_252d_high"].iloc[260] == pytest.approx(0.0)


def test_rolling_beta_recovers_a_known_beta_and_needs_a_full_window() -> None:
    periods = 300
    rng = np.random.default_rng(3)
    driver = rng.normal(0, 0.01, periods)
    frame = pd.DataFrame(
        {
            "ticker": "XLB",
            "date": pd.bdate_range("2020-01-02", periods=periods),
            "x": driver,
            "y": 2.5 * driver,
        }
    )

    beta = _rolling_beta(frame, frame["y"], frame["x"], 126)

    assert beta.iloc[:125].isna().all()
    assert beta.iloc[125] == pytest.approx(2.5)
    assert beta.iloc[-1] == pytest.approx(2.5)


def test_bab_beta_shrinks_a_known_beta_toward_one() -> None:
    periods = 400
    rng = np.random.default_rng(11)
    market = rng.normal(0.0, 0.01, periods)
    frame = pd.DataFrame(
        {
            "ticker": "XLK",
            "date": pd.bdate_range("2020-01-02", periods=periods),
            "return_1d": 2.0 * market,
            "benchmark_return_1d": market,
            "volatility_21d": 0.1,
            "momentum_126d": 0.0,
        }
    )
    frame = _add_risk_features(frame)

    built = _add_market_relative_features(frame)

    # Correlation is one and the volatility ratio is two, so the raw estimate is
    # two and the published 0.6/0.4 shrinkage sends it to 1.6.
    assert built["market_beta_252d"].iloc[-1] == pytest.approx(2.0, rel=1e-6)
    assert built["bab_shrunk_beta"].iloc[-1] == pytest.approx(1.6, rel=1e-3)
    assert built["bab_shrunk_beta"].iloc[:253].isna().all()


def test_idiosyncratic_volatility_separates_residual_risk_from_market_risk() -> None:
    periods = 320
    rng = np.random.default_rng(5)
    market = rng.normal(0.0, 0.01, periods)
    dates = pd.bdate_range("2020-01-02", periods=periods)

    def build(returns: np.ndarray) -> pd.Series:
        frame = pd.DataFrame(
            {
                "ticker": "XLK",
                "date": dates,
                "return_1d": returns,
                "benchmark_return_1d": market,
                "volatility_21d": 0.1,
                "momentum_126d": 0.0,
            }
        )
        return _add_market_relative_features(_add_risk_features(frame))[
            "idiosyncratic_volatility_252d"
        ]

    pure_factor = build(1.5 * market)
    with_residual = build(1.5 * market + rng.normal(0.0, 0.008, periods))

    # A pure one-factor series has no residual risk left to measure.
    assert pure_factor.iloc[-1] == pytest.approx(0.0, abs=1e-6)
    # Adding residual noise of 0.8% per day recovers roughly 0.008 * sqrt(252).
    assert with_residual.iloc[-1] == pytest.approx(0.008 * np.sqrt(252), rel=0.15)
    assert pure_factor.iloc[:251].isna().all()


def test_macro_changes_are_computed_once_per_date() -> None:
    frame = _synthetic_frame(periods=40)

    changes = _macro_daily_changes(frame)

    assert len(changes) == frame["date"].nunique()
    assert np.isnan(changes["macro_change_1d_DGS10"].iloc[0])
    dated = frame.drop_duplicates("date").sort_values("date").reset_index(drop=True)
    expected = dated["macro_level_DGS10_asof"].diff().iloc[5]
    assert changes["macro_change_1d_DGS10"].iloc[5] == pytest.approx(expected)


def test_macro_changes_require_the_level_columns() -> None:
    frame = _synthetic_frame(periods=10).drop(columns=["macro_level_NFCI_asof"])

    with pytest.raises(ValueError, match="missing macro level columns"):
        _macro_daily_changes(frame)


# ---------------------------------------------------------------------------
# Cleaning, normalization, interactions
# ---------------------------------------------------------------------------


def test_pct_rank_is_computed_within_each_date() -> None:
    registry = load_feature_registry(REGISTRY_PATH)
    spec = next(spec for spec in registry.kept() if spec.name == "volatility_126d")
    frame = pd.DataFrame(
        {
            "ticker": ["XLB", "XLK", "XLU", "XLB", "XLK", "XLU"],
            "date": pd.to_datetime(
                ["2024-01-02"] * 3 + ["2024-01-03"] * 3
            ),
            "volatility_126d": [0.1, 0.2, 0.3, 0.9, 0.5, 0.1],
        }
    )

    built, clipped = _clean_and_normalize(frame.copy(), (spec,), _config())

    first = built.loc[built["date"] == "2024-01-02", "volatility_126d_rank"].tolist()
    second = built.loc[built["date"] == "2024-01-03", "volatility_126d_rank"].tolist()
    assert first == pytest.approx([1 / 3, 2 / 3, 1.0])
    assert second == pytest.approx([1.0, 2 / 3, 1 / 3])
    # Rank is invariant to a monotone clip, so winsorization cannot change it.
    assert clipped["volatility_126d"] >= 0


def test_interaction_is_zero_outside_the_regime_and_signed_inside_it() -> None:
    registry = load_feature_registry(REGISTRY_PATH)
    spec = next(
        spec
        for spec in registry.kept()
        if spec.name == "momentum_126d_rank_x_tight_conditions"
    )
    frame = pd.DataFrame(
        {
            "ticker": ["XLB", "XLK", "XLU", "XLV"],
            "date": pd.to_datetime(["2024-01-02"] * 4),
            "momentum_126d_rank": [0.25, 0.75, 0.25, 0.75],
            "regime_tight_financial_conditions_asof": pd.array(
                [0, 0, 1, 1], dtype="Int8"
            ),
        }
    )

    built = _add_interaction_features(frame.copy(), (spec,))

    values = built["momentum_126d_rank_x_tight_conditions"].tolist()
    assert values[:2] == pytest.approx([0.0, 0.0])
    assert values[2] == pytest.approx(-0.25)
    assert values[3] == pytest.approx(0.25)


def test_missing_interaction_input_is_an_error() -> None:
    registry = load_feature_registry(REGISTRY_PATH)
    spec = next(
        spec
        for spec in registry.kept()
        if spec.name == "momentum_126d_rank_x_tight_conditions"
    )
    frame = pd.DataFrame({"ticker": ["XLB"], "date": pd.to_datetime(["2024-01-02"])})

    with pytest.raises(ValueError, match="missing interaction inputs"):
        _add_interaction_features(frame, (spec,))


def test_feature_matrix_ready_requires_every_named_column() -> None:
    frame = pd.DataFrame(
        {
            "feature_ready": pd.array([True, True, False, True], dtype="boolean"),
            "a_rank": [0.1, np.nan, 0.3, 0.4],
            "b_rank": [0.5, 0.6, 0.7, 0.8],
        }
    )

    ready = feature_matrix_ready(frame, ["a_rank", "b_rank"])

    assert ready.tolist() == [True, False, False, True]


# ---------------------------------------------------------------------------
# Causality
# ---------------------------------------------------------------------------


def test_features_are_unchanged_when_future_dates_are_truncated() -> None:
    """The strongest available causality check.

    Recomputing every feature on a panel that has been cut off at an earlier date
    must reproduce the original values exactly for the dates both runs share. Any
    forward shift, centred window, or full-sample fit would break this.
    """
    frame = _synthetic_frame()
    full = _build_blocks(frame)

    cutoff = frame["date"].sort_values().unique()[-40]
    truncated = _build_blocks(frame.loc[frame["date"] <= cutoff].copy())

    feature_columns = [
        "momentum_252_21d",
        "momentum_acceleration_21_126d",
        "distance_from_252d_high",
        "volatility_126d",
        "volatility_ratio_21_126d",
        "downside_volatility_63d",
        "vol_scaled_momentum_126d",
        "market_beta_252d",
        "idiosyncratic_volatility_252d",
        "bab_shrunk_beta",
        "beta_dgs10_change_126d",
        "beta_nfci_change_126d",
        "beta_oil_return_126d",
        "beta_usd_return_126d",
        "pca_loading_pc1_252d",
        "pca_loading_pc2_252d",
        "pca_loading_pc3_252d",
    ]
    keys = ["ticker", "date"]
    left = (
        full.loc[full["date"] <= cutoff, keys + feature_columns]
        .sort_values(keys)
        .reset_index(drop=True)
    )
    right = truncated[keys + feature_columns].sort_values(keys).reset_index(drop=True)

    assert left["pca_loading_pc1_252d"].notna().any(), "the check needs live PCA values"
    pd.testing.assert_frame_equal(left, right, check_exact=False, rtol=1e-9)


def test_pca_loadings_use_only_trailing_windows() -> None:
    frame = _synthetic_frame()
    full = _pca_loadings(frame)

    cutoff = frame["date"].sort_values().unique()[-60]
    truncated = _pca_loadings(frame.loc[frame["date"] <= cutoff].copy())

    keys = ["date", "ticker"]
    columns = keys + [f"pca_loading_pc{index}_252d" for index in (1, 2, 3)]
    left = (
        full.loc[full["date"] <= cutoff, columns].sort_values(keys).reset_index(drop=True)
    )
    right = truncated[columns].sort_values(keys).reset_index(drop=True)

    pd.testing.assert_frame_equal(left, right, check_exact=False, rtol=1e-9)


def test_unsorted_frames_are_rejected() -> None:
    frame = _synthetic_frame(periods=30).sort_values(["date", "ticker"])

    with pytest.raises(ValueError, match="ticker-then-date sorted"):
        _require_panel_sorted(frame)


def test_module_contains_no_forward_looking_pandas_patterns() -> None:
    """Guards the two patterns from the Day 3 look-ahead slide."""
    source = FEATURES_SOURCE.read_text(encoding="utf-8")
    code_lines = [
        line
        for line in source.splitlines()
        if not line.lstrip().startswith("#") and "never shifts" not in line
    ]
    code = "\n".join(code_lines)

    assert "center=True" not in code
    assert ".shift(-" not in code
    assert "shift(-" not in code


def test_snapshot_id_is_read_from_the_panel_filename() -> None:
    path = Path("data/processed/analysis_panel_20260728T231348Z_3e20edfcadc8.parquet")

    assert _snapshot_id_from_panel(path) == "20260728T231348Z"

    with pytest.raises(ValueError, match="Cannot read a snapshot id"):
        _snapshot_id_from_panel(Path("panel.parquet"))
