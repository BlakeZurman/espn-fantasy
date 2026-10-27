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

# Apple-like palette. Color is reserved for status so it always means something:
# green = good / the better choice, yellow = worth watching, red = act now.
INK, MUTED, FAINT, LINE, BG, CARD, SOFT = "#1d1d1f", "#6e6e73", "#86868b", "#e5e5ea", "#f5f5f7", "#ffffff", "#fbfbfd"
ACCENT = "#0071e3"
STATUS = {  # kind: (text color, tint background, dot color)
    "good": ("#248a3d", "#e9f7ee", "#34c759"),
    "watch": ("#a05a00", "#fff5e0", "#ffcc00"),
    "act": ("#d70015", "#fdeceb", "#ff3b30"),
}
GOOD, WARN, BAD = STATUS["good"][0], STATUS["watch"][0], STATUS["act"][0]
FONT = "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"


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
    return (f'<h2 style="margin:32px 0 12px;font-size:20px;font-weight:700;letter-spacing:-0.3px;'
            f'color:{INK}">{e(text)}</h2>')


def pill(text, kind=None) -> str:
    fg, bg = (STATUS[kind][0], STATUS[kind][1]) if kind else (MUTED, "#ececf0")
    return (f'<span style="display:inline-block;padding:2px 9px;border-radius:999px;background:{bg};color:{fg};'
            f'font-size:11px;font-weight:600;letter-spacing:0.2px;vertical-align:middle">{e(text)}</span>')


def dot(kind) -> str:
    return (f'<span style="display:inline-block;width:9px;height:9px;border-radius:50%;'
            f'background:{STATUS[kind][2]};vertical-align:middle"></span>')


def box(inner, tone=None) -> str:
    """Rounded card; a status tone tints it."""
    bg, border = (STATUS[tone][1], STATUS[tone][1]) if tone else (SOFT, LINE)
    return (f'<div style="border:1px solid {border};border-radius:14px;background:{bg};'
            f'padding:14px 16px;margin:0 0 12px">{inner}</div>')


def table(headers, rows, align=None) -> str:
    align = align or ["left"] * len(headers)
    th = "".join(f'<th style="text-align:{a};padding:8px 6px;border-bottom:1px solid {LINE};color:{FAINT};'
                 f'font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:0.4px">{e(h)}</th>'
                 for h, a in zip(headers, align))
    body = "".join(
        "<tr>" + "".join(f'<td style="text-align:{a};padding:10px 6px;border-bottom:1px solid {LINE};'
                         f'font-size:14px;color:{INK};vertical-align:middle">{c}</td>' for c, a in zip(r, align)) + "</tr>"
        for r in rows)
    return f'<table role="presentation" style="width:100%;border-collapse:collapse;margin:0 0 12px">{th and "<tr>" + th + "</tr>"}{body}</table>'


