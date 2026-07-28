from __future__ import annotations

import argparse
import json

from sector_rotation.config import load_config
from sector_rotation.panel import build_alpha_panel
from sector_rotation.validation import find_manifest, validate_snapshot


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the point-in-time Day 2 analysis panel."
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument("--snapshot-id", help="Defaults to the latest complete snapshot.")
    parser.add_argument("--output", help="Optional output .parquet path.")
    args = parser.parse_args()
    config = load_config(args.config)
    manifest_path = find_manifest(config, args.snapshot_id)
    validation = validate_snapshot(config, manifest_path)
    if validation["status"] != "pass":
        raise SystemExit(json.dumps(validation, indent=2, sort_keys=True))
    report = build_alpha_panel(config, manifest_path, args.output)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
