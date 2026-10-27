"""Render analysis.json as a phone-readable HTML email.

Usage:
    python report.py --type lineup|waivers|drops [--date YYYY-MM-DD] [--no-news]

Writes output/<date>-report-<type>.html. HTML is email-safe: inline styles, tables for
layout, no scripts or external assets. The waivers report fetches ESPN news and TD odds for
the shortlisted free agents unless --no-news is given (one ESPN call per player).
"""

import argparse
import json
import sys
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")

from extract import ROOT, load_config

# Palette: neutral text, one accent, status colors used only for flags.
INK, MUTED, LINE, BG, CARD = "#1f2328", "#59636e", "#d8dee4", "#f6f8fa", "#ffffff"
ACCENT, WARN, BAD, GOOD = "#0b5cad", "#9a6700", "#b42318", "#1a7f37"
FONT = "-apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


# ---------- small HTML helpers ----------

def e(value) -> str:
    return escape("" if value is None else str(value))


def num(value, digits=1, suffix="") -> str:
    return "-" if value is None else f"{value:.{digits}f}{suffix}"


def pct(value, digits=0) -> str:
    return "-" if value is None else f"{value * 100:.{digits}f}%"


def signed_pct(value) -> str:
    return "-" if value is None else f"{value * 100:+.0f} pts"


def p(text, color=INK, size=15, weight=400, margin="0 0 8px") -> str:
    return f'<p style="margin:{margin};color:{color};font-size:{size}px;font-weight:{weight};line-height:1.45">{text}</p>'


def h2(text) -> str:
    return (f'<h2 style="margin:28px 0 10px;font-size:17px;color:{INK};border-bottom:1px solid {LINE};'
            f'padding-bottom:6px">{e(text)}</h2>')


def box(inner, border=LINE, bg=CARD) -> str:
    return (f'<div style="border:1px solid {border};border-left:4px solid {border};border-radius:6px;'
            f'background:{bg};padding:12px 14px;margin:0 0 12px">{inner}</div>')


def table(headers, rows, align=None) -> str:
    align = align or ["left"] * len(headers)
    th = "".join(f'<th style="text-align:{a};padding:6px 6px;border-bottom:1px solid {LINE};color:{MUTED};'
                 f'font-size:12px;font-weight:600">{e(h)}</th>' for h, a in zip(headers, align))
    body = "".join(
        "<tr>" + "".join(f'<td style="text-align:{a};padding:6px 6px;border-bottom:1px solid {LINE};'
                         f'font-size:14px;color:{INK};vertical-align:top">{c}</td>' for c, a in zip(r, align)) + "</tr>"
        for r in rows)
    return f'<table role="presentation" style="width:100%;border-collapse:collapse;margin:0 0 12px">{th and "<tr>" + th + "</tr>"}{body}</table>'


