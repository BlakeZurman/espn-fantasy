"""Run the analytics on an extract and save results for the report.

Usage: python analyze.py [YYYY-MM-DD]   (defaults to the latest full run in output_dir)

Writes output/<date>-analysis.json (everything the report needs) and
output/<date>-analysis-waiver-candidates.csv (every free agent with scores and flags).
"""

import json
import sys
from datetime import datetime
from pathlib import Path

import polars as pl

from analytics import accuracy, availability, drops, lineup, roster_plan, value, waivers
from analytics.data import load_run, load_snapshot, run_dates
from analytics.reasons import move_why
from analytics.usage import usage_summary, usage_weekly
from extract import ROOT, load_config


def analyze(out_dir: Path, run_date: str, cfg: dict, now: datetime) -> dict:
    a_cfg, team_id = cfg["analytics"], cfg["league"]["my_team_id"]
    data = load_run(out_dir, run_date)
    info = {r["setting"]: r["value"] for r in data["league-info"].iter_rows(named=True)}
    current_week = int(info["current_scoring_period"])

    weekly = usage_weekly(data)
    usage = usage_summary(weekly, current_week - 1, a_cfg["recent_weeks"])
    acc = accuracy.accuracy_by_position(data["player-weeks"])
    rated = pl.concat([data["upcoming-lineups"].select("opponent", "position", "opponent_pos_rank"),
                       data["free-agents"].select("opponent", "position", "opponent_pos_rank")])
    vol = lineup.volatility(data["player-weeks"], weekly)
    avail = availability.availability_table(data, now, a_cfg["news_window_days"])

    review = lineup.review(data, team_id, acc, usage, vol, a_cfg["close_call_flip_prob"], now, avail)
    phase = roster_plan.season_phase(info, current_week, review["opponent_id"])
    if phase["bye"]:  # my playoff bye: review the lineup for next week's game, not this week's locks
        review = lineup.review(data, team_id, acc, usage, vol, a_cfg["close_call_flip_prob"], now, avail,
                               next_week=phase["target_week"])
    week = phase["target_week"]  # next week when this week is my playoff bye
    horizon = max(1, min(3, phase["final_week"] - week + 1))  # no point covering weeks after the season
    slots = lineup.starting_slots(data["roster-slots"])
    holes = waivers.roster_holes(data["rosters"], data["roster-slots"], team_id, week, horizon, avail=avail)
    cands = waivers.candidates(data, usage, team_id, a_cfg["low_owned_pct"], avail)
    short = waivers.shortlist(cands, holes, a_cfg["waiver_top_n"])
    val = value.evaluate(data, avail, usage, team_id, a_cfg, slots)
    pool = val.pop("pool")

    # One protected set for every move: this week's lineup, the backup named for each uncertain
    # starter, and any bench player whose drop would open a new hole in the coming weeks.
    keep = roster_plan.protected_ids(review)
    hole_key = lambda hs: {(h["week"], h["position"], h["have"]) for h in hs}
    for p in data["rosters"].filter((pl.col("team_id") == team_id) & (pl.col("lineup_slot") == "BE")).iter_rows(named=True):
        without = data["rosters"].filter(pl.col("player_id") != p["player_id"])
        if hole_key(waivers.roster_holes(without, data["roster-slots"], team_id, week, horizon, avail=avail)) - hole_key(holes):
            keep.add(p["player_id"])
    slot_counts = dict(zip(data["roster-slots"]["slot"], data["roster-slots"]["count"]))
    bye_weeks = {r["player_id"]: r["bye_week"] for frame in (data["rosters"], data["free-agents"])
                 for r in frame.select("player_id", "bye_week").iter_rows(named=True)}
    # Free agents whose game this week has already kicked off can't fill this week's hole.
    locked = set()
    if week == current_week and "game_time_local" in data["free-agents"].columns:
        locked = {r["player_id"] for r in data["free-agents"].select("player_id", "game_time_local").drop_nulls()
                  .iter_rows(named=True) if datetime.fromisoformat(r["game_time_local"]) <= now}
    win = None if review["win_probability"] is None else {
        "my_mean": review["my_projected"], "my_var": review["my_variance"],
        "opp_mean": review["opponent_projected"], "opp_var": review["opponent_variance"],
        "err_sd": dict(zip(acc["position"], acc["error_sd"]))}
    plan = roster_plan.plan_moves(
        val["audit"], value.waiver_pool(pool).to_dicts(), [h for h in short["hole_fills"] if h["week"] == week],
        slots, slot_counts, keep, bye_weeks, phase,
        {**a_cfg, "depth_backups": a_cfg.get("depth_backups", {})}, win, locked)
    capacity = sum(n for s_, n in slot_counts.items() if s_ != "IR")
    open_spots = capacity - sum(1 for p in val["audit"] if p["lineup_slot"] != "IR")
    problems = roster_plan.check_consistency(plan["moves"], keep, plan["depth"], plan["depth_after"], open_spots)
    if problems:  # never show contradicting advice: keep the lineup, drop the moves, say why
        print("WARNING: roster moves dropped, inconsistent: " + "; ".join(problems))
        plan["moves"] = []
    val.update(moves=plan["moves"], depth=plan["depth"], spares=plan["spares"], consistency=problems,
               upgrades=[m for m in plan["moves"] if m["kind"] == "upgrade"],
               make_room=[m for m in plan["moves"] if m["kind"] == "hole"])
    val["watch"] = value.watch_list(pool, team_id, {m["add"]["player_id"] for m in plan["moves"] if m.get("add")},
                                    a_cfg["watch_limit"])
    teams = {str(r["team_id"]): r["team_name"] for r in data["rosters"].unique("team_id").iter_rows(named=True)}

    earlier = [d for d in run_dates(out_dir) if d < run_date]
    if earlier:
        changes = drops.roster_changes(load_snapshot(out_dir, earlier[-1]), data["rosters"])
        dropped = drops.valuable_drops(changes, usage, data["free-agents"],
                                       a_cfg["drop_alert_min_xfp"], a_cfg["drop_alert_min_owned_pct"])
        drop_result = {"compared_to": earlier[-1], "changes": changes.to_dicts(), "dropped": dropped.to_dicts()}
    else:
        drop_result = {"compared_to": None, "changes": [], "dropped": []}

    # A league drop only matters to me if the experts rank him above one of my bench players.
    upgrade_ids = {u["add"]["player_id"] for u in val["upgrades"]}
    dropped_by = {d["player_id"]: teams.get(str(d["from_team_id"])) for d in drop_result["dropped"]}
    for d in drop_result["dropped"]:
        d["alert"] = d["player_id"] in upgrade_ids
    for u in val["upgrades"]:
        u["dropped_by"] = dropped_by.get(u["add"]["player_id"])

    cands.write_csv(out_dir / f"{run_date}-analysis-waiver-candidates.csv", include_bom=True)
    waiver_cols = ["player_id", "player_name", "position", "nfl_team", "bye_week", "percent_owned", "injury_status",
                   "value", "gain_over_my_weakest", "my_weakest", "projected_points_week", "opponent",
                   "opponent_pos_rank", "xfp_recent", "fp_recent", "snap_pct_recent", "snap_pct_trend",
                   "target_share_recent", "target_share_trend", "usage_beats_production", "rising_role",
                   "role_opening", "out_teammates", "hidden_value", "unavailable"]
    return {
        "run_date": run_date, "generated_at": now.isoformat(timespec="minutes"),
        "league": info, "week": current_week, "team_id": team_id, "phase": phase,
        "teams": teams,
        "evidence": {
            "projection_accuracy": acc.to_dicts(),
            "opponent_rank_direction": accuracy.opponent_rank_direction(data["nfl-stats"], rated).to_dicts(),
            "usage_blend_backtest": accuracy.backtest_blend(data["player-weeks"], weekly).to_dicts(),
            "replacement_gap": accuracy.replacement_gap(data["player-weeks"], data["free-agent-weeks"],
                                                        data["free-agents"], data["rosters"]).to_dicts(),
        },
        "lineup": review,
        "waivers": {
            "holes": short["hole_fills"],
            "by_position": {pos: df.select(waiver_cols).to_dicts() for pos, df in short["by_position"].items()},
            "hidden": short["hidden"].select(waiver_cols).to_dicts(),
        },
        "drops": drop_result,
        "value": val,
    }


