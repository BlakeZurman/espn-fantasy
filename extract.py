"""Extract ESPN fantasy league data to dated CSVs, one file per grain.

Grains, keys and columns are documented in DATA_DICTIONARY.md. Empty CSV cells
mean null (ESPN sent nothing); they are never filled with 0.

Usage:
    python extract.py                  # every ESPN output
    python extract.py --only rosters   # light run, e.g. the daily snapshot for the drop monitor
"""

import argparse
import csv
import sys
import tomllib
from collections import Counter
from datetime import date
from functools import cache
from pathlib import Path

from espn_api.football import League
from espn_api.football.constant import POSITION_MAP, PRO_TEAM_MAP, SETTINGS_SCORING_FORMAT_MAP
from espn_api.requests.espn_requests import ESPNAccessDenied, ESPNInvalidLeague

ROOT = Path(__file__).parent
BENCH_SLOTS = {"BE", "IR"}
NFL_WEEKS = range(1, 19)
PLAYER_CARD_BATCH = 40  # same batch size espn_api uses for player cards


def load_config() -> dict:
    cfg = tomllib.loads((ROOT / "config.toml").read_text())
    local = ROOT / "config.local.toml"
    cfg["auth"] = tomllib.loads(local.read_text()).get("auth", {}) if local.exists() else {}
    return cfg


def blank(value):
    """espn_api returns [] or "" for absent keys; normalize those to None."""
    return None if value in ([], "", None) else value


def pro_team(abbrev):
    """espn_api uses the string "None" for players without an NFL team."""
    return None if abbrev in ("None", None) else abbrev


def write_csv(out_dir: Path, run_date: str, name: str, columns: list, key: tuple, rows: list) -> Path:
    path = out_dir / f"{run_date}-{name}.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

    dupes = {k: n for k, n in Counter(tuple(r[c] for c in key) for r in rows).items() if n > 1}
    flag = f"  ** {len(dupes)} duplicate key(s) on {key}: {list(dupes)[:5]}" if dupes else ""
    print(f"  {path.name:<40} {len(rows):>6} rows   key={key}{flag}")
    return path


def nfl_bye_weeks(league: League) -> dict:
    """Map NFL team abbrev -> bye week, from weeks with no scheduled game."""
    byes = {}
    for pro_team_id, games in league._get_all_pro_schedule().items():
        missing = [w for w in NFL_WEEKS if not games.get(str(w))]
        if pro_team_id != 0 and missing:
            byes[PRO_TEAM_MAP.get(pro_team_id)] = missing[0]
    return byes


def unmapped_stat_ids(breakdown: dict) -> list:
    """Player.breakdown keeps the raw ESPN id as a string when PLAYER_STATS_MAP lacks it."""
    return sorted(int(k) for k in breakdown if isinstance(k, str) and k.isdigit())


def week_status(on_bye: bool, has_actual: bool, has_stat_lines: bool) -> str:
    """Label why a player-week has (or lacks) points, so 0 and missing aren't confused."""
    if on_bye:
        return "bye"
    if has_actual and has_stat_lines:
        return "played"
    if has_actual:
        return "inactive"  # ESPN wrote a 0-point actual with no stat lines (DNP / scratch)
    return "no_data"


def matchup_context(p) -> dict:
    """Upcoming-game fields BoxPlayer sets from the pro schedule and ESPN positional ratings."""
    game = getattr(p, "game_date", None)
    return {
        "opponent": pro_team(p.pro_opponent),
        "opponent_pos_rank": p.pro_pos_rank or None,  # 0 = ESPN had no rating
        "game_time_local": game.isoformat(timespec="minutes") if game else None,
    }


def american_to_prob(odds) -> float | None:
    """Implied probability from American odds (includes the bookmaker's margin)."""
    try:
        o = float(str(odds).replace("+", ""))
    except ValueError:
        return None
    return round(-o / (-o + 100) if o < 0 else 100 / (o + 100), 4)


# ---------- extractors (one per output grain) ----------

def league_info_rows(league: League, completed_weeks: list) -> list:
    s = league.settings
    info = {
        "league_name": s.name,
        "season": league.year,
        "team_count": s.team_count,
        "scoring_type": s.scoring_type,
        "regular_season_matchups": s.reg_season_count,
        "playoff_team_count": s.playoff_team_count,
        "current_scoring_period": league.current_week,
        "final_scoring_period": league.finalScoringPeriod,
        # ESPN moves scoringPeriodId past the final period once the last week is played
        # (the finished 2025 season reads 19 with a final period of 17).
        "season_complete": league.scoringPeriodId > league.finalScoringPeriod,
        "completed_weeks": "|".join(map(str, completed_weeks)),
        "faab": s.faab,
        "acquisition_budget": s.acquisition_budget,
        "median_scoring": s.median_scoring,
        "tie_rule": s.tie_rule,
    }
    return [{"setting": k, "value": v} for k, v in info.items()]


