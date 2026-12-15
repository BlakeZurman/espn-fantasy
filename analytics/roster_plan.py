"""One consistent set of roster moves per run: hole fills, waiver upgrades and depth swaps.

Before 2026-12-15 three functions (upgrades, make_room, spare_streamers) each picked drops with
their own idea of who was safe, so one page could name a player as a backup and also drop him,
add a WR while dropping the only healthy RB, or say "drop your spare D/ST" with nothing to add.
Everything now goes through `plan_moves`, which shares one protected set and one depth check, and
`check_consistency`, which proves the finished list doesn't contradict itself.

Depth (docs/2026-12-15-roster-research.md):
- Each position needs its starters plus `backups` reliable players (config [analytics.depth]).
  In 2026 a fantasy-relevant RB missed 12% of weeks and a WR 15%, so with two starters both are
  out together only ~1.4-2.3% of weeks: one reliable backup each covers ~98% of weeks. The flex
  slot needs one more RB/WR/TE on top.
- "Reliable" is the chance he plays in the week that matters: 1 if healthy, the final-injury-report
  rate if questionable (71%) or doubtful (7%), 0 if out, on IR or on bye that week.
- A drop is allowed only if it leaves every depth target that is met today still met (including
  the player being added). So a thin position never pays for a surplus one.
"""

from analytics.availability import play_probability
from analytics.lineup import DEFAULT_SD, FLEX_SLOTS, win_probability
from analytics.value import LONG_TERM_OUT, TIER_ORDER, UNRANKED_OVERALL, rank_label, tier

FLEX_GROUP = {"RB", "WR", "TE"}
STREAM_POSITIONS = {"K", "D/ST"}
HOLE_DROP_TIERS = {"droppable", "depth"}  # never give up a starter or core player for a fill or a swap
MOVES_MATCHUP = 0.02  # win-probability change that counts as moving the matchup (as in lineup close calls)
EPS = 1e-9


# ---------- season phase ----------

def season_phase(info: dict, week: int, opponent_id) -> dict:
    """Regular season or playoffs, and whether my team plays this week.

    In the first playoff round with no opponent, my team has a bye (top seeds skip round one when
    the playoff field isn't a power of two); the moves then aim at next week. In a later round, or
    with no opponent at all outside the playoffs, there is no game for me this week.
    """
    regular = int(info.get("regular_season_matchups") or 0)
    final = int(info.get("final_scoring_period") or week)
    playoffs = regular > 0 and week > regular
    first_round = playoffs and week == regular + 1
    phase = {"playoffs": playoffs, "bye": False, "no_game": False, "target_week": week, "final_week": final}
    if opponent_id is None:
        if first_round:
            phase.update(bye=True, target_week=min(week + 1, final))
        else:
            phase["no_game"] = True
    return phase


# ---------- reliability and depth ----------

def reliability(p: dict, week: int, bye_weeks: dict) -> float:
    """Chance the player is available to start in `week` (see module docstring)."""
    if p.get("lineup_slot") == "IR" or p.get("injury_status") in LONG_TERM_OUT:
        return 0.0
    if bye_weeks.get(p["player_id"]) == week:
        return 0.0
    return play_probability(p)


def depth_needs(slots: list[str], backups: dict[str, int]) -> tuple[dict[str, float], dict[str, tuple[set, float]]]:
    """Reliable players needed per position, and per flex slot over its position group."""
    positions = {s for s in slots if s not in FLEX_SLOTS}  # "D/ST" is a position, "RB/WR/TE" a flex slot
    need = {pos: slots.count(pos) + backups.get(pos, 0) for pos in positions}
    groups = {}
    for f in {s for s in slots if s in FLEX_SLOTS and "/" in s}:
        members = set(f.split("/"))
        groups[f] = (members, sum(need.get(m, 0) for m in members) + slots.count(f))
    return need, groups


def met(counts: dict[str, float], need: dict, groups: dict) -> set[str]:
    """Names of the depth targets that `counts` satisfies."""
    ok = {pos for pos, n in need.items() if counts.get(pos, 0) + EPS >= n}
    ok |= {f for f, (members, n) in groups.items() if sum(counts.get(m, 0) for m in members) + EPS >= n}
    return ok


