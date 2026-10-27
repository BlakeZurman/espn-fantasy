"""Load a run's CSVs (see DATA_DICTIONARY.md) as polars DataFrames."""

from pathlib import Path

import polars as pl

INJURY_RISK = {"QUESTIONABLE", "DOUBTFUL", "OUT", "INJURY_RESERVE", "SUSPENSION"}
UNAVAILABLE = {"OUT", "INJURY_RESERVE", "SUSPENSION"}
USAGE_POSITIONS = ["QB", "RB", "WR", "TE"]


def run_dates(out_dir: Path, name: str = "rosters") -> list[str]:
    """Run dates (YYYY-MM-DD) that have the given output, oldest first."""
    return sorted(p.name[:10] for p in out_dir.glob(f"????-??-??-{name}.csv"))


def load_run(out_dir: Path, run_date: str | None = None) -> dict[str, pl.DataFrame]:
    """Every CSV from one run, keyed by output name (e.g. "player-weeks")."""
    run_date = run_date or run_dates(out_dir, "upcoming-lineups")[-1]
    return {
        p.name[11:-4]: pl.read_csv(p, infer_schema_length=None)
        for p in sorted(out_dir.glob(f"{run_date}-*.csv"))
    }


def load_snapshot(out_dir: Path, run_date: str, name: str = "rosters") -> pl.DataFrame:
    return pl.read_csv(out_dir / f"{run_date}-{name}.csv", infer_schema_length=None)
