from __future__ import annotations

import itertools
import json
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
import statsmodels.api as sm
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import ElasticNet
from sklearn.metrics import mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from sector_rotation.config import ProjectConfig
from sector_rotation.features import FeatureScreen, build_design_matrix

TARGET_COLUMN = "target_relative_return_21d_next_open"

MODEL_ORDER = (
    "momentum_126d",
    "elastic_price",
    "elastic_macro",
    "lightgbm_macro",
)

LIGHTGBM_GRID: tuple[dict[str, Any], ...] = (
    {
        "n_estimators": 150,
        "learning_rate": 0.05,
        "num_leaves": 7,
        "max_depth": 3,
        "min_child_samples": 120,
        "reg_lambda": 10.0,
    },
    {
        "n_estimators": 200,
        "learning_rate": 0.03,
        "num_leaves": 7,
        "max_depth": 3,
        "min_child_samples": 100,
        "reg_lambda": 5.0,
    },
    {
        "n_estimators": 300,
        "learning_rate": 0.03,
        "num_leaves": 15,
        "max_depth": 4,
        "min_child_samples": 80,
        "reg_lambda": 10.0,
    },
)


@dataclass(frozen=True)
class FoldSpec:
    name: str
    train_dates: pd.DatetimeIndex
    test_dates: pd.DatetimeIndex
    is_holdout: bool


@dataclass(frozen=True)
class ModelingResult:
    predictions: pd.DataFrame
    signal_metrics: pd.DataFrame
    selected_parameters: pd.DataFrame
    coefficients: pd.DataFrame
    feature_importance: pd.DataFrame
    fold_manifest: pd.DataFrame
    experiments: pd.DataFrame
    selection: dict[str, Any]


def _mean_rank_ic(
    dates: pd.Series,
    y_true: np.ndarray,
    y_pred: np.ndarray,
) -> float:
    values = pd.DataFrame(
        {
            "date": pd.to_datetime(dates).to_numpy(),
            "target": y_true,
            "prediction": y_pred,
        }
    )
    daily = values.groupby("date", sort=False).apply(
        _date_rank_ic,
        include_groups=False,
    )
    daily = daily.replace([np.inf, -np.inf], np.nan).dropna()
    return float(daily.mean()) if not daily.empty else 0.0


def rank_ic_series(predictions: pd.DataFrame) -> pd.Series:
    daily = predictions.groupby("date", sort=True).apply(
        _date_rank_ic,
        include_groups=False,
    )
    return daily.replace([np.inf, -np.inf], np.nan).dropna()


def _date_rank_ic(group: pd.DataFrame) -> float:
    if (
        group["prediction"].nunique(dropna=True) < 2
        or group["target"].nunique(dropna=True) < 2
    ):
        return 0.0
    return float(
        group["prediction"].corr(group["target"], method="spearman")
    )


def make_outer_folds(frame: pd.DataFrame, config: ProjectConfig) -> tuple[FoldSpec, ...]:
    modeling = config.modeling
    eligible = frame.loc[
        frame["macro_training_ready"]
        & frame["date"].ge(pd.Timestamp(modeling.development_start))
    ]
    all_dates = pd.DatetimeIndex(sorted(eligible["date"].unique()))
    folds: list[FoldSpec] = []
    for year in modeling.outer_test_years:
        start = pd.Timestamp(year=year, month=1, day=1)
        end = pd.Timestamp(year=year + 1, month=1, day=1)
        test_dates = all_dates[(all_dates >= start) & (all_dates < end)]
        if test_dates.empty:
            continue
        first_position = int(all_dates.searchsorted(test_dates[0]))
        train_end = first_position - modeling.purge_trading_days
        if train_end <= 0:
            raise ValueError(f"Insufficient training history for outer fold {year}")
        folds.append(
            FoldSpec(
                name=f"year_{year}",
                train_dates=all_dates[:train_end],
                test_dates=test_dates,
                is_holdout=False,
            )
        )

    holdout_start = pd.Timestamp(modeling.holdout_start)
    holdout_dates = all_dates[all_dates >= holdout_start]
    if holdout_dates.empty:
        raise ValueError("The configured final holdout has no eligible observations")
    first_holdout = int(all_dates.searchsorted(holdout_dates[0]))
    train_end = first_holdout - modeling.purge_trading_days
    folds.append(
        FoldSpec(
            name="holdout_2025_2026",
            train_dates=all_dates[:train_end],
            test_dates=holdout_dates,
            is_holdout=True,
        )
    )
    return tuple(folds)


