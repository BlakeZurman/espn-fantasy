# Data dictionary

`extract.py` (ESPN) and `extract_nflverse.py` (nflverse) write one CSV per grain to `output/`,
named `YYYY-MM-DD-<name>.csv` (run date; a second run the same day replaces that day's files).
`python extract.py --only rosters` writes just the roster snapshot (daily drop-monitor run).
**Empty cell = null** (ESPN sent nothing). Nulls are never filled with 0; `*_missing` flags make that explicit.
Booleans are `True` / `False`. Multi-valued cells are `|`-separated.

| File | Grain (one row per…) | Key | Source |
|---|---|---|---|
| `league-info` | league setting | `setting` | `League.settings`, `League.current_week` |
| `scoring-rules` | scoring item × scope | `stat_id, applies_to_slot` | raw `settings.scoringSettings.scoringItems` |
| `roster-slots` | lineup slot type | `slot_id` | raw `settings.rosterSettings.lineupSlotCounts` |
| `rosters` | player on a fantasy team (current) | `team_id, player_id` | `League.teams[].roster` |
| `free-agents` | free agent / waiver player | `player_id` | `League.free_agents(week, size, position)` |
| `player-weeks` | rostered player × completed week | `week, player_id` | `League.box_scores(week)` lineups |
| `matchups` | fantasy matchup × completed week | `week, home_team_id` | `League.box_scores(week)` |
| `free-agent-weeks` | free agent × completed week | `week, player_id` | `League.player_info(playerId=[...])` |
| `upcoming-lineups` | rostered player, current week | `team_id, player_id` | `League.box_scores(current_week)` |
| `player-news` | news item × player (my roster) | `player_id, news_id` | ESPN player news (Rotowire feed) |
| `player-props` | sportsbook market × player (my roster) | `player_id, market_name, selection` | ESPN player news `bets` / `propBets` |
| `nfl-player-ids` | NFL player active this season or last | `gsis_id` | nflverse `load_players()` |
| `nfl-snaps` | skill player × week (regular season) | `week, pfr_player_id` | nflverse `load_snap_counts()` |
| `nfl-stats` | skill player × week (regular season) | `week, gsis_id` | nflverse `load_player_stats()` |
| `nfl-opportunity` | skill player × week | `week, gsis_id` | ffverse `load_ff_opportunity()` |
| `fp-ros` | ranked player, rest of season | `fantasypros_id` | FantasyPros ECR via `load_ff_rankings("draft")` |
| `fp-week` | ranked player, this week | `fantasypros_id` | FantasyPros ECR via `load_ff_rankings("week")` |

## Notes by file

**scoring-rules**: `applies_to_slot = ALL` is the base rule; other values (e.g. `D/ST`) are ESPN
`pointsOverrides` that replace the base points for players in that slot. `stat_mapped = False` means
espn_api has no label for that stat ID.

**roster-slots**: includes slot types with `count = 0`. `BE` = bench, `IR` = injured reserve,
`RB/WR/TE` = flex.

**rosters**: snapshot as of the run, current scoring period. `bye_week` is derived from the NFL
schedule (the week with no game for the player's current NFL team); null when the player has no NFL team.
`percent_owned` is ESPN-wide, not league-specific.

**free-agents**: one query per position in `config.toml`, sorted by ESPN percent owned, capped at
`free_agents_per_position`, so this is the top-N pool, not every free agent. `query_position` is the
filter used. Duplicate `player_id`s would mean a player matched two position filters (flagged, kept).
`projected_points_week` is for `projection_week` (the current scoring period).

**player-weeks**: only players on a fantasy roster that week (box scores contain nothing else).
`is_starter = lineup_slot not in (BE, IR)`. `nfl_team` is the player's team that week (from the
stat entry), not necessarily their current team. `injury_status_now` is the status at extract time,
not historical. `week_status` labels why points are present or absent. `unmapped_stat_ids` lists raw
stat IDs in the player's breakdown that espn_api cannot name (does not affect points).

**matchups**: `*_score` is ESPN's official team total. `away_*` is null for a fantasy bye.

**free-agents** (matchup columns): `opponent`, `opponent_pos_rank` and `game_time_local` are for
`projection_week`. `opponent_pos_rank` is ESPN's positional rating of the opponent vs this
position (1-32; null = no rating). **1 = toughest** (fewest points allowed to the position),
32 = easiest: verified against nflverse points allowed (Spearman -1.0 at every position, 2026-10-27). `game_time_local` is in the extracting machine's time zone.

**free-agent-weeks**: every free agent in `free-agents` × every completed week, so a week with no
ESPN stat entry is an explicit null row (`week_status = no_data`, e.g. unsigned or not active).
`bye` uses the player's current NFL team. ESPN player cards have **no weekly projections**.

**upcoming-lineups**: current (incomplete) week. `actual_points_so_far` is non-null once that
player's game has started. Same matchup columns and caveats as free-agents.

**player-news / player-props**: fetched for my roster only (one call per player); Phase 2 adds
flagged free agents. `story` can contain line breaks (quoted in the CSV). `implied_prob` is
derived from American odds and includes the sportsbook margin. ESPN occasionally returns the
same news item twice; it is flagged as a duplicate key and kept.

**upcoming-lineups** also has `fantasy_opponent_id`: the fantasy team this team plays this week.

## Analysis outputs (`analyze.py`)

| File | Contents |
|---|---|
| `analysis.json` | Everything the report needs: evidence (projection accuracy, opponent-rank check, usage backtest, replacement gap by position), lineup review with research cards, roster holes and waiver shortlists, how to make room for each hole pickup (`value.make_room`), spare K/D/ST to drop (`value.spares`), drop monitor |
| `analysis-waiver-candidates.csv` | Every free agent (key `player_id`) with usage, `value`, `gain_over_my_weakest` and hidden-value flags |

`report.py --type lineup|waivers|drops` renders `analysis.json` to `report-<type>.html`
(email-safe HTML: inline styles, no scripts).

Lineup cards carry `availability` (out / uncertain / active), `availability_reason`, and the
newest injury headline since the player's last game (`injury_news`, `injury_news_published`).
ESPN's `injury_status` alone is not used to bench a player: early in the week it is usually
the previous game's designation.

`pipeline.py` also writes `email-<type>.eml` when email isn't configured or on `--dry-run`, and
keeps roster snapshots in `state/rosters/` (git-ignored; carried between GitHub runs by cache).

`value` = recent expected fantasy points (xFP) for QB/RB/WR/TE, ESPN's week projection for K
and D/ST. Hidden value = low owned and (usage beating production, rising role, or a teammate
out). Drop monitor compares the run's `rosters` with the most recent earlier snapshot.

**nfl-\***: QB/RB/WR/TE/FB only (no K or D/ST usage data). `espn_id` comes from nflverse's
player table and joins to ESPN `player_id`; rows without one are kept. `offense_pct`,
`target_share` and `air_yards_share` are fractions (0-1). `total_fantasy_points_exp` is the
points a player's usage was worth on average under ffopportunity's PPR scoring (close to, but
not exactly, this league's rules); `_diff` = actual - expected.

**fp-ros / fp-week**: FantasyPros expert consensus rankings (PPR for RB/WR/TE). `ros_pos_rank` /
`week_pos_rank` = order on that position's page; `ros_overall_ecr` = average rank on the overall
ROS page (compares RB/WR/TE/QB). `espn_id` from the DynastyProcess crosswalk; D/STs have none and
join on `nfl_team` (FantasyPros JAC/WAS mapped to JAX/WSH). ROS is refreshed weekly upstream,
weekly ranks daily (`scrape_date`).
