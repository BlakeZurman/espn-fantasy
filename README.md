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
`BlakeZurman/espn-fantasy-site`, which GitHub Pages serves (Eastern time):

| When | What happens |
|---|---|
| 7 AM, then every 3 hours 9 AM-9 PM | Site refreshes; a new waiver upgrade is emailed once |
| Sunday 11:15, 11:45 AM, 12:15, 12:45 PM | Extra refreshes for inactives before 1 PM games |
| Actions > Fantasy reports > Run workflow | Refresh now; optionally also email a report |

Secrets in this repo (Settings > Secrets and variables > Actions):
- `SITE_TOKEN`: fine-grained personal access token, repository access **only**
  `BlakeZurman/espn-fantasy-site`, permission Contents: Read and write.
- `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `REPORT_TO`: for upgrade alerts and on-demand emails
  (Gmail app password: Google Account > Security > 2-Step Verification > App passwords).

Without `SITE_TOKEN` the runs still work; pages are saved as run artifacts instead of published.

**End of season:** the first run after the final fantasy week sends one "season complete" email,
switches the site to a "season complete" page, and disables the workflow. Next season: change `season` in `config.toml`, push, then Actions >
Fantasy reports > Enable workflow (and delete the old `state-...` cache under Actions > Caches).
