"""Render analysis.json as phone-readable HTML pages (the website wraps them; email is off).

Usage:
    python report.py --type lineup|waivers|drops [--date YYYY-MM-DD] [--no-news]

Writes output/<date>-report-<type>.html: inline styles, tables for layout, no scripts or
external assets (kept from when the pages were also emailed). The waivers report fetches ESPN news and TD odds for
the shortlisted free agents unless --no-news is given (one ESPN call per player).
"""

import argparse
import json
import sys
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")

from analytics.reasons import RELIABLE_NOTE, drop_lead, move_why, move_why_list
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
    # On the web, keep the title 44px below the iPhone's safe area: the top band of the screen blurs what's
    # behind it (shared rule: C:\dev\ios-web-style\STYLE.md section 4). The non-web page (the local
    # report file) keeps its plain 20px.
    viewport = "width=device-width,initial-scale=1" + (",viewport-fit=cover" if web else "")
    outer_pad = "calc(env(safe-area-inset-top,0px) + 44px) 12px 20px" if web else "20px 12px"
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="{viewport}">
<meta name="color-scheme" content="light">{web_head}<title>{e(title)}</title></head>
<body style="margin:0;padding:0;background:{BG};font-family:{FONT};color:{INK};-webkit-font-smoothing:antialiased">
<div style="max-width:640px;margin:0 auto;padding:{outer_pad}">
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

def slot_status(d, moving_in, detail: bool = False, why: dict | None = None,
                listed_now: bool = False) -> tuple[str, str]:
    """(good | watch | act, short note) for one starting slot. `moving_in` is a set of names, or a
    dict name -> who he replaces (None if nobody). `detail` adds the reason (lineup table), from
    `why` (name -> reason) for a player moving in; the decision card's pill keeps the short note.
    `listed_now` (playoff bye): injury tags are today's, not next week's."""
    s, a = d["starter"], d["alternative"]
    if s.get("on_bye"):
        return "act", f"On bye: pick up a {slot_label(d['slot'])}" if not a else "On bye"
    if s.get("availability") == "out":
        why = s.get("availability_reason")
        return "act", (f"Out ({why}) and no healthy bench player fits this slot" if detail and why else "Out")
    if s["name"] in moving_in:
        replaces = moving_in.get(s["name"]) if isinstance(moving_in, dict) else None
        reason = (why or {}).get(s["name"]) if detail else None
        return "act", ("Move into your lineup" + (f" in place of {replaces}" if detail and replaces else "")
                       + (f": {reason}" if reason else ""))
    if any(f.startswith("starter has no ESPN projection") for f in d["flags"]):
        return "act", "No projection"
    if s.get("availability") == "uncertain":
        if detail and a and d.get("commit"):
            return "watch", f"Status uncertain: decide before {a['name']}'s game locks (see Do this)"
        if detail and a:
            lead = f"Listed {tag_word(s)} right now" if listed_now else "Status uncertain"
            return "watch", f"{lead}: if {s['name']} is ruled out, start {a['name']}"
        return "watch", "Status uncertain"
    if d["needs_attention"]:
        return "watch", "Close call"
    return "good", ""


def tag_word(c) -> str:
    """'questionable' / 'doubtful' from the ESPN tag, else 'uncertain'."""
    tag = (c.get("injury_status") or "").lower()
    return tag if tag in ("questionable", "doubtful") else "uncertain"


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


def found(res: dict | None, pid):
    """Research for one player, whichever way the ids were keyed (int in memory, str after JSON)."""
    if not res or pid is None:
        return None
    hit = res.get(pid) or res.get(str(pid))
    return hit if hit and hit.get("ok") else None


def source_links(x) -> str:
    return " ".join(f'<a href="{e(s["url"])}" style="color:{ACCENT};text-decoration:none">[{i}]</a>'
                    for i, s in enumerate([s for s in x.get("sources") or []
                                           if str(s.get("url", "")).startswith(("https://", "http://"))], 1))


def research_when(x) -> str:
    when = f"news as of {x['as_of']}" if x.get("as_of") else "no dated news found"
    return when + ("; situation changed since, so this may be out of date" if x.get("stale") else "")


