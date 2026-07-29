import hashlib
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from sector_rotation.config import ProjectConfig
from sector_rotation.panel import _align_macro, _feature_prices, build_alpha_panel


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
        minimum_history=126,
        price_tail_threshold=0.40,
    )


def _security_master(tickers: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "instrument_id": [f"ID-{ticker}" for ticker in tickers],
            "ticker": tickers,
            "sector": [
                {"XLB": "Materials", "XLK": "Technology", "SPY": "Benchmark"}[
                    ticker
                ]
                for ticker in tickers
            ],
            "cusip": [f"CUSIP-{ticker}" for ticker in tickers],
            "isin": [f"ISIN-{ticker}" for ticker in tickers],
            "listing_date": pd.to_datetime(["2000-01-01"] * len(tickers)),
            "delisting_date": [pd.NaT] * len(tickers),
            "source_url": ["https://example.com"] * len(tickers),
        }
    )


def _price_rows(
    ticker: str, dates: pd.DatetimeIndex, daily_growth: float
) -> pd.DataFrame:
    close = 100 * daily_growth ** np.arange(len(dates))
    return pd.DataFrame(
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


def test_macro_alignment_waits_until_next_session_and_expires_stale_values() -> None:
    macro = pd.DataFrame(
        {
            "observation_date": pd.to_datetime(["2024-01-02"]),
            "release_date": pd.to_datetime(["2024-01-03"]),
            "release_before_observation": [False],
            "series_id": ["DGS10"],
            "value": [4.0],
            "source_snapshot_id": ["test"],
        }
    )
    dates = pd.Series(pd.bdate_range("2024-01-02", periods=5))

    aligned = _align_macro(macro, dates, {"DGS10": 1})

    values = aligned["macro_level_DGS10_asof"].tolist()
    assert np.isnan(values[0])
    assert np.isnan(values[1])
    assert values[2:4] == [4.0, 4.0]
    assert np.isnan(values[4])
    assert aligned["macro_DGS10_available_date"].iloc[2] == pd.Timestamp(
        "2024-01-04"
    )
    assert aligned["macro_DGS10_stale"].tolist() == [
        False,
        False,
        False,
        False,
        True,
    ]


def test_next_open_target_is_relative_to_benchmark() -> None:
    dates = pd.bdate_range("2024-01-02", periods=50)
    rows = [
        _price_rows(ticker, dates, growth)
        for ticker, growth in (
            ("XLB", 1.002),
            ("XLK", 1.001),
            ("SPY", 1.0005),
        )
    ]

    featured = _feature_prices(
        pd.concat(rows, ignore_index=True),
        pd.DataFrame(),
        _config(),
        _security_master(["XLB", "XLK", "SPY"]),
    )
    first_xlb = featured.loc[featured["ticker"] == "XLB"].iloc[0]
    expected = (1.002**20 - 1) - (1.0005**20 - 1)

    assert np.isclose(
        first_xlb["target_relative_return_21d_next_open"], expected
    )


def test_split_adjustment_prevents_artificial_return_crash() -> None:
    dates = pd.bdate_range("2024-01-02", periods=3)
    prices = pd.DataFrame(
        {
            "ticker": ["XLB"] * 3 + ["SPY"] * 3,
            "date": list(dates) * 2,
            "vendor_timestamp_utc": list(dates.tz_localize("UTC")) * 2,
            "open": [100.0, 50.0, 51.0, 100.0, 100.0, 101.0],
            "high": [101.0, 51.0, 52.0, 101.0, 101.0, 102.0],
            "low": [99.0, 49.0, 50.0, 99.0, 99.0, 100.0],
            "close": [100.0, 50.0, 51.0, 100.0, 100.0, 101.0],
            "adj_close": [50.0, 50.0, 51.0, 100.0, 100.0, 101.0],
            "volume": [1000] * 6,
            "source_snapshot_id": ["test"] * 6,
            "exchange_timezone": ["America/New_York"] * 6,
        }
    )
    actions = pd.DataFrame(
        {
            "ticker": ["XLB"],
            "date": [dates[1]],
            "cash_dividend": [pd.NA],
            "split_ratio": [2.0],
        }
    )

    featured = _feature_prices(
        prices,
        actions,
        _config(),
        _security_master(["XLB", "SPY"]),
    )
    xlb = featured.loc[featured["ticker"] == "XLB"].reset_index(drop=True)

    assert xlb["raw_close_return_1d"].iloc[1] == -0.5
    assert xlb["return_1d"].iloc[1] == 0.0
    assert xlb["adjustment_factor"].tolist() == [0.5, 1.0, 1.0]
    assert xlb["split_event"].tolist() == [False, True, False]


def test_parquet_round_trip_preserves_day2_types(tmp_path) -> None:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-02", "2024-01-03"]),
            "history_observations": pd.Series([1, pd.NA], dtype="Int16"),
            "feature_ready": [False, True],
            "instrument_id": ["ID-XLB", "ID-XLK"],
        }
    )
    path = tmp_path / "panel.parquet"

    frame.to_parquet(path, engine="pyarrow", compression="zstd", index=False)
    restored = pd.read_parquet(path)

    assert restored.dtypes.astype(str).to_dict() == frame.dtypes.astype(str).to_dict()
    pd.testing.assert_frame_equal(restored, frame)


