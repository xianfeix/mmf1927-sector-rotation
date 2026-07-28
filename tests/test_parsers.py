import json

import pandas as pd

from sector_rotation.parsers import (
    parse_alfred_initial_release,
    parse_fred_series,
    parse_yahoo_actions,
    parse_yahoo_prices,
)


def test_parse_yahoo_prices_preserves_timestamp_and_adjusted_close(tmp_path) -> None:
    timestamps = [
        int(pd.Timestamp("2024-01-02 14:30", tz="UTC").timestamp()),
        int(pd.Timestamp("2024-01-03 14:30", tz="UTC").timestamp()),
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
                                "open": [10.0, 10.5],
                                "high": [11.0, 11.5],
                                "low": [9.5, 10.0],
                                "close": [10.5, 11.0],
                                "volume": [100, 120],
                            }
                        ],
                        "adjclose": [{"adjclose": [10.25, 10.75]}],
                    },
                }
            ],
        }
    }
    path = tmp_path / "XLB.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    frame = parse_yahoo_prices(path, "XLB", "20260727T220000Z")

    assert frame["ticker"].tolist() == ["XLB", "XLB"]
    assert frame["date"].astype(str).tolist() == ["2024-01-02", "2024-01-03"]
    assert frame["adj_close"].tolist() == [10.25, 10.75]
    assert str(frame["vendor_timestamp_utc"].dt.tz) == "UTC"


def test_parse_fred_series_accepts_current_graph_header(tmp_path) -> None:
    path = tmp_path / "DGS10.csv"
    path.write_text("observation_date,DGS10\n2024-01-02,3.95\n2024-01-03,.\n", encoding="utf-8")

    frame = parse_fred_series(path, "DGS10", "20260727T220000Z")

    assert frame["series_id"].unique().tolist() == ["DGS10"]
    assert frame["value"].iloc[0] == 3.95
    assert pd.isna(frame["value"].iloc[1])


def test_parse_alfred_preserves_initial_release_dates(tmp_path) -> None:
    payload = {
        "observations": [
            {
                "date": "2024-01-02",
                "realtime_start": "2024-01-03",
                "realtime_end": "2024-02-01",
                "value": "3.95",
            },
            {
                "date": "2024-01-03",
                "realtime_start": "2024-01-04",
                "realtime_end": "2024-02-01",
                "value": ".",
            },
        ]
    }
    path = tmp_path / "DGS10.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    frame = parse_alfred_initial_release(path, "DGS10", "test")

    assert frame["observation_date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2024-01-02",
        "2024-01-03",
    ]
    assert frame["release_date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2024-01-03",
        "2024-01-04",
    ]
    assert not frame["release_before_observation"].any()
    assert frame["value"].iloc[0] == 3.95
    assert pd.isna(frame["value"].iloc[1])


def test_parse_alfred_accepts_empty_realtime_chunk(tmp_path) -> None:
    path = tmp_path / "DGS10.json"
    path.write_text(json.dumps({"observations": []}), encoding="utf-8")

    frame = parse_alfred_initial_release(path, "DGS10", "test")

    assert frame.empty
    assert "release_before_observation" in frame


def test_parse_alfred_treats_pre_series_vendor_error_as_empty_chunk(
    tmp_path,
) -> None:
    payload = {
        "error_code": 400,
        "error_message": (
            "Bad Request. The series does not exist in ALFRED but may exist in FRED."
        ),
    }
    path = tmp_path / "DGS10.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    frame = parse_alfred_initial_release(path, "DGS10", "test")

    assert frame.empty


def test_parse_yahoo_actions_preserves_dividends_and_splits(tmp_path) -> None:
    dividend_time = int(pd.Timestamp("2024-01-03 14:30", tz="UTC").timestamp())
    split_time = int(pd.Timestamp("2024-01-04 14:30", tz="UTC").timestamp())
    payload = {
        "chart": {
            "error": None,
            "result": [
                {
                    "meta": {"exchangeTimezoneName": "America/New_York"},
                    "events": {
                        "dividends": {
                            str(dividend_time): {
                                "amount": 0.25,
                                "date": dividend_time,
                            }
                        },
                        "splits": {
                            str(split_time): {
                                "date": split_time,
                                "numerator": 2.0,
                                "denominator": 1.0,
                                "splitRatio": "2:1",
                            }
                        },
                    },
                }
            ],
        }
    }
    path = tmp_path / "XLB.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    actions = parse_yahoo_actions(path, "XLB", "test")

    assert actions["action_type"].tolist() == ["dividend", "split"]
    assert actions.loc[actions["action_type"] == "dividend", "cash_dividend"].iloc[0] == 0.25
    assert actions.loc[actions["action_type"] == "split", "split_ratio"].iloc[0] == 2.0
