"""Logic checks: plain rules a fantasy expert would agree with, each run through the real engine.

Plan: docs/2026-12-20-logic-checks-and-reasons.md (rules A-H). Audit of old vs new results:
docs/2026-12-20-logic-audit.md. Each test's docstring states the rule and why experts hold it.

Trigger: on 2026-12-20 the report said "add Keenan Allen (WR40, #78), drop Quinshon Judkins
(RB32, #113)" while the roster was short at RB (2.71 reliable of 3 wanted) and had extra WRs
(6.71 of 3). The fixture REAL_W16 rebuilds that roster from the published report.
"""

from analytics.lineup import optimal_lineup
from analytics.roster_plan import plan_moves
from tests.test_roster_plan import CFG, PLAYOFF, REGULAR, SLOT_COUNTS, SLOTS, fa, player, run


def moves_of(plan):
    """(kind, add, drop) per move, for readable asserts."""
    return [(m["kind"], m["add"]["player_name"] if m.get("add") else None,
             m["drop"]["player_name"] if m.get("drop") else None) for m in plan["moves"]]


def drops(plan):
    return {m["drop"]["player_name"] for m in plan["moves"] if m.get("drop")}


# ---------- the real week-16 roster (2026-12-20 report; week 15 is a playoff bye) ----------

def _real_roster(judkins_out: bool) -> list[dict]:
    judkins = (player(12, "Quinshon Judkins", "RB", "RB", "out", "depth", 113.0, 32, tag="OUT") if judkins_out
               else player(12, "Quinshon Judkins", "RB", "RB", "active", "depth", 113.0, 32))
    gibbs = {**player(3, "Jahmyr Gibbs", "RB", "RB", "uncertain", "core", 1.0, 1), "news_signal": "expected_to_play"}
    return [
        player(1, "Jordan Love", "QB", "QB", tier="core", overall=57.0, pos_rank=5),
        player(2, "Jayden Daniels", "QB", "BE", tier="starter", overall=95.0, pos_rank=12),
        gibbs,
        judkins,
        player(13, "Jeremiyah Love", "RB", "IR", "out", "depth", 96.0, 26, tag="INJURY_RESERVE"),
        player(14, "Samaje Perine", "RB", "BE", "uncertain", "depth", 152.0, 40),
        player(15, "Justice Hill", "RB", "BE", tier="droppable", overall=187.0, pos_rank=45),
        player(20, "Nico Collins", "WR", "RB/WR/TE", tier="starter", overall=31.0, pos_rank=14),
        player(21, "Luther Burden III", "WR", "WR", tier="starter", overall=43.0, pos_rank=21),
        player(22, "Mike Evans", "WR", "WR", "uncertain", "starter", 45.0, 23),
        player(23, "Jakobi Meyers", "WR", "BE", tier="starter", overall=60.0, pos_rank=28),
        player(24, "Khalil Shakir", "WR", "BE", overall=67.0, pos_rank=35),
        player(25, "Jordyn Tyson", "WR", "BE", overall=82.0, pos_rank=42),
        player(26, "Makai Lemon", "WR", "BE", tier="droppable", overall=95.0, pos_rank=51),
        player(30, "George Kittle", "TE", "TE", tier="core", overall=35.0, pos_rank=2),
        player(31, "Will Reichard", "K", "K", tier="core", overall=None, pos_rank=3),
        player(32, "Seahawks D/ST", "D/ST", "D/ST", tier="core", overall=None, pos_rank=2, tag="NORMAL"),
    ]


REAL_W16 = _real_roster(judkins_out=True)
REAL_W16_HEALTHY = _real_roster(judkins_out=False)
# Recommended week-16 lineup (Perine moved in for Judkins) plus the backups the report kept:
# Hill for the uncertain RBs, Meyers for the uncertain WR (Evans).
REAL_PROTECTED = {1, 3, 14, 20, 21, 22, 30, 31, 32} | {15, 23}
REAL_FAS = [
    fa(101, "Keenan Allen", "WR", 78.0, 40), fa(102, "Konata Mumpfield", "WR", 80.0, 41),
    fa(103, "Caleb Douglas", "WR", 83.0, 43),
    fa(104, "Rico Dowdle", "RB", 182.0, 43), fa(105, "Kaytron Allen", "RB", 180.0, 44),
    fa(106, "Anthony Richardson Sr.", "QB", 101.0, 13), fa(107, "Dalton Kincaid", "TE", 108.0, 10),
    fa(108, "Evan McPherson", "K", None, 5), fa(109, "Packers D/ST", "D/ST", None, 11),
]


