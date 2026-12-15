# Plan: fix how the app recommends roster moves, test it, and add a research agent

Date: 2026-12-15. Status: **sections 2-4 approved and built 2026-12-15** (commit e9f33b2).
**Section 5: option A built 2026-12-15, tested live on three models, then switched OFF** by the
owner the same day (`[research] enabled = false`, commit d317a0c). See "Option A as built" and
"Live test runs" in section 5.

Changes from this plan during the build:
- Depth target is **1** reliable backup at RB (not 2): the measured miss rates show one backup
  covers ~98% of weeks (`docs/2026-12-15-roster-research.md`). It's one number in `config.toml`.
- Players "in concussion protocol" count at the questionable rate (0.71), not 0: no published rate
  for them exists, and the plan said not to invent numbers.
- `value.upgrades`, `value.make_room`, `value.spare_streamers` and `value.min_keep_from_slots`
  were removed from `analytics/value.py`, and their logic now lives in `analytics/roster_plan.py`.
  The plan said "rewritten, not deleted"; the functions moved rather than being rewritten in place.
  Their old tests in `tests/test_value.py` became `tests/test_roster_plan.py`.
- A standalone "drop your spare D/ST" line is gone. A spare is the first drop only when a pickup
  needs room.

## 1. What is wrong (found on today's real data, week 15)

Rebuilt locally with `pipeline.py --job refresh --dry-run` (no publish). Your roster:

| Position | Players | Notes |
|---|---|---|
| QB | Jordan Love, Jayden Daniels | |
| RB | Gibbs (Q, ankle), Judkins (Q, concussion), Hill, Vaki (Q, concussion), J. Love (IR) | only **one** healthy RB |
| WR | Collins, Burden, Evans (Q), Meyers, Shakir, Tyson, Keenan Allen | **seven** WRs |
| TE, K, D/ST | Kittle, Reichard, Seahawks | |

What the app says, and why it's wrong:

1. **"Add Makai Lemon (WR45), drop Justice Hill (RB47)."** Hill is your only healthy RB. The same
   page names him as **Judkins' backup**. Cause: `value.upgrades()` puts RB, WR and TE in one pool
   and compares them on one overall rank. It counts questionable players as healthy depth
   (4 "healthy" RBs against a minimum of 3). It also doesn't protect this week's named backups,
   which `make_room()` does protect. The two functions use different rules.
2. **"Drop your spare D/ST" with nothing to add in its place.** `value.spare_streamers()` frees the
   spot but nothing fills it. An empty bench spot is worth nothing. In December a second D/ST with
   a good playoff matchup is a normal stash, which the research below supports.
3. **Contradicting advice.** Lineup changes, waiver upgrades, spare drops and hole fills are four
   separate calculations, each with its own "who is protected" list. Nothing checks the finished
   "Do this" list as a whole, so one player can be benched, named as a backup and dropped in the
   same run.
4. **It doesn't know you have a playoff bye.** The league has a 6-team playoff, and teams 1 and 12
   (you) have no week-15 opponent. The page shows "team None, 0.0, 100% chance to win", and every
   close call reads "100% vs 100%". This week's lineup counts for nothing. The advice should be
   aimed at the week 16 semifinal.

The code reviewer's findings on the existing logic are in section 6.

## 2. Research: what a healthy roster looks like

