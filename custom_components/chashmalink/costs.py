"""Hourly cost, calculated from an existing consumption statistic.

Home Assistant only prices a real entity by itself. The IEC integration publishes external
statistics, so for those homes this cost statistic is the only way to get money into the
Energy dashboard ("Use an entity tracking the total costs").
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
import logging
from typing import Any, NamedTuple

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    get_metadata,
    statistics_during_period,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CURRENCY, DOMAIN, REWRITE_WINDOW, TZ
from .pricing import Period, price_at

_LOGGER = logging.getLogger(__name__)


class MonthSummary(NamedTuple):
    """The current month so far. Energy only, without fixed charges."""

    start: datetime
    cost: float
    saved: float
    data_until: datetime | None


def cost_statistic_id(entry_id: str) -> str:
    """The id to pick in the Energy dashboard."""
    return f"{DOMAIN}:{entry_id.lower()}_cost"


def local_midnight(day: date) -> datetime:
    """The start of an Israeli day, in UTC."""
    return dt_util.as_utc(datetime.combine(day, time(), tzinfo=TZ))


async def async_source_exists(hass: HomeAssistant, statistic_id: str) -> bool:
    """Whether the chosen consumption statistic is still there."""
    found = await get_instance(hass).async_add_executor_job(
        lambda: get_metadata(hass, statistic_ids={statistic_id})
    )
    return statistic_id in found


async def async_usage(
    hass: HomeAssistant, statistic_id: str, start: datetime
) -> list[tuple[datetime, float]]:
    """Hourly usage in kWh since `start`."""
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        start,
        None,
        {statistic_id},
        "hour",
        {"energy": UnitOfEnergy.KILO_WATT_HOUR},
        {"change"},
    )
    rows: list[tuple[datetime, float]] = []
    for row in result.get(statistic_id, []):
        change = row.get("change")
        if change is None:
            continue
        if change < 0:
            _LOGGER.debug("Ignoring negative usage in %s", statistic_id)
        rows.append((dt_util.utc_from_timestamp(row["start"]), max(0.0, change)))
    return rows


async def _cost_rows(
    hass: HomeAssistant, statistic_id: str, start: datetime, end: datetime | None
) -> list[StatisticData]:
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        start,
        end,
        {statistic_id},
        "hour",
        None,
        {"state", "sum"},
    )
    return [
        StatisticData(
            start=dt_util.utc_from_timestamp(row["start"]),
            state=row.get("state") or 0.0,
            sum=row.get("sum") or 0.0,
        )
        for row in result.get(statistic_id, [])
    ]


def _key(row: StatisticData) -> tuple[datetime, float]:
    return row["start"], round(row["sum"] or 0.0, 6)


def price_rows(
    usage: Iterable[tuple[datetime, float]],
    periods: list[Period],
    tariff: list[dict[str, Any]],
    total: float,
) -> list[StatisticData]:
    """Price each hour, continuing from `total`. Hours before the plan started are left out."""
    rows: list[StatisticData] = []
    for start, kwh in usage:
        if (price := price_at(start, periods, tariff)) is None:
            continue
        cost = kwh * price.value
        total += cost
        rows.append(StatisticData(start=start, state=cost, sum=total))
    return rows


async def async_update_costs(
    hass: HomeAssistant,
    *,
    entry_id: str,
    name: str,
    source: str,
    periods: list[Period],
    tariff: list[dict[str, Any]],
    rebuild: bool,
) -> bool:
    """Write the cost statistic.

    Normally the last two weeks are rewritten, because late readings arrive after the fact.
    `rebuild` (a new plan, start date or source) prices everything again.
    Returns False when there was no usage to price.
    """
    statistic_id = cost_statistic_id(entry_id)
    recorder = get_instance(hass)
    await recorder.async_block_till_done()
    first = local_midnight(date.fromisoformat(min(p["since"] for p in periods)))

    last = await recorder.async_add_executor_job(get_last_statistics, hass, 1, statistic_id, False, {"sum"})
    last_rows = last.get(statistic_id)

    kept: list[StatisticData] = []
    total = 0.0
    if last_rows and not rebuild:
        start = max(first, dt_util.utc_from_timestamp(last_rows[0]["start"]) - REWRITE_WINDOW)
        usage = await async_usage(hass, source, start)
        before = await _cost_rows(hass, statistic_id, start - REWRITE_WINDOW, start)
        if not before and start > first:
            before = await _cost_rows(hass, statistic_id, first, start)
        if before:
            total = before[-1]["sum"]
    else:
        usage = await async_usage(hass, source, first)
        if last_rows and usage and usage[0][0] > first:
            # A new source may start later than the old one: keep what it can't replace.
            kept = await _cost_rows(hass, statistic_id, first, usage[0][0])
            if kept:
                total = kept[-1]["sum"]

    rows = price_rows(usage, periods, tariff, total)
    if not rows:
        return False
    if last_rows and not rebuild:
        # Checked every hour, but IEC data arrives about once a day: don't wear out the SD card.
        written = await _cost_rows(hass, statistic_id, start, None)
        if [_key(row) for row in written] == [_key(row) for row in rows]:
            return True
    if last_rows and rebuild:
        recorder.async_clear_statistics([statistic_id])
    async_add_external_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"{name} cost",
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=None,
            unit_of_measurement=CURRENCY,
        ),
        kept + rows,
    )
    return True


async def async_month_summary(
    hass: HomeAssistant, source: str, periods: list[Period], tariff: list[dict[str, Any]]
) -> MonthSummary:
    """Cost this month, and what it would have been at the standard price."""
    start = local_midnight(dt_util.now(TZ).date().replace(day=1))
    cost = saved = 0.0
    until: datetime | None = None
    for hour, kwh in await async_usage(hass, source, start):
        if (price := price_at(hour, periods, tariff)) is None:
            continue
        cost += kwh * price.value
        saved += kwh * (price.base - price.value)
        until = hour + timedelta(hours=1)
    return MonthSummary(start, round(cost, 2), round(saved, 2), until)
