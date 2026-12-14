"""Sensors for each EM16 channel, plus the Wi-Fi signal."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import channel_label
from .coordinator import EM16DataUpdateCoordinator
from .entity import EM16Entity


@dataclass(frozen=True, kw_only=True)
class EM16SensorDescription(SensorEntityDescription):
    """A per-channel sensor and the attribute it reads."""

    value_attr: str


CHANNEL_SENSORS: tuple[EM16SensorDescription, ...] = (
    EM16SensorDescription(
        key="power",
        translation_key="power",
        value_attr="power_w",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=2,
    ),
    EM16SensorDescription(
        key="voltage",
        translation_key="voltage",
        value_attr="voltage_v",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
    EM16SensorDescription(
        key="current",
        translation_key="current",
        value_attr="current_a",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=3,
    ),
    EM16SensorDescription(
        key="power_factor",
        translation_key="power_factor",
        value_attr="power_factor",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=4,
    ),
    EM16SensorDescription(
        key="this_month_energy",
        translation_key="this_month_energy",
        value_attr="energy_kwh",
        device_class=SensorDeviceClass.ENERGY,
        # The device stores this month's watt-hours and resets the counter
        # when the month changes. total_increasing tells Home Assistant that
        # a decrease is a meter reset, so the Energy dashboard keeps summing
        # across that rollover instead of subtracting it.
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create one set of sensors per channel the device reported."""
    coordinator: EM16DataUpdateCoordinator = entry.runtime_data
    entities: list[SensorEntity] = []
    for channel, reading in sorted(coordinator.data.channels.items()):
        # Unused inputs still get entities so they can be enabled later.
        enabled = not reading.unused
        entities.extend(
            EM16ChannelSensor(coordinator, channel, description, enabled)
            for description in CHANNEL_SENSORS
        )
    entities.append(EM16WifiSensor(coordinator))
    async_add_entities(entities)


class EM16ChannelSensor(EM16Entity, SensorEntity):
    """One measurement on one channel."""

    entity_description: EM16SensorDescription

    def __init__(
        self,
        coordinator: EM16DataUpdateCoordinator,
        channel: int,
        description: EM16SensorDescription,
        enabled_by_default: bool,
    ) -> None:
        """Set a stable unique id. The name comes from the translation."""
        super().__init__(coordinator)
        self.entity_description = description
        self._channel = channel
        self._attr_unique_id = f"{coordinator.device_uuid}_{channel}_{description.key}"
        self._attr_translation_placeholders = {"channel_name": channel_label(channel)}
        self._attr_entity_registry_enabled_default = enabled_by_default

    @property
    def available(self) -> bool:
        """Stay unavailable, rather than zero, when this channel is missing."""
        return (
            super().available
            and self.coordinator.data is not None
            and self._channel in self.coordinator.data.channels
        )

    @property
    def native_value(self) -> StateType:
        """Return the scaled reading for this channel."""
        if self.coordinator.data is None:
            return None
        reading = self.coordinator.data.channels.get(self._channel)
        if reading is None:
            return None
        return getattr(reading, self.entity_description.value_attr)


class EM16WifiSensor(EM16Entity, SensorEntity):
    """Wi-Fi signal percentage from Appliance.System.Runtime.

    The value is a percentage, not dBm, so it does not use the signal-strength
    device class (that class is decibels).
    """

    _attr_translation_key = "wifi_signal"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:wifi"
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: EM16DataUpdateCoordinator) -> None:
        """Set a stable unique id on the device."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.device_uuid}_wifi_signal"

    @property
    def available(self) -> bool:
        """The signal is optional; electricity can succeed without it."""
        return (
            super().available
            and self.coordinator.data is not None
            and self.coordinator.data.signal is not None
        )

    @property
    def native_value(self) -> StateType:
        """Return the Wi-Fi signal percentage."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.signal
