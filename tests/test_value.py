"""Expert-consensus value model on a small hand-built league."""

import polars as pl

from analytics.value import roster_audit, tier, waiver_pool

THRESHOLDS = {"RB": (12, 24, 40), "WR": (12, 30, 50), "TE": (5, 10, 16), "QB": (6, 12, 20)}


def pool(rows):
    cols = ["player_id", "player_name", "position", "team_id", "lineup_slot", "injury_status",
            "ros_pos_rank", "ros_overall_ecr"]
    df = pl.DataFrame([dict(zip(cols, r)) for r in rows], schema_overrides={"team_id": pl.Int64})
    return df.with_columns(pl.col("ros_overall_ecr").fill_null(999.0).alias("overall_sort"),
                           pl.lit("XXX").alias("nfl_team"),
                           pl.when(pl.col("player_name") == "Out this week").then(pl.lit("out"))
                           .otherwise(pl.lit("active")).alias("availability"))


LEAGUE = pool([
    # my team (12)
    (1, "Gibbs", "RB", 12, "RB", "ACTIVE", 1, 1.0),
    (2, "J Love", "RB", 12, "RB", "ACTIVE", 17, 48.0),
    (3, "Judkins", "RB", 12, "RB/WR/TE", "ACTIVE", 23, 69.0),
    (4, "Allgeier", "RB", 12, "BE", "ACTIVE", 42, 174.0),
    (5, "Dobbins", "RB", 12, "BE", "ACTIVE", 37, 139.0),
    (6, "Collins", "WR", 12, "BE", "ACTIVE", 11, 20.0),
    (7, "Meyers", "WR", 12, "WR", "ACTIVE", 39, 79.0),
    (8, "Burden", "WR", 12, "WR", "ACTIVE", 22, 48.0),
    (9, "Henry", "TE", 12, "TE", "ACTIVE", 23, 150.0),
    (10, "Croskey", "RB", 12, "IR", "INJURY_RESERVE", 51, 198.0),
    # free agents
    (20, "Skattebo", "RB", None, "FA", "QUESTIONABLE", 24, 84.0),
    (21, "Kincaid", "TE", None, "FA", "ACTIVE", 10, 120.0),
    (22, "Long-term hurt", "WR", None, "FA", "INJURY_RESERVE", 5, 10.0),
    (23, "Unranked guy", "WR", None, "FA", "ACTIVE", None, None),
    (24, "Marginal", "WR", None, "FA", "ACTIVE", 45, 160.0),
    (25, "Out this week", "WR", None, "FA", "OUT", 8, 30.0),
])


def test_tiers():
    assert tier("RB", 1, THRESHOLDS) == "core"
    assert tier("RB", 24, THRESHOLDS) == "starter"
    assert tier("RB", 37, THRESHOLDS) == "depth"
    assert tier("RB", 44, THRESHOLDS) == "droppable"
    assert tier("RB", None, THRESHOLDS) == "droppable"


def test_waiver_pool_skips_long_term_injured_unranked_and_out_this_week():
    names = set(waiver_pool(LEAGUE)["player_name"])
    assert names == {"Skattebo", "Kincaid", "Marginal"}  # a questionable free agent stays in


def test_audit_flags_starter_beaten_by_free_agent():
    repl = {"TE": {"player_name": "Kincaid", "position": "TE", "ros_pos_rank": 10}}
    audit = {p["player_name"]: p for p in roster_audit(LEAGUE, 12, THRESHOLDS, repl, pos_gap=5)}
    assert audit["Henry"]["tier"] == "droppable" and audit["Henry"]["best_fa"] == "Kincaid"
    assert audit["Gibbs"]["tier"] == "core"
