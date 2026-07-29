from datetime import date
from pathlib import Path

import pytest

from sector_rotation.config import ProjectConfig
from sector_rotation.sources import (
    _alfred_initial_release_urls,
    _realtime_chunks,
    pull_alfred_snapshot,
)


def _config(root: Path) -> ProjectConfig:
    return ProjectConfig(
        root=root,
        start_date=date(2024, 1, 1),
        end_date=date(2024, 12, 31),
        target_horizon=21,
        benchmark="SPY",
        canonical_timezone="UTC",
        universe={"XLB": "Materials"},
        fred_series={"DGS10": "10-year yield"},
        fred_availability_lags={"DGS10": 1},
    )


def test_alfred_url_keeps_api_key_out_of_safe_url() -> None:
    secret = "a" * 32
    request_url, safe_url = _alfred_initial_release_urls(
        "DGS10", date(2024, 1, 1), date(2024, 12, 31), secret
    )

    assert secret in request_url
    assert secret not in safe_url
    assert "api_key" not in safe_url
    assert "output_type=4" in safe_url
    assert "realtime_start=2024-01-01" in safe_url
    assert "realtime_end=2024-12-31" in safe_url


def test_alfred_url_can_chunk_realtime_separately_from_observations() -> None:
    _, safe_url = _alfred_initial_release_urls(
        "DGS10",
        date(2004, 1, 1),
        date(2026, 7, 28),
        "a" * 32,
        realtime_start=date(2019, 1, 1),
        realtime_end=date(2023, 12, 31),
    )

    assert "observation_start=2004-01-01" in safe_url
    assert "observation_end=2026-07-28" in safe_url
    assert "realtime_start=2019-01-01" in safe_url
    assert "realtime_end=2023-12-31" in safe_url


def test_realtime_chunks_are_contiguous_and_bounded() -> None:
    chunks = _realtime_chunks(
        date(2004, 1, 1),
        date(2014, 3, 15),
        years=5,
    )

    assert chunks == (
        (date(2004, 1, 1), date(2008, 12, 31)),
        (date(2009, 1, 1), date(2013, 12, 31)),
        (date(2014, 1, 1), date(2014, 3, 15)),
    )


def test_missing_fred_key_fails_before_creating_raw_directories(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.delenv("FRED_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="FRED_API_KEY is required"):
        pull_alfred_snapshot(
            _config(tmp_path),
            tmp_path / "does-not-exist.json",
            snapshot_id="20240101T000000Z",
        )

    assert not (tmp_path / "data").exists()
