"""Keeps the plan data, the costs and the comparison up to date."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
import json
import logging
import random
from typing import Any

from awesomeversion import AwesomeVersion
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import ChashmalinkApi, ChashmalinkApiError
from .const import (
    CATALOGUE_INTERVAL,
    CATALOGUE_STALE_AFTER,
    CITIES_INTERVAL,
    CONF_CITY,
    CONF_COMPARE,
    CONF_PERIODS,
    CONF_SOURCE,
    CURRENCY,
    DOMAIN,
    HOURS_PER_MONTH,
    IEC_PLAN_SLUG,
    MIN_RANK_HOURS,
    RANK_INTERVAL,
    RANK_RETRY,
    TZ,
    VERSION,
)
from .costs import MonthSummary, async_month_summary, async_source_exists, async_update_costs, async_usage
from .pricing import Period, Price, period_on, price_at, week_totals, with_discount

_LOGGER = logging.getLogger(__name__)

type ChashmalinkConfigEntry = ConfigEntry[ChashmalinkCoordinator]


@dataclass(slots=True)
class Snapshot:
    """What the entities show."""

    now: datetime
    period: Period | None
    price: Price | None
    month: MonthSummary | None = None
    rank: dict[str, Any] | None = None
    usage_hours: int = 0
    usage_monthly_kwh: float | None = None
    cities: dict[str, Any] = field(default_factory=dict)


def store_for(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """The saved state of one entry."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}")


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:12]


