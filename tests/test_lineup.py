import polars as pl
import pytest

from analytics.lineup import flip_probability, optimal_lineup, starting_slots, win_probability

SLOTS = pl.DataFrame({"slot_id": [0, 2, 4, 6, 16, 17, 20, 21, 23],
                      "slot": ["QB", "RB", "WR", "TE", "D/ST", "K", "BE", "IR", "RB/WR/TE"],
                      "count": [1, 2, 2, 1, 1, 1, 7, 1, 1]})
FLEX = ["RB/WR/TE"]


def player(pid, pos, proj, slot="BE", injury="ACTIVE", bye=False, locked=False):
    return {"player_id": pid, "position": pos, "projected_points": proj, "lineup_slot": slot,
            "injury_status": injury, "on_bye": bye, "locked": locked,
            "eligible_slots": [pos] + (FLEX if pos in ("RB", "WR", "TE") else []) + ["BE"]}


def test_starting_slots_put_flex_last_and_keep_dst_with_positions():
    slots = starting_slots(SLOTS)
    assert slots[-1] == "RB/WR/TE"
    assert slots.count("RB") == 2 and "D/ST" in slots[:-1] and "BE" not in slots


def test_optimal_lineup_fills_flex_with_best_remaining():
    players = [player(1, "RB", 20), player(2, "RB", 15), player(3, "RB", 12),
               player(4, "WR", 18), player(5, "WR", 10), player(6, "WR", 11), player(7, "TE", 8)]
    best = optimal_lineup(players, ["RB", "RB", "WR", "WR", "TE", "RB/WR/TE"])
    assert best[3] == "RB/WR/TE"           # 12-point RB beats the 10-point WR for flex
    assert 5 not in best


def test_optimal_lineup_skips_out_and_bye_players():
    players = [player(1, "RB", 25, injury="OUT"), player(2, "RB", 10), player(3, "RB", 9, bye=True),
               player(4, "RB", 5)]
    best = optimal_lineup(players, ["RB", "RB"])
    assert set(best) == {2, 4}


def test_optimal_lineup_keeps_locked_starter_in_place():
    players = [player(1, "WR", 3, slot="WR", locked=True), player(2, "WR", 20), player(3, "WR", 15)]
    best = optimal_lineup(players, ["WR", "WR"])
    assert best[1] == "WR" and 2 in best and 3 not in best


def test_flip_probability_shrinks_with_gap():
    assert flip_probability(0, 7, 7) == pytest.approx(0.5)
    assert flip_probability(3, 7, 7) > flip_probability(10, 7, 7) > 0
    assert flip_probability(-3, 7, 7) == flip_probability(3, 7, 7)


def test_volatility_helps_the_underdog():
    # Same mean, more variance: better for a team projected to lose, worse for a favorite.
    assert win_probability(100, 900, 110, 400) > win_probability(100, 400, 110, 400)
    assert win_probability(110, 900, 100, 400) < win_probability(110, 400, 100, 400)
