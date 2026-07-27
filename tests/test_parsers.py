import json

import pandas as pd

from sector_rotation.parsers import parse_fred_series, parse_yahoo_prices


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
