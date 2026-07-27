from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as datetime_time
from pathlib import Path
from typing import Any

from sector_rotation.config import ProjectConfig

USER_AGENT = "MMF1927-sector-rotation/0.1 educational-research"
SNAPSHOT_FORMAT = "%Y%m%dT%H%M%SZ"


@dataclass(frozen=True)
class Response:
    body: bytes
    content_type: str | None
    etag: str | None
    last_modified: str | None


def _utc_timestamp() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _epoch_seconds(value: date) -> int:
    midnight = datetime.combine(value, datetime_time.min, tzinfo=UTC)
    return int(midnight.timestamp())


def _request_with_urllib(
    url: str, *, timeout: float = 30.0, attempts: int = 3
) -> Response:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json,text/csv,*/*",
            "User-Agent": USER_AGENT,
        },
    )
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return Response(
                    body=response.read(),
                    content_type=response.headers.get("Content-Type"),
                    etag=response.headers.get("ETag"),
                    last_modified=response.headers.get("Last-Modified"),
                )
        except (TimeoutError, urllib.error.URLError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(2**attempt)
    raise RuntimeError(f"Request failed after {attempts} attempts: {url}") from last_error


def _request_with_curl(
    url: str, *, timeout: float = 30.0, attempts: int = 3
) -> Response:
    executable = shutil.which("curl.exe") or shutil.which("curl")
    if executable is None:
        raise RuntimeError("curl is unavailable for the FRED download transport")

    last_error: Exception | None = None
    for attempt in range(attempts):
        command = [
            executable,
            "--fail",
            "--location",
            "--silent",
            "--show-error",
            "--connect-timeout",
            str(min(int(timeout), 10)),
            "--max-time",
            str(int(timeout)),
            url,
        ]
        try:
            completed = subprocess.run(
                command,
                check=True,
                capture_output=True,
                timeout=timeout + 5,
            )
            return Response(
                body=completed.stdout,
                content_type=None,
                etag=None,
                last_modified=None,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(2**attempt)
    raise RuntimeError(f"curl request failed after {attempts} attempts: {url}") from last_error


def _write_new(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(body)


def _entry(
    *,
    source: str,
    dataset_id: str,
    url: str,
    response: Response,
    raw_path: Path,
    root: Path,
    requested_start: date,
    requested_end: date,
    caveat: str,
    access_note: str,
) -> dict[str, Any]:
    return {
        "source": source,
        "dataset_id": dataset_id,
        "request_url": url,
        "requested_observation_start": requested_start.isoformat(),
        "requested_observation_end": requested_end.isoformat(),
        "retrieved_at_utc": _utc_timestamp(),
        "content_type": response.content_type,
        "etag": response.etag,
        "last_modified": response.last_modified,
        "bytes": len(response.body),
        "sha256": hashlib.sha256(response.body).hexdigest(),
        "raw_path": raw_path.relative_to(root).as_posix(),
        "point_in_time_caveat": caveat,
        "access_note": access_note,
    }


def _yahoo_url(ticker: str, start: date, end: date) -> str:
    params = urllib.parse.urlencode(
        {
            "period1": _epoch_seconds(start),
            "period2": _epoch_seconds(end + timedelta(days=1)),
            "interval": "1d",
            "events": "div,splits,capitalGains",
            "includeAdjustedClose": "true",
        }
    )
    safe_ticker = urllib.parse.quote(ticker, safe="")
    return f"https://query1.finance.yahoo.com/v8/finance/chart/{safe_ticker}?{params}"


def _fred_url(series_id: str, start: date, end: date) -> str:
    params = urllib.parse.urlencode(
        {
            "id": series_id,
            "cosd": start.isoformat(),
            "coed": end.isoformat(),
        }
    )
    return f"https://fred.stlouisfed.org/graph/fredgraph.csv?{params}"


def _validate_snapshot_id(snapshot_id: str) -> None:
    try:
        parsed = datetime.strptime(snapshot_id, SNAPSHOT_FORMAT).replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError(f"snapshot_id must use {SNAPSHOT_FORMAT}") from exc
    if parsed.strftime(SNAPSHOT_FORMAT) != snapshot_id:
        raise ValueError(f"snapshot_id must use {SNAPSHOT_FORMAT}")


def pull_snapshot(config: ProjectConfig, snapshot_id: str | None = None) -> Path:
    started = datetime.now(UTC)
    snapshot_id = snapshot_id or started.strftime(SNAPSHOT_FORMAT)
    _validate_snapshot_id(snapshot_id)

    raw_root = config.root / "data" / "raw"
    manifest_path = raw_root / "manifests" / f"{snapshot_id}.json"
    source_dirs = {
        "yahoo_finance": raw_root / "yahoo_finance" / snapshot_id,
        "fred": raw_root / "fred" / snapshot_id,
    }
    if manifest_path.exists() or any(path.exists() for path in source_dirs.values()):
        raise FileExistsError(
            f"Snapshot {snapshot_id} already exists; raw snapshots are never overwritten"
        )

    for path in source_dirs.values():
        path.mkdir(parents=True, exist_ok=False)

    entries: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for ticker in config.price_tickers:
        url = _yahoo_url(ticker, config.start_date, config.end_date)
        try:
            response = _request_with_urllib(url)
            raw_path = source_dirs["yahoo_finance"] / f"{ticker}.json"
            _write_new(raw_path, response.body)
            entries.append(
                _entry(
                    source="yahoo_finance_chart",
                    dataset_id=ticker,
                    url=url,
                    response=response,
                    raw_path=raw_path,
                    root=config.root,
                    requested_start=config.start_date,
                    requested_end=config.end_date,
                    caveat=(
                        "Unofficial endpoint; adjusted history may change after later "
                        "corporate actions."
                    ),
                    access_note="Educational/personal research; Yahoo terms apply.",
                )
            )
        except Exception as exc:  # noqa: BLE001 - error is preserved in the manifest
            errors.append(
                {
                    "source": "yahoo_finance_chart",
                    "dataset_id": ticker,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    for series_id in config.fred_series:
        url = _fred_url(series_id, config.start_date, config.end_date)
        try:
            # curl is more reliable than urllib against FRED's current CDN on Windows.
            response = _request_with_curl(url)
            raw_path = source_dirs["fred"] / f"{series_id}.csv"
            _write_new(raw_path, response.body)
            entries.append(
                _entry(
                    source="fred_graph_csv",
                    dataset_id=series_id,
                    url=url,
                    response=response,
                    raw_path=raw_path,
                    root=config.root,
                    requested_start=config.start_date,
                    requested_end=config.end_date,
                    caveat=(
                        "No-key graph download returns the latest revised vintage, not a "
                        "historical ALFRED as-of panel."
                    ),
                    access_note="Public FRED download.",
                )
            )
        except Exception as exc:  # noqa: BLE001 - error is preserved in the manifest
            errors.append(
                {
                    "source": "fred_graph_csv",
                    "dataset_id": series_id,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    manifest = {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "status": "complete" if not errors else "incomplete",
        "started_at_utc": started.isoformat().replace("+00:00", "Z"),
        "completed_at_utc": _utc_timestamp(),
        "project": {
            "start_date": config.start_date.isoformat(),
            "end_date": config.end_date.isoformat(),
            "benchmark": config.benchmark,
            "universe": config.universe,
            "fred_series": config.fred_series,
            "fred_availability_lags": config.fred_availability_lags,
        },
        "entries": entries,
        "errors": errors,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    if errors:
        failed = ", ".join(f"{item['source']}:{item['dataset_id']}" for item in errors)
        raise RuntimeError(
            f"Snapshot {snapshot_id} is incomplete; inspect {manifest_path}. Failed: {failed}"
        )
    return manifest_path
