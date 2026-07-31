import io
import json
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sector_rotation.config import ProjectConfig
from sector_rotation.ff_factors import (
    DATASETS,
    PRIMARY_DATASET,
    parse_factor_csv,
    pull_ff_snapshot,
    summarize_factors,
    validate_factors,
)

FIVE_FACTOR_PREAMBLE = """This file was created by using the 202605 CRSP database.
The Tbill return is the simple daily rate.

,Mkt-RF,SMB,HML,RMW,CMA,RF
"""
MOMENTUM_PREAMBLE = """This file was created by using the 202605 CRSP database.  It,,
contains a momentum factor.,,
,,
Missing data are indicated by -99.99 or -999.,,
,,
,Mom,
"""


def _sessions(start: str = "2019-01-01", end: str = "2023-12-29") -> pd.DatetimeIndex:
    """Weekdays minus a sprinkling of holidays, so a year lands near 250 rows."""
    weekdays = pd.bdate_range(start, end)
    return weekdays[weekdays.dayofyear % 26 != 0]


def _five_factor_zip(
    sessions: pd.DatetimeIndex | None = None,
    with_annual_block: bool = True,
    sentinel_on: int | None = None,
    seed: int = 3,
) -> bytes:
    """A synthetic five-factor CSV in French's layout, in percent units."""
    sessions = _sessions() if sessions is None else sessions
    rng = np.random.default_rng(seed)
    lines = [FIVE_FACTOR_PREAMBLE.rstrip("\n")]
    for index, session in enumerate(sessions):
        values = rng.normal(0.03, 1.0, 5).round(2)
        if sentinel_on is not None and index == sentinel_on:
            values = np.array([-99.99, -999.0, 0.1, 0.2, 0.3])
        row = ",".join(f"{value:8.2f}" for value in values)
        # Real RF prints as 0.00 through the zero-rate years, which is what the
        # quiet-period assertion is calibrated against.
        risk_free = 0.0 if session.year in (2020, 2021) else 0.01
        lines.append(f"{session.strftime('%Y%m%d')},{row},{risk_free:8.2f}")

    if with_annual_block:
        # French appends an annual block behind a blank line in some files. A
        # four-digit year here must never reach the parsed frame.
        lines += ["", "  Annual Factors: January-December ", "", ",Mkt-RF,SMB,HML,RMW,CMA,RF"]
        for year in range(2019, 2024):
            lines.append(f"{year},   10.00,    1.00,   -2.00,    3.00,    0.50,    1.00")
    lines += ["", "Copyright 2026 Eugene F. Fama and Kenneth R. French"]

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "F-F_Research_Data_5_Factors_2x3_daily.csv", "\r\n".join(lines) + "\r\n"
        )
    return buffer.getvalue()


def _momentum_zip(sessions: pd.DatetimeIndex | None = None, seed: int = 8) -> bytes:
    """Momentum's layout differs: longer preamble and a trailing empty column."""
    sessions = _sessions() if sessions is None else sessions
    rng = np.random.default_rng(seed)
    lines = [MOMENTUM_PREAMBLE.rstrip("\n")]
    for session in sessions:
        lines.append(f"{session.strftime('%Y%m%d')},{rng.normal(0, 1.0):.2f},")
    lines += [",,", "Copyright 2026 Eugene F. Fama and Kenneth R. French,,"]

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("F-F_Momentum_Factor_daily.csv", "\r\n".join(lines) + "\r\n")
    return buffer.getvalue()


def _good_frame() -> pd.DataFrame:
    frame, _ = parse_factor_csv(_five_factor_zip(), PRIMARY_DATASET)
    return frame


def _config(root: Path) -> ProjectConfig:
    return ProjectConfig(
        root=root,
        start_date=date(2004, 1, 1),
        end_date=date(2026, 7, 27),
        target_horizon=21,
        benchmark="SPY",
        canonical_timezone="UTC",
        universe={"XLB": "Materials"},
        fred_series={"DGS10": "10-year yield"},
        fred_availability_lags={"DGS10": 1},
    )


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def test_parser_skips_the_preamble_and_finds_the_real_header() -> None:
    frame, report = parse_factor_csv(_five_factor_zip(), PRIMARY_DATASET)

    assert list(frame.columns) == ["date", "mkt_rf", "smb", "hml", "rmw", "cma", "rf"]
    assert report["header"].strip().startswith(",Mkt-RF")
    assert report["first_data_line_index"] > report["header_line_index"]


