"""Start/sit triage: ESPN-optimal lineup, close calls, and the evidence for each.

What the 2026 data showed (see analytics.accuracy):
- Usage signals did not predict where ESPN's projections miss for rostered players, so the
  lean never second-guesses the projection itself.
- Within ~5 points, the lower-projected player wins 35-40% of the time. For those coin flips
  the lean compares *matchup win probability*: projection and volatility of both options
  against the opponent's projected total. Favored teams gain from steadier players,
  underdogs from boom/bust ones, and this falls out of the math rather than a rule.
"""

import math
from datetime import datetime

import polars as pl

from analytics.availability import can_wait, final_report_due, play_probability
from analytics.data import UNAVAILABLE

BENCH = {"BE", "IR"}
DEFAULT_SD = 7.0  # fallback weekly SD when a player has too little history


def normal_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2))


def flip_probability(gap: float, sd_a: float, sd_b: float) -> float:
    """Chance the lower-projected player outscores the higher one, given a projection gap
    and each position's projection-error SD (errors treated as independent and normal)."""
    sd = math.sqrt(sd_a ** 2 + sd_b ** 2) or 1.0
    return normal_cdf(-abs(gap) / sd)


def win_probability(my_mean: float, my_var: float, opp_mean: float, opp_var: float) -> float:
    return normal_cdf((my_mean - opp_mean) / math.sqrt(my_var + opp_var or 1.0))


FLEX_SLOTS = {"RB/WR", "WR/TE", "RB/WR/TE", "OP", "DP", "DB", "DL", "ER"}


def starting_slots(roster_slots: pl.DataFrame) -> list[str]:
    """Slot names repeated by count, most restrictive first (flex-type slots last)."""
    slots = roster_slots.filter((pl.col("count") > 0) & ~pl.col("slot").is_in(list(BENCH)))
    ordered = sorted(slots.iter_rows(named=True), key=lambda r: (r["slot"] in FLEX_SLOTS, r["slot_id"]))
    return [r["slot"] for r in ordered for _ in range(r["count"])]


def available(p: dict) -> bool:
    """Startable this week. Uses analytics.availability when attached (tag + projection + news),
    otherwise the ESPN tag alone."""
    if p["on_bye"] or p["lineup_slot"] == "IR":
        return False
    if "availability" in p:
        return p["availability"] != "out"
    return p["injury_status"] not in UNAVAILABLE


def optimal_lineup(players: list[dict], slots: list[str]) -> dict[int, str]:
    """player_id -> slot, maximizing projected points among available players.

    Locked players (game started) stay where they are. Remaining slots are filled greedily,
    restrictive slots first, which is optimal for single-position slots plus flex slots.
    A slot with no available player is filled with an unavailable one so it shows up as a hole.
    """
    assigned, open_slots = {}, list(slots)
    for p in players:
        if p["locked"] and p["lineup_slot"] not in BENCH and p["lineup_slot"] in open_slots:
            assigned[p["player_id"]] = p["lineup_slot"]
            open_slots.remove(p["lineup_slot"])
    pool = sorted((p for p in players if not p["locked"] and p["lineup_slot"] != "IR"),
                  key=lambda p: (not available(p), -(p["projected_points"] or 0)))
    for slot in open_slots:
        pick = next((p for p in pool if p["player_id"] not in assigned and slot in p["eligible_slots"]), None)
        if pick:
            assigned[pick["player_id"]] = slot
    return assigned


def volatility(player_weeks: pl.DataFrame, usage_weekly: pl.DataFrame, min_games: int = 3) -> dict[int, float]:
    """SD of weekly fantasy points this season (nflverse PPR for skill players, ESPN for K and D/ST)."""
    skill = (usage_weekly.drop_nulls("fp").group_by("espn_id")
             .agg(pl.col("fp").std().alias("sd"), pl.len().alias("n")).filter(pl.col("n") >= min_games))
    espn = (player_weeks.filter(pl.col("week_status") == "played").group_by("player_id")
            .agg(pl.col("actual_points").std().alias("sd"), pl.len().alias("n")).filter(pl.col("n") >= min_games))
    out = dict(zip(espn["player_id"], espn["sd"]))
    out.update(zip(skill["espn_id"], skill["sd"]))
    return out


