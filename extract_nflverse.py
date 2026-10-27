"""Extract NFL usage data from nflverse (via nflreadpy) to dated CSVs, keyed to ESPN player IDs.

nflverse uses GSIS IDs (stats, opportunity) and PFR IDs (snap counts). Its players table
carries espn_id, so every row gets an espn_id where nflverse knows one; rows without one
are kept and counted, never dropped. Grains and keys are in DATA_DICTIONARY.md.
"""

import sys
from datetime import date

import nflreadpy as nfl
import polars as pl

from extract import ROOT, load_config, write_csv

SKILL_POSITIONS = ["QB", "RB", "WR", "TE", "FB"]

STAT_COLUMNS = [
    "completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions",
    "carries", "rushing_yards", "rushing_tds",
    "targets", "receptions", "receiving_yards", "receiving_tds", "receiving_air_yards",
    "target_share", "air_yards_share", "wopr", "fantasy_points_ppr",
]
OPPORTUNITY_COLUMNS = [
    "pass_attempt", "rush_attempt", "rec_attempt",
    "total_fantasy_points", "total_fantasy_points_exp", "total_fantasy_points_diff",
    "total_touchdown", "total_touchdown_exp",
]

KEYS = {
    "nfl-player-ids": ("gsis_id",),
    "nfl-snaps": ("week", "pfr_player_id"),
    "nfl-stats": ("week", "gsis_id"),
    "nfl-opportunity": ("week", "gsis_id"),
}


def player_ids(season: int) -> pl.DataFrame:
    """Crosswalk for players active this season or last (gsis_id is nflverse's primary key)."""
    return (
        nfl.load_players()
        .filter(pl.col("gsis_id").is_not_null() & (pl.col("last_season") >= season - 1))
        .select("gsis_id", "espn_id", pl.col("pfr_id"), "display_name", "position", "latest_team", "status")
        .with_columns(pl.col("espn_id").cast(pl.Int64, strict=False))
    )


def snaps(season: int, ids: pl.DataFrame) -> pl.DataFrame:
    return (
        nfl.load_snap_counts(season)
        .filter((pl.col("game_type") == "REG") & pl.col("position").is_in(SKILL_POSITIONS))
        .join(ids.select("pfr_id", "gsis_id", "espn_id"), left_on="pfr_player_id", right_on="pfr_id", how="left")
        .select("week", "pfr_player_id", "gsis_id", "espn_id", "player", "position", "team", "opponent",
                "offense_snaps", "offense_pct")
    )


def stats(season: int, ids: pl.DataFrame) -> pl.DataFrame:
    return (
        nfl.load_player_stats(season, summary_level="week")
        .filter((pl.col("season_type") == "REG") & pl.col("position").is_in(SKILL_POSITIONS))
        .rename({"player_id": "gsis_id", "player_display_name": "player"})
        .join(ids.select("gsis_id", "espn_id"), on="gsis_id", how="left")
        .select("week", "gsis_id", "espn_id", "player", "position", "team", "opponent_team", *STAT_COLUMNS)
    )


def opportunity(season: int, ids: pl.DataFrame) -> pl.DataFrame:
    """ffopportunity expected points: what a player's usage was worth on average (PPR scoring)."""
    return (
        nfl.load_ff_opportunity(season, stat_type="weekly")
        .filter(pl.col("position").is_in(SKILL_POSITIONS))
        .with_columns(pl.col("week").cast(pl.Int64))
        .rename({"player_id": "gsis_id", "full_name": "player", "posteam": "team"})
        .join(ids.select("gsis_id", "espn_id"), on="gsis_id", how="left")
        .select("week", "gsis_id", "espn_id", "player", "position", "team", *OPPORTUNITY_COLUMNS)
    )


def main() -> int:
    cfg = load_config()
    season = cfg["league"]["season"]
    out_dir = ROOT / cfg["extract"]["output_dir"]
    out_dir.mkdir(exist_ok=True)
    run_date = date.today().isoformat()

    print(f"Loading nflverse data for {season}")
    ids = player_ids(season)
    frames = {
        "nfl-player-ids": ids,
        "nfl-snaps": snaps(season, ids),
        "nfl-stats": stats(season, ids),
        "nfl-opportunity": opportunity(season, ids),
    }

    print(f"Writing to {out_dir}")
    for name, df in frames.items():
        write_csv(out_dir, run_date, name, df.columns, KEYS[name], df.to_dicts())
        if name != "nfl-player-ids":
            print(f"      weeks {df['week'].min()}-{df['week'].max()}, "
                  f"rows without espn_id: {df['espn_id'].null_count()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
