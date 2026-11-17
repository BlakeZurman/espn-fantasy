"""Will a player play this week? ESPN's tag, ESPN's projection and recent news, combined.

ESPN's injury tag early in the week is usually the designation from the *last* game; teams
file new ones during the week and finalize them about two days before kickoff. ESPN zeroes a
player's projection once it expects him to sit (e.g. Jeremiyah Love: projected 0 in weeks 6-7
while out, 11.98 in week 8 with the tag still OUT and news that he'd practice). So:

    out        on IR/suspended, news says ruled out, or tag OUT/DOUBTFUL *and* projection 0
    uncertain  any injury tag with a real projection, or injury news either way
    active     otherwise
"""

import re
from datetime import datetime, timedelta, timezone

import polars as pl

from analytics.data import INJURY_RISK

ALWAYS_OUT = {"INJURY_RESERVE", "SUSPENSION"}

# Share of players who play when listed on the final injury report. Footballguys: 2025 season
# Questionable 70.7%, Doubtful 6.9%; 2017-2022 Questionable 71.5%. Used for any uncertain player
# with that tag, including mid-week, when the tag is often last game's (no better data).
PLAY_RATE = {"QUESTIONABLE": 0.71, "DOUBTFUL": 0.07}
INACTIVES_BEFORE_KICKOFF = timedelta(minutes=90)

# Ordered: the first level whose pattern matches a headline wins.
NEWS_LEVELS = [
    ("trending_down", r"for the remainder of|questionable to return|headed to the locker room|left .* game"),
    ("ruled_out", r"won't play|will not play|ruled out|is out for|will miss|won't suit up|placed .* injured reserve"
                  r"|on injured reserve|expected to miss|out indefinitely|inactive for"),
    ("expected_to_play", r"will play|expected to play|good to go|(no|doesn't have an|without an) injury designation"
                         r"|cleared to play|will be available|listed as active|is active|expected to return"),
    ("trending_down", r"limited|didn't practice|did not practice|not practice|wasn't present|remained sidelined"
                      r"|non-participant|on the side|isn't expected to practice|questionable|doubtful|game-time decision"),
    ("trending_up", r"full (practice )?participant|practiced (fully|in full)|will (take part|participate|practice)"
                    r"|returned to practice|back at practice|optimistic|expected to (do some running|practice)|on track"),
]
NEWS_TEXT = {
    "ruled_out": "ruled out", "expected_to_play": "expected to play",
    "trending_down": "trending down", "trending_up": "trending up",
}


def is_injury_headline(headline: str, player_name: str) -> bool:
    """Rotowire injury items read 'Love (ankle) ...'. Recaps and teammates' news don't."""
    last = re.escape(player_name.split()[-1] if player_name.split()[-1] not in ("Jr.", "Sr.", "II", "III")
                     else player_name.split()[-2])
    return bool(re.search(rf"\b{last}(?:'s)? \([^)]+\)", headline) or re.search(r"injur", headline, re.I))


def classify(headline: str) -> str | None:
    for level, pattern in NEWS_LEVELS:
        if re.search(pattern, headline, re.I):
            return level
    return None


