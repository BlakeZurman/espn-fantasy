"""One scheduled run: refresh data, analyze, rebuild the web pages, and send any emails.

Usage:
    python pipeline.py --job refresh            # scheduled: rebuild the site; email only new upgrades
    python pipeline.py --job manual --reports lineup waivers drops   # rebuild the site and email these
    add --dry-run to save .eml files instead of sending

The site is written to output/site/; the GitHub workflow pushes that folder to the public
site repo. State that must survive between runs (roster snapshots for the drop monitor, upgrade
alerts already sent) lives in state/, which GitHub Actions carries over with actions/cache.
"""

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from html import escape as e
from pathlib import Path

import report
import research
import website
from extract import ROOT, load_config
from notify import send

STATE = ROOT / "state"
SNAPSHOTS = STATE / "rosters"
ALERTED = STATE / "alerted-upgrades.txt"  # upgrades already emailed, one "add_id:drop_id" per line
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


def upgrade_key(u: dict) -> str:
    return f"{u['add']['player_id']}:{u['drop']['player_id']}"


def new_upgrade_alerts(r: dict) -> list[dict]:
    """Upgrades not emailed yet. The site refreshes several times a day, so each add/drop pair
    is emailed once; a different drop for the same free agent counts as new advice."""
    seen = set(ALERTED.read_text().split()) if ALERTED.exists() else set()
    return [u for u in r["value"]["upgrades"] if upgrade_key(u) not in seen]


def remember_alerts(alerts: list[dict]) -> None:
    STATE.mkdir(exist_ok=True)
    lines = (ALERTED.read_text().split() if ALERTED.exists() else [])
    lines += [upgrade_key(u) for u in alerts]
    ALERTED.write_text("\n".join(lines[-500:]) + "\n")


def subject(kind: str, r: dict) -> str:
    lu, w = r["lineup"], r["waivers"]
    if kind == "lineup":
        todo = len(lu["changes"]["start"]) + sum(1 for d in lu["decisions"] if d["needs_attention"])
        ph = r.get("phase") or {}
        if lu["win_probability"] is None:  # playoff bye or no game: no matchup to win
            return (f"Week {r['week']} lineup: playoff bye, moves for week {ph.get('target_week')}" if ph.get("bye")
                    else f"Week {r['week']} lineup: no game this week")
        return f"Week {r['week']} lineup: {todo} to review, {lu['win_probability']:.0%} to win"
    if kind == "waivers":
        week = (r.get("phase") or {}).get("target_week", r["week"])  # next week on a playoff bye
        holes = ", ".join(sorted({h["position"] for h in w["holes"] if h["week"] == week}))
        return f"Week {r['week']} waivers: {len(w['hidden'])} hidden-value adds" + (f", need {holes}" if holes else "")
    alerts = [d for d in r["drops"]["dropped"] if d["alert"]]
    if not alerts:
        return "Drop watch: no drops that beat your bench"
    return "Drop alert: " + ", ".join(d["player_name"] for d in alerts)


def upgrade_subject(alerts: list[dict]) -> str:
    u = alerts[0]
    more = f" (+{len(alerts) - 1} more)" if len(alerts) > 1 else ""
    return f"Waiver upgrade: add {u['add']['player_name']} ({u['add_label']}), drop {u['drop']['player_name']}{more}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--job", required=True, choices=["refresh", "manual"])
    parser.add_argument("--reports", nargs="*", choices=["lineup", "waivers", "drops"], default=[])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    out_dir = ROOT / cfg["extract"]["output_dir"]
    site_dir = out_dir / "site"
    out_dir.mkdir(exist_ok=True)
    run_date = date.today().isoformat()

    # Cheap check first: once the fantasy season is over, say so once and stop.
    run("extract.py", "--only", "league-info")
    info = league_info(out_dir, run_date)
    if is_season_over(info):
        print(f"\nSeason complete (scoring period past {info['final_scoring_period']}).")
        website.build_season_over(info, site_dir)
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

    # Evidence only: research never changes the lineup or moves, and any failure leaves it out.
    try:
        r["research"] = research.run(r, cfg, STATE, datetime.now(), offline=args.dry_run)
    except Exception as exc:
        print(f"research: skipped ({type(exc).__name__}: {exc})")
        r["research"] = {}
    fa_news = report.fetch_free_agent_news(r, cfg)
    pages = website.build(r, site_dir, fa_news)
    print(f"\nSite: wrote {', '.join(p.name for p in pages)} to {site_dir}")

    if args.job == "refresh":
        alerts = new_upgrade_alerts(r)
        if not alerts:
            print("upgrades: nothing new")
            return 0
        outcome = send(upgrade_subject(alerts), report.waivers_html(r, fa_news), [],
                       out_dir / f"{run_date}-email-upgrade.eml", args.dry_run)
        print(f"upgrades: {outcome}")
        if outcome.startswith("sent"):
            remember_alerts(alerts)
        return 0

    renderers = {"lineup": lambda: report.lineup_html(r), "waivers": lambda: report.waivers_html(r, fa_news),
                 "drops": lambda: report.drops_html(r)}
    for kind in args.reports:
        attach = [out_dir / f"{run_date}-analysis-waiver-candidates.csv"] if kind == "waivers" else []
        outcome = send(subject(kind, r), renderers[kind](), attach, out_dir / f"{run_date}-email-{kind}.eml", args.dry_run)
        print(f"{kind}: {outcome}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
