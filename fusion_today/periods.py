"""Settlement days and periods: GB trades in half-hours counted from local midnight."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")


def day_start_utc(day: date) -> datetime:
    """Local midnight at the start of ``day``, in UTC."""
    return datetime.combine(day, time(), LONDON).astimezone(timezone.utc)


def period_starts(day: date) -> list[datetime]:
    """UTC start of each settlement period: 48 a day, 46 or 50 when the clocks change."""
    start, end = day_start_utc(day), day_start_utc(day + timedelta(days=1))
    return [start + timedelta(minutes=30 * i) for i in range(int((end - start) / timedelta(minutes=30)))]


def yesterday() -> date:
    """The last complete day in London."""
    return datetime.now(LONDON).date() - timedelta(days=1)
