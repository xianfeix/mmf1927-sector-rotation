from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.diagnostic import (
    acorr_ljungbox,
    het_breuschpagan,
    het_white,
)
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.stattools import durbin_watson, jarque_bera


@dataclass(frozen=True)
class ResidualDiagnosticResult:
    by_ticker: pd.DataFrame
    pooled: pd.DataFrame
    residuals: pd.DataFrame
    interpretation: dict[str, Any]


def run_residual_diagnostics(
    predictions: pd.DataFrame,
    selected_model: str,
    horizon: int = 21,
) -> ResidualDiagnosticResult:
    residuals = predictions.loc[
        predictions["model"] == selected_model
    ].copy()
    residuals = residuals.sort_values(["ticker", "date"]).reset_index(drop=True)
    residuals["residual"] = residuals["target"] - residuals["prediction"]
    residuals["diagnostic_sample"] = False
    for _, fold_group in residuals.groupby("fold", sort=False):
        dates = pd.DatetimeIndex(sorted(fold_group["date"].unique()))
        sampled_dates = dates[::horizon]
        residuals.loc[
            residuals["date"].isin(sampled_dates)
            & residuals["fold"].eq(fold_group["fold"].iloc[0]),
            "diagnostic_sample",
        ] = True
    diagnostic_sample = residuals.loc[
        residuals["diagnostic_sample"]
    ].copy()
    ticker_rows: list[dict[str, Any]] = []
    for ticker, group in diagnostic_sample.groupby("ticker", sort=True):
        values = group["residual"].dropna().to_numpy()
        lags = min(10, max(1, len(values) // 5))
        ljung_box = acorr_ljungbox(
            values,
            lags=[lags],
            return_df=True,
        )
        ticker_rows.append(
            {
                "ticker": ticker,
                "n": len(values),
                "durbin_watson": float(durbin_watson(values)),
                "ljung_box_lag": lags,
                "ljung_box_statistic": float(ljung_box["lb_stat"].iloc[0]),
                "ljung_box_pvalue": float(ljung_box["lb_pvalue"].iloc[0]),
            }
        )
    by_ticker = pd.DataFrame(ticker_rows)
    if not by_ticker.empty:
        rejected, adjusted, _, _ = multipletests(
            by_ticker["ljung_box_pvalue"],
            alpha=0.05,
            method="fdr_bh",
        )
        by_ticker["ljung_box_fdr_pvalue"] = adjusted
        by_ticker["ljung_box_fdr_reject"] = rejected

    pooled_values = diagnostic_sample["residual"].to_numpy()
    exog = sm.add_constant(diagnostic_sample[["prediction"]].to_numpy())
    breusch_pagan = het_breuschpagan(pooled_values, exog)
    white = het_white(pooled_values, exog)
    jb = jarque_bera(pooled_values)
    pooled = pd.DataFrame(
        [
            {
                "test": "Breusch-Pagan",
                "statistic": float(breusch_pagan[0]),
                "pvalue": float(breusch_pagan[1]),
            },
            {
                "test": "White",
                "statistic": float(white[0]),
                "pvalue": float(white[1]),
            },
            {
                "test": "Jarque-Bera",
                "statistic": float(jb[0]),
                "pvalue": float(jb[1]),
            },
        ]
    )

    autocorrelation_count = int(
        by_ticker.get("ljung_box_fdr_reject", pd.Series(dtype=bool)).sum()
    )
    heteroskedastic = bool(
        (
            pooled.loc[
                pooled["test"].isin(["Breusch-Pagan", "White"]), "pvalue"
            ]
            < 0.05
        ).any()
    )
    non_normal = bool(
        pooled.loc[pooled["test"] == "Jarque-Bera", "pvalue"].iloc[0] < 0.05
    )
    if heteroskedastic:
        classification = "likely variance misspecification"
    elif autocorrelation_count >= max(3, len(by_ticker) // 2):
        classification = "possible stable residual structure"
    else:
        classification = "inconclusive residual structure"
    interpretation = {
        "selected_model": selected_model,
        "classification": classification,
        "tickers_with_fdr_significant_autocorrelation": autocorrelation_count,
        "diagnostic_sample_rows": int(len(diagnostic_sample)),
        "diagnostic_sample_dates": int(diagnostic_sample["date"].nunique()),
        "diagnostic_sampling": (
            f"One date every {horizon} OOS sessions within each fold to avoid "
            "mechanical dependence from overlapping labels."
        ),
        "heteroskedasticity_detected": heteroskedastic,
        "non_normality_detected": non_normal,
        "decision": (
            "Report the diagnostics and do not trade a secondary residual signal "
            "without a new preregistered out-of-sample test."
        ),
    }
    return ResidualDiagnosticResult(
        by_ticker=by_ticker,
        pooled=pooled,
        residuals=residuals,
        interpretation=interpretation,
    )


def write_residual_interpretation(
    path: str | Path,
    interpretation: dict[str, Any],
) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(interpretation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
