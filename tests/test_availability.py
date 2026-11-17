"""News rules and availability, using real Rotowire headlines from the 2026 season."""

from datetime import datetime, timezone

import polars as pl
import pytest

from analytics.availability import assess, classify, is_injury_headline, news_signals


@pytest.mark.parametrize("headline, level", [
    ("Head coach Mike LaFleur said Monday that Love (ankle) will take part in Wednesday's practice, Theo Mackie reports.", "trending_up"),
    ("Head coach Mike LaFleur said Friday that Love (ankle) won't play Sunday against the Broncos.", "ruled_out"),
    ("Love (ankle) remained sidelined at Thursday's practice.", "trending_down"),
    ("Love (ankle) worked on the side with trainers during the open portion of Thursday's practice.", "trending_down"),
    ("Judkins (ankle) doesn't have an injury designation and said he's \"good to go\" for Sunday's game.", "expected_to_play"),
    ("Judkins (ankle) was a limited participant in Wednesday's practice.", "trending_down"),
    ("Love (back) was a full practice participant Thursday.", "trending_up"),
    ("Evans (Achilles) is out for Sunday's game against the Falcons.", "ruled_out"),
    ("Evans (Achilles) has been ruled out for the remainder of Monday night's game.", "trending_down"),
    ("Evans (Achilles) is expected to return after San Francisco's Week 8 bye.", "expected_to_play"),
    ("Gibbs carried the ball 29 times for 116 yards in Sunday's 20-17 win over Green Bay.", None),
])
def test_classify(headline, level):
    assert classify(headline) == level


def test_only_this_players_injury_news_counts():
    allgeier = "Allgeier and Bam Knight will be the top backs due to the absence of Jeremiyah Love (ankle)."
    assert not is_injury_headline(allgeier, "Tyler Allgeier")
    assert is_injury_headline("Love (ankle) will not practice Wednesday.", "Jeremiyah Love")
    assert is_injury_headline("Strong (knee) is out for Sunday.", "Pierre Strong Jr.")  # suffix skipped


def test_newest_injury_headline_wins_within_window():
    news = pl.DataFrame({
        "player_id": [1, 1, 1], "player_name": ["Jeremiyah Love"] * 3, "source": ["Rotowire"] * 3,
        "published": ["2026-10-26T21:39:14Z", "2026-10-23T17:41:21Z", "2026-10-10T12:00:00Z"],
        "headline": ["Love (ankle) will take part in Wednesday's practice.",
                     "Love (ankle) won't play Sunday against the Broncos.",
                     "Love (ankle) was a full participant."],
    })
    sig = news_signals(news, datetime(2026, 10, 27, 12), window_days=6)
    assert sig[1]["news_signal"] == "trending_up"


def test_news_before_last_game_is_ignored():
    # Judkins: "good to go" was about last Sunday's game, so it says nothing about this week.
    news = pl.DataFrame({
        "player_id": [2], "player_name": ["Quinshon Judkins"], "source": ["Rotowire"],
        "published": ["2026-10-24T15:00:00Z"],
        "headline": ["Judkins (ankle) doesn't have an injury designation and said he's \"good to go\" for Sunday."],
    })
    last_game_end = datetime(2026, 10, 25, 17, 0, tzinfo=timezone.utc)
    assert news_signals(news, datetime(2026, 10, 27, 12), 6, {2: last_game_end}) == {}
    assert news_signals(news, datetime(2026, 10, 27, 12), 6)[2]["news_signal"] == "expected_to_play"


