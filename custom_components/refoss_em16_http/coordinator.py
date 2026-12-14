"""Polling coordinator for one EM16."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import (
    CONNECTION_NETWORK_MAC,
    DeviceInfo,
    format_mac,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

try:
    from homeassistant.helpers.update_coordinator import UpdateFailedUnreachable
except ImportError:  # Home Assistant before 2026.12 logs every miss at error.
    UpdateFailedUnreachable = UpdateFailed  # type: ignore[misc,assignment]

from .client import EM16Client
from .const import (
    CONF_FIRMWARE,
    CONF_HW_VERSION,
    CONF_MAC,
    CONF_MODEL,
    CONF_UUID,
    DOMAIN,
    MANUFACTURER,
    MODEL,
    scan_interval_seconds,
)
from .errors import EM16ConnectionError, EM16ResponseError
from .protocol import ChannelReading

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class EM16Data:
    """One successful poll."""

    channels: dict[int, ChannelReading]
    signal: int | None


def device_info_from_entry(entry: ConfigEntry) -> DeviceInfo:
    """Build the single device-registry entry for this EM16."""
    uuid = entry.unique_id or entry.data[CONF_UUID]
    info = DeviceInfo(
        identifiers={(DOMAIN, uuid)},
        manufacturer=MANUFACTURER,
        model=str(entry.data.get(CONF_MODEL) or MODEL),
        name=entry.title,
    )
    firmware = entry.data.get(CONF_FIRMWARE)
    hardware = entry.data.get(CONF_HW_VERSION)
    if firmware:
        info["sw_version"] = str(firmware)
    if hardware:
        info["hw_version"] = str(hardware)
    mac = entry.data.get(CONF_MAC)
    if mac:
        try:
            info["connections"] = {(CONNECTION_NETWORK_MAC, format_mac(str(mac)))}
        except ValueError:
            _LOGGER.debug("Ignoring unusable MAC address from %s", entry.title)
    return info


class EM16DataUpdateCoordinator(DataUpdateCoordinator[EM16Data]):
    """Poll ElectricityX, and the Wi-Fi signal, on the shared aiohttp session."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: EM16Client,
    ) -> None:
        """Create a coordinator for an already validated config entry."""
        self.client = client
        self.device_uuid = entry.unique_id or str(entry.data[CONF_UUID])
        self.device_info = device_info_from_entry(entry)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {client.host}",
            update_interval=timedelta(seconds=scan_interval_seconds(entry.options)),
        )

    async def _async_update_data(self) -> EM16Data:
        """Fetch channel readings. A dropped connection is retried inside the client.

        A failed electricity read raises, so entities go unavailable. Reporting
        zero in that case would look like a monthly energy reset.
        """
        try:
            channels = await self.client.async_get_electricity()
        except EM16ConnectionError as err:
            raise UpdateFailedUnreachable(
                f"EM16 at {self.client.host} did not respond"
            ) from err
        except EM16ResponseError as err:
            raise UpdateFailed(f"Unexpected response from EM16: {err}") from err

        signal: int | None
        try:
            signal = await self.client.async_get_signal()
        except (EM16ConnectionError, EM16ResponseError) as err:
            _LOGGER.debug("Wi-Fi signal read from %s failed: %s", self.client.host, err)
            signal = self.data.signal if self.data is not None else None

        _LOGGER.debug(
            "Polled EM16 %s: %s channels, Wi-Fi signal %s",
            self.client.host,
            len(channels),
            signal,
        )
        return EM16Data(channels=channels, signal=signal)
