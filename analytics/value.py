"""Player value for waivers and roster decisions, anchored on expert consensus.

How value is judged (see PLAN.md, research of 2026-10-28):
1. FantasyPros rest-of-season expert consensus (ECR) is the anchor. Position rank decides tiers;
   the overall PPR rank compares RB/WR/TE against each other for flex.
2. Replacement level is the best player on *this league's* waiver wire. A rostered player ranked
   below it is replaceable.
3. Usage (expected points, snap and target share trends) is the early warning for players the
   experts haven't caught up on yet: a watch list, never an alert on its own.

Which moves to make (hole fills, upgrades, depth swaps) and who is safe to drop is decided in
analytics.roster_plan, with one protected set and one depth check for all of them.
"""

import polars as pl


FLEX_GROUP = {"RB", "WR", "TE"}  # compared with each other through the overall ROS rank
UNRANKED_OVERALL = 999.0          # off the expert overall list: below every ranked player
LONG_TERM_OUT = {"INJURY_RESERVE", "SUSPENSION"}
TIER_NAMES = ("core", "starter", "depth", "droppable")
TIER_ORDER = {"droppable": 0, "depth": 1, "starter": 2, "core": 3}


def rank_label(position: str | None, rank) -> str:
    return f"{position}{int(rank)}" if position and rank is not None else "unranked"


def player_pool(data: dict, avail: dict, usage: pl.DataFrame) -> pl.DataFrame:
    """Every rostered player and free agent with expert ranks, availability and usage."""
    rostered = data["rosters"].select("player_id", "player_name", "position", "nfl_team", "team_id",
                                      "lineup_slot", "injury_status", "percent_owned")
    fa = (data["free-agents"].unique("player_id", keep="first")
          .select("player_id", "player_name", "position", "nfl_team", "injury_status", "percent_owned",
                  "projected_points_week")
          .with_columns(pl.lit(None, pl.Int64).alias("team_id"), pl.lit("FA").alias("lineup_slot")))
    pool = pl.concat([rostered, fa], how="diagonal_relaxed").unique("player_id", keep="first")

    ros = data["fp-ros"].select("espn_id", "position", "nfl_team", "ros_pos_rank", "ros_overall_ecr", "sd")
    week = data["fp-week"].select("espn_id", "position", "nfl_team", "week_pos_rank", "start_sit_grade")
    # Individual players join on ESPN id; D/STs (no id in the crosswalk) join on team.
    def attach(df, ranks):
        by_id = ranks.filter(pl.col("espn_id").is_not_null()).drop("position", "nfl_team").unique("espn_id")
        by_team = ranks.filter(pl.col("position") == "D/ST").drop("espn_id").unique("nfl_team")
        players = df.filter(pl.col("position") != "D/ST").join(by_id, left_on="player_id", right_on="espn_id", how="left")
        dst = df.filter(pl.col("position") == "D/ST").join(by_team.drop("position"), on="nfl_team", how="left")
        return pl.concat([players, dst], how="diagonal_relaxed")

    pool = attach(attach(pool, ros), week)
    a = pl.DataFrame([{"player_id": k, **{c: v.get(c) for c in ("availability", "availability_reason", "news_headline",
                                                                   "news_signal")}}
                      for k, v in avail.items()], schema_overrides={"news_headline": pl.Utf8, "news_signal": pl.Utf8,
                                                                     "availability_reason": pl.Utf8})
    pool = pool.join(a, on="player_id", how="left").with_columns(pl.col("availability").fill_null("active"))
    u = usage.select("espn_id", "xfp_recent", "fp_recent", "games_recent", "snap_pct_recent", "snap_pct_trend",
                     "target_share_recent", "target_share_trend")
    return pool.join(u, left_on="player_id", right_on="espn_id", how="left").with_columns(
        pl.col("ros_overall_ecr").fill_null(UNRANKED_OVERALL).alias("overall_sort"))


def tier(position: str, ros_rank, thresholds: dict) -> str:
    if ros_rank is None:
        return "droppable"
    core, starter, depth = thresholds.get(position, (5, 12, 20))
    return "core" if ros_rank <= core else "starter" if ros_rank <= starter else "depth" if ros_rank <= depth else "droppable"


def waiver_pool(pool: pl.DataFrame) -> pl.DataFrame:
    """Free agents worth considering: ranked by the experts, not out long-term, and not out this
    week (a player who can't play can't fill a hole, and shouldn't set the bar that marks my
    players droppable; injured stashes go on the watch list instead)."""
    return pool.filter((pl.col("lineup_slot") == "FA") & pl.col("ros_pos_rank").is_not_null()
                       & ~pl.col("injury_status").is_in(list(LONG_TERM_OUT)).fill_null(False)
                       & (pl.col("availability") != "out"))