def scoring_rule_rows(league: League) -> list:
    rows = []
    for item in league.settings._raw_scoring_settings.get("scoringItems", []):
        stat_id = item["statId"]
        meta = SETTINGS_SCORING_FORMAT_MAP.get(stat_id)
        base = {
            "stat_id": stat_id,
            "stat_abbr": meta["abbr"] if meta else None,
            "stat_label": meta["label"] if meta else None,
            "stat_mapped": meta is not None,
            "is_reverse_item": item.get("isReverseItem"),
        }
        rows.append({**base, "applies_to_slot": "ALL", "points": item.get("points")})
        for slot_id, pts in item.get("pointsOverrides", {}).items():
            rows.append({**base, "applies_to_slot": POSITION_MAP.get(int(slot_id), slot_id), "points": pts})
    return rows


def roster_slot_rows(league: League) -> list:
    data = league.espn_request.league_get(params={"view": "mSettings"})
    counts = data["settings"]["rosterSettings"]["lineupSlotCounts"]
    return [
        {"slot_id": int(sid), "slot": POSITION_MAP.get(int(sid)), "count": n}
        for sid, n in sorted(counts.items(), key=lambda kv: int(kv[0]))
    ]


def roster_rows(league: League, byes: dict) -> list:
    rows = []
    for team in league.teams:
        for p in team.roster:
            nfl_team = pro_team(blank(p.proTeam))
            rows.append({
                "team_id": team.team_id,
                "team_abbrev": team.team_abbrev,
                "team_name": team.team_name,
                "player_id": p.playerId,
                "player_name": p.name,
                "position": blank(p.position),
                "nfl_team": nfl_team,
                "bye_week": byes.get(nfl_team),
                "injury_status": blank(p.injuryStatus),
                "injured": p.injured,
                "lineup_slot": blank(p.lineupSlot),
                "eligible_slots": "|".join(p.eligibleSlots),
                "acquisition_type": blank(p.acquisitionType),
                "percent_owned": None if p.percent_owned == -1 else p.percent_owned,
            })
    return rows


def free_agent_rows(league: League, byes: dict, positions: list, size: int) -> list:
    week = league.current_week
    rows = []
    for pos in positions:
        for p in league.free_agents(week=week, size=size, position=pos):
            wk = p.stats.get(week, {})
            season = p.stats.get(0, {})
            nfl_team = pro_team(p.proTeam)
            rows.append({
                "query_position": pos,
                "player_id": p.playerId,
                "player_name": p.name,
                "position": blank(p.position),
                "nfl_team": nfl_team,
                "bye_week": byes.get(nfl_team),
                "injury_status": blank(p.injuryStatus),
                "percent_owned": None if p.percent_owned == -1 else p.percent_owned,
                "percent_started": None if p.percent_started == -1 else p.percent_started,
                "projection_week": week,
                "projected_points_week": wk.get("projected_points"),
                "projection_missing": "projected_points" not in wk,
                "projected_points_season": season.get("projected_points"),
                "actual_points_season": season.get("points"),
                **matchup_context(p),
            })
    return rows


def free_agent_week_rows(league: League, byes: dict, free_agents: list, weeks: list) -> list:
    """One row per free agent x completed week, from batched player cards.

    Every combination is emitted, so a week with no ESPN stat entry is an explicit
    null row rather than a missing one. Player cards carry no weekly projections.
    """
    ids = list(dict.fromkeys(r["player_id"] for r in free_agents))
    cards = []
    for i in range(0, len(ids), PLAYER_CARD_BATCH):
        got = league.player_info(playerId=ids[i:i + PLAYER_CARD_BATCH])
        cards.extend(got if isinstance(got, list) else [got] if got else [])

    by_id = {c.playerId: c for c in cards}
    rows = []
    for pid in ids:
        card = by_id.get(pid)
        nfl_team = pro_team(card.proTeam) if card else None
        for week in weeks:
            wk = card.stats.get(week, {}) if card else {}
            has_actual = "points" in wk
            has_stat_lines = bool(wk.get("breakdown"))
            rows.append({
                "week": week,
                "player_id": pid,
                "player_name": card.name if card else league.player_map.get(pid),
                "nfl_team_now": nfl_team,
                "card_found": card is not None,
                "actual_points": wk.get("points"),
                "actual_missing": not has_actual,
                "week_status": week_status(byes.get(nfl_team) == week, has_actual, has_stat_lines),
            })
    return rows


