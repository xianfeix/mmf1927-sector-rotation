"""Fama-French daily factor returns: raw pull and parse.

Step 1 of the factor-exposure baseline. This module only sources and parses the
data. Rolling betas, factor-return forecasts, scoring, and portfolio
construction all belong to step 2 and are deliberately absent here.

Why this source at all
----------------------
Ranking eleven sector ETFs on size, value, profitability, or investment would
need point-in-time ETF holdings and constituent fundamentals, neither of which
is freely available and both of which were rejected on Day 1. Borrowing Fama and
French's already-constructed factor returns lets a later step estimate each
ETF's rolling *exposure* to SMB, HML, RMW, and CMA from prices alone.

Raw-layer policy
----------------
Follows the Day 1 discipline: every pull writes a new UTC-stamped snapshot
directory, the vendor bytes are stored exactly as received, and an existing
snapshot is never overwritten. The snapshot manifest is written *inside* the
snapshot directory rather than into ``data/raw/manifests/``, because
:func:`sector_rotation.validation.find_manifest` treats that directory as the
Yahoo/ALFRED snapshot registry and returns the newest entry it finds. Adding an
unrelated manifest there would silently change which snapshot the panel and
feature builds pick up by default.

Point-in-time limitation
------------------------
French's files are published with a lag and are revised as the underlying CRSP
data is updated. There is no ALFRED-style vintage archive, so unlike the macro
series in this project it is impossible to reconstruct what this file said on a
past date. The retrieval timestamp is recorded in the manifest, and the
limitation is disclosed in ``docs/DATA_SOURCES.md``; it cannot be fixed.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sector_rotation.config import ProjectConfig

LIBRARY_URL = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html"
)
FTP_ROOT = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp"
DATASETS: dict[str, str] = {
    "F-F_Research_Data_5_Factors_2x3_daily": (
        f"{FTP_ROOT}/F-F_Research_Data_5_Factors_2x3_daily_CSV.zip"
    ),
    "F-F_Momentum_Factor_daily": f"{FTP_ROOT}/F-F_Momentum_Factor_daily_CSV.zip",
}
PRIMARY_DATASET = "F-F_Research_Data_5_Factors_2x3_daily"
MOMENTUM_DATASET = "F-F_Momentum_Factor_daily"

SNAPSHOT_FORMAT = "%Y%m%dT%H%M%SZ"
USER_AGENT = "MMF1927H-course-project/1.0"
PERCENT_SCALE = 100.0
# French documents these in the file preamble: "Missing data are indicated by
# -99.99 or -999." They are sentinels in percent units, so they are removed
# before the percent-to-decimal conversion, never after.
SENTINEL_VALUES = (-99.99, -99.9, -999.0, -9999.0)
DATE_ROW = re.compile(r"^\s*(\d{8})\s*,")

COLUMN_NAMES = {
    "Mkt-RF": "mkt_rf",
    "SMB": "smb",
    "HML": "hml",
    "RMW": "rmw",
    "CMA": "cma",
    "RF": "rf",
    "Mom": "mom",
    "Mom   ": "mom",
}
FACTOR_COLUMNS = ("mkt_rf", "smb", "hml", "rmw", "cma", "rf", "mom")

# Calendar years whose session count genuinely falls outside the usual 240-260
# band. Listed explicitly so the density check stays tight enough to catch a
# broken parse, without a real market event being mistaken for one. Verified
# against the pulled file rather than assumed: 1968 contains 28 Wednesdays
# against roughly 51 of every other weekday, and only 6 Wednesdays between June
# and December, which is the NYSE paperwork-crisis Wednesday closure programme.
SHORT_TRADING_YEARS: dict[int, str] = {
    1968: (
        "NYSE closed on Wednesdays for much of June-December 1968 to clear the "
        "back-office paperwork backlog; 226 sessions, 28 of them Wednesdays."
    )
}

POINT_IN_TIME_CAVEAT = (
    "Published with a lag and revised as CRSP updates. No vintage archive "
    "exists, so the file as it stood on a past date cannot be reconstructed. "
    "Only the retrieval timestamp is knowable."
)
ACCESS_NOTE = (
    "Free public download, no key or account. Copyright Eugene F. Fama and "
    "Kenneth R. French; redistribute derived results, not the raw file."
)


@dataclass(frozen=True)
class Response:
    """A single HTTP response, kept verbatim."""

    url: str
    status: int
    body: bytes
    content_type: str | None
    etag: str | None
    last_modified: str | None
    requested_at_utc: str
    received_at_utc: str


def _utc_timestamp() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def download(url: str, timeout: int = 60) -> Response:
    """Fetch one URL and return the response with its bytes untouched."""
    requested_at = _utc_timestamp()
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        body = response.read()
        return Response(
            url=url,
            status=int(response.status),
            body=body,
            content_type=response.headers.get("Content-Type"),
            etag=response.headers.get("ETag"),
            last_modified=response.headers.get("Last-Modified"),
            requested_at_utc=requested_at,
            received_at_utc=_utc_timestamp(),
        )


def _validate_snapshot_id(snapshot_id: str) -> None:
    try:
        parsed = datetime.strptime(snapshot_id, SNAPSHOT_FORMAT).replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError(f"snapshot_id must use {SNAPSHOT_FORMAT}") from exc
    if parsed.strftime(SNAPSHOT_FORMAT) != snapshot_id:
        raise ValueError(f"snapshot_id must use {SNAPSHOT_FORMAT}")


def snapshot_root(config: ProjectConfig) -> Path:
    return config.root / "data" / "raw" / "fama_french"


def pull_ff_snapshot(
    config: ProjectConfig,
    snapshot_id: str | None = None,
    datasets: dict[str, str] | None = None,
    timeout: int = 60,
) -> Path:
    """Download the factor files into a new raw snapshot and return its manifest."""
    started = datetime.now(UTC)
    snapshot_id = snapshot_id or started.strftime(SNAPSHOT_FORMAT)
    _validate_snapshot_id(snapshot_id)
    datasets = datasets or DATASETS

    directory = snapshot_root(config) / snapshot_id
    manifest_path = directory / "manifest.json"
    if directory.exists():
        raise FileExistsError(
            f"Snapshot {snapshot_id} already exists; raw snapshots are never overwritten"
        )

    entries: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    bodies: dict[str, bytes] = {}
    for dataset_id, url in sorted(datasets.items()):
        try:
            response = download(url, timeout=timeout)
        except (urllib.error.URLError, TimeoutError) as exc:
            errors.append(
                {"dataset_id": dataset_id, "request_url": url, "error": repr(exc)}
            )
            continue
        bodies[dataset_id] = response.body
        entries.append(
            {
                "source": "fama_french_data_library",
                "dataset_id": dataset_id,
                "request_url": url,
                "library_page": LIBRARY_URL,
                "http_status": response.status,
                "requested_at_utc": response.requested_at_utc,
                "received_at_utc": response.received_at_utc,
                "content_type": response.content_type,
                "etag": response.etag,
                "last_modified": response.last_modified,
                "bytes": len(response.body),
                "sha256": hashlib.sha256(response.body).hexdigest(),
                "raw_path": (
                    (directory / f"{dataset_id}.zip").relative_to(config.root).as_posix()
                ),
                "point_in_time_caveat": POINT_IN_TIME_CAVEAT,
                "access_note": ACCESS_NOTE,
            }
        )

    if errors and not entries:
        raise RuntimeError(f"All Fama-French downloads failed: {errors}")

    directory.mkdir(parents=True, exist_ok=False)
    for dataset_id, body in bodies.items():
        target = directory / f"{dataset_id}.zip"
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite raw file {target}")
        target.write_bytes(body)

    manifest = {
        "schema_version": 1,
        "artifact_type": "fama_french_raw_snapshot",
        "snapshot_id": snapshot_id,
        "status": "complete" if not errors else "incomplete",
        "started_at_utc": started.isoformat().replace("+00:00", "Z"),
        "completed_at_utc": _utc_timestamp(),
        "source": {
            "name": "Kenneth R. French Data Library",
            "library_page": LIBRARY_URL,
            "point_in_time_caveat": POINT_IN_TIME_CAVEAT,
            "access_note": ACCESS_NOTE,
        },
        "entries": entries,
        "errors": errors,
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    if errors:
        failed = [item["dataset_id"] for item in errors]
        raise RuntimeError(
            f"Snapshot {snapshot_id} is incomplete; inspect {manifest_path}. Failed: {failed}"
        )
    return manifest_path


def find_ff_snapshot(config: ProjectConfig, snapshot_id: str | None = None) -> Path:
    """Locate a Fama-French snapshot manifest, newest first."""
    root = snapshot_root(config)
    if snapshot_id:
        path = root / snapshot_id / "manifest.json"
        if not path.exists():
            raise FileNotFoundError(f"No Fama-French snapshot manifest at {path}")
        return path
    candidates = sorted(root.glob("*/manifest.json"), reverse=True)
    for path in candidates:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("status") == "complete":
            return path
    raise FileNotFoundError(f"No complete Fama-French snapshot under {root}")


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def parse_factor_csv(raw_zip: bytes, dataset_id: str = "") -> tuple[pd.DataFrame, dict]:
    """Parse one zipped French CSV into daily decimal returns.

    The layout varies between files, so nothing about it is hardcoded. The first
    line whose first field is an eight-digit date starts the data block; the last
    non-blank line before it is the header. The block ends at the first line that
    is no longer an eight-digit date, which is what stops an appended annual
    block from leaking in: annual rows carry a four-digit year and a blank line
    or a copyright notice usually separates them.
    """
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
        members = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError(f"{dataset_id}: expected one CSV in the zip, found {members}")
        member = members[0]
        text = archive.read(member).decode("latin-1")

    lines = text.splitlines()
    first_data = next(
        (index for index, line in enumerate(lines) if DATE_ROW.match(line)), None
    )
    if first_data is None:
        raise ValueError(f"{dataset_id}: no eight-digit date row found")
    header_index = next(
        (index for index in range(first_data - 1, -1, -1) if lines[index].strip()), None
    )
    if header_index is None:
        raise ValueError(f"{dataset_id}: no header row above the data block")

    stop_index = len(lines)
    stop_reason = "end_of_file"
    for index in range(first_data, len(lines)):
        if not DATE_ROW.match(lines[index]):
            stop_index = index
            stop_reason = "non_daily_row"
            break

    header = [field.strip() for field in lines[header_index].split(",")]
    keep = [0] + [index for index, name in enumerate(header) if index > 0 and name]
    names = ["date"] + [header[index] for index in keep[1:]]

    records = []
    for line in lines[first_data:stop_index]:
        fields = [field.strip() for field in line.split(",")]
        records.append([fields[index] if index < len(fields) else "" for index in keep])

    frame = pd.DataFrame.from_records(records, columns=names)
    frame["date"] = pd.to_datetime(frame["date"], format="%Y%m%d", errors="raise")
    value_columns = [name for name in frame.columns if name != "date"]
    for column in value_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")

    sentinels: dict[str, int] = {}
    for column in value_columns:
        mask = frame[column].isin(SENTINEL_VALUES)
        count = int(mask.sum())
        if count:
            frame.loc[mask, column] = np.nan
        sentinels[column] = count

    for column in value_columns:
        frame[column] = frame[column] / PERCENT_SCALE

    frame = frame.rename(columns=COLUMN_NAMES)
    report = {
        "dataset_id": dataset_id,
        "csv_member": member,
        "preamble_lines": header_index,
        "header_line_index": header_index,
        "header": lines[header_index],
        "first_data_line_index": first_data,
        "stopped_at_line_index": stop_index,
        "stop_reason": stop_reason,
        "trailing_lines_ignored": [
            line for line in lines[stop_index:] if line.strip()
        ][:5],
        "data_rows": int(len(frame)),
        "sentinels_found": sentinels,
        "sentinel_handling": (
            "Replaced with NaN before the percent-to-decimal conversion; rows are "
            "kept so the daily calendar stays intact."
        ),
        "units": "decimal returns (source is percent, divided by 100)",
    }
    return frame, report


def parse_ff_snapshot(manifest_path: str | Path) -> tuple[pd.DataFrame, dict]:
    """Parse every dataset in a snapshot into one daily frame."""
    manifest_file = Path(manifest_path)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    root = manifest_file.parent

    frames: dict[str, pd.DataFrame] = {}
    reports: dict[str, dict] = {}
    for entry in manifest["entries"]:
        dataset_id = entry["dataset_id"]
        raw_path = root / f"{dataset_id}.zip"
        digest = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            raise ValueError(f"{dataset_id}: raw file hash does not match the manifest")
        frame, report = parse_factor_csv(raw_path.read_bytes(), dataset_id)
        frames[dataset_id] = frame
        reports[dataset_id] = report

    if PRIMARY_DATASET not in frames:
        raise ValueError(f"Snapshot is missing the primary dataset {PRIMARY_DATASET}")

    combined = frames[PRIMARY_DATASET]
    if MOMENTUM_DATASET in frames:
        momentum = frames[MOMENTUM_DATASET]
        dropped = int((momentum["date"] < combined["date"].min()).sum())
        combined = combined.merge(momentum, on="date", how="left", validate="one_to_one")
        reports[MOMENTUM_DATASET]["rows_dropped_before_primary_start"] = dropped
        reports[MOMENTUM_DATASET]["join"] = (
            "Left-joined onto the five-factor calendar. The momentum file starts "
            "earlier, and those rows have no five-factor observation, so they are "
            "not carried."
        )

    combined = combined.sort_values("date").reset_index(drop=True)
    return combined, {"datasets": reports, "snapshot_id": manifest["snapshot_id"]}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_factors(
    frame: pd.DataFrame,
    today: date | None = None,
    max_gap_days: int = 10,
    recency_days: int = 90,
) -> dict[str, Any]:
    """Run the seven structural checks and return a per-check report.

    These validate the parse against its own properties rather than against an
    external extract, so nothing outside the pulled file is needed at runtime.
    """
    today = today or date.today()
    dates = pd.to_datetime(frame["date"])
    checks: dict[str, Any] = {}

    checks["monotonic_dates"] = {
        "passed": bool(dates.is_monotonic_increasing and dates.is_unique),
        "duplicates": int(dates.duplicated().sum()),
    }

    gaps = dates.diff().dt.days.dropna()
    largest = float(gaps.max()) if len(gaps) else 0.0
    checks["no_annual_block_leakage"] = {
        "passed": bool(largest <= max_gap_days),
        "largest_gap_days": largest,
        "threshold_days": max_gap_days,
        "gap_locations": [
            str(dates.iloc[index].date())
            for index in gaps.index[gaps > max_gap_days][:5]
        ],
    }

    market = frame["mkt_rf"].dropna()
    deviation = float(market.std(ddof=1)) if len(market) > 1 else float("nan")
    checks["market_scale"] = {
        "passed": bool(0.005 <= deviation <= 0.02),
        "mkt_rf_daily_std": deviation,
        "expected_range": [0.005, 0.02],
    }

    risk_free = frame["rf"]
    quiet: dict[str, float] = {}
    for label, start, end in (("2010_2015", "2010", "2015"), ("2020_2021", "2020", "2021")):
        window = risk_free[(dates.dt.year >= int(start)) & (dates.dt.year <= int(end))]
        quiet[label] = float(window.mean()) if len(window) else float("nan")
    checks["risk_free"] = {
        "passed": bool(
            (risk_free.dropna() >= 0).all()
            and all(value < 0.0001 for value in quiet.values() if value == value)
        ),
        "minimum": float(risk_free.min()),
        "quiet_period_means": quiet,
    }

    value_columns = [name for name in FACTOR_COLUMNS if name in frame]
    # Compared with a tolerance rather than by equality: -99.99 / 100 is not
    # bit-identical to the literal -0.9999, so an exact test silently passes a
    # sentinel that did survive.
    targets = [*SENTINEL_VALUES, *(value / PERCENT_SCALE for value in SENTINEL_VALUES)]
    surviving = {}
    for column in value_columns:
        values = frame[column].to_numpy(dtype=float, na_value=np.nan)
        hits = np.zeros(len(values), dtype=bool)
        for target in targets:
            hits |= np.isclose(values, target, rtol=0.0, atol=1e-9, equal_nan=False)
        surviving[column] = int(hits.sum())
    checks["no_surviving_sentinels"] = {
        "passed": all(count == 0 for count in surviving.values()),
        "by_column": surviving,
    }

    per_year = dates.dt.year.value_counts().sort_index()
    complete = per_year.iloc[1:-1] if len(per_year) > 2 else per_year
    outside = complete[(complete < 240) | (complete > 260)]
    unexplained = {
        int(year): int(count)
        for year, count in outside.items()
        if int(year) not in SHORT_TRADING_YEARS
    }
    checks["row_density"] = {
        "passed": not unexplained,
        "median_rows_per_year": float(complete.median()) if len(complete) else float("nan"),
        "years_outside_240_260": {int(year): int(count) for year, count in outside.items()},
        "unexplained_years": unexplained,
        "known_short_years": {
            int(year): SHORT_TRADING_YEARS[int(year)]
            for year in outside.index
            if int(year) in SHORT_TRADING_YEARS
        },
        "first_year_partial": {int(per_year.index[0]): int(per_year.iloc[0])},
        "last_year_partial": {int(per_year.index[-1]): int(per_year.iloc[-1])},
    }

    last_date = dates.max().date()
    lag = (today - last_date).days
    checks["recency"] = {
        "passed": bool(lag <= recency_days),
        "last_date": last_date.isoformat(),
        "days_behind_today": lag,
        "threshold_days": recency_days,
    }

    return {
        "all_passed": all(check["passed"] for check in checks.values()),
        "checks": checks,
    }


def summarize_factors(frame: pd.DataFrame) -> dict[str, Any]:
    """Coverage and per-column moments for the parsed daily frame."""
    dates = pd.to_datetime(frame["date"])
    columns = [name for name in FACTOR_COLUMNS if name in frame]
    statistics = {
        column: {
            "mean": float(frame[column].mean()),
            "std": float(frame[column].std(ddof=1)),
            "min": float(frame[column].min()),
            "max": float(frame[column].max()),
            "missing": int(frame[column].isna().sum()),
        }
        for column in columns
    }
    return {
        "rows": int(len(frame)),
        "first_date": dates.min().date().isoformat(),
        "last_date": dates.max().date().isoformat(),
        "columns": columns,
        "units": "decimal daily returns",
        "statistics": statistics,
    }
