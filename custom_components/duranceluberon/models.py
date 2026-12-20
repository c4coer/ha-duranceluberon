"""Data models for the Syndicat Durance Luberon (télérélevé) integration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(slots=True)
class Contract:
    """A water contract linked to the subscriber account."""

    id: str
    number: str
    label: str
    address: str | None = None


@dataclass(slots=True)
class DailyReading:
    """One remote meter reading as returned by the portal.

    The portal works in litres: ``ni`` is the meter index and ``l`` the
    consumption of the day, both expressed in litres.
    """

    day: date
    index_liters: float | None
    consumption_liters: float | None
    placeholder: bool = False
    estimated: bool = False
    serial: str | None = None
    previous_day: date | None = None
    next_day: date | None = None
