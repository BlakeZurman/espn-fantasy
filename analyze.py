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

from analytics import accuracy, availability, drops, lineup, value, waivers
from analytics.data import load_run, load_snapshot, run_dates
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
    holes = waivers.roster_holes(data["rosters"], data["roster-slots"], team_id, current_week, avail=avail)
    cands = waivers.candidates(data, usage, team_id, a_cfg["low_owned_pct"], avail)
    short = waivers.shortlist(cands, holes, a_cfg["waiver_top_n"])
    val = value.evaluate(data, avail, usage, team_id, a_cfg, lineup.starting_slots(data["roster-slots"]))
    # Room for this week's hole pickups: never drop a starter or the backup for a questionable one.
    keep = {d["starter"]["player_id"] for d in review["decisions"]} | {
        d["alternative"]["player_id"] for d in review["decisions"]
        if d["alternative"] and d["starter"].get("availability") == "uncertain"}
    # ...nor a bench player whose drop would open a new hole in the next few weeks (byes, injuries).
    hole_key = lambda hs: {(h["week"], h["position"], h["have"]) for h in hs}
    for p in data["rosters"].filter((pl.col("team_id") == team_id) & (pl.col("lineup_slot") == "BE")).iter_rows(named=True):
        without = data["rosters"].filter(pl.col("player_id") != p["player_id"])
        if hole_key(waivers.roster_holes(without, data["roster-slots"], team_id, current_week, avail=avail)) - hole_key(holes):
            keep.add(p["player_id"])
    slot_counts = dict(zip(data["roster-slots"]["slot"], data["roster-slots"]["count"]))
    val["spares"] = value.spare_streamers(val["audit"], slot_counts, keep)
    val["make_room"] = value.make_room(
        val["audit"], [h for h in short["hole_fills"] if h["week"] == current_week],
        slot_counts, keep, val["upgrades"],
        value.min_keep_from_slots(lineup.starting_slots(data["roster-slots"])),
        {"my_mean": review["my_projected"], "my_var": review["my_variance"],
         "opp_mean": review["opponent_projected"], "opp_var": review["opponent_variance"],
         "err_sd": dict(zip(acc["position"], acc["error_sd"]))}, val["spares"])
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
        "league": info, "week": current_week, "team_id": team_id,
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


def print_summary(r: dict) -> None:
    lu = r["lineup"]
    print(f"\nWeek {r['week']} lineup: projected {lu['my_projected']} vs {lu['opponent_projected']} "
          f"(win probability {lu['win_probability']:.0%})")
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

    print("\nRoster holes:")
    for h in r["waivers"]["holes"] or [{"week": "-", "position": "none", "options": []}]:
        opts = ", ".join(o["player_name"] for o in h["options"])
        print(f"  week {h['week']} {h['position']}: {opts}")
    for s in r["value"].get("spares", []):
        print(f"  drop spare {s['position']} {s['player_name']} ({s['ros_label']})")
    for m in r["value"].get("make_room", []):
        how = (f"drop {m['drop']['player_name']} ({m['drop']['ros_label']}, {m['drop']['tier']})" if m["drop"]
               else f"move {m['ir_move']['player_name']} to IR" if m["ir_move"] else m["room"] or "no safe drop")
        print(f"  make room for {m['add']['player_name'] if m['add'] else '-'}: {how}; "
              f"win {m['win_before']:.0%} -> {(m['win_after'] or 0):.0%}{'' if m['worth_it'] else ' (optional)'}")
    v = r["value"]
    print(f"Upgrades (expert ROS ranks from {v['ros_scraped']}):")
    for u in v["upgrades"] or [None]:
        print(f"  add {u['add']['player_name']} ({u['add_label']}), drop {u['drop']['player_name']} ({u['drop_label']})"
              if u else "  none: no free agent beats your bench")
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