def test_full_day2_build_writes_parquet_schema_quality_and_lineage(
    tmp_path, monkeypatch
) -> None:
    dates = pd.bdate_range("2024-01-02", periods=50)
    raw_dir = tmp_path / "data" / "raw"
    yahoo_dir = raw_dir / "yahoo_finance" / "base"
    alfred_dir = raw_dir / "alfred_initial_release" / "composite"
    yahoo_dir.mkdir(parents=True)
    alfred_dir.mkdir(parents=True)

    entries = []
    for ticker, growth in (("XLB", 1.002), ("SPY", 1.0005)):
        close = 100 * growth ** np.arange(len(dates))
        timestamps = [
            int((timestamp + pd.Timedelta(hours=14, minutes=30)).tz_localize("UTC").timestamp())
            for timestamp in dates
        ]
        payload = {
            "chart": {
                "error": None,
                "result": [
                    {
                        "meta": {"exchangeTimezoneName": "America/New_York"},
                        "timestamp": timestamps,
                        "indicators": {
                            "quote": [
                                {
                                    "open": close.tolist(),
                                    "high": (close * 1.01).tolist(),
                                    "low": (close * 0.99).tolist(),
                                    "close": close.tolist(),
                                    "volume": [1000] * len(dates),
                                }
                            ],
                            "adjclose": [{"adjclose": close.tolist()}],
                        },
                    }
                ],
            }
        }
        path = yahoo_dir / f"{ticker}.json"
        body = json.dumps(payload).encode()
        path.write_bytes(body)
        entries.append(
            {
                "source": "yahoo_finance_chart",
                "dataset_id": ticker,
                "raw_path": path.relative_to(tmp_path).as_posix(),
                "sha256": hashlib.sha256(body).hexdigest(),
                "source_snapshot_id": "base",
            }
        )

    observations = [
        {
            "date": timestamp.strftime("%Y-%m-%d"),
            "realtime_start": timestamp.strftime("%Y-%m-%d"),
            "realtime_end": "9999-12-31",
            "value": str(4.0 + index / 1000),
        }
        for index, timestamp in enumerate(dates)
    ]
    alfred_path = alfred_dir / "DGS10.json"
    alfred_body = json.dumps({"observations": observations}).encode()
    alfred_path.write_bytes(alfred_body)
    entries.append(
        {
            "source": "alfred_initial_release_json",
            "dataset_id": "DGS10",
            "raw_path": alfred_path.relative_to(tmp_path).as_posix(),
            "sha256": hashlib.sha256(alfred_body).hexdigest(),
            "source_snapshot_id": "composite",
        }
    )
    manifest = {
        "schema_version": 2,
        "snapshot_id": "composite",
        "parent_snapshot_id": "base",
        "status": "complete",
        "entries": entries,
    }
    manifest_path = raw_dir / "manifests" / "composite.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    master_path = tmp_path / "config" / "security_master.csv"
    master_path.parent.mkdir(parents=True)
    master = _security_master(["XLB", "SPY"])
    master.to_csv(master_path, index=False)
    config_path = master_path.parent / "project.toml"
    config_path.write_text("synthetic test config", encoding="utf-8")
    config = ProjectConfig(
        root=tmp_path,
        start_date=date(2024, 1, 1),
        end_date=date(2024, 12, 31),
        target_horizon=21,
        benchmark="SPY",
        canonical_timezone="UTC",
        universe={"XLB": "Materials"},
        fred_series={"DGS10": "10-year yield"},
        fred_availability_lags={"DGS10": 1},
        security_master_path=master_path,
        fred_max_staleness={"DGS10": 5},
        minimum_history=21,
    )
    monkeypatch.setattr(
        "sector_rotation.panel._git_state", lambda _: ("a" * 40, True)
    )
    output = tmp_path / "data" / "processed" / "panel.parquet"

    report = build_alpha_panel(config, manifest_path, output)
    restored = pd.read_parquet(output)

    assert report["rows"] == 50
    assert report["future_macro_joins"] == 0
    assert restored["instrument_id"].unique().tolist() == ["ID-XLB"]
    available = restored["macro_DGS10_available_date"].notna()
    assert (
        restored.loc[available, "macro_DGS10_available_date"]
        <= restored.loc[available, "date"]
    ).all()
    assert Path(report["derived_manifest_path"]).name == (
        "composite_aaaaaaaaaaaa.json"
    )
    assert (tmp_path / report["derived_manifest_path"]).exists()
