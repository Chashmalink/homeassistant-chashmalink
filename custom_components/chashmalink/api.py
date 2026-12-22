"""Client for the public Chashmalink API. No account and no key."""

from __future__ import annotations

from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import BASE_URL, USER_AGENT

_TIMEOUT = ClientTimeout(total=30)


class ChashmalinkApiError(Exception):
    """The API could not be reached or refused the request."""


class ChashmalinkApi:
    """The three calls this integration makes."""

    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def catalogue(self) -> dict[str, Any]:
        """Plans as weekly discount tables, and the tariff by date."""
        data = await self._request("GET", "/api/ha/v1/catalogue")
        if not data.get("plans") or not data.get("tariff"):
            raise ChashmalinkApiError("empty catalogue")
        return data

    async def cities(self) -> dict[str, Any]:
        """Typical consumption for every published city. The user's city is never sent."""
        data = await self._request("GET", "/api/insights/city-index")
        return {
            "national": data.get("nationalMedianMonthlyKwh"),
            "cities": {row["city"]: row["medianMonthlyKwh"] for row in data.get("cities", [])},
        }

    async def rank(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Rank the plans for this home's usage. Called only with the user's consent."""
        return await self._request("POST", "/api/ha/v1/rank", payload)

    async def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            async with self._session.request(
                method,
                BASE_URL + path,
                json=payload,
                headers={"User-Agent": USER_AGENT},
                timeout=_TIMEOUT,
            ) as response:
                if response.status != 200:
                    raise ChashmalinkApiError(f"{path} answered {response.status}")
                data = await response.json()
        except (ClientError, TimeoutError, ValueError) as err:
            raise ChashmalinkApiError(f"{path} failed: {type(err).__name__}") from err
        if not isinstance(data, dict):
            raise ChashmalinkApiError(f"{path} answered with an unexpected shape")
        return data
