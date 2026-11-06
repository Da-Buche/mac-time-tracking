#!/bin/bash
## Header to use the proper version when running this Python script directly
""":" Computes Mac battery logs `pmset -g log` into a .csv for Time-Tracking.

export ROOT="$(realpath "$(dirname "$0")/..")"
for candidate in "$ROOT/.venv/bin/python" python3 python; do PYTHON=$(command -v "$candidate") && break ; done
"$PYTHON" -c 'import sys; sys.version_info >= (3, 7) or sys.exit(f"Python >= 3.7 required (found {sys.version.split()[0]})")' || exit 1
exec "$PYTHON" "$0" "$@" ; ".
"""

from __future__ import annotations

import csv
import os
import re
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

LINE_PATTERN = re.compile(
    r"^(?P<stamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} [+-]\d{4})\s+"
    r"(?P<category>\S+(?: \S+)*?)\s*\t\s*(?P<message>.*)$"
)
ASSERTION_PATTERN = re.compile(
    r"^PID \d+\(.*?\) (?P<action>Created|TurnedOn|TurnedOff|TimedOut|Released)"
    r" UserIsActive\b.*\bid:(?P<id>\S+)"
)
ASSERTION_KINDS = {
    "Created": "assert_on",
    "TurnedOn": "assert_on",
    "TurnedOff": "assert_off",
    "TimedOut": "assert_off",
    "Released": "assert_off",
}


@dataclass(frozen=True)
class Event:
    """One power-management event relevant to user activity."""

    at: datetime
    kind: str
    key: str = ""


@dataclass
class DayData:
    """Intervals and UTC offset for one day."""

    utc: str
    intervals: list[tuple[datetime, datetime]]


def run_pmset_log() -> str:
    """Return raw pmset logs."""
    result = subprocess.run(
        ["pmset", "-g", "log"],
        check=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def classify_line(category: str, message: str) -> tuple[str, str] | None:
    """Map one pmset log line to an event kind and key."""
    if category == "Assertions":
        match = ASSERTION_PATTERN.match(message)
        if match:
            return ASSERTION_KINDS[match.group("action")], match.group("id")
        return None
    if category == "Sleep" and message.startswith("Entering Sleep"):
        return "sleep", ""
    if category == "Wake":
        return "wake", ""
    if category == "Start":
        return "boot", ""
    return None


def parse_events(raw_log: str) -> list[Event]:
    """Extract user-activity related events from pmset log text."""
    events: list[Event] = []
    for line in raw_log.splitlines():
        match = LINE_PATTERN.match(line)
        if not match:
            continue
        classified = classify_line(match.group("category"), match.group("message"))
        if not classified:
            continue
        at = datetime.strptime(match.group("stamp"), "%Y-%m-%d %H:%M:%S %z")
        kind, key = classified
        events.append(Event(at=at, kind=kind, key=key))
    events.sort(key=lambda ev: ev.at)
    return events


def split_interval_across_days(
    start: datetime,
    end: datetime,
) -> list[tuple[datetime, datetime]]:
    """Split one interval into day-bounded intervals."""
    if end <= start:
        return []

    current_start = start
    chunks: list[tuple[datetime, datetime]] = []

    while current_start.date() < end.date():
        day_end = datetime.combine(
            current_start.date(),
            time.max,
            tzinfo=current_start.tzinfo,
        )
        if day_end > current_start:
            chunks.append((current_start, day_end))

        current_start = datetime.combine(
            current_start.date() + timedelta(days=1),
            time(hour=0, minute=0),
            tzinfo=current_start.tzinfo,
        )

    if end > current_start:
        chunks.append((current_start, end))
    return chunks


def events_to_intervals(events: list[Event]) -> list[tuple[datetime, datetime]]:
    """Build intervals where a UserIsActive assertion is held while awake.

    UserIsActive assertions survive sleep (they only time out hours later),
    so sleep closes the interval and a full wake may reopen it. DarkWake is
    not a user wake. The still-open interval at the end of the log is
    dropped and picked up by a later run.
    """
    intervals: list[tuple[datetime, datetime]] = []
    held: set[str] = set()
    awake = True
    start: datetime | None = None

    for ev in events:
        if ev.kind == "assert_on":
            held.add(ev.key)
        elif ev.kind == "assert_off":
            held.discard(ev.key)
        elif ev.kind == "sleep":
            awake = False
        elif ev.kind == "wake":
            awake = True
        elif ev.kind == "boot":
            held.clear()
            awake = True

        active = bool(held) and awake
        if active and start is None:
            start = ev.at
        elif not active and start is not None:
            if ev.at > start:
                intervals.append((start, ev.at))
            start = None
    return intervals


def merge_intervals(
    intervals: list[tuple[datetime, datetime]],
    merge_threshold_minutes: int,
) -> list[tuple[datetime, datetime]]:
    """Merge overlapping or close intervals."""
    if not intervals:
        return []

    threshold = timedelta(minutes=merge_threshold_minutes)
    ordered = sorted(intervals, key=lambda item: item[0])
    merged: list[tuple[datetime, datetime]] = [ordered[0]]

    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + threshold:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def group_intervals_by_day(
    events: list[Event],
    merge_threshold_minutes: int,
) -> dict[date, DayData]:
    """Compile merged intervals per day from raw events."""
    intervals = events_to_intervals(events)

    by_day_intervals: dict[date, list[tuple[datetime, datetime]]] = defaultdict(list)
    by_day_utc: dict[date, str] = {}

    for start, end in intervals:
        for chunk_start, chunk_end in split_interval_across_days(start, end):
            day = chunk_start.date()
            by_day_intervals[day].append((chunk_start, chunk_end))
            by_day_utc.setdefault(day, chunk_start.strftime("%z"))

    by_day: dict[date, DayData] = {}
    for day, day_intervals in by_day_intervals.items():
        merged = merge_intervals(day_intervals, merge_threshold_minutes)
        by_day[day] = DayData(utc=by_day_utc[day], intervals=merged)

    return by_day


def parse_existing_day_row(row: dict[str, str]) -> tuple[date, DayData] | None:
    """Parse one CSV day row into intervals."""
    day_text = (row.get("date") or "").strip()
    if not day_text:
        return None

    try:
        day = date.fromisoformat(day_text)
    except ValueError:
        return None

    utc = (row.get("UTC") or "+0000").strip() or "+0000"
    intervals: list[tuple[datetime, datetime]] = []

    def parse_clock(value: str) -> datetime | None:
        stamp = f"{day} {value} {utc}"
        try:
            return datetime.strptime(stamp, "%Y-%m-%d %H:%M %z")
        except ValueError:
            pass

        try:
            return datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S %z")
        except ValueError:
            return None

    pair_index = 0
    while True:
        in_key = f"in{pair_index}"
        out_key = f"out{pair_index}"
        if in_key not in row and out_key not in row:
            break

        in_val = (row.get(in_key) or "").strip()
        out_val = (row.get(out_key) or "").strip()
        if in_val and out_val:
            start = parse_clock(in_val)
            end = parse_clock(out_val)
            if start and end and end > start:
                intervals.append((start, end))

        pair_index += 1

    return day, DayData(utc=utc, intervals=intervals)


def read_month_csv(path: Path) -> dict[date, DayData]:
    """Read an existing month CSV file."""
    if not path.exists():
        return {}

    by_day: dict[date, DayData] = {}
    with path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            parsed = parse_existing_day_row(row)
            if not parsed:
                continue
            day, day_data = parsed
            by_day[day] = day_data
    return by_day


def format_total(intervals: list[tuple[datetime, datetime]]) -> str:
    """Compute HH:MM from intervals."""
    total_seconds = sum((end - start).total_seconds() for start, end in intervals)
    total_minutes = round(total_seconds / 60)
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}:{minutes:02d}"


