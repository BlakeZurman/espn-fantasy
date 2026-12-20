"""Plain-English reasons for lineup changes and roster moves (2026-12-20).

Pure functions: dicts in, plain text out (no HTML). The report escapes the text before it goes
into a page, and analyze.py prints it as is. Each reason leads with the verdict, then the numbers.
Plan: docs/2026-12-20-logic-checks-and-reasons.md, step 4.
"""

RELIABLE_NOTE = ("\"Reliable\" counts players likely to play this week: 1 if healthy, 0.71 if questionable, "
                 "0.07 if doubtful, 0 if out, on IR or on bye.")


# ---------- lineup ----------

def out_text(p: dict, week=None, listed_now: bool = False) -> str:
    """Why a player can't start: 'Judkins is out for week 16 (ESPN: out)'. `listed_now` (my playoff
    bye): the tag is today's, not week `week`'s, so say so: 'Judkins is listed out right now (ESPN:
    out); check his status before week 16'."""
    name, when = p.get("player_name") or p.get("name"), f"week {week}" if week else "this week"
    why = p.get("availability_reason") or (p.get("injury_status") or "").replace("_", " ").lower()
    if listed_now and not (p.get("lineup_slot") == "IR" or p.get("slot") == "IR"):
        status = "on his NFL bye this week" if p.get("on_bye") else "listed out right now" + (f" ({why})" if why else "")
        return f"{name} is {status}; check his status before {when}"
    if p.get("on_bye"):
        return f"{name} is on bye in {when}"
    if p.get("lineup_slot") == "IR" or p.get("slot") == "IR":
        return f"{name} is on IR"
    return f"{name} is out for {when}" + (f" ({why})" if why else "")


def swap_text(start: dict, bench: dict, flip: float | None, week=None, benched_out: bool = False,
              listed_now: bool = False) -> str:
    """'Start Perine over Judkins: Judkins is out for week 16 (ESPN: out)' or
    'Start X over Y: projected 3.1 more points; Y beats him only 22% of the time'."""
    s, b = start.get("player_name") or start.get("name"), bench.get("player_name") or bench.get("name")
    head = f"Start {s} over {b}"
    if benched_out:
        return f"{head}: {out_text(bench, week, listed_now)}"
    gap = (start.get("projected_points") or start.get("projected") or 0) - (
        bench.get("projected_points") or bench.get("projected") or 0)
    tail = f"; {b} beats him only {flip:.0%} of the time" if flip is not None else ""
    return f"{head}: projected {gap:.1f} more points{tail}"


def drop_lead(why: str, start: str, replaces: str | None = None) -> str:
    """A lineup reason without its 'Start X over Y: ' lead, for places that already say who starts:
    'Start S in place of B as part of a lineup shuffle; ...' -> 'part of a lineup shuffle; ...'."""
    leads = [f"Start {start} over {replaces}: ", f"Start {start} in place of {replaces} as "] if replaces else []
    for lead in leads + [f"Start {start}: "]:
        if why.startswith(lead):
            return why[len(lead):]
    return why


# ---------- roster moves ----------

def rank_text(p: dict) -> str:
    """'WR40, #78 overall' (no overall number for K and D/ST, or when unranked)."""
    pos_rank = p.get("ros_pos_rank")
    label = f"{p['position']}{int(pos_rank)}" if pos_rank is not None else f"unranked {p['position']}"
    ecr = p.get("ros_overall_ecr")
    if p["position"] not in ("K", "D/ST") and ecr is not None and ecr < 999:
        label += f", #{round(ecr)} overall"
    return label


AFTER_WORDS = {"surplus": "still plenty", "ok": "still enough, with a spare", "thin": "enough, but no spare",
               "short": "fewer than you want"}


def depth_line(row: dict, gaining: bool = False) -> str:
    """'WR: 6.7 reliable for 3 wanted now, 5.7 after (still plenty)'."""
    before, after = row["reliable_before"], row["reliable_after"]
    if gaining and row["status_before"] == "short" and row["status_after"] != "short":
        word = "fills the gap"
    elif gaining and row["status_before"] == "short":
        word = "closer to what you want"
    elif gaining:
        word = "one more"
    else:
        word = AFTER_WORDS.get(row["status_after"], "")
    return (f"{row['position']}: {before:.1f} reliable for {row['need']:g} wanted now, {after:.1f} after"
            + (f" ({word})" if word else ""))


def article(pos: str) -> str:
    """'an RB', 'a WR'."""
    return "an" if pos == "RB" else "a"


def role_text(m: dict) -> str:
    """What the add would be on my roster: a starter over someone, or a backup."""
    a, role = m["add"], m.get("add_role") or {}
    pos = a["position"]
    if m.get("kind") == "hole":
        return f"he fills your empty {pos} slot"
    if role.get("starter_over"):
        return f"the experts rank him above your starting {pos} {role['starter_over']}"
    status = next((r["status_before"] for r in m.get("depth_effect") or [] if r["position"] == pos), None)
    if status in ("short", "thin"):
        return f"he'd be {article(pos)} {pos} backup, where you need depth"
    return f"he'd be {article(pos)} {pos} backup"


CANT_PLAY = {"INJURY_RESERVE": "injured reserve", "SUSPENSION": "suspended", "OUT": "out"}


