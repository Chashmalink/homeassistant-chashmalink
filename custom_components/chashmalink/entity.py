"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BASE_URL, DOMAIN
from .coordinator import ChashmalinkCoordinator


class ChashmalinkEntity(CoordinatorEntity[ChashmalinkCoordinator]):
    """One device per home."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ChashmalinkCoordinator, platform: str, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        # English ids in every language, so automations and guides can be shared.
        self.entity_id = f"{platform}.{DOMAIN}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Chashmalink",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"{BASE_URL}/?utm_source=home_assistant&utm_medium=integration",
        )
