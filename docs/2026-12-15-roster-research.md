# Research: what a healthy roster looks like (2026-12-15)

Basis for the depth targets in `config.toml` `[analytics.depth_backups]` and `analytics/roster_plan.py`.

## Published research and expert practice

- **4for4, "What is the value of a bench player?" (2015, Monte Carlo, best ball).** With 5 bench
  spots the most valuable mix was about 1 QB, 1 RB, 2 WR and 1 D/ST. At 6-7 spots the next adds
  were a second backup RB and a backup TE. This is the only simulation study found, and it
  assumes best ball. In start-and-sit leagues the extra spots go to RB/WR upside.
  http://www.4for4.com/fantasy-football/2015/preseason/what-value-bench-player-fantasy-football-part-iii
- **Expert benches** range from RB-heavy (CBS, 2019) to 3 RB + 3 WR (recent mock drafts). They
  agree on backups at both RB and WR, never a bench of one position.
  https://www.cbssports.com/fantasy/football/news/2019-fantasy-football-draft-prep-rb-strategy-and-tiers-1-0
- **RB injuries are common, but pure handcuffs pay off less often than expected.** At least a
  third of RB1s missed 3+ games in each of the last 5 seasons (Fantasy Dutchman). Backups who
  step in finish as a top-24 RB about a third of the time (PlayerProfiler). So depth should be
  startable players, not only handcuffs.
  https://thefantasydutchman.com/drafting-handcuff-rbs-valuable-or-just-a-myth/ ,
  https://www.playerprofiler.com/article/the-definitive-case-against-handcuffs/
- **Playoffs change the bench's job.** Byes end after week 14, so a 4th or 5th WR who won't start
  scores nothing. December benches are for handcuffs, streamers and returning players. The test:
  "for each bench player, name the playoff week you'd start him." (RotoWire; Fantasy Waiver Wizard)
  https://www.rotowire.com/football/article/strategy-for-fantasy-football-playoffs-100437 ,
  https://fantasywaiverwizard.com/blog/fantasy-playoff-preparation
- **K and D/ST:** stream them. A second D/ST with a better playoff matchup is a fair stash, but
  dropping one with no pickup gains nothing.
  https://fantasywaiverwizard.com/learn/streaming-defenses-kickers

## Measured in our own data (2026 weeks 1-14, nflverse snap counts)

Fantasy-relevant players: the top 15 QB, 30 RB, 40 WR and 15 TE by PPR points per game (3+
games). A week counts as missed when the player's team played but he took under 20% of the
offensive snaps (injury, illness, inactive or benched), from his first game on.

| Position | Player-weeks | Missed |
|---|---|---|
| QB | 196 | 5.1% |
| RB | 364 | 11.8% |
| TE | 193 | 8.8% |
| WR | 520 | 15.0% |

With two starters at a position, both are out in the same week only 1.4% (RB) to 2.3% (WR) of
the time. **One reliable backup at RB and at WR covers about 98% of weeks.** The flex needs one
more RB/WR/TE on top. Hence the targets: RB 2+1, WR 2+1, RB+WR+TE total 8 (3 + 3 + 1 TE + 1 flex),
QB 1, TE 1, K 1, D/ST 1.

**Reliable** weights each player by his chance to play in the week that matters: healthy 1,
questionable 0.71, doubtful 0.07 (Footballguys final-injury-report rates, already in
`analytics/availability.py`), and 0 for out, IR or on bye. There is no published play rate for
"in concussion protocol" mid-week, so those players count at the questionable rate.

**Not measured:** how much the miss rate rises after a player is already questionable, and
whether practice reports (full or limited) change the 71%.
