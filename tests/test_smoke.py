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
    assert 0 <= lu["win_probability"] <= 1
    assert all(d["starter"]["name"] for d in lu["decisions"])
    for c in r["waivers"]["hidden"]:
        assert c["hidden_value"] and not c["injury_status"] in ("OUT", "INJURY_RESERVE")
