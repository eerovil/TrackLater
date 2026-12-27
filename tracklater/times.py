"""Local days and wall-clock times. Everything stored is UTC epoch seconds.

A moment is shown as a day and "HH:MM" on that day's clock. An entry that runs past
midnight ends at "25:30" of the day it began, so start and end share one day.
"""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

HALF_HOUR = 1800


class Clock:
    def __init__(self, zone: str) -> None:
        self.zone = ZoneInfo(zone)

    def local(self, ts: float) -> datetime:
        return datetime.fromtimestamp(ts, self.zone)

    def day(self, ts: float) -> str:
        return self.local(ts).date().isoformat()

    def at(self, day: str, clock: str) -> int:
        """The moment a day's clock shows ``clock`` ("07:30", up to "47:59")."""
        match = re.fullmatch(r'(\d{1,2}):([0-5]\d)', clock)
        if not match or int(match[1]) > 47:
            raise ValueError(f'{clock!r} is not a time like 07:30')
        extra, hour = divmod(int(match[1]), 24)
        base = date.fromisoformat(day) + timedelta(days=extra)
        return int(datetime(base.year, base.month, base.day, hour, int(match[2]),
                            tzinfo=self.zone).timestamp())

    def shown(self, day: str, ts: float) -> str:
        """``ts`` on the clock of ``day``."""
        moment = self.local(ts)
        days = (moment.date() - date.fromisoformat(day)).days
        return f'{moment.hour + 24 * days:02d}:{moment.minute:02d}'

    def bounds(self, day: str) -> tuple[int, int]:
        return self.at(day, '00:00'), self.at(day, '24:00')

    def month_bounds(self, day: str) -> tuple[int, int]:
        first = date.fromisoformat(day).replace(day=1)
        after = (first + timedelta(days=32)).replace(day=1)
        return self.at(first.isoformat(), '00:00'), self.at(after.isoformat(), '00:00')


def days(first: str, last: str) -> list[str]:
    """Every day from ``first`` to ``last``, both included."""
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    return [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]


def week_of(day: str) -> list[str]:
    asked = date.fromisoformat(day)
    monday = asked - timedelta(days=asked.weekday())
    return days(monday.isoformat(), (monday + timedelta(days=6)).isoformat())


def overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0, min(a_end, b_end) - max(a_start, b_start))
