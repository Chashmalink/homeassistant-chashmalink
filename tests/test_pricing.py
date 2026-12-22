"""The hour lookup, across the dates that usually break it."""

from datetime import UTC, date, datetime, timedelta

import pytest

from custom_components.chashmalink.const import TZ
from custom_components.chashmalink.pricing import (
    Period,
    is_time_based,
    next_change,
    price_at,
    tariff_on,
    week_totals,
    with_discount,
)

from .conftest import CATALOGUE, flat, night

TARIFF = CATALOGUE["tariff"]
NIGHT = [Period(since="2026-01-01", slug="night", discount_pct=None, table=night(20))]


def il(*args: int) -> datetime:
    return datetime(*args, tzinfo=TZ)


@pytest.mark.parametrize(
    ("when", "price"),
    [
        (il(2026, 12, 20, 0), 0.5),  # Sunday 00:00 is Saturday's night
        (il(2026, 12, 20, 23), 0.4),
        (il(2026, 12, 21, 6, 59), 0.4),
        (il(2026, 12, 21, 7), 0.5),
        (il(2026, 12, 25, 3), 0.4),  # Friday 03:00 is Thursday's night
        (il(2026, 12, 25, 23), 0.5),
        (il(2026, 12, 31, 23), 0.4),  # Thursday, the last hour of the old tariff
        (il(2027, 1, 1, 0), 0.48),  # Friday 00:00, the first of the new one
        (datetime(2026, 12, 31, 22, tzinfo=UTC), 0.48),  # the same hour, in UTC
    ],
)
def test_price(when: datetime, price: float) -> None:
    assert price_at(when, NIGHT, TARIFF).value == pytest.approx(price)


def test_no_price_before_the_plan_or_the_tariff() -> None:
    assert price_at(il(2025, 12, 31, 12), NIGHT, TARIFF) is None
    assert tariff_on(date(2024, 12, 31), TARIFF) is None


def test_plan_change() -> None:
    periods = [*NIGHT, Period(since="2026-06-01", slug="flat", discount_pct=None, table=flat(10))]
    assert price_at(il(2026, 5, 31, 12), periods, TARIFF).value == pytest.approx(0.5)
    assert price_at(il(2026, 6, 1, 0), periods, TARIFF).value == pytest.approx(0.45)


def test_own_percentage_keeps_the_hours() -> None:
    table = with_discount(night(20), 15)
    assert table[0][23] == 15
    assert table[0][12] == 0


def test_next_change() -> None:
    assert next_change(il(2026, 12, 21, 12, 30), night(20), to_discount=True) == il(2026, 12, 21, 23)
    assert next_change(il(2026, 12, 21, 23, 30), night(20), to_discount=False) == il(2026, 12, 22, 7)
    # Inside a window, the next START is tomorrow's; from Friday it is Sunday night.
    assert next_change(il(2026, 12, 21, 23, 30), night(20), to_discount=True) == il(2026, 12, 22, 23)
    assert next_change(il(2026, 12, 25, 8), night(20), to_discount=True) == il(2026, 12, 27, 23)
    assert next_change(il(2026, 12, 21, 12), flat(10), to_discount=True) is None


def test_next_change_across_the_clock_changes() -> None:
    # Spring: 02:00 jumps to 03:00 on Friday 2027-03-26. Autumn: 02:00 repeats on 2026-10-25.
    assert next_change(il(2027, 3, 26, 1), night(20), to_discount=False) == il(2027, 3, 26, 7)
    end = next_change(il(2026, 10, 26, 1), night(20), to_discount=False)
    assert end == il(2026, 10, 26, 7)


def test_week_totals() -> None:
    start = il(2026, 12, 20, 0)
    rows = [(start + timedelta(hours=h), 1.0) for h in range(14 * 24)]
    week, hours = week_totals([*rows, (start, -5.0)])
    assert hours == 14 * 24 + 1
    assert all(cell == 2 for day in week for cell in day)


def test_time_based() -> None:
    assert is_time_based(night(20))
    assert not is_time_based(flat(10))
