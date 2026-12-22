"""Chashmalink: what electricity really costs on your plan."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import ChashmalinkConfigEntry, ChashmalinkCoordinator, store_for

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ChashmalinkConfigEntry) -> bool:
    """Set up one home."""
    coordinator = ChashmalinkCoordinator(hass, entry)
    await coordinator.async_setup()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ChashmalinkConfigEntry) -> bool:
    """Unload one home."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ChashmalinkConfigEntry) -> None:
    """Forget the saved state. The cost history stays, like any other statistic."""
    await store_for(hass, entry.entry_id).async_remove()


async def _async_reload(hass: HomeAssistant, entry: ChashmalinkConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