def research_inline(x, name: str | None = None) -> str:
    """One line for a 'Do this' item: whose read, the read and its sources. Empty when there is no research."""
    if not x:
        return ""
    who = f"{e(name)}, " if name else ""
    return (f'<br><span style="font-size:13px;color:{MUTED}">Research ({who}{e(x["outlook"])}): {e(x["one_line"])} '
            f'({e(research_when(x))}) {source_links(x)}</span>')


def research_block(x) -> str:
    """Box on a player card: outlook, read, summary, sources. Text from the web, so all of it is escaped."""
    if not x:
        return ""
    return (f'<div style="margin-top:8px;padding:8px;border-radius:8px;background:{CARD};font-size:12px;line-height:1.4">'
            f'<div style="font-weight:600;color:{INK}">Research: {e(x["outlook"])}</div>'
            f'<div style="color:{INK}">{e(x["one_line"])}</div>'
            + (f'<div style="color:{MUTED};margin-top:4px">{e(x["summary"])}</div>' if x.get("summary") else "")
            + f'<div style="color:{FAINT};margin-top:4px">{e(research_when(x))} {source_links(x)}</div></div>')


def player_column(c, chosen: bool, res: dict | None = None) -> str:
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
            f'{news}{research_block(found(res, c.get("player_id")))}</div>')


def decision_card(d, res: dict | None = None) -> str:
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
            f'<td style="width:50%;vertical-align:top;padding-right:5px">{player_column(s, not lean_alt, res)}</td>'
            f'<td style="width:50%;vertical-align:top;padding-left:5px">{player_column(a, lean_alt, res)}</td></tr></table>')
    return (f'<div style="border:1px solid {LINE};border-radius:16px;padding:14px 14px 12px;margin:0 0 14px;background:{CARD}">'
            f'{header}{verdict}{why}{cols}</div>')


def todo_row(kind, html) -> str:
    return (f'<tr><td style="width:18px;vertical-align:top;padding:4px 0">{dot(kind)}</td>'
            f'<td style="padding:0 0 10px;font-size:15px;line-height:1.45;color:{INK}">{html}</td></tr>')


def room_text(m) -> str:
    """How to make room for a hole pickup, in words: 'drop X (WR44, depth)'."""
    if m["room"] == "open spot":
        return "you have an open roster spot"
    if m["room"] == "IR":
        return f"move <b>{e(m['ir_move']['player_name'])}</b> to IR to free a spot"
    if m["room"] == "drop":
        d = m["drop"]
        why = ("out long-term" if d["injury_status"] in ("INJURY_RESERVE", "SUSPENSION")
               else f"a spare {d['position']}: you only start one" if d.get("spare")
               else "the bench player you can best spare: lowest expert tier, at the position with the most extra players")
        return f"drop <b>{e(d['player_name'])}</b> ({e(d['ros_label'])}, {e(why)})"
    return "no one on your bench is safe to drop: every bench player is a starter-level asset or needed soon"


def make_room_todo(m) -> tuple[str, str]:
    """'Do this' line for a hole pickup: who to add, who goes, and what it does to the matchup."""
    if m["add"] is None:
        return ("act", f"Your <b>{e(slot_label(m['position']))}</b> slot is empty in week {m['week']} and no "
                       f"available free agent fits it.")
    a, others = m["add"], [o for o in m["options"][1:]]
    alt = f" (or {', '.join(e(o['player_name']) for o in others)})" if others else ""
    win = (f"Win chance {pct(m['win_before'])} &rarr; {pct(m['win_after'])}."
           if m.get("win_after") is not None else "")
    slot = e(slot_label(m["position"]))
    if m["room"] is None:
        return ("act", f"Your {slot} slot is empty in week {m['week']}, but {room_text(m)}. Best pickup: "
                       f"<b>{e(a['player_name'])}</b>{alt}. Decide who goes, or start the slot empty. {win}")
    lead = "Pick up" if m["worth_it"] else "Optional: pick up"
    note = "" if m["worth_it"] else " Barely moves this week's matchup, so it's your call."
    when = f" for week {m['week']} only" if m.get("stream") else ""
    after = (f" Drop him again once {e(m['regular'])} is back: you only start one {slot}, and a "
             f"comparable one is always on waivers." if m.get("stream") else "")
    why = f" {e(move_why(m))}" if m["room"] == "drop" else ""
    return ("act" if m["worth_it"] else "watch",
            f"{lead} <b>{e(a['player_name'])}</b> at {slot}{when}{alt}; {room_text(m)}. {win}{note}{after}{why}")


