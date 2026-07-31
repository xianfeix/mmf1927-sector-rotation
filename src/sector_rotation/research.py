from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import acf

from sector_rotation.config import ProjectConfig
from sector_rotation.diagnostics import (
    run_residual_diagnostics,
    write_residual_interpretation,
)
from sector_rotation.features import (
    feature_manifest_frame,
    prepare_research_panel,
    screen_features,
)
from sector_rotation.modeling import run_modeling, write_model_selection
from sector_rotation.portfolio import (
    full_history_momentum_predictions,
    load_benchmark_returns,
    run_portfolios,
)

PALETTE = {
    "navy": "#172554",
    "blue": "#2563EB",
    "teal": "#0F766E",
    "gold": "#D59B20",
    "red": "#B91C1C",
    "gray": "#64748B",
    "light": "#E2E8F0",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_commit(root: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _save_figure(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    plt.tight_layout()
    plt.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close()


def _plot_sample_timeline(
    frame: pd.DataFrame,
    figures_dir: Path,
) -> None:
    price = frame.loc[frame["price_training_ready"], "date"]
    macro = frame.loc[frame["macro_training_ready"], "date"]
    fig, ax = plt.subplots(figsize=(10, 2.8))
    ax.hlines(1, price.min(), price.max(), color=PALETTE["blue"], linewidth=9)
    ax.hlines(0, macro.min(), macro.max(), color=PALETTE["gold"], linewidth=9)
    ax.scatter([price.min(), price.max()], [1, 1], color=PALETTE["navy"], zorder=3)
    ax.scatter([macro.min(), macro.max()], [0, 0], color=PALETTE["navy"], zorder=3)
    ax.set_yticks([0, 1], labels=["Macro comparison", "Price history"])
    ax.set_title("Two samples answer two different questions", loc="left", weight="bold")
    ax.set_xlabel("Signal date")
    ax.grid(axis="x", alpha=0.2)
    ax.spines[["top", "right", "left"]].set_visible(False)
    _save_figure(figures_dir / "sample_timeline.png")


def _plot_cv_folds(folds: pd.DataFrame, figures_dir: Path) -> None:
    fig, ax = plt.subplots(figsize=(10, 4.2))
    for row_index, row in folds.reset_index(drop=True).iterrows():
        ax.plot(
            [row["train_start"], row["train_end"]],
            [row_index, row_index],
            color=PALETTE["blue"],
            linewidth=8,
            solid_capstyle="butt",
        )
        ax.plot(
            [row["test_start"], row["test_end"]],
            [row_index, row_index],
            color=PALETTE["gold"],
            linewidth=8,
            solid_capstyle="butt",
        )
    ax.set_yticks(range(len(folds)), labels=folds["fold"])
    ax.set_title(
        "Every reported fold trains on the past and tests on the future",
        loc="left",
        weight="bold",
    )
    ax.set_xlabel("Calendar date")
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.grid(axis="x", alpha=0.2)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.legend(
        handles=[
            plt.Line2D([0], [0], color=PALETTE["blue"], linewidth=6, label="Train"),
            plt.Line2D([0], [0], color=PALETTE["gold"], linewidth=6, label="Test"),
        ],
        frameon=False,
        loc="lower right",
    )
    _save_figure(figures_dir / "cv_folds.png")


def _plot_model_ic(metrics: pd.DataFrame, figures_dir: Path) -> None:
    folds = [f"year_{year}" for year in (2021, 2022, 2023, 2024)]
    folds.append("holdout_2025_2026")
    subset = metrics.loc[metrics["fold"].isin(folds)]
    pivot = subset.pivot(index="fold", columns="model", values="mean_rank_ic")
    pivot = pivot.reindex(folds)
    colors = [
        PALETTE["gray"],
        PALETTE["blue"],
        PALETTE["teal"],
        PALETTE["gold"],
    ]
    ax = pivot.plot(kind="bar", figsize=(10, 5), color=colors, width=0.78)
    ax.axhline(0, color="#0F172A", linewidth=0.8)
    ax.set_title("Out-of-sample rank IC is unstable across regimes", loc="left", weight="bold")
    ax.set_xlabel("")
    ax.set_ylabel("Mean daily Spearman IC")
    ax.tick_params(axis="x", rotation=0)
    ax.legend(frameon=False, ncol=2)
    ax.spines[["top", "right"]].set_visible(False)
    _save_figure(figures_dir / "model_ic_by_fold.png")


def _plot_feature_importance(
    importance: pd.DataFrame,
    figures_dir: Path,
) -> None:
    holdout = importance.loc[
        (importance["fold"] == "holdout_2025_2026")
        & importance["permutation_ic_loss"].notna()
    ]
    top = holdout.nlargest(12, "permutation_ic_loss").sort_values(
        "permutation_ic_loss"
    )
    fig, ax = plt.subplots(figsize=(9, 5.5))
    ax.barh(top["feature"], top["permutation_ic_loss"], color=PALETTE["teal"])
    ax.axvline(0, color="#0F172A", linewidth=0.8)
    ax.set_title(
        "Holdout permutation importance identifies the useful information",
        loc="left",
        weight="bold",
    )
    ax.set_xlabel("Decrease in mean rank IC after permutation")
    ax.spines[["top", "right"]].set_visible(False)
    _save_figure(figures_dir / "feature_importance.png")


def _plot_cumulative_returns(
    daily: pd.DataFrame,
    selected_models: tuple[str, str],
    primary_cost_bps: int,
    figures_dir: Path,
) -> None:
    column = f"net_return_{primary_cost_bps}bps"
    fig, ax = plt.subplots(figsize=(10, 5))
    colors = [PALETTE["blue"], PALETTE["gold"]]
    for model, color in zip(selected_models, colors, strict=True):
        values = daily.loc[daily["model"] == model].sort_values("date")
        wealth = (1.0 + values[column]).cumprod()
        ax.plot(values["date"], wealth, label=model, color=color, linewidth=2)
    ax.axhline(1.0, color="#0F172A", linewidth=0.8)
    ax.set_title(
        f"Net performance after {primary_cost_bps} bps one-way costs",
        loc="left",
        weight="bold",
    )
    ax.set_ylabel("Growth of $1")
    ax.legend(frameon=False)
    ax.grid(alpha=0.2)
    ax.spines[["top", "right"]].set_visible(False)
    _save_figure(figures_dir / "cumulative_returns.png")


def _plot_drawdown(
    daily: pd.DataFrame,
    selected_model: str,
    primary_cost_bps: int,
    figures_dir: Path,
) -> None:
    column = f"net_return_{primary_cost_bps}bps"
    values = daily.loc[daily["model"] == selected_model].sort_values("date")
    wealth = (1.0 + values[column]).cumprod()
    drawdown = wealth / wealth.cummax() - 1.0
    fig, ax = plt.subplots(figsize=(10, 3.8))
    ax.fill_between(values["date"], drawdown, 0, color=PALETTE["red"], alpha=0.75)
    ax.set_title(
        f"Drawdown path for {selected_model}",
        loc="left",
        weight="bold",
    )
    ax.set_ylabel("Drawdown")
    ax.grid(alpha=0.2)
    ax.spines[["top", "right"]].set_visible(False)
    _save_figure(figures_dir / "drawdown.png")


def _plot_cost_sensitivity(
    metrics: pd.DataFrame,
    selected_models: tuple[str, str],
    figures_dir: Path,
) -> None:
    subset = metrics.loc[
        metrics["model"].isin(selected_models)
        & metrics["segment"].eq("holdout")
        & ~metrics["beta_hedged"]
        & metrics["return_series"].str.startswith("net_return")
    ]
    pivot = subset.pivot(index="cost_bps", columns="model", values="sharpe")
    ax = pivot.plot(
        kind="line",
        marker="o",
        figsize=(8.5, 4.2),
        color=[PALETTE["blue"], PALETTE["gold"]],
    )
    ax.axhline(0, color="#0F172A", linewidth=0.8)
    ax.set_title("Holdout Sharpe sensitivity to trading costs", loc="left", weight="bold")
    ax.set_xlabel("One-way transaction cost (bps)")
    ax.set_ylabel("Annualized Sharpe")
    ax.grid(alpha=0.2)
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    _save_figure(figures_dir / "cost_sensitivity.png")


def _plot_residual_acf(
    residuals: pd.DataFrame,
    figures_dir: Path,
) -> None:
    sample = residuals.loc[residuals["diagnostic_sample"]]
    values = sample.groupby("date")["residual"].mean().sort_index().dropna()
    correlations = acf(values, nlags=20, fft=True)
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    markerline, stemlines, baseline = ax.stem(
        range(len(correlations)), correlations
    )
    plt.setp(markerline, color=PALETTE["blue"])
    plt.setp(stemlines, color=PALETTE["blue"])
    plt.setp(baseline, color="#0F172A", linewidth=0.8)
    threshold = 1.96 / np.sqrt(len(values))
    ax.axhspan(-threshold, threshold, color=PALETTE["light"], alpha=0.7)
    ax.set_title(
        "Non-overlapping OOS residual autocorrelation",
        loc="left",
        weight="bold",
    )
    ax.set_xlabel("Lag (trading sessions)")
    ax.set_ylabel("ACF")
    ax.spines[["top", "right"]].set_visible(False)
    _save_figure(figures_dir / "residual_acf.png")


def _plot_feature_correlation(
    frame: pd.DataFrame,
    features: tuple[str, ...],
    holdout_start: pd.Timestamp,
    figures_dir: Path,
) -> None:
    sample = frame.loc[
        frame["macro_training_ready"] & frame["date"].lt(holdout_start),
        ["date", *features],
    ].drop_duplicates("date")
    correlation = sample[list(features)].corr(method="spearman")
    fig, ax = plt.subplots(figsize=(8.5, 6.8))
    image = ax.imshow(correlation, vmin=-1, vmax=1, cmap="coolwarm")
    labels = [
        value.replace("macro_change_21d_", "d21_")
        .replace("macro_return_21d_", "r21_")
        .replace("_asof", "")
        for value in features
    ]
    ax.set_xticks(range(len(labels)), labels=labels, rotation=55, ha="right")
    ax.set_yticks(range(len(labels)), labels=labels)
    ax.set_title("Pre-holdout macro feature correlations", loc="left", weight="bold")
    fig.colorbar(image, ax=ax, fraction=0.046, pad=0.04)
    _save_figure(figures_dir / "macro_feature_correlation.png")


def _headline_summary(
    signal_metrics: pd.DataFrame,
    portfolio_metrics: pd.DataFrame,
    selection: dict[str, Any],
    primary_cost_bps: int,
) -> dict[str, Any]:
    price = selection["selected_price_model"]
    macro = selection["selected_macro_model"]
    development = signal_metrics.loc[
        ~signal_metrics["is_holdout"]
        & signal_metrics["fold"].str.startswith("year_")
    ]
    pivot = development.pivot(
        index="fold", columns="model", values="mean_rank_ic"
    )
    development_wins = int((pivot[macro] > pivot[price]).sum())
    holdout = signal_metrics.loc[
        signal_metrics["fold"].eq("holdout_2025_2026")
    ].set_index("model")
    holdout_ic_improves = bool(
        holdout.loc[macro, "mean_rank_ic"] > holdout.loc[price, "mean_rank_ic"]
    )
    portfolio = portfolio_metrics.loc[
        portfolio_metrics["segment"].eq("holdout")
        & portfolio_metrics["return_series"].eq(
            f"net_return_{primary_cost_bps}bps"
        )
    ].set_index("model")
    holdout_sharpe_improves = bool(
        portfolio.loc[macro, "sharpe"] > portfolio.loc[price, "sharpe"]
    )
    majority = len(pivot) // 2 + 1
    supported = (
        development_wins >= majority
        and holdout_ic_improves
        and holdout_sharpe_improves
    )
    return {
        **selection,
        "macro_development_fold_wins": development_wins,
        "macro_development_folds": len(pivot),
        "macro_holdout_ic_improves": holdout_ic_improves,
        "macro_holdout_net_sharpe_improves": holdout_sharpe_improves,
        "macro_hypothesis_supported": supported,
        "conclusion": (
            "Macro extension supported under the preregistered rule."
            if supported
            else (
                "Macro extension not supported under the preregistered rule; "
                "report the mixed or negative result."
            )
        ),
    }


def render_research_figures(
    config: ProjectConfig,
    panel_path: str | Path,
    results_dir: str | Path,
    figures_dir: str | Path,
) -> None:
    results = Path(results_dir).resolve()
    figures = Path(figures_dir).resolve()
    figures.mkdir(parents=True, exist_ok=True)
    frame = prepare_research_panel(pd.read_parquet(Path(panel_path).resolve()))
    screen = screen_features(
        frame,
        pd.Timestamp(config.modeling.holdout_start),
        config.modeling.correlation_threshold,
    )
    selection = json.loads(
        (results / "model_selection.json").read_text(encoding="utf-8")
    )
    signal_metrics = pd.read_csv(results / "signal_metrics.csv")
    fold_manifest = pd.read_csv(
        results / "fold_manifest.csv",
        parse_dates=["train_start", "train_end", "test_start", "test_end"],
    )
    feature_importance = pd.read_csv(
        results / "lightgbm_feature_importance.csv"
    )
    portfolio_metrics = pd.read_csv(results / "portfolio_metrics.csv")
    portfolio_daily = pd.read_parquet(
        config.root / "data" / "processed" / "research_portfolio_daily.parquet"
    )
    residuals = pd.read_parquet(
        config.root / "data" / "processed" / "research_residuals.parquet"
    )
    selected_models = (
        selection["selected_price_model"],
        selection["selected_macro_model"],
    )
    _plot_sample_timeline(frame, figures)
    _plot_cv_folds(fold_manifest, figures)
    _plot_model_ic(signal_metrics, figures)
    _plot_feature_importance(feature_importance, figures)
    _plot_cumulative_returns(
        portfolio_daily,
        selected_models,
        config.backtest.primary_transaction_cost_bps,
        figures,
    )
    _plot_drawdown(
        portfolio_daily,
        selection["selected_model"],
        config.backtest.primary_transaction_cost_bps,
        figures,
    )
    _plot_cost_sensitivity(
        portfolio_metrics,
        selected_models,
        figures,
    )
    _plot_residual_acf(residuals, figures)
    _plot_feature_correlation(
        frame,
        screen.macro_features,
        pd.Timestamp(config.modeling.holdout_start),
        figures,
    )


def run_research_pipeline(
    config: ProjectConfig,
    panel_path: str | Path,
    manifest_path: str | Path,
    results_dir: str | Path,
    figures_dir: str | Path,
) -> dict[str, Any]:
    panel_file = Path(panel_path).resolve()
    results = Path(results_dir).resolve()
    figures = Path(figures_dir).resolve()
    results.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)

    panel = pd.read_parquet(panel_file)
    frame = prepare_research_panel(panel)
    screen = screen_features(
        frame,
        pd.Timestamp(config.modeling.holdout_start),
        config.modeling.correlation_threshold,
    )
    feature_manifest_frame(screen).to_csv(
        results / "feature_manifest.csv", index=False
    )
    pd.DataFrame(screen.dropped).to_csv(
        results / "feature_screening_drops.csv", index=False
    )

    modeling = run_modeling(frame, screen, config)
    modeling.predictions.to_parquet(
        config.root / "data" / "processed" / "research_oos_predictions.parquet",
        index=False,
        compression="zstd",
    )
    modeling.signal_metrics.to_csv(
        results / "signal_metrics.csv", index=False
    )
    modeling.selected_parameters.to_csv(
        results / "selected_parameters.csv", index=False
    )
    modeling.coefficients.to_csv(
        results / "elastic_coefficients.csv", index=False
    )
    modeling.feature_importance.to_csv(
        results / "lightgbm_feature_importance.csv", index=False
    )
    modeling.fold_manifest.to_csv(
        results / "fold_manifest.csv", index=False
    )
    write_model_selection(
        results / "model_selection.json", modeling.selection
    )

    benchmark = load_benchmark_returns(config, manifest_path)
    full_history = full_history_momentum_predictions(frame)
    portfolios = run_portfolios(
        modeling.predictions,
        full_history,
        panel,
        benchmark,
        config,
    )
    portfolios.daily.to_parquet(
        config.root / "data" / "processed" / "research_portfolio_daily.parquet",
        index=False,
        compression="zstd",
    )
    portfolios.periods.to_csv(
        results / "portfolio_periods.csv", index=False
    )
    portfolios.metrics.to_csv(
        results / "portfolio_metrics.csv", index=False
    )

    diagnostics = run_residual_diagnostics(
        modeling.predictions,
        modeling.selection["selected_model"],
    )
    diagnostics.by_ticker.to_csv(
        results / "residual_diagnostics_by_ticker.csv", index=False
    )
    diagnostics.pooled.to_csv(
        results / "residual_diagnostics_pooled.csv", index=False
    )
    diagnostics.residuals.to_parquet(
        config.root / "data" / "processed" / "research_residuals.parquet",
        index=False,
        compression="zstd",
    )
    write_residual_interpretation(
        results / "residual_interpretation.json",
        diagnostics.interpretation,
    )

    headline = _headline_summary(
        modeling.signal_metrics,
        portfolios.metrics,
        modeling.selection,
        config.backtest.primary_transaction_cost_bps,
    )
    (results / "headline_summary.json").write_text(
        json.dumps(headline, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    sample_summary = {
        "price_ready_first_date": frame.loc[
            frame["price_training_ready"], "date"
        ].min().date().isoformat(),
        "price_ready_last_date": frame.loc[
            frame["price_training_ready"], "date"
        ].max().date().isoformat(),
        "price_ready_dates": int(
            frame.loc[frame["price_training_ready"], "date"].nunique()
        ),
        "macro_ready_first_date": frame.loc[
            frame["macro_training_ready"], "date"
        ].min().date().isoformat(),
        "macro_ready_last_date": frame.loc[
            frame["macro_training_ready"], "date"
        ].max().date().isoformat(),
        "macro_ready_dates": int(
            frame.loc[frame["macro_training_ready"], "date"].nunique()
        ),
        "macro_ready_rows": int(frame["macro_training_ready"].sum()),
    }
    (results / "sample_summary.json").write_text(
        json.dumps(sample_summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    render_research_figures(
        config,
        panel_file,
        results,
        figures,
    )

    created_at = datetime.now(UTC).isoformat()
    experiment_path = results / "experiment_log.csv"
    current_experiments = modeling.experiments.copy()
    current_experiments.insert(0, "run_id", created_at)
    if experiment_path.exists():
        prior_experiments = pd.read_csv(experiment_path)
        if "run_id" not in prior_experiments:
            prior_experiments.insert(0, "run_id", "legacy_pre_audit_log")
        experiment_log = pd.concat(
            [prior_experiments, current_experiments],
            ignore_index=True,
            sort=False,
        )
    else:
        experiment_log = current_experiments
    experiment_log.to_csv(experiment_path, index=False)

    hashed_outputs = sorted(
        [
            *(
                path
                for path in results.iterdir()
                if path.is_file() and path.name != "run_manifest.json"
            ),
            *(path for path in figures.glob("*.png") if path.is_file()),
        ],
        key=lambda path: str(path.relative_to(config.root)),
    )
    run_manifest = {
        "schema_version": 1,
        "created_at_utc": created_at,
        "git_commit": _git_commit(config.root),
        "input_panel": str(panel_file.relative_to(config.root)),
        "input_panel_sha256": _sha256(panel_file),
        "raw_manifest": str(Path(manifest_path).resolve().relative_to(config.root)),
        "config_file": "config/project.toml",
        "config_sha256": _sha256(config.root / "config" / "project.toml"),
        "modeling_configuration": json.loads(
            json.dumps(asdict(config.modeling), default=str)
        ),
        "backtest_configuration": json.loads(
            json.dumps(asdict(config.backtest), default=str)
        ),
        "results_directory": str(results.relative_to(config.root)),
        "figures_directory": str(figures.relative_to(config.root)),
        "output_sha256": {
            str(path.relative_to(config.root)): _sha256(path)
            for path in hashed_outputs
        },
        "selected_model": modeling.selection["selected_model"],
        "selected_price_model": modeling.selection["selected_price_model"],
        "selected_macro_model": modeling.selection["selected_macro_model"],
        "primary_transaction_cost_bps": (
            config.backtest.primary_transaction_cost_bps
        ),
    }
    (results / "run_manifest.json").write_text(
        json.dumps(run_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return {
        "headline": headline,
        "sample_summary": sample_summary,
        "run_manifest": run_manifest,
        "results_dir": str(results),
        "figures_dir": str(figures),
    }
