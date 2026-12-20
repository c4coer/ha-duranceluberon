"""Tests for the pure counter logic."""

from __future__ import annotations

from datetime import date

from custom_components.duranceluberon.counter import aggregate_daily, compute_snapshot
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


def test_index_and_total_come_from_meter_index() -> None:
    snapshot = compute_snapshot(WEEK)

    # Meter index = highest real index (litres) = meter total consumption.
    assert snapshot.index_date == date(2026, 12, 16)
    assert snapshot.index_liters == 42107.0
    assert snapshot.total_consumption_l == 42107.0
    # Not the sum of the daily consumptions (65+35+34+40+32 = 206).
    assert snapshot.total_consumption_l != 206.0

    # Daily counter = most recent day with consumption.
    assert snapshot.daily_date == date(2026, 12, 16)
    assert snapshot.daily_consumption_l == 32.0
    assert snapshot.daily_estimated is False
    assert snapshot.daily_serial == "SN123"


def test_latest_index_can_be_ahead_of_latest_daily_consumption() -> None:
    """Real portal data: the newest day has an index but ``l`` is still null."""
    readings = [
        *WEEK,
        reading("2026-12-17", 42148.0, None),
        reading("2026-12-18", None, None, placeholder=True, serial=None),
        reading("2026-12-19", None, None, placeholder=True, serial=None),
    ]
    snapshot = compute_snapshot(readings)

    assert snapshot.index_date == date(2026, 12, 17)
    assert snapshot.index_liters == 42148.0
    assert snapshot.total_consumption_l == 42148.0
    # Daily consumption stays on the last day that has a ``l`` value.
    assert snapshot.daily_date == date(2026, 12, 16)
    assert snapshot.daily_consumption_l == 32.0
    assert snapshot.daily_estimated is False


def test_total_never_sums_daily_values() -> None:
    readings = [
        reading("2026-12-15", 42075.0, 40.0),
        reading("2026-12-16", 42107.0, 32.0),
    ]
    snapshot = compute_snapshot(readings)
    assert snapshot.total_consumption_l == 42107.0
    assert snapshot.total_consumption_l == snapshot.index_liters


def test_placeholders_are_ignored() -> None:
    readings = [
        *WEEK,
        reading("2026-12-17", None, None, placeholder=True),
        reading("2026-12-18", 99999.0, 500.0, placeholder=True),
    ]
    snapshot = compute_snapshot(readings)

    assert snapshot.index_date == date(2026, 12, 16)
    assert snapshot.index_liters == 42107.0
    assert snapshot.total_consumption_l == 42107.0
    assert snapshot.daily_date == date(2026, 12, 16)
    assert snapshot.daily_consumption_l == 32.0


def test_estimated_and_negative_values() -> None:
    readings = [
        reading("2026-12-14", 42035.0, 34.0),
        reading("2026-12-15", 42075.0, 40.0, estimated=True),
        reading("2026-12-16", 42107.0, -5.0),
    ]
    snapshot = compute_snapshot(readings)

    # Negative consumption is discarded, estimated days are kept and flagged.
    assert snapshot.daily_date == date(2026, 12, 15)
    assert snapshot.daily_consumption_l == 40.0
    assert snapshot.daily_estimated is True
    # The index (hence the total counter) of the last real reading is still used.
    assert snapshot.index_date == date(2026, 12, 16)
    assert snapshot.index_liters == 42107.0
    assert snapshot.total_consumption_l == 42107.0


def test_no_readings() -> None:
    snapshot = compute_snapshot([])
    assert snapshot.index_liters is None
    assert snapshot.index_date is None
    assert snapshot.daily_consumption_l is None
    assert snapshot.daily_date is None
    assert snapshot.total_consumption_l is None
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
