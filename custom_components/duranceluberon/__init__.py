"""The Syndicat Durance Luberon (télérélevé) integration."""

from __future__ import annotations

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import DuranceluberonApi
from .const import CONF_BASE_URL, CONF_EMAIL, CONF_PASSWORD, DEFAULT_BASE_URL
from .coordinator import DuranceluberonCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]

# Typed alias for config entries of this integration (Home Assistant >= 2024.6).
DuranceluberonConfigEntry = ConfigEntry[DuranceluberonCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: DuranceluberonConfigEntry) -> bool:
    """Set up Syndicat Durance Luberon from a config entry."""
    # Dedicated session with an empty cookie jar: the portal cookies are managed
    # explicitly by DuranceluberonApi (Authorization, App-Id, Sso-Id...).
    session = async_create_clientsession(hass, cookie_jar=aiohttp.DummyCookieJar())
    api = DuranceluberonApi(
        session,
        entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
        entry.data[CONF_EMAIL],
        entry.data[CONF_PASSWORD],
    )
    coordinator = DuranceluberonCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: DuranceluberonConfigEntry
) -> None:
    """Reload the entry when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: DuranceluberonConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.api.async_close()
    return unloaded
