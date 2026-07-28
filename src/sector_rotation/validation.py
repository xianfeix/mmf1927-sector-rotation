from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from sector_rotation.config import ProjectConfig
from sector_rotation.parsers import (
    parse_alfred_initial_release,
    parse_fred_series,
    parse_yahoo_prices,
)


def find_manifest(
    config: ProjectConfig,
    snapshot_id: str | None = None,
    *,
    require_complete: bool = True,
) -> Path:
    manifest_dir = config.root / "data" / "raw" / "manifests"
    if snapshot_id:
        path = manifest_dir / f"{snapshot_id}.json"
        if not path.exists():
            raise FileNotFoundError(f"Snapshot manifest not found: {path}")
        candidates = [path]
    else:
        candidates = sorted(manifest_dir.glob("*.json"), reverse=True)
    for path in candidates:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if not require_complete or manifest.get("status") == "complete":
            return path
    raise FileNotFoundError("No complete raw-data snapshot manifest was found")


def load_manifest(path: str | Path) -> dict[str, Any]:
    manifest_path = Path(path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") not in {1, 2}:
        raise ValueError(f"Unsupported manifest schema: {manifest.get('schema_version')}")
    return manifest


def validate_snapshot(config: ProjectConfig, manifest_path: str | Path) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    snapshot_id = manifest["snapshot_id"]
    errors: list[str] = []
    entry_summaries: list[dict[str, Any]] = []

    entries = manifest.get("entries", [])
    observed_keys = {(item["source"], item["dataset_id"]) for item in entries}
    macro_source = (
        "alfred_initial_release_json"
        if manifest.get("schema_version") == 2
        else "fred_graph_csv"
    )
    expected_keys = {
        *(("yahoo_finance_chart", ticker) for ticker in config.price_tickers),
        *((macro_source, series_id) for series_id in config.fred_series),
    }
    missing = sorted(expected_keys - observed_keys)
    extra = sorted(observed_keys - expected_keys)
    if missing:
        errors.append(f"Missing expected datasets: {missing}")
    if extra:
        errors.append(f"Unexpected datasets: {extra}")
    if len(observed_keys) != len(entries):
        errors.append("Manifest contains duplicate source/dataset entries")

    root = config.root.resolve()
    for entry in entries:
        relative = Path(entry["raw_path"])
        raw_path = (config.root / relative).resolve()
        try:
            raw_path.relative_to(root)
        except ValueError:
            errors.append(f"Raw path escapes repository root: {relative}")
            continue
        if not raw_path.is_file():
            errors.append(f"Missing raw file: {relative}")
            continue

        body = raw_path.read_bytes()
        actual_hash = hashlib.sha256(body).hexdigest()
        if actual_hash != entry["sha256"]:
            errors.append(f"SHA-256 mismatch: {relative}")
        if len(body) != entry["bytes"]:
            errors.append(f"Byte-count mismatch: {relative}")

        source = entry["source"]
        dataset_id = entry["dataset_id"]
        try:
            if source == "yahoo_finance_chart":
                frame = parse_yahoo_prices(raw_path, dataset_id, snapshot_id)
                valid = frame["adj_close"].notna()
                if valid.sum() < 100:
                    errors.append(f"{dataset_id}: fewer than 100 valid adjusted closes")
                duplicate_count = int(frame.duplicated(["ticker", "date"]).sum())
                if duplicate_count:
                    errors.append(f"{dataset_id}: {duplicate_count} duplicate dates")
                entry_summaries.append(
                    {
                        "source": source,
                        "dataset_id": dataset_id,
                        "rows": len(frame),
                        "non_null_values": int(valid.sum()),
                        "first_date": str(frame.loc[valid, "date"].min()),
                        "last_date": str(frame.loc[valid, "date"].max()),
                        "bytes": len(body),
                    }
                )
            elif source == "fred_graph_csv":
                frame = parse_fred_series(raw_path, dataset_id, snapshot_id)
                valid = frame["value"].notna()
                if valid.sum() < 20:
                    errors.append(f"{dataset_id}: fewer than 20 valid observations")
                duplicate_count = int(frame.duplicated(["series_id", "observation_date"]).sum())
                if duplicate_count:
                    errors.append(f"{dataset_id}: {duplicate_count} duplicate dates")
                entry_summaries.append(
                    {
                        "source": source,
                        "dataset_id": dataset_id,
                        "rows": len(frame),
                        "non_null_values": int(valid.sum()),
                        "first_date": str(frame.loc[valid, "observation_date"].min().date()),
                        "last_date": str(frame.loc[valid, "observation_date"].max().date()),
                        "bytes": len(body),
                    }
                )
            elif source == "alfred_initial_release_json":
                source_snapshot_id = entry.get("source_snapshot_id", snapshot_id)
                frame = parse_alfred_initial_release(
                    raw_path, dataset_id, source_snapshot_id
                )
                valid = frame["value"].notna()
                if valid.sum() < 20:
                    errors.append(f"{dataset_id}: fewer than 20 valid observations")
                duplicate_count = int(
                    frame.duplicated(
                        ["series_id", "observation_date", "release_date"]
                    ).sum()
                )
                if duplicate_count:
                    errors.append(
                        f"{dataset_id}: {duplicate_count} duplicate initial releases"
                    )
                entry_summaries.append(
                    {
                        "source": source,
                        "dataset_id": dataset_id,
                        "rows": len(frame),
                        "non_null_values": int(valid.sum()),
                        "first_date": str(
                            frame.loc[valid, "observation_date"].min().date()
                        ),
                        "last_date": str(
                            frame.loc[valid, "observation_date"].max().date()
                        ),
                        "first_release_date": str(
                            frame.loc[valid, "release_date"].min().date()
                        ),
                        "last_release_date": str(
                            frame.loc[valid, "release_date"].max().date()
                        ),
                        "bytes": len(body),
                    }
                )
            else:
                errors.append(f"Unsupported source in manifest: {source}")
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(f"{source}:{dataset_id}: {type(exc).__name__}: {exc}")

    return {
        "snapshot_id": snapshot_id,
        "status": "pass" if not errors and manifest.get("status") == "complete" else "fail",
        "manifest_status": manifest.get("status"),
        "entry_count": len(entries),
        "total_bytes": sum(item.get("bytes", 0) for item in entries),
        "entries": entry_summaries,
        "errors": errors,
    }