def upgrade_todo(m) -> tuple[str, str]:
    return ("act", f"Waiver upgrade: add <b>{e(m['add']['player_name'])}</b> ({e(m['add_label'])}), "
                   f"drop <b>{e(m['drop']['player_name'])}</b> ({e(m['drop_label'])}). {e(move_why(m))} "
                   f'<a href="waivers.html" style="color:{ACCENT};text-decoration:none">Details</a>')


def balance_todo(m) -> tuple[str, str]:
    """Depth swap: a thin position gets a healthy backup, paid for by a position with spares."""
    a, pos = m["add"], e(slot_label(m["position"]))
    if m["room"] == "drop":
        d = m["drop"]
        why = (f"a spare {e(d['position'])}" if d["position"] != m["position"]
               and d["position"] in ("K", "D/ST") else f"you have more {e(d['position'])}s than you can start"
               if d["position"] != m["position"] else "less likely to play")
        room = f"drop <b>{e(d['player_name'])}</b> ({e(m['drop_label'])}, {why})"
    else:
        room = room_text(m)
    depth = f"You have {m['reliable']:g} reliable {pos}s counting questionable players at 71%; the target is {m['target']:g}."
    why = f" {e(move_why(m))}" if m["room"] == "drop" else ""
    if m["worth_it"]:
        return ("act", f"Add depth: <b>{e(a['player_name'])}</b> ({e(m['add_label'])}) at {pos}; {room}. {depth}{why}")
    return ("watch", f"Worth considering: add <b>{e(a['player_name'])}</b> ({e(m['add_label'])}) as {pos} cover; "
                     f"{room}. {depth} In the playoffs a bench player who won't start scores nothing.{why}")


