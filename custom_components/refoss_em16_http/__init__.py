"""Refoss EM16 energy monitor, read over its local HTTP API."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import EM16Client
from .const import CONF_HOST
from .coordinator import EM16DataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Connect to the EM16 and start polling."""
    client = EM16Client(async_get_clientsession(hass), entry.data[CONF_HOST])
    coordinator = EM16DataUpdateCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _LOGGER.info(
        "Connected to Refoss EM16 %s at %s (%s channels)",
        coordinator.device_uuid,
        client.host,
        len(coordinator.data.channels),
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop polling and remove entities."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
