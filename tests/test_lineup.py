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


# ---------- reasons (2026-12-20): verdict first, then the numbers ----------

def _named(pid, name, pos, proj, slot="BE", **kw):
    return {**player(pid, pos, proj, slot), "player_name": name, "is_starter": slot not in ("BE", "IR"),
            "availability": "active", "availability_reason": "", "projection_missing": False,
            "game_time": None, "week": 16, **kw}


def test_clear_edge_reason_leads_with_verdict_and_numbers():
    from datetime import datetime
    from analytics.lineup import _decision
    d = _decision("WR", _named(1, "X", "WR", 15.0, "WR"), _named(2, "Y", "WR", 7.0), {"WR": 7.4}, 0.30,
                  0.6, 0.58, datetime(2026, 12, 18))
    assert d["reasons"][0].startswith("Start X over Y: projected 8.0 more points; Y beats him only ")


def test_uncertain_starter_says_what_to_do_if_ruled_out():
    from datetime import datetime
    from analytics.lineup import _decision
    gibbs = _named(1, "Gibbs", "RB", 18.0, "RB", availability="uncertain", availability_reason="ESPN tag questionable")
    d = _decision("RB", gibbs, _named(2, "Hill", "RB", 6.0), {"RB": 7.0}, 0.30, 0.6, 0.5, datetime(2026, 12, 18))
    assert "If Gibbs is ruled out, start Hill: Hill plays at the same time or later" in d["reasons"][1]


def test_benched_starter_on_bye_or_out_gets_an_explicit_reason():
    from analytics.lineup import lineup_changes
    players = [_named(1, "Byeguy", "RB", 12.0, "RB", on_bye=True), _named(2, "Hurt", "RB", 0.0, "RB",
               injury_status="OUT", availability="out", availability_reason="ESPN: out"),
               _named(3, "Sub1", "RB", 8.0), _named(4, "Sub2", "RB", 7.0)]
    ch = lineup_changes(players, {3: "RB", 4: "RB"}, {"RB": 7.0})
    why = {b["name"]: b["why"] for b in ch["bench"]}
    assert why["Byeguy"] == "Start Sub1 over Byeguy: Byeguy is on bye in week 16"
    assert why["Hurt"] == "Start Sub2 over Hurt: Hurt is out for week 16 (ESPN: out)"
    assert {s["replaces"] for s in ch["start"]} == {"Byeguy", "Hurt"}