def run_real(roster):
    return run(roster, REAL_FAS, REAL_PROTECTED, PLAYOFF)


# ---------- A. never drop at a short/thin position to add a different position ----------

def test_real_week16_depth_matches_the_published_report():
    """The fixture reproduces the report's depth table, so the checks below test the real case."""
    rows = {r["position"]: r for r in run_real(REAL_W16)["depth"]}
    assert rows["RB"]["reliable"] == 2.71 and rows["RB"]["status"] == "short"
    assert rows["WR"]["reliable"] == 6.71 and rows["WR"]["status"] == "surplus"
    assert rows["RB/WR/TE"]["reliable"] == 10.42


def test_real_week16_judkins_not_dropped_for_surplus_wr():
    """Rule A: never drop a player at a short or thin position to add a different position.

    Judkins is out for week 16 only (not IR), so he counted 0 this week and the old depth check
    let him go. But he still counts as an RB for the rest of the playoffs, and RB is already short.
    Experts: fill weak positions first (RotoBaller, SI); RBs get hurt more than WRs (PFF), so RB
    insurance matters in the playoffs (ESPN, CBS); a 7th WR is a wasted slot (SI)."""
    plan = run_real(REAL_W16)
    assert "Quinshon Judkins" not in drops(plan)
    assert not any(m["drop"]["position"] == "RB" and m["add"]["position"] != "RB"
                   for m in plan["moves"] if m.get("drop"))


def test_real_week16_healthy_judkins_not_dropped_for_surplus_wr():
    """Rule A, healthy variant: with Judkins healthy RB is 3.71 of 3 (thin, no spare); dropping
    him for a WR would leave RB short. Same expert reasons as above."""
    plan = run_real(REAL_W16_HEALTHY)
    assert "Quinshon Judkins" not in drops(plan)
    assert not any(m["drop"]["position"] == "RB" and m["add"]["position"] != "RB"
                   for m in plan["moves"] if m.get("drop"))


# A generic deep roster: RB 4 of 3 (ok), WR 6 of 3 (surplus), TE 2 of 1, 16 active players.
def deep_roster(**changes):
    base = [
        player(1, "QB1", "QB", "QB", tier="core", overall=40.0, pos_rank=4),
        player(2, "QB2", "QB", "BE", tier="depth", overall=120.0, pos_rank=16),
        player(3, "RB1", "RB", "RB", tier="core", overall=5.0, pos_rank=3),
        player(4, "RB2", "RB", "RB", tier="starter", overall=30.0, pos_rank=12),
        player(5, "RB3", "RB", "BE", tier="depth", overall=100.0, pos_rank=30),
        player(6, "RB4", "RB", "BE", tier="depth", overall=130.0, pos_rank=38),
        player(7, "WR1", "WR", "WR", tier="core", overall=8.0, pos_rank=4),
        player(8, "WR2", "WR", "WR", tier="starter", overall=25.0, pos_rank=12),
        player(9, "WR3", "WR", "RB/WR/TE", tier="starter", overall=35.0, pos_rank=18),
        player(10, "WR4", "WR", "BE", tier="depth", overall=70.0, pos_rank=33),
        player(11, "WR5", "WR", "BE", tier="depth", overall=75.0, pos_rank=36),
        player(12, "WR6", "WR", "BE", tier="depth", overall=80.0, pos_rank=38),
        player(13, "TE1", "TE", "TE", tier="core", overall=50.0, pos_rank=3),
        player(14, "TE2", "TE", "BE", tier="droppable", overall=150.0, pos_rank=18),
        player(15, "K", "K", "K", tier="core", overall=None, pos_rank=4),
        player(16, "DST", "D/ST", "D/ST", tier="core", overall=None, pos_rank=4, tag="NORMAL"),
    ]
    return [{**p, **changes.get(p["player_name"], {})} for p in base]


