"""Build the public web version of the reports (served by GitHub Pages) from analysis.json.

Writes a folder of static pages that pipeline.py / the GitHub workflow pushes to the public
site repo:

    index.html     lineup
    waivers.html   waivers
    drops.html     league drop watch
    robots.txt     asks search engines not to crawl
    .nojekyll      tells GitHub Pages to serve the files as-is
"""

from pathlib import Path

from report import BG, CARD, FAINT, INK, drops_html, e, lineup_html, page, p, waivers_html

TABS = [("index.html", "Lineup"), ("waivers.html", "Waivers"), ("drops.html", "Drops")]


def nav(active: str) -> str:
    """iOS-style segmented control linking the three pages."""
    cells = "".join(
        f'<td style="width:33%;text-align:center;padding:2px">'
        f'<a href="{href}" style="display:block;padding:7px 10px;border-radius:9px;text-decoration:none;'
        f'font-size:14px;font-weight:600;'
        + (f'background:{CARD};color:{INK};box-shadow:0 1px 3px rgba(0,0,0,0.12)' if href == active
           else f'color:{FAINT}')
        + f'">{e(label)}</a></td>'
        for href, label in TABS)
    return (f'<table role="presentation" style="width:100%;border-collapse:separate;border-spacing:0;'
            f'background:#e3e3e8;border-radius:11px;padding:2px;margin:0 0 18px"><tr>{cells}</tr></table>')


def write_static(site_dir: Path) -> None:
    (site_dir / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    (site_dir / ".nojekyll").write_text("", encoding="utf-8")


def build(r: dict, site_dir: Path, free_agent_news: dict) -> list[Path]:
    """Render every page from one analysis result."""
    site_dir.mkdir(parents=True, exist_ok=True)
    pages = {
        "index.html": lineup_html(r, nav=nav("index.html"), web=True),
        "waivers.html": waivers_html(r, free_agent_news, nav=nav("waivers.html"), web=True),
        "drops.html": drops_html(r, nav=nav("drops.html"), web=True),
    }
    for name, html in pages.items():
        (site_dir / name).write_text(html, encoding="utf-8")
    write_static(site_dir)
    return [site_dir / name for name in pages]


def build_season_over(info: dict, site_dir: Path) -> None:
    """After the final week every page says the season is over."""
    site_dir.mkdir(parents=True, exist_ok=True)
    body = (p(f"The {e(info['season'])} fantasy season is complete, so this page has stopped updating.") +
            p("It comes back when the reports are re-enabled next season.", margin="0"))
    html = page("Season complete", info["league_name"], body, web=True)
    for name, _ in TABS:
        (site_dir / name).write_text(html, encoding="utf-8")
    write_static(site_dir)
