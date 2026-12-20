"""Render every report type from the latest real analysis (no network; skipped without data)."""

from datetime import datetime

import pytest

from analytics.data import run_dates
from analyze import analyze
from extract import ROOT, load_config
from report import drops_html, lineup_html, waivers_html

CFG = load_config()
OUT = ROOT / CFG["extract"]["output_dir"]
DATES = run_dates(OUT, "upcoming-lineups") if OUT.exists() else []


@pytest.fixture(scope="module")
def result():
    if not DATES:
        pytest.skip("no extract in output/")
    return analyze(OUT, DATES[-1], CFG, datetime(2026, 1, 1))


def test_lineup_report_has_actions_and_lineup(result):
    html = lineup_html(result)
    heading = "Starting lineup" if result["lineup"]["win_probability"] is not None else "Your lineup (no game this week)"
    assert "<script" not in html and "Do this" in html and heading in html
    for d in result["lineup"]["decisions"]:
        assert d["starter"]["name"].replace("'", "&#x27;") in html


def test_starting_lineup_follows_espn_order(result):
    import re
    html = lineup_html(result)
    table = re.split(r"Starting lineup|Your lineup \(no game this week\)", html, maxsplit=1)[1].split("Data pulled", 1)[0]
    rows = re.findall(r"<tr>(.*?)</tr>", table)[1:]  # skip the header row
    first_cells = [re.sub(r"<[^>]+>|&nbsp;", "", re.search(r"<td[^>]*>(.*?)</td>", row).group(1)).strip()
                   for row in rows]
    slots = [s for s in first_cells if s in ("QB", "RB", "WR", "TE", "FLEX", "D/ST", "K")]
    expected = ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "D/ST", "K"]
    assert slots == [s for s in expected if s in slots]


def test_slot_status_colors():
    from report import slot_status
    base = {"slot": "RB", "flags": [], "needs_attention": False, "alternative": None,
            "starter": {"name": "A", "availability": "active", "on_bye": False}}
    assert slot_status(base, set())[0] == "good"
    assert slot_status({**base, "starter": {**base["starter"], "availability": "uncertain"}}, set())[0] == "watch"
    assert slot_status({**base, "needs_attention": True}, set())[0] == "watch"
    assert slot_status({**base, "starter": {**base["starter"], "on_bye": True}}, set())[0] == "act"
    assert slot_status(base, {"A"}) == ("act", "Move into your lineup")


def test_nfl_teams_show_nicknames():
    from report import matchup_text, team
    assert team("PHI") == "Eagles" and team("WSH") == "Commanders" and team(None) == ""
    assert matchup_text({"opponent": "SF", "opponent_rank": 3, "matchup": "tough"}).startswith("vs 49ers")


def test_overall_rank_label():
    from report import overall
    assert overall({"ros_overall_ecr": 90.67}) == "#91"
    assert overall({"ros_overall_ecr": 999.0}) == "-" and overall({}) == "-"
    assert overall({"position": "D/ST", "ros_overall_ecr": 164.0}) == "-"


def test_waivers_report_shows_upgrades_and_roster(result):
    html = waivers_html(result, {})
    assert "Upgrades" in html and "Your roster" in html
    for u in result["value"]["upgrades"]:
        assert u["add"]["player_name"].replace("'", "&#x27;") in html
    if not result["value"]["upgrades"]:
        assert "No free agent beats a player you can safely drop" in html
    assert "Roster balance" in html


def test_drops_report_handles_missing_snapshot(result):
    result = {**result, "drops": {"compared_to": None, "changes": [], "dropped": []}}
    assert "No earlier roster snapshot" in drops_html(result)


def test_drops_report_shows_alerts(result):
    dropped = [{"player_name": "Test Player", "position": "WR", "nfl_team": "AAA", "from_team_id": result["team_id"],
                "in_free_agent_pool": True, "xfp_recent": 11.0, "snap_pct_recent": 0.8, "owned_before": 45.0,
                "alert": True}]
    html = drops_html({**result, "drops": {"compared_to": "2026-01-01", "changes": dropped, "dropped": dropped}})
    assert "Test Player" in html and "1 worth a look" in html