def lineup_html(r, **page_opts) -> str:
    lu, teams, ph = r["lineup"], r["teams"], r.get("phase") or {}
    win = lu["win_probability"]
    if win is None:
        headline = (f"Playoff bye this week. Your next game is week {ph['target_week']}, and the moves below "
                    f"are for that game." if ph.get("bye") else "No game for your team this week.")
        body = (f'<div style="text-align:center;font-size:34px;font-weight:700;letter-spacing:-1px">'
                f'{num(lu["my_projected"])}</div>'
                f'<div style="text-align:center;margin-top:8px">{pill(headline, "good" if ph.get("bye") else None)}</div>')
        if ph.get("bye"):
            body += p(f"Week {ph['target_week']} projections and injury tags aren't out yet, so the lineup advice "
                      f"below uses today's ESPN injury tags and this week's projections.", MUTED, 13,
                      margin="10px 0 0")
    else:
        opp = teams.get(str(lu["opponent_id"]), f"team {lu['opponent_id']}")
        win_kind = "good" if win >= 0.55 else "watch" if win >= 0.45 else "act"
        body = (f'<table role="presentation" style="width:100%;border-collapse:collapse;text-align:center"><tr>'
                f'<td style="width:42%"><div style="font-size:12px;color:{MUTED}">You</div>'
                f'<div style="font-size:34px;font-weight:700;letter-spacing:-1px">{num(lu["my_projected"])}</div></td>'
                f'<td style="width:16%;font-size:13px;color:{FAINT}">vs</td>'
                f'<td style="width:42%"><div style="font-size:12px;color:{MUTED}">{e(opp)}</div>'
                f'<div style="font-size:34px;font-weight:700;letter-spacing:-1px;color:{MUTED}">{num(lu["opponent_projected"])}</div></td>'
                f'</tr></table>'
                f'<div style="text-align:center;margin-top:8px">{pill(f"{pct(win)} chance to win", win_kind)}</div>')

    v = r.get("value", {})
    res = r.get("research") or {}
    moves = v.get("moves", [])
    dropped = {m["drop"]["player_name"] for m in moves if m.get("drop")}
    todo = []
    plays = not ph.get("bye") and not ph.get("no_game")
    # On my playoff bye the lineup changes are for next week's game (2026-12-20): show them, labelled.
    # Close-call cards stay hidden (`plays`): there's no opponent, so no win chance to compare.
    sets_lineup = plays or ph.get("bye")
    when = f"For week {ph.get('target_week')}: " if ph.get("bye") else ""
    ch = lu["changes"]
    # A start reason begins "Start X over Y: "; the table and the bold Do-this head say that, so keep the rest.
    start_why = {s["name"]: drop_lead(s.get("why") or "", s["name"], s.get("replaces")) for s in ch["start"]}
    if sets_lineup:
        # One line per swap: "Start Perine at RB in place of Judkins. Start Perine over Judkins: Judkins is out ...".
        # A benched player who is also being dropped keeps his reason on the start line; the drop line covers him.
        paired = set()
        for s in ch["start"]:
            rep_ = s.get("replaces")
            head = (f"Start <b>{e(s['name'])}</b> over <b>{e(rep_)}</b> at {e(slot_label(s['slot']))}"
                    if rep_ else f"Start <b>{e(s['name'])}</b> at {e(slot_label(s['slot']))}")
            tail = start_why[s["name"]]
            todo.append(("act", when + head + (f": {e(tail)}" if tail else f" &middot; {num(s['projected'])} proj")))
            paired.add(rep_)
        for b in ch["bench"]:
            if b["name"] in dropped or b["name"] in paired:
                continue  # covered by the drop line or the start line above
            why = b.get("why") or b["reason"]
            todo.append(("act", f"{when}Bench <b>{e(b['name'])}</b>" + (f" &middot; {e(why)}" if why else "")))
    for m in moves:
        kind, text = (make_room_todo(m) if m["kind"] == "hole" else upgrade_todo(m) if m["kind"] == "upgrade"
                      else balance_todo(m))
        todo.append((kind, text + research_inline(found(res, (m.get("add") or {}).get("player_id")), (m.get("add") or {}).get("player_name"))))
    if sets_lineup:
        for d in lu["decisions"]:
            s, c = d["starter"], d.get("commit")
            if c and d["alternative"]:
                a, slot = d["alternative"], e(slot_label(d["slot"]))
                timing = (f"{e(s['name'])} ({e(s['availability_reason'])}) plays {e(c['starter_kickoff'])}, after "
                          f"{e(a['name'])}'s {e(c['backup_kickoff'])} game locks, so you can't wait for his status. "
                          f"Players listed {e(c['tag'])} play about {pct(c['play_prob'])} of the time.")
                odds = ((pct(c["swap_win"]), pct(c["keep_win"]), "win chance") if "swap_win" in c and c.get("keep_win") is not None
                        else (num(c.get("swap_pts")), num(c.get("keep_pts")), "expected points"))
                if d["lean"] == a["name"]:
                    todo.append(("act", f"{when}Start <b>{e(a['name'])}</b> over <b>{e(s['name'])}</b> at {slot}: {timing} "
                                        f"{odds[2].capitalize()} {odds[0]} vs {odds[1]}."))
                else:
                    todo.append(("watch", f"{when}Keep <b>{e(s['name'])}</b> at {slot}: {timing} Still the better bet: "
                                          f"{odds[2]} {odds[1]} vs {odds[0]} with {e(a['name'])}. "
                                          f"If news before {e(c['backup_kickoff'])} says he's out, start {e(a['name'])}."))
            elif s.get("availability") == "uncertain":
                # On a bye next week's kickoff order isn't known yet, so don't promise the backup plays later.
                later = "" if ph.get("bye") else " (his game is at the same time or later)"
                backup = (f" If he's ruled out, start {e(d['alternative']['name'])}{later}."
                          if d["alternative"] else " No healthy backup on your bench fits his slot.")
                status = (f"listed {tag_word(s)} right now ({e(s['availability_reason'])}); check his status before "
                          f"week {ph.get('target_week')}" if ph.get("bye") else e(s["availability_reason"]))
                todo.append(("watch", f"{when}Watch <b>{e(s['name'])}</b>: {status}.{backup}"
                                      + research_inline(found(res, s.get("player_id")), s["name"])))
    else:
        hurt = [d["starter"] for d in lu["decisions"] if d["starter"].get("availability") == "uncertain"]
        if hurt:
            todo.append(("watch", "Injuries to follow before week " + str(ph.get("target_week", "")) + ": "
                         + "; ".join(f"<b>{e(h['name'])}</b> ({e(h['availability_reason'])})" for h in hurt) + "."
                         + "".join(research_inline(found(res, h.get("player_id")), h["name"]) for h in hurt)))
    body += h2("Do this")
    body += (f'<table role="presentation" style="width:100%;border-collapse:collapse">{"".join(todo_row(k, t) for k, t in todo)}</table>'
             if todo else p(f"{dot('good')}&nbsp; Nothing to change. Your lineup matches the projections.", INK))

    attention = [d for d in lu["decisions"] if d["needs_attention"] and d["alternative"] and plays]
    if attention:
        body += h2("Worth a closer look")
        body += "".join(decision_card(d, res) for d in attention)

    notes = [n for d in lu["decisions"] if d not in attention and plays for n in d.get("notes", [])]
    if notes:
        body += h2("Close, but keep")
        body += box(p("Near coin flips on paper, but switching would lower your chance to win.", MUTED, 13) +
                    "".join(p(e(n[0].upper() + n[1:]), INK, 14, margin="0 0 4px") for n in notes))

    moving_in = {s["name"]: s.get("replaces") for s in ch["start"]}
    rows = []
    for d in sorted(lu["decisions"], key=lambda d: (slot_order(d["slot"]), -(d["starter"]["projected"] or 0))):
        kind, note = slot_status(d, moving_in, detail=True, why=start_why, listed_now=bool(ph.get("bye")))
        name = f'<div style="font-weight:600">{e(d["starter"]["name"])}</div>'
        if note:
            name += f'<div style="font-size:12px;color:{STATUS[kind][0]}">{e(note)}</div>'
        rows.append([f"{dot(kind)}&nbsp; {e(slot_label(d['slot']))}", name,
                     num(d["starter"]["projected"]), matchup_text(d["starter"])])
    body += h2("Starting lineup" if plays else "Your lineup (no game this week)")
    body += table(["Slot", "Player", "Proj", "Matchup"], rows, ["left", "left", "right", "left"])
    body += p(f"{dot('good')} Good &nbsp;&nbsp; {dot('watch')} Watch &nbsp;&nbsp; {dot('act')} Act now", FAINT, 12)
    return page(f"Week {r['week']} lineup", f"{r['league']['league_name']} · {teams.get(str(r['team_id']), '')}",
                body + footer(r), **page_opts)


