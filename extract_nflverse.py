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
    "fp-ros": ("fantasypros_id",),
    "fp-week": ("fantasypros_id",),
}

# FantasyPros expert consensus (ECR) pages, one position each, listed in consensus order.
ROS_PAGES = {"ros-qb": "QB", "ros-ppr-rb": "RB", "ros-ppr-wr": "WR", "ros-ppr-te": "TE", "ros-k": "K", "ros-dst": "D/ST"}
WEEK_PAGES = {"qb": "QB", "ppr-rb": "RB", "ppr-wr": "WR", "ppr-te": "TE", "k": "K", "dst": "D/ST"}
FP_TEAM_TO_ESPN = {"JAC": "JAX", "WAS": "WSH"}  # every other abbreviation matches ESPN's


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


def fp_ids() -> pl.DataFrame:
    """FantasyPros id -> ESPN id (DynastyProcess crosswalk). D/STs have no entry; they join on team."""
    return (nfl.load_ff_playerids()
            .select(pl.col("fantasypros_id").cast(pl.Int64, strict=False), pl.col("espn_id").cast(pl.Int64, strict=False))
            .drop_nulls("fantasypros_id").unique("fantasypros_id"))


def espn_team(col: str) -> pl.Expr:
    return pl.col(col).replace(FP_TEAM_TO_ESPN)


def fp_ros(ids: pl.DataFrame) -> pl.DataFrame:
    """Rest-of-season consensus: position rank from each position page, plus the overall PPR rank
    (comparable across RB/WR/TE/QB) where the player appears on the overall page."""
    raw = nfl.load_ff_rankings("draft").with_columns(pl.col("id").cast(pl.Int64, strict=False))
    pages = []
    for page, pos in ROS_PAGES.items():
        df = raw.filter(pl.col("fp_page") == f"/nfl/rankings/{page}.php").sort("ecr")
        pages.append(df.select(
            pl.col("id").alias("fantasypros_id"), pl.col("player"), pl.lit(pos).alias("position"),
            espn_team("team").alias("nfl_team"),
            pl.int_range(1, pl.len() + 1).alias("ros_pos_rank"),
            pl.col("ecr").alias("ros_pos_ecr"), "sd", "best", "worst", "scrape_date"))
    overall = (raw.filter(pl.col("fp_page") == "/nfl/rankings/ros-ppr-overall.php")
               .select(pl.col("id").alias("fantasypros_id"), pl.col("ecr").alias("ros_overall_ecr")))
    return (pl.concat(pages).unique("fantasypros_id", keep="first")
            .join(overall, on="fantasypros_id", how="left")
            .join(ids, on="fantasypros_id", how="left"))


def fp_week(ids: pl.DataFrame) -> pl.DataFrame:
    """This week's consensus start/sit rankings by position."""
    raw = nfl.load_ff_rankings("week").with_columns(pl.col("fantasypros_id").cast(pl.Int64, strict=False))
    return (raw.filter(pl.col("page").is_in(list(WEEK_PAGES)))
            .with_columns(pl.col("page").replace(WEEK_PAGES).alias("position"))
            .sort("page", "ecr")
            .select("fantasypros_id", pl.col("player_name").alias("player"), "position",
                    espn_team("team").alias("nfl_team"),
                    pl.int_range(1, pl.len() + 1).over("page").alias("week_pos_rank"),
                    pl.col("ecr").alias("week_ecr"), "start_sit_grade",
                    pl.col("player_owned_avg").alias("fp_owned_avg"), "scrape_date")
            .unique("fantasypros_id", keep="first")
            .join(ids, on="fantasypros_id", how="left"))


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
    fp = fp_ids()
    frames["fp-ros"] = fp_ros(fp)
    frames["fp-week"] = fp_week(fp)

    print(f"Writing to {out_dir}")
    for name, df in frames.items():
        write_csv(out_dir, run_date, name, df.columns, KEYS[name], df.to_dicts())
        if name.startswith("fp-"):
            print(f"      scraped {df['scrape_date'].unique().to_list()}, "
                  f"non-D/ST rows without espn_id: {df.filter(pl.col('position') != 'D/ST')['espn_id'].null_count()}")
        elif name != "nfl-player-ids":
            print(f"      weeks {df['week'].min()}-{df['week'].max()}, "
                  f"rows without espn_id: {df['espn_id'].null_count()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