- The only simulation study found, [4for4's "value of a bench
  player"](http://www.4for4.com/fantasy-football/2015/preseason/what-value-bench-player-fantasy-football-part-iii)
  (2015, best ball), found that a 5-spot bench adds the most value as about **1 QB, 1 RB, 2 WR,
  1 D/ST**. At 6-7 spots, the next picks are a **second backup RB** and a backup TE. In
  start-and-sit leagues the extra spots go to RB/WR upside.
- Experts disagree on the RB/WR split ([CBS](https://www.cbssports.com/fantasy/football/news/2019-fantasy-football-draft-prep-rb-strategy-and-tiers-1-0)
  leans RB-heavy; recent mocks use 3 RB + 3 WR benches). They all agree on backups at both RB and
  WR, never a bench full of one position.
- **Injury cover is a real need at RB.** Over the last 5 seasons at least a third of RB1s missed 3
  or more games ([Fantasy Dutchman](https://thefantasydutchman.com/drafting-handcuff-rbs-valuable-or-just-a-myth/)).
  Pure handcuffs pay off less often than people expect, so depth should be **startable players**,
  not only handcuffs ([PlayerProfiler](https://www.playerprofiler.com/article/the-definitive-case-against-handcuffs/)).
- **Playoffs change the bench's job.** Byes are over after week 14, so a 4th or 5th WR who will
  never start scores nothing for you. December benches are for handcuffs, streamers and players
  returning from injury. The test is: "for each bench player, name the playoff week you'd start
  him" ([RotoWire](https://www.rotowire.com/football/article/strategy-for-fantasy-football-playoffs-100437),
  [Waiver Wizard](https://fantasywaiverwizard.com/blog/fantasy-playoff-preparation)).
- **K and D/ST:** stream them, but pick next week's good matchup up early. A two-D/ST rotation late
  in the season is a recognized move, and dropping a D/ST you'll need for the semifinal is a
  mistake ([Waiver Wizard](https://fantasywaiverwizard.com/learn/streaming-defenses-kickers)).

Step 1 of the build extends this: a few more sources on RB/WR depth by roster size, and the 2026
in-season injury rates measured from nflverse data we already pull (how often a starter at each
position misses a given week). That rate sets the depth targets below instead of a guess.

### The rule set this gives (the "healthy roster" target)

For this league (QB, 2 RB, 2 WR, TE, FLEX, D/ST, K; 7 bench; 1 IR):

| Position | Starters | Backups to keep (regular season) | In the playoffs |
|---|---|---|---|
| RB | 2 (+ flex share) | 2 **reliable** | 2, plus the handcuff to a playoff starter if one is free |
| WR | 2 (+ flex share) | 2 | 1-2: extra WRs who'd never start become drops first |
| QB | 1 | 1 only if the starter has a bye or injury risk ahead | same |
| TE | 1 | 0 (1 if the starter is out or on bye ahead) | same |
| K, D/ST | 1 | 0 | 1 extra D/ST or K **only** if he has the better matchup in an upcoming playoff week |

**Reliable** means the player is expected to play. A questionable player counts as about 0.7 of a
player (the 71% play rate already in the app). A player in concussion protocol, doubtful or out
counts as 0. Exact weights are set in build step 1 from the injury-rate numbers.

How every recommendation uses it:
- **Surplus and need.** Each position is over target (surplus), at target, or under target (need).
- **Drops come from surplus first.** A drop that would put a position under target is never
  offered, however good the add.
- **Adds go to need first.** At a surplus position, an add must beat your worst player *at that
  same position* (WR for WR). It is no longer judged against the worst player anywhere on the
  bench.
- **Every drop has a named add,** and every add has a named drop or an open spot. "Drop X" alone is
  never shown.
- **The playoff test.** In weeks 15-17, a bench player with no upcoming week where he'd start (or
  cover an injury or bye) is the first drop.

## 3. One engine instead of four (design)

New module `analytics/roster_plan.py` makes **one consistent set of moves per run**:

1. Build the lineup for the week that matters: this week, or **next week if you have a playoff
   bye**. Eliminated teams get a "season over" note.
2. Build one **protected set**: lineup starters, the named backup for each questionable starter,
   and the hole fills for the next 3 weeks.
3. Work out surplus and need per position against the targets above.
4. Pick moves: hole fills, then same-position upgrades, then surplus-to-need swaps, then K/D/ST
   streams for the next playoff matchup. Each move is an (add, drop or open spot) pair, and the
   pairing respects the protected set and the targets.
5. **Check the whole list before showing it** (`check_consistency`). If any rule below fails,
   remove the move and log why, instead of showing contradicting advice:
   - no player is both dropped and started, benched-then-dropped, or named as a backup;
   - every drop is paired with an add or a stated reason;
   - after all moves, no position is under target;
   - roster size stays within the limit.

`value.upgrades`, `value.make_room` and `value.spare_streamers` become thin parts of this engine
(**rewritten, not deleted**); their outputs keep the same shape so `report.py` changes little.
`report.py` gets a "playoff bye: plan for week 16" header in place of the 100% win line.

## 4. Testing the recommendations

- **Today's case as a regression test:** a fixture built from `output/2026-12-15-*.csv` must not
  drop Hill, must not drop a named backup, and must recognise the playoff bye.
- **Scenario tests:** small hand-made rosters, one per rule: RB-thin/WR-heavy, two D/STs in the
  regular season vs playoffs, questionable starter with backup, bye-week hole with a full roster,
  eliminated team, open roster spot.
- **Property-based tests (Hypothesis):** generate thousands of random rosters and free-agent pools,
  and check that the consistency rules in section 3 hold every time. This is the test that answers
  "what recommendations does it make, and do they ever contradict each other?"
- Existing tests that pin the old behaviour (listed in section 6) get updated, with each change
  named in the commit.
- Check: `.venv\Scripts\python -m pytest` all green, and a local `pipeline.py --job refresh --dry-run`
  on today's data with the new "Do this" list read by eye.

## 5. Automated research agent (needs your decision)

Goal: for the few decisions that matter each week (questionable starters, close calls, top waiver
adds, playoff streamers), read the latest news and practice reports and write a short,
source-linked summary onto the card.

This reverses the 2026-10-27 decision "No Claude/LLM at run time". Options:

| Option | How it works | Cost | Automatic? |
|---|---|---|---|
| **A. In the pipeline** (recommended) | Once or twice a day, not hourly, and only when the flagged list changes, the pipeline asks Claude with web search to research each flagged player and saves the result in `state/`. Cards show it with links. | Anthropic API key (paid per use, separate from your subscription), with a **monthly spend cap you set** in the Anthropic console. Cost measured on a test run before turning on. | Yes |
| B. Scheduled Claude Code task | A scheduled cloud agent runs the research on your Claude plan and commits JSON the pipeline reads. | Uses your plan's usage, no API key | Yes, but heavier to set up and maintain |
| C. On request | You ask in a Claude Code session; it reads the site's data and researches. | None extra | No |

Rules for any option: it only **adds evidence and a one-line read** to a card. It never changes
the lineup or the moves by itself. Every claim links its source. If it fails, the page shows
without it.

### Option A as built (2026-12-15)

- `research.py`. It picks up to 6 players per run, most important first: questionable starters,
  then every player a move would add, then the backups named for questionable starters. Each one
  gets one Claude request (model set by `[research] model`, web search, at most 3 searches). The answer is a short
  JSON read with an outlook, one line, a summary and an "as of" date, plus the cited links.
- **Only when something changed.** Results are cached in `state/research.json`. A player is asked
  about again only when his week, injury tag, availability or latest headline changes, or after
  `refresh_hours` (12). So the hourly refreshes cost nothing while the news is quiet.
- **Spend guard.** The cost of every response is worked out from its real token and search counts
  at list prices ($4/$20 per million input/output tokens, $10 per 1,000 searches, checked
  2026-12-15) and added up per month in `state/research-spend.json`. A call is skipped when it could
  take the month past `monthly_budget_usd` (5.0, the owner's to change). Old results are then shown
  marked as possibly out of date. The spend limit in the Anthropic console is the hard backstop.
- **Off by default.** `[research] enabled = false`. With no `ANTHROPIC_API_KEY`, a dry run (which
  only reads the cache) or any error, the pages build without research.
- **Display.** Decision cards and waiver cards get a "Research" box. "Do this" lines get one extra
  line with numbered source links. All web text is HTML-escaped, and only http(s) links are kept.
- **Measured test run:** `python research.py 2026-12-15 --players 1` researches one player, even
  with the switch off, and prints the cost. It spends real money, so it needs the key and the
  owner's OK. Its spend is recorded in the local `state/` only; the GitHub runs keep their own
  count, so the console spend limit is the one that covers both.
- **Failures** (no readable answer, no source to link, a refusal, an unfinished search, an API
  error) are remembered like results. The player is not asked about again until his news changes
  or `refresh_hours` pass, and his last good read, if any, shows marked as possibly out of date.
  A read with no source link is never shown.
- **Dependency:** `anthropic` is in `requirements-research.txt` and installed in its own workflow
  step. espn-api 1.0.1 pins `idna<3.16`, but the SDK needs a newer idna. espn-api was checked to
  work with idna 3.22, so pip's warning about the pin is harmless.
- **Model, measured 2026-12-15:** the first live run on `claude-opus-5-5` cost $1.32 for 6 players
  ($0.22 each), three times the estimate, so the default became `claude-haiku-5-5`. Haiku supports the
  same web-search tool and effort setting (Anthropic docs, checked 2026-12-15) at $0.10/$0.50 per
  million tokens. Changing the model re-researches every player once.
- The first cost estimate (about $0.07 per player, before any real run) comes from the fake-client
  test's token counts, not from measurement.

### Live test runs and status (2026-12-15)

| Model | 6 players | Per player | Reads |
|---|---|---|---|
| `claude-opus-5-5` | $1.32 | $0.22 | Decisive ("likely plays", "role change"), correct weeks |
| `claude-haiku-5-5` | $0.157 | $0.026 | Every player "unclear"; one read had no source; mislabeled a week |
| `claude-sonnet-5-5` | $0.72 | $0.12 | Close to Opus; mislabeled a week (prompt bug, below) |

- The week mix-ups came from the prompt naming only the target week (16) during the playoff bye, so
  the models took week 15 as already played. Fixed in 2043bba: the prompt now names the current
  week as well. Not yet checked on a live run.
- Total spent on the tests: $2.19 (December).
- **Status: off.** The owner turned research off after the tests (d317a0c). The model setting stays
  `claude-sonnet-5-5` for when it is turned back on. Re-enabling: set `enabled = true`, check
  `monthly_budget_usd` (Sonnet's worst case is about $1.40 a day), commit and push.

## 6. Code-review findings on the current logic

`kit:code-reviewer` read the logic against the four rules (depth, no unpaired drops, no
contradictions, questionable players aren't depth). `kit:refuter` then checked each finding against
the code and today's data. **All 9 held up; none were dropped.** Items marked "code trace" can't
be seen in today's data (no holes, no spares this week), so they're confirmed by reading the code
only. Nobody ran the test suite or any new scenario. That happens in the build.

| # | Finding | Where | Evidence |
|---|---|---|---|
| 1 | Waiver upgrades ignore the lineup's protected players (named backups, hole cover). They also judge "bench" by ESPN's current slot instead of the suggested lineup, so the page can say "start X" and then "drop X" | `value.py:112-149`, `analyze.py:40-50` | Today: drop Hill / "Backup: Hill" |
| 2 | Questionable and out players count as healthy depth. Only IR and suspension tags are excluded | `value.py:121, 218, 246`; `waivers.py:36-39` | Today: 4 "healthy" RBs, really 1 |
| 3 | RB/WR/TE upgrades compare overall rank only, with no check of which position has surplus | `value.py:127-141` | Today: WR #8 added, the thin RB room loses a player |
| 4 | Backup picks can reuse one backup for two questionable starters, and can name a backup who is questionable himself. The lineup uses questionable players at full projection | `lineup.py:71, 150-152` | Today: Vaki (concussion) is Gibbs' backup |
| 5 | No opponent (playoff bye) means win probability is fixed at 100%. The volatility lean never fires, every close call is flagged, every pickup reads "optional", and the page says "team None". Starters ruled out still count in the projected total | `lineup.py:114-123, 214, 221, 240`; `report.py:294` | Today's page |
| 6 | "Drop your spare D/ST" names no fill. The same D/ST can be dropped twice (spare line + upgrade line). Three functions use three different protection lists | `report.py:321-328`; `value.py:179-194` | Code trace |
| 7 | A free agent who is OUT, on bye or questionable can be an "upgrade" add, and can set the bar that marks your players "droppable" | `value.py:82-85, 101-104`; `waivers.py:105` | Code trace (ranked Q free agents exist today) |
| 8 | Two holes (e.g. RB and FLEX), or a hole and an upgrade, can pick the same free agent, each with its own drop. An empty starting slot with no safe drop reads "only if you want to" | `report.py:280-282, 313` | Code trace |
| 9 | Any player the experts haven't ranked is automatically "droppable" and the first drop | `value.py:76-77` | Code trace |

Tests that pin the old behaviour and will change: `tests/test_value.py` (`test_skattebo_replaces_worst_bench_player`,
`test_depth_guard_keeps_a_backup_rb`, the make_room order tests at lines 115-180),
`tests/test_waivers_drops.py:37-43`. No tests exist today for findings 1, 4, 5, 6 and 8, or for
anything in the "Do this" list.

All 9 are covered by the single engine in section 3, and each gets a named test in section 4.

## 7. Build order, files and checks

1. Research note `docs/2026-12-15-roster-research.md` + injury-rate numbers from nflverse
   (new function in `analytics/accuracy.py`). Sets the depth targets in `config.toml`.
2. `analytics/roster_plan.py` (new), rewire `analyze.py`; `analytics/value.py` functions rewritten
   inside it; playoff bye/elimination detection (`analyze.py`, `analytics/lineup.py`).
3. `report.py` "Do this" uses the single move list; playoff-bye header.
4. Tests: new `tests/test_roster_plan.py` (scenarios + regression), `tests/test_properties.py`
   (Hypothesis, added to `requirements.txt`); update pinned tests in `tests/test_value.py`.
5. Research agent (option you pick), behind a config switch, default off until you turn it on.
6. Docs: `PLAN.md` section, new `docs/DECISIONS.md` (roster targets; LLM reversal).

**Deletions / overwrites / renames:** none deleted. Rewritten: `analytics/value.py` (upgrades,
make_room, spare_streamers), the "Do this" part of `report.py`, `analyze.py` wiring, tests in
`tests/test_value.py` that pin old behaviour. `config.toml` gains a `[analytics.depth]` table.

**Checks before "done":** pytest green; dry-run on today's data; `kit:verifier`,
`kit:code-reviewer`, `kit:refuter`. Nothing is pushed: the live site only changes when you push.

## Questions for you

1. OK to build sections 2-4 (logic + tests) now?
2. Research agent: A, B or C? If A, what monthly cap?
3. Playoffs right now: should I also make a quick, hand-checked recommendation for your week-16
   moves today, before the build is done?
