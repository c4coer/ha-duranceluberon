"""Data update coordinator for the Syndicat Durance Luberon integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    DuranceluberonApi,
    DuranceluberonApiError,
    DuranceluberonAuthError,
    DuranceluberonConnectionError,
)
from .const import (
    CONF_CONTRACT_ID,
    CONF_SCAN_INTERVAL_HOURS,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
)
from .counter import CounterSnapshot, compute_snapshot
from .history import ReadingHistory
from .models import DailyReading

_LOGGER = logging.getLogger(__name__)

# The portal may cap the length of a single teleindex2 request: fetch by chunks.
CHUNK_DAYS = 60
MIN_CHUNK_DAYS = 7


@dataclass(slots=True)
class DuranceluberonData:
    """Data exposed to the sensor entities."""

    snapshot: CounterSnapshot
    readings_count: int


class DuranceluberonCoordinator(DataUpdateCoordinator[DuranceluberonData]):
    """Fetch the daily remote readings and maintain the counters."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: DuranceluberonApi,
    ) -> None:
        self.entry = entry
        self.api = api
        self.contract_id = entry.data[CONF_CONTRACT_ID]
        self._history = ReadingHistory()
        options = {**entry.data, **entry.options}
        hours = float(options.get(CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS))
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.contract_id}",
            update_interval=timedelta(hours=hours),
        )

    async def _async_fetch_readings(self, start: date, end: date) -> list[DailyReading]:
        """Fetch readings between ``start`` and ``end`` in small chunks."""
        readings: list[DailyReading] = []
        cursor = start
        chunk = CHUNK_DAYS
        while cursor <= end:
            chunk_end = min(cursor + timedelta(days=chunk - 1), end)
            try:
                readings.extend(
                    await self.api.async_get_daily_readings(self.contract_id, cursor, chunk_end)
                )
            except DuranceluberonApiError as err:
                # The portal may reject long ranges: retry with shorter chunks once.
                if chunk > MIN_CHUNK_DAYS and err.status in (400, 414, 422):
                    chunk = max(MIN_CHUNK_DAYS, chunk // 2)
                    continue
                raise
            cursor = chunk_end + timedelta(days=1)
        return readings

    async def _async_update_data(self) -> DuranceluberonData:
        today = dt_util.now().date()
        start = self._history.start_for(today)

        try:
            readings = await self._async_fetch_readings(start, today)
        except DuranceluberonAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (DuranceluberonConnectionError, DuranceluberonApiError) as err:
            raise UpdateFailed(str(err)) from err

        self._history.merge(start, today, readings)
        all_readings = self._history.readings()
        snapshot = compute_snapshot(all_readings, today=today)
        return DuranceluberonData(snapshot=snapshot, readings_count=len(all_readings))


# Shared typed alias used by the integration setup and sensor platform.
DuranceluberonConfigEntry = ConfigEntry[DuranceluberonCoordinator]
