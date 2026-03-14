"""Data update coordinator for the Incogni integration."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import IncogniApiClient, IncogniAuthError, IncogniConnectionError, IncogniApiError
from .const import DOMAIN, DEFAULT_SCAN_INTERVAL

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
            # DEFAULT_SCAN_INTERVAL is defined in const.py (currently 30 minutes)
            update_interval=timedelta(minutes=DEFAULT_SCAN_INTERVAL),
        )
        self.client = client
        self.account_name = account_name

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from Incogni."""
        raw_stats: dict[str, Any] = {}
        raw_brokers: dict[str, Any] = {}

        try:
            raw_stats = await self.client.get_stats()
        except IncogniAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except IncogniConnectionError as err:
            raise UpdateFailed(str(err)) from err
        except IncogniApiError as err:
            _LOGGER.warning("Failed to fetch Incogni stats: %s", err)

        try:
            raw_brokers = await self.client.get_brokers()
        except IncogniAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except IncogniConnectionError as err:
            raise UpdateFailed(str(err)) from err
        except IncogniApiError as err:
            _LOGGER.warning("Failed to fetch Incogni brokers: %s", err)

        stats = self.client.parse_stats(raw_stats)
        brokers = self.client.parse_brokers(raw_brokers)

        high = sum(1 for b in brokers if b["severity"] == "high")
        medium = sum(1 for b in brokers if b["severity"] == "medium")
        low = sum(1 for b in brokers if b["severity"] == "low")

        if not brokers:
            high = int(stats.get("brokers_high", 0))
            medium = int(stats.get("brokers_medium", 0))
            low = int(stats.get("brokers_low", 0))
            total_from_stats = int(stats.get("brokers_total", 0))
        else:
            total_from_stats = len(brokers)

        return {
            "stats": stats,
            "brokers": brokers,
            "brokers_by_severity": {
                "high": high,
                "medium": medium,
                "low": low,
                "total": total_from_stats,
            },
        }
