"""Data update coordinator for the Incogni integration."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import IncogniApiClient, IncogniApiError, IncogniAuthError
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class IncogniDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to fetch Incogni data on a schedule."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: IncogniApiClient,
        account_name: str,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{account_name}",
            update_interval=timedelta(minutes=DEFAULT_SCAN_INTERVAL),
        )
        self.client = client
        self.account_name = account_name

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from Incogni."""
        try:
            dashboard = await self.client.get_dashboard_data()
        except IncogniAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except IncogniApiError as err:
            raise UpdateFailed(str(err)) from err

        stats: dict[str, int] = dashboard["stats"]
        brokers: list[dict[str, Any]] = dashboard["brokers"]

        return {
            "stats": stats,
            "brokers": brokers,
            "brokers_by_severity": {
                "high": int(stats.get("brokers_high", 0)),
                "medium": int(stats.get("brokers_medium", 0)),
                "low": int(stats.get("brokers_low", 0)),
                "total": int(stats.get("brokers_total", 0)),
            },
        }