def make_inner_folds(
    train_dates: pd.DatetimeIndex,
    purge_days: int,
) -> tuple[tuple[pd.DatetimeIndex, pd.DatetimeIndex], ...]:
    if len(train_dates) < 120:
        raise ValueError("At least 120 training dates are required for inner CV")
    split_one = int(len(train_dates) * 0.60)
    split_two = int(len(train_dates) * 0.80)
    folds: list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]] = []
    for validation_start, validation_end in (
        (split_one, split_two),
        (split_two, len(train_dates)),
    ):
        train_end = validation_start - purge_days
        if train_end <= 0:
            continue
        folds.append(
            (
                train_dates[:train_end],
                train_dates[validation_start:validation_end],
            )
        )
    if len(folds) != 2:
        raise ValueError("Unable to construct two purged inner folds")
    return tuple(folds)


def _elastic_pipeline(alpha: float, l1_ratio: float) -> Pipeline:
    return Pipeline(
        steps=[
            ("scale", StandardScaler()),
            (
                "model",
                ElasticNet(
                    alpha=alpha,
                    l1_ratio=l1_ratio,
                    fit_intercept=True,
                    max_iter=20_000,
                    tol=1e-6,
                    selection="cyclic",
                ),
            ),
        ]
    )


def _lightgbm_model(params: dict[str, Any], seed: int) -> lgb.LGBMRegressor:
    return lgb.LGBMRegressor(
        objective="regression",
        random_state=seed,
        n_jobs=1,
        verbosity=-1,
        deterministic=True,
        force_col_wise=True,
        subsample=1.0,
        colsample_bytree=1.0,
        **params,
    )


def _inner_score(
    model_kind: str,
    params: dict[str, Any],
    training: pd.DataFrame,
    price_features: tuple[str, ...],
    macro_features: tuple[str, ...],
    universe: tuple[str, ...],
    include_macro: bool,
    config: ProjectConfig,
) -> float:
    scores: list[float] = []
    unique_dates = pd.DatetimeIndex(sorted(training["date"].unique()))
    for train_dates, validation_dates in make_inner_folds(
        unique_dates, config.modeling.purge_trading_days
    ):
        inner_train = training.loc[training["date"].isin(train_dates)]
        validation = training.loc[training["date"].isin(validation_dates)]
        x_train = build_design_matrix(
            inner_train,
            price_features,
            macro_features,
            universe,
            include_macro,
        )
        x_validation = build_design_matrix(
            validation,
            price_features,
            macro_features,
            universe,
            include_macro,
        )
        if model_kind == "elastic":
            model = _elastic_pipeline(
                alpha=float(params["alpha"]),
                l1_ratio=float(params["l1_ratio"]),
            )
        else:
            model = _lightgbm_model(params, config.modeling.random_seed)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=ConvergenceWarning)
            model.fit(x_train, inner_train[TARGET_COLUMN].to_numpy())
        prediction = model.predict(x_validation)
        scores.append(
            _mean_rank_ic(
                validation["date"],
                validation[TARGET_COLUMN].to_numpy(),
                prediction,
            )
        )
    return float(np.nanmean(scores))


def _select_elastic_parameters(
    training: pd.DataFrame,
    price_features: tuple[str, ...],
    macro_features: tuple[str, ...],
    universe: tuple[str, ...],
    include_macro: bool,
    config: ProjectConfig,
) -> tuple[dict[str, float], float, list[dict[str, Any]]]:
    candidates: list[tuple[float, dict[str, float]]] = []
    experiments: list[dict[str, Any]] = []
    for alpha, l1_ratio in itertools.product(
        config.modeling.elastic_alpha_grid,
        config.modeling.elastic_l1_ratio_grid,
    ):
        params = {"alpha": float(alpha), "l1_ratio": float(l1_ratio)}
        try:
            score = _inner_score(
                "elastic",
                params,
                training,
                price_features,
                macro_features,
                universe,
                include_macro,
                config,
            )
            status = "completed"
            error = ""
            candidates.append((score, params))
        except Exception as exc:  # pragma: no cover - defensive audit path
            score = float("nan")
            status = "failed"
            error = f"{type(exc).__name__}: {exc}"
        experiments.append(
            {
                "parameters": json.dumps(params, sort_keys=True),
                "inner_mean_rank_ic": score,
                "status": status,
                "error": error,
            }
        )
    if not candidates:
        raise RuntimeError("Every Elastic Net configuration failed")
    candidates.sort(
        key=lambda item: (
            -np.nan_to_num(item[0], nan=-np.inf),
            -item[1]["alpha"],
            -item[1]["l1_ratio"],
        )
    )
    score, params = candidates[0]
    for experiment in experiments:
        experiment["selected"] = experiment["parameters"] == json.dumps(
            params, sort_keys=True
        )
    return params, score, experiments


