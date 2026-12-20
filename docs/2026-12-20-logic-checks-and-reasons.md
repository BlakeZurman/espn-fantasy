# 2026-12-20: Logic checks for lineup and add/drop recommendations, and clearer reasons

Autopilot run (owner said "autopilot"). Trigger: the report told the owner to drop RB Quinshon Judkins
(overall 113) for WR Keenan Allen (overall 78) while the roster is thin at RB and deep at WR.

## Why it happened

`analytics/roster_plan.py` step 2 ("Upgrades") treats RB/WR/TE as one pool compared on FantasyPros
overall rank. It takes the worst-ranked bench player of *any* of those positions and swaps when the free
agent is 25+ spots better (78 + 25 <= 113). Position need never enters, except through `can_drop`, which
only blocks a drop that breaks a depth target that is met *right now*. RB being already short, or WR
already being in surplus, does not stop it. `docs/DECISIONS.md` (2026-12-15) says these cross-position
swaps were rejected, but the code still does them.

## Steps

1. **Logic-check suite** `tests/test_logic_checks.py`: plain rules a fantasy expert would agree with,
   each a small hand-built roster run through `plan_moves` / `lineup.review`. Run it on the current code
   first, so it shows what the app checks today and what it fails. Rules:
   - A. Never drop a player at a position that is short or thin to add a player at a different position.
     (The Judkins/Allen case, rebuilt from the real roster on the published site.)
   - B. Never spend a drop to add at a position that already has surplus, unless it replaces a worse
     player at that same position.
   - C. A same-position upgrade with a clear expert gap is still recommended.
   - D. A cross-position swap is allowed only when the dropped position keeps a spare after the
     drop and the added position isn't in surplus.
   - E. No drop leaves a position below its target when it was not already (existing) and no drop
     lowers a position that is already below target.
   - F. Lineup: never start an OUT / bye / IR player when a healthy one is on the bench; every slot is
     filled; the flex takes the best remaining projection.
   - G. Lineup starters and their named backups are never dropped (existing rule, re-checked).
   - H. Hole fills drop from the position with the most surplus first.
2. **Expert audit** `docs/2026-12-20-logic-audit.md`: for each rule, what the app did before and after,
   and whether experts would call the roster better or worse (positional scarcity, RB injury rates,
   bench construction in the playoffs, rest-of-season ranks compared within a position). The research
   comes from a subagent and its sources are cited.
3. **Fix the move engine** (`analytics/roster_plan.py`):
   - Upgrades: same position compares as today (overall rank, gap 25, for RB/WR/TE; position rank
     for QB/K/DST). A cross-position swap needs rule D as well.
   - `can_drop`: also refuse a drop that lowers a position already below its target (unless the add is
     the same position).
   - No config changes. No deletions or renames of existing functions.
4. **Clearer reasons** (`report.py`, `analytics/lineup.py` reason strings, `analyze.move_text`):
   - Every add/drop says, in plain words: why this player (expert rank at his position and overall), why
     that drop (rank, and that his position still has enough depth), and depth before and after for both
     positions ("RB: 3 reliable for 4 wanted, so no RB is dropped").
   - Lineup reasons lead with the plain verdict and the numbers ("Start X over Y: projected 3.1 more
     points; Y beats him only 22% of the time").
   - Existing tests that assert the old wording are updated to match the new wording.
5. **Check**: full `pytest` (existing plus new tests); render the report from a fixture and read the
   new text; kit:verifier, kit:code-reviewer, kit:refuter; fix kept findings.
6. Record the decision in `docs/DECISIONS.md`, add a line to the PLAN.md changelog, commit on `main`.
   No push.

## Deletions, overwrites, renames

None planned. The test wording updates in step 4 overwrite old expected strings, and that is listed here.

## Decided without the owner

- **Cross-position swaps are allowed only with surplus.** Banning them outright (the 2026-12-15 wording)
  would also block "drop my 7th WR for a needed RB", which experts would want. So the rule is need-based.
- **The same-position threshold stays at 25 overall spots** (or 5 at the position for QB/K/DST).
  Changing it would change many recommendations at once, and this task is about positional need.
- **Real data:** there are no local extracts and no ESPN cookies here. The Judkins/Allen check is
  rebuilt from the public report site's roster and ranks. Running the live pipeline is left to the owner
  or to CI.
- **Python:** the local venv uses Python 3.14. CI runs 3.11, and the code uses no 3.12+ features.
