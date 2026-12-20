# Plan: ESPN fantasy start/sit and waiver analytics

## Recommendation: scheduled email report, not an app

> **2026-12-20: email is turned off completely.** The site is the only output; the email notes
> below are history. See `docs/DECISIONS.md` and `docs/2026-12-20-email-off.md`.

You make two decisions a week, at predictable times: waivers (Tuesday/Wednesday) and lineup
(Thursday/Sunday). A report that arrives when each decision is due beats an app you have to
remember to open, and it needs no hosting, login, or UI maintenance.

- One Python pipeline: **extract -> analyze -> render HTML -> email**.
- Analytics live in a plain module, separate from delivery, so a small app (e.g. Streamlit)
  can reuse them later if you want interactive what-ifs.

## Guiding idea: ESPN projections are the baseline, not the answer

ESPN's quick lineup already starts the highest projections, so the report should not repeat that.
Its job is to **triage**: find the few decisions that deserve attention, then put the evidence
for each on one card.

### When a lineup decision gets flagged ("needs attention")
- **Close call**: a starter's projection is within a few points of the best bench alternative
  for that slot (threshold tuned from how far off ESPN's projections have been this season).
- **Injury risk**: the starter is Q/D/O, or a game-time decision.
- **Projection disagrees with usage**: the projection is well above or below what the player's
  recent snaps/targets/carries support.
- **Missing or stale data**: no projection, bye, or just traded.

Everything else gets one line: "start as ESPN projects."

### Research card for each flagged decision (side-by-side for the two players)
| Signal | Source |
|---|---|
| ESPN projection, and ESPN's average miss for this position this season | ESPN (extract) |
| Last-3-week usage: snap %, targets/target share, carries, red-zone looks | nflverse (snap counts, weekly stats) |
| Expected fantasy points vs actual (usage-based "deserved" points) | nflverse ff_opportunity |
| Opponent rank vs position | ESPN positional ratings |
| Anytime-TD odds (game-script / scoring expectation proxy) | ESPN player news `bets` |
| Latest news blurb (injury, role change) | ESPN player news (Rotowire feed) |
| Lean: which player the evidence favors, and why, in one sentence | rules in `analytics/` |

## Waivers: hidden value, not just "most owned"

- **Usage outrunning production**: rising snap %/target share or expected points above actual
  points, still low % owned. These are the "buy before the breakout" adds.
- **Opportunity openings**: a starter on the same NFL team/position is OUT or on IR, so the
  backup's role grows.
- **Schedule**: soft upcoming matchups and coverage for my bye-week and injury holes.
- **Fit for my roster**: projected gain over my weakest player at that position.
- Same research card format for the top few.

## League drop monitor

Watch for players of value that another team in the league drops, while they sit on waivers.

- "Value" = season points rank, expected points, % owned, or a recent usage spike.
- **Access note**: ESPN's league activity feed (`recent_activity`) returned `ESPNAccessDenied`
  without cookies. Two ways forward (decision needed):
  1. **Snapshot diff (no cookies)**: run a light roster check daily; a player on a fantasy roster
     yesterday who is now a free agent was dropped. Catches drops within a day; no timestamps or
     trade detail.
  2. **Add espn_s2/SWID** in `config.local.toml`: exact add/drop/trade feed with timestamps.
- Alerts go out only when a valuable drop happens (separate short email).

## Phases

### Phase 1: Extraction (done 2026-10-27)
- Upcoming-week projections for every rostered player (`box_scores(current_week)` lineups).
- Weekly history for top free agents via `League.player_info(playerId=[...])`, batched.
- Opponent and positional rank for the upcoming week.
- ESPN player news + bets for flagged players only (one call per player).
- nflverse data via `nflreadpy`: snap counts, weekly player stats, ff_opportunity. Joined to ESPN
  through the `espn_id` column in nflverse's player table (unmatched players are listed, never
  dropped).