def team_players(data: dict, team_id: int, now: datetime, avail: dict | None = None) -> list[dict]:
    lineup = data["upcoming-lineups"].filter(pl.col("team_id") == team_id)
    eligible = data["rosters"].select("player_id", "eligible_slots")
    rows = lineup.join(eligible, on="player_id", how="left").to_dicts()
    for p in rows:
        p["eligible_slots"] = (p["eligible_slots"] or "").split("|")
        game = datetime.fromisoformat(p["game_time_local"]) if p["game_time_local"] else None
        p["game_time"] = game
        p["locked"] = p["actual_points_so_far"] is not None or (game is not None and game <= now)
        if avail is not None:
            p.update(avail.get(p["player_id"], {"availability": "active", "availability_reason": ""}))
    return rows


def review(data: dict, team_id: int, accuracy: pl.DataFrame, usage: pl.DataFrame, vol: dict,
           close_call: float, now: datetime, avail: dict | None = None) -> dict:
    """Lineup review for one team: suggested lineup changes and the decisions needing attention."""
    players = team_players(data, team_id, now, avail)
    by_id = {p["player_id"]: p for p in players}
    best = optimal_lineup(players, starting_slots(data["roster-slots"]))
    err_sd = dict(zip(accuracy["position"], accuracy["error_sd"]))
    sd = lambda p: vol.get(p["player_id"], err_sd.get(p["position"], DEFAULT_SD))

    opp_id = players[0]["fantasy_opponent_id"] if players else None
    if opp_id is not None and opp_id != opp_id:  # NaN from a missing value
        opp_id = None
    has_opp = opp_id is not None
    opp = [p for p in team_players(data, opp_id, now) if p["is_starter"]] if has_opp else []
    # Unavailable starters count as 0.
    points = lambda p: (p["projected_points"] or 0) if available(p) else 0
    my_mean = sum(points(by_id[pid]) for pid in best)
    my_var = sum(sd(by_id[pid]) ** 2 for pid in best)
    opp_mean = sum(p["projected_points"] or 0 for p in opp)
    opp_var = sum(sd(p) ** 2 for p in opp)
    # No opponent (playoff bye, eliminated): there's no matchup to win, so decisions compare
    # projected points instead of win probability (see _decision).
    base_win = win_probability(my_mean, my_var, opp_mean, opp_var) if has_opp else None
    changes = {
        "start": [{"name": by_id[pid]["player_name"], "slot": slot, "projected": by_id[pid]["projected_points"]}
                  for pid, slot in best.items() if not by_id[pid]["is_starter"] and available(by_id[pid])],
        "bench": [{"name": p["player_name"], "slot": p["lineup_slot"], "projected": p["projected_points"],
                   "reason": None if available(p) else "bye" if p["on_bye"]
                   else p.get("availability_reason") or p["injury_status"].lower()}
                  for p in players if p["is_starter"] and p["player_id"] not in best],
        "gain": round(sum(points(by_id[pid]) for pid in best) - sum(points(p) for p in players if p["is_starter"]), 2),
    }

    # Pair each bench option (best first) with the weakest starter it could replace.
    pairs, used = {}, set()
    bench = sorted((p for p in players if p["player_id"] not in best and not p["locked"] and available(p)),
                   key=lambda p: -(p["projected_points"] or 0))
    for alt in bench:
        options = [pid for pid, slot in best.items() if pid not in used and not by_id[pid]["locked"]
                   and slot in alt["eligible_slots"]]
        if options:
            target = min(options, key=lambda pid: by_id[pid]["projected_points"] or 0)
            pairs[target] = alt
            used.add(target)

    # Each uncertain starter gets his own backup, a healthy one if any is free: two questionable
    # RBs can't share one bench RB, and a questionable backup is no backup.
    taken = {a["player_id"] for a in pairs.values()}
    for pid, slot in sorted(best.items(), key=lambda t: -(by_id[t[0]]["projected_points"] or 0)):
        if by_id[pid].get("availability") != "uncertain" or by_id[pid]["locked"]:
            continue
        alt = pairs.get(pid)
        if alt is not None and alt.get("availability") != "uncertain":
            continue
        free = [p for p in bench if slot in p["eligible_slots"] and p["player_id"] not in taken
                and p.get("availability") != "uncertain"]
        if free:
            if alt is not None:
                taken.discard(alt["player_id"])
            pairs[pid] = free[0]
            taken.add(free[0]["player_id"])
        elif alt is None:
            spare = next((p for p in bench if slot in p["eligible_slots"] and p["player_id"] not in taken), None)
            if spare:
                pairs[pid] = spare
                taken.add(spare["player_id"])

    extras = _extras(data)
    decisions = []
    for pid, slot in best.items():
        starter, alt = by_id[pid], pairs.get(pid)
        swap_win = None
        if alt and has_opp:
            swap_win = win_probability(
                my_mean - (starter["projected_points"] or 0) + (alt["projected_points"] or 0),
                my_var - sd(starter) ** 2 + sd(alt) ** 2, opp_mean, opp_var)
        commit = None
        if alt and starter.get("availability") == "uncertain" and not can_wait(starter["game_time"], alt["game_time"]):
            # The backup locks before the starter's inactives: choose now, on the chance he plays.
            p_play = play_probability(starter)
            if has_opp:
                out_win = win_probability(my_mean - (starter["projected_points"] or 0), my_var - sd(starter) ** 2,
                                          opp_mean, opp_var)
                keep = p_play * base_win + (1 - p_play) * out_win
            else:
                keep, swap_win = None, None
            commit = {"play_prob": p_play, "keep_win": keep,
                      "starter_kickoff": kickoff_text(starter["game_time"]),
                      "backup_kickoff": kickoff_text(alt["game_time"]),
                      "tag": (starter["injury_status"] if starter["injury_status"] in ("QUESTIONABLE", "DOUBTFUL")
                              else "QUESTIONABLE").lower()}
        d = _decision(slot, starter, alt, err_sd, close_call, base_win, swap_win, now, commit)
        for card in (d["starter"], d["alternative"]):
            if card:
                p = by_id[card["player_id"]]
                card.update(_card(p, err_sd, vol, usage), **extras.get(card["player_id"], {}))
        decisions.append(d)

    return {
        "team_id": team_id, "opponent_id": opp_id,
        "my_projected": round(my_mean, 2), "opponent_projected": round(opp_mean, 2) if has_opp else None,
        "my_variance": round(my_var, 2), "opponent_variance": round(opp_var, 2) if has_opp else None,
        "win_probability": None if base_win is None else round(base_win, 3), "changes": changes,
        "decisions": sorted(decisions, key=lambda d: (not d["needs_attention"], -d["flip_prob"])),
    }