def box_score_rows(league: League, weeks: list) -> tuple[list, list]:
    """Returns (matchup rows, player-week rows) from one box_scores() call per week."""
    matchups, player_weeks = [], []
    team_cache = {}  # playerId -> proTeamId, shared across weeks (see League.box_scores docstring)
    for week in weeks:
        for box in league.box_scores(week=week, player_team_cache=team_cache):
            home_id = box.home_team.team_id if box.home_team else None
            away_id = box.away_team.team_id if box.away_team else None
            matchups.append({
                "week": week,
                "home_team_id": home_id,
                "home_score": box.home_score,
                "home_projected": box.home_projected,
                "away_team_id": away_id,
                "away_score": box.away_score if away_id else None,
                "away_projected": box.away_projected if away_id else None,
                "is_playoff": box.is_playoff,
                "matchup_type": box.matchup_type,
            })
            for team_id, lineup in ((home_id, box.home_lineup), (away_id, box.away_lineup)):
                for p in lineup:
                    wk = p.stats.get(week, {})
                    has_actual = "points" in wk
                    has_stat_lines = bool(wk.get("breakdown"))
                    player_weeks.append({
                        "week": week,
                        "team_id": team_id,
                        "player_id": p.playerId,
                        "player_name": p.name,
                        "position": blank(p.position),
                        "nfl_team": pro_team(p.proTeam),
                        "lineup_slot": p.slot_position,
                        "is_starter": p.slot_position not in BENCH_SLOTS,
                        "on_bye": p.on_bye_week,
                        "injury_status_now": blank(p.injuryStatus),
                        "actual_points": wk.get("points"),
                        "projected_points": wk.get("projected_points"),
                        "actual_missing": not has_actual,
                        "projection_missing": "projected_points" not in wk,
                        "week_status": week_status(p.on_bye_week, has_actual, has_stat_lines),
                        "unmapped_stat_ids": "|".join(map(str, unmapped_stat_ids(wk.get("breakdown", {})))) or None,
                    })
    return matchups, player_weeks


def upcoming_lineup_rows(league: League) -> list:
    """Every rostered player's projection and matchup for the current (not yet complete) week."""
    week = league.current_week
    rows = []
    for box in league.box_scores(week=week):
        ids = [t.team_id if t else None for t in (box.home_team, box.away_team)]
        for team_id, opp_id, lineup in ((ids[0], ids[1], box.home_lineup), (ids[1], ids[0], box.away_lineup)):
            for p in lineup:
                wk = p.stats.get(week, {})
                rows.append({
                    "week": week,
                    "team_id": team_id,
                    "fantasy_opponent_id": opp_id,
                    "player_id": p.playerId,
                    "player_name": p.name,
                    "position": blank(p.position),
                    "nfl_team": pro_team(p.proTeam),
                    "lineup_slot": p.slot_position,
                    "is_starter": p.slot_position not in BENCH_SLOTS,
                    "on_bye": p.on_bye_week,
                    "injury_status": blank(p.injuryStatus),
                    "projected_points": wk.get("projected_points"),
                    "projection_missing": "projected_points" not in wk,
                    "actual_points_so_far": wk.get("points"),
                    **matchup_context(p),
                })
    return rows


def news_and_prop_rows(league: League, player_ids: list) -> tuple[list, list]:
    """ESPN player news (Rotowire feed) and sportsbook props, one call per player."""
    news, props = [], []
    for pid in player_ids:
        data = league.espn_request.get_player_news(pid)
        name = league.player_map.get(pid)
        feed = data.get("news", {})
        for item in feed.get("feed", []):
            news.append({
                "player_id": pid,
                "player_name": name,
                "news_id": item.get("id"),
                "published": item.get("published"),
                "source": item.get("type"),
                "headline": item.get("headline"),
                "story": blank(item.get("story")),
            })
        for bet in data.get("bets", []):
            event = bet.get("odds", {}).get("event", {}).get("shortDisplayName")
            for value in bet.get("odds", {}).get("values", []):
                props.append({
                    "player_id": pid, "player_name": name, "market_type": bet.get("type"),
                    "market_name": bet.get("displayName"), "selection": value.get("line"),
                    "american_odds": value.get("odds"), "implied_prob": american_to_prob(value.get("odds")),
                    "event": event,
                })
        for bet in feed.get("playerBets", {}).get("propBets", []):
            props.append({
                "player_id": pid, "player_name": name, "market_type": "prop",
                "market_name": bet.get("marketName"), "selection": None,
                "american_odds": bet.get("odds"), "implied_prob": american_to_prob(bet.get("odds")),
                "event": None,
            })
    return news, props


