# 2026-12-20: Logic audit of the add/drop and lineup engine

Plan: `docs/2026-12-20-logic-checks-and-reasons.md`. Checks: `tests/test_logic_checks.py` (17 tests, rules A-H).
Each test was run first on the old engine (`analytics/roster_plan.py` at HEAD), then on the fixed one.

- Old engine: **9 failed, 8 passed**.
- New engine: **17 passed**; full suite `.venv/Scripts/python -m pytest -q` → 107 passed, 10 skipped
  (was 90 passed, 10 skipped; no existing test changed).

## Expert sources used

| # | Principle (paraphrased) | Source |
|---|---|---|
| 1 | Overall rank is a draft-value list; in-season cross-position calls should use flex ranks or projections | FantasyPros tools FAQ, https://www.fantasypros.com/tools/ |
| 2 | A player's value is points over the best free option at **his own** position | Football Nation USA, https://www.footballnationusa.com/post/replacement-level-fantasy-football |
| 3 | Start waiver spending at your weak positions; don't copy universal rankings without roster context | RotoBaller, https://www.rotoballer.com/who-should-i-pickup-fantasy-football-waiver-wire |
| 4 | Roster need drives waiver spending; RB opportunity matters most | SI, https://www.si.com/nfl/2018/08/29/fantasy-football-waiver-wire-strategy |
| 5 | At a scarce position a lower-ranked player can be worth more (value-based drafting) | Subvertadown, https://subvertadown.com/article/guide-to-understanding-the-different-baselines-in-value-based-drafting-vbd-vols-vs-vorp-vs-man-games-and-beer- |
| 7 | RBs miss more games than WRs (about 2.8 vs 2.1 a season; top RBs much more) | PFF, https://www.pff.com/news/fantasy-football-metrics-that-matter-rb1-vs-wr1 |
| 8 | A 6th or 7th WR you'd never start is a wasted bench slot | SI (Fabs), https://www.si.com/fantasy/fabs-fantasy-football-playoffs-to-do-list |
| 9 | Get RB insurance before the playoffs | ESPN (Bowen), https://www.espn.com/espn/print?id=47023923 |
| 10 | In the playoffs, backup RBs beat unstartable players at other positions | CBS, https://www.cbssports.com/fantasy/football/news/fantasy-football-2026-playoff-planner-best-waiver-wire-options/ |
| 11 | Don't hold players you can't trust to start; use the slot where you're short | NBC Sports, https://nbcsports.com/fantasy/football/news/fantasy-football-playoffs-what-is-a-sabotage-drop-and-how-can-it-help-you-win |
| 12 | Not every handcuff is worth a spot (committee backfields) | FantasyPros week 15, https://www.fantasypros.com/2026/12/fantasy-football-waiver-wire-advice-players-to-add-stash-drop-week-15-2026/ |
| 16 | Questionable: line up a backup; Out: move on | ESPN beginners guide, https://www.espn.com/fantasy/football/story/_/id/38300276/how-play-fantasy-football-beginners |

## Rule by rule

"Old" / "New" = what `plan_moves` recommended on that test's roster.

| Rule | What it checks | Old engine | New engine | Expert verdict |
|---|---|---|---|---|
| A (real case) | Don't drop at a short/thin position to add another position. Real week-16 roster, Judkins out for week 16 only | **Fail**: add Keenan Allen (WR), drop Judkins (RB). With the two backups unprotected it went further: drop Hill for Allen and Judkins for Mumpfield (both RBs) | Pass: no move | New is better: RB was already short and WR in surplus (sources 3, 4, 8, 9, 10) |
| A (healthy Judkins) | Same, Judkins healthy (RB 3.71 of 3, thin) | Pass: no move (the old depth check caught it, because dropping him would break a target met today) | Pass: no move | Same either way |
| A (generic) | RB 4 of 3, WR 6 of 3; a WR ranked 60 is available | **Fail**: drop RB4 for the WR | Pass: no move | New is better: RB would be left with no spare (7, 9) |
| B | No drop to add at a surplus position, unless it replaces a worse player there | **Fail**: drop backup TE for a 7th WR | Pass: no move | New is better (8, 11) |
| B (allowed side) | WR beats my worst WR by 30 spots | **Fail**: dropped the TE instead of the worse WR | Pass: WR-for-WR swap | New is better: same upgrade, no position loses depth |
| C | Same-position upgrade with a clear gap (RB 60 vs RB 130) | **Fail**: dropped the backup TE (worst overall) instead of RB4 | Pass: RB-for-RB swap | New is better (2, 5) |
| C (bar) | Gap under 25 spots → no move | Pass | Pass | Same |
| D (allowed) | RB 6 of 3, WR 4 of 3: drop 6th RB for a much better WR | Pass on the move; **fail** only because the move lacked the new explanation fields | Pass, with `same_position: false` and before/after depth | Same move; experts agree (8, 11) |
| D (blocked) | RB 4 of 3, WR 3 of 3: no RB drop for a WR | **Fail**: drop RB4 for the WR | Pass: no move | New is better (7, 9) |
| E (existing) | No drop takes a met position below target | Pass | Pass | Same |
| E (new) | No drop deepens a shortage: RB 2 of 3, empty TE slot | **Fail**: dropped RB3 to fill the TE hole | Pass: reports "no safe drop" for the TE hole | New is better for RB depth; the owner must free a spot by hand (see limitations) |
| F | Lineup never starts OUT/bye/IR over a healthy player; every slot filled; flex = best remaining projection | Pass | Pass (lineup code unchanged) | Agrees with 16 and 1 |
| G | Starters and named backups never dropped | Pass | Pass | Agrees with 16 |
| H | Hole fills drop from the position with the most surplus first | Pass (drops a WR from 6 of 3, not an RB from 5 of 3) | Pass | Agrees with 5 |

