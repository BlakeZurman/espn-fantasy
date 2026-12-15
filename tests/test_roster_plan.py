"""The roster-move engine: one protected set, one depth check, no contradicting advice.

Scenarios are small hand-built rosters, one rule each. The first mirrors the real week-15 roster
of 2026-12-15, when the app said to drop Justice Hill (the only healthy RB and Judkins' named
backup) for a 7th WR.
"""

from datetime import datetime

from analytics import lineup
from analytics.roster_plan import check_consistency, depth_needs, plan_moves, reliability, season_phase

SLOTS = ["QB", "RB", "RB", "WR", "WR", "TE", "D/ST", "K", "RB/WR/TE"]
SLOT_COUNTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1, "D/ST": 1, "K": 1, "BE": 7, "IR": 1}
CFG = {"upgrade_min_overall_gap": 25, "upgrade_min_pos_gap": 5,
       "depth_backups": {"QB": 0, "RB": 1, "WR": 1, "TE": 0, "K": 0, "D/ST": 0},
       "tiers": {"QB": [6, 12, 20], "RB": [12, 24, 40], "WR": [12, 30, 50], "TE": [5, 10, 16],
                 "K": [5, 12, 20], "D/ST": [5, 12, 20]}}
REGULAR = {"playoffs": False, "bye": False, "no_game": False, "target_week": 10, "final_week": 17}
PLAYOFF = {"playoffs": True, "bye": True, "no_game": False, "target_week": 16, "final_week": 17}
TAG = {"active": "ACTIVE", "uncertain": "QUESTIONABLE", "out": "OUT"}


def player(pid, name, pos, slot, avail="active", tier="depth", overall=150.0, pos_rank=30, tag=None):
    return {"player_id": pid, "player_name": name, "position": pos, "lineup_slot": slot,
            "injury_status": tag or TAG[avail], "availability": avail, "news_signal": None,
            "tier": tier, "overall_sort": overall, "ros_overall_ecr": overall, "ros_pos_rank": pos_rank,
            "ros_label": f"{pos}{pos_rank}", "projected_points_week": 8.0, "nfl_team": "XXX"}


def fa(pid, name, pos, overall, pos_rank, avail="active"):
    return player(pid, name, pos, "FA", avail, "depth", overall, pos_rank)


# The 2026-12-15 roster (ids are arbitrary).
WEEK15 = [
    player(1, "Jordan Love", "QB", "QB", tier="core", overall=57.6, pos_rank=5),
    player(2, "Gibbs", "RB", "RB", "uncertain", "core", 1.0, 1),
    player(3, "Judkins", "RB", "RB", "uncertain", "depth", 91.6, 29),
    player(4, "Evans", "WR", "WR", "uncertain", "starter", 40.4, 19),
    player(5, "Burden", "WR", "WR", tier="starter", overall=40.8, pos_rank=18),
    player(6, "Collins", "WR", "RB/WR/TE", tier="starter", overall=26.6, pos_rank=13),
    player(7, "Kittle", "TE", "TE", tier="core", overall=50.0, pos_rank=2),
    player(8, "Seahawks D/ST", "D/ST", "D/ST", tier="core", overall=171.0, pos_rank=2, tag="NORMAL"),
    player(9, "Reichard", "K", "K", tier="core", overall=207.0, pos_rank=3),
    player(10, "Daniels", "QB", "BE", tier="depth", overall=101.4, pos_rank=13),
    player(11, "Meyers", "WR", "BE", tier="starter", overall=65.6, pos_rank=29),
    player(12, "Tyson", "WR", "BE", overall=81.0, pos_rank=36),
    player(13, "Allen", "WR", "BE", overall=83.0, pos_rank=37),
    player(14, "Shakir", "WR", "BE", overall=80.6, pos_rank=39),
    player(15, "Hill", "RB", "BE", tier="droppable", overall=205.2, pos_rank=47),
    player(16, "Vaki", "RB", "BE", "uncertain", "droppable", 182.2, 45),
    player(17, "J. Love", "RB", "IR", "out", "depth", 107.4, 35, tag="INJURY_RESERVE"),
]
STARTERS = set(range(1, 10))
BACKUPS = {15, 16}  # Hill backs up Judkins, Vaki backs up Gibbs
LEMON = fa(90, "Makai Lemon", "WR", 82.2, 45)
PERINE = fa(91, "Samaje Perine", "RB", 175.6, 38)


def run(roster, fas, protected, phase=REGULAR, holes=(), win=None, bye=None):
    plan = plan_moves(roster, fas, list(holes), SLOTS, SLOT_COUNTS, protected, bye or {}, phase, CFG, win)
    open_spots = 16 - sum(p["lineup_slot"] != "IR" for p in roster)
    assert check_consistency(plan["moves"], protected, plan["depth"], plan["depth_after"], open_spots) == []
    return plan


