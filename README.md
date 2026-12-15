# espn-fantasy

Start/sit, waiver and drop-monitor reports for an ESPN fantasy football league.
See [PLAN.md](PLAN.md) for the approach and [DATA_DICTIONARY.md](DATA_DICTIONARY.md) for every file.

## Setup

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

League ID, team ID and season live in `config.toml`.

## Run

```
.venv\Scripts\python extract.py              # ESPN data -> output/<date>-*.csv
.venv\Scripts\python extract_nflverse.py     # NFL usage data
.venv\Scripts\python validate.py             # reconciliation + data-quality checks
.venv\Scripts\python analyze.py              # analysis.json + waiver candidates
.venv\Scripts\python report.py --type lineup # or waivers / drops -> output/<date>-report-*.html
.venv\Scripts\python extract.py --only rosters   # daily snapshot for the drop monitor
.venv\Scripts\python pipeline.py --job refresh --dry-run   # all of the above + site in output/site/
.venv\Scripts\python -m pytest
```

## Web app (GitHub Pages) and alerts

Live site: **https://blakezurman.github.io/espn-fantasy-site/** (Lineup, Waivers, Drops tabs).
The pages are public to anyone with the link and ask search engines not to index them.

`.github/workflows/reports.yml` runs `pipeline.py` and pushes `output/site/` to the public repo
`BlakeZurman/espn-fantasy-site`, which GitHub Pages serves. A Cloudflare Worker (`scheduler/`,
named `espn-fantasy-scheduler`) starts it on time, because GitHub's own schedule skipped or delayed
runs by hours. Times are Eastern and follow daylight saving:

| When | What happens |
|---|---|
| Every hour, 7 AM-11 PM | Site refreshes; a new waiver upgrade is emailed once |
| Sunday every 15 min, 11 AM-1 PM | Extra refreshes for inactives before the 1 PM games |
| Monday and Thursday every 15 min, 7-8:15 PM | Extra refreshes before the 8:15 PM night games |
| Actions > Fantasy reports > Run workflow | Refresh now; optionally also email a report |

Secrets in this repo (Settings > Secrets and variables > Actions):
- `SITE_TOKEN`: fine-grained personal access token, repository access **only**
  `BlakeZurman/espn-fantasy-site`, permission Contents: Read and write.
- `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `REPORT_TO`: for upgrade alerts and on-demand emails
  (Gmail app password: Google Account > Security > 2-Step Verification > App passwords).

Without `SITE_TOKEN` the runs still work; pages are saved as run artifacts instead of published.

**Research agent (optional, costs money): currently OFF** (turned off 2026-12-15 after test runs).
`research.py` adds a short, source-linked news read to the cards of questionable starters, their
backups and suggested pickups. It never changes the lineup or the moves. The key is already stored
as the repo secret `ANTHROPIC_FANTASY_API_KEY`, and `[research] model` is `claude-sonnet-5-5`
(measured: about $0.12 a player; Opus $0.22; Haiku $0.026 with weaker reads). To turn it back on,
set `[research] enabled = true` (and raise `monthly_budget_usd` if needed), then commit and push.
First-time setup, for reference:
1. Create an API key at console.anthropic.com (billed separately from a Claude subscription) and set
   a **monthly spend limit** there.
2. Add it as the repo secret `ANTHROPIC_FANTASY_API_KEY` (the workflow passes it to the code as
   `ANTHROPIC_API_KEY`).
3. Measure the cost on one player locally: set `ANTHROPIC_API_KEY`, then run
   `python research.py <date> --players 1` (uses `output/<date>-analysis.json`; install
   `requirements-research.txt` first).
4. Set `[research] enabled = true` and `monthly_budget_usd` in `config.toml`, then commit and push.
Each player is re-researched only when his news changes or after 12 hours. Spend is tracked in
`state/research-spend.json`, and the agent stops for the month at the budget.

Scheduler secrets (used by `.github/workflows/deploy-scheduler.yml`, which deploys `scheduler/`
whenever it changes; the schedule lives in `scheduler/worker.mjs`, checked by `scheduler/test.mjs`):
- `SCHEDULER_GITHUB_TOKEN`: fine-grained token, repository access **only** `BlakeZurman/espn-fantasy`,
  permission Actions: Read and write. When it expires, make a new one, update the secret, then
  Actions > Deploy scheduler > Run workflow.
- `CLOUDFLARE_API_TOKEN` ("Edit Cloudflare Workers" template) and `CLOUDFLARE_ACCOUNT_ID`.

**End of season:** the first run after the final fantasy week sends one "season complete" email,
switches the site to a "season complete" page, and disables the workflow (the Worker keeps firing
but GitHub refuses to start a disabled workflow, so nothing runs). Next season: change `season` in `config.toml`, push, then Actions >
Fantasy reports > Enable workflow (and delete the old `state-...` cache under Actions > Caches).