def depth_table(counts: dict[str, float], need: dict, groups: dict, backups: dict | None = None) -> list[dict]:
    """Per position: reliable players, target, and status. "thin" (no spare beyond the target) only
    applies where a backup is wanted; "surplus" means 2+ reliable players beyond the target."""
    backups = backups or {}
    rows = []
    for pos in ["QB", "RB", "WR", "TE", "K", "D/ST"]:
        if pos in need:
            have = round(counts.get(pos, 0), 2)
            rows.append({"position": pos, "reliable": have, "need": need[pos],
                         "status": "short" if have + EPS < need[pos]
                         else "thin" if backups.get(pos, 0) > 0 and have < need[pos] + 1 - EPS
                         else "surplus" if have >= need[pos] + 2 - EPS else "ok"})
    for f, (members, n) in groups.items():
        have = round(sum(counts.get(m, 0) for m in members), 2)
        rows.append({"position": f, "reliable": have, "need": n,
                     "status": "short" if have + EPS < n else "ok"})
    return rows


# ---------- the planner ----------

class _Roster:
    """Running state while moves are chosen: who is left, depth counts, used adds and drops."""

    def __init__(self, audit, slot_counts, need, groups, week, bye_weeks, protected):
        self.need, self.groups, self.week, self.bye = need, groups, week, bye_weeks
        self.active = [p for p in audit if p["lineup_slot"] != "IR"]
        self.protected = set(protected)
        capacity = sum(n for slot, n in slot_counts.items() if slot != "IR")
        self.open_spots = capacity - len(self.active)
        self.open_ir = slot_counts.get("IR", 0) - sum(p["lineup_slot"] == "IR" for p in audit)
        self.counts: dict[str, float] = {}
        for p in self.active:
            self.counts[p["position"]] = self.counts.get(p["position"], 0) + self.rel(p)
        self.dropped: set[int] = set()
        self.added: set[int] = set()

    def rel(self, p) -> float:
        return reliability(p, self.week, self.bye)

    def can_drop(self, d: dict, add: dict | None) -> bool:
        """Dropping d (while adding `add`) keeps every depth target that is met now."""
        if d["player_id"] in self.protected | self.dropped:
            return False
        before = met(self.counts, self.need, self.groups)
        after = dict(self.counts)
        after[d["position"]] = after.get(d["position"], 0) - self.rel(d)
        if add is not None:
            after[add["position"]] = after.get(add["position"], 0) + self.rel(add)
        return before <= met(after, self.need, self.groups)

    def surplus(self, pos: str) -> float:
        return self.counts.get(pos, 0) - self.need.get(pos, 0)

    def spares(self) -> list[dict]:
        """K / D/ST beyond what the lineup needs, lowest-ranked first, not protected."""
        out = []
        for pos in sorted(STREAM_POSITIONS):
            have = sorted((p for p in self.active if p["position"] == pos and self.rel(p) > 0),
                          key=lambda p: p["ros_pos_rank"] if p["ros_pos_rank"] is not None else 999)
            extra = len(have) - self.need.get(pos, 0)
            if extra > 0:
                out += [{**p, "kept": have[0]} for p in reversed(have[-extra:]) if p["player_id"] not in self.protected]
        return out

    def drop_order(self, spare_ids: set) -> list[dict]:
        """Who goes first when room is needed for a fill or a swap: spare K/D/ST, then players out
        long-term, then the lowest expert tier, then the position with the most surplus, then the
        worst overall rank. Starter and core tiers are never offered (spares excepted)."""
        cands = [p for p in self.active if p["player_id"] not in self.protected | self.dropped
                 and (p["player_id"] in spare_ids or p["tier"] in HOLE_DROP_TIERS
                      or p.get("injury_status") in LONG_TERM_OUT)]
        return sorted(cands, key=lambda p: (p["player_id"] not in spare_ids,
                                            p.get("injury_status") not in LONG_TERM_OUT,
                                            TIER_ORDER[p["tier"]], -self.surplus(p["position"]),
                                            -(p["overall_sort"] or UNRANKED_OVERALL)))

    def apply(self, add: dict | None, drop: dict | None) -> None:
        if drop is not None:
            self.dropped.add(drop["player_id"])
            self.counts[drop["position"]] = self.counts.get(drop["position"], 0) - self.rel(drop)
        if add is not None:
            self.added.add(add["player_id"])
            self.counts[add["position"]] = self.counts.get(add["position"], 0) + self.rel(add)


def protected_ids(review: dict) -> set[int]:
    """Players this week's lineup uses: its starters and the backup named for each uncertain one."""
    keep = {d["starter"]["player_id"] for d in review["decisions"]}
    keep |= {d["alternative"]["player_id"] for d in review["decisions"]
             if d["alternative"] and d["starter"].get("availability") == "uncertain"}
    return keep