def drops(plan):
    return {m["drop"]["player_name"] for m in plan["moves"] if m.get("drop")}


# ---------- depth ----------

def test_questionable_players_count_as_71_percent_of_a_player():
    assert reliability(WEEK15[1], 16, {}) == 0.71
    assert reliability(WEEK15[14], 16, {}) == 1.0
    assert reliability(WEEK15[16], 16, {}) == 0.0                 # IR slot
    assert reliability(WEEK15[14], 16, {15: 16}) == 0.0           # on bye that week


def test_depth_targets_are_starters_plus_one_rb_and_wr_backup_plus_flex():
    need, groups = depth_needs(SLOTS, CFG["depth_backups"])
    assert need == {"QB": 1, "RB": 3, "WR": 3, "TE": 1, "D/ST": 1, "K": 1}
    assert groups == {"RB/WR/TE": ({"RB", "WR", "TE"}, 8)}


def test_week15_never_drops_the_only_healthy_rb_for_a_seventh_wr():
    plan = run(WEEK15, [LEMON], STARTERS | BACKUPS)
    assert "Hill" not in drops(plan) and plan["moves"] == []
    rb = next(d for d in plan["depth"] if d["position"] == "RB")
    assert rb["reliable"] == 3.13 and rb["status"] == "thin"


def test_depth_alone_blocks_the_hill_drop_even_if_he_were_not_a_named_backup():
    plan = run(WEEK15, [LEMON], STARTERS)
    assert not any(m["drop"]["position"] == "RB" and m["add"]["position"] == "WR"
                   for m in plan["moves"] if m.get("drop"))


def test_same_position_upgrade_still_happens_when_depth_allows():
    # Perine (RB, #176) over Hill (RB, #205): same position, so RB depth doesn't drop.
    plan = run(WEEK15, [PERINE], STARTERS)
    assert [(m["kind"], m["add"]["player_name"], m["drop"]["player_name"]) for m in plan["moves"]] == [
        ("upgrade", "Samaje Perine", "Hill")]


def test_playoffs_thin_rb_with_wr_surplus_suggests_an_optional_depth_swap():
    plan = run(WEEK15, [PERINE, LEMON], STARTERS | BACKUPS, PLAYOFF)
    swap = [m for m in plan["moves"] if m["kind"] == "balance"]
    assert len(swap) == 1 and swap[0]["add"]["player_name"] == "Samaje Perine"
    assert swap[0]["drop"]["position"] == "WR" and not swap[0]["worth_it"]


def test_regular_season_thin_position_is_left_alone():
    assert [m for m in run(WEEK15, [PERINE], STARTERS | BACKUPS)["moves"] if m["kind"] == "balance"] == []


def test_short_position_gets_a_depth_add_paid_by_surplus():
    # Hill is out this week but the experts rank him above Perine, so it isn't an upgrade: RB is
    # short (2.13 of 3) and the room comes from the WR surplus.
    hurt = [{**p, "availability": "out", "injury_status": "OUT", "tier": "depth", "overall_sort": 150.0,
             "ros_pos_rank": 30} if p["player_name"] == "Hill" else p for p in WEEK15]
    plan = run(hurt, [PERINE], STARTERS | {16})
    swap = [m for m in plan["moves"] if m["kind"] == "balance"]
    assert swap and swap[0]["worth_it"] and swap[0]["drop"]["position"] != "RB"


# ---------- every drop has an add; no spare drop on its own ----------

TWO_DST = [p for p in WEEK15 if p["player_name"] != "Allen"] + [
    player(30, "Steelers D/ST", "D/ST", "BE", tier="starter", overall=185.0, pos_rank=6, tag="NORMAL")]


def test_spare_dst_is_never_dropped_without_a_pickup():
    plan = run(TWO_DST, [], STARTERS | BACKUPS)
    assert plan["moves"] == [] and [s["player_name"] for s in plan["spares"]] == ["Steelers D/ST"]


def test_spare_dst_is_the_first_drop_when_room_is_needed():
    hole = {"week": 10, "position": "TE", "have": 0, "need": 1,
            "options": [fa(92, "Kincaid", "TE", 120.0, 10)]}
    plan = run(TWO_DST, [], STARTERS | BACKUPS, holes=[hole])
    assert drops(plan) == {"Steelers D/ST"} and plan["moves"][0]["worth_it"]


def test_two_holes_never_pick_the_same_free_agent():
    k = fa(93, "Any RB", "RB", 150.0, 30)
    holes = [{"week": 10, "position": "RB", "have": 1, "need": 2, "options": [k]},
             {"week": 10, "position": "RB/WR/TE", "have": 0, "need": 1, "options": [k, LEMON]}]
    plan = run(WEEK15, [], STARTERS | BACKUPS, holes=holes)
    adds = [m["add"]["player_name"] for m in plan["moves"] if m.get("add") and m["room"]]
    assert len(adds) == len(set(adds))


