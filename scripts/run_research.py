from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

os.environ.setdefault(
    "MPLCONFIGDIR",
    str((Path("tmp") / "matplotlib").resolve()),
)
os.environ.setdefault("MPLBACKEND", "Agg")
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)

from sector_rotation.config import load_config  # noqa: E402
from sector_rotation.research import run_research_pipeline  # noqa: E402
from sector_rotation.validation import find_manifest  # noqa: E402


def _latest_panel(root: Path) -> Path:
    candidates = sorted(
        (root / "data" / "processed").glob("analysis_panel_*.parquet"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(
            "No Day 2 analysis panel found; run scripts/build_alpha_panel.py first"
        )
    return candidates[0]


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run the leakage-safe Day 3/4 sector-rotation research pipeline."
        )
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument("--panel", default=None)
    parser.add_argument("--manifest", default=None)
    parser.add_argument("--results-dir", default="reports/results")
    parser.add_argument("--figures-dir", default="reports/figures")
    args = parser.parse_args()

    config = load_config(args.config)
    panel = Path(args.panel).resolve() if args.panel else _latest_panel(config.root)
    manifest = (
        Path(args.manifest).resolve()
        if args.manifest
        else find_manifest(config)
    )
    result = run_research_pipeline(
        config,
        panel,
        manifest,
        config.root / args.results_dir,
        config.root / args.figures_dir,
    )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