def page(title, subtitle, body) -> str:
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>{e(title)}</title></head>
<body style="margin:0;padding:0;background:{BG};font-family:{FONT};color:{INK}">
<div style="max-width:640px;margin:0 auto;padding:16px">
<div style="background:{CARD};border:1px solid {LINE};border-radius:8px;padding:18px 16px">
<h1 style="margin:0 0 4px;font-size:21px;color:{INK}">{e(title)}</h1>
{p(e(subtitle), MUTED, 13, margin="0 0 4px")}
{body}
</div></div></body></html>"""


HEALTHY = (None, "ACTIVE", "NORMAL")  # ESPN uses NORMAL for D/ST


def eastern(ts: str | None) -> str:
    """'2026-10-26T21:39:14Z' -> 'Mon 5:39 PM ET'."""
    if not ts:
        return ""
    t = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(EASTERN)
    return t.strftime("%a %I:%M %p ET").replace(" 0", " ")


def status_tag(c) -> str:
    """Availability as a short colored tag; falls back to the ESPN injury tag."""
    a = c.get("availability")
    if a == "out":
        return f' <span style="color:{BAD}">(out)</span>'
    if a == "uncertain":
        return f' <span style="color:{WARN}">(uncertain)</span>'
    if a is None and c.get("injury_status") not in HEALTHY:
        return f' <span style="color:{BAD}">({e(c["injury_status"].lower())})</span>'
    return ""


# NFL team nicknames for ESPN's abbreviations (espn_api PRO_TEAM_MAP).
NFL_NICKNAMES = {
    "ARI": "Cardinals", "ATL": "Falcons", "BAL": "Ravens", "BUF": "Bills", "CAR": "Panthers",
    "CHI": "Bears", "CIN": "Bengals", "CLE": "Browns", "DAL": "Cowboys", "DEN": "Broncos",
    "DET": "Lions", "GB": "Packers", "HOU": "Texans", "IND": "Colts", "JAX": "Jaguars",
    "KC": "Chiefs", "LAC": "Chargers", "LAR": "Rams", "LV": "Raiders", "MIA": "Dolphins",
    "MIN": "Vikings", "NE": "Patriots", "NO": "Saints", "NYG": "Giants", "NYJ": "Jets",
    "PHI": "Eagles", "PIT": "Steelers", "SEA": "Seahawks", "SF": "49ers", "TB": "Buccaneers",
    "TEN": "Titans", "WSH": "Commanders",
}


def team(abbrev) -> str:
    """'PHI' -> 'Eagles' (unknown or missing values pass through)."""
    return NFL_NICKNAMES.get(abbrev, abbrev or "")


# ESPN's lineup order, and the names ESPN shows for flex slots.
SLOT_ORDER = ["QB", "TQB", "RB", "RB/WR", "WR", "WR/TE", "TE", "RB/WR/TE", "OP", "D/ST", "K", "P", "HC"]
SLOT_LABELS = {"RB/WR/TE": "FLEX", "OP": "OP"}


def slot_order(slot: str) -> int:
    return SLOT_ORDER.index(slot) if slot in SLOT_ORDER else len(SLOT_ORDER)


def slot_label(slot: str) -> str:
    return SLOT_LABELS.get(slot, slot)


def proj_text(value) -> str:
    return "0.0 (no role projected)" if value == 0 else num(value)


def matchup_text(card) -> str:
    if not card.get("opponent"):
        return "bye" if card.get("on_bye") else "-"
    rank, label = card.get("opponent_rank"), card.get("matchup")
    color = {"tough": BAD, "easy": GOOD}.get(label, MUTED)
    tag = f' <span style="color:{color}">({e(label)}, #{rank} of 32)</span>' if rank else ""
    return f"vs {e(team(card['opponent']))}{tag}"


def footer(r) -> str:
    # generated_at is local time where the pipeline ran (Eastern on GitHub Actions and this PC).
    when = datetime.fromisoformat(r["generated_at"]).strftime("%a %b %d, %I:%M %p").replace(" 0", " ")
    return p(f"Data pulled {e(when)} ET.", MUTED, 12, margin="24px 0 0")


# ---------- lineup report ----------

def player_column(c, highlight) -> str:
    if not c:
        return ""
    name = f"<b>{e(c['name'])}</b>" + (f' <span style="color:{ACCENT}">&#10003; lean</span>' if highlight else "")
    inj = ""
    if c.get("availability") in ("out", "uncertain"):
        color = BAD if c["availability"] == "out" else WARN
        inj = f'<br><span style="color:{color}">{e(c["availability"].title())}: {e(c.get("availability_reason"))}</span>'
    if c.get("injury_news"):
        inj += (f'<div style="margin-top:4px;font-size:12px;color:{INK}"><b>{e(eastern(c.get("injury_news_published")))}:</b> '
                f'{e(c["injury_news"])}</div>')
    lines = [
        ("Projection", f"{num(c.get('projected'))} <span style='color:{MUTED}'>(&plusmn;{num(c.get('espn_typical_miss'))})</span>"),
        ("Matchup", matchup_text(c)),
        ("Weekly swing (SD)", num(c.get("weekly_sd"))),
        ("Snap share, last 3", f"{pct(c.get('snap_pct_recent'))} <span style='color:{MUTED}'>({signed_pct(c.get('snap_pct_trend'))})</span>"),
        ("Targets / carries", f"{num(c.get('targets_recent'))} / {num(c.get('carries_recent'))}"),
        ("Expected vs actual pts", f"{num(c.get('xfp_recent'))} vs {num(c.get('fp_recent'))}"),
        ("Anytime TD (odds)", pct(c.get("anytime_td_prob"))),
    ]
    rows = "".join(f'<tr><td style="padding:2px 6px 2px 0;color:{MUTED};font-size:12px">{k}</td>'
                   f'<td style="padding:2px 0;font-size:13px;text-align:right">{v}</td></tr>' for k, v in lines)
    news = (f'<div style="margin-top:6px;font-size:12px;color:{MUTED}">{e(c["latest_news"])}</div>'
            if c.get("latest_news") and c.get("latest_news") != c.get("injury_news") else "")
    return (f'<div style="font-size:15px;margin-bottom:4px">{name}{inj}</div>'
            f'<div style="font-size:12px;color:{MUTED};margin-bottom:4px">{e(c.get("position"))} &middot; {e(team(c.get("nfl_team")))}</div>'
            f'<table role="presentation" style="width:100%;border-collapse:collapse">{rows}</table>{news}')


def decision_card(d) -> str:
    s, a = d["starter"], d["alternative"]
    lean_alt = a is not None and d["lean"] == a["name"]
    flags = "".join(p("&#9888; " + e(f), WARN, 14, 600, "0 0 4px") for f in d["flags"])
    cols = (f'<table role="presentation" style="width:100%;border-collapse:collapse;margin-top:8px"><tr>'
            f'<td style="width:50%;vertical-align:top;padding-right:8px">{player_column(s, not lean_alt)}</td>'
            f'<td style="width:50%;vertical-align:top;padding-left:8px;border-left:1px solid {LINE}">'
            f'{player_column(a, lean_alt) if a else p("No eligible bench player.", MUTED, 13)}</td></tr></table>')
    reasons = "".join(p("&rarr; " + e(x), INK, 14, margin="8px 0 0") for x in d["reasons"])
    return box(p(f"<b>{e(slot_label(d['slot']))}</b>", ACCENT, 13, margin="0 0 6px") + flags + cols + reasons, WARN)


def lineup_html(r) -> str:
    lu, teams = r["lineup"], r["teams"]
    opp = teams.get(str(lu["opponent_id"]), f"team {lu['opponent_id']}")
    body = p(f"You vs <b>{e(opp)}</b>: projected <b>{num(lu['my_projected'])}</b> to "
             f"{num(lu['opponent_projected'])}, about a <b>{pct(lu['win_probability'])}</b> chance to win "
             f"with the lineup below.", margin="10px 0 0")

    todo = []
    ch = lu["changes"]
    for b in ch["bench"]:
        why = f" ({e(b['reason'])})" if b["reason"] else ""
        todo.append(f"Bench <b>{e(b['name'])}</b>{why}")
    for s in ch["start"]:
        todo.append(f"Start <b>{e(s['name'])}</b> at {e(slot_label(s['slot']))} ({num(s['projected'])} projected)")
    for d in lu["decisions"]:
        s = d["starter"]
        if s.get("availability") == "uncertain":
            backup = f" Backup: {e(d['alternative']['name'])}." if d["alternative"] else ""
            news = f" Latest ({e(eastern(s.get('injury_news_published')))}): {e(s['injury_news'])}" if s.get("injury_news") else ""
            todo.append(f"Watch <b>{e(s['name'])}</b>: {e(s['availability_reason'])}.{news}{backup}")
    week_holes = [h for h in r["waivers"]["holes"] if h["week"] == r["week"]]
    for h in week_holes:
        opts = ", ".join(f"{e(o['player_name'])} ({e(team(o['nfl_team']))})" for o in h["options"]) or "none found"
        todo.append(f"No available {e(slot_label(h['position']))} this week. Pick up one of: {opts}")
    body += h2("Do this")
    body += box("".join(p("&bull; " + t, margin="0 0 6px") for t in todo) if todo
                else p("Nothing to change: your lineup matches the projections.", GOOD), ACCENT)

    attention = [d for d in lu["decisions"] if d["needs_attention"] and d["alternative"]]
    if attention:
        body += h2("Worth a closer look")
        body += "".join(decision_card(d) for d in attention)

    notes = [n for d in lu["decisions"] for n in d.get("notes", [])]
    if notes:
        body += h2("Close, but keep the higher projection")
        body += p("These are near coin flips on paper, but switching would lower your chance to win this matchup.",
                  MUTED, 13)
        body += "".join(p("&bull; " + e(n), margin="0 0 4px", size=14) for n in notes)

    rows = [[e(slot_label(d["slot"])), e(d["starter"]["name"]) + status_tag(d["starter"]),
             num(d["starter"]["projected"]), matchup_text(d["starter"])]
            for d in sorted(lu["decisions"], key=lambda d: (slot_order(d["slot"]), -(d["starter"]["projected"] or 0)))]
    body += h2("Starting lineup")
    body += table(["Slot", "Player", "Proj", "Matchup"], rows, ["left", "left", "right", "left"])
    return page(f"Week {r['week']} lineup", f"{r['league']['league_name']} · {teams.get(str(r['team_id']), '')}",
                body + footer(r))


# ---------- waivers report ----------

def why_hidden(c) -> list[str]:
    out = []
    if c["usage_beats_production"]:
        out.append(f"usage worth {num(c['xfp_recent'])} pts/game but scoring {num(c['fp_recent'])}")
    if c["rising_role"]:
        bits = []
        if (c.get("snap_pct_trend") or 0) >= 0.10:
            bits.append(f"snap share {signed_pct(c['snap_pct_trend'])}")
        if (c.get("target_share_trend") or 0) >= 0.05:
            bits.append(f"target share {signed_pct(c['target_share_trend'])}")
        out.append("growing role: " + ", ".join(bits) if bits else "growing role")
    if c["role_opening"]:
        out.append(f"teammate out: {c['out_teammates']}")
    return out


def waiver_card(c, extra, week) -> str:
    gain = c.get("gain_over_my_weakest")
    gain_txt = (f"{gain:+.1f} pts/game vs your weakest {e(c['position'])} "
                f"({e(c.get('my_weakest') or 'none')})") if gain is not None else ""
    news = extra.get(c["player_id"], {})
    td = f" &middot; anytime TD {pct(news['anytime_td_prob'])}" if news.get("anytime_td_prob") else ""
    lines = [
        p(f"<b>{e(c['player_name'])}</b> <span style='color:{MUTED}'>{e(c['position'])} &middot; "
          f"{e(team(c['nfl_team']))} &middot; {num(c['percent_owned'], 0)}% owned</span>", margin="0 0 4px"),
        "".join(p("&bull; " + e(w), INK, 14, margin="0 0 2px") for w in why_hidden(c)),
        p(f"Expected pts/game {num(c['xfp_recent'])} &middot; ESPN week proj {proj_text(c['projected_points_week'])} "
          f"&middot; {matchup_text({'opponent': c['opponent'], 'opponent_rank': c['opponent_pos_rank'], 'matchup': rank_label(c['opponent_pos_rank']), 'on_bye': c.get('bye_week') == week})}",
          MUTED, 13, margin="4px 0 2px"),
        p(gain_txt + td, MUTED, 13, margin="0 0 2px") if gain_txt or td else "",
        p(e(news["latest_news"]), MUTED, 12, margin="4px 0 0") if news.get("latest_news") else "",
    ]
    return box("".join(lines), GOOD if (gain or 0) > 0 else LINE)


def rank_label(rank):
    return None if rank is None else "tough" if rank <= 8 else "easy" if rank >= 25 else "neutral"


def waivers_html(r, extra) -> str:
    w = r["waivers"]
    body = ""
    if w["holes"]:
        body += h2("Roster holes")
        rows = []
        for h in w["holes"]:
            opts = ", ".join(f"{e(o['player_name'])} ({num(o['value'])})" for o in h["options"]) or "none found"
            rows.append([str(h["week"]), e(slot_label(h["position"])), f"{h['have']} of {h['need']}", opts])
        body += table(["Week", "Slot", "Available", "Best options (value)"], rows)

    body += h2("Hidden value")
    body += p("Low-owned players whose usage says more than their box scores: expected points ahead of "
              "actual, a growing role, or a starter ahead of them out. Sorted by gain over your weakest "
              "player at the position.", MUTED, 13)
    body += "".join(waiver_card(c, extra, r["week"]) for c in w["hidden"]) or p("None this week.", MUTED)

    body += h2("Best available by position")
    for pos, cands in w["by_position"].items():
        rows = [[e(c["player_name"]) + (" &#9733;" if c["hidden_value"] else ""), e(team(c["nfl_team"])),
                 num(c["percent_owned"], 0) + "%", num(c["value"]),
                 f"{c['gain_over_my_weakest']:+.1f}" if c["gain_over_my_weakest"] is not None else "-"]
                for c in cands]
        body += p(f"<b>{e(pos)}</b>", ACCENT, 14, margin="10px 0 4px")
        body += table(["Player", "Team", "Owned", "Value", "vs yours"], rows, ["left", "left", "right", "right", "right"])
    body += p("Value = expected points per game from recent usage (QB/RB/WR/TE) or ESPN's week projection "
              "(K, D/ST). &#9733; = hidden value.", MUTED, 12)
    return page(f"Week {r['week']} waivers", f"{r['league']['league_name']} · {r['teams'].get(str(r['team_id']), '')}",
                body + footer(r))


# ---------- drops report ----------

def drops_html(r) -> str:
    dr, teams = r["drops"], r["teams"]
    if dr["compared_to"] is None:
        body = p("No earlier roster snapshot to compare yet.", MUTED, margin="12px 0 0")
    else:
        alerts = [d for d in dr["dropped"] if d["alert"]]
        body = p(f"Rosters on {e(r['run_date'])} compared with {e(dr['compared_to'])}: "
                 f"{len(dr['dropped'])} dropped, {len(alerts)} worth a look.", margin="12px 0 0")
        for d in alerts:
            where = "on waivers / free agency" if d["in_free_agent_pool"] else "not on any roster"
            body += box(
                p(f"<b>{e(d['player_name'])}</b> <span style='color:{MUTED}'>{e(d['position'])} &middot; "
                  f"{e(team(d['nfl_team']))}</span>", margin="0 0 4px") +
                p(f"Dropped by {e(teams.get(str(d['from_team_id']), d['from_team_id']))}; {where}.", size=14) +
                p(f"Expected pts/game {num(d.get('xfp_recent'))} &middot; snap share {pct(d.get('snap_pct_recent'))} "
                  f"&middot; {num(d.get('owned_before'), 0)}% owned before the drop", MUTED, 13),
                GOOD)
        others = [d for d in dr["dropped"] if not d["alert"]]
        if others:
            body += h2("Other drops")
            body += table(["Player", "Pos", "Dropped by"],
                          [[e(d["player_name"]), e(d["position"]), e(teams.get(str(d["from_team_id"]), ""))]
                           for d in others])
    return page("League drop watch", r["league"]["league_name"], body)


# ---------- news for free agents ----------

def fetch_free_agent_news(r, cfg) -> dict:
    """Latest headline and anytime-TD odds for the free agents shown in the waivers report."""
    from espn_api.football import League
    from extract import news_and_prop_rows

    w = r["waivers"]
    ids = list(dict.fromkeys([c["player_id"] for c in w["hidden"]]))
    league = League(league_id=cfg["league"]["league_id"], year=cfg["league"]["season"], fetch_league=False)
    news, props = news_and_prop_rows(league, ids)
    out: dict = {}
    # Player-specific Rotowire blurbs first; ESPN "Story" items are general articles.
    for n in sorted(news, key=lambda n: (n["source"] == "Rotowire", n["published"] or "")):
        out.setdefault(n["player_id"], {})["latest_news"] = n["headline"]
    for pr in props:
        if pr["market_type"] == "anytime-touchdown-scorer" and pr["selection"] == "YES":
            out.setdefault(pr["player_id"], {})["anytime_td_prob"] = pr["implied_prob"]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--type", required=True, choices=["lineup", "waivers", "drops"])
    parser.add_argument("--date", help="analysis run date (default: latest)")
    parser.add_argument("--no-news", action="store_true", help="skip ESPN news calls for free agents")
    args = parser.parse_args()

    cfg = load_config()
    out_dir = ROOT / cfg["extract"]["output_dir"]
    run_date = args.date or sorted(p.name[:10] for p in out_dir.glob("????-??-??-analysis.json"))[-1]
    r = json.loads((out_dir / f"{run_date}-analysis.json").read_text(encoding="utf-8"))

    if args.type == "lineup":
        html = lineup_html(r)
    elif args.type == "waivers":
        html = waivers_html(r, {} if args.no_news else fetch_free_agent_news(r, cfg))
    else:
        html = drops_html(r)

    path = out_dir / f"{run_date}-report-{args.type}.html"
    path.write_text(html, encoding="utf-8")
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