def plan_moves(audit: list[dict], free_agents: list[dict], holes: list[dict], slots: list[str],
               slot_counts: dict[str, int], protected: set[int], bye_weeks: dict, phase: dict,
               cfg: dict, win: dict | None = None, locked: set | None = None) -> dict:
    """Choose this run's moves. Returns {"moves", "depth", "spares"}.

    `audit` is value.roster_audit() (my players with tier and availability); `free_agents` the
    waiver pool as dicts; `holes` the target week's hole fills (options best first); `protected`
    from protected_ids() plus anyone needed for an upcoming hole; `win` this week's matchup
    totals (my_mean, my_var, opp_mean, opp_var, err_sd) or None when there is no opponent.
    """
    week = phase["target_week"]
    backups = cfg.get("depth_backups", {})
    need, groups = depth_needs(slots, backups)
    r = _Roster(audit, slot_counts, need, groups, week, bye_weeks, protected)
    start_depth = depth_table(r.counts, need, groups, backups)
    spares = r.spares()
    spare_ids = {s["player_id"] for s in spares}
    locked = locked or set()
    usable = lambda a: (a["player_id"] not in r.added and a["player_id"] not in locked
                        and a.get("availability") != "out")
    base = (win_probability(win["my_mean"], win["my_var"], win["opp_mean"], win["opp_var"])
            if win is not None else None)
    moves = []

    def room_for(add, kind):
        """(room, drop, ir_move) for one add, taking the first safe option."""
        if r.open_spots > 0:
            r.open_spots -= 1
            return "open spot", None, None
        ir_ready = [p for p in r.active if p["player_id"] not in r.protected | r.dropped
                    and p.get("injury_status") == "INJURY_RESERVE"]
        if r.open_ir > 0 and ir_ready:
            r.open_ir -= 1
            r.dropped.add(ir_ready[0]["player_id"])  # leaves the active roster for the IR slot
            return "IR", None, ir_ready[0]
        for d in r.drop_order(spare_ids):
            # A depth swap at the same position only helps if it swaps in a more reliable, better-ranked player.
            if kind == "balance" and d["position"] == add["position"] and not (
                    r.rel(d) < r.rel(add) and (d["ros_pos_rank"] or 999) > (add["ros_pos_rank"] or 999)):
                continue
            if r.can_drop(d, add):
                return "drop", d, None
        return None, None, None

    # 1. Holes: an empty starting slot in the target week.
    for h in holes:
        options = [o for o in h["options"] if usable(o)]
        add = options[0] if options else None
        regular = [p for p in r.active if p["position"] == h["position"] and p.get("injury_status") not in LONG_TERM_OUT]
        m = {"kind": "hole", **{k: h[k] for k in ("week", "position", "have", "need")}, "options": options,
             "add": add, "room": None, "drop": None, "ir_move": None, "worth_it": False,
             "win_before": None if base is None else round(base, 3), "win_after": None,
             "stream": h["position"] in STREAM_POSITIONS and bool(regular),
             "regular": regular[0]["player_name"] if regular else None}
        if add is None:
            moves.append(m)
            continue
        room, drop, ir_move = room_for(add, "hole")
        m.update(room=room, ir_move=ir_move,
                 drop=None if drop is None else {**drop, "spare": drop["player_id"] in spare_ids})
        if room is not None:
            r.apply(add, drop)
        if win is not None:
            sd = win["err_sd"].get(add["position"], DEFAULT_SD)
            after = win_probability(win["my_mean"] + (add.get("projected_points_week") or 0.0),
                                    win["my_var"] + sd ** 2, win["opp_mean"], win["opp_var"])
            m["win_after"] = round(after, 3)
        # A free spot is always worth filling; a drop when he's spare, droppable or not playing
        # anyway, on a playoff bye (the fill is for next week's game, which can't be measured yet),
        # or when it moves this week's matchup. With no game at all (eliminated), nothing is urgent.
        m["worth_it"] = room in ("open spot", "IR") or (room == "drop" and not phase["no_game"] and (
            drop["player_id"] in spare_ids or drop["tier"] == "droppable" or r.rel(drop) == 0
            or phase["bye"] or (base is not None and m["win_after"] - base >= MOVES_MATCHUP)))
        moves.append(m)

    # 2. Upgrades: a free agent the experts rank clearly above one of my bench players.
    overall_gap, pos_gap = cfg["upgrade_min_overall_gap"], cfg["upgrade_min_pos_gap"]
    for group in [FLEX_GROUP, {"QB"}, {"K"}, {"D/ST"}]:
        flex = group == FLEX_GROUP
        key, gap = ("overall_sort", overall_gap) if flex else ("ros_pos_rank", pos_gap)
        value = lambda p: p[key] if p[key] is not None else UNRANKED_OVERALL
        adds = sorted((a for a in free_agents if a["position"] in group and a[key] is not None and usable(a)),
                      key=value)
        for add in adds:
            bench = sorted((p for p in r.active if p["position"] in group and p["player_id"] not in r.protected
                            and p["player_id"] not in r.dropped), key=value, reverse=True)
            drop = next((d for d in bench if r.can_drop(d, add)), None)
            if drop is None or value(add) + gap > value(drop):
                continue  # this add can't clear the bar against anyone safe to drop; try the next
            r.apply(add, drop)
            moves.append({"kind": "upgrade", "week": week, "position": add["position"], "add": add, "drop": drop,
                          "room": "drop", "worth_it": True,
                          "add_label": rank_label(add["position"], add["ros_pos_rank"]),
                          "drop_label": rank_label(drop["position"], drop["ros_pos_rank"]),
                          "gap": round(value(drop) - value(add), 1),
                          "compared_on": "overall" if flex else "position"})

    # 3. Depth: a position short of its target (any time), or thin in the playoffs while another
    #    position has 2+ spare players. Adds must be healthy and roster-worthy (depth tier or better).
    thresholds = cfg.get("tiers", {})
    for row in depth_table(r.counts, need, groups, backups):
        pos = row["position"]
        if pos not in need or pos in STREAM_POSITIONS:
            continue
        short = row["status"] == "short"
        thin = row["status"] == "thin" and phase["playoffs"] and any(
            r.surplus(q) >= 2 - EPS for q in need if q != pos)
        if not (short or thin):
            continue
        add = next((a for a in sorted((a for a in free_agents if a["position"] == pos and usable(a)
                                       and r.rel(a) == 1 and a["ros_pos_rank"] is not None),
                                      key=lambda a: a["ros_pos_rank"])
                    if tier(pos, a["ros_pos_rank"], thresholds) != "droppable"), None)
        if add is None:
            continue
        room, drop, ir_move = room_for(add, "balance")
        if room is None:
            continue
        r.apply(add, drop)
        moves.append({"kind": "balance", "week": week, "position": pos, "add": add, "room": room,
                      "drop": drop, "ir_move": ir_move, "worth_it": short,
                      "add_label": rank_label(pos, add["ros_pos_rank"]),
                      "drop_label": rank_label(drop["position"], drop["ros_pos_rank"]) if drop else None,
                      "reliable": row["reliable"], "target": row["need"]})

    return {"moves": moves, "depth": start_depth, "depth_after": depth_table(r.counts, need, groups, backups),
            "spares": [s for s in spares if s["player_id"] not in r.dropped]}


