"""Command line: ``python -m fusion_today run`` works out how fusion would have done yesterday."""
import argparse
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from fusion_today import store
from fusion_today.periods import LONDON, yesterday
from fusion_today.pipeline import run_day
from fusion_today.plant import Plant

RUN_AT = (9, 30)  # London time. NESO publishes the previous day at about 08:20.
ATTEMPTS = 6
log = logging.getLogger("fusion_today")


def run_daily(process) -> None:
    """Run every morning, trying again hourly while a source is late. Never returns."""
    while True:
        now = datetime.now(LONDON)
        due = now.replace(hour=RUN_AT[0], minute=RUN_AT[1], second=0, microsecond=0)
        if due <= now:
            due += timedelta(days=1)
        log.info("Next run at %s", f"{due:%a %d %b %H:%M}")
        time.sleep(due.timestamp() - now.timestamp())
        for attempt in range(ATTEMPTS):
            if process([yesterday()]):
                break
            if attempt < ATTEMPTS - 1:
                time.sleep(3600)


def main() -> int:
    parser = argparse.ArgumentParser(prog="fusion_today", description=__doc__)
    parser.add_argument("command", choices=["run", "rebuild", "schedule"],
                        help="run: fetch and process days; rebuild: redo every stored day from raw data; "
                             "schedule: run every morning")
    parser.add_argument("--from", dest="first", type=date.fromisoformat, help="first day (default: yesterday)")
    parser.add_argument("--to", dest="last", type=date.fromisoformat, help="last day (default: the first day)")
    parser.add_argument("--out", type=Path, help="folder for one JSON file per day")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    connection = store.connect(os.environ["DATABASE_URL"])
    plant = Plant()

    def process(days: list[date], refetch: bool = True) -> bool:
        return all([run_day(connection, day, plant, args.out, refetch) for day in days])

    if args.command == "schedule":
        run_daily(process)
    if args.command == "rebuild":
        return 0 if process(store.raw_days(connection), refetch=False) else 1
    first = args.first or yesterday()
    last = args.last or first
    if not first <= last <= yesterday():
        parser.error("days must be in order and no later than yesterday")
    return 0 if process([first + timedelta(days=i) for i in range((last - first).days + 1)]) else 1


if __name__ == "__main__":
    sys.exit(main())