def test_percent_is_converted_to_decimal_exactly_once() -> None:
    sessions = pd.DatetimeIndex(["2020-01-02", "2020-01-03"])
    lines = [
        FIVE_FACTOR_PREAMBLE.rstrip("\n"),
        "20200102,    1.50,    0.25,   -0.75,    0.10,   -0.20,    0.01",
        "20200103,   -2.00,    0.50,    0.30,   -0.40,    0.60,    0.01",
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("F-F_Research_Data_5_Factors_2x3_daily.csv", "\r\n".join(lines))

    frame, _ = parse_factor_csv(buffer.getvalue(), PRIMARY_DATASET)

    assert len(frame) == len(sessions)
    assert frame["mkt_rf"].tolist() == pytest.approx([0.015, -0.02])
    assert frame["rf"].tolist() == pytest.approx([0.0001, 0.0001])


def test_annual_block_never_reaches_the_parsed_frame() -> None:
    sessions = _sessions()
    frame, report = parse_factor_csv(_five_factor_zip(with_annual_block=True), "ff5")

    assert report["stop_reason"] == "non_daily_row"
    assert len(frame) == len(sessions)
    assert frame["date"].max() == sessions[-1]
    # A leaked annual row would show up as a four-digit year parsed as a date and
    # as a huge gap between consecutive observations.
    assert frame["date"].diff().dt.days.max() <= 10


def test_sentinels_become_missing_and_are_counted() -> None:
    frame, report = parse_factor_csv(_five_factor_zip(sentinel_on=5), "ff5")

    assert report["sentinels_found"]["Mkt-RF"] == 1
    assert report["sentinels_found"]["SMB"] == 1
    assert np.isnan(frame["mkt_rf"].iloc[5])
    assert np.isnan(frame["smb"].iloc[5])
    # The row survives so the daily calendar is not silently punctured.
    assert frame["date"].iloc[5] == _sessions()[5]
    assert not frame["mkt_rf"].isin([-99.99, -0.9999]).any()


def test_momentum_layout_with_trailing_commas_parses() -> None:
    frame, report = parse_factor_csv(_momentum_zip(), "mom")

    assert list(frame.columns) == ["date", "mom"]
    assert report["preamble_lines"] > 4
    assert frame["mom"].abs().max() < 0.2


def test_a_zip_without_a_date_row_is_rejected() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("empty.csv", "header only\n,Mkt-RF,SMB\n")

    with pytest.raises(ValueError, match="no eight-digit date row"):
        parse_factor_csv(buffer.getvalue(), "broken")


# ---------------------------------------------------------------------------
# The seven validation checks
# ---------------------------------------------------------------------------


def test_all_checks_pass_on_a_well_formed_frame() -> None:
    frame = _good_frame()

    report = validate_factors(frame, today=date(2024, 1, 15))

    assert report["all_passed"], report["checks"]
    assert set(report["checks"]) == {
        "monotonic_dates",
        "no_annual_block_leakage",
        "market_scale",
        "risk_free",
        "no_surviving_sentinels",
        "row_density",
        "recency",
    }


def test_duplicate_or_unsorted_dates_fail_the_monotonic_check() -> None:
    frame = pd.concat([_good_frame(), _good_frame().head(1)], ignore_index=True)

    report = validate_factors(frame, today=date(2024, 1, 15))

    assert not report["checks"]["monotonic_dates"]["passed"]
    assert report["checks"]["monotonic_dates"]["duplicates"] == 1


def test_a_leaked_annual_row_is_caught_by_the_gap_check() -> None:
    frame = _good_frame()
    leaked = pd.DataFrame({"date": [pd.Timestamp("2025-06-01")], "mkt_rf": [0.1]})
    frame = pd.concat([frame, leaked], ignore_index=True)

    report = validate_factors(frame, today=date(2025, 7, 1))

    assert not report["checks"]["no_annual_block_leakage"]["passed"]
    assert report["checks"]["no_annual_block_leakage"]["largest_gap_days"] > 300


def test_scale_check_catches_a_missing_or_doubled_conversion() -> None:
    frame = _good_frame()

    as_percent = frame.assign(mkt_rf=frame["mkt_rf"] * 100)
    twice_converted = frame.assign(mkt_rf=frame["mkt_rf"] / 100)

    assert not validate_factors(as_percent, today=date(2024, 1, 15))["checks"][
        "market_scale"
    ]["passed"]
    assert not validate_factors(twice_converted, today=date(2024, 1, 15))["checks"][
        "market_scale"
    ]["passed"]


def test_negative_risk_free_fails() -> None:
    frame = _good_frame()
    frame.loc[10, "rf"] = -0.001

    report = validate_factors(frame, today=date(2024, 1, 15))

    assert not report["checks"]["risk_free"]["passed"]


def test_surviving_sentinels_fail() -> None:
    frame = _good_frame()
    frame.loc[3, "smb"] = -0.9999

    report = validate_factors(frame, today=date(2024, 1, 15))

    assert not report["checks"]["no_surviving_sentinels"]["passed"]
    assert report["checks"]["no_surviving_sentinels"]["by_column"]["smb"] == 1


def test_a_stale_file_fails_the_recency_check() -> None:
    frame = _good_frame()

    report = validate_factors(frame, today=date(2025, 12, 31))

    assert not report["checks"]["recency"]["passed"]
    assert report["checks"]["recency"]["days_behind_today"] > 90


def test_row_density_reports_partial_first_and_last_years() -> None:
    report = validate_factors(_good_frame(), today=date(2024, 1, 15))

    density = report["checks"]["row_density"]
    assert density["passed"]
    assert 240 <= density["median_rows_per_year"] <= 260


# ---------------------------------------------------------------------------
# Raw-layer policy
# ---------------------------------------------------------------------------


def test_an_existing_snapshot_is_never_overwritten(tmp_path: Path) -> None:
    config = _config(tmp_path)
    snapshot_id = "20260730T120000Z"
    directory = tmp_path / "data" / "raw" / "fama_french" / snapshot_id
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text("{}", encoding="utf-8")

    # Raises before any network call, so this test never reaches the internet.
    with pytest.raises(FileExistsError, match="never overwritten"):
        pull_ff_snapshot(config, snapshot_id=snapshot_id)


def test_a_malformed_snapshot_id_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="snapshot_id must use"):
        pull_ff_snapshot(_config(tmp_path), snapshot_id="2026-07-30")


