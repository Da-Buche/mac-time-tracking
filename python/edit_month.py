#!/bin/bash
## Header to use the proper version when running this Python script directly
""":" Computes an edited time-tracking CSV by removing holidays and weekends, and adjusting times to account for hour shortfalls.

export ROOT="$(realpath "$(dirname "$0")/..")"
for candidate in "$ROOT/.venv/bin/python" python3 python; do PYTHON=$(command -v "$candidate") && break ; done
"$PYTHON" -c 'import sys; sys.version_info >= (3, 7) or sys.exit(f"Python >= 3.7 required (found {sys.version.split()[0]})")' || exit 1
exec "$PYTHON" "$0" "$@" ; ".
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path


KRONOS_HOLIDAYS = Path.home() / "projects" / "kronos-mcp" / ".venv" / "bin" / "kronos-holidays"
TIME_TRACKING_ROOT = Path.home() / "Documents" / "time-tracking"


def parse_args() -> argparse.Namespace:
    """Parse YYYY and MM arguments."""
    ap = argparse.ArgumentParser(
        description="Edit a monthly time-tracking CSV by removing holidays and weekends."
    )
    ap.add_argument("year", type=int, help="4-digit year (e.g. 2026)")
    ap.add_argument("month", type=int, help="2-digit month (01-12)")
    args = ap.parse_args()

    if not (1900 <= args.year <= 3000):
        ap.error(f"year must be 1900-3000, got {args.year}")
    if not (1 <= args.month <= 12):
        ap.error(f"month must be 01-12, got {args.month:02d}")

    args.year_str = f"{args.year:04d}"
    args.month_str = f"{args.month:02d}"
    return args


def compute_month_bounds(year: int, month: int) -> tuple[str, str]:
    """Compute --from and --to dates for kronos-holidays."""
    from_date = date(year, month, 1)
    if month == 12:
        to_date = date(year + 1, 1, 1)
    else:
        to_date = date(year, month + 1, 1)
    return from_date.isoformat(), to_date.isoformat()


def run_kronos_holidays(year: int, month: int, work_dir: Path) -> list[str]:
    """Run kronos-holidays and return list of holiday date strings."""
    from_str, to_str = compute_month_bounds(year, month)
    holidays_file = work_dir / f"{month:02d}_holidays.json"

    result = subprocess.run(
        [str(KRONOS_HOLIDAYS), "--from", from_str, "--to", to_str, "-o", str(holidays_file)],
        cwd=str(work_dir),
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        print(f"kronos-holidays error: {result.stderr}", file=sys.stderr)
        return []

    holidays_data = json.loads(holidays_file.read_text())
    holiday_dates = [h["date"] for h in holidays_data.get("holidays", [])]
    return holiday_dates


def time_to_minutes(time_str: str) -> int | None:
    """Convert HH:MM to minutes since midnight. Returns None for empty strings."""
    if not time_str or not time_str.strip():
        return None
    parts = time_str.strip().split(":")
    return int(parts[0]) * 60 + int(parts[1])


def minutes_to_time(minutes: int) -> str:
    """Convert minutes since midnight to HH:MM string."""
    hours, mins = divmod(minutes, 60)
    return f"{hours:02d}:{mins:02d}"


def read_month_csv(path: Path) -> list[dict]:
    """Read CSV and return list of row dicts with parsed time data."""
    if not path.exists():
        return []

    rows = []
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            parsed = parse_row(row)
            if parsed:
                rows.append(parsed)
    return rows


def parse_row(row: dict) -> dict | None:
    """Parse a single CSV row into a structured dict."""
    date_str = (row.get("date") or "").strip()
    if not date_str:
        return None

    try:
        day_date = date.fromisoformat(date_str)
    except ValueError:
        return None

    utc = (row.get("UTC") or "+0000").strip() or "+0000"

    # Collect all in/out pairs
    intervals = []
    pair_idx = 0
    while True:
        in_key = f"in{pair_idx}"
        out_key = f"out{pair_idx}"
        if in_key not in row and out_key not in row:
            break
        in_val = (row.get(in_key) or "").strip()
        out_val = (row.get(out_key) or "").strip()
        if in_val and out_val:
            in_min = time_to_minutes(in_val)
            out_min = time_to_minutes(out_val)
            if in_min is not None and out_min is not None and out_min > in_min:
                intervals.append((in_min, out_min))
        pair_idx += 1

    # Compute total minutes for this day
    total_minutes = sum((end - start) for start, end in intervals) if intervals else 0

    return {
        "date": day_date,
        "date_str": date_str,
        "utc": utc,
        "intervals": intervals,
        "total_minutes": total_minutes,
        "total_hours": total_minutes / 60.0,
        "row": row,
    }


def is_weekend(d: date) -> bool:
    """Check if a date falls on Saturday or Sunday."""
    return d.weekday() in (5, 6)  # 5=Saturday, 6=Sunday


def day_qualifies_for_extension(day: dict) -> bool:
    """Check if a day can be extended without crossing midnight."""
    if not day["intervals"]:
        return False
    first_in = min(start for start, end in day["intervals"])
    last_out = max(end for start, end in day["intervals"])
    # first_in >= 15 means we can subtract 15 minutes without going below 00:00
    # last_out <= 23*60+45 = 1425 means we can add 15 minutes without going above 23:59
    return first_in >= 15 and last_out <= 1425


def find_longest_day(days: list[dict]) -> dict | None:
    """Return the day with the most total minutes, or None."""
    return max(days, key=lambda d: d["total_minutes"]) if days else None


def adjust_day(day: dict) -> dict:
    """Extend the first in by 15 min and last out by 15 min."""
    new_intervals = [list(iv) for iv in day["intervals"]]
    if not new_intervals:
        return day

    # Find the interval to extend: earliest in gets -15, latest out gets +15
    first_in_idx = min(range(len(new_intervals)), key=lambda i: new_intervals[i][0])
    last_out_idx = max(range(len(new_intervals)), key=lambda i: new_intervals[i][1])

    new_intervals[first_in_idx][0] -= 15
    new_intervals[last_out_idx][1] += 15

    total_minutes = sum((end - start) for start, end in new_intervals)

    return {
        **day,
        "intervals": new_intervals,
        "total_minutes": total_minutes,
        "total_hours": total_minutes / 60.0,
        "adjusted": True,
    }


def trim_edge(intervals: list[list[int]], minutes: int, from_end: bool) -> None:
    """Remove `minutes` from the start (or end) of the day, in place.

    Slots shorter than or equal to the remaining amount are dropped entirely
    and the remainder cascades to the next slot.
    """
    remaining = minutes
    while remaining > 0 and intervals:
        idx = -1 if from_end else 0
        dur = intervals[idx][1] - intervals[idx][0]
        if dur <= remaining:
            intervals.pop(idx)
            remaining -= dur
        elif from_end:
            intervals[idx][1] -= remaining
            remaining = 0
        else:
            intervals[idx][0] += remaining
            remaining = 0


def trim_longest_day(day: dict) -> dict:
    """Remove 15 min from the earliest slot and 15 min from the latest slot."""
    new_intervals = sorted([list(iv) for iv in day["intervals"]])
    if not new_intervals:
        return day

    trim_edge(new_intervals, 15, from_end=False)
    trim_edge(new_intervals, 15, from_end=True)

    total_minutes = sum((end - start) for start, end in new_intervals)

    return {
        **day,
        "intervals": new_intervals,
        "total_minutes": total_minutes,
        "total_hours": total_minutes / 60.0,
        "trimmed": True,
    }


def format_total(total_minutes: int) -> str:
    """Format total minutes as HH:MM."""
    hours, mins = divmod(total_minutes, 60)
    return f"{hours:02d}:{mins:02d}"


def write_edited_csv(path: Path, days: list[dict], max_pairs: int) -> None:
    """Write the edited CSV file."""
    path.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = ["date", "total", "UTC"]
    for idx in range(max_pairs):
        fieldnames.extend([f"in{idx}", f"out{idx}"])

    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for day in sorted(days, key=lambda d: d["date"]):
            row = {
                "date": day["date"].isoformat(),
                "total": format_total(day["total_minutes"]),
                "UTC": day["utc"],
            }

            for idx in range(max_pairs):
                if idx < len(day["intervals"]):
                    start, end = day["intervals"][idx]
                    row[f"in{idx}"] = minutes_to_time(start)
                    row[f"out{idx}"] = minutes_to_time(end)
                else:
                    row[f"in{idx}"] = ""
                    row[f"out{idx}"] = ""

            writer.writerow(row)


def main() -> int:
    """Main entry point."""
    args = parse_args()
    year = args.year
    month = args.month
    year_str = args.year_str
    month_str = args.month_str

    # Step 1: Resolve paths
    csv_path = TIME_TRACKING_ROOT / year_str / f"{month_str}.csv"
    work_dir = TIME_TRACKING_ROOT / year_str
    edited_path = work_dir / f"{month_str}_edited.csv"

    print(f"Reading {csv_path}", file=sys.stderr)
    print(f"Work directory: {work_dir}", file=sys.stderr)

    # Step 2: Read the CSV
    rows = read_month_csv(csv_path)
    if not rows:
        print("No data rows found in CSV. Writing empty edited CSV.", file=sys.stderr)
        write_edited_csv(edited_path, [], 0)
        return 0

    # Step 3: Run kronos-holidays
    print("Running kronos-holidays...", file=sys.stderr)
    holiday_dates = run_kronos_holidays(year, month, work_dir)
    holiday_set = set(holiday_dates)
    print(f"Found {len(holiday_set)} holiday entries", file=sys.stderr)

    # Step 4: Filter out weekends and holidays
    worked_days = []
    removed_count = 0
    for row_data in rows:
        d = row_data["date"]
        if is_weekend(d) or d.isoformat() in holiday_set:
            removed_count += 1
            continue
        worked_days.append(row_data)

    print(f"Removed {removed_count} days (weekends + holidays), {len(worked_days)} worked days remain", file=sys.stderr)

    # Step 5: Calculate shortfall
    actual_hours = sum(d["total_hours"] for d in worked_days)
    expected_hours = len(worked_days) * 8.0
    shortfall = expected_hours - actual_hours

    print(f"Total hours: {actual_hours:.1f} / {expected_hours:.1f} (shortfall: {shortfall:.1f}h)", file=sys.stderr)

    # Step 6: If shortfall > 0, extend the day with smallest hours
    if shortfall > 0:
        qualifying = [d for d in worked_days if day_qualifies_for_extension(d)]
        if not qualifying:
            print("WARNING: No qualifying day for time extension (all days start/end near midnight)", file=sys.stderr)
        else:
            best_day = min(qualifying, key=lambda d: d["total_minutes"])
            idx = worked_days.index(best_day)
            print(f"Extending {best_day['date'].isoformat()} (smallest: {format_total(best_day['total_minutes'])})", file=sys.stderr)

            shortfall_minutes = len(worked_days) * 480 - sum(d["total_minutes"] for d in worked_days)
            extensions = 0
            while shortfall_minutes > 0:
                if not day_qualifies_for_extension(worked_days[idx]):
                    print(
                        f"WARNING: {best_day['date'].isoformat()} cannot be extended further without crossing midnight, "
                        f"{format_total(shortfall_minutes)} still missing",
                        file=sys.stderr,
                    )
                    break
                worked_days[idx] = adjust_day(worked_days[idx])
                shortfall_minutes = len(worked_days) * 480 - sum(d["total_minutes"] for d in worked_days)
                extensions += 1
                print(f"  Extension {extensions}: day total now {format_total(worked_days[idx]['total_minutes'])}", file=sys.stderr)

    # Step 6b: If excess hours, trim the longest day
    cap_minutes = len(worked_days) * 480 + 960  # (worked_days * 8) + 16, in minutes
    excess = sum(d["total_minutes"] for d in worked_days) - cap_minutes

    if excess > 0:
        print(f"Excess: {format_total(excess)} over cap {format_total(cap_minutes)}", file=sys.stderr)

    cycles = 0
    while excess > 0:
        longest = find_longest_day(worked_days)
        if not longest or longest["total_minutes"] == 0:
            break
        idx = worked_days.index(longest)
        worked_days[idx] = trim_longest_day(longest)
        excess = sum(d["total_minutes"] for d in worked_days) - cap_minutes
        cycles += 1
        print(
            f"  Trim {cycles}: {longest['date'].isoformat()} "
            f"{format_total(longest['total_minutes'])} -> {format_total(worked_days[idx]['total_minutes'])}, "
            f"month total now {format_total(sum(d['total_minutes'] for d in worked_days))}",
            file=sys.stderr,
        )

    # Step 7: Write output
    max_pairs = max((len(d["intervals"]) for d in worked_days), default=0)
    write_edited_csv(edited_path, worked_days, max_pairs)
    print(f"Wrote {edited_path}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
