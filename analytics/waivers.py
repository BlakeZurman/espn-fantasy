"""Waiver targets ranked on usage, plus the roster holes they would fill.

Ranking metric for QB/RB/WR/TE is recent expected fantasy points (xFP) from usage: in the
2026 data it predicted next-week points better than recent actual points, most of all for
waiver-tier players (corr 0.46 vs 0.40). K and D/ST have no usage data and use ESPN's
projection for the coming week.
"""

import polars as pl

from analytics.data import UNAVAILABLE, USAGE_POSITIONS
from analytics.lineup import starting_slots


def out_ids(avail: dict | None, players: pl.DataFrame) -> set[int]:
    """Players out this week: from analytics.availability when given, else the ESPN tag."""
    if avail is not None:
        return {pid for pid, a in avail.items() if a["availability"] == "out"}
    return set(players.filter(pl.col("injury_status").is_in(list(UNAVAILABLE)))["player_id"])


def roster_holes(rosters: pl.DataFrame, roster_slots: pl.DataFrame, team_id: int,
                 current_week: int, weeks_ahead: int = 3, avail: dict | None = None) -> list[dict]:
    """Weeks where my available players at a position fall short of the starting slots.

    Players out this week count against the current week only; injured reserve against every week.
    """
    out_now = out_ids(avail, rosters)
    slots = starting_slots(roster_slots)
    positions = set(rosters["position"].drop_nulls())  # "D/ST" is a position; "RB/WR/TE" is a flex slot
    need = {pos: slots.count(pos) for pos in set(slots) if pos in positions}
    flex = [s for s in slots if s not in positions]
    mine = rosters.filter((pl.col("team_id") == team_id)).to_dicts()
    holes = []
    for week in range(current_week, current_week + weeks_ahead):
        def ok(p):
            if p["bye_week"] == week or p["injury_status"] == "INJURY_RESERVE" or p["lineup_slot"] == "IR":
                return False
            return not (week == current_week and p["player_id"] in out_now)
        have = {pos: sum(1 for p in mine if p["position"] == pos and ok(p)) for pos in need}
        for pos, n in need.items():
            if have[pos] < n:
                holes.append({"week": week, "position": pos, "have": have[pos], "need": n})
        for f in flex:
            positions = f.split("/")
            spare = sum(max(have.get(pos, 0) - need.get(pos, 0), 0) for pos in positions)
            if spare < flex.count(f):
                holes.append({"week": week, "position": f, "have": spare, "need": flex.count(f)})
    return holes


def candidates(data: dict, usage: pl.DataFrame, team_id: int, low_owned_pct: float,
               avail: dict | None = None) -> pl.DataFrame:
    """Every free agent with usage, value, gain over my weakest player, and hidden-value flags."""
    fa = data["free-agents"].unique("player_id", keep="first")
    rosters = data["rosters"]

    # Teammates who are out open a role: same NFL team and position, recent snap share >= 50%.
    pool = pl.concat([
        rosters.select("player_id", "player_name", "position", "nfl_team", "injury_status"),
        fa.select("player_id", "player_name", "position", "nfl_team", "injury_status"),
    ]).join(usage.select("espn_id", "snap_pct_recent"), left_on="player_id", right_on="espn_id", how="left")
    out_now = list(out_ids(avail, pool))
    openings = (
        pool.filter(pl.col("player_id").is_in(out_now) & (pl.col("snap_pct_recent") >= 0.5))
        .group_by("nfl_team", "position").agg(pl.col("player_name").alias("out_teammates"))
    )

    value = (pl.when(pl.col("position").is_in(USAGE_POSITIONS) & pl.col("xfp_recent").is_not_null())
             .then(pl.col("xfp_recent")).otherwise(pl.col("projected_points_week")))
    mine = (
        rosters.filter((pl.col("team_id") == team_id) & (pl.col("lineup_slot") != "IR"))
        .join(data["upcoming-lineups"].select("player_id", pl.col("projected_points").alias("projected_points_week")),
              on="player_id", how="left")
        .join(usage, left_on="player_id", right_on="espn_id", how="left")
        .with_columns(value.alias("value"))
        .group_by("position").agg(pl.col("value").min().alias("my_weakest_value"),
                                  pl.col("player_name").sort_by("value").first().alias("my_weakest"))
    )

    out = (
        fa.join(usage, left_on="player_id", right_on="espn_id", how="left")
        .join(openings, on=["nfl_team", "position"], how="left")
        .join(mine, on="position", how="left")
        .with_columns(value.alias("value"), pl.col("my_weakest_value").fill_null(0.0))
        .with_columns(
            (pl.col("value") - pl.col("my_weakest_value")).round(2).alias("gain_over_my_weakest"),
            ((pl.col("xfp_minus_fp") >= 3) & (pl.col("games_recent") >= 2)).fill_null(False).alias("usage_beats_production"),
            ((pl.col("snap_pct_trend") >= 0.10) | (pl.col("target_share_trend") >= 0.05)).fill_null(False).alias("rising_role"),
            pl.col("out_teammates").is_not_null().alias("role_opening"),
            (pl.col("percent_owned").fill_null(0) < low_owned_pct).alias("low_owned"),
            pl.col("player_id").is_in(out_now).alias("unavailable"),
        )
        .with_columns(
            ((pl.col("usage_beats_production") | pl.col("rising_role") | pl.col("role_opening"))
             & pl.col("low_owned") & ~pl.col("unavailable")).alias("hidden_value"),
            pl.col("out_teammates").list.join(", "),
        )
    )
    return out.sort("gain_over_my_weakest", descending=True, nulls_last=True)


def shortlist(cands: pl.DataFrame, holes: list[dict], top_n: int) -> dict:
    """Top adds per position, the hidden-value list, and adds that fill a roster hole."""
    ok = cands.filter(~pl.col("unavailable") & pl.col("value").is_not_null())
    by_position = {pos: ok.filter(pl.col("position") == pos).head(top_n)
                   for pos in ok["position"].unique().sort()}
    # Ranked against my own roster so high-scoring positions (QB) don't crowd the list.
    hidden = ok.filter(pl.col("hidden_value")).sort("gain_over_my_weakest", descending=True).head(top_n * 2)
    fills = []
    known = set(cands["position"].drop_nulls())
    for h in holes:
        positions = [h["position"]] if h["position"] in known else h["position"].split("/")
        best = (ok.filter(pl.col("position").is_in(positions) & (pl.col("bye_week") != h["week"]))
                .sort("value", descending=True).head(3))
        fills.append({**h, "options": best.select("player_id", "player_name", "position", "nfl_team", "value",
                                                   "projected_points_week", "percent_owned").to_dicts()})
    return {"by_position": by_position, "hidden": hidden, "hole_fills": fills}