- Roster snapshots kept per run for the drop monitor and ownership trends.

### Phase 2: Analytics module (done 2026-10-27)

Findings from the 2026 data (weeks 1-7) that shaped the design:
- ESPN projection error: MAE 4.2-5.7 points by position, near-zero bias, SD about 7 (skill)
  and 5 (K, D/ST).
- Blending ESPN projections with usage-based expected points made them worse at every weight,
  and no usage signal predicted where ESPN misses for rostered players. So the lineup lean
  never second-guesses a clear projection gap.
- Within ~5 projected points the lower player wins 36-41% of the time. Close calls are decided
  by matchup win probability (projection + volatility vs the opponent's projected total), and
  flagged only when they move it by less than 2 points or flip the lean.
- For predicting next-week points, recent xFP beats recent actual points (corr 0.61 vs 0.57;
  0.46 vs 0.40 among waiver-tier players). Waivers rank on xFP.
- ESPN opponent rank 1 = toughest matchup (verified against points allowed).

Original scope:
- Projection accuracy by position (ESPN projected vs actual, completed weeks).
- Triage rules, research cards, and the "lean" logic for start/sit.
- Hidden-value waiver scoring.
- Drop detection and value check.

### Phase 3: Report (done 2026-10-27)
- `report.py --type lineup|waivers|drops` renders one self-contained HTML email (phone-readable),
  with detail CSVs attached.

### Injury availability (added 2026-10-27)
ESPN's injury tag early in the week is the designation from the last game (Jeremiyah Love
showed OUT on Tuesday while ESPN projected him 11.98 and his coach said he'd practice
Wednesday). Availability now combines the tag, ESPN's projection (zeroed when ESPN expects a
player to sit) and Rotowire injury headlines since the player's last game: out / uncertain /
active. Uncertain starters get the latest news, the date final designations are due, and a
backup. See `analytics/availability.py`.

Pull cost (measured): full ESPN extract 88 requests / 25 MB / ~47 s; nflverse ~7 s; a full
pipeline run on GitHub Actions ~2-3 min.

### Phase 4: Delivery and schedule (live 2026-10-27)
- GitHub Actions (`.github/workflows/reports.yml`) runs `pipeline.py`; email via Gmail SMTP
  with an app password in repository secrets. First real email received 2026-10-27.
- Schedule (ET): daily 9 AM drop alerts (only if any), Tue 9 AM waivers, Thu 11 AM and Sat 9 PM
  lineup, Sun 11:45 AM lineup only if the advice changed. Run workflow button for on-demand.
- Turns itself off after the final fantasy week (one "season complete" email, then the
  workflow disables itself). Restart steps are in README.md.
- Report styling: Apple-like cards; green / yellow / red reserved for slot status; NFL team
  nicknames; ESPN slot order.

