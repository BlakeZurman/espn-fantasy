"""How far off ESPN's projections have been, and whether usage data improves on them."""

import polars as pl

from analytics.data import USAGE_POSITIONS


def projection_errors(player_weeks: pl.DataFrame) -> pl.DataFrame:
    """Rostered player-weeks with both numbers; error = actual - projected.

    Inactive weeks stay in: a projected starter who sits is exactly the miss that hurts.
    """
    return (
        player_weeks
        .filter((pl.col("week_status") != "bye") & ~pl.col("projection_missing") & ~pl.col("actual_missing"))
        .with_columns((pl.col("actual_points") - pl.col("projected_points")).alias("error"))
    )


def accuracy_by_position(player_weeks: pl.DataFrame) -> pl.DataFrame:
    return (
        projection_errors(player_weeks)
        .group_by("position")
        .agg(
            pl.len().alias("n"),
            pl.col("error").abs().mean().round(2).alias("mae"),
            pl.col("error").mean().round(2).alias("bias"),  # + means ESPN projected too low
            pl.col("error").std().round(2).alias("error_sd"),
        )
        .sort("position")
    )


def opponent_rank_direction(nfl_stats: pl.DataFrame, rated: pl.DataFrame) -> pl.DataFrame:
    """Settle what ESPN's opponent_pos_rank means.

    Ranks each defense by PPR points allowed per game to each position (1 = most allowed),
    then correlates that with ESPN's rank for the same opponent/position. A correlation
    near +1 means ESPN rank 1 = easiest matchup; near -1 means rank 1 = toughest.
    """
    allowed = (
        nfl_stats.filter(pl.col("position").is_in(USAGE_POSITIONS))
        .group_by("opponent_team", "position", "week")
        .agg(pl.col("fantasy_points_ppr").sum())
        .group_by("opponent_team", "position")
        .agg(pl.col("fantasy_points_ppr").mean().alias("ppr_allowed_per_game"))
        .with_columns(pl.col("ppr_allowed_per_game").rank(descending=True).over("position").alias("allowed_rank"))
    )
    espn = (
        rated.filter(pl.col("opponent_pos_rank").is_not_null() & pl.col("position").is_in(USAGE_POSITIONS))
        .select("opponent", "position", "opponent_pos_rank")
        .unique()
    )
    joined = espn.join(allowed, left_on=["opponent", "position"], right_on=["opponent_team", "position"])
    return joined.group_by("position").agg(
        pl.len().alias("n"),
        pl.corr("opponent_pos_rank", "allowed_rank", method="spearman").round(2).alias("spearman"),
    ).sort("position")


def backtest_blend(player_weeks: pl.DataFrame, usage_weekly: pl.DataFrame,
                   weights=(0.0, 0.1, 0.2, 0.3, 0.4, 0.5), lookback: int = 3) -> pl.DataFrame:
    """MAE of (1-w)*ESPN projection + w*(prior-weeks expected points), per weight.

    Expected points come only from weeks before the one being predicted, so this is an
    honest out-of-sample check of whether usage data adds anything to ESPN's number.
    """
    xfp = usage_weekly.select("espn_id", "week", "xfp").sort("week")
    rows = projection_errors(player_weeks).filter(pl.col("position").is_in(USAGE_POSITIONS))
    prior = (
        rows.select("player_id", "week")
        .join(xfp, left_on="player_id", right_on="espn_id")
        .filter((pl.col("week_right") < pl.col("week")) & (pl.col("week_right") >= pl.col("week") - lookback))
        .group_by("player_id", "week")
        .agg(pl.col("xfp").mean().alias("xfp_prior"))
    )
    sample = rows.join(prior, on=["player_id", "week"])
    out = []
    for w in weights:
        pred = (1 - w) * sample["projected_points"] + w * sample["xfp_prior"]
        out.append({"weight_on_usage": w, "n": sample.height,
                    "mae": round(float((sample["actual_points"] - pred).abs().mean()), 3)})
    return pl.DataFrame(out)
