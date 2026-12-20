"""Regression tests for three wrong reason texts the refuter confirmed on 2026-12-20.

F2: a position switch was called "OK" even when the dropped position stays short.
F3: a hole fill said the new position "isn't overloaded (0.0 for 1 wanted)".
F4: lineup changes paired the wrong players, printing negative gaps and a false "no healthy starter".
Plan: docs/2026-12-20-logic-checks-and-reasons.md.
"""

import random
from collections import Counter

from analytics.lineup import available, lineup_changes, optimal_lineup
from analytics.reasons import move_why, move_why_list, position_change_text
from tests.test_roster_plan import PLAYOFF, fa, player, run


# ---------- F2 / F3: hole fill that drops an injured-reserve RB while RB is short ----------

def _hole_plan(qb_on_roster: bool):
    first = (player(1, "QBgone", "QB", "BE", tier="droppable", overall=300, pos_rank=40, tag="NORMAL")
             if qb_on_roster else player(18, "WR9", "WR", "BE", tier="droppable", overall=300, pos_rank=70))
    ros = [first,
           player(2, "RB1", "RB", "RB", tier="core", overall=10, pos_rank=3),
           player(3, "RBhurt", "RB", "BE", "out", "droppable", 250, 60, tag="INJURY_RESERVE"),
           player(4, "WR1", "WR", "WR", tier="core", overall=20, pos_rank=5),
           player(5, "WR2", "WR", "WR", tier="core", overall=21, pos_rank=6),
           player(6, "WR3", "WR", "RB/WR/TE", tier="core", overall=22, pos_rank=7),
           player(7, "WR4", "WR", "BE", tier="starter", overall=40, pos_rank=20),
           player(8, "WR5", "WR", "BE", tier="starter", overall=41, pos_rank=21),
           player(9, "TE", "TE", "TE", tier="core", overall=30, pos_rank=2),
           player(10, "K", "K", "K", tier="core", overall=None, pos_rank=3),
           player(11, "DST", "D/ST", "D/ST", tier="core", overall=None, pos_rank=3, tag="NORMAL"),
           player(12, "TE2", "TE", "BE", tier="core", overall=33, pos_rank=3),
           player(13, "WR6", "WR", "BE", tier="starter", overall=42, pos_rank=22),
           player(14, "WR7", "WR", "BE", tier="starter", overall=43, pos_rank=23),
           player(15, "TE3", "TE", "BE", tier="core", overall=34, pos_rank=4),
           player(16, "WR8", "WR", "BE", tier="starter", overall=44, pos_rank=24),
           player(17, "IRguy", "WR", "IR", "out", "starter", 50, 30, tag="INJURY_RESERVE")]
    protected = {p["player_id"] for p in ros if p["tier"] in ("core", "starter")} | {2}
    hole = {"week": 16, "position": "QB", "have": 0, "need": 1,
            "options": [{**fa(101, "QBfa", "QB", 100, 10), "availability": "active"}]}
    plan = run(ros, [], protected, PLAYOFF, holes=[hole])
    move = next(m for m in plan["moves"] if m.get("drop"))
    assert move["drop"]["player_name"] == "RBhurt"
    rb = next(r for r in move["depth_effect"] if r["position"] == "RB")
    assert rb["status_after"] == "short"  # the scenario the old text got wrong
    return move


def test_f2_short_position_drop_is_not_called_ok():
    for qb_on_roster in (True, False):
        m = _hole_plan(qb_on_roster)
        why, change = move_why(m), position_change_text(m)
        assert "switching positions is OK" not in why
        assert "switching positions is OK" not in change
        expected = ("RB is still short (1.0 reliable for 3 wanted), but RBhurt can't play (injured reserve), "
                    "so dropping him doesn't cost you any depth")
        assert expected in why
        assert expected in change


def test_f3_hole_fill_says_it_fills_the_hole_not_overloaded():
    m = _hole_plan(qb_on_roster=False)  # QB: 0 reliable now, 1 after
    change = position_change_text(m)
    assert "overloaded" not in change
    assert "QB: 0.0 reliable for 1 wanted now, 1.0 after, so this fills the hole" in change
    assert all("overloaded" not in line for line in move_why_list(m))


def test_f3_hole_fill_with_a_qb_already_counted_still_names_the_hole():
    m = _hole_plan(qb_on_roster=True)
    change = position_change_text(m)
    assert "overloaded" not in change
    assert "fills your empty QB slot" in change


def test_position_switch_is_still_ok_when_the_dropped_position_keeps_enough():
    m = {"kind": "upgrade", "add": {"player_name": "A", "position": "WR"},
         "drop": {"player_name": "D", "position": "RB"},
         "depth_effect": [{"position": "RB", "reliable_before": 6.0, "reliable_after": 5.0, "need": 3,
                           "status_before": "surplus", "status_after": "surplus"},
                          {"position": "WR", "reliable_before": 4.0, "reliable_after": 5.0, "need": 3,
                           "status_before": "ok", "status_after": "surplus"}]}
    assert position_change_text(m) == ("Why switching positions is OK: RB keeps 5.0 reliable for 3 wanted, "
                                       "and WR isn't overloaded (4.0 for 3 wanted).")


