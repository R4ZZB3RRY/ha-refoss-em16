"""Base entity for the EM16."""

from __future__ import annotations

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import EM16DataUpdateCoordinator


class EM16Entity(CoordinatorEntity[EM16DataUpdateCoordinator]):
    """Entity attached to the single EM16 device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: EM16DataUpdateCoordinator) -> None:
        """Attach the shared device registry entry."""
        super().__init__(coordinator)
        self._attr_device_info = coordinator.device_info
