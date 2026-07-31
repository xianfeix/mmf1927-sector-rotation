from __future__ import annotations

import argparse
import os
from pathlib import Path

os.environ.setdefault(
    "MPLCONFIGDIR",
    str((Path("tmp") / "matplotlib").resolve()),
)
os.environ.setdefault("MPLBACKEND", "Agg")
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)

from sector_rotation.config import load_config  # noqa: E402
from sector_rotation.research import render_research_figures  # noqa: E402


def _latest_panel(root: Path) -> Path:
    candidates = sorted(
        (root / "data" / "processed").glob("analysis_panel_*.parquet"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError("No accepted analysis panel was found")
    return candidates[0]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Regenerate the presentation-ready research figures."
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument("--panel", default=None)
    parser.add_argument("--results-dir", default="reports/results")
    parser.add_argument("--figures-dir", default="reports/figures")
    args = parser.parse_args()

    config = load_config(args.config)
    panel = Path(args.panel).resolve() if args.panel else _latest_panel(config.root)
    render_research_figures(
        config,
        panel,
        config.root / args.results_dir,
        config.root / args.figures_dir,
    )


if __name__ == "__main__":
    main()