# ---------- waivers report ----------

TIER_STATUS = {"core": ("good", "Core"), "starter": ("good", "Starter"), "depth": ("watch", "Depth"),
               "droppable": ("act", "Droppable")}


def overall(player) -> str:
    """Expert overall rest-of-season rank: every position on one list, so values compare across
    positions ('#91'). '-' when the player isn't on the overall list, and for K and D/ST, which
    never compete with other positions for a spot (their overall numbers look misleadingly low)."""
    if player.get("position") in ("K", "D/ST"):
        return "-"
    ecr = player.get("ros_overall_ecr")
    return f"#{round(ecr)}" if ecr is not None and ecr < 999 else "-"


def upgrade_card(u, extra, res: dict | None = None) -> str:
    """Add/drop pair: the add in green, the drop in red, then the evidence."""
    a, d = u["add"], u["drop"]
    news = extra.get(a["player_id"], {})
    gap_text = (f"Experts rank him {u['gap']:.0f} spots higher overall for the rest of the season"
                if u["compared_on"] == "overall" else f"Experts rank him {u['gap']:.0f} spots higher at {a['position']}")
    facts = [f"{num(a['percent_owned'], 0)}% owned on ESPN"]
    if a.get("xfp_recent") is not None:
        facts.append(f"usage worth {num(a['xfp_recent'])} pts/game")
    if a.get("week_pos_rank") is not None:
        facts.append(f"this week {e(a['position'])}{a['week_pos_rank']}")
    if a.get("availability") in ("out", "uncertain"):
        facts.append(f"{e(a['availability'])}: {e(a.get('availability_reason'))}")
    side = lambda kind, verb, pl_, label: (
        f'<td style="width:50%;vertical-align:top;padding:4px"><div style="background:{STATUS[kind][1]};'
        f'border-radius:12px;padding:12px">{pill(verb, kind)}'
        f'<div style="margin-top:8px;font-size:17px;font-weight:700;color:{INK}">{e(pl_["player_name"])}</div>'
        f'<div style="font-size:12px;color:{MUTED}">{e(pl_["position"])} &middot; {e(team(pl_["nfl_team"]))}</div>'
        f'<div style="margin-top:8px;font-size:24px;font-weight:700;letter-spacing:-0.5px;color:{STATUS[kind][0]}">{e(label)}</div>'
        f'<div style="font-size:13px;font-weight:600;color:{INK}">{overall(pl_)} overall</div>'
        f'<div style="font-size:11px;color:{FAINT}">rest-of-season ranks</div></div></td>')
    body = (f'<table role="presentation" style="width:100%;border-collapse:separate;border-spacing:0"><tr>'
            f'{side("good", "Add", a, u["add_label"])}{side("act", "Drop", d, u["drop_label"])}</tr></table>'
            + p(e(gap_text) + ".", INK, 14, 600, "10px 0 4px")
            + "".join(p(e(line), INK, 13, margin="0 0 3px") for line in move_why_list(u))
            + (p(e(RELIABLE_NOTE), FAINT, 11, margin="0 0 6px") if u.get("depth_effect") else "")
            + p(" &middot; ".join(facts), MUTED, 13, margin="0 0 2px"))
    if u.get("dropped_by"):
        body += p(f"Dropped by {e(u['dropped_by'])} since the last snapshot: move before someone else does.",
                  STATUS["act"][0], 13, 600, "4px 0 2px")
    if news.get("latest_news"):
        body += p(e(news["latest_news"]), MUTED, 12, margin="6px 0 0")
    body += research_block(found(res, a["player_id"]))
    return (f'<div style="border:1px solid {LINE};border-radius:16px;padding:12px;margin:0 0 14px;background:{CARD}">'
            f'{body}</div>')