def test_dataset_urls_point_at_the_french_library() -> None:
    assert PRIMARY_DATASET in DATASETS
    for url in DATASETS.values():
        assert url.startswith("https://mba.tuck.dartmouth.edu/")
        assert url.endswith("_CSV.zip")


def test_manifest_written_outside_the_shared_snapshot_registry(tmp_path: Path) -> None:
    """The Yahoo/ALFRED registry must not gain unrelated manifests.

    ``validation.find_manifest`` returns the newest manifest in
    ``data/raw/manifests``, so a factor manifest landing there would change which
    snapshot the panel and feature builds pick up by default.
    """
    config = _config(tmp_path)
    registry = tmp_path / "data" / "raw" / "manifests"
    registry.mkdir(parents=True)

    with pytest.raises(FileExistsError):
        directory = tmp_path / "data" / "raw" / "fama_french" / "20260730T120000Z"
        directory.mkdir(parents=True)
        pull_ff_snapshot(config, snapshot_id="20260730T120000Z")

    assert list(registry.glob("*.json")) == []


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def test_summary_reports_coverage_and_moments() -> None:
    summary = summarize_factors(_good_frame())

    assert summary["rows"] > 1000
    assert summary["units"] == "decimal daily returns"
    assert set(summary["statistics"]) == {"mkt_rf", "smb", "hml", "rmw", "cma", "rf"}
    assert summary["statistics"]["mkt_rf"]["std"] < 0.05


def test_parse_report_is_json_serialisable() -> None:
    _, report = parse_factor_csv(_five_factor_zip(), PRIMARY_DATASET)

    assert json.loads(json.dumps(report, default=str))["stop_reason"] == "non_daily_row"


def test_a_known_short_year_is_explained_not_ignored() -> None:
    """1968 is short for a documented reason, but 1975 would not be."""
    frame = _good_frame()
    short = frame[~((frame["date"].dt.year == 2022) & (frame["date"].dt.month >= 10))]

    report = validate_factors(short, today=date(2024, 1, 15))
    density = report["checks"]["row_density"]

    assert not density["passed"]
    assert 2022 in density["unexplained_years"]
