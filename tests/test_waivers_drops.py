import polars as pl

from analytics.drops import roster_changes, valuable_drops
from analytics.usage import usage_summary
from analytics.waivers import roster_holes

SLOTS = pl.DataFrame({"slot_id": [0, 2, 4, 6, 16, 17, 20, 23],
                      "slot": ["QB", "RB", "WR", "TE", "D/ST", "K", "BE", "RB/WR/TE"],
                      "count": [1, 2, 2, 1, 1, 1, 7, 1]})


def roster(rows):
    cols = ["team_id", "player_id", "player_name", "position", "nfl_team", "bye_week",
            "injury_status", "lineup_slot", "percent_owned"]
    return pl.DataFrame([dict(zip(cols, r)) for r in rows])


MINE = roster([
    (12, 1, "QB1", "QB", "AAA", 9, "ACTIVE", "QB", 90),
    (12, 2, "RB1", "RB", "AAA", 9, "ACTIVE", "RB", 90),
    (12, 3, "RB2", "RB", "BBB", 10, "OUT", "RB", 90),
    (12, 4, "RB3", "RB", "CCC", 11, "ACTIVE", "BE", 50),
    (12, 5, "WR1", "WR", "AAA", 9, "ACTIVE", "WR", 90),
    (12, 6, "WR2", "WR", "DDD", 12, "ACTIVE", "WR", 90),
    (12, 7, "TE1", "TE", "EEE", 8, "ACTIVE", "TE", 90),
    (12, 8, "DST", "D/ST", "FFF", 13, "ACTIVE", "D/ST", 60),
    (12, 9, "K1", "K", "GGG", 14, "ACTIVE", "K", 60),
])


def test_holes_flag_bye_week_and_treat_dst_as_a_position():
    holes = roster_holes(MINE, SLOTS, 12, current_week=8, weeks_ahead=2)
    assert {"week": 8, "position": "TE", "have": 0, "need": 1} in holes
    assert not any(h["position"] == "D/ST" for h in holes)


def test_holes_count_out_player_only_this_week():
    holes = roster_holes(MINE, SLOTS, 12, current_week=8, weeks_ahead=2)
    # Week 8: RB2 is out, so RB1 + RB3 start and nothing is left for flex.
    assert {"week": 8, "position": "RB/WR/TE", "have": 0, "need": 1} in holes
    # Week 9: RB2 is back, but RB1, QB1 and WR1 are on bye.
    assert {"week": 9, "position": "WR", "have": 1, "need": 2} in holes


def test_roster_changes_classify_drop_move_add():
    before = roster([(1, 10, "A", "RB", "X", 5, "ACTIVE", "BE", 40), (2, 11, "B", "WR", "X", 5, "ACTIVE", "BE", 20)])
    after = roster([(3, 11, "B", "WR", "X", 5, "ACTIVE", "BE", 20), (1, 12, "C", "TE", "X", 5, "ACTIVE", "BE", 5)])
    ch = {r["player_id"]: r["change"] for r in roster_changes(before, after).iter_rows(named=True)}
    assert ch == {10: "dropped", 11: "moved", 12: "added"}


def test_valuable_drops_use_xfp_or_ownership():
    before = roster([(1, 10, "A", "RB", "X", 5, "ACTIVE", "BE", 40), (1, 11, "B", "WR", "X", 5, "ACTIVE", "BE", 5),
                     (1, 13, "D", "WR", "X", 5, "ACTIVE", "BE", 5)])
    after = roster([(1, 99, "Z", "K", "X", 5, "ACTIVE", "BE", 1)])
    usage = pl.DataFrame({"espn_id": [11, 13], "xfp_recent": [9.0, 2.0], "snap_pct_recent": [0.7, 0.2],
                          "games_recent": [3, 3]})
    fa = pl.DataFrame({"player_id": [10], "projected_points_week": [8.0], "injury_status": ["ACTIVE"]})
    out = {r["player_id"]: r for r in valuable_drops(roster_changes(before, after), usage, fa, 8.0, 30).iter_rows(named=True)}
    assert out[10]["alert"] and out[10]["in_free_agent_pool"]   # 40% owned
    assert out[11]["alert"] and not out[11]["in_free_agent_pool"]  # xFP 9
    assert not out[13]["alert"]


def test_usage_summary_splits_recent_and_before():
    weekly = pl.DataFrame({
        "espn_id": [1] * 5, "week": [1, 2, 3, 4, 5], "team": ["AAA"] * 5,
        "snap_pct": [0.2, 0.2, 0.6, 0.7, 0.8], "target_share": [0.1] * 5, "targets": [2, 2, 6, 7, 8],
        "carries": [0] * 5, "xfp": [4.0, 4.0, 10.0, 11.0, 12.0], "fp": [3.0, 5.0, 6.0, 7.0, 8.0],
    })
    row = usage_summary(weekly, through_week=5, lookback=3).row(0, named=True)
    assert row["games_recent"] == 3
    assert row["snap_pct_recent"] == 0.7 and row["snap_pct_before"] == 0.2
    assert row["snap_pct_trend"] == 0.5
    assert row["xfp_minus_fp"] == 4.0