# ---------- the whole list must agree with itself ----------

def check_consistency(moves: list[dict], protected: set[int], depth_before: list[dict],
                      depth_after: list[dict], open_spots: int) -> list[str]:
    """Contradictions in a finished move list; empty when it is consistent."""
    problems = []
    drops = [m["drop"]["player_id"] for m in moves if m.get("drop")]
    adds = [m["add"]["player_id"] for m in moves if m.get("add") and m.get("room")]
    if len(drops) != len(set(drops)):
        problems.append("a player is dropped twice")
    if len(adds) != len(set(adds)):
        problems.append("a player is added twice")
    if set(drops) & set(protected):
        problems.append("a lineup starter or named backup is dropped")
    if set(drops) & set(adds):
        problems.append("a player is both added and dropped")
    for m in moves:
        if m.get("drop") and not m.get("add"):
            problems.append(f"drop of {m['drop']['player_name']} has nothing to fill the spot")
        if m.get("add") and m.get("room") is None and m["kind"] != "hole":
            problems.append(f"add of {m['add']['player_name']} has no roster spot")
    if sum(1 for m in moves if m.get("room") == "open spot") > max(open_spots, 0):
        problems.append("more open-spot adds than open spots")
    was_met = {row["position"] for row in depth_before if row["status"] != "short"}
    now_short = {row["position"] for row in depth_after if row["status"] == "short"}
    if was_met & now_short:
        problems.append(f"moves leave {', '.join(sorted(was_met & now_short))} short of its depth target")
    return problems
