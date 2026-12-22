"""Fixtures. Every figure here is made up."""

from typing import Any
from unittest.mock import patch

import pytest

from custom_components.chashmalink.api import ChashmalinkApi


@pytest.fixture(autouse=True)
def _prepare(recorder_mock: Any, enable_custom_integrations: None) -> None:
    """The recorder must be set up before Home Assistant itself."""


def flat(pct: float) -> list[list[float]]:
    return [[pct] * 24 for _ in range(7)]


def night(pct: float) -> list[list[float]]:
    """Weekdays 23:00-07:00 as the server sends it: Friday's small hours in, Sunday's out."""
    table = flat(0)
    for dow in range(5):
        table[dow][23] = pct
        for hour in range(7):
            table[dow + 1][hour] = pct
    return table


def plan(slug: str, company: str, table: Any, **over: Any) -> dict[str, Any]:
    return {
        "slug": slug,
        "company": company,
        "name": slug.title(),
        "discount_label": "x%",
        "selectable_only": False,
        "discount_pct_by_hour": table,
        **over,
    }


CATALOGUE = {
    "schema_version": 1,
    "min_integration_version": "1.0.0",
    "tariff": [
        {"from": "2025-01-01", "ils_per_kwh": 0.5},
        {"from": "2027-01-01", "ils_per_kwh": 0.6},
    ],
    "plans": [
        plan("iec-default", "IEC", flat(0), selectable_only=True),
        plan("night", "Alpha", night(20)),
        plan("flat", "Alpha", flat(10)),
        plan("by-bill", "Beta", None),
    ],
}
CITIES = {"national": 600, "cities": {"Haifa": 500}}
RANK = {
    "best": {"slug": "flat", "company": "Alpha", "name": "Flat", "monthly_saving_vs_iec_ils": 30},
    "monthly_gap_ils": 12,
    "worth_switching": True,
    "switch_url": "https://example.com/switch/flat",
    "ranking_method_en": "...",
    "disclosure_en": "...",
}


@pytest.fixture(autouse=True)
def api() -> Any:
    """The server, without the network."""
    with (
        patch.object(ChashmalinkApi, "catalogue", return_value=CATALOGUE) as catalogue,
        patch.object(ChashmalinkApi, "cities", return_value=CITIES) as cities,
        patch.object(ChashmalinkApi, "rank", return_value=RANK) as rank,
    ):
        yield type("Api", (), {"catalogue": catalogue, "cities": cities, "rank": rank})
