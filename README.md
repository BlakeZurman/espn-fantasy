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
.venv\Scripts\python -m pytest
```