def waivers_html(r, extra, **page_opts) -> str:
    v, w = r["value"], r["waivers"]
    body = p(f"Ranks are FantasyPros expert consensus for the rest of the season (updated {e(v['ros_scraped'])}). "
             f"A free agent shows up here only if the experts rank him clearly above a player you can safely drop: "
             f"not this week's starters, not a backup for a questionable starter, and not if it leaves a "
             f"position short. Swapping one position for another (say an RB for a WR) is suggested only "
             f"when the position you drop from keeps a spare and you aren't already overloaded at the new "
             f"one. Each card says why this add, why this drop, and what it does to your depth.",
             MUTED, 13, margin="0 0 4px")

    body += h2("Upgrades")
    if v["upgrades"]:
        body += "".join(upgrade_card(u, extra, r.get("research")) for u in v["upgrades"])
    else:
        body += p(f"{dot('good')}&nbsp; No free agent beats a player you can safely drop right now.", INK)
    for m in [m for m in v.get("moves", []) if m["kind"] == "balance"]:
        kind, text = balance_todo(m)
        text += research_inline(found(r.get("research"), m["add"]["player_id"]), m["add"]["player_name"])
        body += box(p(f"{dot(kind)}&nbsp; {text}", INK, 14, margin="0"))

    if v.get("depth"):
        body += h2("Roster balance")
        label = {"short": ("act", "Short"), "thin": ("watch", "Thin: no spare"), "ok": ("good", "OK"),
                 "surplus": ("good", "Extra players")}
        body += table(["", "Position", "Reliable", "Target"],
                      [[dot(label[d["status"]][0]), f"{e(d['position'].replace('/', ' + ') + ' (flex)' if '/' in d['position'] and d['position'] != 'D/ST' else d['position'])} &middot; "
                        f"<span style='color:{MUTED}'>{label[d['status']][1]}</span>",
                        f"{d['reliable']:g}", f"{d['need']:g}"] for d in v["depth"]],
                      ["left", "left", "right", "right"])
        body += p("Reliable counts each player by his chance to play: 1 if healthy, 0.71 if questionable, "
                  "0.07 if doubtful, 0 if out or on bye. The target is your starters plus one backup at RB and "
                  "WR (and one more RB/WR/TE for the flex). A drop is never suggested if it would take a "
                  "position below its target.", MUTED, 12, margin="0 0 6px")

    rows = []
    spare_ids = {s["player_id"] for s in v.get("spares", [])}
    for pl_ in v["audit"]:
        kind, label = TIER_STATUS[pl_["tier"]]
        note = ""
        if pl_["lineup_slot"] == "IR":
            note = "On IR"
        elif pl_["player_id"] in spare_ids:
            note = f"Spare {pl_['position']}: you only start one"
        elif pl_["tier"] == "droppable" and pl_["best_fa"]:
            note = f"Free agent {pl_['best_fa']} is {pl_['best_fa_label']}"
        name = f'<div style="font-weight:600">{e(pl_["player_name"])}</div>'
        name += f'<div style="font-size:12px;color:{STATUS[kind][0]}">{e(label)}{" &middot; " + e(note) if note else ""}</div>'
        slot = "Bench" if pl_["lineup_slot"] == "BE" else slot_label(pl_["lineup_slot"])
        rows.append([dot(kind), name, e(pl_["ros_label"]), overall(pl_), e(slot)])
    order = {"core": 0, "starter": 1, "depth": 2, "droppable": 3}
    rows = [row for _, row in sorted(zip(v["audit"], rows), key=lambda t: (order[t[0]["tier"]], t[0]["ros_pos_rank"] or 999))]
    body += h2("Your roster")
    body += table(["", "Player", "Pos rank", "Overall", "Slot"], rows, ["left", "left", "right", "right", "left"])
    body += p("<b>Pos rank</b> compares a player with his own position (WR44 = 44th-best receiver). "
              "<b>Overall</b> puts every position on one list, so it's the number to compare across "
              "positions: a lower overall number is worth more in this PPR league. Kickers and defenses only "
              "compete with their own position, so they have no overall number.", MUTED, 12, margin="0 0 6px")
    body += p(f"{dot('good')} Core / starter &nbsp;&nbsp; {dot('watch')} Depth &nbsp;&nbsp; "
              f"{dot('act')} Droppable: a free agent at his position ranks clearly higher, or he's below "
              f"roster-worthy for a 10-team league", FAINT, 12)

    if v["watch"]:
        body += h2("Watch list")
        body += p("Not upgrades yet. Their usage is rising (or they're a stash) before the experts have "
                  "moved them up. Worth a look if your bench thins out.", MUTED, 13)
        body += box("".join(
            p(f"{dot('watch')}&nbsp; <b>{e(c['player_name'])}</b> <span style='color:{MUTED}'>{e(c['position'])} &middot; "
              f"{e(team(c['nfl_team']))} &middot; {e(c['ros_label'])}</span><br>"
              f"<span style='font-size:13px;color:{MUTED}'>{e('; '.join(c['reasons']))}</span>", margin="0 0 8px")
            for c in v["watch"]))

    if w["holes"]:
        body += h2("Roster holes")
        rows = []
        plans = {m["position"]: m for m in v.get("make_room", [])}
        for h in w["holes"]:
            opts = ", ".join(e(o["player_name"]) for o in h["options"]) or "none found"
            m = plans.get(h["position"]) if h["week"] == (r.get("phase") or {}).get("target_week", r["week"]) else None
            if m and m["add"]:
                opts += f'<div style="font-size:12px;color:{MUTED}">To add {e(m["add"]["player_name"])}: {room_text(m)}</div>'
            rows.append([str(h["week"]), e(slot_label(h["position"])), f"{h['have']} of {h['need']}", opts])
        body += table(["Week", "Slot", "Available", "Options"], rows)

    body += h2("Top free agents")
    rows = [[e(pos), ", ".join(f"{e(c['player_name'])} ({e(c['ros_label'])}"
                               + (f", {overall(c)}" if overall(c) != "-" else "") + ")" for c in cands) or "-"]
            for pos, cands in v["top_free_agents"].items()]
    body += table(["Pos", "Best available by expert rank"], rows)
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

    v = r["value"]
    ids = list(dict.fromkeys([u["add"]["player_id"] for u in v["upgrades"]] +
                             [c["player_id"] for c in v["watch"]]))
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