DEEP_STARTERS = {1, 3, 4, 7, 8, 9, 13, 15, 16}


def test_rb_with_no_spare_is_not_dropped_for_a_wr():
    """Rule A (generic): RB has exactly one spare (4 of 3); dropping one for a WR leaves RB at its
    bare target with no injury cover, while WR already has surplus. Experts: positional need
    before raw rank (RotoBaller, SI); backups at RB over unstartable players elsewhere (CBS)."""
    roster = [p for p in deep_roster() if p["player_name"] != "TE2"]
    plan = run(roster, [fa(50, "Hot WR", "WR", 60.0, 30)], DEEP_STARTERS, PLAYOFF)
    assert not any(m["drop"]["position"] == "RB" for m in plan["moves"] if m.get("drop"))


# ---------- B. no drop to add at a surplus position unless it replaces a worse same-position player ----------

def test_no_cross_position_add_at_a_surplus_position():
    """Rule B: WR is in surplus (6 of 3). A free-agent WR may replace a worse WR, but must not
    push out a TE/RB just because his overall rank is better. Experts: a 6th/7th WR you'd never
    start is a wasted slot (SI); overall rank mixes positions and ignores your replacement level
    (FantasyPros, VBD sources)."""
    plan = run(deep_roster(), [fa(50, "Hot WR", "WR", 60.0, 30)], DEEP_STARTERS)
    for m in plan["moves"]:
        if m.get("drop") and m["add"]["position"] == "WR":
            assert m["drop"]["position"] == "WR"


def test_surplus_position_add_may_replace_a_worse_same_position_player():
    """Rule B (allowed side): the same WR clearly beats my worst WR (60 vs 90), so the WR-for-WR
    swap is still recommended. Upgrading within a position never weakens depth."""
    roster = deep_roster(WR6={"overall_sort": 90.0, "ros_overall_ecr": 90.0})
    plan = run(roster, [fa(50, "Hot WR", "WR", 60.0, 30)], DEEP_STARTERS)
    assert moves_of(plan) == [("upgrade", "Hot WR", "WR6")]


# ---------- C. same-position upgrade with a clear expert gap is still recommended ----------

def test_same_position_upgrade_with_clear_gap_is_recommended():
    """Rule C: a free-agent RB ranked 60 overall vs my worst RB at 130 (gap 70 >= 25) is a clear
    upgrade at the same position; experts compare within a position (FantasyPros, VBD)."""
    plan = run(deep_roster(), [fa(50, "Better RB", "RB", 60.0, 22)], DEEP_STARTERS)
    assert moves_of(plan) == [("upgrade", "Better RB", "RB4")]
    m = plan["moves"][0]
    assert m["same_position"] is True
    assert [e["position"] for e in m["depth_effect"]] == ["RB"]


def test_same_position_upgrade_below_the_gap_is_not_recommended():
    """Rule C (bar): a gap smaller than 25 overall spots is noise in expert rankings; no move."""
    roster = [p for p in deep_roster() if p["player_name"] != "TE2"]
    plan = run(roster, [fa(50, "Slightly better RB", "RB", 115.0, 35)], DEEP_STARTERS)
    assert plan["moves"] == []


# ---------- D. cross-position swap only when the drop's position keeps a spare and the add's isn't surplus ----------

RB_DEEP = deep_roster(WR5={"position": "RB", "player_name": "RB5", "overall_sort": 150.0,
                           "ros_overall_ecr": 150.0, "ros_pos_rank": 45},
                      WR6={"position": "RB", "player_name": "RB6", "overall_sort": 160.0,
                           "ros_overall_ecr": 160.0, "ros_pos_rank": 48},
                      TE2={"position": "QB", "player_name": "QB3", "overall_sort": 140.0, "ros_pos_rank": 20})
# RB 6 of 3 (surplus), WR 4 of 3 (ok), TE 1 of 1.


