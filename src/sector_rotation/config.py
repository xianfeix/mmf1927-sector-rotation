from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class ModelingConfig:
    development_start: date = date(2019, 2, 12)
    holdout_start: date = date(2025, 1, 2)
    outer_test_years: tuple[int, ...] = (2021, 2022, 2023, 2024)
    purge_trading_days: int = 21
    correlation_threshold: float = 0.90
    model_tie_ic_tolerance: float = 0.005
    random_seed: int = 1927
    elastic_alpha_grid: tuple[float, ...] = (0.0001, 0.001, 0.01, 0.1)
    elastic_l1_ratio_grid: tuple[float, ...] = (0.0, 0.5, 1.0)


@dataclass(frozen=True)
class BacktestConfig:
    rebalance_trading_days: int = 21
    top_n: int = 3
    gross_exposure: float = 1.0
    primary_transaction_cost_bps: int = 5
    transaction_cost_sensitivity_bps: tuple[int, ...] = (2, 5, 10)
    beta_hedge_threshold: float = 0.20


@dataclass(frozen=True)
class ProjectConfig:
    root: Path
    start_date: date
    end_date: date
    target_horizon: int
    benchmark: str
    canonical_timezone: str
    universe: dict[str, str]
    fred_series: dict[str, str]
    fred_availability_lags: dict[str, int]
    security_master_path: Path | None = None
    fred_max_staleness: dict[str, int] = field(default_factory=dict)
    minimum_history: int = 126
    winsor_lower: float = 0.01
    winsor_upper: float = 0.99
    price_tail_threshold: float = 0.40
    modeling: ModelingConfig = field(default_factory=ModelingConfig)
    backtest: BacktestConfig = field(default_factory=BacktestConfig)

    @property
    def price_tickers(self) -> tuple[str, ...]:
        return (*self.universe, self.benchmark)


def _parse_end_date(value: str) -> date:
    if value.lower() == "today":
        return date.today()
    return date.fromisoformat(value)


