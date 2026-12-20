"""Tests for the pure counter logic."""

from __future__ import annotations

from datetime import date

from custom_components.duranceluberon.counter import (
    CounterState,
    aggregate_daily,
    compute_snapshot,
)
from custom_components.duranceluberon.models import DailyReading


def reading(
    day: str,
    index_liters: float | None,
    consumption_liters: float | None,
    *,
    placeholder: bool = False,
    estimated: bool = False,
    serial: str | None = "SN123",
) -> DailyReading:
    return DailyReading(
        day=date.fromisoformat(day),
        index_liters=index_liters,
        consumption_liters=consumption_liters,
        placeholder=placeholder,
        estimated=estimated,
        serial=serial,
    )


WEEK = [
    reading("2026-12-12", 41975.0, 65.0),
    reading("2026-12-13", 42006.0, 35.0),
    reading("2026-12-14", 42035.0, 34.0),
    reading("2026-12-15", 42075.0, 40.0),
    reading("2026-12-16", 42107.0, 32.0),
]


def test_first_run_folds_old_days_and_fills_both_counters() -> None:
    snapshot = compute_snapshot(WEEK, date(2026, 12, 20), CounterState())

    # today - 3 days = 2026-12-17: every day of the week is final and folded.
    assert snapshot.state_changed is True
    assert snapshot.state.base_until == date(2026, 12, 16)
    assert snapshot.state.base_total_l == 206.0
    assert snapshot.total_consumption_l == 206.0

    # Daily counter = most recent day with consumption.
    assert snapshot.daily_date == date(2026, 12, 16)
    assert snapshot.daily_consumption_l == 32.0
    assert snapshot.daily_estimated is False
    assert snapshot.daily_serial == "SN123"

    # Meter index = highest index (litres).
    assert snapshot.index_date == date(2026, 12, 16)
    assert snapshot.index_liters == 42107.0


def test_recent_days_are_not_folded_yet() -> None:
    snapshot = compute_snapshot(WEEK, date(2026, 12, 16), CounterState())

    # today - 3 days = 2026-12-13: 12 and 13 are folded, 14..16 are recomputed.
    assert snapshot.state.base_until == date(2026, 12, 13)
    assert snapshot.state.base_total_l == 100.0
    assert snapshot.total_consumption_l == 206.0


def test_next_refresh_does_not_double_count() -> None:
    first = compute_snapshot(WEEK, date(2026, 12, 16), CounterState())
    state = first.state

    updated = [*WEEK, reading("2026-12-17", 42157.0, 50.0)]
    second = compute_snapshot(updated, date(2026, 12, 17), state)

    # Day 14 becomes final and is folded into the base.
    assert second.state.base_until == date(2026, 12, 14)
    assert second.state.base_total_l == 134.0
    assert second.total_consumption_l == 256.0
    # Same total as before + the new day, nothing counted twice.
    assert second.total_consumption_l == first.total_consumption_l + 50.0
    assert second.daily_date == date(2026, 12, 17)
    assert second.daily_consumption_l == 50.0


def test_recent_day_correction_is_taken_into_account() -> None:
    first = compute_snapshot(WEEK, date(2026, 12, 16), CounterState())
    corrected = [
        *WEEK[:-1],
        reading("2026-12-16", 42145.0, 70.0),
    ]
    second = compute_snapshot(corrected, date(2026, 12, 16), first.state)
    assert second.daily_consumption_l == 70.0
    assert second.total_consumption_l == first.total_consumption_l + 38.0
    assert second.index_liters == 42145.0


def test_no_new_final_day_keeps_state_untouched() -> None:
    first = compute_snapshot(WEEK, date(2026, 12, 16), CounterState())
    second = compute_snapshot(WEEK, date(2026, 12, 16), first.state)
    assert second.state_changed is False
    assert second.state is first.state
    assert second.total_consumption_l == first.total_consumption_l


def test_placeholders_are_ignored() -> None:
    readings = [
        *WEEK,
        reading("2026-12-17", None, None, placeholder=True),
        reading("2026-12-18", 99999.0, 500.0, placeholder=True),
    ]
    snapshot = compute_snapshot(readings, date(2026, 12, 20), CounterState())

    assert snapshot.index_date == date(2026, 12, 16)
    assert snapshot.index_liters == 42107.0
    assert snapshot.daily_date == date(2026, 12, 16)
    assert snapshot.total_consumption_l == 206.0


def test_estimated_and_negative_values() -> None:
    readings = [
        reading("2026-12-14", 42035.0, 34.0),
        reading("2026-12-15", 42075.0, 40.0, estimated=True),
        reading("2026-12-16", 42107.0, -5.0),
    ]
    snapshot = compute_snapshot(readings, date(2026, 12, 20), CounterState())

    # Negative consumption is discarded, estimated days are kept and flagged.
    assert snapshot.total_consumption_l == 74.0
    assert snapshot.daily_date == date(2026, 12, 15)
    assert snapshot.daily_consumption_l == 40.0
    assert snapshot.daily_estimated is True
    # The index of the last real reading is still used.
    assert snapshot.index_date == date(2026, 12, 16)
    assert snapshot.index_liters == 42107.0


def test_no_readings() -> None:
    snapshot = compute_snapshot([], date(2026, 12, 20), CounterState())
    assert snapshot.index_liters is None
    assert snapshot.daily_consumption_l is None
    assert snapshot.total_consumption_l == 0.0
    assert snapshot.daily_estimated is False


def test_aggregate_duplicate_days() -> None:
    days = aggregate_daily(
        [
            reading("2026-12-16", 42000.0, 10.0),
            reading("2026-12-16", 42050.0, 20.0, serial="SN999"),
            reading("2026-12-16", None, None, placeholder=True, serial=None),
        ]
    )
    assert list(days) == [date(2026, 12, 16)]
    merged = days[date(2026, 12, 16)]
    assert merged.index_liters == 42050.0
    assert merged.consumption_liters == 30.0
    assert merged.placeholder is False
    assert merged.serial == "SN999"
