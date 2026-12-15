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