def test_position_switch_that_costs_a_short_position_says_so():
    m = {"kind": "balance", "add": {"player_name": "A", "position": "WR"},
         "drop": {"player_name": "D", "position": "RB", "availability": "active"},
         "depth_effect": [{"position": "RB", "reliable_before": 3.0, "reliable_after": 2.0, "need": 3,
                           "status_before": "thin", "status_after": "short"},
                          {"position": "WR", "reliable_before": 4.0, "reliable_after": 5.0, "need": 3,
                           "status_before": "ok", "status_after": "surplus"}]}
    for text in (position_change_text(m), move_why({**m, "gap": None})):
        assert "is OK" not in text
        assert "RB drops to 2.0 reliable for 3 wanted (fewer than you want)" in text


# ---------- F4: lineup changes pair each starter with the player he really replaces ----------

RB_ELIG, WR_ELIG = ["RB", "RB/WR/TE", "BE"], ["WR", "RB/WR/TE", "BE"]


def _lp(pid, pos, slot, pts, out=False):
    p = player(pid, f"{pos}{pid}", pos, slot, "out" if out else "active")
    p.update(projected_points=pts, is_starter=slot not in ("BE", "IR"), on_bye=False, week=16, locked=False,
             eligible_slots=RB_ELIG if pos == "RB" else WR_ELIG, availability_reason="ESPN: out" if out else "")
    return p


def test_f4_flex_shuffle_pairs_the_real_replacement():
    # The refuter's case: WR6 (18) comes in, RB1 (6) goes out, and WR0/RB5 shift slots to make room.
    players = [_lp(0, "WR", "WR", 6), _lp(1, "RB", "RB", 6), _lp(2, "RB", "RB", 17), _lp(3, "WR", "WR", 8),
               _lp(4, "WR", "BE", 1), _lp(5, "RB", "RB/WR/TE", 7), _lp(6, "WR", "BE", 18)]
    best = optimal_lineup(players, ["RB", "RB", "WR", "WR", "RB/WR/TE"])
    ch = lineup_changes(players, best, {"RB": 5, "WR": 5})
    (start,) = ch["start"]
    assert start["replaces"] == "RB1"
    assert "no healthy starter" not in start["why"]
    assert start["why"].startswith("Start WR6 over RB1: projected 12.0 more points")
    assert "WR0 moves from WR to RB/WR/TE" in start["why"]
    assert ch["bench"][0]["replaced_by"] == "WR6"


def _random_case(rng):
    slots = ["RB", "RB", "WR", "WR", "RB/WR/TE"]
    n_rb, n_wr = rng.randint(2, 4), rng.randint(2, 5)
    pos = ["RB"] * n_rb + ["WR"] * n_wr
    rng.shuffle(pos)
    rbs = [i for i, x in enumerate(pos) if x == "RB"]
    wrs = [i for i, x in enumerate(pos) if x == "WR"]
    rng.shuffle(rbs)
    rng.shuffle(wrs)
    cur = {i: "RB" for i in rbs[:2]} | {i: "WR" for i in wrs[:2]}
    rest = rbs[2:] + wrs[2:]
    if rest and rng.random() < 0.85:
        cur[rng.choice(rest)] = "RB/WR/TE"
    for i in list(cur):  # sometimes ESPN leaves a slot empty
        if rng.random() < 0.05:
            del cur[i]
    players = [_lp(i, pos[i], cur.get(i, "BE"), rng.randint(1, 20), out=rng.random() < 0.15)
               for i in range(len(pos))]
    return players, slots


def test_f4_invariants_over_random_rosters():
    rng = random.Random(20261220)
    for _ in range(3000):
        players, slots = _random_case(rng)
        best = optimal_lineup(players, slots)
        ch = lineup_changes(players, best, {"RB": 5, "WR": 5})
        by_name = {p["player_name"]: p for p in players}
        # slots where ESPN had no available starter
        filled = Counter(p["lineup_slot"] for p in players if p["is_starter"] and available(p))
        empty = Counter(slots) - filled
        lines = [(s["why"], s["replaces"]) for s in ch["start"]] + [(b["why"], b["name"]) for b in ch["bench"]]
        for why, other in lines:
            if "projected -" in why:
                assert other and not available(by_name[other]), (why, players, best)
        for s in ch["start"]:
            if f"your {s['slot']} slot has no healthy starter" in s["why"]:
                assert empty[s["slot"]] > 0, (s, players, best)
        replaced = [s["replaces"] for s in ch["start"] if s["replaces"]]
        assert len(replaced) == len(set(replaced))