def page(title, subtitle, body, nav: str = "", web: bool = False) -> str:
    """Full HTML document. `nav` goes above the title; `web` adds tags for the public site
    (no search indexing)."""
    web_head = '<meta name="robots" content="noindex,nofollow">' if web else ""
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">{web_head}<title>{e(title)}</title></head>
<body style="margin:0;padding:0;background:{BG};font-family:{FONT};color:{INK};-webkit-font-smoothing:antialiased">
<div style="max-width:640px;margin:0 auto;padding:20px 12px">
{nav}
<div style="padding:4px 8px 16px">
<h1 style="margin:0;font-size:28px;font-weight:700;letter-spacing:-0.6px;color:{INK}">{e(title)}</h1>
{p(e(subtitle), MUTED, 14, margin="4px 0 0")}
</div>
<div style="background:{CARD};border-radius:18px;padding:20px 18px">
{body}
</div></div></body></html>"""


HEALTHY = (None, "ACTIVE", "NORMAL")  # ESPN uses NORMAL for D/ST


def eastern(ts: str | None) -> str:
    """'2026-10-26T21:39:14Z' -> 'Mon 5:39 PM ET'."""
    if not ts:
        return ""
    t = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(EASTERN)
    return t.strftime("%a %I:%M %p ET").replace(" 0", " ")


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
    """Opponent plus difficulty in gray: color is kept for status."""
    if not card.get("opponent"):
        return "Bye" if card.get("on_bye") else "-"
    rank, label = card.get("opponent_rank"), card.get("matchup")
    tag = f' <span style="color:{FAINT}">&middot; {e(label)} (#{rank})</span>' if rank else ""
    return f"vs {e(team(card['opponent']))}{tag}"


def footer(r) -> str:
    # generated_at is local time where the pipeline ran (Eastern on GitHub Actions and this PC).
    when = datetime.fromisoformat(r["generated_at"]).strftime("%a %b %d, %I:%M %p").replace(" 0", " ")
    return p(f"Data pulled {e(when)} ET.", MUTED, 12, margin="24px 0 0")


# ---------- lineup report ----------

def slot_status(d, moving_in: set[str]) -> tuple[str, str]:
    """(good | watch | act, short note) for one starting slot."""
    s = d["starter"]
    if s.get("on_bye"):
        return "act", f"On bye: pick up a {slot_label(d['slot'])}" if not d["alternative"] else "On bye"
    if s.get("availability") == "out":
        return "act", "Out"
    if s["name"] in moving_in:
        return "act", "Move into your lineup"
    if any(f.startswith("starter has no ESPN projection") for f in d["flags"]):
        return "act", "No projection"
    if s.get("availability") == "uncertain":
        return "watch", "Status uncertain"
    if d["needs_attention"]:
        return "watch", "Close call"
    return "good", ""


def stat_rows(c) -> str:
    lines = [
        ("Matchup", matchup_text(c)),
        ("Weekly swing", num(c.get("weekly_sd"))),
        ("Snap share", f"{pct(c.get('snap_pct_recent'))} <span style='color:{FAINT}'>({signed_pct(c.get('snap_pct_trend'))})</span>"),
        ("Targets / carries", f"{num(c.get('targets_recent'))} / {num(c.get('carries_recent'))}"),
        ("Expected vs actual", f"{num(c.get('xfp_recent'))} vs {num(c.get('fp_recent'))}"),
        ("Anytime TD", pct(c.get("anytime_td_prob"))),
    ]
    return "".join(f'<tr><td style="padding:3px 6px 3px 0;color:{MUTED};font-size:12px">{k}</td>'
                   f'<td style="padding:3px 0;font-size:12px;text-align:right;color:{INK}">{v}</td></tr>' for k, v in lines)


def player_column(c, chosen: bool) -> str:
    """One side of a decision: tinted green with a Start pill when it's the better choice now."""
    if not c:
        return p("No eligible bench player.", MUTED, 13)
    bg = STATUS["good"][1] if chosen else BG
    label = pill("Start", "good") if chosen else pill("Bench")
    status = ""
    if c.get("availability") in ("out", "uncertain"):
        kind = "act" if c["availability"] == "out" else "watch"
        status = f'<div style="margin-top:6px">{pill(c["availability"].title(), kind)}</div>'
    news = ""
    if c.get("injury_news"):
        news = (f'<div style="margin-top:8px;font-size:12px;line-height:1.4;color:{INK}">'
                f'<span style="color:{FAINT}">{e(eastern(c.get("injury_news_published")))}</span><br>{e(c["injury_news"])}</div>')
    elif c.get("latest_news"):
        news = f'<div style="margin-top:8px;font-size:12px;line-height:1.4;color:{MUTED}">{e(c["latest_news"])}</div>'
    return (f'<div style="background:{bg};border-radius:12px;padding:12px">'
            f'{label}'
            f'<div style="margin-top:8px;font-size:16px;font-weight:700;color:{INK}">{e(c["name"])}</div>'
            f'<div style="font-size:12px;color:{MUTED}">{e(c.get("position"))} &middot; {e(team(c.get("nfl_team")))}</div>'
            f'{status}'
            f'<div style="margin:10px 0 2px;font-size:26px;font-weight:700;letter-spacing:-0.5px;color:{INK}">'
            f'{num(c.get("projected"))}<span style="font-size:12px;font-weight:400;color:{FAINT}"> proj &plusmn;{num(c.get("espn_typical_miss"))}</span></div>'
            f'<table role="presentation" style="width:100%;border-collapse:collapse;margin-top:6px">{stat_rows(c)}</table>'
            f'{news}</div>')


def decision_card(d) -> str:
    s, a = d["starter"], d["alternative"]
    lean_alt = a is not None and d["lean"] == a["name"]
    kind, note = slot_status(d, set())
    header = (f'<table role="presentation" style="width:100%;border-collapse:collapse"><tr>'
              f'<td style="font-size:12px;font-weight:600;color:{FAINT};letter-spacing:0.6px">{e(slot_label(d["slot"]))}</td>'
              f'<td style="text-align:right">{pill(note or "Close call", kind if kind != "good" else "watch")}</td></tr></table>')
    verdict = (f'<div style="margin:8px 0 4px;font-size:19px;font-weight:700;letter-spacing:-0.3px;color:{GOOD}">'
               f'&#10003; Start {e(d["lean"])}</div>')
    why = "".join(p(e(x[0].upper() + x[1:]), MUTED, 13, margin="0 0 2px") for x in d["reasons"])
    cols = (f'<table role="presentation" style="width:100%;border-collapse:separate;border-spacing:0;margin-top:12px"><tr>'
            f'<td style="width:50%;vertical-align:top;padding-right:5px">{player_column(s, not lean_alt)}</td>'
            f'<td style="width:50%;vertical-align:top;padding-left:5px">{player_column(a, lean_alt)}</td></tr></table>')
    return (f'<div style="border:1px solid {LINE};border-radius:16px;padding:14px 14px 12px;margin:0 0 14px;background:{CARD}">'
            f'{header}{verdict}{why}{cols}</div>')


def todo_row(kind, html) -> str:
    return (f'<tr><td style="width:18px;vertical-align:top;padding:4px 0">{dot(kind)}</td>'
            f'<td style="padding:0 0 10px;font-size:15px;line-height:1.45;color:{INK}">{html}</td></tr>')