def test_bye_week_page_says_so_and_skips_lineup_actions(result):
    if not result["phase"]["bye"]:
        pytest.skip("latest extract is not a playoff-bye week")
    html = lineup_html(result)
    assert "Playoff bye this week" in html and "chance to win" not in html and "team None" not in html
    assert "Worth a closer look" not in html  # week-15 close calls don't matter on a bye



# ---------- reasons (2026-12-20): every lineup change and add/drop explains itself ----------
# Built from hand-made fixtures, so these run without an extract in output/.

def _card(p):
    """The fields the report reads from a decision card (see analytics.lineup._card)."""
    return {"player_id": p["player_id"], "name": p["player_name"], "position": p["position"], "nfl_team": "XXX",
            "projected": p["projected_points"], "availability": p.get("availability"),
            "availability_reason": p.get("availability_reason"), "on_bye": p["on_bye"], "locked": False,
            "injury_status": p["injury_status"],
            "opponent": "SF", "opponent_rank": 12, "matchup": "neutral", "espn_typical_miss": 7.0}


def _lp(pid, name, pos, proj, slot="BE", avail="active", reason="", tag="ACTIVE"):
    return {"player_id": pid, "player_name": name, "position": pos, "projected_points": proj, "lineup_slot": slot,
            "is_starter": slot not in ("BE", "IR"), "on_bye": False, "injury_status": tag, "availability": avail,
            "availability_reason": reason, "eligible_slots": [pos, "RB/WR/TE", "BE"], "week": 16,
            "projection_missing": False, "game_time": None, "locked": False}


def sample_result(bye: bool = False):
    """A week-16 result: Judkins (ESPN's RB slot) is out, Gibbs is questionable, Meyers beats Evans,
    a close call at WR, and two upgrades (one WR-for-WR, one RB-for-WR from a surplus of RBs)."""
    from datetime import datetime as dt

    from analytics import lineup
    from tests.test_logic_checks import DEEP_STARTERS, RB_DEEP
    from tests.test_roster_plan import fa, run

    players = [
        _lp(1, "Jahmyr Gibbs", "RB", 18.0, "RB", "uncertain", "ESPN tag questionable but ESPN still projects 18.0",
            "QUESTIONABLE"),
        _lp(2, "Quinshon Judkins", "RB", 0.0, "RB", "out", "ESPN: out", "OUT"),
        _lp(3, "Samaje Perine", "RB", 9.5), _lp(4, "Justice Hill", "RB", 6.0),
        _lp(5, "Nico Collins", "WR", 14.0, "RB/WR/TE"), _lp(6, "Luther Burden III", "WR", 12.0, "WR"),
        _lp(7, "Mike Evans", "WR", 9.0, "WR"), _lp(8, "Jakobi Meyers", "WR", 16.0), _lp(9, "Jordyn Tyson", "WR", 11.6),
    ]
    if bye:  # what team_players(next_week=16) does: tags and projections are this week's, listed right now
        for p in players:
            p["listed_now"] = True
    by_id = {p["player_id"]: p for p in players}
    best = {1: "RB", 3: "RB", 8: "WR", 6: "WR", 5: "RB/WR/TE"}
    err_sd = {"RB": 7.0, "WR": 7.4}
    changes = lineup.lineup_changes(players, best, err_sd)
    now = dt(2026, 12, 18)
    pairs = [("RB", 1, 4, 0.62, None), ("RB", 3, None, 0.62, None), ("WR", 8, None, 0.62, None),
             ("WR", 6, 9, 0.62, 0.615), ("RB/WR/TE", 5, None, 0.62, None)]
    decisions = []
    for slot, s, a, base, swap in pairs:
        if bye:  # no opponent: decisions compare projected points, never win chances
            base, swap = None, None
        d = lineup._decision(slot, by_id[s], by_id.get(a), err_sd, 0.30, base, swap, now)
        d["starter"].update(_card(by_id[s]))
        if d["alternative"]:
            d["alternative"].update(_card(by_id[a]))
        decisions.append(d)

    cross = run(RB_DEEP, [fa(50, "Hot WR", "WR", 60.0, 30)], DEEP_STARTERS)
    from tests.test_logic_checks import deep_roster
    same = run(deep_roster(), [fa(51, "Better RB", "RB", 60.0, 22)], DEEP_STARTERS)
    upgrades = [m for m in same["moves"] + cross["moves"] if m["kind"] == "upgrade"]
    for m in upgrades:
        m["add"]["percent_owned"] = 12.0
    if bye:
        return {
            "run_date": "2026-12-18", "generated_at": "2026-12-18T09:00", "week": 15, "team_id": 1,
            "league": {"league_name": "Sample League"}, "teams": {"1": "My Team"},
            "phase": {"playoffs": True, "bye": True, "no_game": False, "target_week": 16, "final_week": 17},
            "lineup": {"team_id": 1, "opponent_id": None, "my_projected": 110.0, "opponent_projected": None,
                       "win_probability": None, "changes": changes, "decisions": decisions},
            "value": {"moves": [], "upgrades": [], "depth": same["depth"], "audit": [], "watch": [],
                      "spares": [], "ros_scraped": "2026-12-18", "top_free_agents": {}},
            "waivers": {"holes": [], "by_position": {}, "hidden": []},
            "research": {},
        }
    return {
        "run_date": "2026-12-18", "generated_at": "2026-12-18T09:00", "week": 16, "team_id": 1,
        "league": {"league_name": "Sample League"}, "teams": {"1": "My Team", "2": "Their Team"},
        "phase": {"playoffs": True, "bye": False, "no_game": False, "target_week": 16, "final_week": 17},
        "lineup": {"team_id": 1, "opponent_id": 2, "my_projected": 110.0, "opponent_projected": 101.0,
                   "win_probability": 0.62, "changes": changes, "decisions": decisions},
        "value": {"moves": upgrades, "upgrades": upgrades, "depth": same["depth"], "audit": [], "watch": [],
                  "spares": [], "ros_scraped": "2026-12-18", "top_free_agents": {}},
        "waivers": {"holes": [], "by_position": {}, "hidden": []},
        "research": {},
    }


