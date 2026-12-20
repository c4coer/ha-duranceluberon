"""Data update coordinator for the Syndicat Durance Luberon integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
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
    CONF_HISTORY_DAYS,
    CONF_SCAN_INTERVAL_HOURS,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DOMAIN,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .counter import (
    FINALIZE_AFTER_DAYS,
    CounterSnapshot,
    CounterState,
    compute_snapshot,
)
from .models import DailyReading

_LOGGER = logging.getLogger(__name__)

# The portal may cap the length of a single teleindex2 request: fetch by chunks.
CHUNK_DAYS = 60
MIN_CHUNK_DAYS = 7


@dataclass(slots=True)
class DuranceluberonData:
    """Data exposed to the sensor entities."""

    snapshot: CounterSnapshot
    readings_in_window: int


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
        options = {**entry.data, **entry.options}
        self.history_days = int(options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS))
        hours = float(options.get(CONF_SCAN_INTERVAL_HOURS, DEFAULT_SCAN_INTERVAL_HOURS))
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.contract_id}",
            update_interval=timedelta(hours=hours),
        )
        self._store: Store[dict[str, object]] = Store(
            hass, STORAGE_VERSION, f"{STORAGE_KEY}.{entry.entry_id}"
        )
        self._state: CounterState | None = None
        self._state_loaded_from_store = False

    async def _async_load_state(self) -> CounterState:
        if self._state is not None:
            return self._state
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            try:
                raw_until = stored.get("base_until")
                self._state = CounterState(
                    base_total_l=float(stored.get("base_total_l", 0.0) or 0.0),
                    base_until=date.fromisoformat(raw_until) if raw_until else None,
                )
                self._state_loaded_from_store = True
            except (TypeError, ValueError):
                _LOGGER.warning("Stored counter state is invalid, starting from scratch")
                self._state = CounterState()
        else:
            self._state = CounterState()
        return self._state

    async def _async_save_state(self, state: CounterState) -> None:
        await self._store.async_save(
            {
                "base_total_l": state.base_total_l,
                "base_until": state.base_until.isoformat() if state.base_until else None,
            }
        )
        self._state_loaded_from_store = True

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
        state = await self._async_load_state()

        if state.base_until is not None:
            # Re-fetch a few days before the base to be safe, then everything since.
            start = state.base_until - timedelta(days=FINALIZE_AFTER_DAYS)
        else:
            start = today - timedelta(days=self.history_days - 1)
        start = min(start, today)

        try:
            readings = await self._async_fetch_readings(start, today)
        except DuranceluberonAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (DuranceluberonConnectionError, DuranceluberonApiError) as err:
            raise UpdateFailed(str(err)) from err

        snapshot = compute_snapshot(readings, today, state)
        if snapshot.state_changed or not self._state_loaded_from_store:
            await self._async_save_state(snapshot.state)
        self._state = snapshot.state

        return DuranceluberonData(snapshot=snapshot, readings_in_window=len(readings))