class ChashmalinkCoordinator(DataUpdateCoordinator[Snapshot]):
    """Prices change on the hour; everything else is refreshed at a random minute."""

    config_entry: ChashmalinkConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ChashmalinkConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.api = ChashmalinkApi(async_get_clientsession(hass))
        self.periods: list[Period] = entry.data[CONF_PERIODS]
        self.source: str | None = entry.data.get(CONF_SOURCE)
        self.city: str | None = entry.data.get(CONF_CITY)
        self.compare: bool = bool(self.source and entry.data.get(CONF_COMPARE))
        self._store = store_for(hass, entry.entry_id)
        self._saved: dict[str, Any] = {}
        self._month: MonthSummary | None = None
        self._usage_hours = 0
        self._usage_kwh = 0.0
        self._usage_week: list[list[float]] = []
        self._usage_read: datetime | None = None
        self._rank_tried: datetime | None = None
        self._refreshing = asyncio.Lock()

    @property
    def tariff(self) -> list[dict[str, Any]]:
        """The standard price by date."""
        return self._saved["catalogue"]["tariff"]

    async def async_setup(self) -> None:
        """Load what was saved, and fetch only what is missing."""
        self._saved = await self._store.async_load() or {}
        if not self.compare and self._saved.pop("rank", None):
            await self._store.async_save(self._saved)
        await self._refresh_catalogue()
        if "catalogue" not in self._saved:
            raise ConfigEntryNotReady("The plan catalogue could not be downloaded")
        self._check_currency()
        self.async_set_updated_data(self._snapshot())

        entry = self.config_entry
        entry.async_on_unload(async_track_time_change(self.hass, self._on_the_hour, minute=0, second=0))
        # A random minute, so installs don't all call the server together.
        entry.async_on_unload(
            async_track_time_change(
                self.hass,
                self.async_refresh_slow,
                minute=random.randint(5, 55),  # noqa: S311
                second=random.randint(0, 59),  # noqa: S311
            )
        )
        entry.async_create_background_task(self.hass, self.async_refresh_slow(), f"{DOMAIN} first refresh")

    @callback
    def _on_the_hour(self, _now: datetime) -> None:
        self.async_set_updated_data(self._snapshot())

    def _snapshot(self) -> Snapshot:
        now = dt_util.utcnow()
        return Snapshot(
            now=now,
            period=period_on(now.astimezone(TZ).date(), self.periods),
            price=price_at(now, self.periods, self.tariff),
            month=self._month,
            rank=self._saved.get("rank"),
            usage_hours=self._usage_hours,
            usage_monthly_kwh=(
                self._usage_kwh / (self._usage_hours / HOURS_PER_MONTH) if self._usage_hours else None
            ),
            cities=self._saved.get("cities", {}),
        )

    async def async_refresh_slow(self, _now: datetime | None = None) -> None:
        """Everything that isn't the current price."""
        async with self._refreshing:
            await self._refresh_catalogue()
            await self._refresh_cities()
            if self.source:
                await self._refresh_costs()
            self.async_set_updated_data(self._snapshot())
            await self._store.async_save(self._saved)

    def _due(self, key: str, interval: timedelta) -> bool:
        saved = self._saved.get(key)
        return saved is None or dt_util.utcnow() - datetime.fromisoformat(saved) >= interval

    async def _refresh_catalogue(self) -> None:
        if "catalogue" not in self._saved or self._due("catalogue_at", CATALOGUE_INTERVAL):
            try:
                self._saved["catalogue"] = await self.api.catalogue()
                self._saved["catalogue_at"] = dt_util.utcnow().isoformat()
            except ChashmalinkApiError as err:
                _LOGGER.debug("Keeping the saved catalogue: %s", err)
        if "catalogue" not in self._saved:
            return
        self._issue("catalogue_stale", self._due("catalogue_at", CATALOGUE_STALE_AFTER))
        minimum = self._saved["catalogue"].get("min_integration_version")
        self._issue(
            "update_required",
            bool(minimum and AwesomeVersion(VERSION) < AwesomeVersion(minimum)),
        )
        self._check_terms()

    async def _refresh_cities(self) -> None:
        if not self.city or not self._due("cities_at", CITIES_INTERVAL):
            return
        try:
            self._saved["cities"] = await self.api.cities()
            self._saved["cities_at"] = dt_util.utcnow().isoformat()
        except ChashmalinkApiError as err:
            _LOGGER.debug("Keeping the saved city figures: %s", err)

    async def _refresh_costs(self) -> None:
        assert self.source
        exists = await async_source_exists(self.hass, self.source)
        self._issue("source_missing", not exists, {"source": self.source})
        if not exists:
            return
        signature = _hash([self.source, self.periods])
        priced = await async_update_costs(
            self.hass,
            entry_id=self.config_entry.entry_id,
            name=self.config_entry.title,
            source=self.source,
            periods=self.periods,
            tariff=self.tariff,
            rebuild=self._saved.get("costs") != signature,
        )
        if priced:
            self._saved["costs"] = signature
        self._month = await async_month_summary(self.hass, self.source, self.periods, self.tariff)

        now = dt_util.utcnow()
        if self._usage_read is None or now - self._usage_read >= timedelta(days=1):
            usage = await async_usage(self.hass, self.source, now - timedelta(days=365))
            self._usage_week, self._usage_hours = week_totals(usage)
            self._usage_kwh = sum(kwh for _, kwh in usage)
            self._usage_read = now
        if self.compare:
            await self._refresh_rank(now)

    async def _refresh_rank(self, now: datetime) -> None:
        period = period_on(now.astimezone(TZ).date(), self.periods)
        slug = period["slug"] if period else IEC_PLAN_SLUG
        pct = period["discount_pct"] if period else None
        key = _hash([self.source, slug, pct])
        if self._saved.get("rank_key") == key and not self._due("rank_at", RANK_INTERVAL):
            return
        if self._usage_hours < MIN_RANK_HOURS:
            return
        if self._rank_tried and now - self._rank_tried < RANK_RETRY:
            return
        self._rank_tried = now
        payload: dict[str, Any] = {
            "week_kwh": self._usage_week,
            "covered_hours": self._usage_hours,
            "current_plan_slug": slug,
        }
        if pct is not None:
            payload["current_discount_pct"] = pct
        try:
            result = await self.api.rank(payload)
        except ChashmalinkApiError as err:
            _LOGGER.debug("Keeping the last comparison: %s", err)
            if self._saved.get("rank_key") != key:
                self._saved.pop("rank", None)  # it answered for another plan
            return
        self._saved["rank"] = {
            **result,
            "checked_at": now.isoformat(),
            "covered_hours": self._usage_hours,
        }
        self._saved["rank_at"] = now.isoformat()
        self._saved["rank_key"] = key

    def _check_currency(self) -> None:
        self._issue("currency", self.hass.config.currency != CURRENCY)

    def _check_terms(self) -> None:
        """Tell the user when the listed terms no longer match the ones they signed up on."""
        period = period_on(dt_util.now(TZ).date(), self.periods)
        if period is None:
            return
        listed = next((p for p in self._saved["catalogue"]["plans"] if p["slug"] == period["slug"]), None)
        table = listed and listed.get("discount_pct_by_hour")
        changed = bool(table) and with_discount(table, period["discount_pct"]) != with_discount(
            period["table"], None
        )
        # The new terms are part of the id, so "ignore" lasts until they change again.
        self._issue("terms_changed", changed, suffix=_hash(table) if changed else None)

    def _issue(
        self,
        key: str,
        active: bool,
        placeholders: dict[str, str] | None = None,
        suffix: str | None = None,
    ) -> None:
        prefix = f"{key}_{self.config_entry.entry_id}"
        issue_id = f"{prefix}_{suffix}" if suffix else prefix
        for domain, existing in list(ir.async_get(self.hass).issues):
            if domain == DOMAIN and existing.startswith(prefix) and (not active or existing != issue_id):
                ir.async_delete_issue(self.hass, DOMAIN, existing)
        if active:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=key,
                translation_placeholders={"name": self.config_entry.title, **(placeholders or {})},
            )