def _select_lightgbm_parameters(
    training: pd.DataFrame,
    price_features: tuple[str, ...],
    macro_features: tuple[str, ...],
    universe: tuple[str, ...],
    config: ProjectConfig,
) -> tuple[dict[str, Any], float, list[dict[str, Any]]]:
    candidates: list[tuple[float, dict[str, Any]]] = []
    experiments: list[dict[str, Any]] = []
    for params in LIGHTGBM_GRID:
        try:
            score = _inner_score(
                "lightgbm",
                params,
                training,
                price_features,
                macro_features,
                universe,
                True,
                config,
            )
            status = "completed"
            error = ""
            candidates.append((score, params))
        except Exception as exc:  # pragma: no cover - defensive audit path
            score = float("nan")
            status = "failed"
            error = f"{type(exc).__name__}: {exc}"
        experiments.append(
            {
                "parameters": json.dumps(params, sort_keys=True),
                "inner_mean_rank_ic": score,
                "status": status,
                "error": error,
            }
        )
    if not candidates:
        raise RuntimeError("Every LightGBM configuration failed")
    candidates.sort(
        key=lambda item: (
            -np.nan_to_num(item[0], nan=-np.inf),
            item[1]["num_leaves"],
            item[1]["n_estimators"],
        )
    )
    score, params = candidates[0]
    selected_parameters = json.dumps(params, sort_keys=True)
    for experiment in experiments:
        experiment["selected"] = (
            experiment["parameters"] == selected_parameters
        )
    return dict(params), score, experiments


def _prediction_rows(
    test: pd.DataFrame,
    prediction: np.ndarray,
    model_name: str,
    fold: FoldSpec,
) -> pd.DataFrame:
    columns = [
        "date",
        "ticker",
        "target_sector_return_21d_next_open",
        "target_benchmark_return_21d_next_open",
        TARGET_COLUMN,
    ]
    result = test.loc[:, columns].copy()
    result = result.rename(columns={TARGET_COLUMN: "target"})
    result["prediction"] = prediction
    result["model"] = model_name
    result["fold"] = fold.name
    result["is_holdout"] = fold.is_holdout
    return result