def lineup_html(r, **page_opts) -> str:
    lu, teams = r["lineup"], r["teams"]
    opp = teams.get(str(lu["opponent_id"]), f"team {lu['opponent_id']}")
    win = lu["win_probability"]
    win_kind = "good" if win >= 0.55 else "watch" if win >= 0.45 else "act"
    body = (f'<table role="presentation" style="width:100%;border-collapse:collapse;text-align:center"><tr>'
            f'<td style="width:42%"><div style="font-size:12px;color:{MUTED}">You</div>'
            f'<div style="font-size:34px;font-weight:700;letter-spacing:-1px">{num(lu["my_projected"])}</div></td>'
            f'<td style="width:16%;font-size:13px;color:{FAINT}">vs</td>'
            f'<td style="width:42%"><div style="font-size:12px;color:{MUTED}">{e(opp)}</div>'
            f'<div style="font-size:34px;font-weight:700;letter-spacing:-1px;color:{MUTED}">{num(lu["opponent_projected"])}</div></td>'
            f'</tr></table>'
            f'<div style="text-align:center;margin-top:8px">{pill(f"{pct(win)} chance to win", win_kind)}</div>')

    todo = []
    ch = lu["changes"]
    for b in ch["bench"]:
        why = f" &middot; {e(b['reason'])}" if b["reason"] else ""
        todo.append(("act", f"Bench <b>{e(b['name'])}</b>{why}"))
    for s in ch["start"]:
        todo.append(("act", f"Start <b>{e(s['name'])}</b> at {e(slot_label(s['slot']))} &middot; {num(s['projected'])} proj"))
    for h in [h for h in r["waivers"]["holes"] if h["week"] == r["week"]]:
        opts = ", ".join(f"{e(o['player_name'])} ({e(team(o['nfl_team']))})" for o in h["options"]) or "none found"
        todo.append(("act", f"Pick up a <b>{e(slot_label(h['position']))}</b>: {opts}"))
    for d in lu["decisions"]:
        s = d["starter"]
        if s.get("availability") == "uncertain":
            backup = f" Backup: {e(d['alternative']['name'])}." if d["alternative"] else ""
            todo.append(("watch", f"Watch <b>{e(s['name'])}</b>: {e(s['availability_reason'])}.{backup}"))
    body += h2("Do this")
    body += (f'<table role="presentation" style="width:100%;border-collapse:collapse">{"".join(todo_row(k, t) for k, t in todo)}</table>'
             if todo else p(f"{dot('good')}&nbsp; Nothing to change. Your lineup matches the projections.", INK))

    attention = [d for d in lu["decisions"] if d["needs_attention"] and d["alternative"]]
    if attention:
        body += h2("Worth a closer look")
        body += "".join(decision_card(d) for d in attention)

    notes = [n for d in lu["decisions"] if d not in attention for n in d.get("notes", [])]
    if notes:
        body += h2("Close, but keep")
        body += box(p("Near coin flips on paper, but switching would lower your chance to win.", MUTED, 13) +
                    "".join(p(e(n[0].upper() + n[1:]), INK, 14, margin="0 0 4px") for n in notes))

    moving_in = {s["name"] for s in ch["start"]}
    rows = []
    for d in sorted(lu["decisions"], key=lambda d: (slot_order(d["slot"]), -(d["starter"]["projected"] or 0))):
        kind, note = slot_status(d, moving_in)
        name = f'<div style="font-weight:600">{e(d["starter"]["name"])}</div>'
        if note:
            name += f'<div style="font-size:12px;color:{STATUS[kind][0]}">{e(note)}</div>'
        rows.append([f"{dot(kind)}&nbsp; {e(slot_label(d['slot']))}", name,
                     num(d["starter"]["projected"]), matchup_text(d["starter"])])
    body += h2("Starting lineup")
    body += table(["Slot", "Player", "Proj", "Matchup"], rows, ["left", "left", "right", "left"])
    body += p(f"{dot('good')} Good &nbsp;&nbsp; {dot('watch')} Watch &nbsp;&nbsp; {dot('act')} Act now", FAINT, 12)
    return page(f"Week {r['week']} lineup", f"{r['league']['league_name']} · {teams.get(str(r['team_id']), '')}",
                body + footer(r), **page_opts)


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
    return box("".join(lines), "good" if (gain or 0) > 0 else None)


def rank_label(rank):
    return None if rank is None else "tough" if rank <= 8 else "easy" if rank >= 25 else "neutral"


def waivers_html(r, extra, **page_opts) -> str:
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
                body + footer(r), **page_opts)


# ---------- drops report ----------

def drops_html(r, **page_opts) -> str:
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
                "good")
        others = [d for d in dr["dropped"] if not d["alert"]]
        if others:
            body += h2("Other drops")
            body += table(["Player", "Pos", "Dropped by"],
                          [[e(d["player_name"]), e(d["position"]), e(teams.get(str(d["from_team_id"]), ""))]
                           for d in others])
    return page("League drop watch", r["league"]["league_name"], body + footer(r), **page_opts)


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