def kickoff_text(t: datetime | None) -> str:
    """'Sun 8:20 PM' (game times are Eastern)."""
    return "" if t is None else t.strftime("%a %I:%M %p").replace(" 0", " ")


def _decision(slot, starter, alt, err_sd, close_call, base_win, swap_win, now, commit=None) -> dict:
    sp = starter["projected_points"] or 0.0
    ap = (alt["projected_points"] or 0.0) if alt else 0.0
    flip = flip_probability(sp - ap, err_sd.get(starter["position"], DEFAULT_SD),
                            err_sd.get(alt["position"], DEFAULT_SD)) if alt else 0.0
    uncertain = starter.get("availability") == "uncertain"

    flags = []
    if starter["on_bye"]:
        flags.append("no available player for this slot: starter is on bye")
    elif not available(starter):
        flags.append(f"no available player for this slot: {starter.get('availability_reason') or 'starter is out'}")
    elif uncertain:
        due = final_report_due(starter.get("game_time"))
        when = (f"final injury designations are due around {due:%a %b %d}" if due and now < due
                else "check inactives about 90 minutes before kickoff")
        flags.append(f"status uncertain ({starter['availability_reason']}); {when}")
    if starter["projection_missing"]:
        flags.append("starter has no ESPN projection")
    # A close call needs attention only if it moves the matchup: the lean flips, or the
    # two options are within 2 points of win probability. Otherwise it's a note.
    notes = []
    if alt and flip >= close_call:
        close = f"close call: {alt['player_name']} outscores {starter['player_name']} {flip:.0%} of the time"
        if swap_win is not None and swap_win > base_win - 0.02:
            flags.append(close)
        else:
            notes.append(close)

    lean, reasons = starter["player_name"], []
    if alt:
        if flip >= close_call and swap_win is not None and swap_win > base_win + 0.005:
            lean = alt["player_name"]
            reasons.append(f"starting {alt['player_name']} raises your win probability "
                           f"{base_win:.0%} -> {swap_win:.0%} (volatility vs your matchup outweighs "
                           f"the {sp - ap:.1f}-point projection gap)")
        elif flip >= close_call and base_win is None:
            reasons.append(f"keep the higher projection ({sp - ap:.1f} points more); no matchup this week to "
                           f"weigh volatility against")
        elif flip >= close_call:
            reasons.append(f"keep the higher projection: win probability {base_win:.0%} vs "
                           f"{swap_win:.0%} with {alt['player_name']}")
        else:
            reasons.append(f"{sp - ap:.1f}-point projection edge; {alt['player_name']} wins only {flip:.0%} of the time")
        if lean == starter["player_name"] and uncertain and alt.get("availability") != "uncertain" and commit is None:
            reasons.append(f"if {starter['player_name']} is ruled out, start {alt['player_name']}")

    if alt and commit is not None:
        # Can't wait for inactives: compare the backup with the starter weighted by his chance to play.
        s, a = starter["player_name"], alt["player_name"]
        timing = (f"{s} plays {commit['starter_kickoff']}, after {a}'s {commit['backup_kickoff']} game locks, "
                  f"so you can't wait for his inactive status")
        odds = f"players listed {commit['tag']} play about {commit['play_prob']:.0%} of the time"
        if base_win is None:
            # No matchup: compare expected points (his projection times his chance to play).
            keep_pts = commit["play_prob"] * sp
            lean = a if ap > keep_pts + 0.05 else s
            reasons = [f"{timing}; {odds}",
                       f"expected points: {s} {keep_pts:.1f} ({sp:.1f} x {commit['play_prob']:.0%}) vs {a} {ap:.1f}"]
            commit = {**commit, "keep_pts": round(keep_pts, 2), "swap_pts": round(ap, 2)}
        elif swap_win > commit["keep_win"] + 0.005:
            lean = a
            reasons = [f"{timing}; {odds}",
                       f"starting {a} gives a {swap_win:.0%} chance to win vs {commit['keep_win']:.0%} with {s}"]
        else:
            lean = s
            reasons = [f"{timing}; {odds}",
                       f"still start {s}: {commit['keep_win']:.0%} chance to win vs {swap_win:.0%} with {a}",
                       f"if news before {commit['backup_kickoff']} says he's out, start {a}"]
        if base_win is not None:
            commit = {**commit, "keep_win": round(commit["keep_win"], 3), "swap_win": round(swap_win, 3)}

    return {
        "slot": slot, "needs_attention": bool(flags), "flags": flags, "notes": notes, "flip_prob": round(flip, 3),
        "win_prob_keep": None if base_win is None else round(base_win, 3), "win_prob_swap": None if swap_win is None else round(swap_win, 3),
        "starter": {"player_id": starter["player_id"]},
        "alternative": {"player_id": alt["player_id"]} if alt else None,
        "lean": lean, "reasons": reasons, "commit": commit,
    }