@pytest.mark.parametrize("tag, proj, signal, expected", [
    ("OUT", 11.98, "trending_up", "uncertain"),     # Jeremiyah Love, week 8 Tuesday
    ("OUT", 0.0, None, "out"),                      # Love weeks 6-7: ESPN zeroed him
    ("OUT", 0.0, "trending_up", "uncertain"),
    ("QUESTIONABLE", 12.0, None, "uncertain"),
    ("ACTIVE", 14.0, "ruled_out", "out"),
    ("ACTIVE", 14.0, None, "active"),
    ("ACTIVE", 0.0, None, "active"),                # deep backup ESPN hasn't projected
    ("INJURY_RESERVE", 8.0, "trending_up", "out"),
])
def test_assess(tag, proj, signal, expected):
    assert assess(tag, proj, signal)[0] == expected


# ---------- questionable starters whose backup locks first ----------

from analytics.availability import can_wait, play_probability  # noqa: E402
from analytics.lineup import _decision, win_probability  # noqa: E402


def test_play_probability_uses_final_report_rates():
    assert play_probability({"availability": "uncertain", "injury_status": "QUESTIONABLE"}) == 0.71
    assert play_probability({"availability": "uncertain", "injury_status": "DOUBTFUL"}) == 0.07
    assert play_probability({"availability": "uncertain", "injury_status": "QUESTIONABLE",
                             "news_signal": "expected_to_play"}) == 1.0
    assert play_probability({"availability": "uncertain", "injury_status": "ACTIVE",
                             "news_signal": "trending_down"}) == 0.71
    assert play_probability({"availability": "active", "injury_status": "ACTIVE"}) == 1.0
    assert play_probability({"availability": "out", "injury_status": "OUT"}) == 0.0


def test_can_wait_only_if_backup_is_open_after_inactives():
    night, early, late = datetime(2026, 11, 22, 20, 20), datetime(2026, 11, 22, 13), datetime(2026, 11, 22, 16, 25)
    assert not can_wait(night, early)                 # Evans 8:20 PM, Tyson 1 PM: Tyson locks first
    assert can_wait(early, late)                      # Burden 1 PM, Meyers 4:25 PM: inactives at 11:30 AM
    assert not can_wait(late, datetime(2026, 11, 22, 14, 30))  # backup kicks off before inactives (2:55 PM)
    assert can_wait(None, early)


def starter_card(name, proj, **kw):
    return {"player_id": hash(name), "player_name": name, "position": "WR", "projected_points": proj,
            "on_bye": False, "lineup_slot": "WR", "projection_missing": False, "injury_status": "ACTIVE", "availability": "active",
            "availability_reason": "", "game_time": None, **kw}


def commit_for(p_play, base, out):
    return {"play_prob": p_play, "keep_win": p_play * base + (1 - p_play) * out, "starter_kickoff": "Sun 8:20 PM",
            "backup_kickoff": "Sun 1:00 PM", "tag": "questionable"}


def test_questionable_night_starter_loses_to_steady_early_backup():
    evans = starter_card("Evans", 12.1, injury_status="QUESTIONABLE", availability="uncertain",
                         availability_reason="ESPN tag questionable")
    tyson = starter_card("Tyson", 11.7)
    base, out, swap = 0.77, 0.62, 0.765  # out = win chance with nobody in the slot
    d = _decision("RB/WR/TE", evans, tyson, {"WR": 7.4}, 0.30, base, swap, datetime(2026, 11, 17), commit_for(0.71, base, out))
    assert d["lean"] == "Tyson" and d["commit"]["swap_win"] == 0.765
    assert "can't wait" in d["reasons"][0]


def test_questionable_star_still_starts_over_a_weak_backup():
    star = starter_card("Star", 22.0, injury_status="QUESTIONABLE", availability="uncertain",
                        availability_reason="ESPN tag questionable")
    scrub = starter_card("Scrub", 6.0)
    base, out = 0.70, 0.45
    swap = win_probability(100 - 22 + 6, 400, 95, 400)
    d = _decision("WR", star, scrub, {"WR": 7.4}, 0.30, base, swap, datetime(2026, 11, 17), commit_for(0.71, base, out))
    assert d["lean"] == "Star" and any("news before" in r for r in d["reasons"])
