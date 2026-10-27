"""One scheduled run: refresh data, analyze, and email whichever reports this job calls for.

Usage:
    python pipeline.py --job morning            # daily: drop alert if any; Tuesdays also waivers
    python pipeline.py --job lineup             # Thursday and Saturday lineup email
    python pipeline.py --job sunday             # lineup email only if it changed since the last one
    python pipeline.py --job manual --reports lineup waivers drops
    add --dry-run to save .eml files instead of sending

State that must survive between runs (roster snapshots for the drop monitor, the last lineup
email's fingerprint) lives in state/, which GitHub Actions carries over with actions/cache.
"""

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from html import escape as e

from extract import ROOT, load_config
from notify import send

STATE = ROOT / "state"
SNAPSHOTS = STATE / "rosters"
FINGERPRINT = STATE / "last-lineup.txt"
SEASON_OVER = STATE / "season-over.txt"  # the "season complete" email was sent
KEEP_SNAPSHOT_DAYS = 21


def run(*args: str) -> None:
    print(f"\n$ python {' '.join(args)}", flush=True)
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)


def restore_snapshots(out_dir: Path) -> None:
    """Put earlier roster snapshots where the drop monitor looks for them."""
    for f in SNAPSHOTS.glob("*-rosters.csv"):
        if not (out_dir / f.name).exists():
            shutil.copy2(f, out_dir / f.name)


def save_snapshot(out_dir: Path, run_date: str) -> None:
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_dir / f"{run_date}-rosters.csv", SNAPSHOTS / f"{run_date}-rosters.csv")
    cutoff = (date.fromisoformat(run_date) - timedelta(days=KEEP_SNAPSHOT_DAYS)).isoformat()
    for f in SNAPSHOTS.glob("*-rosters.csv"):
        if f.name[:10] < cutoff:
            f.unlink()


def league_info(out_dir: Path, run_date: str) -> dict:
    with (out_dir / f"{run_date}-league-info.csv").open(encoding="utf-8-sig", newline="") as f:
        return {row["setting"]: row["value"] for row in csv.DictReader(f)}


def is_season_over(info: dict) -> bool:
    return info.get("season_complete") == "True"


def season_over_html(info: dict) -> str:
    from report import page, p, MUTED
    body = (p(f"The {e(info['season'])} fantasy season is complete, so the scheduled reports have "
              f"turned themselves off. Nothing else will be sent.") +
            p("To start them again next season:", margin="16px 0 6px") +
            p("1. In <b>config.toml</b>, change <b>season</b> to the new year and push.", margin="0 0 4px") +
            p("2. On GitHub: Actions &rarr; Fantasy reports &rarr; <b>Enable workflow</b>.", margin="0 0 4px") +
            p("3. Delete the GitHub Actions cache named <b>state-&hellip;</b> (Actions &rarr; Caches) "
              "so last season's rosters aren't compared with the new ones.", MUTED, 13, margin="0 0 4px"))
    return page("Season complete", info["league_name"], body)


def github_output(name: str, value: str) -> None:
    """Pass a value to later workflow steps (no-op outside GitHub Actions)."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def lineup_fingerprint(r: dict) -> str:
    """What the lineup email would tell you to do; changes when the advice changes."""
    lu = r["lineup"]
    key = {
        "changes": [(c["name"], c["slot"]) for c in lu["changes"]["start"]] + [c["name"] for c in lu["changes"]["bench"]],
        "attention": sorted((d["slot"], d["starter"]["name"], d["lean"], d["starter"].get("availability"),
                             d["starter"].get("injury_news")) for d in lu["decisions"] if d["needs_attention"]),
        "holes": [(h["week"], h["position"]) for h in r["waivers"]["holes"] if h["week"] == r["week"]],
    }
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


def subject(kind: str, r: dict) -> str:
    lu, w = r["lineup"], r["waivers"]
    if kind == "lineup":
        todo = len(lu["changes"]["start"]) + sum(1 for d in lu["decisions"] if d["needs_attention"])
        return f"Week {r['week']} lineup: {todo} to review, {lu['win_probability']:.0%} to win"
    if kind == "waivers":
        holes = ", ".join(sorted({h["position"] for h in w["holes"] if h["week"] == r["week"]}))
        return f"Week {r['week']} waivers: {len(w['hidden'])} hidden-value adds" + (f", need {holes}" if holes else "")
    names = ", ".join(d["player_name"] for d in r["drops"]["dropped"] if d["alert"])
    return f"Drop alert: {names}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--job", required=True, choices=["morning", "lineup", "sunday", "manual"])
    parser.add_argument("--reports", nargs="+", choices=["lineup", "waivers", "drops"], default=["lineup"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    out_dir = ROOT / cfg["extract"]["output_dir"]
    out_dir.mkdir(exist_ok=True)
    run_date = date.today().isoformat()
    weekday = datetime.now(ZoneInfo("America/New_York")).strftime("%a")

    # Cheap check first: once the fantasy season is over, say so once and stop.
    run("extract.py", "--only", "league-info")
    info = league_info(out_dir, run_date)
    if is_season_over(info):
        print(f"\nSeason complete (scoring period past {info['final_scoring_period']}).")
        if not SEASON_OVER.exists():
            print("season over: " + send(f"{info['league_name']}: season complete, reports paused",
                                         season_over_html(info), [], out_dir / f"{run_date}-email-season-over.eml",
                                         args.dry_run))
            if not args.dry_run:
                STATE.mkdir(exist_ok=True)
                SEASON_OVER.write_text(run_date)
        github_output("season_over", "true")
        return 0

    restore_snapshots(out_dir)
    run("extract.py")
    run("extract_nflverse.py")
    run("validate.py")
    save_snapshot(out_dir, run_date)
    run("analyze.py", run_date)
    r = json.loads((out_dir / f"{run_date}-analysis.json").read_text(encoding="utf-8"))

    wanted = {
        "morning": ["drops"] + (["waivers"] if weekday == "Tue" else []),
        "lineup": ["lineup"], "sunday": ["lineup"], "manual": args.reports,
    }[args.job]
    print(f"\nJob {args.job} ({weekday}): reports {wanted}")

    for kind in wanted:
        alerts = [d for d in r["drops"]["dropped"] if d["alert"]]
        if kind == "drops" and args.job != "manual" and not alerts:
            print("drops: nothing worth an alert")
            continue
        if kind == "lineup" and args.job == "sunday":
            fp = lineup_fingerprint(r)
            if FINGERPRINT.exists() and FINGERPRINT.read_text().strip() == fp:
                print("lineup: unchanged since the last lineup email, not sending")
                continue
        run("report.py", "--type", kind, "--date", run_date)
        html = (out_dir / f"{run_date}-report-{kind}.html").read_text(encoding="utf-8")
        attach = [out_dir / f"{run_date}-analysis-waiver-candidates.csv"] if kind == "waivers" else []
        title = subject(kind, r) if kind != "drops" or alerts else "Drop watch: no valuable drops"
        outcome = send(title, html, attach, out_dir / f"{run_date}-email-{kind}.eml", args.dry_run)
        print(f"{kind}: {outcome}")
        if kind == "lineup" and outcome.startswith("sent"):
            STATE.mkdir(exist_ok=True)
            FINGERPRINT.write_text(lineup_fingerprint(r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