def utc_text(dt: datetime) -> str:
    """Comparable with ESPN's '2026-10-26T21:39:14Z' timestamps (naive datetimes are local time)."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")


def news_signals(news: pl.DataFrame, now: datetime, window_days: int,
                 since_by_player: dict[int, datetime] | None = None) -> dict[int, dict]:
    """Newest classified injury headline per player since his last game (else within the window)."""
    if news is None or news.is_empty():
        return {}
    since = utc_text(now - timedelta(days=window_days))
    cutoffs = {pid: utc_text(t) for pid, t in (since_by_player or {}).items()}
    recent = news.filter((pl.col("source") == "Rotowire") & (pl.col("published") >= since)).sort("published", descending=True)
    out: dict[int, dict] = {}
    for r in recent.iter_rows(named=True):
        if r["player_id"] in out or r["published"] < cutoffs.get(r["player_id"], ""):
            continue
        if not is_injury_headline(r["headline"], r["player_name"] or ""):
            continue
        level = classify(r["headline"])
        if level:
            out[r["player_id"]] = {"news_signal": level, "news_headline": r["headline"], "news_published": r["published"]}
    return out


def assess(injury_status: str | None, projection: float | None, signal: str | None, in_ir_slot: bool = False) -> tuple[str, str]:
    """(availability, plain-English reason)."""
    tag = (injury_status or "ACTIVE").replace("_", " ").lower()
    if injury_status in ALWAYS_OUT or in_ir_slot:
        return "out", f"ESPN: {tag}" if injury_status in ALWAYS_OUT else "in your IR slot"
    if signal == "ruled_out":
        return "out", "news says he's ruled out"
    if injury_status in ("OUT", "DOUBTFUL") and not projection and signal not in ("trending_up", "expected_to_play"):
        return "out", f"ESPN tag {tag} and ESPN projects 0"
    if injury_status in INJURY_RISK or signal in ("trending_down", "trending_up", "expected_to_play"):
        parts = []
        if injury_status in INJURY_RISK:
            parts.append(f"ESPN tag {tag}" + (f" but ESPN still projects {projection:.1f}" if projection else ""))
        if signal:
            parts.append(f"news {NEWS_TEXT[signal]}")
        return "uncertain", "; ".join(parts)
    return "active", ""


def availability_table(data: dict, now: datetime, window_days: int, extra_news: pl.DataFrame | None = None) -> dict[int, dict]:
    """player_id -> {availability, reason, news_*} for every rostered player and free agent."""
    news = data.get("player-news")
    if extra_news is not None:
        news = extra_news if news is None else pl.concat([news, extra_news], how="diagonal_relaxed")
    # A player's previous game ended roughly a week before this week's kickoff (+4h for the game).
    since = {}
    for frame in (data["upcoming-lineups"], data["free-agents"]):
        for r in frame.select("player_id", "game_time_local").drop_nulls().iter_rows(named=True):
            since[r["player_id"]] = datetime.fromisoformat(r["game_time_local"]) - timedelta(days=7) + timedelta(hours=4)
    signals = news_signals(news, now, window_days, since)

    up = data["upcoming-lineups"].select("player_id", "injury_status", "projected_points",
                                         (pl.col("lineup_slot") == "IR").alias("in_ir"))
    fa = data["free-agents"].unique("player_id").select("player_id", "injury_status",
                                                        pl.col("projected_points_week").alias("projected_points"),
                                                        pl.lit(False).alias("in_ir"))
    out = {}
    for r in pl.concat([up, fa]).unique("player_id", keep="first").iter_rows(named=True):
        sig = signals.get(r["player_id"], {})
        status, reason = assess(r["injury_status"], r["projected_points"], sig.get("news_signal"), r["in_ir"])
        out[r["player_id"]] = {"availability": status, "availability_reason": reason, **sig}
    return out


def final_report_due(game_time: datetime | None) -> datetime | None:
    """NFL teams publish final injury designations about two days before kickoff (Friday for Sunday)."""
    return None if game_time is None else (game_time - timedelta(days=2)).replace(hour=16, minute=0)


def play_probability(p: dict) -> float:
    """Chance an uncertain player plays: the final-injury-report rate for his tag.

    News saying he'll play overrides the tag (a judgment call: no published rate). An uncertain
    player with no tag (news only) counts as a questionable one if the news is trending down.
    """
    if p.get("availability") == "out":
        return 0.0
    if p.get("availability") != "uncertain" or p.get("news_signal") == "expected_to_play":
        return 1.0
    rate = PLAY_RATE.get(p.get("injury_status"))
    if rate is None:
        rate = PLAY_RATE["QUESTIONABLE"] if p.get("news_signal") == "trending_down" else 1.0
    return rate


def can_wait(starter_kickoff: datetime | None, backup_kickoff: datetime | None) -> bool:
    """True if the backup's game is still open when the starter's inactives come out (~90 min
    before his kickoff), so "start the backup if he's out" can actually be done."""
    if starter_kickoff is None or backup_kickoff is None:
        return True
    return backup_kickoff > starter_kickoff - INACTIVES_BEFORE_KICKOFF
