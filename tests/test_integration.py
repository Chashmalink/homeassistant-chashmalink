"""Setup, sensors, settings and failures."""

from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.chashmalink.api import ChashmalinkApiError
from custom_components.chashmalink.const import DOMAIN, TZ

from .conftest import CATALOGUE, flat, night, plan
from .test_costs import SOURCE, add_usage

NOW = datetime(2026, 12, 21, 22, 30, tzinfo=TZ)
PERIOD = {"since": "2026-12-01", "slug": "night", "discount_pct": None, "table": night(20)}
FULL = {"periods": [PERIOD], "source": SOURCE, "city": "Haifa", "compare": True}


@pytest.fixture(autouse=True)
async def _shekels(hass: HomeAssistant, freezer: Any) -> None:
    freezer.move_to(NOW)
    hass.config.currency = "ILS"


async def start(hass: HomeAssistant, data: dict[str, Any]) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Alpha Night", data=data)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def issues(hass: HomeAssistant) -> set[str]:
    return {i.translation_key for i in ir.async_get(hass).issues.values() if i.domain == DOMAIN and i.active}


async def test_price_turns_on_the_hour(hass: HomeAssistant, freezer: Any) -> None:
    await start(hass, {"periods": [PERIOD]})
    price = hass.states.get("sensor.chashmalink_price")
    assert float(price.state) == 0.5
    assert price.attributes["unit_of_measurement"] == "ILS/kWh"
    assert len(price.attributes["prices"]) == 48
    assert price.attributes["prices"][1]["price"] == 0.4
    assert hass.states.get("binary_sensor.chashmalink_discount_active").state == "off"
    assert hass.states.get("sensor.chashmalink_cost_this_month") is None

    freezer.move_to(NOW.replace(hour=23, minute=0))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.chashmalink_price").state) == 0.4
    assert hass.states.get("binary_sensor.chashmalink_discount_active").state == "on"
    assert issues(hass) == set()


async def test_costs_and_comparison(hass: HomeAssistant, api: Any) -> None:
    await add_usage(hass, 15 * 24)
    entry = await start(hass, FULL)
    month = hass.states.get("sensor.chashmalink_cost_this_month")
    assert float(month.state) > 150
    assert month.attributes["energy_dashboard_statistic"] == f"chashmalink:{entry.entry_id.lower()}_cost"
    assert float(hass.states.get("sensor.chashmalink_saved_this_month").state) == pytest.approx(
        360 * 0.5 - float(month.state)
    )
    best = hass.states.get("sensor.chashmalink_best_plan")
    assert best.state == "Alpha Flat"
    assert best.attributes["days_measured"] == 15
    assert best.attributes["full_report_url"]
    assert "yearly" not in hass.states.get("sensor.chashmalink_best_plan_gap").attributes
    city = hass.states.get("sensor.chashmalink_city_typical")
    assert float(city.state) == 500
    assert "difference_pct" not in city.attributes

    payload = api.rank.call_args.args[0]
    assert set(payload) == {"week_kwh", "covered_hours", "current_plan_slug"}
    assert payload["covered_hours"] == 360
    assert sum(map(sum, payload["week_kwh"])) == pytest.approx(360)


async def test_nothing_is_sent_without_consent(hass: HomeAssistant, api: Any) -> None:
    await add_usage(hass, 15 * 24)
    entry = await start(hass, {**FULL, "compare": False})
    api.rank.assert_not_called()
    assert hass.states.get("sensor.chashmalink_best_plan") is None

    # Granted, then withdrawn: the old answer goes too.
    for compare in (True, False):
        hass.config_entries.async_update_entry(entry, data={**FULL, "compare": compare})
        await hass.async_block_till_done(wait_background_tasks=True)
    assert api.rank.call_count == 1
    assert entry.runtime_data.data.rank is None