def test_cross_position_swap_allowed_from_a_surplus_position():
    """Rule D (allowed): RB has 6 of 3, WR 4 of 3. Dropping my 6th RB for a much better WR keeps
    RB with spares and WR isn't in surplus, so the swap helps. Experts: don't hold players you'd
    never start (NBC, SI); use the slot where the roster is thinner."""
    plan = run(RB_DEEP, [fa(50, "Hot WR", "WR", 60.0, 30)], DEEP_STARTERS)
    assert moves_of(plan) == [("upgrade", "Hot WR", "RB6")]
    m = plan["moves"][0]
    assert m["same_position"] is False
    effect = {e["position"]: e for e in m["depth_effect"]}
    assert effect["RB"]["reliable_before"] == 6 and effect["RB"]["reliable_after"] == 5
    assert effect["RB"]["status_after"] in ("ok", "surplus") and effect["WR"]["status_before"] != "surplus"
    assert set(effect["RB"]) == {"position", "reliable_before", "reliable_after", "need", "status_before",
                                 "status_after"}


def test_cross_position_swap_blocked_when_drop_position_would_lose_its_spare():
    """Rule D (blocked): with RB at 4 of 3 and WR at 3 of 3, dropping an RB for a WR leaves RB at
    its bare target with no injury cover. Experts: RBs miss the most games (PFF); keep RB insurance
    into the playoffs (ESPN)."""
    roster = [p for p in deep_roster() if p["player_name"] not in ("WR5", "WR6", "TE2")]
    plan = run(roster, [fa(50, "Hot WR", "WR", 60.0, 30)], DEEP_STARTERS, PLAYOFF)
    assert not any(m["drop"]["position"] == "RB" and m["add"]["position"] == "WR"
                   for m in plan["moves"] if m.get("drop"))


# ---------- E. drops never create or deepen a shortage ----------

def test_drop_never_leaves_a_met_position_short():
    """Rule E (existing): RB exactly at target (3 of 3); no drop may take it to 2. A starting
    position without a backup is a forced zero when someone gets hurt (PFF injury rates)."""
    roster = [p for p in deep_roster() if p["player_name"] != "RB4"]
    plan = run(roster, [fa(50, "Hot TE", "TE", 20.0, 2)], DEEP_STARTERS)
    rb = {r["position"]: r for r in plan["depth_after"]}["RB"]
    assert rb["status"] != "short"


def test_hole_fill_never_drops_from_a_position_already_short():
    """Rule E (new): RB is already short (2 of 3). Filling a TE hole must not take another RB
    away; it should drop from elsewhere or report that there is no safe drop. Experts: fill weak
    positions first, never weaken them further (RotoBaller, SI)."""
    roster = [{**p, "tier": "starter"} if p["lineup_slot"] == "BE" else p
              for p in deep_roster() if p["player_name"] not in ("RB4", "TE1")]
    roster = [{**p, "tier": "depth"} if p["player_name"] == "RB3" else p for p in roster]
    roster = [{**p, "availability": "out", "injury_status": "OUT"} if p["player_name"] == "RB2" else p
              for p in roster]  # RB: 2 of 3 this week
    roster.append(player(17, "QB3", "QB", "BE", tier="starter", overall=140.0, pos_rank=22))
    roster.append(player(18, "WR7", "WR", "BE", tier="starter", overall=85.0, pos_rank=40))
    hole = {"week": 10, "position": "TE", "have": 0, "need": 1, "options": [fa(92, "Kincaid", "TE", 120.0, 10)]}
    plan = run(roster, [], {1, 3, 4, 7, 8, 9, 15, 16}, holes=[hole])
    assert "RB3" not in drops(plan)


# ---------- F. lineup basics ----------

def lu(pid, pos, proj, injury="ACTIVE", bye=False, slot="BE"):
    return {"player_id": pid, "position": pos, "projected_points": proj, "lineup_slot": slot,
            "injury_status": injury, "on_bye": bye, "locked": False,
            "eligible_slots": [pos] + (["RB/WR/TE"] if pos in ("RB", "WR", "TE") else []) + ["BE"]}


