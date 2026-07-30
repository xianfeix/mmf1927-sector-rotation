from __future__ import annotations

import argparse

from sector_rotation.config import load_config
from sector_rotation.features import build_feature_matrix, json_dumps
from sector_rotation.validation import find_manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the Day 3 feature matrix from the analysis-ready panel."
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument("--registry", help="Defaults to config/features.toml.")
    parser.add_argument(
        "--snapshot-id",
        help="Raw snapshot backing the benchmark series. Defaults to the latest complete one.",
    )
    parser.add_argument(
        "--panel",
        help="Analysis panel .parquet path. Defaults to the newest one in data/processed.",
    )
    parser.add_argument("--output", help="Optional output .parquet path.")
    parser.add_argument("--docs", help="Optional generated feature-table path.")
    args = parser.parse_args()

    config = load_config(args.config)
    manifest_path = find_manifest(config, args.snapshot_id)
    report = build_feature_matrix(
        config,
        manifest_path,
        panel_path=args.panel,
        registry_path=args.registry,
        output_path=args.output,
        docs_path=args.docs,
    )
    summary = {key: value for key, value in report.items() if key != "features"}
    print(json_dumps(summary))


if __name__ == "__main__":
    main()