def _extras(data: dict) -> dict[int, dict]:
    """Anytime-TD probability and latest news headline per player, where extracted."""
    out: dict[int, dict] = {}
    props = data.get("player-props")
    if props is not None and props.height:
        td = props.filter((pl.col("market_type") == "anytime-touchdown-scorer") & (pl.col("selection") == "YES"))
        for r in td.iter_rows(named=True):
            out.setdefault(r["player_id"], {})["anytime_td_prob"] = r["implied_prob"]
    news = data.get("player-news")
    if news is not None and news.height:
        # Player-specific Rotowire blurbs first; ESPN "Story" items are general articles.
        latest = (news.sort(pl.col("source") == "Rotowire", "published", descending=True)
                  .unique("player_id", keep="first"))
        for r in latest.iter_rows(named=True):
            out.setdefault(r["player_id"], {}).update(latest_news=r["headline"], news_published=r["published"])
    return out


def _card(p, err_sd, vol, usage: pl.DataFrame) -> dict:
    """The evidence shown for one player in a decision."""
    u = usage.filter(pl.col("espn_id") == p["player_id"]).to_dicts()
    u = u[0] if u else {}
    rank = p["opponent_pos_rank"]
    return {
        "name": p["player_name"], "position": p["position"], "nfl_team": p["nfl_team"],
        "injury_status": p["injury_status"], "on_bye": p["on_bye"], "locked": p["locked"],
        "availability": p.get("availability"), "availability_reason": p.get("availability_reason"),
        "news_signal": p.get("news_signal"), "injury_news": p.get("news_headline"),
        "injury_news_published": p.get("news_published"),
        "projected": p["projected_points"], "espn_typical_miss": err_sd.get(p["position"]),
        "weekly_sd": round(vol[p["player_id"]], 1) if p["player_id"] in vol else None,
        "opponent": p["opponent"], "opponent_rank": rank,
        # ESPN rank 1 = fewest points allowed to the position (verified in accuracy.opponent_rank_direction)
        "matchup": None if rank is None else "tough" if rank <= 8 else "easy" if rank >= 25 else "neutral",
        "snap_pct_recent": u.get("snap_pct_recent"), "snap_pct_trend": u.get("snap_pct_trend"),
        "targets_recent": u.get("targets_recent"), "carries_recent": u.get("carries_recent"),
        "xfp_recent": u.get("xfp_recent"), "fp_recent": u.get("fp_recent"),
    }