def test_benched_espn_starter_who_is_out_gets_an_out_reason():
    r = sample_result()
    bench = {b["name"]: b for b in r["lineup"]["changes"]["bench"]}
    assert bench["Quinshon Judkins"]["why"] == ("Start Samaje Perine over Quinshon Judkins: "
                                                "Quinshon Judkins is out for week 16 (ESPN: out)")
    assert bench["Mike Evans"]["why"].startswith("Start Jakobi Meyers over Mike Evans: projected 7.0 more points; "
                                                 "Mike Evans beats him only ")
    html = lineup_html(r)
    assert "Start <b>Samaje Perine</b> over <b>Quinshon Judkins</b> at RB: Quinshon Judkins is out for week 16" in html
    assert "Move into your lineup in place of Quinshon Judkins" in html
    assert "if Jahmyr Gibbs is ruled out, start Justice Hill" in html  # lineup table note for the uncertain starter


def test_close_call_lineup_reason_leads_with_verdict_and_gap():
    r = sample_result()
    wr = next(d for d in r["lineup"]["decisions"] if d["starter"]["name"] == "Luther Burden III")
    assert wr["reasons"][0].startswith("Start Luther Burden III over Jordyn Tyson: projected 0.4 more points")


def test_upgrade_card_and_do_this_line_give_depth_reasons():
    r = sample_result()
    same, cross = r["value"]["upgrades"]
    card = waivers_html(r, {})
    # Same position: why add (ranks + role), why drop, depth before/after, and "same position".
    assert "Why add Better RB: experts rank him RB22, #60 overall for the rest of the season" in card
    assert "Why drop RB4: he&#x27;s RB38, #130 overall, the lowest-ranked RB you can spare" in card
    assert "RB: 4.0 reliable for 3 wanted now, 4.0 after" in card
    assert "Same position, so your RB depth count doesn&#x27;t change." in card
    assert "Reliable&quot; counts players likely to play" in card
    todo = lineup_html(r)
    assert "Why: experts rank Better RB 70 spots higher overall than RB4" in todo and "it&#x27;s a straight RB swap" in todo


