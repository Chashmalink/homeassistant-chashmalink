"""Setup: which plan, which meter, which city."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.recorder.statistics import async_list_statistic_ids
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .api import ChashmalinkApi, ChashmalinkApiError
from .const import (
    CONF_CITY,
    CONF_COMPANY,
    CONF_COMPARE,
    CONF_DISCOUNT_PCT,
    CONF_PERIODS,
    CONF_PLAN,
    CONF_SINCE,
    CONF_SOURCE,
    DEFAULT_BACKFILL_DAYS,
    DOMAIN,
    IEC_PLAN_SLUG,
    IEC_STATISTIC_PREFIX,
    IEC_STATISTIC_SUFFIX,
    TZ,
)
from .pricing import Period, with_discount


def _dropdown(options: list[selector.SelectOptionDict]) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.DROPDOWN)
    )


async def _energy_statistics(hass: HomeAssistant) -> list[selector.SelectOptionDict]:
    """Consumption statistics to choose from, the IEC meter first."""
    found = []
    for item in await async_list_statistic_ids(hass, statistic_type="sum"):
        statistic_id = item["statistic_id"]
        if item.get("unit_class") != "energy" or statistic_id.startswith(f"{DOMAIN}:"):
            continue
        is_iec = statistic_id.startswith(IEC_STATISTIC_PREFIX)
        if is_iec and not statistic_id.endswith(IEC_STATISTIC_SUFFIX):
            continue  # the same meter's production
        state = hass.states.get(statistic_id)
        name = (state.name if state else None) or item.get("name") or statistic_id
        found.append((not is_iec, name, statistic_id))
    return [
        selector.SelectOptionDict(value=statistic_id, label=f"{name} ({statistic_id})")
        for _, name, statistic_id in sorted(found)
    ]


def add_period(periods: list[Period], new: Period) -> list[Period]:
    """A plan from a date on replaces whatever was recorded from that date."""
    return [p for p in periods if p["since"] < new["since"]] + [new]


class _Steps:
    """The questions, shared by setup and by the later settings."""

    hass: HomeAssistant
    _plans: list[dict[str, Any]]
    _company: str

    async def _load_plans(self) -> bool:
        api = ChashmalinkApi(async_get_clientsession(self.hass))
        try:
            catalogue = await api.catalogue()
        except ChashmalinkApiError:
            return False
        # A discount that depends on the size of the bill has no hourly price.
        self._plans = [p for p in catalogue["plans"] if p["discount_pct_by_hour"]]
        return True

    def _company_schema(self) -> vol.Schema:
        companies = list(dict.fromkeys(p["company"] for p in self._plans))
        return vol.Schema(
            {
                vol.Required(CONF_COMPANY): _dropdown(
                    [selector.SelectOptionDict(value=c, label=c) for c in companies]
                )
            }
        )

    def _plan_schema(self) -> vol.Schema:
        plans = [p for p in self._plans if p["company"] == self._company]
        plans.sort(key=lambda p: p["selectable_only"])
        since = dt_util.now(TZ).date() - timedelta(days=DEFAULT_BACKFILL_DAYS)
        return vol.Schema(
            {
                vol.Required(CONF_PLAN, default=plans[0]["slug"]): _dropdown(
                    [
                        selector.SelectOptionDict(
                            value=p["slug"], label=f"{p['name']} ({p['discount_label']})"
                        )
                        for p in plans
                    ]
                ),
                vol.Required(CONF_SINCE, default=since.isoformat()): selector.DateSelector(),
                vol.Optional(CONF_DISCOUNT_PCT): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=50, step=0.1, unit_of_measurement="%", mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )

    def _period(self, user_input: dict[str, Any]) -> Period:
        plan = next(p for p in self._plans if p["slug"] == user_input[CONF_PLAN])
        pct = user_input.get(CONF_DISCOUNT_PCT)
        if plan["slug"] == IEC_PLAN_SLUG:
            pct = None
        return Period(
            since=user_input[CONF_SINCE],
            slug=plan["slug"],
            discount_pct=pct,
            table=with_discount(plan["discount_pct_by_hour"], pct),
        )

    def _title(self, period: Period) -> str:
        plan = next(p for p in self._plans if p["slug"] == period["slug"])
        return f"{plan['company']} {plan['name']}"

    async def _usage_schema(self) -> vol.Schema:
        fields: dict[Any, Any] = {}
        if statistics := await _energy_statistics(self.hass):
            fields[vol.Optional(CONF_SOURCE)] = _dropdown(statistics)
        api = ChashmalinkApi(async_get_clientsession(self.hass))
        try:
            cities = sorted((await api.cities())["cities"])
        except ChashmalinkApiError:
            cities = []
        if cities:
            fields[vol.Optional(CONF_CITY)] = _dropdown(
                [selector.SelectOptionDict(value=c, label=c) for c in cities]
            )
        return vol.Schema(fields)


COMPARE_SCHEMA = vol.Schema({vol.Required(CONF_COMPARE, default=False): selector.BooleanSelector()})


class ChashmalinkConfigFlow(_Steps, ConfigFlow, domain=DOMAIN):
    """First setup."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """The later settings."""
        return ChashmalinkOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which supplier."""
        if user_input is not None:
            self._company = user_input[CONF_COMPANY]
            return await self.async_step_plan()
        if not await self._load_plans():
            return self.async_abort(reason="cannot_connect")
        return self.async_show_form(step_id="user", data_schema=self._company_schema())

    async def async_step_plan(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which plan, and since when."""
        if user_input is not None:
            self._data[CONF_PERIODS] = [self._period(user_input)]
            return await self.async_step_usage()
        return self.async_show_form(step_id="plan", data_schema=self._plan_schema())

    async def async_step_usage(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which meter and city. Both can be skipped."""
        if user_input is not None:
            if source := user_input.get(CONF_SOURCE):
                self._async_abort_entries_match({CONF_SOURCE: source})
            self._data |= user_input
            if source:
                return await self.async_step_compare()
            return self._create()
        schema = await self._usage_schema()
        if not schema.schema:
            return self._create()
        return self.async_show_form(step_id="usage", data_schema=schema)

    async def async_step_compare(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Consent to send usage totals."""
        if user_input is not None:
            self._data |= user_input
            return self._create()
        return self.async_show_form(step_id="compare", data_schema=COMPARE_SCHEMA)

    def _create(self) -> ConfigFlowResult:
        return self.async_create_entry(title=self._title(self._data[CONF_PERIODS][0]), data=self._data)


class ChashmalinkOptionsFlow(_Steps, OptionsFlow):
    """Change the plan, the meter, the city or the consent."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """What to change."""
        options = ["company", "usage"]
        if self.config_entry.data.get(CONF_SOURCE):
            options.append("compare")
        return self.async_show_menu(step_id="init", menu_options=options)

    async def async_step_company(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which supplier."""
        if user_input is not None:
            self._company = user_input[CONF_COMPANY]
            return await self.async_step_plan()
        if not await self._load_plans():
            return self.async_abort(reason="cannot_connect")
        return self.async_show_form(step_id="company", data_schema=self._company_schema())

    async def async_step_plan(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which plan, and since when. Earlier dates keep the plan they had."""
        if user_input is not None:
            period = self._period(user_input)
            periods = add_period(self.config_entry.data[CONF_PERIODS], period)
            return self._save({CONF_PERIODS: periods}, title=self._title(period))
        return self.async_show_form(step_id="plan", data_schema=self._plan_schema())

    async def async_step_usage(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Which meter and city."""
        if user_input is not None:
            # A field left empty is absent from the answer: that is how it is cleared.
            changes = {key: user_input.get(key) for key in self._shown}
            if CONF_SOURCE in changes and changes[CONF_SOURCE] is None:
                changes[CONF_COMPARE] = False
            return self._save(changes)
        schema = await self._usage_schema()
        self._shown = [str(key) for key in schema.schema]
        if not self._shown:
            return self.async_abort(reason="cannot_connect")
        return self.async_show_form(
            step_id="usage",
            data_schema=self.add_suggested_values_to_schema(schema, self.config_entry.data),
        )

    async def async_step_compare(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Give or withdraw consent."""
        if user_input is not None:
            return self._save(user_input)
        return self.async_show_form(
            step_id="compare",
            data_schema=self.add_suggested_values_to_schema(COMPARE_SCHEMA, self.config_entry.data),
        )

    def _save(self, changes: dict[str, Any], title: str | None = None) -> ConfigFlowResult:
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={**self.config_entry.data, **changes},
            title=title or self.config_entry.title,
        )
        return self.async_create_entry(data={})
