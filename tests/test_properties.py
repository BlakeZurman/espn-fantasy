"""Property-based tests: thousands of random rosters, and the move list must never contradict itself.

Each example builds a random 16-player active roster for this league's slots (plus an optional IR
player), random injury states, expert tiers and ranks, a random free-agent pool, a random
protected set and random holes. Whatever the engine chooses must pass check_consistency and the
rules spelled out below.
"""

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from analytics.roster_plan import check_consistency, plan_moves
from tests.test_roster_plan import CFG, PLAYOFF, REGULAR, SLOT_COUNTS, SLOTS, player

POSITIONS = ["QB", "RB", "WR", "TE", "K", "D/ST"]
STARTING = ["QB", "RB", "RB", "WR", "WR", "TE", "D/ST", "K", "WR"]  # the flex filled by a WR
avail = st.sampled_from(["active", "active", "active", "uncertain", "out"])
tiers = st.sampled_from(["core", "starter", "depth", "droppable"])


@st.composite
def scenario(draw):
    roster, pid = [], 1
    for pos in STARTING:
        roster.append(player(pid, f"S{pid}", pos, pos if pos != "WR" or pid < 6 else "RB/WR/TE", draw(avail),
                             draw(tiers), draw(st.floats(1, 300)), draw(st.integers(1, 60))))
        pid += 1
    n_bench = draw(st.integers(4, 7))
    for _ in range(n_bench):
        roster.append(player(pid, f"B{pid}", draw(st.sampled_from(POSITIONS)), "BE", draw(avail), draw(tiers),
                             draw(st.floats(1, 300)), draw(st.integers(1, 60))))
        pid += 1
    if draw(st.booleans()):
        roster.append(player(pid, f"IR{pid}", "RB", "IR", "out", "depth", 100.0, 30, tag="INJURY_RESERVE"))
        pid += 1
    fas = [player(100 + i, f"FA{i}", draw(st.sampled_from(POSITIONS)), "FA", draw(avail), "depth",
                  draw(st.floats(1, 300)), draw(st.integers(1, 60))) for i in range(draw(st.integers(0, 12)))]
    active_ids = [p["player_id"] for p in roster if p["lineup_slot"] != "IR"]
    starters = set(range(1, len(STARTING) + 1))
    protected = starters | set(draw(st.lists(st.sampled_from(active_ids), max_size=3)))
    holes = []
    for _ in range(draw(st.integers(0, 2))):
        pos = draw(st.sampled_from(["RB", "WR", "TE", "D/ST", "K", "RB/WR/TE"]))
        opts = [f for f in fas if pos == "RB/WR/TE" and f["position"] in ("RB", "WR", "TE") or f["position"] == pos][:3]
        holes.append({"week": 16, "position": pos, "have": 0, "need": 1, "options": opts})
    phase = draw(st.sampled_from([REGULAR, PLAYOFF]))
    return roster, fas, protected, holes, phase


@settings(max_examples=1500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(scenario())
def test_moves_never_contradict_each_other(case):
    roster, fas, protected, holes, phase = case
    plan = plan_moves(roster, fas, holes, SLOTS, SLOT_COUNTS, protected, {}, phase, CFG)
    moves = plan["moves"]
    open_spots = 16 - sum(p["lineup_slot"] != "IR" for p in roster)
    assert check_consistency(moves, protected, plan["depth"], plan["depth_after"], open_spots) == []

    roster_ids = {p["player_id"] for p in roster}
    for m in moves:
        if m.get("drop"):
            assert m["drop"]["player_id"] in roster_ids          # only my own players are dropped
            assert m["drop"]["player_id"] not in protected        # never a starter or named backup
            assert m.get("add") is not None                       # every drop pays for an add
        if m.get("add") and m.get("room"):
            assert m["add"]["player_id"] not in roster_ids        # adds come from free agents
            assert m["add"].get("availability") != "out"          # and can play
        if m["kind"] == "balance":
            assert m["room"] is not None
    # A depth target that was met before the moves is still met after them.
    before = {d["position"] for d in plan["depth"] if d["status"] != "short"}
    after_short = {d["position"] for d in plan["depth_after"] if d["status"] == "short"}
    assert not before & after_short