### Web app (2026-10-27)
Reports moved from email to a public GitHub Pages site,
https://blakezurman.github.io/espn-fantasy-site/, built by `website.py` and pushed by the
workflow to the public repo `BlakeZurman/espn-fantasy-site` (same pattern as the user's
`inshore-briefing` project). Since 2026-11-04 (owner's choice): hourly 7 AM-11 PM ET, plus every
15 min Sun 11 AM-1 PM and Mon/Thu 7-8:15 PM; about 600 runs (~600 Actions minutes) a month of the
2,000 free minutes shared by the private repos (fishing ~200, Job Radar ~300).
Emails are now only new valuable drops (each sent once) and on-demand reports. Team names are
shown (user's choice); pages are noindex.

### Waiver valuation, revised after research (2026-10-28)
Trigger: Cam Skattebo (RB24 by expert consensus) sat on waivers for about a day after another
team dropped him and the old logic buried him (it required <25% owned, ranked on usage only, and
compared against a starter). Research summary:
- Expert consensus rest-of-season rankings (FantasyPros ECR) are the most reliable single value
  measure; the consensus regularly beats nearly every individual expert in FantasyPros' accuracy
  studies.
- Opportunity (targets, target share, touches, weighted opportunity) is the stickiest, most
  predictive production signal; efficiency and touchdowns are not. Used as an early warning.
- Value over replacement: judge players against the best player on this league's waiver wire.

Built: `extract_nflverse.py` pulls FantasyPros ROS and weekly consensus (free via nflreadpy,
mapped to ESPN ids; D/STs by team). `analytics/value.py` assigns each of my players a tier
(core / starter / depth / droppable), finds upgrades (a free agent ranked at least 25 overall
spots above a bench player for RB/WR/TE, or 5 position spots for QB/K/D/ST; starters and IR never
dropped; keeps starters + 1 backup at RB and WR), and a watch list (rising usage, stashes).
Upgrades are emailed once each and lead the Waivers page; a league drop alerts only if it is
an upgrade. A 7 AM ET refresh catches overnight waiver moves.

### Making room for pickups, and spare K / D/ST (2026-11-17)
Trigger: week 11 "Do this" said to pick up a D/ST and an RB for byes with a full roster and no
drop, and the first fix kept the streamed D/ST all season (a D/ST6 is "starter" tier, and nothing
compared a second D/ST against the waiver wire).

Finding (`accuracy.replacement_gap`, 2026 weeks 1-10, points per game, 5+ games): the best
free-agent K scored 0.1 below the best K (3rd-best free agent 0.4), the best free-agent D/ST 1.8
below the best D/ST (3rd-best 4.7). For QB/RB/WR/TE the gap is 9-19. Weekly swings for K and D/ST
are 5-6 points, larger than those gaps. This is why FantasyPros ranks even the best D/ST around
#165 and the best K around #190 overall, and matches the usual expert advice to stream them.

Built (`analytics/value.py`):
- `make_room`: for each of this week's roster holes, room comes from an open roster spot, then
  an open IR slot, then a spare K/D/ST, then the bench player the experts value least (droppable
  before depth, then worst overall rank). Starters, core and starter-tier players, this week's
  lineup and backups for questionable starters, and anyone whose drop opens a hole in the next
  three weeks are never dropped. A drop of a depth player counts as worth it only if the pickup
  moves this week's win probability by 2+ points (same bar as lineup close calls); otherwise
  "Optional".
- A K/D/ST bye pickup is labelled "for week N only" with a reminder to drop him when the regular
  is back.
- `spare_streamers`: any K/D/ST beyond the starting slots that this week's lineup doesn't use
  (the lower-ranked one) is a "Drop" on the Do this page.

### Questionable starters whose backup locks first (2026-11-17)
Trigger: a review of the app against published expert research. The lineup started a
questionable player at his full projection with "if he's ruled out, start the backup", which
can't be done when the backup's game starts before the starter's inactives (week 11: Mike Evans
Sun 8:20 PM, backup Jordyn Tyson Sun 1:00 PM).

Evidence: Footballguys found 70.7% of players listed Questionable on the final injury report
played in 2025 (71.5% over 2017-2022), and 6.9% of Doubtful players. Inactives come out about
90 minutes before kickoff.

Built: `availability.play_probability` (71% questionable, 7% doubtful; news that he'll play
overrides the tag, a judgment call) and `availability.can_wait` (is the backup's game still open
when the starter's inactives come out?). When it isn't, `lineup.review` compares the backup's win
probability with the starter's weighted by his chance to play, and the Do this page says "Start
the backup" or "Keep the starter" with both win chances. When the backup plays later, the old
advice stands: start the starter and swap if he's ruled out.
Not yet known: whether ESPN already lowers projections for questionable players, and how much
practice reports (full vs limited) change the 71%.

### One roster-move engine, depth targets and the playoff bye (2026-12-15)
Trigger: week 15 told the owner to drop Justice Hill (the only healthy RB, and Judkins' named
backup) for a 7th WR, had once said to drop a spare D/ST with nothing to add, and showed "team
None, 100% chance to win" during the owner's first-round playoff bye. A code review found 9
logic bugs (all confirmed): three drop functions with three different "who is safe" rules,
questionable players counted as healthy depth, RB/WR/TE compared on one overall rank with no
check of which position had players to spare, and no handling for weeks without an opponent.

Built (plan: `docs/2026-12-15-roster-logic-and-research-agent.md`, research:
`docs/2026-12-15-roster-research.md`):
- `analytics/roster_plan.py` makes every move (hole fills, upgrades, depth swaps) with one
  protected set (this week's starters and each questionable starter's backup) and one depth
  check: starters + 1 reliable backup at RB and WR + 1 for the flex, questionable players at 71%.
  A drop never takes a position below its target, and every drop is paired with an add.
  `check_consistency` checks the finished list, and a run with contradictions shows no moves.
- Playoff phase: a first-round bye aims the moves at next week and hides this week's close calls.
  A later round with no opponent says there's no game. With no opponent, lineup choices compare
  projected points, not a meaningless 100% win chance.
- Each questionable starter gets his own backup, a healthy one if any is free. Starters who are
  out count as 0 in the projected total. Free agents who are out this week are never adds.
- Depth swaps: when a position is short, or thin in the playoffs while another has 2+ spares,
  suggest a healthy, roster-worthy free agent paid for by the surplus position.
- Tests: scenario tests (`tests/test_roster_plan.py`), a 1,500-roster property test
  (`tests/test_properties.py`, Hypothesis) and a regression test on the 2026-12-15 extract.

### Logic checks and plain reasons (2026-12-20)
Trigger: the app said to drop RB Quinshon Judkins for WR Keenan Allen on overall rank alone while
RB was short and WR deep. Plan: `docs/2026-12-20-logic-checks-and-reasons.md`; results and expert
sources: `docs/2026-12-20-logic-audit.md`.
- `tests/test_logic_checks.py`: 17 plain-rule checks (rules A-H), including the real week-16 roster.
- `analytics/roster_plan.py`: cross-position swaps need a spare at the dropped position and no
  surplus at the added one; no drop lowers a position already short; short-term-out players count
  as rest-of-season depth.
- `analytics/reasons.py`, `report.py`, `analytics/lineup.py`, `analyze.py`: every add/drop and lineup
  change says why, with ranks and depth before and after.

## Status (2026-10-27): done for now
Everything above is built, tested (46 tests) and running on schedule.

## Ideas for later
- **Claude injury-news reader**: for uncertain players only, read the full Rotowire story (not
  just the headline) and return a one-line status. Worth it only if the headline rules prove
  misleading. Needs an Anthropic API key (separate from a Claude subscription) with a spend cap.
- Tune `[analytics]` thresholds in `config.toml` if close-call flags feel too many or too few.
- Streamlit app on top of `analytics/` for lineup what-ifs.
- Not yet verified on GitHub: the self-disable step (first exercised after week 17).

## Decisions
- Drop monitor: **snapshot diff, no cookies** (decided 2026-10-27).
- Schedule runtime: **GitHub Actions** (decided 2026-10-27).
- Email: sent from the user's personal Gmail with an app password (decided 2026-10-27).
- Player value anchored on FantasyPros expert consensus ROS ranks (decided 2026-10-28).
- No Claude/LLM at run time; the pipeline is plain Python (decided 2026-10-27). Changed 2026-12-15:
  an optional research agent adds source-linked news reads to cards, and lineup and moves stay
  plain Python (docs/DECISIONS.md). The agent is currently off (2026-12-15).
- Roster moves come from one engine with depth targets (decided 2026-12-15; see docs/DECISIONS.md).
- Cross-position swaps need positional need, and every move explains itself (decided 2026-12-20; see docs/DECISIONS.md).
