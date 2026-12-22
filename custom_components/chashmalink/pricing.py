"""What an hour of electricity costs. Pure functions, no Home Assistant.

The server turns every plan into a 7x24 table of discount percentages, so nothing here knows
what a "night plan" is: it only looks up the hour.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple, TypedDict

from .const import TZ

Table = list[list[float]]
_HOUR = timedelta(hours=1)


class Period(TypedDict):
    """The plan from a date on, with the discount table copied when it was chosen.

    Copied on purpose: suppliers change terms for new customers while existing ones keep
    theirs, so a catalogue change must not silently change what this home pays.
    """

    since: str  # YYYY-MM-DD, Israel
    slug: str
    discount_pct: float | None  # the user's own figure, when it differs from the listed one
    table: Table


class Price(NamedTuple):
    """The price in one hour."""

    base: float
    discount_pct: float

    @property
    def value(self) -> float:
        """ILS per kWh after the discount."""
        return self.base * (1 - self.discount_pct / 100)


def with_discount(table: Table, pct: float | None) -> Table:
    """The same discount hours at the user's own percentage."""
    if pct is None:
        return [list(day) for day in table]
    return [[pct if cell else 0 for cell in day] for day in table]


def tariff_on(day: date, tariff: Iterable[Mapping[str, Any]]) -> float | None:
    """The standard price per kWh on a date, VAT included."""
    current = None
    iso = day.isoformat()
    for entry in sorted(tariff, key=lambda e: e["from"]):
        if entry["from"] <= iso:
            current = float(entry["ils_per_kwh"])
    return current


def period_on(day: date, periods: Iterable[Period]) -> Period | None:
    """The plan the home was on that day."""
    current = None
    iso = day.isoformat()
    for period in sorted(periods, key=lambda p: p["since"]):
        if period["since"] <= iso:
            current = period
    return current


def week_index(when: datetime) -> tuple[int, int]:
    """[day][hour] in the server's tables: Sunday is 0, Israeli time."""
    local = when.astimezone(TZ)
    return (local.weekday() + 1) % 7, local.hour


def price_at(when: datetime, periods: Iterable[Period], tariff: Iterable[Mapping[str, Any]]) -> Price | None:
    """The price in the hour containing `when`, or None before the plan or tariff starts."""
    day = when.astimezone(TZ).date()
    base = tariff_on(day, tariff)
    period = period_on(day, periods)
    if base is None or period is None:
        return None
    dow, hour = week_index(when)
    return Price(base, float(period["table"][dow][hour]))


def is_time_based(table: Table) -> bool:
    """True when the discount depends on the hour."""
    return len({cell for day in table for cell in day}) > 1


def next_change(when: datetime, table: Table, *, to_discount: bool) -> datetime | None:
    """The next hour in which the discount starts (or ends)."""
    # Whole hours are the same in UTC and in Israel, so stepping in the given zone is safe
    # across clock changes as long as it is done on an absolute timeline.
    hour = when.astimezone(TZ).replace(minute=0, second=0, microsecond=0)
    stamp = hour.timestamp()

    def discounted(ts: float) -> bool:
        dow, index = week_index(datetime.fromtimestamp(ts, TZ))
        return table[dow][index] > 0

    previous = discounted(stamp)
    for step in range(1, 8 * 24 + 1):
        ts = stamp + step * _HOUR.total_seconds()
        now = discounted(ts)
        if now is to_discount and previous is not to_discount:
            return datetime.fromtimestamp(ts, TZ)
        previous = now
    return None


def week_totals(rows: Iterable[tuple[datetime, float]]) -> tuple[Table, int]:
    """Sum hourly usage into [day][hour] totals. Returns them with the number of hours."""
    week: Table = [[0.0] * 24 for _ in range(7)]
    hours = 0
    for start, kwh in rows:
        dow, hour = week_index(start)
        week[dow][hour] += max(0.0, kwh)
        hours += 1
    return [[round(cell, 3) for cell in day] for day in week], hours