def _permutation_importance(
    model: lgb.LGBMRegressor,
    matrix: pd.DataFrame,
    test: pd.DataFrame,
    seed: int,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    base_prediction = model.predict(matrix)
    base_score = _mean_rank_ic(
        test["date"], test[TARGET_COLUMN].to_numpy(), base_prediction
    )
    rows: list[dict[str, Any]] = []
    for column in matrix.columns:
        losses = []
        for _ in range(2):
            permuted = matrix.copy()
            permuted[column] = rng.permutation(permuted[column].to_numpy())
            score = _mean_rank_ic(
                test["date"],
                test[TARGET_COLUMN].to_numpy(),
                model.predict(permuted),
            )
            losses.append(base_score - score)
        rows.append(
            {
                "feature": column,
                "permutation_ic_loss": float(np.mean(losses)),
                "base_holdout_ic": base_score,
            }
        )
    return pd.DataFrame(rows).sort_values(
        "permutation_ic_loss", ascending=False
    )


def _signal_metrics(group: pd.DataFrame, model_name: str) -> dict[str, Any]:
    ic = rank_ic_series(group)
    if len(ic) >= 2:
        fitted = sm.OLS(ic.to_numpy(), np.ones((len(ic), 1))).fit(
            cov_type="HAC",
            cov_kwds={"maxlags": min(21, len(ic) - 1)},
        )
        hac_se = float(fitted.bse[0])
    else:
        hac_se = float("nan")
    target = group["target"].to_numpy()
    prediction = group["prediction"].to_numpy()
    mean_ic = float(ic.mean()) if not ic.empty else float("nan")
    is_rank_only_benchmark = model_name == "momentum_126d"
    return {
        "n_rows": int(len(group)),
        "n_dates": int(group["date"].nunique()),
        "mean_rank_ic": mean_ic,
        "median_rank_ic": float(ic.median()) if not ic.empty else float("nan"),
        "ic_hac_se": hac_se,
        "ic_ci_low": mean_ic - 1.96 * hac_se,
        "ic_ci_high": mean_ic + 1.96 * hac_se,
        "hit_rate": float(np.mean(np.sign(target) == np.sign(prediction))),
        "rmse": (
            float("nan")
            if is_rank_only_benchmark
            else float(np.sqrt(mean_squared_error(target, prediction)))
        ),
        "oos_r2": (
            float("nan")
            if is_rank_only_benchmark
            else float(r2_score(target, prediction))
        ),
    }


def summarize_signal_metrics(predictions: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for (model, fold), group in predictions.groupby(["model", "fold"], sort=True):
        rows.append(
            {
                "model": model,
                "fold": fold,
                "is_holdout": bool(group["is_holdout"].iloc[0]),
                **_signal_metrics(group, model),
            }
        )
    for model, group in predictions.groupby("model", sort=True):
        rows.append(
            {
                "model": model,
                "fold": "all_oos",
                "is_holdout": False,
                **_signal_metrics(group, model),
            }
        )
    return pd.DataFrame(rows)


def _model_selection(
    signal_metrics: pd.DataFrame,
    tolerance: float,
) -> dict[str, Any]:
    development = signal_metrics.loc[
        (signal_metrics["fold"] != "all_oos")
        & ~signal_metrics["is_holdout"]
    ]
    mean_ic = (
        development.groupby("model")["mean_rank_ic"]
        .mean()
        .reindex(MODEL_ORDER)
    )
    best_score = float(mean_ic.max())
    eligible = [
        model
        for model in MODEL_ORDER
        if float(mean_ic.loc[model]) >= best_score - tolerance
    ]
    selected = eligible[0]
    best_price = max(
        ("momentum_126d", "elastic_price"),
        key=lambda model: float(mean_ic.loc[model]),
    )
    best_macro = max(
        ("elastic_macro", "lightgbm_macro"),
        key=lambda model: float(mean_ic.loc[model]),
    )
    return {
        "selected_model": selected,
        "selected_price_model": best_price,
        "selected_macro_model": best_macro,
        "development_mean_rank_ic": {
            model: float(value) for model, value in mean_ic.items()
        },
        "selection_metric": "mean outer-fold rank IC",
        "simpler_model_tolerance": tolerance,
    }


def run_modeling(
    frame: pd.DataFrame,
    screen: FeatureScreen,
    config: ProjectConfig,
) -> ModelingResult:
    common = frame.loc[
        frame["macro_training_ready"]
        & frame["date"].ge(pd.Timestamp(config.modeling.development_start))
    ].copy()
    universe = tuple(sorted(config.universe))
    folds = make_outer_folds(common, config)

    prediction_frames: list[pd.DataFrame] = []
    parameter_rows: list[dict[str, Any]] = []
    coefficient_rows: list[dict[str, Any]] = []
    importance_frames: list[pd.DataFrame] = []
    fold_rows: list[dict[str, Any]] = []
    experiment_rows: list[dict[str, Any]] = []

    for fold in folds:
        training = common.loc[common["date"].isin(fold.train_dates)].copy()
        test = common.loc[common["date"].isin(fold.test_dates)].copy()
        fold_rows.append(
            {
                "fold": fold.name,
                "is_holdout": fold.is_holdout,
                "train_start": training["date"].min(),
                "train_end": training["date"].max(),
                "test_start": test["date"].min(),
                "test_end": test["date"].max(),
                "train_dates": training["date"].nunique(),
                "test_dates": test["date"].nunique(),
                "purge_trading_days": config.modeling.purge_trading_days,
            }
        )
        prediction_frames.append(
            _prediction_rows(
                test,
                test["momentum_126d_rank"].to_numpy() - 0.5,
                "momentum_126d",
                fold,
            )
        )

        for model_name, include_macro in (
            ("elastic_price", False),
            ("elastic_macro", True),
        ):
            params, inner_ic, experiments = _select_elastic_parameters(
                training,
                screen.price_features,
                screen.macro_features,
                universe,
                include_macro,
                config,
            )
            experiment_rows.extend(
                {
                    "fold": fold.name,
                    "model": model_name,
                    "information_set": (
                        "price_and_macro" if include_macro else "price_only"
                    ),
                    **experiment,
                }
                for experiment in experiments
            )
            x_train = build_design_matrix(
                training,
                screen.price_features,
                screen.macro_features,
                universe,
                include_macro,
            )
            x_test = build_design_matrix(
                test,
                screen.price_features,
                screen.macro_features,
                universe,
                include_macro,
            )
            model = _elastic_pipeline(**params)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=ConvergenceWarning)
                model.fit(x_train, training[TARGET_COLUMN].to_numpy())
            prediction_frames.append(
                _prediction_rows(
                    test,
                    model.predict(x_test),
                    model_name,
                    fold,
                )
            )
            parameter_rows.append(
                {
                    "fold": fold.name,
                    "model": model_name,
                    "inner_mean_rank_ic": inner_ic,
                    "parameters": json.dumps(params, sort_keys=True),
                }
            )
            coefficients = model.named_steps["model"].coef_
            coefficient_rows.extend(
                {
                    "fold": fold.name,
                    "model": model_name,
                    "feature": feature,
                    "standardized_coefficient": float(coefficient),
                }
                for feature, coefficient in zip(
                    x_train.columns, coefficients, strict=True
                )
            )

        lgbm_params, lgbm_inner_ic, experiments = _select_lightgbm_parameters(
            training,
            screen.price_features,
            screen.macro_features,
            universe,
            config,
        )
        experiment_rows.extend(
            {
                "fold": fold.name,
                "model": "lightgbm_macro",
                "information_set": "price_and_macro",
                **experiment,
            }
            for experiment in experiments
        )
        x_train = build_design_matrix(
            training,
            screen.price_features,
            screen.macro_features,
            universe,
            True,
        )
        x_test = build_design_matrix(
            test,
            screen.price_features,
            screen.macro_features,
            universe,
            True,
        )
        lgbm_model = _lightgbm_model(
            lgbm_params, config.modeling.random_seed
        )
        lgbm_model.fit(x_train, training[TARGET_COLUMN].to_numpy())
        prediction_frames.append(
            _prediction_rows(
                test,
                lgbm_model.predict(x_test),
                "lightgbm_macro",
                fold,
            )
        )
        parameter_rows.append(
            {
                "fold": fold.name,
                "model": "lightgbm_macro",
                "inner_mean_rank_ic": lgbm_inner_ic,
                "parameters": json.dumps(lgbm_params, sort_keys=True),
            }
        )
        gain = pd.DataFrame(
            {
                "feature": x_train.columns,
                "gain_importance": lgbm_model.booster_.feature_importance(
                    importance_type="gain"
                ),
            }
        )
        gain["fold"] = fold.name
        if fold.is_holdout:
            permutation = _permutation_importance(
                lgbm_model,
                x_test,
                test,
                config.modeling.random_seed,
            )
            gain = gain.merge(permutation, on="feature", how="left")
        importance_frames.append(gain)

    predictions = pd.concat(prediction_frames, ignore_index=True)
    predictions = predictions.sort_values(
        ["date", "model", "ticker"]
    ).reset_index(drop=True)
    signal_metrics = summarize_signal_metrics(predictions)
    selection = _model_selection(
        signal_metrics, config.modeling.model_tie_ic_tolerance
    )
    feature_importance = pd.concat(importance_frames, ignore_index=True)
    if "permutation_ic_loss" not in feature_importance:
        feature_importance["permutation_ic_loss"] = np.nan
        feature_importance["base_holdout_ic"] = np.nan
    return ModelingResult(
        predictions=predictions,
        signal_metrics=signal_metrics,
        selected_parameters=pd.DataFrame(parameter_rows),
        coefficients=pd.DataFrame(coefficient_rows),
        feature_importance=feature_importance,
        fold_manifest=pd.DataFrame(fold_rows),
        experiments=pd.DataFrame(experiment_rows),
        selection=selection,
    )


def write_model_selection(path: str | Path, selection: dict[str, Any]) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(selection, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
