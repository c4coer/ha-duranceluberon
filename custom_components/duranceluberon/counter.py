"""Pure counter logic (no Home Assistant dependency, easy to unit test).

The portal gives, for each day, the meter index (``ni``, litres) and the
consumption of the day (``l``, litres).  Two counters are built from that:

* the **daily counter** (``daily_consumption_l``): consumption of the most
  recent day available;
* the **total counter** (``total_consumption_l``): sum of all daily
  consumptions since the integration was installed.

The total counter is persisted as a "base" (``base_total_l`` / ``base_until``):
the oldest days are folded into the base once they can no longer change, and
recent days are recomputed at every refresh.  This avoids double counting while
still picking up late corrections from the portal.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from .models import DailyReading

# A day is folded into the total base once it is at least this old.
FINALIZE_AFTER_DAYS = 3


@dataclass(slots=True)
class CounterState:
    """Persisted state of the total counter."""

    base_total_l: float = 0.0
    base_until: date | None = None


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
    total_consumption_l: float
    state: CounterState
    state_changed: bool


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


def compute_snapshot(
    readings: Iterable[DailyReading], today: date, state: CounterState
) -> CounterSnapshot:
    """Compute the sensor values for ``today`` from the fetched readings."""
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

    # Fold the days that are old enough to be final into the persisted base.
    cutoff = today - timedelta(days=FINALIZE_AFTER_DAYS)
    base_total = state.base_total_l
    base_until = state.base_until
    state_changed = False
    for day in sorted(consumption_days, key=lambda item: item.day):
        if day.day <= cutoff and (base_until is None or day.day > base_until):
            base_total += day.consumption_liters or 0.0
            base_until = day.day
            state_changed = True

    base_total = round(base_total, 3)
    total = base_total + sum(
        day.consumption_liters or 0.0
        for day in consumption_days
        if base_until is None or day.day > base_until
    )
    new_state = (
        CounterState(base_total_l=base_total, base_until=base_until)
        if state_changed
        else state
    )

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
        total_consumption_l=round(total, 3),
        state=new_state,
        state_changed=state_changed,
    )