def cant_play_text(p: dict) -> str:
    """Why a player counts 0 reliable: 'injured reserve', 'suspended', 'out', 'on bye'."""
    if p.get("on_bye"):
        return "on bye"
    tag = CANT_PLAY.get(p.get("injury_status") or "")
    if tag:
        return tag
    if p.get("lineup_slot") == "IR":
        return "on IR"
    return "out"


def drop_side_text(m: dict) -> tuple[bool, str]:
    """(is the dropped position still fine?, the clause saying so).

    A switch is OK only when the dropped position keeps enough (surplus or ok after the drop).
    If it is short or has no spare, say so, and say why the drop is still costless when it is
    (the dropped player counted 0 reliable, e.g. on injured reserve). Fix F2, 2026-12-20."""
    d = m["drop"]
    pos, name = d["position"], d.get("player_name")
    dr = next((r for r in m.get("depth_effect") or [] if r["position"] == pos), None)
    if dr is None:
        return True, f"{pos} isn't a position you need depth at"
    after, need = dr["reliable_after"], dr["need"]
    if dr["status_after"] in ("surplus", "ok"):
        return True, f"{pos} keeps {after:.1f} reliable for {need:g} wanted"
    costless = abs(dr["reliable_before"] - after) < 1e-9
    state = "still short" if dr["status_after"] == "short" else "left with no spare"
    if costless:
        return False, (f"{pos} is {state} ({after:.1f} reliable for {need:g} wanted), but {name} can't play "
                       f"({cant_play_text(d)}), so dropping him doesn't cost you any depth")
    return False, f"{pos} drops to {after:.1f} reliable for {need:g} wanted ({AFTER_WORDS[dr['status_after']]})"


def add_side_text(m: dict) -> str:
    """Why the added position has room: it fills a hole, or it isn't overloaded. Fix F3, 2026-12-20."""
    a = m["add"]["position"]
    ar = next((r for r in m.get("depth_effect") or [] if r["position"] == a), None)
    if ar and ar["status_before"] == "short":
        result = "fills the hole" if ar["status_after"] != "short" else "gets you closer to what you want"
        return (f"{a}: {ar['reliable_before']:.1f} reliable for {ar['need']:g} wanted now, "
                f"{ar['reliable_after']:.1f} after, so this {result}")
    if m.get("kind") == "hole":
        return f"the add fills your empty {a} slot" + (f" in week {m['week']}" if m.get("week") else "")
    if ar:
        return f"{a} isn't overloaded ({ar['reliable_before']:.1f} for {ar['need']:g} wanted)"
    return f"{a} has room"


def position_change_text(m: dict) -> str:
    """Why dropping at one position to add at another is OK (or what it costs), or that it's the same position."""
    a, d = m["add"]["position"], m["drop"]["position"]
    if a == d:
        return f"Same position, so your {a} depth count doesn't change."
    ok, drop_text = drop_side_text(m)
    if ok:
        return f"Why switching positions is OK: {drop_text}, and {add_side_text(m)}."
    return f"Switching positions: {drop_text}; {add_side_text(m)}."


def move_why(m: dict) -> str:
    """One sentence for a 'Do this' line: why this add and why this drop."""
    a, d = m.get("add"), m.get("drop")
    if a is None:
        return ""
    if d is None or m.get("gap") is None:
        # Hole fill or depth add: no rank comparison was made, so give both players' ranks.
        parts = [f"{a['player_name']} is {rank_text(a)}; {role_text(m)}"]
    else:
        where = " overall" if m.get("compared_on") == "overall" else f" at {a['position']}"
        parts = [f"experts rank {a['player_name']} {m['gap']:.0f} spots higher{where} than {d['player_name']}",
                 role_text(m)]
    if d is not None:
        rows = {r["position"]: r for r in m.get("depth_effect") or []}
        dr = rows.get(d["position"])
        if m.get("gap") is None:
            parts.append(f"{d['player_name']} is {rank_text(d)}")
        if d["position"] == a["position"]:
            parts.append(f"it's a straight {a['position']} swap, so your {a['position']} depth doesn't change")
        elif dr and dr["status_after"] in ("surplus", "ok"):
            parts.append(f"{d['position']} still has {dr['reliable_after']:.1f} reliable players for "
                         f"{dr['need']:g} wanted after the drop ({AFTER_WORDS.get(dr['status_after'], '')}), "
                         f"so switching positions is OK")
        elif dr:
            parts.append(drop_side_text(m)[1])
    return "Why: " + "; ".join(parts) + "."


def move_why_list(m: dict) -> list[str]:
    """The full 'Why' list for an add/drop card."""
    a, d = m["add"], m.get("drop")
    out = [f"Why add {a['player_name']}: experts rank him {rank_text(a)} for the rest of the season; {role_text(m)}."]
    if d is not None:
        out.append(f"Why drop {d['player_name']}: he's {rank_text(d)}, the lowest-ranked {d['position']} you can spare "
                   f"(not in this week's lineup or a backup for it).")
        for row in m.get("depth_effect") or []:
            out.append(depth_line(row, gaining=row["position"] == a["position"] and row["position"] != d["position"]))
        out.append(position_change_text(m))
    return out
