"""One scheduled run: refresh data, analyze and rebuild the web pages. Nothing is emailed
(email was turned off on 2026-12-20; see docs/DECISIONS.md).

Usage:
    python pipeline.py                 # same as --job refresh: rebuild the site
    add --dry-run to keep the research step offline

The site is written to output/site/; the GitHub workflow pushes that folder to the public
site repo. State that must survive between runs (roster snapshots for the drop monitor)
lives in state/, which GitHub Actions carries over with actions/cache.
"""

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import report
import research
import website
from extract import ROOT, load_config

STATE = ROOT / "state"
SNAPSHOTS = STATE / "rosters"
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


def github_output(name: str, value: str) -> None:
    """Pass a value to later workflow steps (no-op outside GitHub Actions)."""
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--job", choices=["refresh"], default="refresh")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    out_dir = ROOT / cfg["extract"]["output_dir"]
    site_dir = out_dir / "site"
    out_dir.mkdir(exist_ok=True)
    run_date = date.today().isoformat()

    # Cheap check first: once the fantasy season is over, show it on the site and stop.
    run("extract.py", "--only", "league-info")
    info = league_info(out_dir, run_date)
    if is_season_over(info):
        print(f"\nSeason complete (scoring period past {info['final_scoring_period']}).")
        website.build_season_over(info, site_dir)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
