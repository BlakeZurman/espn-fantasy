"""Validate an extract run: score reconciliation, scoring summary, data-quality report.

Usage: python validate.py [YYYY-MM-DD]   (defaults to the latest run in output_dir)
"""

import csv
import sys
from collections import Counter
from pathlib import Path

from extract import KEYS as ESPN_KEYS, ROOT, load_config
from extract_nflverse import KEYS as NFL_KEYS

KEYS = {**ESPN_KEYS, **NFL_KEYS}
NFLVERSE_POSITIONS = {"QB", "RB", "WR", "TE"}  # K and D/ST have no nflverse usage data

TOLERANCE = 0.01
RECEPTION_STAT_ID = 53  # "Each reception" in SETTINGS_SCORING_FORMAT_MAP


def num(v):
    return float(v) if v not in ("", None) else None


def load(out_dir: Path, run_date: str, name: str) -> list | None:
    path = out_dir / f"{run_date}-{name}.csv"
    if not path.exists():
        return None
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def latest_run_date(out_dir: Path) -> str:
    dates = sorted(p.name[:10] for p in out_dir.glob("????-??-??-matchups.csv"))
    if not dates:
        sys.exit(f"No extracts found in {out_dir}; run extract.py first")
    return dates[-1]


def team_week_score(matchups: list, team_id: str, week: str):
    for m in matchups:
        if m["week"] == week and team_id in (m["home_team_id"], m["away_team_id"]):
            return num(m["home_score"] if m["home_team_id"] == team_id else m["away_score"])
    return None


def starter_sum(player_weeks: list, team_id: str, week: str) -> tuple[list, float]:
    starters = [r for r in player_weeks
                if r["week"] == week and r["team_id"] == team_id and r["is_starter"] == "True"]
    return starters, round(sum(num(r["actual_points"]) or 0 for r in starters), 2)


def reconcile(data: dict, my_team: str):
    print("\n=== 1. Score reconciliation ===")
    pw, mu = data["player-weeks"], data["matchups"]
    weeks = sorted({r["week"] for r in mu}, key=int)
    if not weeks:
        print("No completed weeks in extract.")
        return
    week = weeks[-1]
    starters, total = starter_sum(pw, my_team, week)
    box = team_week_score(mu, my_team, week)
    print(f"Team {my_team}, week {week}: starters sum = {total}, box score total = {box}, "
          f"{'MATCH' if box is not None and abs(total - box) <= TOLERANCE else 'MISMATCH'}")
    for r in sorted(starters, key=lambda r: r["lineup_slot"]):
        print(f"   {r['lineup_slot']:<9} {r['player_name']:<28} {r['actual_points'] or '(null)':>7}  {r['week_status']}")

    mismatches = []
    for m in mu:
        for tid in (m["home_team_id"], m["away_team_id"]):
            if tid:
                _, s = starter_sum(pw, tid, m["week"])
                b = team_week_score(mu, tid, m["week"])
                if b is None or abs(s - b) > TOLERANCE:
                    mismatches.append((m["week"], tid, s, b))
    print(f"All team-weeks checked: {sum(1 for m in mu for t in (m['home_team_id'], m['away_team_id']) if t)}, "
          f"mismatches: {len(mismatches)} {mismatches[:10]}")


def scoring_summary(data: dict):
    print("\n=== 2. Scoring settings ===")
    info = {r["setting"]: r["value"] for r in data["league-info"]}
    print(f"{info['league_name']} | {info['scoring_type']} | {info['team_count']} teams")
    rules = data["scoring-rules"]
    rec = [r for r in rules if r["stat_id"] == str(RECEPTION_STAT_ID) and r["applies_to_slot"] == "ALL"]
    rec_pts = num(rec[0]["points"]) if rec else 0.0
    ppr = {0.0: "Standard (no PPR)", 0.5: "Half PPR", 1.0: "Full PPR"}.get(rec_pts, f"Custom ({rec_pts} per reception)")
    print(f"Reception scoring: {ppr}")
    for r in sorted(rules, key=lambda r: (r["applies_to_slot"] != "ALL", int(r["stat_id"]))):
        scope = "" if r["applies_to_slot"] == "ALL" else f"  [{r['applies_to_slot']} only]"
        print(f"   {num(r['points']):+7.2f}  {r['stat_label'] or '(unmapped)'}  (stat {r['stat_id']}){scope}")
    slots = [f"{r['slot']}={r['count']}" for r in data["roster-slots"] if r["count"] != "0"]
    print("Roster slots: " + ", ".join(slots))


