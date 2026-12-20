"""Pure counter logic (no Home Assistant dependency, easy to unit test).

The portal gives, for each day, the meter index (``ni``, litres) and the
consumption of the day (``l``, litres).  From that:

* the **meter index** (``index_liters``) is the last real index ``ni`` read on
  the meter: it is the meter's *total* cumulative consumption since it was
  installed (42,148 L = 42.148 m³ in the example data);
* the **total counter** (``total_consumption_l``) is that same meter index,
  expressed in litres — the actual total of the meter, not a sum computed by
  the integration;
* the **daily counter** (``daily_consumption_l``) is the consumption of the
  most recent day that has a ``l`` value.  Note that the latest index can be
  one day ahead of the latest daily consumption: the portal publishes ``l``
  for a day once the index of the following day is known;
* the **monthly counter** (``monthly_consumption_l``) sums the ``l`` values of
  the current calendar month, and the **yearly counter**
  (``yearly_consumption_l``) sums those of the current calendar year.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from .models import DailyReading


@dataclass(slots=True)
class CounterSnapshot:
    """Values exposed by the sensors for one coordinator refresh."""

    index_liters: float | None
    index_date: date | None
    index_serial: str | None
    daily_consumption_l: float | None
    daily_date: date | None
    daily_estimated: bool
    daily_serial: str | None
    total_consumption_l: float | None
    monthly_consumption_l: float | None
    monthly_year: int | None
    monthly_month: int | None
    monthly_days: int
    yearly_consumption_l: float | None
    yearly_year: int | None
    yearly_days: int


def aggregate_daily(readings: Iterable[DailyReading]) -> dict[date, DailyReading]:
    """Merge readings by day.

    The portal normally returns one record per day.  If several records share
    the same date, consumptions are summed and the highest index is kept.
    """
    grouped: dict[date, list[DailyReading]] = {}
    for reading in readings:
        grouped.setdefault(reading.day, []).append(reading)

    days: dict[date, DailyReading] = {}
    for day, items in grouped.items():
        items = sorted(items, key=lambda item: item.day)
        real_items = [item for item in items if not item.placeholder]
        indexes = [
            item.index_liters for item in real_items if item.index_liters is not None
        ]
        consumptions = [
            item.consumption_liters
            for item in real_items
            if item.consumption_liters is not None and item.consumption_liters >= 0
        ]
        consumption_items = [
            item
            for item in real_items
            if item.consumption_liters is not None and item.consumption_liters >= 0
        ]
        serial = next((item.serial for item in reversed(items) if item.serial), None)
        days[day] = DailyReading(
            day=day,
            index_liters=max(indexes) if indexes else None,
            consumption_liters=sum(consumptions) if consumptions else None,
            placeholder=all(item.placeholder for item in items),
            estimated=bool(consumption_items)
            and all(item.estimated for item in consumption_items),
            serial=serial,
            previous_day=items[0].previous_day,
            next_day=items[-1].next_day,
        )
    return days


def compute_snapshot(
    readings: Iterable[DailyReading], today: date | None = None
) -> CounterSnapshot:
    """Compute the sensor values from the fetched readings.

    ``today`` is the reference day for the monthly and yearly counters.  It
    defaults to the most recent day found in ``readings`` (used by tests).
    """
    days = aggregate_daily(readings)

    index_days = [
        day for day in days.values() if not day.placeholder and day.index_liters is not None
    ]
    last_index = max(index_days, key=lambda day: day.day) if index_days else None

    consumption_days = [
        day
        for day in days.values()
        if not day.placeholder
        and day.consumption_liters is not None
        and day.consumption_liters >= 0
    ]
    last_daily = (
        max(consumption_days, key=lambda day: day.day) if consumption_days else None
    )

    reference = today
    if reference is None and days:
        reference = max(days)

    monthly_consumption_l: float | None = None
    monthly_year: int | None = None
    monthly_month: int | None = None
    monthly_days = 0
    yearly_consumption_l: float | None = None
    yearly_year: int | None = None
    yearly_days = 0

    # Without any real reading (portal error or only placeholders), the
    # monthly and yearly counters stay unknown instead of showing 0 L.
    has_real_reading = any(not day.placeholder for day in days.values())
    if reference is not None and has_real_reading:
        monthly_year = reference.year
        monthly_month = reference.month
        yearly_year = reference.year
        month_items = [
            day
            for day in consumption_days
            if day.day.year == reference.year and day.day.month == reference.month
        ]
        year_items = [day for day in consumption_days if day.day.year == reference.year]
        monthly_days = len(month_items)
        yearly_days = len(year_items)
        monthly_consumption_l = round(
            sum(
                day.consumption_liters
                for day in month_items
                if day.consumption_liters is not None
            ),
            3,
        )
        yearly_consumption_l = round(
            sum(
                day.consumption_liters
                for day in year_items
                if day.consumption_liters is not None
            ),
            3,
        )

    # The meter index (``ni``) already is the meter's total consumption:
    # do not sum daily values, expose the index itself as the total counter.
    return CounterSnapshot(
        index_liters=last_index.index_liters if last_index else None,
        index_date=last_index.day if last_index else None,
        index_serial=last_index.serial if last_index else None,
        daily_consumption_l=(
            round(last_daily.consumption_liters, 3)
            if last_daily and last_daily.consumption_liters is not None
            else None
        ),
        daily_date=last_daily.day if last_daily else None,
        daily_estimated=last_daily.estimated if last_daily else False,
        daily_serial=last_daily.serial if last_daily else None,
        total_consumption_l=(
            round(last_index.index_liters, 3)
            if last_index and last_index.index_liters is not None
            else None
        ),
        monthly_consumption_l=monthly_consumption_l,
        monthly_year=monthly_year,
        monthly_month=monthly_month,
        monthly_days=monthly_days,
        yearly_consumption_l=yearly_consumption_l,
        yearly_year=yearly_year,
        yearly_days=yearly_days,
    )
