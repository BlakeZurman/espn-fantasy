"""Per-player usage from nflverse, keyed by ESPN player_id (espn_id)."""

import polars as pl


def usage_weekly(data: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """One row per (espn_id, week): snaps, targets, carries, expected and actual PPR points."""
    stats = data["nfl-stats"].filter(pl.col("espn_id").is_not_null()).select(
        "espn_id", "week", "team", "position", "targets", "target_share", "carries", "receptions",
        "air_yards_share", pl.col("fantasy_points_ppr").alias("fp"),
    )
    snaps = data["nfl-snaps"].filter(pl.col("espn_id").is_not_null()).select(
        "espn_id", "week", pl.col("offense_pct").alias("snap_pct"),
    )
    opp = data["nfl-opportunity"].filter(pl.col("espn_id").is_not_null()).select(
        "espn_id", "week", pl.col("total_fantasy_points_exp").alias("xfp"),
    )
    # Full joins: a player can have snaps but no stat line, or stats without an opportunity row.
    out = stats.join(snaps, on=["espn_id", "week"], how="full", coalesce=True)
    return out.join(opp, on=["espn_id", "week"], how="full", coalesce=True).sort("espn_id", "week")


def usage_summary(weekly: pl.DataFrame, through_week: int, lookback: int = 3) -> pl.DataFrame:
    """Recent window (last `lookback` weeks through `through_week`) vs the weeks before it."""
    recent_start = through_week - lookback + 1
    recent = pl.col("week") >= recent_start

    def mean(col, when):
        return pl.col(col).filter(when).mean()

    return (
        weekly.filter(pl.col("week") <= through_week)
        .group_by("espn_id")
        .agg(
            pl.col("team").drop_nulls().last().alias("nfl_team_usage"),
            recent.sum().alias("games_recent"),
            mean("snap_pct", recent).alias("snap_pct_recent"),
            mean("snap_pct", ~recent).alias("snap_pct_before"),
            mean("target_share", recent).alias("target_share_recent"),
            mean("target_share", ~recent).alias("target_share_before"),
            mean("targets", recent).alias("targets_recent"),
            mean("carries", recent).alias("carries_recent"),
            mean("xfp", recent).alias("xfp_recent"),
            mean("fp", recent).alias("fp_recent"),
            mean("xfp", ~recent).alias("xfp_before"),
        )
        .with_columns(
            (pl.col("snap_pct_recent") - pl.col("snap_pct_before")).alias("snap_pct_trend"),
            (pl.col("target_share_recent") - pl.col("target_share_before")).alias("target_share_trend"),
            (pl.col("xfp_recent") - pl.col("fp_recent")).alias("xfp_minus_fp"),  # + = usage beat production
        )
        .with_columns(pl.selectors.float().round(3))
    )
