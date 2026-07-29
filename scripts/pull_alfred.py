from __future__ import annotations

import argparse

from sector_rotation.config import load_config
from sector_rotation.sources import pull_alfred_snapshot
from sector_rotation.validation import find_manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Create a composite raw snapshot using existing Yahoo prices and "
            "ALFRED initial-release macro observations."
        )
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument(
        "--base-snapshot-id",
        default="20260727T233758Z",
        help="Complete Day 1 snapshot supplying immutable Yahoo responses.",
    )
    parser.add_argument(
        "--snapshot-id",
        help="Optional UTC ID in YYYYMMDDTHHMMSSZ form; defaults to pull start time.",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    base_manifest = find_manifest(config, args.base_snapshot_id)
    manifest_path = pull_alfred_snapshot(
        config,
        base_manifest,
        snapshot_id=args.snapshot_id,
    )
    print(
        "Created complete ALFRED composite snapshot: "
        f"{manifest_path.relative_to(config.root)}"
    )


if __name__ == "__main__":
    main()