def test_cross_position_swap_explains_the_position_change():
    r = sample_result()
    cross = r["value"]["upgrades"][1]
    assert cross["add"]["position"] == "WR" and cross["drop"]["position"] == "RB"
    card = waivers_html(r, {})
    assert "RB: 6.0 reliable for 3 wanted now, 5.0 after (still plenty)" in card
    assert "WR: 4.0 reliable for 3 wanted now, 5.0 after" in card
    assert ("Why switching positions is OK: RB keeps 5.0 reliable for 3 wanted, and WR isn&#x27;t overloaded "
            "(4.0 for 3 wanted).") in card
    todo = lineup_html(r)
    assert "RB still has 5.0 reliable players for 3 wanted after the drop (still plenty), so switching positions is OK" in todo


def test_reason_text_escapes_player_names():
    r = sample_result()
    r["value"]["upgrades"][0]["add"]["player_name"] = "<b>Evil</b>"
    assert "<b>Evil</b>" not in waivers_html(r, {}) and "&lt;b&gt;Evil&lt;/b&gt;" in waivers_html(r, {})


# ---------- playoff bye (2026-12-20): next game's lineup reasons still show ----------

def bye_result():
    """sample_result() as a week-15 playoff bye: no opponent, every choice aims at week 16."""
    return sample_result(bye=True)


def test_bye_week_do_this_lists_next_games_lineup_changes():
    html = lineup_html(bye_result())
    assert "Playoff bye this week" in html
    assert ("For week 16: Start <b>Samaje Perine</b> over <b>Quinshon Judkins</b> at RB: Quinshon Judkins is "
            "listed out right now (ESPN: out); check his status before week 16") in html
    assert "out for week 16" not in html  # week-16 tags aren't out yet: never claim them
    assert ("For week 16: Watch <b>Jahmyr Gibbs</b>: listed questionable right now (ESPN tag questionable but "
            "ESPN still projects 18.0); check his status before week 16. If he's ruled out, start Justice Hill.") in html
    assert html.count("Week 16 projections and injury tags aren't out yet") == 1


def test_bye_week_table_gives_reasons_and_backup_plan():
    html = lineup_html(bye_result())
    assert ("Move into your lineup in place of Quinshon Judkins: Quinshon Judkins is listed out right now "
            "(ESPN: out); check his status before week 16") in html
    assert "Listed questionable right now: if Jahmyr Gibbs is ruled out, start Justice Hill" in html


def test_normal_week_wording_is_unchanged():
    html = lineup_html(sample_result())
    assert "listed" not in html and "aren't out yet" not in html
    assert "Move into your lineup in place of Quinshon Judkins: Quinshon Judkins is out for week 16 (ESPN: out)" in html


def test_table_note_never_repeats_the_start_lead_for_a_shuffle():
    r = sample_result()
    meyers = next(x for x in r["lineup"]["changes"]["start"] if x["name"] == "Jakobi Meyers")
    meyers["why"] = ("Start Jakobi Meyers in place of Mike Evans as part of a lineup shuffle; "
                     "your lineup's projected total goes up")
    html = lineup_html(r)
    assert ("Move into your lineup in place of Mike Evans: part of a lineup shuffle; your lineup&#x27;s "
            "projected total goes up") in html
    assert "Mike Evans: Start Jakobi Meyers" not in html and "Mike Evans: Start" not in html


def test_bye_week_shows_no_win_chances_or_close_call_cards():
    html = lineup_html(bye_result()).lower()
    assert "chance to win" not in html and "win chance" not in html
    assert "worth a closer look" not in html and "close, but keep" not in html


def test_bye_week_review_ignores_this_weeks_game_locks():
    """On a bye, this week's kickoffs don't lock anyone for next week's game, and reasons name next week."""
    from datetime import datetime as dt

    import polars as pl

    from analytics.lineup import team_players
    rows = pl.DataFrame([{"team_id": 1, "player_id": 7, "player_name": "Mike Evans", "week": 15, "lineup_slot": "BE",
                          "game_time_local": "2026-12-19T16:30:00", "actual_points_so_far": 12.0}])
    data = {"upcoming-lineups": rows, "rosters": pl.DataFrame([{"player_id": 7, "eligible_slots": "WR|BE"}])}
    now = dt(2026, 12, 20, 13, 0)
    assert team_players(data, 1, now)[0]["locked"]
    p = team_players(data, 1, now, next_week=16)[0]
    assert not p["locked"] and p["game_time"] is None and p["week"] == 16 and p["listed_now"]
