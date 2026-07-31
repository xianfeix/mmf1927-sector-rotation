from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

os.environ.setdefault(
    "MPLCONFIGDIR",
    str((Path("tmp") / "matplotlib").resolve()),
)
os.environ.setdefault("MPLBACKEND", "Agg")
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)

import pandas as pd  # noqa: E402

from sector_rotation.config import load_config  # noqa: E402
from sector_rotation.diagnostics import (  # noqa: E402
    run_residual_diagnostics,
    write_residual_interpretation,
)
from sector_rotation.research import render_research_figures  # noqa: E402


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
        description=(
            "Refresh OOS diagnostics and figures from frozen model predictions."
        )
    )
    parser.add_argument("--config", default="config/project.toml")
    parser.add_argument("--panel", default=None)
    parser.add_argument("--results-dir", default="reports/results")
    parser.add_argument("--figures-dir", default="reports/figures")
    args = parser.parse_args()

    config = load_config(args.config)
    results = config.root / args.results_dir
    figures = config.root / args.figures_dir
    panel = Path(args.panel).resolve() if args.panel else _latest_panel(config.root)
    predictions = pd.read_parquet(
        config.root / "data" / "processed" / "research_oos_predictions.parquet"
    )
    selection = json.loads(
        (results / "model_selection.json").read_text(encoding="utf-8")
    )
    diagnostics = run_residual_diagnostics(
        predictions,
        selection["selected_model"],
        horizon=config.target_horizon,
    )
    diagnostics.by_ticker.to_csv(
        results / "residual_diagnostics_by_ticker.csv",
        index=False,
    )
    diagnostics.pooled.to_csv(
        results / "residual_diagnostics_pooled.csv",
        index=False,
    )
    diagnostics.residuals.to_parquet(
        config.root / "data" / "processed" / "research_residuals.parquet",
        index=False,
        compression="zstd",
    )
    write_residual_interpretation(
        results / "residual_interpretation.json",
        diagnostics.interpretation,
    )
    render_research_figures(config, panel, results, figures)

    manifest_path = results / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["last_diagnostics_refresh_utc"] = datetime.now(UTC).isoformat()
    for relative_path in list(manifest["output_sha256"]):
        path = config.root / relative_path
        if path.exists():
            manifest["output_sha256"][relative_path] = _sha256(path)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