def test_hole_with_no_safe_drop_is_reported_not_silently_optional():
    full_core = [{**p, "tier": "core"} if p["lineup_slot"] == "BE" else p for p in WEEK15]
    hole = {"week": 10, "position": "TE", "have": 0, "need": 1, "options": [fa(92, "Kincaid", "TE", 120.0, 10)]}
    plan = run(full_core, [], STARTERS | BACKUPS, holes=[hole])
    assert plan["moves"][0]["room"] is None and plan["moves"][0]["add"]["player_name"] == "Kincaid"


def test_free_agent_who_is_out_is_never_added():
    plan = run(WEEK15, [fa(94, "Hurt star", "RB", 10.0, 3, "out")], STARTERS)
    assert not any(m["add"]["player_name"] == "Hurt star" for m in plan["moves"])


# ---------- the consistency checker itself ----------

def test_checker_catches_each_contradiction():
    hill, lemon = WEEK15[14], LEMON
    depth = [{"position": "RB", "status": "ok"}]
    assert "a lineup starter or named backup is dropped" in check_consistency(
        [{"kind": "upgrade", "add": lemon, "drop": hill, "room": "drop"}], {15}, depth, depth, 0)
    assert any("nothing to fill" in p for p in check_consistency(
        [{"kind": "upgrade", "add": None, "drop": hill, "room": "drop"}], set(), depth, depth, 0))
    assert "a player is dropped twice" in check_consistency(
        [{"kind": "upgrade", "add": lemon, "drop": hill, "room": "drop"},
         {"kind": "upgrade", "add": PERINE, "drop": hill, "room": "drop"}], set(), depth, depth, 0)
    assert any("short of its depth target" in p for p in check_consistency(
        [], set(), depth, [{"position": "RB", "status": "short"}], 0))


# ---------- season phase and no-opponent weeks ----------

INFO = {"regular_season_matchups": "14", "final_scoring_period": "17"}


def test_first_playoff_round_without_opponent_is_a_bye_aimed_at_next_week():
    assert season_phase(INFO, 15, None) == {"playoffs": True, "bye": True, "no_game": False,
                                            "target_week": 16, "final_week": 17}


def test_later_round_without_opponent_means_no_game():
    ph = season_phase(INFO, 16, None)
    assert ph["no_game"] and not ph["bye"] and ph["target_week"] == 16


def test_regular_week_with_opponent():
    assert season_phase(INFO, 10, 7) == {"playoffs": False, "bye": False, "no_game": False,
                                         "target_week": 10, "final_week": 17}


def lp(pid, name, proj, avail="active", tag="ACTIVE", kickoff="2026-12-20T13:00"):
    return {"player_id": pid, "player_name": name, "position": "RB", "projected_points": proj, "on_bye": False,
            "lineup_slot": "RB", "injury_status": tag, "availability": avail, "availability_reason": "tag",
            "game_time": datetime.fromisoformat(kickoff), "projection_missing": False}


def test_close_call_without_opponent_is_a_note_not_a_100_percent_comparison():
    d = lineup._decision("RB", lp(1, "A", 12.0), lp(2, "B", 11.0), {"RB": 7.0}, 0.30, None, None,
                         datetime(2026, 12, 15))
    assert d["lean"] == "A" and d["win_prob_keep"] is None and not d["needs_attention"]
    assert d["notes"] and "no matchup this week" in d["reasons"][0]


def test_doubtful_starter_without_opponent_compares_expected_points():
    starter = lp(1, "Doubtful star", 20.0, "uncertain", "DOUBTFUL", "2026-12-20T20:20")
    backup = lp(2, "Early backup", 8.0)
    commit = {"play_prob": 0.07, "keep_win": None, "starter_kickoff": "Sun 8:20 PM",
              "backup_kickoff": "Sun 1:00 PM", "tag": "doubtful"}
    d = lineup._decision("RB", starter, backup, {"RB": 7.0}, 0.30, None, None, datetime(2026, 12, 15), commit)
    assert d["lean"] == "Early backup" and d["commit"]["keep_pts"] == 1.4 and d["commit"]["swap_pts"] == 8.0


def test_hole_fill_needing_a_real_drop_is_optional_when_there_is_no_game():
    hole = {"week": 16, "position": "TE", "have": 0, "need": 1, "options": [fa(92, "Kincaid", "TE", 120.0, 10)]}
    no_game = {**PLAYOFF, "bye": False, "no_game": True}
    bye = run(WEEK15, [], STARTERS | BACKUPS, PLAYOFF, holes=[hole])["moves"][0]
    gone = run(WEEK15, [], STARTERS | BACKUPS, no_game, holes=[hole])["moves"][0]
    assert bye["drop"]["tier"] == "depth" and bye["worth_it"]       # bye: the fill is for next week's game
    assert gone["drop"] is not None and not gone["worth_it"]       # no game: nothing to protect
