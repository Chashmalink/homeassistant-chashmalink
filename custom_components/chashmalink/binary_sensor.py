"""Is the discount on right now?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ChashmalinkConfigEntry
from .entity import ChashmalinkEntity
from .pricing import is_time_based

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChashmalinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Only a plan with discount hours has something to say here."""
    if any(is_time_based(period["table"]) for period in entry.runtime_data.periods):
        async_add_entities([DiscountActive(entry.runtime_data, "binary_sensor", "discount_active")])


class DiscountActive(ChashmalinkEntity, BinarySensorEntity):
    """On during the plan's discount hours."""

    @property
    def is_on(self) -> bool | None:
        """Whether this hour is discounted."""
        price = self.coordinator.data.price
        return None if price is None else price.discount_pct > 0