## The Judkins / Keenan Allen case

**What the old engine did, in plain words.** The engine kept one waiting list for RB, WR and TE
together and sorted it by FantasyPros' *overall* rank, which mixes positions. It took the
worst-ranked bench player it was allowed to drop (Judkins, #113) and compared him with the best
free agent (Keenan Allen, #78). 113 minus 78 is 35, more than the 25-spot bar, so it said swap.

The only brake was the depth check: "don't drop someone if that breaks a position target that is
met today". Two things made the brake miss:

1. RB was **already** below its target (2.71 reliable players of 3 wanted), so there was no "met
   today" target to protect. The check only stopped you falling off a cliff, not digging deeper
   once you were already below it.
2. Judkins was out for week 16 only. A player who is out counts 0 that week, so removing him
   changed the week-16 RB count by nothing. The engine had no idea he comes back for week 17.

An analogy: a bakery short on bread flour decides to throw out a bag of flour that's still sealed
because it's "worth less" than a sixth bag of sugar, comparing price tags across ingredients
instead of asking what it actually runs out of.

**What experts say.** Rank across positions is the wrong yardstick in season (source 1); value is
measured against the replacement at the *same* position (2, 5); fix weak positions first (3, 4);
RBs get hurt more often, so playoff rosters want RB insurance (7, 9, 10); a 7th WR rarely plays
(8, 11). Dropping Judkins for Allen makes this roster worse.

**What the new engine does on that roster.** Running `plan_moves` on the fixture
(`REAL_W16` in `tests/test_logic_checks.py`, week-16 target, playoff bye):

- Judkins out for week 16: **no moves**. Depth after: RB 2.71 of 3 (short), WR 6.71 of 3 (surplus).
- Judkins healthy: **no moves**. RB 3.71 (thin), WR 6.71 (surplus).
- Same, with Hill and Meyers not treated as named backups: **no moves** (old engine: two WR-for-RB swaps).

Why nothing else: Allen, Mumpfield and Douglas (WRs) only beat the worst WR (Lemon, #95) by
17, 15 and 12 spots, under the 25-spot bar, and WR is in surplus so they can't take a non-WR's
spot. The free-agent RBs (Dowdle RB43, Kaytron Allen RB44) rank below "droppable" for an RB
(worse than RB40), so the depth step won't spend a spot on them; Kincaid (TE10, #108) doesn't
clear 25 spots against anyone safe to drop.

## What changed in the engine (`analytics/roster_plan.py`)

- **Upgrades (RB/WR/TE):** a drop at the free agent's own position is tried first (overall rank,
  25-spot gap, as before). Only if none clears the bar, a drop at another position is considered,
  and only when (a) that position still has a spare after the drop, both this week and for the
  rest of the season, (b) the free agent's position isn't already in surplus, and (c) the flex
  target stays met. QB/K/D/ST upgrades are unchanged.
- **Rest-of-season count:** new `ros_reliability`: a player out short-term counts 1, IR or
  suspended counts 0. Used for "is this position short" in the checks above.
- **`can_drop`:** also refuses a drop that lowers a position already below its target (this week
  or rest of season) unless the add is at that same position. This affects hole fills and depth
  swaps too, not only upgrades.
- **Explanation data on each upgrade:** `same_position` and `depth_effect` (for the drop's and
  add's positions: reliable before/after, need, status before/after), for the report to use.
- New helper `position_status`, which `depth_table` now calls (same output as before).

## Remaining limitations (honest list)

- **Still rank-based, not points-over-replacement.** Same-position calls still use FantasyPros
  overall rank with a 25-spot bar; experts would rather compare projected points over the best
  free agent at that position (sources 1, 2).
- **No RB insurance add on the real roster.** RB is short, but no free-agent RB is ranked RB40 or
  better, so nothing is suggested. Some experts (9, 10) would still grab the best available RB
  for Lemon (the 7th WR). Whether a low-ranked handcuff is worth it depends on the backfield (12),
  which the app does not model.
- **Hole fills can now come back "no safe drop"** when the only droppable player sits at a short
  position; the owner then has to choose by hand.
- **The real case is rebuilt from the published report, not a live extract.** Judkins' week-16
  status (out short-term) is inferred from the depth table (2.71 = Gibbs 1 + Perine 0.71 + Hill 1);
  which players were the named backups is also inferred. Not yet run against a fresh ESPN pull.
- **Report wording is not changed here** (plan step 4); the new `depth_effect` data is ready for it.