def test_lineup_never_starts_out_bye_or_ir_over_a_healthy_bench_player():
    """Rule F: an OUT, bye-week or IR player scores zero; any healthy player beats him. Experts:
    "Out = move on" (ESPN beginners guide)."""
    players = [lu(1, "RB", 25, "OUT"), lu(2, "RB", 20, bye=True), lu(3, "RB", 18, slot="IR"),
               lu(4, "RB", 6), lu(5, "RB", 5), lu(6, "WR", 10), lu(7, "WR", 9), lu(8, "TE", 7)]
    best = optimal_lineup(players, ["RB", "RB", "WR", "WR", "TE"])
    assert not {1, 2, 3} & set(best) and {4, 5} <= set(best)


def test_lineup_fills_every_slot_and_flex_takes_best_remaining():
    """Rule F: every starting slot is filled, and the flex goes to the highest projection left
    among RB/WR/TE (projections are the in-week tool experts use for flex calls, FantasyPros)."""
    players = [lu(1, "RB", 20), lu(2, "RB", 15), lu(3, "RB", 12), lu(4, "WR", 18), lu(5, "WR", 10),
               lu(6, "WR", 11), lu(7, "TE", 8), lu(8, "TE", 4)]
    slots = ["RB", "RB", "WR", "WR", "TE", "RB/WR/TE"]
    best = optimal_lineup(players, slots)
    assert sorted(best.values()) == sorted(slots)
    assert best[3] == "RB/WR/TE"


# ---------- G. starters and named backups are never dropped ----------

def test_lineup_starters_and_named_backups_are_never_dropped():
    """Rule G: the players this week's lineup uses (starters, and the backup for each
    questionable starter) are never dropped. Experts: Q = prepare a backup (ESPN)."""
    cases = [(REAL_W16, REAL_FAS, REAL_PROTECTED, PLAYOFF), (REAL_W16_HEALTHY, REAL_FAS, REAL_PROTECTED, PLAYOFF),
             (deep_roster(), [fa(50, "Hot WR", "WR", 60.0, 30), fa(51, "Better RB", "RB", 60.0, 22)],
              DEEP_STARTERS | {5}, REGULAR)]
    for roster, fas, protected, phase in cases:
        plan = run(roster, fas, protected, phase)
        assert not {m["drop"]["player_id"] for m in plan["moves"] if m.get("drop")} & protected


# ---------- H. hole fills drop from the position with the most surplus first ----------

def test_hole_fill_drops_from_the_most_surplus_position_first():
    """Rule H: with an empty TE slot and only depth-tier bench players, the drop comes from WR
    (6 of 3) before RB (4 of 3), even though the WR is ranked better overall. Experts: spend
    surplus, protect scarce positions (VBD, Subvertadown)."""
    roster = [p for p in deep_roster() if p["player_name"] not in ("TE1", "TE2")]
    roster.append(player(17, "QB3", "QB", "BE", tier="starter", overall=140.0, pos_rank=22))
    roster.append(player(18, "RB5", "RB", "BE", tier="depth", overall=200.0, pos_rank=50))
    hole = {"week": 10, "position": "TE", "have": 0, "need": 1, "options": [fa(92, "Kincaid", "TE", 120.0, 10)]}
    plan = run(roster, [], {1, 3, 4, 7, 8, 9, 15, 16}, holes=[hole])
    assert [m["drop"]["position"] for m in plan["moves"] if m.get("drop")] == ["WR"]


# ---------- what the engine recommends on the real roster ----------

def test_real_week16_plan_has_no_wr_for_rb_swap_and_stays_consistent():
    """The full week-16 plan on the real roster: whatever it recommends, it never trades RB depth
    for a WR, and every upgrade carries the explanation data the report needs."""
    plan = plan_moves(REAL_W16, REAL_FAS, [], SLOTS, SLOT_COUNTS, REAL_PROTECTED, {}, PLAYOFF, CFG)
    for m in plan["moves"]:
        if m["kind"] == "upgrade":
            assert "same_position" in m and "depth_effect" in m
        if m.get("drop") and m["drop"]["position"] == "RB":
            assert m["add"]["position"] == "RB"