COLUMNS = {
    "league-info": ["setting", "value"],
    "scoring-rules": ["stat_id", "stat_abbr", "stat_label", "stat_mapped", "applies_to_slot", "points", "is_reverse_item"],
    "roster-slots": ["slot_id", "slot", "count"],
    "rosters": ["team_id", "team_abbrev", "team_name", "player_id", "player_name", "position", "nfl_team", "bye_week",
                "injury_status", "injured", "lineup_slot", "eligible_slots", "acquisition_type", "percent_owned"],
    "free-agents": ["query_position", "player_id", "player_name", "position", "nfl_team", "bye_week", "injury_status",
                    "percent_owned", "percent_started", "projection_week", "projected_points_week", "projection_missing",
                    "projected_points_season", "actual_points_season", "opponent", "opponent_pos_rank",
                    "game_time_local"],
    "free-agent-weeks": ["week", "player_id", "player_name", "nfl_team_now", "card_found", "actual_points",
                         "actual_missing", "week_status"],
    "player-weeks": ["week", "team_id", "player_id", "player_name", "position", "nfl_team", "lineup_slot", "is_starter",
                     "on_bye", "injury_status_now", "actual_points", "projected_points", "actual_missing",
                     "projection_missing", "week_status", "unmapped_stat_ids"],
    "matchups": ["week", "home_team_id", "home_score", "home_projected", "away_team_id", "away_score",
                 "away_projected", "is_playoff", "matchup_type"],
    "upcoming-lineups": ["week", "team_id", "fantasy_opponent_id", "player_id", "player_name", "position", "nfl_team", "lineup_slot",
                         "is_starter", "on_bye", "injury_status", "projected_points", "projection_missing",
                         "actual_points_so_far", "opponent", "opponent_pos_rank", "game_time_local"],
    "player-news": ["player_id", "player_name", "news_id", "published", "source", "headline", "story"],
    "player-props": ["player_id", "player_name", "market_type", "market_name", "selection", "american_odds",
                     "implied_prob", "event"],
}
KEYS = {
    "league-info": ("setting",),
    "scoring-rules": ("stat_id", "applies_to_slot"),
    "roster-slots": ("slot_id",),
    "rosters": ("team_id", "player_id"),
    "free-agents": ("player_id",),
    "free-agent-weeks": ("week", "player_id"),
    "player-weeks": ("week", "player_id"),
    "matchups": ("week", "home_team_id"),
    "upcoming-lineups": ("team_id", "player_id"),
    "player-news": ("player_id", "news_id"),
    "player-props": ("player_id", "market_name", "selection"),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="+", choices=list(COLUMNS), help="write only these outputs")
    args = parser.parse_args()

    cfg = load_config()
    lg_cfg, ex_cfg, auth = cfg["league"], cfg["extract"], cfg["auth"]
    out_dir = ROOT / ex_cfg["output_dir"]
    out_dir.mkdir(exist_ok=True)
    run_date = date.today().isoformat()

    print(f"Connecting to league {lg_cfg['league_id']} ({lg_cfg['season']}), auth={'cookies' if auth else 'none'}")
    try:
        league = League(league_id=lg_cfg["league_id"], year=lg_cfg["season"],
                        espn_s2=auth.get("espn_s2") or None, swid=auth.get("swid") or None)
    except (ESPNAccessDenied, ESPNInvalidLeague) as e:
        print(f"STOP: ESPN access error ({type(e).__name__}): {e}")
        return 1

    # Assumption: a scoring period is complete once ESPN's current period has moved past it.
    completed_weeks = list(range(league.firstScoringPeriod or 1, league.current_week))
    print(f"Current scoring period {league.current_week}; completed weeks {completed_weeks}")

    # Each output is computed lazily, so --only runs make only the calls they need.
    byes = cache(lambda: nfl_bye_weeks(league))
    boxes = cache(lambda: box_score_rows(league, completed_weeks))
    free_agents = cache(lambda: free_agent_rows(league, byes(), ex_cfg["free_agent_positions"],
                                                ex_cfg["free_agents_per_position"]))
    my_roster = [p.playerId for p in league.get_team_data(lg_cfg["my_team_id"]).roster]
    news = cache(lambda: news_and_prop_rows(league, my_roster))
    builders = {
        "league-info": lambda: league_info_rows(league, completed_weeks),
        "scoring-rules": lambda: scoring_rule_rows(league),
        "roster-slots": lambda: roster_slot_rows(league),
        "rosters": lambda: roster_rows(league, byes()),
        "free-agents": free_agents,
        "free-agent-weeks": lambda: free_agent_week_rows(league, byes(), free_agents(), completed_weeks),
        "player-weeks": lambda: boxes()[1],
        "matchups": lambda: boxes()[0],
        "upcoming-lineups": lambda: upcoming_lineup_rows(league),
        "player-news": lambda: news()[0],
        "player-props": lambda: news()[1],
    }

    print(f"Writing to {out_dir}")
    for name in args.only or COLUMNS:
        write_csv(out_dir, run_date, name, COLUMNS[name], KEYS[name], builders[name]())
    return 0


if __name__ == "__main__":
    sys.exit(main())