def write_month_csv(path: Path, by_day: dict[date, DayData]) -> None:
    """Write month CSV rows with month-sized in/out columns."""
    path.parent.mkdir(parents=True, exist_ok=True)

    max_pairs = max(
        (len(day_data.intervals) for day_data in by_day.values()), default=0
    )

    fieldnames = ["date", "total", "UTC"]
    for idx in range(max_pairs):
        fieldnames.extend([f"in{idx}", f"out{idx}"])

    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()

        for day in sorted(by_day):
            day_data = by_day[day]
            row: dict[str, str] = {
                "date": day.isoformat(),
                "total": format_total(day_data.intervals),
                "UTC": day_data.utc,
            }

            for idx in range(max_pairs):
                if idx < len(day_data.intervals):
                    start, end = day_data.intervals[idx]
                    row[f"in{idx}"] = start.strftime("%H:%M")
                    row[f"out{idx}"] = end.strftime("%H:%M")
                else:
                    row[f"in{idx}"] = ""
                    row[f"out{idx}"] = ""

            writer.writerow(row)


def merge_new_data_into_month(
    month_file: Path,
    new_days: dict[date, DayData],
    merge_threshold_minutes: int,
) -> None:
    """Merge existing month data with new day intervals and write back."""
    existing_days = read_month_csv(month_file)
    all_days = dict(existing_days)

    for day, new_data in new_days.items():
        existing = all_days.get(day)
        if not existing:
            merged = merge_intervals(new_data.intervals, merge_threshold_minutes)
            all_days[day] = DayData(utc=new_data.utc, intervals=merged)
            continue

        merged_intervals = merge_intervals(
            existing.intervals + new_data.intervals,
            merge_threshold_minutes,
        )
        all_days[day] = DayData(
            utc=new_data.utc or existing.utc, intervals=merged_intervals
        )

    write_month_csv(month_file, all_days)


def resolve_output_root() -> Path:
    """Resolve output root directory from environment."""
    workdir = os.environ.get("WORKDIR")
    if not workdir:
        workdir = str(Path.home() / "Documents")
    return Path(workdir).expanduser().resolve() / "time-tracking"


def main() -> int:
    """Process pmset logs and update monthly time-tracking CSV files."""
    merge_threshold = int(os.environ.get("MERGE_THRESHOLD", "15"))
    output_root = resolve_output_root()

    raw_log = run_pmset_log()
    events = parse_events(raw_log)
    new_by_day = group_intervals_by_day(events, merge_threshold)

    by_month: dict[tuple[int, int], dict[date, DayData]] = defaultdict(dict)
    for day, data in new_by_day.items():
        by_month[(day.year, day.month)][day] = data

    for (year, month), days_data in sorted(by_month.items()):
        month_file = output_root / f"{year:04d}" / f"{month:02d}.csv"
        merge_new_data_into_month(month_file, days_data, merge_threshold)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
