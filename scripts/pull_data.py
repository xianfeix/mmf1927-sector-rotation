from __future__ import annotations

import argparse

from sector_rotation.config import load_config
from sector_rotation.sources import pull_snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description="Pull an immutable Day 1 raw-data snapshot.")
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument(
        "--snapshot-id",
        help="Optional UTC ID in YYYYMMDDTHHMMSSZ form; defaults to pull start time.",
    )
    args = parser.parse_args()
    config = load_config(args.config)
    manifest_path = pull_snapshot(config, args.snapshot_id)
    print(f"Created complete raw snapshot: {manifest_path.relative_to(config.root)}")


if __name__ == "__main__":
    main()