def data_quality(data: dict):
    print("\n=== 3. Data-quality issues ===")
    missing = [name for name in KEYS if data[name] is None]
    if missing:
        print(f"Files not present for this run: {missing}")
    for name, key in KEYS.items():
        if data[name] is None:
            continue
        dupes = [k for k, n in Counter(tuple(r[c] for c in key) for r in data[name]).items() if n > 1]
        if dupes:
            print(f"Duplicate keys in {name} on {key}: {len(dupes)}, e.g. {dupes[:5]}")

    unmapped_rules = [r["stat_id"] for r in data["scoring-rules"] if r["stat_mapped"] != "True"]
    print(f"Scoring rules with unmapped stat IDs: {unmapped_rules or 'none'}")
    unmapped_player = Counter(s for r in data["player-weeks"] if r["unmapped_stat_ids"]
                              for s in r["unmapped_stat_ids"].split("|"))
    print(f"Unmapped stat IDs in player breakdowns (id: rows): {dict(unmapped_player) or 'none'}")

    for name in ("rosters", "free-agents", "player-weeks"):
        rows = data[name]
        nulls = {c: sum(1 for r in rows if r[c] == "") for c in ("position", "nfl_team", "bye_week") if c in rows[0]}
        print(f"{name}: {len(rows)} rows, null counts {nulls}")

    pw = data["player-weeks"]
    print(f"player-weeks projection_missing: {sum(r['projection_missing'] == 'True' for r in pw)}, "
          f"actual_missing: {sum(r['actual_missing'] == 'True' for r in pw)}")
    print(f"player-weeks week_status: {dict(Counter(r['week_status'] for r in pw))}")
    fa = data["free-agents"]
    print(f"free-agents projection_missing: {sum(r['projection_missing'] == 'True' for r in fa)} of {len(fa)}")
    bye_matchups = [r["week"] for r in data["matchups"] if not r["away_team_id"]]
    print(f"Matchups with no away team (fantasy byes): {bye_matchups or 'none'}")

    if data["free-agent-weeks"]:
        faw = data["free-agent-weeks"]
        print(f"free-agent-weeks week_status: {dict(Counter(r['week_status'] for r in faw))}, "
              f"cards not found: {sum(r['card_found'] != 'True' for r in faw)}")
    if data["upcoming-lineups"]:
        up = data["upcoming-lineups"]
        print(f"upcoming-lineups: {len(up)} rows, projection_missing: "
              f"{sum(r['projection_missing'] == 'True' for r in up)}, on_bye: {sum(r['on_bye'] == 'True' for r in up)}, "
              f"no opponent rank (non-bye): {sum(r['opponent_pos_rank'] == '' and r['on_bye'] != 'True' for r in up)}")
    crosswalk(data)


def crosswalk(data: dict):
    """How many ESPN QB/RB/WR/TE players can be joined to nflverse usage data."""
    if not data["nfl-player-ids"]:
        return
    known = {r["espn_id"] for r in data["nfl-player-ids"] if r["espn_id"]}
    with_usage = {r["espn_id"] for r in data["nfl-stats"] or [] if r["espn_id"]}
    for name in ("rosters", "free-agents"):
        players = {(r["player_id"], r["player_name"]) for r in data[name] if r["position"] in NFLVERSE_POSITIONS}
        unmatched = sorted(n for pid, n in players if pid not in known)
        no_usage = sum(1 for pid, _ in players if pid in known and pid not in with_usage)
        print(f"{name}: {len(players)} QB/RB/WR/TE, not in nflverse ID map: {len(unmatched)} {unmatched[:8]}, "
              f"mapped but no 2026 stat rows: {no_usage}")


def main() -> int:
    cfg = load_config()
    out_dir = ROOT / cfg["extract"]["output_dir"]
    run_date = sys.argv[1] if len(sys.argv) > 1 else latest_run_date(out_dir)
    print(f"Validating run {run_date} in {out_dir}")
    data = {name: load(out_dir, run_date, name) for name in KEYS}
    reconcile(data, str(cfg["league"]["my_team_id"]))
    scoring_summary(data)
    data_quality(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