def load_config(path: str | Path = "config/project.toml") -> ProjectConfig:
    config_path = Path(path).resolve()
    with config_path.open("rb") as stream:
        raw = tomllib.load(stream)

    project = raw["project"]
    start_date = date.fromisoformat(project["start_date"])
    end_date = _parse_end_date(project["end_date"])
    if end_date < start_date:
        raise ValueError("project.end_date must be on or after project.start_date")

    horizon = int(project["target_horizon_trading_days"])
    if horizon <= 0:
        raise ValueError("target_horizon_trading_days must be positive")

    universe = {ticker.upper(): name for ticker, name in raw["universe"].items()}
    benchmark = str(project["benchmark"]).upper()
    if benchmark in universe:
        raise ValueError("The benchmark must not also be a ranked universe member")

    fred_series = dict(raw["fred"])
    fred_availability_lags = {
        series_id: int(lag)
        for series_id, lag in raw["fred_availability_lag_trading_days"].items()
    }
    if set(fred_availability_lags) != set(fred_series):
        raise ValueError("Every FRED series must have exactly one availability lag")
    if any(lag < 0 for lag in fred_availability_lags.values()):
        raise ValueError("FRED availability lags cannot be negative")

    cleaning = raw.get("cleaning", {})
    security_master_path = (
        config_path.parent.parent
        / cleaning.get("security_master_path", "config/security_master.csv")
    ).resolve()
    fred_max_staleness = {
        series_id: int(days)
        for series_id, days in raw.get(
            "fred_max_staleness_trading_days", {}
        ).items()
    }
    if set(fred_max_staleness) != set(fred_series):
        raise ValueError("Every FRED series must have one maximum staleness rule")
    if any(days <= 0 for days in fred_max_staleness.values()):
        raise ValueError("FRED maximum staleness values must be positive")

    minimum_history = int(cleaning.get("minimum_history_observations", 126))
    winsor_lower = float(cleaning.get("winsor_lower_quantile", 0.01))
    winsor_upper = float(cleaning.get("winsor_upper_quantile", 0.99))
    price_tail_threshold = float(cleaning.get("price_tail_threshold", 0.40))
    if minimum_history <= 0:
        raise ValueError("minimum_history_observations must be positive")
    if not 0 <= winsor_lower < winsor_upper <= 1:
        raise ValueError("Winsor quantiles must satisfy 0 <= lower < upper <= 1")
    if price_tail_threshold <= 0:
        raise ValueError("price_tail_threshold must be positive")

    modeling_raw = raw.get("modeling", {})
    modeling = ModelingConfig(
        development_start=date.fromisoformat(
            modeling_raw.get("development_start", "2019-02-12")
        ),
        holdout_start=date.fromisoformat(
            modeling_raw.get("holdout_start", "2025-01-02")
        ),
        outer_test_years=tuple(
            int(year)
            for year in modeling_raw.get(
                "outer_test_years", [2021, 2022, 2023, 2024]
            )
        ),
        purge_trading_days=int(
            modeling_raw.get("purge_trading_days", horizon)
        ),
        correlation_threshold=float(
            modeling_raw.get("correlation_threshold", 0.90)
        ),
        model_tie_ic_tolerance=float(
            modeling_raw.get("model_tie_ic_tolerance", 0.005)
        ),
        random_seed=int(modeling_raw.get("random_seed", 1927)),
        elastic_alpha_grid=tuple(
            float(value)
            for value in modeling_raw.get(
                "elastic_alpha_grid", [0.0001, 0.001, 0.01, 0.1]
            )
        ),
        elastic_l1_ratio_grid=tuple(
            float(value)
            for value in modeling_raw.get(
                "elastic_l1_ratio_grid", [0.0, 0.5, 1.0]
            )
        ),
    )
    if modeling.development_start >= modeling.holdout_start:
        raise ValueError("modeling.development_start must precede holdout_start")
    if modeling.purge_trading_days < horizon:
        raise ValueError(
            "modeling.purge_trading_days must cover the target horizon"
        )
    if not 0 < modeling.correlation_threshold <= 1:
        raise ValueError("modeling.correlation_threshold must be in (0, 1]")
    if not modeling.outer_test_years:
        raise ValueError("modeling.outer_test_years cannot be empty")

    backtest_raw = raw.get("backtest", {})
    backtest = BacktestConfig(
        rebalance_trading_days=int(
            backtest_raw.get("rebalance_trading_days", horizon)
        ),
        top_n=int(backtest_raw.get("top_n", 3)),
        gross_exposure=float(backtest_raw.get("gross_exposure", 1.0)),
        primary_transaction_cost_bps=int(
            backtest_raw.get("primary_transaction_cost_bps", 5)
        ),
        transaction_cost_sensitivity_bps=tuple(
            int(value)
            for value in backtest_raw.get(
                "transaction_cost_sensitivity_bps", [2, 5, 10]
            )
        ),
        beta_hedge_threshold=float(
            backtest_raw.get("beta_hedge_threshold", 0.20)
        ),
    )
    if backtest.rebalance_trading_days <= 0:
        raise ValueError("backtest.rebalance_trading_days must be positive")
    if backtest.top_n <= 0 or 2 * backtest.top_n > len(universe):
        raise ValueError("backtest.top_n is incompatible with the universe")
    if backtest.gross_exposure <= 0:
        raise ValueError("backtest.gross_exposure must be positive")
    if backtest.primary_transaction_cost_bps < 0:
        raise ValueError("Transaction costs cannot be negative")
    if any(value < 0 for value in backtest.transaction_cost_sensitivity_bps):
        raise ValueError("Transaction-cost sensitivities cannot be negative")

    return ProjectConfig(
        root=config_path.parent.parent,
        start_date=start_date,
        end_date=end_date,
        target_horizon=horizon,
        benchmark=benchmark,
        canonical_timezone=str(project["canonical_timezone"]),
        universe=universe,
        fred_series=fred_series,
        fred_availability_lags=fred_availability_lags,
        security_master_path=security_master_path,
        fred_max_staleness=fred_max_staleness,
        minimum_history=minimum_history,
        winsor_lower=winsor_lower,
        winsor_upper=winsor_upper,
        price_tail_threshold=price_tail_threshold,
        modeling=modeling,
        backtest=backtest,
    )
