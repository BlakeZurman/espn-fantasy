"""Expert-consensus value model on a small hand-built league."""

import polars as pl

from analytics.value import min_keep_from_slots, roster_audit, tier, upgrades, waiver_pool

THRESHOLDS = {"RB": (12, 24, 40), "WR": (12, 30, 50), "TE": (5, 10, 16), "QB": (6, 12, 20)}


def pool(rows):
    cols = ["player_id", "player_name", "position", "team_id", "lineup_slot", "injury_status",
            "ros_pos_rank", "ros_overall_ecr"]
    df = pl.DataFrame([dict(zip(cols, r)) for r in rows], schema_overrides={"team_id": pl.Int64})
    return df.with_columns(pl.col("ros_overall_ecr").fill_null(999.0).alias("overall_sort"),
                           pl.lit("XXX").alias("nfl_team"))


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
])
KEEP = min_keep_from_slots(["QB", "RB", "RB", "WR", "WR", "TE", "RB/WR/TE", "D/ST", "K"])


def test_tiers():
    assert tier("RB", 1, THRESHOLDS) == "core"
    assert tier("RB", 24, THRESHOLDS) == "starter"
    assert tier("RB", 37, THRESHOLDS) == "depth"
    assert tier("RB", 44, THRESHOLDS) == "droppable"
    assert tier("RB", None, THRESHOLDS) == "droppable"


def test_waiver_pool_skips_long_term_injured_and_unranked():
    names = set(waiver_pool(LEAGUE)["player_name"])
    assert names == {"Skattebo", "Kincaid", "Marginal"}


def test_skattebo_replaces_worst_bench_player():
    pairs = upgrades(LEAGUE, 12, overall_gap=25, pos_gap=5, min_keep=KEEP)
    assert [(p["add"]["player_name"], p["drop"]["player_name"]) for p in pairs] == [("Skattebo", "Allgeier")]
    assert pairs[0]["gap"] == 90.0


def test_starters_and_ir_are_never_dropped():
    pairs = upgrades(LEAGUE, 12, overall_gap=1, pos_gap=1, min_keep=KEEP)
    dropped = {p["drop"]["player_name"] for p in pairs}
    assert dropped <= {"Allgeier", "Dobbins", "Collins"}
    assert "Henry" not in dropped and "Croskey" not in dropped  # starter at TE, and IR


def test_depth_guard_keeps_a_backup_rb():
    thin = LEAGUE.filter(~pl.col("player_name").is_in(["J Love"]))  # RBs left: Gibbs, Judkins, Allgeier, Dobbins
    pairs = upgrades(thin.with_columns(pl.when(pl.col("player_name") == "Marginal").then(pl.lit(30.0))
                                       .otherwise(pl.col("overall_sort")).alias("overall_sort")),
                     12, overall_gap=25, pos_gap=5, min_keep=KEEP)
    rb_drops = [p for p in pairs if p["drop"]["position"] == "RB" and p["add"]["position"] != "RB"]
    assert len(rb_drops) <= 1  # trading an RB for a WR may not leave fewer than 3 healthy RBs


def test_audit_flags_starter_beaten_by_free_agent():
    repl = {"TE": {"player_name": "Kincaid", "position": "TE", "ros_pos_rank": 10}}
    audit = {p["player_name"]: p for p in roster_audit(LEAGUE, 12, THRESHOLDS, repl, pos_gap=5)}
    assert audit["Henry"]["tier"] == "droppable" and audit["Henry"]["best_fa"] == "Kincaid"
    assert audit["Gibbs"]["tier"] == "core"
