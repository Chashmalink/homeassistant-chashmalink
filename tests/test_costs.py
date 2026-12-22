"""The cost statistic, in a real recorder."""

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.chashmalink.const import TZ
from custom_components.chashmalink.costs import async_update_costs, cost_statistic_id
from custom_components.chashmalink.pricing import Period

from .conftest import CATALOGUE, flat, night

SOURCE = "iec:iec_meter_1_energy_consumption"
OTHER = "iec:iec_meter_2_energy_consumption"
START = datetime(2026, 12, 1, tzinfo=TZ)
NIGHT = Period(since="2026-12-01", slug="night", discount_pct=None, table=night(20))


async def add_usage(
    hass: HomeAssistant, hours: int, *, start: datetime = START, statistic_id: str = SOURCE, total: float = 0
) -> None:
    """One kWh every hour."""
    async_add_external_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": "meter",
            "source": "iec",
            "statistic_id": statistic_id,
            "unit_class": "energy",
            "unit_of_measurement": "kWh",
        },
        [{"start": start + timedelta(hours=h), "state": 1, "sum": total + h + 1} for h in range(hours)],
    )
    await async_wait_recording_done(hass)


async def update(hass: HomeAssistant, periods: list[Period], *, rebuild: bool, source: str = SOURCE) -> None:
    await async_update_costs(
        hass,
        entry_id="ABC",
        name="Home",
        source=source,
        periods=periods,
        tariff=CATALOGUE["tariff"],
        rebuild=rebuild,
    )
    await async_wait_recording_done(hass)


async def costs(hass: HomeAssistant) -> list[dict[str, Any]]:
    statistic_id = cost_statistic_id("ABC")
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        START - timedelta(days=60),
        None,
        {statistic_id},
        "hour",
        None,
        {"change", "sum"},
    )
    return result.get(statistic_id, [])


async def test_first_run_and_new_hours(hass: HomeAssistant) -> None:
    await add_usage(hass, 24)
    await update(hass, [NIGHT], rebuild=True)
    rows = await costs(hass)
    # Tuesday: 8 discounted hours at 0.40, 16 at 0.50.
    assert len(rows) == 24
    assert rows[-1]["sum"] == pytest.approx(8 * 0.4 + 16 * 0.5)

    await add_usage(hass, 48)
    await update(hass, [NIGHT], rebuild=False)
    rows = await costs(hass)
    assert len(rows) == 48
    assert rows[-1]["sum"] == pytest.approx(2 * (8 * 0.4 + 16 * 0.5))


async def test_running_twice_changes_nothing(hass: HomeAssistant) -> None:
    await add_usage(hass, 30 * 24)  # longer than the rewritten window
    await update(hass, [NIGHT], rebuild=True)
    before = await costs(hass)
    with patch("custom_components.chashmalink.costs.async_add_external_statistics") as write:
        await update(hass, [NIGHT], rebuild=False)
    write.assert_not_called()

    await add_usage(hass, 30 * 24 + 1)
    await update(hass, [NIGHT], rebuild=False)
    after = (await costs(hass))[:-1]
    assert [r["start"] for r in after] == [r["start"] for r in before]
    assert [r["sum"] for r in after] == pytest.approx([r["sum"] for r in before])


async def test_late_data_fills_a_gap(hass: HomeAssistant) -> None:
    await add_usage(hass, 10)
    await add_usage(hass, 10, start=START + timedelta(hours=20), total=10)
    await update(hass, [NIGHT], rebuild=True)
    assert len(await costs(hass)) == 20
    await add_usage(hass, 30)
    await update(hass, [NIGHT], rebuild=False)
    rows = await costs(hass)
    assert len(rows) == 30
    assert [r["change"] for r in rows] == pytest.approx([0.5 if 7 <= h % 24 < 23 else 0.4 for h in range(30)])


async def test_new_tariff_in_january(hass: HomeAssistant) -> None:
    await add_usage(hass, 4, start=datetime(2026, 12, 31, 22, tzinfo=TZ))
    flat_plan = Period(since="2026-12-01", slug="flat", discount_pct=None, table=flat(10))
    await update(hass, [flat_plan], rebuild=True)
    assert [r["change"] for r in await costs(hass)] == pytest.approx([0.45, 0.45, 0.54, 0.54])


@pytest.mark.parametrize(
    ("start", "hours"),
    [(datetime(2026, 3, 27, tzinfo=TZ), 23), (datetime(2026, 10, 25, tzinfo=TZ), 25)],
)
async def test_clock_changes(hass: HomeAssistant, start: datetime, hours: int) -> None:
    await add_usage(hass, hours, start=start.astimezone(tz=None).astimezone(TZ))
    period = Period(since="2026-01-01", slug="flat", discount_pct=None, table=flat(10))
    await async_update_costs(
        hass,
        entry_id="ABC",
        name="Home",
        source=SOURCE,
        periods=[period],
        tariff=CATALOGUE["tariff"],
        rebuild=True,
    )
    await async_wait_recording_done(hass)
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, None, {cost_statistic_id("ABC")}, "hour", None, {"sum"}
    )
    assert result[cost_statistic_id("ABC")][-1]["sum"] == pytest.approx(hours * 0.45)


async def test_later_start_date_drops_earlier_costs(hass: HomeAssistant) -> None:
    await add_usage(hass, 48)
    await update(hass, [NIGHT], rebuild=True)
    await update(hass, [{**NIGHT, "since": "2026-12-02"}], rebuild=True)
    rows = await costs(hass)
    assert len(rows) == 24
    assert rows[-1]["sum"] == pytest.approx(8 * 0.4 + 16 * 0.5)


async def test_new_meter_keeps_the_old_costs(hass: HomeAssistant) -> None:
    await add_usage(hass, 24)
    await update(hass, [NIGHT], rebuild=True)
    await add_usage(hass, 24, start=START + timedelta(hours=24), statistic_id=OTHER)
    await update(hass, [NIGHT], rebuild=True, source=OTHER)
    rows = await costs(hass)
    assert len(rows) == 48
    assert rows[-1]["sum"] == pytest.approx(2 * (8 * 0.4 + 16 * 0.5))


async def test_meter_that_counts_backwards(hass: HomeAssistant) -> None:
    await add_usage(hass, 3)
    await add_usage(hass, 3, start=START + timedelta(hours=3), total=0)  # the total drops from 3 to 1
    await update(hass, [NIGHT], rebuild=True)
    assert all(r["change"] >= 0 for r in await costs(hass))
