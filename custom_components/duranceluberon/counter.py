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
  for a day once the index of the following day is known.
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
        indexes = [item.index_liters for item in real_items if item.index_liters is not None]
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


def compute_snapshot(readings: Iterable[DailyReading]) -> CounterSnapshot:
    """Compute the sensor values from the fetched readings."""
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
    last_daily = max(consumption_days, key=lambda day: day.day) if consumption_days else None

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
    )
