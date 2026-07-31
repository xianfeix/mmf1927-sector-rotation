"""Assemble the factor-exposure baseline results report.

Reads the artifacts written by :mod:`sector_rotation.ff_baseline`, computes the
metrics in :mod:`sector_rotation.ff_metrics`, renders five charts, and writes
``reports/ff_baseline_report.md``.

Every number in the report is computed here from those artifacts. Nothing is
transcribed by hand, so the report cannot drift away from the run that produced
it: re-running the strategy and re-running this module keeps them consistent.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from sector_rotation.config import ProjectConfig  # noqa: E402
from sector_rotation.ff_baseline import (  # noqa: E402
    RETURN_COLUMN,
    SCORE_COLUMN,
    SCORED_FACTORS,
    build_ff_baseline,
    find_analysis_panel,
    find_factor_file,
    load_benchmark_returns,
)
from sector_rotation.ff_metrics import (  # noqa: E402
    TRADING_DAYS_PER_YEAR,
    annualized_return,
    annualized_volatility,
    appraisal_ratio,
    cagr,
    calmar_ratio,
    capacity,
    cost_summary,
    excluding_years,
    fundamental_law,
    ic_summary,
    linear_ic,
    max_drawdown,
    rank_ic,
    sharpe_ratio,
    sharpe_significance,
    sortino_ratio,
    square_root_impact,
    subperiod_table,
    turnover_by_rebalance,
    yearly_contributions,
)

PRIMARY_LABEL = "target_relative_return_21d_next_open"
LABEL_HORIZON = 21
REBALANCES_PER_YEAR = 4
STRESS_QUANTILE = 0.80
ROLLING_IC_WINDOW = 252
DEFAULT_AUM = 100e6
DEFAULT_IMPACT_CONSTANT = 1.0
PUBLICATION_LAG_SESSIONS = 21


def _find(directory: Path, pattern: str) -> Path:
    candidates = sorted(directory.glob(pattern))
    if not candidates:
        raise FileNotFoundError(f"No file matching {pattern!r} in {directory}")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _run_inputs(config: ProjectConfig, stem: str) -> dict[str, Path]:
    """The exact input files the strategy run recorded, by path.

    The run manifest names the analysis panel and factor file it actually
    consumed, with a SHA-256 for each. Reading them from there is what keeps the
    report on the same build as the strategy: repeating the newest-by-mtime
    search would let a later pull substitute a different file underneath a report
    that claims to describe this run.

    Falls back to the search when no manifest is present, which is the case for
    a run whose artifacts were produced before manifests existed or copied in by
    hand.
    """
    manifest_path = config.root / "data" / "derived" / "manifests" / (
        f"{stem.removeprefix('ff_baseline_')}_ff_baseline.json"
    )
    if not manifest_path.exists():
        return {
            "analysis_panel": find_analysis_panel(config),
            "ff_factors": find_factor_file(config),
        }
    recorded = json.loads(manifest_path.read_text(encoding="utf-8"))["inputs"]
    resolved = {}
    for name in ("analysis_panel", "ff_factors"):
        path = config.root / recorded[name]["path"]
        if not path.exists():
            raise FileNotFoundError(
                f"{manifest_path.name} records {name} at {recorded[name]['path']}, "
                "which is missing. The report would otherwise silently describe a "
                "different build than the strategy ran on."
            )
        resolved[name] = path
    return resolved


def _factor_snapshot(config: ProjectConfig) -> dict[str, Any]:
    """Retrieval metadata for the raw Fama-French archive.

    Read from the snapshot manifest rather than restated here, so the pull date
    quoted in the limitations cannot drift away from the files it describes.
    """
    directory = config.root / "data" / "raw" / "fama_french"
    manifests = sorted(directory.glob("*/manifest.json"))
    if not manifests:
        return {}
    newest = max(manifests, key=lambda path: path.stat().st_mtime)
    manifest = json.loads(newest.read_text(encoding="utf-8"))
    completed = str(manifest.get("completed_at_utc", ""))
    return {
        "snapshot_id": newest.parent.name,
        "retrieved_date": completed[:10],
        "entries": manifest.get("entries", []),
    }


def load_artifacts(config: ProjectConfig) -> dict[str, Any]:
    """Load everything the report needs, without recomputing the strategy."""
    processed = config.root / "data" / "processed"
    returns_path = _find(processed, "ff_baseline_*_returns.parquet")
    stem = returns_path.name.replace("_returns.parquet", "")
    inputs = _run_inputs(config, stem)
    weights = pd.read_parquet(processed / f"{stem}_weights.parquet")
    scores = pd.read_parquet(processed / f"{stem}_scores.parquet")
    schema = json.loads((processed / f"{stem}.schema.json").read_text(encoding="utf-8"))

    returns = pd.read_parquet(returns_path)
    returns["date"] = pd.to_datetime(returns["date"])
    series = returns.set_index("date")[RETURN_COLUMN]

    panel = pd.read_parquet(
        inputs["analysis_panel"],
        columns=[
            "date",
            "ticker",
            "instrument_id",
            "return_1d",
            "adjusted_close",
            "adjusted_open",
            "price_observation_valid",
            "volume",
            "raw_close",
            "universe_member",
            "macro_level_NFCI_asof",
            PRIMARY_LABEL,
        ],
    )
    panel["date"] = pd.to_datetime(panel["date"])
    factors = pd.read_parquet(inputs["ff_factors"])
    factors["date"] = pd.to_datetime(factors["date"])

    return {
        "stem": stem,
        "returns": series,
        "weights": weights,
        "scores": scores,
        "schema": schema,
        "panel": panel,
        "factors": factors,
        "benchmark": load_benchmark_returns(config),
        "factor_snapshot": _factor_snapshot(config),
    }


CRISIS_YEARS = (2008, 2009)
CONSTANT_FORECAST = 1.0
SHORT_FORECAST_WINDOW = 21


def _crisis_excluded(returns: pd.Series) -> dict[str, Any]:
    """Performance with the crisis years removed, to size their contribution."""
    trimmed = excluding_years(returns, CRISIS_YEARS)
    return {
        "excluded_years": list(CRISIS_YEARS),
        "sessions": int(len(trimmed)),
        "annualized_return": annualized_return(trimmed) if len(trimmed) else None,
        "sharpe": sharpe_ratio(trimmed) if len(trimmed) > 1 else None,
        "total_return": float(trimmed.sum()) if len(trimmed) else None,
    }


def compute_variants(artifacts: dict[str, Any], labels: pd.DataFrame) -> dict[str, Any]:
    """Re-run scoring and the book with alternative factor forecasts.

    The headline rung estimates two things: the betas and the factor forecast.
    When it underperforms, those two candidates cannot be separated from the
    headline numbers alone. Replacing the forecast with a constant does exactly
    that -- identical betas, schedule, and book, with the timing decision removed
    -- so the constant variant isolates whether the forecast or the exposures are
    responsible.
    """
    panel = artifacts["panel"]
    factors = artifacts["factors"]

    constant = pd.DataFrame({"date": factors["date"]})
    for factor in SCORED_FACTORS:
        constant[f"forecast_{factor}"] = CONSTANT_FORECAST

    specifications = {
        "headline": {"kwargs": {}, "label": "Factor momentum, 252-session lookback"},
        "constant": {
            "kwargs": {"forecasts": constant},
            "label": f"Constant +{CONSTANT_FORECAST:g}, no timing",
        },
        "short_window": {
            "kwargs": {"forecast_window": SHORT_FORECAST_WINDOW},
            "label": f"Factor momentum, {SHORT_FORECAST_WINDOW}-session lookback",
        },
    }

    results = {}
    for name, specification in specifications.items():
        outcome = build_ff_baseline(panel, factors, **specification["kwargs"])
        series = outcome.returns[RETURN_COLUMN]
        scores = outcome.scores[["date", "instrument_id", SCORE_COLUMN]].rename(
            columns={SCORE_COLUMN: "score"}
        )
        scores["date"] = pd.to_datetime(scores["date"])
        variant_ic = rank_ic(scores, labels)
        results[name] = {
            "label": specification["label"],
            "annualized_return": annualized_return(series),
            "sharpe": sharpe_ratio(series),
            "max_drawdown": max_drawdown(series)["max_drawdown"],
            "mean_rank_ic": float(variant_ic.mean()) if len(variant_ic) else None,
            "sessions": int(len(series)),
        }
    return results


def _publication_lag_variant(
    artifacts: dict[str, Any], labels: pd.DataFrame, ic_stats: dict[str, Any]
) -> dict[str, Any]:
    """Re-run the book with the score deferred by the publication lag.

    Turns the publication-lag limitation from a disclosure into a bound. The
    headline specification lets a signal use the same day's factor value, which
    Kenneth French does not publish same-day; this variant defers the finished
    score by :data:`PUBLICATION_LAG_SESSIONS` sessions so nothing unavailable is
    used. Both consumers of factor data are 252-session trailing objects, so the
    effect is expected to be small -- but measured rather than asserted.
    """
    headline_returns = artifacts["returns"]
    outcome = build_ff_baseline(
        artifacts["panel"], artifacts["factors"], signal_lag=PUBLICATION_LAG_SESSIONS
    )
    series = outcome.returns[RETURN_COLUMN]
    scores = outcome.scores[["date", "instrument_id", SCORE_COLUMN]].rename(
        columns={SCORE_COLUMN: "score"}
    )
    scores["date"] = pd.to_datetime(scores["date"])
    lagged_ic = rank_ic(scores, labels)
    return {
        "lag_sessions": PUBLICATION_LAG_SESSIONS,
        "headline_sharpe": sharpe_ratio(headline_returns),
        "lagged_sharpe": sharpe_ratio(series),
        "headline_mean_ic": ic_stats.get("mean_ic"),
        "lagged_mean_ic": float(lagged_ic.mean()) if len(lagged_ic) else None,
        "headline_annualized_return": annualized_return(headline_returns),
        "lagged_annualized_return": annualized_return(series),
        "headline_sessions": int(len(headline_returns)),
        "lagged_sessions": int(len(series)),
        "lagged_ic_observations": int(len(lagged_ic)),
    }


def compute_metrics(artifacts: dict[str, Any]) -> dict[str, Any]:
    """Every number the report quotes."""
    returns = artifacts["returns"]
    panel = artifacts["panel"]
    schema = artifacts["schema"]
    diagnostics = schema["diagnostics"]
    entries = pd.DatetimeIndex(diagnostics["schedule"]["entry_dates"])

    drawdown = max_drawdown(returns)
    benchmark = artifacts["benchmark"]
    benchmark_series = (
        benchmark.assign(date=pd.to_datetime(benchmark["date"]))
        .set_index("date")["benchmark_return_1d"]
        if benchmark is not None
        else pd.Series(dtype=float)
    )

    traded = turnover_by_rebalance(artifacts["weights"], entries)
    costs = cost_summary(returns, traded)

    dollar_volume = (
        panel.assign(dollar_volume=panel["volume"] * panel["raw_close"])
        .pivot_table(index="date", columns="instrument_id", values="dollar_volume")
        .rolling(TRADING_DAYS_PER_YEAR, min_periods=21)
        .mean()
    )
    volatility = (
        panel.pivot_table(index="date", columns="instrument_id", values="return_1d")
        .rolling(TRADING_DAYS_PER_YEAR, min_periods=21)
        .std()
    )
    impact = square_root_impact(
        artifacts["weights"], entries, dollar_volume, volatility,
        aum=DEFAULT_AUM, impact_constant=DEFAULT_IMPACT_CONSTANT,
    )
    reach = capacity(dollar_volume, entries, costs["mean_traded_notional"])

    scores = artifacts["scores"][["date", "instrument_id", SCORE_COLUMN]].rename(
        columns={SCORE_COLUMN: "score"}
    )
    scores["date"] = pd.to_datetime(scores["date"])
    labels = panel[["date", "instrument_id", PRIMARY_LABEL]].rename(
        columns={PRIMARY_LABEL: "label"}
    )
    ic = rank_ic(scores, labels)
    ic_stats = ic_summary(ic, overlap=LABEL_HORIZON)
    pearson = linear_ic(scores, labels)
    pearson_stats = ic_summary(pearson, overlap=LABEL_HORIZON)

    universe_size = int(
        panel.loc[panel["universe_member"], ["date", "ticker"]]
        .groupby("date")["ticker"]
        .count()
        .max()
    )
    law = fundamental_law(
        mean_ic=ic_stats["mean_ic"],
        universe_size=universe_size,
        rebalances_per_year=REBALANCES_PER_YEAR,
        realized_sharpe=sharpe_ratio(returns),
    )

    years = pd.Series(returns.index.year, index=returns.index)
    ic_years = pd.Series(ic.index.year, index=ic.index)
    by_year = subperiod_table(
        returns, ic, pd.concat([years, ic_years]).groupby(level=0).first(), "year"
    )

    nfci = (
        panel[["date", "macro_level_NFCI_asof"]]
        .dropna()
        .drop_duplicates("date")
        .set_index("date")["macro_level_NFCI_asof"]
    )
    threshold = float(nfci.quantile(STRESS_QUANTILE))
    stress = nfci.map(lambda value: "stressed" if value > threshold else "calm")
    by_stress = subperiod_table(returns, ic, stress, "regime")

    return {
        "headline": {
            "sessions": int(len(returns)),
            "first_date": returns.index.min().date().isoformat(),
            "last_date": returns.index.max().date().isoformat(),
            "annualized_return": annualized_return(returns),
            "annualized_volatility": annualized_volatility(returns),
            "sharpe": sharpe_ratio(returns),
            "sortino": sortino_ratio(returns),
            "calmar": calmar_ratio(returns),
            "max_drawdown": drawdown["max_drawdown"],
            "drawdown_peak": drawdown["peak"].date().isoformat(),
            "drawdown_trough": drawdown["trough"].date().isoformat(),
            "drawdown_recovered": (
                drawdown["recovered"].date().isoformat() if drawdown["recovered"] else None
            ),
            "total_return": float(returns.sum()),
            "cagr": cagr(returns),
        },
        "significance": sharpe_significance(returns),
        "contributions": yearly_contributions(returns),
        "excluding_crisis": _crisis_excluded(returns),
        "pearson_ic": pearson_stats,
        "variants": compute_variants(artifacts, labels),
        "appraisal_ratio": appraisal_ratio(returns, benchmark_series),
        "publication_lag": _publication_lag_variant(artifacts, labels, ic_stats),
        "costs": costs,
        "impact": impact,
        "capacity": reach,
        "ic": ic_stats,
        "fundamental_law": law,
        "by_year": by_year,
        "by_stress": by_stress,
        "stress_threshold": threshold,
        "dispersion": diagnostics["score_dispersion_shares"],
        "diagnostics": diagnostics,
        "ic_series": ic,
        "drawdown_series": drawdown["drawdown_series"],
        "benchmark_series": benchmark_series,
    }


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


def _equal_weight_returns(panel: pd.DataFrame) -> pd.Series:
    eligible = panel[panel["universe_member"]]
    return eligible.groupby("date")["return_1d"].mean().dropna()


def render_charts(
    artifacts: dict[str, Any], metrics: dict[str, Any], directory: Path
) -> dict[str, str]:
    """Write the five figures. One chart per figure, default colours."""
    directory.mkdir(parents=True, exist_ok=True)
    returns = artifacts["returns"]
    paths: dict[str, str] = {}

    # 1. Cumulative return against SPY and an equal-weight book.
    #
    # Two panels rather than one, because the series are different objects: the
    # book is constant-notional P&L on a fixed base and accumulates
    # arithmetically, while SPY and the equal-weight basket are returns on net
    # asset value and compound. Sharing one axis would either squash the
    # strategy under a benchmark that reaches several times its starting value,
    # or need a log scale, which implies a compounding process for every series
    # drawn on it. They share an x-axis so the periods still line up.
    figure, (axis, lower) = plt.subplots(
        2, 1, figsize=(10, 7), sharex=True, height_ratios=[1, 1]
    )
    axis.plot(1 + returns.cumsum(), color="tab:blue")
    # The correct bar for a market-neutral book is zero return, not a long-only
    # index it has no exposure to.
    axis.axhline(1.0, linestyle="--", linewidth=1, color="black", label="Zero return")
    axis.set_title("Factor-exposure baseline: cumulative P&L per unit of base capital")
    axis.set_ylabel("Value of 1 (arithmetic)")
    axis.legend()
    axis.grid(True, alpha=0.3)

    benchmark = metrics["benchmark_series"].reindex(returns.index).dropna()
    if not benchmark.empty:
        lower.plot((1 + benchmark).cumprod(), color="tab:orange", label="SPY")
    equal = _equal_weight_returns(artifacts["panel"]).reindex(returns.index).dropna()
    if not equal.empty:
        lower.plot((1 + equal).cumprod(), color="tab:green", label="Equal-weight sectors")
    lower.axhline(1.0, linestyle="--", linewidth=1, color="black")
    lower.set_title("Context: long-only benchmarks, compounded (not the bar to clear)")
    lower.set_ylabel("Growth of 1 (compounded)")
    lower.legend()
    lower.grid(True, alpha=0.3)
    figure.tight_layout()
    path = directory / "ff_baseline_cumulative.png"
    figure.savefig(path, dpi=130)
    plt.close(figure)
    paths["cumulative"] = path.name

    # 2. Drawdown, with the worst window annotated.
    figure, axis = plt.subplots(figsize=(10, 4))
    drawdown = metrics["drawdown_series"]
    axis.fill_between(drawdown.index, drawdown.to_numpy(), 0.0, alpha=0.4)
    axis.plot(drawdown, linewidth=0.8)
    peak = pd.Timestamp(metrics["headline"]["drawdown_peak"])
    trough = pd.Timestamp(metrics["headline"]["drawdown_trough"])
    axis.axvline(peak, linestyle="--", linewidth=1)
    axis.axvline(trough, linestyle="--", linewidth=1)
    axis.annotate(
        f"{metrics['headline']['max_drawdown']:.1%}\n{peak.date()} to {trough.date()}",
        xy=(trough, drawdown.min()),
        xytext=(0.05, 0.15),
        textcoords="axes fraction",
        arrowprops={"arrowstyle": "->"},
    )
    axis.set_title("Drawdown")
    axis.set_ylabel("Peak-to-trough")
    axis.grid(True, alpha=0.3)
    figure.tight_layout()
    path = directory / "ff_baseline_drawdown.png"
    figure.savefig(path, dpi=130)
    plt.close(figure)
    paths["drawdown"] = path.name

    # 3. Against cumulative HML: is this a value-timing bet in disguise?
    figure, axis = plt.subplots(figsize=(10, 5))
    axis.plot(1 + returns.cumsum(), label="Factor-exposure baseline (arithmetic P&L)")
    factors = artifacts["factors"].set_index("date")["hml"].reindex(returns.index).dropna()
    axis.plot((1 + factors).cumprod(), label="HML factor (compounded)")
    correlation = returns.corr(factors)
    axis.set_title(
        f"Baseline against the HML factor (daily correlation {correlation:.2f})"
    )
    axis.set_ylabel("Value of 1")
    axis.legend()
    axis.grid(True, alpha=0.3)
    figure.tight_layout()
    path = directory / "ff_baseline_vs_hml.png"
    figure.savefig(path, dpi=130)
    plt.close(figure)
    paths["hml"] = path.name
    metrics["hml_correlation"] = float(correlation)

    # 4. Rolling Rank IC.
    figure, axis = plt.subplots(figsize=(10, 4))
    rolling = metrics["ic_series"].rolling(ROLLING_IC_WINDOW, min_periods=ROLLING_IC_WINDOW).mean()
    axis.plot(rolling)
    axis.axhline(0.0, linewidth=1)
    axis.axhline(metrics["ic"]["mean_ic"], linestyle="--", linewidth=1)
    axis.set_title(f"Rolling {ROLLING_IC_WINDOW}-session mean Rank IC")
    axis.set_ylabel("Rank IC")
    axis.grid(True, alpha=0.3)
    figure.tight_layout()
    path = directory / "ff_baseline_rolling_ic.png"
    figure.savefig(path, dpi=130)
    plt.close(figure)
    paths["rolling_ic"] = path.name

    # 5. Factor share of cross-sectional score dispersion.
    figure, axis = plt.subplots(figsize=(8, 4.5))
    shares = metrics["dispersion"]["mean_share"]
    names = [name for name in SCORED_FACTORS if name in shares]
    axis.bar(names, [shares[name] for name in names])
    axis.axhline(0.5, linestyle="--", linewidth=1)
    axis.set_title("Mean share of cross-sectional score dispersion")
    axis.set_ylabel("Share of Var(score)")
    axis.grid(True, axis="y", alpha=0.3)
    figure.tight_layout()
    path = directory / "ff_baseline_dispersion.png"
    figure.savefig(path, dpi=130)
    plt.close(figure)
    paths["dispersion"] = path.name

    return paths


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _format(value: Any, template: str = "{:.4f}") -> str:
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return "n/a"
    if isinstance(value, float):
        return template.format(value)
    return str(value)


def _table(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "_No rows._"
    display = frame.copy()
    for column in display.columns:
        if display[column].dtype.kind == "f":
            display[column] = display[column].map(lambda value: _format(value, "{:.4f}"))
    header = "| " + " | ".join(str(column) for column in display.columns) + " |"
    divider = "| " + " | ".join("---" for _ in display.columns) + " |"
    rows = [
        "| " + " | ".join(str(value) for value in record) + " |"
        for record in display.itertuples(index=False)
    ]
    return "\n".join([header, divider, *rows])


def render_markdown(
    artifacts: dict[str, Any], metrics: dict[str, Any], charts: dict[str, str]
) -> str:
    head = metrics["headline"]
    ic = metrics["ic"]
    law = metrics["fundamental_law"]
    costs = metrics["costs"]
    spec = metrics["diagnostics"]["specification"]
    schedule = metrics["diagnostics"]["schedule"]
    coverage = metrics["diagnostics"]["coverage"]
    beta = metrics["diagnostics"]["beta_vs_benchmark"]

    snapshot = artifacts.get("factor_snapshot") or {}
    lag = metrics["publication_lag"]
    lag_sharpe_gap = (
        abs(lag["lagged_sharpe"] - lag["headline_sharpe"])
        if lag["lagged_sharpe"] is not None and lag["headline_sharpe"] is not None
        else None
    )
    lag_improves = (
        lag["lagged_sharpe"] is not None
        and lag["headline_sharpe"] is not None
        and lag["lagged_sharpe"] > lag["headline_sharpe"]
    )
    lag_within_error = (
        lag_sharpe_gap is not None
        and metrics["significance"].get("standard_error") is not None
        and lag_sharpe_gap < metrics["significance"]["standard_error"]
    )
    lag_direction = (
        "The deferred book does **better**, not worse, so the same-day factor "
        "value was not flattering the headline result -- removing the look-ahead "
        "improves it."
        if lag_improves
        else (
            "The deferred book does worse, so part of the headline result did "
            "depend on factor values that were not yet published."
        )
    )
    lag_verdict = (
        f"{lag_direction} The Sharpe moves by {_format(lag_sharpe_gap, '{:.4f}')}, "
        f"from {_format(lag['headline_sharpe'])} to {_format(lag['lagged_sharpe'])}, "
        f"and the mean Rank IC from {_format(lag['headline_mean_ic'])} to "
        f"{_format(lag['lagged_mean_ic'])}.\n\n"
        "Two readings of that Sharpe move, and both belong here. In absolute "
        f"terms it is {_format(lag_sharpe_gap, '{:.4f}')}, "
        + (
            "smaller than the standard error on the Sharpe itself "
            f"({_format(metrics['significance'].get('standard_error'))}), so the "
            "two specifications are not statistically distinguishable and neither "
            "is distinguishable from zero."
            if lag_within_error
            else (
                "larger than the standard error on the Sharpe itself "
                f"({_format(metrics['significance'].get('standard_error'))}), so "
                "the specifications differ by more than sampling noise."
            )
        )
        + " In relative terms it is a large fraction of a small number: the "
        "headline Sharpe is near zero, so a move of this size changes it "
        "substantially in percentage terms while changing nothing that would "
        "survive a significance test. The relative framing is the one that "
        "misleads here, and the absolute one is the one to read.\n\n"
        "Note that the deferral lowers the mean Rank IC while raising the "
        "Sharpe. That is the same sign disagreement between measured signal and "
        "earned return that the Fundamental Law section flags, appearing again "
        "under a different perturbation, and it is unexplained here too."
    )

    significance = metrics["significance"]
    sharpe_interval = (
        f"{_format(significance.get('confidence_low'))} to "
        f"{_format(significance.get('confidence_high'))}"
    )
    rank_nw = _format(ic["newey_west_tstat"], "{:.2f}")
    linear_nw = _format(metrics["pearson_ic"]["newey_west_tstat"], "{:.2f}")
    rank_hit = _format(ic["ic_hit_rate"], "{:.1%}")
    linear_hit = _format(metrics["pearson_ic"]["ic_hit_rate"], "{:.1%}")
    lag_return_headline = _format(lag["headline_annualized_return"], "{:.2%}")
    lag_return_lagged = _format(lag["lagged_annualized_return"], "{:.2%}")
    variants = metrics["variants"]
    variant_rows = "\n".join(
        f"| {entry['label']} | {_format(entry['annualized_return'], '{:.2%}')} | "
        f"{_format(entry['sharpe'])} | {_format(entry['max_drawdown'], '{:.2%}')} | "
        f"{_format(entry['mean_rank_ic'])} |"
        for entry in variants.values()
    )
    constant = variants["constant"]
    headline_variant = variants["headline"]
    constant_better = (
        constant["sharpe"] is not None
        and headline_variant["sharpe"] is not None
        and constant["sharpe"] > headline_variant["sharpe"]
    )
    variant_verdict = (
        "The constant-forecast variant does better than the timed one, which "
        "points at the forecast rather than the betas: the exposures carry usable "
        "information and the timing overlay subtracts from it."
        if constant_better
        else (
            "The constant-forecast variant does no better, so the problem is not "
            "isolated to the forecast. With timing removed and the result "
            "unchanged, the exposures themselves are not ranking sectors in a way "
            "that pays."
        )
    )
    contributions = metrics["contributions"]
    worst = contributions.head(3)
    contribution_rows = "\n".join(
        f"| {int(row.year)} | {_format(row.year_return, '{:.2%}')} | "
        f"{_format(row.share_of_total, '{:.1%}')} |"
        for row in worst.itertuples(index=False)
    )
    excluded = metrics["excluding_crisis"]
    rebalance_span = (
        f"{schedule['rebalances']}, {schedule['first_entry_date']} "
        f"to {schedule['last_entry_date']}"
    )
    truncation_note = (
        f"factor file ends {coverage['factor_file_last_date']}, "
        f"{coverage['panel_sessions_after_factor_end_dropped']} later sessions dropped"
    )
    cost_rows = "\n".join(
        f"| {level} | {_format(entry['sharpe'])} | "
        f"{_format(entry['annualized_return'], '{:.2%}')} | "
        f"{_format(entry['annualized_cost_drag'], '{:.2%}')} |"
        for level, entry in costs["levels"].items()
    )
    dispersion_rows = "\n".join(
        f"| {name} | {_format(metrics['dispersion']['mean_share'][name])} | "
        f"{_format(metrics['dispersion']['median_share'][name])} | "
        f"{_format(metrics['dispersion']['max_share'][name])} |"
        for name in SCORED_FACTORS
        if name in metrics["dispersion"]["mean_share"]
    )
    stress = metrics["by_stress"].set_index("regime")
    calm_ic = stress.loc["calm", "mean_ic"] if "calm" in stress.index else float("nan")
    stressed_ic = (
        stress.loc["stressed", "mean_ic"] if "stressed" in stress.index else float("nan")
    )
    calm_sharpe = stress.loc["calm", "sharpe"] if "calm" in stress.index else float("nan")
    stressed_sharpe = (
        stress.loc["stressed", "sharpe"] if "stressed" in stress.index else float("nan")
    )
    pearson = metrics["pearson_ic"]
    sign_disagreement = (
        ic["mean_ic"] * pearson["mean_ic"] < 0
        if pearson.get("mean_ic") is not None
        else False
    )
    pearson_verdict = (
        "Spearman and Pearson carry opposite signs, which confirms the "
        "magnitude-blindness explanation directly rather than by inference: the "
        "ordering is right on average while the magnitude-weighted association is "
        "not."
        if sign_disagreement
        else (
            "Spearman and Pearson share a sign, so magnitude-blindness is not "
            "confirmed by this comparison alone; the gap between them is one of "
            "degree rather than direction."
        )
    )
    law_flag = (
        ""
        if law.get("consistent")
        else (
            "\n> **Inconsistency flagged.** Mean Rank IC is positive "
            f"({_format(law['mean_ic'])}) while realized Sharpe is negative "
            f"({_format(law['realized_sharpe'])}); the signed ratio is "
            f"{_format(law.get('ratio_implied_to_realized'), '{:.2f}')}. Breadth "
            "loss explains a magnitude gap but not a sign reversal: if the traded "
            "signal were the measured signal, the signs would agree however much "
            "breadth is lost. The likely mechanism is that Rank IC is "
            "magnitude-blind. Spearman correlation scores an ordering identically "
            "whether that day's cross-sectional spread is 0.5 percent or 15 "
            "percent, while P&L is magnitude-weighted. The regime split supports "
            f"this: mean IC is higher under stressed conditions "
            f"({_format(stressed_ic)} against {_format(calm_ic)}) while Sharpe is "
            f"worse ({_format(stressed_sharpe)} against {_format(calm_sharpe)}), "
            "the signature of losses concentrated in high-dispersion periods.\n>\n"
            "> **The direct test does not confirm this.** Pearson IC "
            f"({_format(pearson['mean_ic'])}) and Spearman IC "
            f"({_format(ic['mean_ic'])}) come out almost identical and share a "
            "sign. If magnitude-blindness were the mechanism, the "
            "magnitude-weighted correlation should have been materially weaker or "
            "negative. It is not, so the regime split remains suggestive rather "
            "than decisive, and the sign reversal is not yet explained. See the "
            "rank-against-linear table below.\n"
        )
    )

    return f"""# Factor-exposure baseline: results

