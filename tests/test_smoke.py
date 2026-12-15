"""End-to-end check on the latest real extract in output/ (skipped when there is none)."""

from datetime import datetime

import pytest

from analytics.data import run_dates
from analyze import analyze
from extract import ROOT, load_config

CFG = load_config()
OUT = ROOT / CFG["extract"]["output_dir"]
DATES = run_dates(OUT, "upcoming-lineups") if OUT.exists() else []


@pytest.mark.skipif(not DATES, reason="no extract in output/")
def test_analyze_latest_run():
    r = analyze(OUT, DATES[-1], CFG, datetime(2026, 1, 1))
    lu = r["lineup"]
    assert lu["decisions"], "expected a decision per starting slot"
    assert lu["win_probability"] is None or 0 <= lu["win_probability"] <= 1
    assert r["value"]["consistency"] == []
    assert all(d["starter"]["name"] for d in lu["decisions"])
    for c in r["waivers"]["hidden"]:
        assert c["hidden_value"] and not c["unavailable"]


@pytest.mark.skipif("2026-12-15" not in DATES, reason="2026-12-15 extract not in output/")
def test_regression_2026_12_15_hill_is_not_dropped_on_the_playoff_bye():
    """The run that prompted the roster-logic rewrite (docs/2026-12-15-roster-logic-and-research-agent.md)."""
    r = analyze(OUT, "2026-12-15", CFG, datetime(2026, 12, 15, 9))
    assert r["phase"]["bye"] and r["phase"]["target_week"] == 16
    dropped = {m["drop"]["player_name"] for m in r["value"]["moves"] if m.get("drop")}
    assert "Justice Hill" not in dropped and not any(m["drop"]["position"] == "RB"
                                                     for m in r["value"]["moves"] if m.get("drop"))
    backups = [d["alternative"]["player_id"] for d in r["lineup"]["decisions"]
               if d["alternative"] and d["starter"].get("availability") == "uncertain"]
    assert len(backups) == len(set(backups))  # each questionable starter has his own backup
    assert r["value"]["consistency"] == []