def replacement_level(pool: pl.DataFrame) -> dict[str, dict]:
    """Best free agent at each position: the bar every rostered player is measured against."""
    best = waiver_pool(pool).sort("ros_pos_rank").unique("position", keep="first")
    return {r["position"]: r for r in best.iter_rows(named=True)}


def roster_audit(pool: pl.DataFrame, team_id: int, thresholds: dict, repl: dict, pos_gap: int) -> list[dict]:
    """Each of my players with an expert tier; replaceable if a free agent at his position is clearly better."""
    out = []
    mine = pool.filter(pl.col("team_id") == team_id).sort("position", "ros_pos_rank", nulls_last=True)
    for p in mine.iter_rows(named=True):
        t = tier(p["position"], p["ros_pos_rank"], thresholds)
        best_fa = repl.get(p["position"])
        beaten_by_fa = best_fa is not None and (p["ros_pos_rank"] is None or
                                                best_fa["ros_pos_rank"] + pos_gap <= p["ros_pos_rank"])
        if beaten_by_fa and t != "core":
            t = "droppable"
        out.append({**p, "tier": t, "ros_label": rank_label(p["position"], p["ros_pos_rank"]),
                    "best_fa": best_fa["player_name"] if best_fa else None,
                    "best_fa_label": rank_label(best_fa["position"], best_fa["ros_pos_rank"]) if best_fa else None,
                    "starting": p["lineup_slot"] not in ("BE", "IR")})
    return out



def watch_list(pool: pl.DataFrame, team_id: int, upgrade_ids: set, limit: int) -> list[dict]:
    """Early warnings: usage rising on free agents the experts haven't moved up yet, and injured
    free agents worth stashing. Shown on the page only."""
    bench = pool.filter((pl.col("team_id") == team_id) & (pl.col("lineup_slot") == "BE")
                        & pl.col("position").is_in(list(FLEX_GROUP)))
    floor = bench["xfp_recent"].min() if bench.height else None
    # RB/WR/TE only: in a one-QB league a backup QB's snap jump isn't actionable.
    fa = pool.filter((pl.col("lineup_slot") == "FA") & pl.col("position").is_in(list(FLEX_GROUP))
                     & ~pl.col("player_id").is_in(list(upgrade_ids)))
    out = []
    for p in fa.iter_rows(named=True):
        reasons = []
        if p["injury_status"] in LONG_TERM_OUT and p["ros_pos_rank"] is not None and p["ros_pos_rank"] <= 30:
            reasons.append(f"injured, but experts rank him {rank_label(p['position'], p['ros_pos_rank'])} for the rest of the season: stash candidate")
        elif (p["games_recent"] or 0) >= 2:
            if (p["snap_pct_trend"] or 0) >= 0.15:
                reasons.append(f"snap share up {p['snap_pct_trend'] * 100:.0f} pts")
            if (p["target_share_trend"] or 0) >= 0.07:
                reasons.append(f"target share up {p['target_share_trend'] * 100:.0f} pts")
            if reasons and floor is not None and (p["xfp_recent"] or 0) < floor:
                reasons = []  # rising, but still below what my bench already gives
        if reasons:
            out.append({**p, "reasons": reasons, "ros_label": rank_label(p["position"], p["ros_pos_rank"])})
    out.sort(key=lambda r: (r["ros_pos_rank"] is None, r["ros_pos_rank"] or 0, -(r["xfp_recent"] or 0)))
    return out[:limit]





def evaluate(data: dict, avail: dict, usage: pl.DataFrame, team_id: int, cfg: dict, slots: list[str]) -> dict:
    thresholds = {pos: tuple(v) for pos, v in cfg["tiers"].items()}
    pool = player_pool(data, avail, usage)
    repl = replacement_level(pool)
    top = waiver_pool(pool).sort("ros_pos_rank").group_by("position", maintain_order=True).head(3)
    return {
        "top_free_agents": {pos: [{**r, "ros_label": rank_label(pos, r["ros_pos_rank"])}
                                  for r in top.filter(pl.col("position") == pos).iter_rows(named=True)]
                            for pos in ["QB", "RB", "WR", "TE", "K", "D/ST"]},
        "ros_scraped": data["fp-ros"]["scrape_date"].max(),
        "week_scraped": data["fp-week"]["scrape_date"].max(),
        "replacement": {pos: {"name": r["player_name"], "label": rank_label(pos, r["ros_pos_rank"])}
                        for pos, r in repl.items()},
        "audit": roster_audit(pool, team_id, thresholds, repl, cfg["upgrade_min_pos_gap"]),
        "pool": pool,
    }
