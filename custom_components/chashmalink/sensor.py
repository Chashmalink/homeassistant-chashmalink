"""Price, cost and comparison sensors."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import CURRENCY, FULL_REPORT_URL, FULL_YEAR_HOURS, TZ
from .coordinator import ChashmalinkConfigEntry, ChashmalinkCoordinator, Snapshot
from .costs import cost_statistic_id
from .entity import ChashmalinkEntity
from .pricing import is_time_based, next_change, price_at

PARALLEL_UPDATES = 0

type Value = StateType | datetime


@dataclass(frozen=True, kw_only=True)
class ChashmalinkSensorDescription(SensorEntityDescription):
    """A sensor, and how to read it from the snapshot."""

    value: Callable[[ChashmalinkCoordinator, Snapshot], Value]
    attributes: Callable[[ChashmalinkCoordinator, Snapshot], Mapping[str, Any] | None] = lambda _c, _s: None
    last_reset: Callable[[Snapshot], datetime | None] = lambda _s: None


def _price_attributes(c: ChashmalinkCoordinator, s: Snapshot) -> dict[str, Any] | None:
    if s.price is None:
        return None
    hour = s.now.replace(minute=0, second=0, microsecond=0)
    upcoming = []
    for step in range(48):
        start = hour + timedelta(hours=step)
        if price := price_at(start, c.periods, c.tariff):
            upcoming.append({"start": start.astimezone(TZ).isoformat(), "price": round(price.value, 4)})
    return {
        "standard_price": s.price.base,
        "discount_pct": s.price.discount_pct,
        "plan": s.period["slug"] if s.period else None,
        "prices": upcoming,
    }


def _next(to_discount: bool) -> Callable[[ChashmalinkCoordinator, Snapshot], Value]:
    return lambda _c, s: next_change(s.now, s.period["table"], to_discount=to_discount) if s.period else None


def _best_attributes(_c: ChashmalinkCoordinator, s: Snapshot) -> dict[str, Any] | None:
    if not (rank := s.rank):
        return None
    full_year = rank["covered_hours"] >= FULL_YEAR_HOURS
    return {
        "worth_switching": rank["worth_switching"],
        "switch_url": rank["switch_url"],
        "monthly_saving_vs_standard": rank["best"]["monthly_saving_vs_iec_ils"],
        "days_measured": rank["covered_hours"] // 24,
        # Less than a year reflects the season it was measured in.
        "full_report_url": None if full_year else FULL_REPORT_URL,
        "checked_at": rank["checked_at"],
        "how_ranked": rank["ranking_method_en"],
        "disclosure": rank["disclosure_en"],
    }


def _gap_attributes(_c: ChashmalinkCoordinator, s: Snapshot) -> dict[str, Any] | None:
    if not (rank := s.rank):
        return None
    attributes: dict[str, Any] = {"days_measured": rank["covered_hours"] // 24}
    if rank["covered_hours"] >= FULL_YEAR_HOURS:
        attributes["yearly"] = rank["monthly_gap_ils"] * 12
    return attributes


def _city_attributes(c: ChashmalinkCoordinator, s: Snapshot) -> dict[str, Any]:
    attributes: dict[str, Any] = {"city": c.city}
    typical = s.cities.get("cities", {}).get(c.city)
    # The published figure is a yearly level: a few winter weeks can't be compared with it.
    if typical and s.usage_monthly_kwh and s.usage_hours >= FULL_YEAR_HOURS:
        attributes["your_monthly_average"] = round(s.usage_monthly_kwh)
        attributes["difference_pct"] = round((s.usage_monthly_kwh / typical - 1) * 100)
    return attributes


PRICE = ChashmalinkSensorDescription(
    key="price",
    native_unit_of_measurement=f"{CURRENCY}/kWh",
    state_class=SensorStateClass.MEASUREMENT,
    suggested_display_precision=4,
    value=lambda _c, s: round(s.price.value, 4) if s.price else None,
    attributes=_price_attributes,
)

WINDOWS = (
    ChashmalinkSensorDescription(
        key="next_discount_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=_next(to_discount=True),
    ),
    ChashmalinkSensorDescription(
        key="discount_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=_next(to_discount=False),
    ),
)

COSTS = (
    ChashmalinkSensorDescription(
        key="cost_this_month",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=0,
        value=lambda _c, s: s.month.cost if s.month else None,
        attributes=lambda c, s: {
            "data_until": s.month.data_until.astimezone(TZ).isoformat()
            if s.month and s.month.data_until
            else None,
            "energy_dashboard_statistic": cost_statistic_id(c.config_entry.entry_id),
        },
        last_reset=lambda s: s.month.start if s.month else None,
    ),
    ChashmalinkSensorDescription(
        key="saved_this_month",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=0,
        value=lambda _c, s: s.month.saved if s.month else None,
        last_reset=lambda s: s.month.start if s.month else None,
    ),
)

COMPARISON = (
    ChashmalinkSensorDescription(
        key="best_plan",
        value=lambda _c, s: f"{s.rank['best']['company']} {s.rank['best']['name']}" if s.rank else None,
        attributes=_best_attributes,
    ),
    ChashmalinkSensorDescription(
        key="best_plan_gap",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=0,
        value=lambda _c, s: s.rank["monthly_gap_ils"] if s.rank else None,
        attributes=_gap_attributes,
    ),
)

CITY = (
    ChashmalinkSensorDescription(
        key="city_typical",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value=lambda c, s: s.cities.get("cities", {}).get(c.city),
        attributes=_city_attributes,
    ),
    ChashmalinkSensorDescription(
        key="national_typical",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        value=lambda _c, s: s.cities.get("national"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ChashmalinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add only the sensors this setup can fill."""
    coordinator = entry.runtime_data
    descriptions = [PRICE]
    if any(is_time_based(period["table"]) for period in coordinator.periods):
        descriptions += WINDOWS
    if coordinator.source:
        descriptions += COSTS
    if coordinator.compare:
        descriptions += COMPARISON
    if coordinator.city:
        descriptions += CITY
    async_add_entities(ChashmalinkSensor(coordinator, d) for d in descriptions)


class ChashmalinkSensor(ChashmalinkEntity, SensorEntity):
    """A sensor described above."""

    entity_description: ChashmalinkSensorDescription
    _unrecorded_attributes = frozenset(
        {"prices", "how_ranked", "disclosure", "switch_url", "full_report_url"}
    )

    def __init__(
        self, coordinator: ChashmalinkCoordinator, description: ChashmalinkSensorDescription
    ) -> None:
        super().__init__(coordinator, "sensor", description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Value:
        """The state."""
        return self.entity_description.value(self.coordinator, self.coordinator.data)

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """The details."""
        return self.entity_description.attributes(self.coordinator, self.coordinator.data)

    @property
    def last_reset(self) -> datetime | None:
        """The start of the month, for the monthly totals."""
        return self.entity_description.last_reset(self.coordinator.data)
