from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path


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
    )
