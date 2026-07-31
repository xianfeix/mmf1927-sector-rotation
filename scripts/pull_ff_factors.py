from __future__ import annotations

import argparse
import json
from pathlib import Path

from sector_rotation.config import load_config
from sector_rotation.ff_factors import (
    find_ff_snapshot,
    parse_ff_snapshot,
    pull_ff_snapshot,
    summarize_factors,
    validate_factors,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Pull the Kenneth French daily factor files into a new raw snapshot, "
            "then parse and validate them. Step 1 of the factor-exposure baseline."
        )
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument(
        "--snapshot-id",
        help="Optional UTC ID in YYYYMMDDTHHMMSSZ form; defaults to the pull start time.",
    )
    parser.add_argument(
        "--parse-only",
        action="store_true",
        help="Skip the download and parse an existing snapshot instead.",
    )
    parser.add_argument(
        "--output",
        help="Parsed .parquet path. Defaults to data/processed/ff_factors_<snapshot>.parquet.",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    if args.parse_only:
        manifest_path = find_ff_snapshot(config, args.snapshot_id)
    else:
        manifest_path = pull_ff_snapshot(config, snapshot_id=args.snapshot_id)

    frame, parse_report = parse_ff_snapshot(manifest_path)
    summary = summarize_factors(frame)
    validation = validate_factors(frame)

    snapshot_id = parse_report["snapshot_id"]
    output = (
        Path(args.output)
        if args.output
        else config.root / "data" / "processed" / f"ff_factors_{snapshot_id}.parquet"
    )
    if not output.is_absolute():
        output = config.root / output
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f"{output.name}.tmp")
    frame.to_parquet(temporary, index=False, engine="pyarrow", compression="zstd")
    temporary.replace(output)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = {
        "snapshot_id": snapshot_id,
        "manifest_path": manifest_path.relative_to(config.root).as_posix(),
        "parsed_path": output.relative_to(config.root).as_posix(),
        "downloads": [
            {
                "dataset_id": entry["dataset_id"],
                "request_url": entry["request_url"],
                "http_status": entry["http_status"],
                "content_type": entry["content_type"],
                "bytes": entry["bytes"],
                "sha256": entry["sha256"],
                "requested_at_utc": entry["requested_at_utc"],
                "received_at_utc": entry["received_at_utc"],
            }
            for entry in manifest["entries"]
        ],
        "parse": parse_report["datasets"],
        "summary": summary,
        "validation": validation,
    }
    print(json.dumps(report, indent=2, sort_keys=True, default=str))
    if not validation["all_passed"]:
        failed = [name for name, check in validation["checks"].items() if not check["passed"]]
        raise SystemExit(f"Validation failed: {failed}")


if __name__ == "__main__":
    main()