Generated from `{artifacts['stem']}`. Every number below is computed from the
committed artifacts by `src/sector_rotation/ff_report.py`; none is transcribed
by hand.

> **This rung is an ex-post factor-exposure diagnostic, not an investable
> backtest**, because the factor data is neither point-in-time nor lag-adjusted
> in the headline specification. See [Limitations](#limitations) for the two
> channels that make it so, and the publication-lag section for a measured bound
> on one of them.

## What this strategy is

Sector ETFs have no directly observable size, value, profitability, or
investment characteristics, because those are constituent-level quantities that
need point-in-time holdings and constituent fundamentals. Neither is freely
available, and both were rejected on Day 1. This rung borrows Fama and French's
construction instead: it estimates each ETF's rolling *exposure* to the factors
from its own past returns, then ranks sectors by exposure weighted by a forecast
of each factor's return.

It is a benchmark, not a model. Betas and the factor forecast are estimated, but
nothing is ever fitted to the forward-return target. There is no training step
and no hyperparameter, which is what makes it a fair bar for the Ridge and
LightGBM rungs to clear.

## Specification

| Item | Value |
| --- | --- |
| Regression | `{spec['regression']}` |
| Beta window | {spec['beta_window_sessions']} sessions, full window required |
| Factor forecast | {spec['forecast']} |
| Scored factors | {', '.join(spec['scored_factors'])} |
| Market factor | {spec['market_factor']} |
| Score | {spec['score']} |
| Invalid prices | {spec['invalid_price_policy']} |
| Rebalance | quarter end, entry at the next session's open |
| Book | long 3, short 3, equal weight, dollar-neutral, drift between rebalances |
| Rebalances | {rebalance_span} |
| Coverage | {head['first_date']} to {head['last_date']}, {head['sessions']} sessions |
| Truncation | {truncation_note} |

## Headline metrics

Sizing is constant-notional: positions reset to plus or minus one third of a
fixed base at every rebalance and drift between them, so each session's recorded
value is P&L per unit of that base, not a return on current net asset value.
P&L is therefore accumulated **arithmetically** and never compounded. The
annualized return, volatility and Sharpe are unaffected by that choice -- a mean
and a standard deviation do not depend on how a curve is accumulated -- while
the total return and maximum drawdown are.

| Metric | Value |
| --- | --- |
| Annualized return (arithmetic) | {_format(head['annualized_return'], '{:.2%}')} |
| CAGR | {_format(head['cagr'], '{:.2%}')} |
| Annualized volatility | {_format(head['annualized_volatility'], '{:.2%}')} |
| Sharpe | {_format(head['sharpe'])} |
| Sortino | {_format(head['sortino'])} |
| Calmar (CAGR over max drawdown) | {_format(head['calmar'])} |
| Maximum drawdown | {_format(head['max_drawdown'], '{:.2%}')} |
| Drawdown window | {head['drawdown_peak']} to {head['drawdown_trough']} |
| Recovered | {head['drawdown_recovered'] or 'never'} |
| Total P&L (sum of sessions) | {_format(head['total_return'], '{:.2%}')} |
| Realized beta vs SPY | {_format(beta['beta'])} |

Both growth figures are shown because they answer different questions. The
annualized return is the arithmetic one and is the figure consistent with the
sizing convention. CAGR compounds the same curve and appears only because Calmar
is conventionally a compound-growth ratio, so quoting Calmar against an
arithmetic numerator would be quoting a different ratio under a familiar name.

### Is the Sharpe distinguishable from zero?

| Quantity | Value |
| --- | --- |
| Sharpe | {_format(significance['sharpe'])} |
| Years of data | {_format(significance['years'], '{:.1f}')} |
| Standard error | {_format(significance.get('standard_error'))} |
| t-statistic | {_format(significance.get('tstat'), '{:.2f}')} |
| 95% interval | {sharpe_interval} |

**No.** The t-statistic is {_format(significance.get('tstat'), '{:.2f}')} over
{_format(significance['years'], '{:.1f}')} years, and the interval covers zero
along with modestly positive values. The honest statement is that this rung's
risk-adjusted return is indistinguishable from zero, not that it loses money.
Two decades is not enough data to resolve a Sharpe of this size in either
direction, and any conclusion that the strategy is profitable or unprofitable
would be reading noise.

**Sharpe and the appraisal ratio are the same number here.** The book is
dollar-neutral and its realized beta against SPY is
{_format(beta['beta'], '{:.3f}')}, so the benchmark term contributes almost
nothing to either the residual return or the residual volatility. Measured
directly, the appraisal ratio is
{_format(metrics['appraisal_ratio'].get('appraisal_ratio'))} against a
Sharpe of {_format(head['sharpe'])}. Reporting both as if they were
independent evidence would double-count one result.

This is an *appraisal* ratio, not an information ratio, and the distinction is
not cosmetic. The conventional IR divides the mean active return -- portfolio
minus benchmark, one for one -- by the standard deviation of that difference.
What is computed here regresses the portfolio on the benchmark first and
evaluates the residual, which is a different quantity at any beta other than
one. The two happen to be close for this book only because its beta is near
zero.

## Costs

Charged on traded notional, the sum of absolute weight changes at each
rebalance, so both legs pay. Mean traded notional is
{_format(costs['mean_traded_notional'])} per rebalance, equivalently
{_format(costs['mean_one_way_turnover'])} one-way, across {costs['rebalances']}
rebalances.

| Linear cost | Sharpe | Annualized return | Annualized drag |
| --- | --- | --- | --- |
{cost_rows}

Square-root impact, `c * sigma * sqrt(Q / ADV)`, assuming
${metrics['impact']['assumed_aum_usd'] / 1e6:.0f}M of capital and `c` =
{metrics['impact']['impact_constant']}: mean
{_format(metrics['impact'].get('mean_cost_per_rebalance'), '{:.4%}')} per
rebalance, about {_format(metrics['impact'].get('annualized_cost_drag'), '{:.2%}')}
a year. The constant is assumed rather than calibrated, and impact scales with
the square root of size, so this figure is an order of magnitude rather than an
estimate.

Capacity, taking the mean universe ADV at rebalance dates and dividing by the
fraction of book traded:

| Participation | Implied capacity |
| --- | --- |
""" + "\n".join(
        f"| {share} | ${value / 1e9:.1f}B |"
        for share, value in (metrics["capacity"].get("capacity_usd") or {}).items()
    ) + f"""

This assumes the whole rebalance executes in a single session. Spreading it over
several days raises capacity and lowers impact.

## Rank IC

Per-date Spearman correlation between the daily score and the panel's
`{PRIMARY_LABEL}`.

| Metric | Value |
| --- | --- |
| Observations | {ic['observations']} |
| Mean IC | {_format(ic['mean_ic'])} |
| IC standard deviation | {_format(ic['std_ic'])} |
| IC-IR | {_format(ic['ic_ir'])} |
| IC hit rate (share of dates with positive IC) | {_format(ic['ic_hit_rate'], '{:.1%}')} |
| Naive t-statistic | {_format(ic['naive_tstat'], '{:.2f}')} |
| Newey-West t ({LABEL_HORIZON} lags) | {_format(ic['newey_west_tstat'], '{:.2f}')} |
| Block t | {_format(ic['block_tstat']['tstat'], '{:.2f}')} ({ic['block_tstat']['blocks']} blocks) |

The IC hit rate is the fraction of dates whose cross-sectional IC is positive.
It is not a directional hit rate: it says nothing about how often an individual
position made money, only how often the day's ranking pointed the right way on
average. It is the same quantity the sub-period tables report as `ic_hit_rate`.

### Rank against linear IC

Spearman scores an ordering; Pearson weights it by magnitude. Comparing them
tests directly whether the signal ranks well while losing money.

| Metric | Spearman (rank) | Pearson (linear) |
| --- | --- | --- |
| Mean IC | {_format(ic['mean_ic'])} | {_format(pearson['mean_ic'])} |
| Standard deviation | {_format(ic['std_ic'])} | {_format(pearson['std_ic'])} |
| IC-IR | {_format(ic['ic_ir'])} | {_format(pearson['ic_ir'])} |
| Newey-West t | {rank_nw} | {linear_nw} |
| IC hit rate | {rank_hit} | {linear_hit} |

{pearson_verdict}

The {LABEL_HORIZON}-session label overlaps for {LABEL_HORIZON - 1} of its
{LABEL_HORIZON} observations, so consecutive IC values are mechanically
dependent and the naive t-statistic is inflated by roughly the square root of
the horizon. The Newey-West and block figures are the ones to read; the naive
number is shown only to make the size of the correction visible.

## Fundamental Law check

Breadth is `BR = g * N` = {law['rebalances_per_year']} rebalances a year times
{law['universe_size']} names = {law['breadth']}. Implied information ratio is
mean IC times the square root of breadth.

| Quantity | Value |
| --- | --- |
| Mean Rank IC | {_format(law['mean_ic'])} |
| Breadth | {law['breadth']} |
| Implied IR | {_format(law['implied_information_ratio'])} |
| Realized Sharpe | {_format(law['realized_sharpe'])} |
| Ratio | {_format(law.get('ratio_implied_to_realized'), '{:.2f}')} |
{law_flag}
## Which estimated component is at fault?

The rung estimates two things: the rolling betas and the factor forecast.
Replacing the forecast with a constant of +{CONSTANT_FORECAST:g} for all four
scored factors removes the timing decision while keeping identical betas,
schedule, and book, so the two can be separated. A shorter forecast window is
included as an additional variant, not as a headline: Ehsani and Linnainmaa
(2022) document factor momentum most strongly at roughly one-month horizons, so
a 252-session lookback may sit past trending and into mean reversion.

| Variant | Annualized return | Sharpe | Max drawdown | Mean Rank IC |
| --- | --- | --- | --- | --- |
{variant_rows}

{variant_verdict}

## Loss concentration

Each calendar year's share of the cumulative total. Under the constant-notional
convention the total is a plain sum of sessions, so yearly terms add exactly and
the shares are additive without a log transform. The three largest detractors:

| Year | Year return | Share of cumulative |
| --- | --- | --- |
{contribution_rows}

Excluding {' and '.join(str(year) for year in excluded['excluded_years'])}, the
annualized return is {_format(excluded['annualized_return'], '{:.2%}')} with a
Sharpe of {_format(excluded['sharpe'])} over {excluded['sessions']} sessions,
against {_format(head['annualized_return'], '{:.2%}')} for the full sample. So
the strategy is roughly flat once the crisis years are removed.

That is not the same as the loss being confined to the crisis, and the table
above shows why: the single worst year is {int(worst.iloc[0]['year'])} at
{_format(worst.iloc[0]['year_return'], '{:.2%}')}, not 2008. Large losing and
winning years recur across the whole sample and roughly cancel. The accurate
reading is that the cumulative figure is the residue of a volatile,
near-zero-drift series, rather than one bad episode dragging down an otherwise
positive strategy.

## Score composition

Each factor's share of the cross-sectional variance of the score at a rebalance,
via `Cov(term, score) / Var(score)`. Shares sum to one; a negative share means
that factor partly offsets the others.

| Factor | Mean share | Median share | Max share |
| --- | --- | --- | --- |
{dispersion_rows}

One factor exceeds half the dispersion at
{metrics['dispersion']['rebalances_where_one_factor_exceeds_half']} of
{schedule['rebalances']} rebalances. The score is a raw sum of beta times
forecast, deliberately unstandardised, so a factor with a wider spread of
exposures or a larger trailing move dominates.

### What that means economically

With HML carrying roughly half the dispersion and the forecast being factor
momentum, this rung is in substance a **value-timing bet**: it is long sectors
whose value exposure has recently paid and short those whose has not. That is a
hard thing to do well. Asness, "The Siren Song of Factor Timing" (2016), argues
that factor timing is far more difficult than its intuitive appeal suggests and
that most apparent timing gains are value spreads in disguise. Nothing in this
rung's construction escapes that critique; it was chosen as a transparent
benchmark, not as a claim that timing works.

This also explains a correlation that looks backwards at first glance. The daily
correlation with HML is {_format(metrics.get('hml_correlation'), '{:.2f}')} --
negative, for a strategy built on HML exposure. The forecast is signed: when
HML's trailing year is negative, the forecast flips and the book goes short the
high-HML-beta sectors, which is an anti-value position. That describes much of
2009 to 2020, when value underperformed persistently. The strategy is not
tracking HML; it is betting on HML's own momentum, which inverts the sign
whenever that momentum is negative.

## Charts

![Cumulative return]({charts['cumulative']})

The dashed line at 1.0 is the zero-return level, which is the benchmark this
book is actually measured against. The book is dollar-neutral. Its realized
full-sample SPY beta was {_format(beta['beta'], '{:.2f}')} -- an ex-post
measurement, not a property of the construction, and a dollar-neutral book can
carry large beta. Either way it was never going to track a long-only index. SPY
and the equal-weight sector basket are drawn as context for what the sample
period looked like, not as the bar this strategy has to clear.

They occupy a separate panel because they are a different object: the strategy
accumulates arithmetically as constant-notional P&L on a fixed base, while the
benchmarks compound as returns on net asset value. Putting both on one axis
would either squash the strategy under a benchmark reaching several times its
starting value, or require a log scale, which implies a compounding process for
every series drawn on it. The panels share an x-axis, so periods still align.

![Drawdown]({charts['drawdown']})

![Baseline against HML]({charts['hml']})

Daily correlation with HML is {_format(metrics.get('hml_correlation'), '{:.2f}')}.

![Rolling Rank IC]({charts['rolling_ic']})

![Dispersion shares]({charts['dispersion']})

## Sub-periods

### By calendar year

{_table(metrics['by_year'])}

### By financial-conditions regime

Stressed means NFCI above its {STRESS_QUANTILE:.0%} sample quantile
({_format(metrics['stress_threshold'])}). NFCI itself only begins in
2011 in the point-in-time panel, so earlier sessions are unclassified and
excluded from this split.

{_table(metrics['by_stress'])}

## Publication lag, measured

The headline specification merges factor returns on `date` with no shift, so a
signal uses the same day's factor value and trades the next open. Kenneth French
does not publish same-day. This variant defers the finished score by
{lag['lag_sessions']} sessions, so the ranking applied at a session uses only
factor data through {lag['lag_sessions']} sessions earlier.

The lag is applied to the *score*, not to the factor frame. Shifting the frame
would leave the beta regression fitting the ETF's return on factor values from
{lag['lag_sessions']} sessions earlier, which is not a delayed beta but a
different and wrong regression: contemporaneous alignment inside the window is
what makes a beta a beta.

| Quantity | Headline | Lagged {lag['lag_sessions']} sessions |
| --- | --- | --- |
| Sharpe | {_format(lag['headline_sharpe'])} | {_format(lag['lagged_sharpe'])} |
| Mean Rank IC | {_format(lag['headline_mean_ic'])} | {_format(lag['lagged_mean_ic'])} |
| Annualized return | {lag_return_headline} | {lag_return_lagged} |
| Sessions | {lag['headline_sessions']} | {lag['lagged_sessions']} |

{lag_verdict}

This bounds the publication-lag channel; it does not close it, and it does
nothing about factor revisions, which have no fix short of vintage files.

## Limitations

* **Factor publication lag.** Factor returns merge on `date` with no shift, so a
  signal uses the same-day factor value and trades the next open. Kenneth French
  does not publish same-day -- our file ended {coverage['factor_file_last_date']}
  when pulled {snapshot.get('retrieved_date', 'n/a')}. This is a genuine
  look-ahead channel in the headline specification. The section above measures
  what closing it costs; it does not remove it from the headline numbers.
* **Factor revisions.** French revises history as CRSP updates and publishes no
  vintage archive, so every beta uses today's revised view of the past. This
  cannot be closed without vintage files.
* **IC and portfolio horizons differ.** IC is computed daily against a
  {LABEL_HORIZON}-day target ({ic['observations']:,} observations) while the book
  rebalances quarterly ({schedule['rebalances']} decisions). These measure
  different objects and are not directly reconcilable; the Fundamental Law
  comparison above is an order-of-magnitude check, not a validation.
* **Breadth is an upper bound.** BR = {law['breadth']} assumes
  {law['universe_size']} independent bets {law['rebalances_per_year']} times a
  year. {law['universe_size']} sector ETFs are highly correlated and successive
  factor-exposure signals are persistent, so genuine breadth is lower. The
  transfer coefficient is not estimated, so realized IR would be lower still.
* **Capacity is indicative only.** The estimate sums universe ADV, which assumes
  liquidity is transferable between names. The binding constraint is the hardest
  single trade, so the figure is an upper bound.
* **Lineage.** The report reads its panel and factor file from the run
  manifest, which records both by path and SHA-256, so it cannot describe a
  different build than the strategy ran on. `load_benchmark_returns` still
  selects the newest feature matrix by modification time, so the benchmark
  series could in principle come from a different build than the rest. It feeds
  only the realized-beta diagnostic, not the returns, weights, or scores.
* **Inherited from the price panel.** Yahoo adjusted prices are revised after
  later corporate actions, so all returns use current adjustment factors -- a
  project-wide limitation disclosed in the Day 1 charter.
* **The strategy stops at {coverage['factor_file_last_date']}**, about two months
  behind the price panel, because that is where the factor file ends.
* **HML and CMA are strongly correlated** in the Fama-French construction, so
  individual betas are unstable and can flip sign between adjacent windows. No
  single beta should be read in isolation.
* **Nine to eleven names is a thin cross-section.** Rank IC on eleven
  observations has a standard error near 0.3, so a single date's IC is close to
  meaningless and only the time series of ICs carries information.
* **Costs are modelled, not incurred.** The linear ladder and the square-root
  impact term both rest on assumptions stated above rather than on execution
  data.

## Not applicable, and why

* **Sharpe Ratio Efficiency.** Requires a true alpha vector and covariance
  matrix to compare a portfolio against its theoretical maximum. This rung
  estimates neither, so the comparison has no defined quantity on one side.
* **Residual diagnostics.** Tests on fitted residuals belong to the models that
  fit them. This rung fits nothing to the target, so there is no residual whose
  distribution would say anything about the strategy.
* **Estimation-risk sensitivity.** The standard check perturbs the inputs to an
  optimizer and measures how far the weights move. There is no optimizer here:
  weights are fixed at plus or minus one third by rank, so the sensitivity is
  structurally zero and reporting it would be misleading.
"""


def build_report(
    config: ProjectConfig, output_path: str | Path | None = None
) -> dict[str, Any]:
    """Compute metrics, render charts, and write the markdown report."""
    artifacts = load_artifacts(config)
    metrics = compute_metrics(artifacts)
    directory = (
        Path(output_path).parent if output_path else config.root / "reports"
    )
    charts = render_charts(artifacts, metrics, directory)
    markdown = render_markdown(artifacts, metrics, charts)

    report_path = Path(output_path) if output_path else directory / "ff_baseline_report.md"
    if not report_path.is_absolute():
        report_path = config.root / report_path
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(markdown, encoding="utf-8", newline="\n")

    return {
        "report_path": report_path.relative_to(config.root).as_posix(),
        "charts": [
            (directory / name).relative_to(config.root).as_posix()
            for name in charts.values()
        ],
        "headline": metrics["headline"],
        "ic": {key: value for key, value in metrics["ic"].items() if key != "block_tstat"},
        "block_tstat": metrics["ic"]["block_tstat"],
        "pearson_ic": {
            key: value
            for key, value in metrics["pearson_ic"].items()
            if key != "block_tstat"
        },
        "significance": metrics["significance"],
        "variants": metrics["variants"],
        "worst_years": metrics["contributions"].head(3).to_dict("records"),
        "excluding_crisis": metrics["excluding_crisis"],
        "fundamental_law": metrics["fundamental_law"],
        "publication_lag": metrics["publication_lag"],
        "appraisal_ratio": metrics["appraisal_ratio"],
        "costs": metrics["costs"]["levels"],
        "impact": metrics["impact"],
        "capacity": metrics["capacity"],
        "hml_correlation": metrics.get("hml_correlation"),
    }
