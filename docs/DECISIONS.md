# Decisions

Earlier decisions (2026-10-27 to 2026-11-17) are listed at the end of [PLAN.md](../PLAN.md).

## 2026-12-15: one engine for roster moves, with depth targets

- **Decision:** every add/drop comes from `analytics/roster_plan.py`. It uses one protected set and
  a depth target per position: starters + 1 reliable backup at RB and WR, + 1 RB/WR/TE for the flex,
  none required at QB, TE, K, D/ST. A drop never takes a position below its target, and every drop
  is paired with an add.
- **Why:** three separate functions gave contradicting advice (drop the named backup, drop the only
  healthy RB for a 7th WR, drop a spare D/ST with nothing to add). In 2026 data a fantasy-relevant RB
  missed 12% of weeks and a WR 15%, so one backup covers about 98% of weeks
  (`docs/2026-12-15-roster-research.md`).
- **Alternatives considered:** two RB backups, as the draft plan proposed (the data doesn't support
  it for injury cover alone; easy to raise in `config.toml`); keeping overall-rank swaps across
  RB/WR/TE (that caused the Hill drop); dropping questionable players from the count entirely (too
  harsh: 71% of them play).
- **Effect:** fewer, consistent moves. The 2026-12-15 run goes from "drop Hill for Lemon" to one
  optional depth swap (Samaje Perine in for a 7th WR). Questionable players count at 0.71.

## 2026-12-15: research agent in the pipeline (option A), off until a measured test run

- **Decision:** `research.py` asks Claude (API, web search) about questionable starters, their
  backups and suggested pickups, and adds a source-linked read to their cards. It is cached per
  player until his news changes, held to a monthly budget, and `enabled = false` until the owner
  turns it on.
- **Why:** the headline rules can't tell "limited Wednesday, full Thursday" from "still in protocol".
  The owner chose option A because it is automatic and needs no extra upkeep.
- **Alternatives considered:** a scheduled Claude Code task on the owner's plan (no API bill, but
  heavier to set up and keep running); research only on request in a session (free, not automatic).
- **Effect:** reverses "No Claude/LLM at run time" (2026-10-27) for evidence only. Lineup and moves
  are still plain Python and don't read the research. Costs money once switched on.
- **Update 2026-12-15:** tested live on Opus 5.5 ($0.22 a player), Haiku 5.5 ($0.026, weaker reads)
  and Sonnet 5.5 ($0.12). The owner then turned it **off** (`enabled = false`), with Sonnet 5.5 kept
  as the model for when it comes back. Results are in the plan doc, section 5.

## 2026-12-15: playoff bye and no-opponent weeks

- **Decision:** with no opponent in the first playoff round, the week is a bye and moves aim at
  next week. In a later round it's "no game". Lineup choices then compare projected points.
- **Why:** the app showed "team None, 100% chance to win", which made every close call "100% vs 100%".

## 2026-12-20: position need decides cross-position swaps; every move explains itself

- **Decision:** a waiver upgrade first looks for a drop at the added player's own position (same
  25-spot overall rule as before). A swap across RB/WR/TE is allowed only when the dropped position
  keeps a spare after the swap (this week and rest of season), the added position isn't already in
  surplus, and the flex target stays met. No drop (hole fill, upgrade or depth swap) may lower a
  position that is already below its target unless the add is at that same position. A player out
  for a week or two (not IR) still counts as depth for the rest of the season. Every move and lineup
  change now carries a plain "why" (ranks, and depth before and after for both positions).
- **Why:** on 2026-12-20 the app said to drop RB Quinshon Judkins (RB32, #113) for WR Keenan Allen
  (WR40, #78) while RB was short (2.71 of 3) and WR had 6.71 for 3. Judkins was out for week 16, so
  he counted 0 and the depth check let him go, and the overall-rank gap decided the rest. The
  2026-12-15 entry had already rejected overall-rank swaps across positions, but the code still did
  them. Experts compare across positions by need and value over replacement, not by overall rank,
  and say RB depth matters most in the playoffs (`docs/2026-12-20-logic-audit.md`).
- **Alternatives considered:** banning cross-position swaps outright (would also block "drop my 7th
  WR for a needed RB"); moving to projected points over replacement (better, but a bigger change,
  left for later); changing the 25-spot threshold (out of scope, would move many recommendations).
- **Effect:** the 2026-12-20 roster gets no moves (old code: add Keenan Allen, drop Judkins). Hole
  fills can now come back with "no safe drop" more often, leaving the pick to the owner. 17 logic
  checks in `tests/test_logic_checks.py`; on the old code 9 of them failed.

## 2026-12-20: email turned off

- **Decision:** the app sends no email at all. `notify.py` (the Gmail sender) is deleted, and
  `pipeline.py` no longer has the upgrade alert, the on-demand report emails (`--job manual
  --reports`) or the one-time "season complete" email. The workflow no longer passes the Gmail
  secrets to the run. Its `email` input stays, with the single choice `none`, and is ignored.
- **Why:** owner's request ("disable the email function altogether"); the site is where the reports
  are read. The `email` input stays because the Cloudflare Worker dispatches with `email: none`, and
  GitHub rejects a dispatch that sends an input the workflow doesn't declare.
- **Alternatives considered:** a config switch that turns email off but keeps the code (rejected:
  the owner asked for it gone, and a switch can be flipped back by accident); removing the `email`
  input and the Worker's `inputs` together (works, but needs a Worker redeploy at the same moment;
  left as an optional later cleanup).
- **Effect:** scheduled and manual runs refresh the site exactly as before and email nothing. The
  season-over page and the workflow's self-disable are unchanged. `state/alerted-upgrades.txt` and
  `state/season-over.txt` are no longer read or written. The `GMAIL_USER`, `GMAIL_APP_PASSWORD` and
  `REPORT_TO` repo secrets are now unused (the owner removes them).

## 2026-12-20: bye weeks show next game's lineup reasons

- **Decision:** amends the 2026-12-15 bye entry. On my playoff bye the lineup page now shows next
  week's lineup changes and backup plans in "Do this", labelled "For week N:" ("For week 16: Start
  Perine over Judkins at RB: Judkins is listed out right now (ESPN: out); check his status before
  week 16"). Uncertain starters say "listed questionable right now". The lineup table adds the
  reason after "in place of X" (every week), without repeating the "Start X ..." lead. On a bye the
  review ignores this week's kickoffs (no locks, no "can wait for news" timing). Close-call cards
  and win chances stay hidden.
- **Why:** the bye page showed only "Injuries to follow", with no reason Perine replaced Judkins
  and no "if Gibbs is ruled out, start X". The report gated all lineup lines on "my team plays this
  week"; and this week's game locks kept bench players from being named as backups.
- **Alternatives considered:** keep hiding lineup lines on a bye (the owner can't see why a swap
  is suggested); extracting next week's ESPN projections (better numbers, but a new extract call;
  left for later).
- **Effect:** bye-week pages gain the swap, bench and watch lines, plus one note that next week's
  projections and injury tags aren't out yet. Limit: on a bye the advice uses today's ESPN injury
  tags and this week's projections and matchups, and the wording says so ("listed ... right now").
  No win-probability text. Normal weeks change only in the table note, which now carries the swap
  reason too.