async def test_too_little_data_to_compare(hass: HomeAssistant, api: Any) -> None:
    await add_usage(hass, 13 * 24)
    await start(hass, FULL)
    api.rank.assert_not_called()


async def test_server_down(hass: HomeAssistant, api: Any) -> None:
    api.catalogue.side_effect = ChashmalinkApiError
    entry = await start(hass, {"periods": [PERIOD]})
    assert entry.state is ConfigEntryState.SETUP_RETRY

    api.catalogue.side_effect = None
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    api.catalogue.side_effect = ChashmalinkApiError
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    assert float(hass.states.get("sensor.chashmalink_price").state) == 0.5


async def test_problems_are_reported(hass: HomeAssistant, api: Any, freezer: Any) -> None:
    hass.config.currency = "EUR"
    api.catalogue.return_value = {
        **CATALOGUE,
        "min_integration_version": "9.0.0",
        "plans": [plan("night", "Alpha", night(15))],
    }
    entry = await start(hass, FULL)  # and no such statistic
    assert issues(hass) == {"currency", "update_required", "source_missing", "terms_changed"}
    assert float(hass.states.get("sensor.chashmalink_price").state) == 0.5

    hass.config.currency = "ILS"
    api.catalogue.side_effect = ChashmalinkApiError
    freezer.tick(timedelta(days=31))
    await entry.runtime_data.async_refresh_slow()
    assert "catalogue_stale" in issues(hass)


async def test_setup_flow(hass: HomeAssistant) -> None:
    await add_usage(hass, 24)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["step_id"] == "user"
    configure = hass.config_entries.flow.async_configure
    result = await configure(result["flow_id"], {"company": "Alpha"})
    result = await configure(result["flow_id"], {"plan": "night", "since": "2026-12-01", "discount_pct": 15})
    assert result["step_id"] == "usage"
    result = await configure(result["flow_id"], {"source": SOURCE, "city": "Haifa"})
    assert result["step_id"] == "compare"
    result = await configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Alpha Night"
    assert result["data"]["compare"] is False
    period = result["data"]["periods"][0]
    assert (period["discount_pct"], period["table"][0][23], period["table"][0][12]) == (15, 15, 0)
    await hass.async_block_till_done(wait_background_tasks=True)

    # The same meter can't be set up twice.
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await configure(result["flow_id"], {"company": "Alpha"})
    result = await configure(result["flow_id"], {"plan": "flat", "since": "2026-12-01"})
    result = await configure(result["flow_id"], {"source": SOURCE})
    assert result["reason"] == "already_configured"


async def test_setup_without_a_meter(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    configure = hass.config_entries.flow.async_configure
    result = await configure(result["flow_id"], {"company": "IEC"})
    result = await configure(result["flow_id"], {"plan": "iec-default", "since": "2026-12-01"})
    result = await configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(hass.states.get("sensor.chashmalink_price").state) == 0.5


async def test_setup_flow_offline(hass: HomeAssistant, api: Any) -> None:
    api.catalogue.side_effect = ChashmalinkApiError
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["reason"] == "cannot_connect"


async def test_changing_the_plan_and_clearing_the_meter(hass: HomeAssistant) -> None:
    await add_usage(hass, 15 * 24)
    entry = await start(hass, FULL)
    options = hass.config_entries.options

    result = await options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await options.async_configure(result["flow_id"], {"next_step_id": "company"})
    result = await options.async_configure(result["flow_id"], {"company": "Alpha"})
    result = await options.async_configure(result["flow_id"], {"plan": "flat", "since": "2026-12-10"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [p["slug"] for p in entry.data["periods"]] == ["night", "flat"]
    assert entry.data["periods"][1]["table"] == flat(10)
    assert float(hass.states.get("sensor.chashmalink_price").state) == 0.45

    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "usage"})
    await options.async_configure(result["flow_id"], {"city": "Haifa"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.data["source"] is None
    assert entry.data["compare"] is False
    assert entry.data["city"] == "Haifa"
