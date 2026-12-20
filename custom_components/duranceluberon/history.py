"""In-memory cache of the daily readings fetched from the portal.

No Home Assistant dependency, so the logic is easy to unit test.

The portal publishes one reading per day, with about one day of lag, and may
revise the most recent days (estimated consumption).  The monthly and yearly
counters need every day of the current calendar year; reloading the whole
year at each refresh would send many requests to the portal.  Therefore:

* the current year (from January 1st, or the recent window in early January)
  is fetched on the first refresh and when the year changes;
* each subsequent refresh only reloads a recent window, which picks up new
  days and late revisions;
* if refreshes failed for a while, the window is extended back to the last
  successful fetch (with a small overlap for safety).

Nothing is persisted: on restart the current year is loaded again once.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

from .models import DailyReading

RECENT_DAYS = 14
GAP_OVERLAP_DAYS = 2


class ReadingHistory:
    """Keep the daily readings fetched for the current year."""

    def __init__(self, recent_days: int = RECENT_DAYS) -> None:
        self._recent_days = recent_days
        self._days: dict[date, list[DailyReading]] = {}
        self._year: int | None = None
        self._last_end: date | None = None

    def start_for(self, today: date) -> date:
        """Return the first day to fetch for a refresh on ``today``."""
        window_start = today - timedelta(days=self._recent_days - 1)
        if self._year != today.year:
            # First refresh or new year: load the whole current year (early
            # January also reloads a few December days for the daily sensor).
            return min(date(today.year, 1, 1), window_start)
        start = window_start
        if self._last_end is not None:
            # Cover any refresh failures since the last successful fetch.
            gap_start = self._last_end - timedelta(days=GAP_OVERLAP_DAYS)
            start = min(start, gap_start)
        return start

    def merge(
        self, start: date, end: date, readings: Iterable[DailyReading]
    ) -> None:
        """Replace the cached days in ``start..end`` with the fetched readings."""
        if self._year != end.year:
            self._days.clear()
            self._year = end.year
        for day in [day for day in self._days if start <= day <= end]:
            del self._days[day]
        for reading in readings:
            if start <= reading.day <= end:
                self._days.setdefault(reading.day, []).append(reading)
        self._last_end = end

    def readings(self) -> list[DailyReading]:
        """Return every cached reading, sorted by day."""
        return [
            reading for day in sorted(self._days) for reading in self._days[day]
        ]
