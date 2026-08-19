# mac-time-tracking

Parses Mac `pmset -g log` into daily `.csv` files for time-tracking (required in Germany).

Outputs `$WORKDIR/time-tracking/<year>/<month>.csv` — `WORKDIR` defaults to `~/Documents`.  
Set `MERGE_THRESHOLD` (minutes, default `15`) to control how close two sessions must be to be merged.

Requires **Python 3.7+**, no third-party dependencies.

## Installation

### Schedule via Automator

- Open Automator → **New Document** → **Calendar Alarm**
- Add a **Run Shell Script** action
- Set the script path to `<git_repo>/bin/mac-time-tracking`
- Save — this creates a Calendar event; open **Calendar** and set it to repeat **daily** or **weekly**

> The script uses the Python interpreter found in `<git_repo>/.venv/bin/python` (or the system Python if absent).

## Remarks

This code is 99% AI, however it works as expected.
