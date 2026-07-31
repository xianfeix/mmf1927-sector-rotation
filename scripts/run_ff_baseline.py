from __future__ import annotations

import argparse

from sector_rotation.config import load_config
from sector_rotation.ff_baseline import DEFAULT_LEG_SIZE, json_dumps, run_ff_baseline


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run the factor-exposure baseline: rolling Fama-French betas, a "
            "factor-momentum score, and a quarterly dollar-neutral book."
        )
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument(
        "--panel",
        help="Analysis panel .parquet path. Defaults to the newest in data/processed.",
    )
    parser.add_argument(
        "--factors",
        help="Parsed factor .parquet path. Defaults to the newest ff_factors_* file.",
    )
    parser.add_argument(
        "--snapshot-id",
        help="Select the analysis panel built from this raw snapshot.",
    )
    parser.add_argument(
        "--factor-snapshot-id",
        help=(
            "Select the parsed factor file from this Fama-French pull. A separate "
            "namespace from --snapshot-id, which names the Yahoo/ALFRED pull."
        ),
    )
    parser.add_argument("--output", help="Output directory. Defaults to data/processed.")
    parser.add_argument(
        "--leg-size",
        type=int,
        default=DEFAULT_LEG_SIZE,
        help="Positions per leg. Default 3.",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="Also compute metrics and write reports/ff_baseline_report.md with charts.",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Skip the strategy and rebuild the report from existing artifacts.",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    if not args.report_only:
        report = run_ff_baseline(
            config,
            panel_path=args.panel,
            factor_path=args.factors,
            output_dir=args.output,
            leg_size=args.leg_size,
            snapshot_id=args.snapshot_id,
            factor_snapshot_id=args.factor_snapshot_id,
        )
        print(json_dumps(report))

    if args.report or args.report_only:
        from sector_rotation.ff_report import build_report

        print(json_dumps(build_report(config)))


if __name__ == "__main__":
    main()
