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
.venv\Scripts\python pipeline.py --job manual --reports lineup --dry-run   # all of the above, saves .eml
.venv\Scripts\python -m pytest
```

## Scheduled emails (GitHub Actions)

`.github/workflows/reports.yml` runs `pipeline.py` on a schedule (Eastern time):

| When | Email |
|---|---|
| Daily 9 AM | Drop alert, only if a valuable player was dropped |
| Tuesday 9 AM | Waivers |
| Thursday 11 AM, Saturday 9 PM | Lineup |
| Sunday 11:45 AM | Lineup, only if the advice changed since Saturday |

One-time setup:
1. Turn on 2-Step Verification for the sending Gmail account, then create an app password
   (Google Account > Security > 2-Step Verification > App passwords).
2. In the GitHub repo: Settings > Secrets and variables > Actions > New repository secret.
   Add `GMAIL_USER` (sending address), `GMAIL_APP_PASSWORD` (the app password) and
   `REPORT_TO` (where reports go).
3. Actions tab > Fantasy reports > Run workflow to send a report now (also works from the
   GitHub mobile app).

Without the secrets the runs still work; reports are saved as run artifacts instead of emailed.

**End of season:** the first run after the final fantasy week sends one "season complete" email
and disables the workflow. Next season: change `season` in `config.toml`, push, then Actions >
Fantasy reports > Enable workflow (and delete the old `state-...` cache under Actions > Caches).
