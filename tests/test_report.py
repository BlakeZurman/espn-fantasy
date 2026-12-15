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