def move_text(m: dict) -> str:
    add = m["add"]["player_name"] if m.get("add") else "-"
    how = (f"drop {m['drop']['player_name']} ({m['drop']['ros_label']}, {m['drop']['tier']})" if m.get("drop")
           else f"move {m['ir_move']['player_name']} to IR" if m.get("ir_move") else m.get("room") or "no safe drop")
    opt = "" if m.get("worth_it") else " (optional)"
    why = move_why(m) if m.get("add") and m.get("drop") else ""
    return f"{m['kind']} week {m['week']} {m['position']}: add {add}; {how}{opt}" + (f". {why}" if why else "")


def print_summary(r: dict) -> None:
    lu, ph = r["lineup"], r["phase"]
    if ph["bye"]:
        print(f"\nWeek {r['week']}: playoff bye. Moves below are for week {ph['target_week']}.")
    elif ph["no_game"]:
        print(f"\nWeek {r['week']}: no game for this team.")
    win = "no opponent" if lu["win_probability"] is None else f"win probability {lu['win_probability']:.0%}"
    print(f"\nWeek {r['week']} lineup: projected {lu['my_projected']} vs {lu['opponent_projected']} ({win})")
    ch = lu["changes"]
    for s in ch["start"]:
        print(f"  START {s['name']} at {s['slot']} ({s['projected']})")
    for b in ch["bench"]:
        print(f"  BENCH {b['name']} ({b['reason'] or 'lower projection'})")
    for d in lu["decisions"]:
        if d["needs_attention"]:
            alt = d["alternative"]["name"] if d["alternative"] else "-"
            print(f"  ! {d['slot']}: {d['starter']['name']} vs {alt} -> lean {d['lean']}")
            for line in d["flags"] + d["reasons"]:
                print(f"      {line}")

    v = r["value"]
    print("\nDepth (reliable players vs target): " + ", ".join(
        f"{d['position']} {d['reliable']:g}/{d['need']:g} {d['status']}" for d in v["depth"]))
    print("Roster holes:")
    for h in r["waivers"]["holes"] or [{"week": "-", "position": "none", "options": []}]:
        opts = ", ".join(o["player_name"] for o in h["options"])
        print(f"  week {h['week']} {h['position']}: {opts}")
    print(f"Moves (expert ROS ranks from {v['ros_scraped']}):")
    for m in v["moves"] or [None]:
        print(f"  {move_text(m)}" if m else "  none")
    if v["consistency"]:
        print("  dropped as inconsistent: " + "; ".join(v["consistency"]))
    print("Droppable on your roster: " + (", ".join(f"{p['player_name']} ({p['ros_label']})" for p in v["audit"]
                                                    if p["tier"] == "droppable") or "none"))
    print("Watch list: " + (", ".join(w["player_name"] for w in v["watch"]) or "none"))

    dr = r["drops"]
    if dr["compared_to"] is None:
        print("\nDrop monitor: no earlier roster snapshot yet (run `python extract.py --only rosters` daily).")
    else:
        alerts = [d for d in dr["dropped"] if d["alert"]]
        print(f"\nDrop monitor vs {dr['compared_to']}: {len(dr['dropped'])} dropped, {len(alerts)} worth a look")
        for d in alerts:
            print(f"  {d['player_name']} ({d['position']}) dropped by team {d['from_team_id']}, xFP {d['xfp_recent']}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config()
    out_dir = ROOT / cfg["extract"]["output_dir"]
    run_date = sys.argv[1] if len(sys.argv) > 1 else run_dates(out_dir, "upcoming-lineups")[-1]
    result = analyze(out_dir, run_date, cfg, datetime.now())
    path = out_dir / f"{run_date}-analysis.json"
    path.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    print(f"Wrote {path.name} and {run_date}-analysis-waiver-candidates.csv")
    print_summary(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
