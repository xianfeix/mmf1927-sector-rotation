from __future__ import annotations

import argparse
import json

from sector_rotation.config import load_config
from sector_rotation.validation import find_manifest, validate_snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate hashes and structure of a raw snapshot.")
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument("--snapshot-id", help="Defaults to the latest complete snapshot.")
    args = parser.parse_args()
    config = load_config(args.config)
    manifest_path = find_manifest(config, args.snapshot_id)
    result = validate_snapshot(config, manifest_path)
    print(json.dumps(result, indent=2, sort_keys=True))
    if result["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
