"""Build the web pages from the latest real analysis (no network; skipped without data)."""

from datetime import datetime

import pytest

from analytics.data import run_dates
from analyze import analyze
from extract import ROOT, load_config
import website

CFG = load_config()
OUT = ROOT / CFG["extract"]["output_dir"]
DATES = run_dates(OUT, "upcoming-lineups") if OUT.exists() else []


@pytest.mark.skipif(not DATES, reason="no extract in output/")
def test_site_pages_link_to_each_other_and_block_indexing(tmp_path):
    r = analyze(OUT, DATES[-1], CFG, datetime(2026, 1, 1))
    pages = website.build(r, tmp_path, {})
    assert {p.name for p in pages} == {"index.html", "waivers.html", "drops.html"}
    for page in pages:
        html = page.read_text(encoding="utf-8")
        assert 'name="robots" content="noindex,nofollow"' in html
        assert all(f'href="{href}"' in html for href, _ in website.TABS)
    assert (tmp_path / "robots.txt").read_text().startswith("User-agent: *")
    assert (tmp_path / ".nojekyll").exists()


def test_season_over_site(tmp_path):
    website.build_season_over({"season": "2026", "league_name": "The Boys V2.0"}, tmp_path)
    assert "season is complete" in (tmp_path / "index.html").read_text(encoding="utf-8")
