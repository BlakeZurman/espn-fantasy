"""League drop monitor: diff two roster snapshots (no ESPN cookies needed).

A player on a fantasy roster in the earlier snapshot and on no roster in the later one was
dropped. A player who moved between fantasy teams was traded (or dropped and claimed between
snapshots, which a diff cannot tell apart).
"""

import polars as pl


def roster_changes(before: pl.DataFrame, after: pl.DataFrame) -> pl.DataFrame:
    """One row per player whose fantasy team changed: change = dropped | added | moved."""
    b = before.select("player_id", "player_name", "position", "nfl_team",
                      pl.col("team_id").alias("from_team_id"), pl.col("percent_owned").alias("owned_before"))
    a = after.select("player_id", pl.col("team_id").alias("to_team_id"))
    joined = b.join(a, on="player_id", how="full", coalesce=True)
    added = (after.join(before.select("player_id"), on="player_id", how="anti")
             .select("player_id", "player_name", "position", "nfl_team", pl.col("team_id").alias("to_team_id")))
    changed = (
        joined.filter(pl.col("from_team_id").is_not_null()
                      & (pl.col("to_team_id").is_null() | (pl.col("to_team_id") != pl.col("from_team_id"))))
        .with_columns(pl.when(pl.col("to_team_id").is_null()).then(pl.lit("dropped"))
                      .otherwise(pl.lit("moved")).alias("change"))
    )
    return pl.concat([changed, added.with_columns(pl.lit("added").alias("change"))], how="diagonal_relaxed")


def valuable_drops(changes: pl.DataFrame, usage: pl.DataFrame, free_agents: pl.DataFrame,
                   min_xfp: float, min_owned_pct: float) -> pl.DataFrame:
    """Dropped players worth a look: recent xFP or ESPN-wide ownership above the thresholds."""
    fa_ids = free_agents.select("player_id", pl.lit(True).alias("in_free_agent_pool"),
                                "projected_points_week", "injury_status")
    return (
        changes.filter(pl.col("change") == "dropped")
        .join(usage.select("espn_id", "xfp_recent", "snap_pct_recent", "games_recent"),
              left_on="player_id", right_on="espn_id", how="left")
        .join(fa_ids, on="player_id", how="left")
        .with_columns(pl.col("in_free_agent_pool").fill_null(False))
        .with_columns(
            ((pl.col("xfp_recent").fill_null(0) >= min_xfp)
             | (pl.col("owned_before").fill_null(0) >= min_owned_pct)).alias("alert")
        )
        .sort("alert", "xfp_recent", descending=True, nulls_last=True)
    )
