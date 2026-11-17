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


# ---------- making room for a one-week hole pickup ----------

from analytics.value import make_room  # noqa: E402

SLOT_COUNTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1, "D/ST": 1, "K": 1, "BE": 7, "IR": 1}
EVEN = {"my_mean": 100.0, "my_var": 400.0, "opp_mean": 100.0, "opp_var": 400.0, "err_sd": {"D/ST": 5.0, "RB": 7.0}}


def roster(*rows):
    """(id, name, position, slot, injury, tier, overall) -> audit rows."""
    return [{"player_id": i, "player_name": n, "position": pos, "lineup_slot": slot, "injury_status": inj,
             "tier": t, "overall_sort": ov, "ros_label": f"{pos}?"} for i, n, pos, slot, inj, t, ov in rows]


FULL = roster(
    (1, "QB1", "QB", "QB", "ACTIVE", "core", 40.0), (2, "RB1", "RB", "RB", "ACTIVE", "core", 1.0),
    (3, "RB2", "RB", "RB", "ACTIVE", "starter", 60.0), (4, "WR1", "WR", "WR", "ACTIVE", "starter", 20.0),
    (5, "WR2", "WR", "WR", "ACTIVE", "starter", 30.0), (6, "TE1", "TE", "TE", "ACTIVE", "core", 50.0),
    (7, "FLEX", "WR", "RB/WR/TE", "ACTIVE", "starter", 45.0), (8, "DST", "D/ST", "D/ST", "ACTIVE", "core", 160.0),
    (9, "K", "K", "K", "ACTIVE", "core", 200.0),
    (10, "Backup QB", "QB", "BE", "ACTIVE", "core", 55.0), (11, "Bench RB", "RB", "BE", "ACTIVE", "depth", 120.0),
    (12, "Bench WR a", "WR", "BE", "ACTIVE", "depth", 85.0), (13, "Bench WR b", "WR", "BE", "ACTIVE", "depth", 95.0),
    (14, "Bench TE", "TE", "BE", "ACTIVE", "depth", 110.0), (15, "Hurt RB", "RB", "BE", "INJURY_RESERVE", "droppable", 220.0),
    (16, "Bench WR c", "WR", "BE", "ACTIVE", "starter", 70.0),
    (17, "IR guy", "RB", "IR", "INJURY_RESERVE", "depth", 130.0),
)
STARTERS = set(range(1, 10))  # ids 1-9 fill the starting slots
DST_HOLE = {"week": 11, "position": "D/ST", "have": 0, "need": 1,
            "options": [{"player_id": 90, "player_name": "Steelers", "position": "D/ST", "projected_points_week": 7.0}]}
RB_HOLE = {"week": 11, "position": "RB", "have": 1, "need": 2,
           "options": [{"player_id": 91, "player_name": "Hill", "position": "RB", "projected_points_week": 9.0}]}


def test_full_roster_drops_injured_droppable_first_then_worst_overall_depth():
    plans = make_room(FULL, [DST_HOLE, RB_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, EVEN)
    assert [p["drop"]["player_name"] for p in plans] == ["Hurt RB", "Bench RB"]
    assert all(p["worth_it"] for p in plans)
    assert plans[1]["win_after"] > plans[1]["win_before"]


def test_starters_core_and_needed_players_are_never_dropped():
    plans = make_room(FULL, [DST_HOLE, RB_HOLE, DST_HOLE, RB_HOLE, DST_HOLE], SLOT_COUNTS,
                      STARTERS | {11, 14}, [], KEEP, EVEN)
    dropped = [p["drop"]["player_name"] for p in plans if p["drop"]]
    # Bench RB / TE are needed this week; Backup QB is core and Bench WR c is starter tier.
    assert dropped == ["Hurt RB", "Bench WR b", "Bench WR a"]
    assert plans[-1]["room"] is None and not plans[-1]["worth_it"]


def test_open_spot_and_open_ir_come_before_a_drop():
    short = [p for p in FULL if p["player_name"] != "Bench WR c"]
    assert make_room(short, [DST_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, EVEN)[0]["room"] == "open spot"
    no_ir = [p for p in FULL if p["player_name"] != "IR guy"]
    plan = make_room(no_ir, [DST_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, EVEN)[0]
    assert plan["room"] == "IR" and plan["ir_move"]["player_name"] == "Hurt RB" and plan["drop"] is None


def test_depth_drop_that_barely_moves_a_lopsided_matchup_is_optional():
    lopsided = {**EVEN, "my_mean": 160.0}
    rows = [{**p, "tier": "core"} if p["player_name"] == "Hurt RB" else p for p in FULL]  # still a full roster
    plan = make_room(rows, [DST_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, lopsided)[0]
    assert plan["drop"]["tier"] == "depth" and not plan["worth_it"]


# ---------- spare kickers and defenses ----------

from analytics.value import spare_streamers  # noqa: E402


def with_steelers(slot):
    """FULL with a second D/ST (Steelers, D/ST6) in place of Bench WR c; Seattle is DST (D/ST2)."""
    rows = [{**p, "ros_pos_rank": 2 if p["player_name"] == "DST" else None} for p in FULL
            if p["player_name"] != "Bench WR c"]
    steelers = roster((30, "Steelers", "D/ST", slot, "ACTIVE", "starter", 185.0))[0]
    return rows + [{**steelers, "ros_pos_rank": 6}]


def test_week_after_the_bye_the_lower_ranked_dst_is_a_spare():
    spares = spare_streamers(with_steelers("BE"), SLOT_COUNTS, keep_ids={8})
    assert [s["player_name"] for s in spares] == ["Steelers"] and spares[0]["kept"]["player_name"] == "DST"


def test_streamer_covering_this_weeks_bye_is_not_a_spare():
    # Seattle on bye: the lineup starts the Steelers, so neither D/ST is offered as a drop.
    assert spare_streamers(with_steelers("D/ST"), SLOT_COUNTS, keep_ids={30}) == []


def test_spare_dst_is_dropped_before_any_depth_player_even_at_starter_tier():
    rows = with_steelers("BE")
    spares = spare_streamers(rows, SLOT_COUNTS, keep_ids={8})
    plan = make_room(rows, [RB_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, EVEN, spares)[0]
    assert plan["drop"]["player_name"] == "Steelers" and plan["drop"]["spare"] and plan["worth_it"]


def test_dst_bye_pickup_is_a_one_week_stream():
    plan = make_room(FULL, [DST_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, EVEN)[0]
    assert plan["stream"] and plan["regular"] == "DST"
    assert not make_room(FULL, [RB_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, EVEN)[0]["stream"]


def test_injured_player_left_in_a_starting_slot_is_still_the_first_drop():
    # ESPN has Hurt RB in an RB slot (the suggested lineup benches him) and RB2 (on bye) on the bench.
    rows = [{**p, "lineup_slot": "RB"} if p["player_name"] == "Hurt RB" else
            {**p, "lineup_slot": "BE"} if p["player_name"] == "RB2" else p for p in FULL]
    plan = make_room(rows, [DST_HOLE], SLOT_COUNTS, STARTERS, [], KEEP, EVEN)[0]
    assert plan["drop"]["player_name"] == "Hurt RB"
