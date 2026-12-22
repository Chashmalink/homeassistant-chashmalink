"""The blueprints load, and do what their descriptions say."""

from datetime import datetime
from pathlib import Path
from typing import Any

from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.chashmalink.const import TZ

FOLDER = Path(__file__).parent.parent / "blueprints/automation/chashmalink"
DISCOUNT = "binary_sensor.chashmalink_discount_active"
READY = "input_boolean.ready"


@pytest.fixture
def expected_lingering_timers() -> bool:
    """The time trigger always waits for tomorrow."""
    return True


async def automation(hass: HomeAssistant, name: str, inputs: dict[str, Any]) -> None:
    blueprint = Blueprint(
        load_yaml(FOLDER / f"{name}.yaml"), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    assert blueprint.validate() is None
    filled = BlueprintInputs(blueprint, {"use_blueprint": {"path": name, "input": inputs}})
    filled.validate()
    config = filled.async_substitute()
    config.pop("blueprint", None)
    assert await async_setup_component(hass, "automation", {"automation": {"alias": name, **config}})
    await hass.async_block_till_done()


async def set_state(hass: HomeAssistant, entity_id: str, state: str) -> None:
    hass.states.async_set(entity_id, state)
    await hass.async_block_till_done()


async def test_notify(hass: HomeAssistant) -> None:
    calls = async_mock_service(hass, "notify", "phone")
    hass.states.async_set(DISCOUNT, "off")
    await automation(
        hass, "notify_discount_start", {"discount": DISCOUNT, "notify": [{"action": "notify.phone"}]}
    )
    await set_state(hass, DISCOUNT, "on")
    assert len(calls) == 1
    await set_state(hass, DISCOUNT, "off")
    assert len(calls) == 1


@pytest.mark.parametrize("ready", ["on", "off"])
async def test_run_when_the_discount_starts(hass: HomeAssistant, ready: str) -> None:
    calls = async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "input_boolean", "turn_off")
    hass.states.async_set(DISCOUNT, "off")
    hass.states.async_set(READY, ready)
    await automation(
        hass, "run_in_discount", {"discount": DISCOUNT, "ready": READY, "appliance": "switch.washer"}
    )
    await set_state(hass, DISCOUNT, "on")
    assert len(calls) == (1 if ready == "on" else 0)


async def test_run_at_the_latest_hour(hass: HomeAssistant, freezer: Any) -> None:
    await hass.config.async_set_time_zone("Asia/Jerusalem")
    freezer.move_to(datetime(2026, 12, 26, 5, 59, tzinfo=TZ))
    calls = async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "input_boolean", "turn_off")
    hass.states.async_set(DISCOUNT, "off")
    hass.states.async_set(READY, "off")
    await automation(
        hass, "run_in_discount", {"discount": DISCOUNT, "ready": READY, "appliance": "switch.washer"}
    )
    await set_state(hass, READY, "on")
    assert not calls  # no discount yet
    freezer.move_to(datetime(2026, 12, 26, 6, 0, tzinfo=TZ))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(calls) == 1
