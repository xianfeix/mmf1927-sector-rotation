from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from sector_rotation.config import ProjectConfig
from sector_rotation.panel import _align_macro, _feature_prices


def _config() -> ProjectConfig:
    return ProjectConfig(
        root=Path("."),
        start_date=date(2024, 1, 1),
        end_date=date(2024, 12, 31),
        target_horizon=21,
        benchmark="SPY",
        canonical_timezone="UTC",
        universe={"XLB": "Materials", "XLK": "Technology"},
        fred_series={"DGS10": "10-year yield"},
        fred_availability_lags={"DGS10": 1},
    )


def test_macro_alignment_forward_fills_then_lags_one_trading_day() -> None:
    macro = pd.DataFrame(
        {
            "observation_date": pd.to_datetime(["2024-01-02", "2024-01-03"]),
            "series_id": ["DGS10", "DGS10"],
            "value": [4.0, 4.1],
            "source_snapshot_id": ["test", "test"],
        }
    )
    dates = pd.Series(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]))

    aligned = _align_macro(macro, dates, {"DGS10": 1})

    values = aligned["macro_level_DGS10_asof"].tolist()
    assert np.isnan(values[0])
    assert values[1:] == [4.0, 4.1]


def test_forward_target_is_relative_to_benchmark() -> None:
    dates = pd.bdate_range("2024-01-02", periods=50)
    rows = []
    for ticker, daily_growth in (("XLB", 1.002), ("XLK", 1.001), ("SPY", 1.0005)):
        close = 100 * daily_growth ** np.arange(len(dates))
        rows.append(
            pd.DataFrame(
                {
                    "ticker": ticker,
                    "date": dates,
                    "vendor_timestamp_utc": dates.tz_localize("UTC"),
                    "open": close,
                    "high": close * 1.01,
                    "low": close * 0.99,
                    "close": close,
                    "adj_close": close,
                    "volume": 1000,
                    "source_snapshot_id": "test",
                    "exchange_timezone": "America/New_York",
                }
            )
        )

    featured = _feature_prices(pd.concat(rows, ignore_index=True), _config())
    first_xlb = featured.loc[featured["ticker"] == "XLB"].iloc[0]
    expected = 1.002**21 - 1.0005**21

    assert np.isclose(first_xlb["target_relative_return_21d"], expected)
