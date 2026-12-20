"""Tests for the in-memory reading history (pure logic)."""

from __future__ import annotations

from datetime import date

from custom_components.duranceluberon.history import ReadingHistory
from custom_components.duranceluberon.models import DailyReading


def reading(day: str, liters: float | None = 10.0, *, placeholder: bool = False) -> DailyReading:
    return DailyReading(
        day=date.fromisoformat(day),
        index_liters=None if placeholder else 1000.0 + (liters or 0.0),
        consumption_liters=None if placeholder else liters,
        placeholder=placeholder,
    )


def test_first_refresh_loads_current_year() -> None:
    history = ReadingHistory()
    assert history.start_for(date(2026, 12, 20)) == date(2026, 1, 1)
    assert history.readings() == []


def test_early_january_includes_previous_year_days() -> None:
    history = ReadingHistory()
    # 14-day window starts on 2025-12-23, before January 1st.
    assert history.start_for(date(2026, 1, 5)) == date(2025, 12, 23)


def test_subsequent_refresh_only_reloads_recent_window() -> None:
    history = ReadingHistory()
    history.merge(
        date(2026, 1, 1),
        date(2026, 12, 20),
        [reading("2026-12-19"), reading("2026-12-20", 20.0)],
    )
    assert history.start_for(date(2026, 12, 21)) == date(2026, 12, 8)

    history.merge(
        date(2026, 12, 8),
        date(2026, 12, 21),
        [
            reading("2026-12-19", 10.0),
            reading("2026-12-20", 40.0),
            reading("2026-12-21", 12.0),
        ],
    )

    readings = history.readings()
    assert [(item.day, item.consumption_liters) for item in readings] == [
        (date(2026, 12, 19), 10.0),
        (date(2026, 12, 20), 40.0),  # revised value replaced the old one
        (date(2026, 12, 21), 12.0),  # new day picked up
    ]


def test_gap_extends_window_after_failures() -> None:
    history = ReadingHistory()
    history.merge(date(2026, 1, 1), date(2026, 12, 1), [reading("2026-12-01")])
    # Recent window would start on Dec 7, but the last success was Dec 1:
    # fetch from Nov 29 (2-day overlap) so no day is missed.
    assert history.start_for(date(2026, 12, 20)) == date(2026, 11, 29)


def test_merge_replaces_window_and_ignores_outside_days() -> None:
    history = ReadingHistory()
    history.merge(
        date(2026, 1, 1),
        date(2026, 1, 31),
        [
            reading("2025-12-31"),
            reading("2026-01-10", 5.0),
            reading("2026-01-31", 7.0),
            reading("2026-02-01"),
        ],
    )
    assert [item.day for item in history.readings()] == [
        date(2026, 1, 10),
        date(2026, 1, 31),
    ]

    history.merge(
        date(2026, 1, 10),
        date(2026, 1, 10),
        [reading("2026-01-10", 9.0)],
    )
    assert [(item.day, item.consumption_liters) for item in history.readings()] == [
        (date(2026, 1, 10), 9.0),
        (date(2026, 1, 31), 7.0),
    ]


def test_new_year_replaces_history() -> None:
    history = ReadingHistory()
    history.merge(
        date(2025, 12, 1),
        date(2025, 12, 31),
        [reading("2025-12-30"), reading("2025-12-31")],
    )

    # New year: reload from the recent window (which crosses into 2025).
    assert history.start_for(date(2026, 1, 2)) == date(2025, 12, 20)

    history.merge(
        date(2025, 12, 20),
        date(2026, 1, 2),
        [reading("2025-12-31"), reading("2026-01-01")],
    )
    assert [item.day for item in history.readings()] == [
        date(2025, 12, 31),
        date(2026, 1, 1),
    ]


def test_placeholder_replaced_by_real_reading() -> None:
    history = ReadingHistory()
    history.merge(
        date(2026, 1, 1),
        date(2026, 1, 3),
        [reading("2026-01-02", placeholder=True)],
    )
    history.merge(
        date(2026, 1, 1),
        date(2026, 1, 3),
        [reading("2026-01-02", 25.0)],
    )
    readings = history.readings()
    assert len(readings) == 1
    assert readings[0].day == date(2026, 1, 2)
    assert readings[0].placeholder is False
    assert readings[0].consumption_liters == 25.0
